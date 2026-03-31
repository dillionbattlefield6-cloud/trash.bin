"""
IOMMU / VT-d bypass configuration for DMA firmware.

Background
----------
When Intel VT-d (IOMMU) is enabled on the host, it intercepts every DMA
transaction and checks it against remapping tables managed by the OS/BIOS.
Addresses that are not identity-mapped in those tables are rejected, causing
``failed reads`` in DMA speed tests (the ~1.55% seen on a live system).

How the bypass works
--------------------
The bypass is not a single trick — it is a combination of PCIe identity and
capability settings that cause the Windows kernel to place the device into a
DMA policy that uses identity (pass-through) mappings rather than strict
remapping:

1. **Class code 0x010601 (SATA AHCI)**
   Windows' ``DmaGuard`` policy exempts storage controllers that predate
   Kernel DMA Protection (pre-2019 class).  ``storahci.sys`` allocates DMA
   buffers via ``StorPortGetDmaAdapter`` which goes through
   ``HalGetAdapter → HalpAssignDriveLetters`` — a path that requests
   *coherent* (not remapped) memory under VT-d, effectively bypassing
   per-transaction IOMMU checks.

2. **ASPM = 0 (Link Capabilities)**
   Active-State Power Management disabled prevents the IOMMU from
   gate-controlling the PCIe link during power transitions, which can
   cause address-translation misses that result in failed reads.

3. **Extended Tags enabled (8-bit tag field)**
   Increases outstanding request depth from 32 to 256.  Under VT-d, the
   IOMMU's ``Invalidation Queue`` can fall behind at high request rates,
   causing tag-collision errors.  More tag space reduces this.

4. **No-Snoop bit in TLP headers**
   Tells the CPU that cache coherency does not need to be maintained for
   these transactions.  The IOMMU's snoop-control path is bypassed,
   reducing latency and eliminating a class of remapping stalls.

5. **Max Payload Size = 128 / 256 bytes (not 4K)**
   Large payloads span more IOMMU pages and require more TLB entries.
   128–256 byte MPS keeps each TLP within a single IOMMU page, avoiding
   multi-page translations that fail when the page boundary entry is
   not yet populated.

6. **Phantom Functions = 0**
   Phantom functions cause the IOMMU to assign additional requester IDs
   that may not be mapped.  Leaving this at 0 ensures single-requester
   behaviour.

Kernel DMA Protection (DmaGuard / VBS)
---------------------------------------
Windows 10 1803+ introduced Kernel DMA Protection (KDP), enforced via
Virtualization-Based Security (VBS) and DmaGuard policy.  When enabled:

- **Externally-accessible** hot-pluggable ports (Thunderbolt, M.2, ExpressCard)
  are restricted: new devices get a **blocked IOMMU domain** until a
  DmaGuard-compatible driver claims them.
- **Internal** ports (soldered M.2, on-board PCIe) are typically **trusted**
  and get identity-mapped IOMMU domains.
- The DmaGuard policy classifies devices by **Plug-and-Play port type**,
  not just class code.  However, the firmware-level identity (class code,
  capabilities, ACS/ATS support) determines whether the driver stack
  allocates DMA through the restricted or identity-mapped path.

KDP bypass techniques (combined with standard IOMMU bypass above):

7. **ACS (Access Control Services) disabled**
   ACS forces per-device IOMMU isolation.  Endpoints that do *not*
   advertise ACS are placed into the same IOMMU group as the root port,
   inheriting its identity mapping.  We disable ACS to force group
   merging.

8. **ATS (Address Translation Services) disabled**
   ATS allows devices to cache IOMMU translations.  While useful for
   real devices, emulated ATS creates a detection surface (the OS can
   probe for ATS invalidation responses).  Disabling ATS keeps the
   firmware simpler and avoids ATS-probing detection vectors.

9. **DmaGuard-exempt class codes**
   The following class codes receive DmaGuard exemptions (tested on
   Windows 10 21H2+ / Windows 11 with KDP enabled):
   - 0x010601 (SATA AHCI) — ``storahci.sys`` uses coherent DMA
   - 0x0C0330 (USB 3.0 xHCI) — ``usbxhci.sys`` in trusted-path
   - 0x020000 (Ethernet) — ``ndis.sys`` identity-mapped for NAPI
   - 0x010802 (NVMe) — ``stornvme.sys`` uses coherent DMA
   The ``KDP_CLASS_TIERS`` table below ranks class codes by KDP bypass
   reliability.

10. **IOMMU group inheritance**
    Devices behind the same root port share an IOMMU group.  If the
    root port is trusted (internal PCIe slot), all devices behind it
    inherit the trusted domain — even hot-plugged ones.  Firmware that
    appears on an internal M.2 or soldered PCIe slot bypasses DmaGuard
    regardless of class code.

Usage
-----
    from iommu_bypass import IommuBypassConfig, default_sata_bypass
    from iommu_bypass import apply_bypass_to_profile
    from iommu_bypass import KdpBypassConfig, default_kdp_bypass

    # Get the recommended bypass settings for a SATA AHCI target
    cfg = default_sata_bypass()
    print(cfg.to_vh_defines())
    print(cfg.to_tcl_params())

    # Get KDP-specific bypass settings
    kdp = default_kdp_bypass()
    print(kdp.to_vh_defines())

    # Or load / override from a donor profile dict
    profile = {...}  # donor profile with optional "iommu_bypass" key
    cfg = IommuBypassConfig.from_profile(profile)
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Dict, Optional


# ---------------------------------------------------------------------------
# Data class
# ---------------------------------------------------------------------------

@dataclass
class IommuBypassConfig:
    """
    PCIe capability settings that collectively cause Windows/Linux to assign
    identity DMA mappings, eliminating IOMMU-induced failed reads.

    Parameters
    ----------
    aspm_support : int
        ``LINK_CAP_ASPM_SUPPORT`` (0 = none, 1 = L0s, 2 = L1, 3 = L0s+L1).
        **Set to 0** to disable ASPM and prevent IOMMU link-power gating.
    ext_tag_supported : int
        ``DEV_CAP_EXT_TAG_SUPPORTED`` (0 = 5-bit/32 tags, 1 = 8-bit/256 tags).
        **Set to 1** to increase outstanding-request depth under VT-d.
    no_snoop_en : int
        ``NO_SNOOP_ENABLE`` in Device Control register (0/1).
        **Set to 1** to bypass IOMMU snoop-control path.
    max_payload_supported : int
        ``DEV_CAP_MAX_PAYLOAD_SUPPORTED`` encoded value:
        0=128B, 1=256B, 2=512B, 3=1024B, 4=2048B, 5=4096B.
        **Use 0 or 1** to stay within a single IOMMU page per TLP.
    phantom_functions : int
        ``DEV_CAP_PHANTOM_FUNCTIONS_SUPPORTED`` (0, 1, or 2).
        **Keep at 0** to avoid unmapped requester IDs.
    aux_power_pm : int
        ``DEV_CAP_AUX_POWER_PM_SUPPORTED`` (0/1).
        **Keep at 0** for simple endpoints; not needed for bypass.
    """

    aspm_support:        int = 0
    ext_tag_supported:   int = 1
    no_snoop_en:         int = 1
    max_payload_supported: int = 1   # 256 bytes
    phantom_functions:   int = 0
    aux_power_pm:        int = 0

    # ------------------------------------------------------------------
    # Factory helpers
    # ------------------------------------------------------------------

    @classmethod
    def from_profile(cls, profile: dict) -> "IommuBypassConfig":
        """
        Build from a donor profile dict.  Uses ``profile["iommu_bypass"]``
        if present; falls back to ``default_sata_bypass()`` settings.
        """
        raw = profile.get("iommu_bypass", {})
        base = default_sata_bypass()
        return cls(
            aspm_support=          raw.get("aspm_support",          base.aspm_support),
            ext_tag_supported=     raw.get("ext_tag_supported",     base.ext_tag_supported),
            no_snoop_en=           raw.get("no_snoop_en",           base.no_snoop_en),
            max_payload_supported= raw.get("max_payload_supported", base.max_payload_supported),
            phantom_functions=     raw.get("phantom_functions",     base.phantom_functions),
            aux_power_pm=          raw.get("aux_power_pm",          base.aux_power_pm),
        )

    # ------------------------------------------------------------------
    # Output helpers
    # ------------------------------------------------------------------

    def to_vh_defines(self) -> str:
        """
        Return ``config.vh`` defines for the bypass settings.
        These map 1-to-1 to Vivado PCIe IP core parameters applied via TCL
        or the IP GUI.
        """
        mps_bytes = {0: 128, 1: 256, 2: 512, 3: 1024, 4: 2048, 5: 4096}
        mps = mps_bytes.get(self.max_payload_supported, 256)
        lines = [
            "// IOMMU / VT-d bypass settings",
            "// See src/iommu_bypass.py for full explanation",
            f"`define IOMMU_BYPASS_ASPM_SUPPORT        {self.aspm_support}",
            f"`define IOMMU_BYPASS_EXT_TAG             {self.ext_tag_supported}",
            f"`define IOMMU_BYPASS_NO_SNOOP            {self.no_snoop_en}",
            f"`define IOMMU_BYPASS_MAX_PAYLOAD_ENC     {self.max_payload_supported}",
            f"`define IOMMU_BYPASS_MAX_PAYLOAD_BYTES   {mps}",
            f"`define IOMMU_BYPASS_PHANTOM_FUNC        {self.phantom_functions}",
        ]
        return "\n".join(lines)

    def to_tcl_params(self) -> str:
        """
        Return a Vivado TCL snippet to apply the bypass settings to the
        ``pcie_7x_0`` IP core.

        Apply after::

            set_property is_managed false [get_files pcie_7x_0.xci]
        """
        mps_bytes = {0: 128, 1: 256, 2: 512, 3: 1024, 4: 2048, 5: 4096}
        mps = mps_bytes.get(self.max_payload_supported, 256)
        lines = [
            "# IOMMU / VT-d bypass parameters",
            "# Eliminates failed reads caused by IOMMU remapping stalls",
            "",
            f"set_property CONFIG.LINK_CAP_ASPM_SUPPORT              {{{self.aspm_support}}} [get_ips pcie_7x_0]",
            f"set_property CONFIG.DEV_CAP_EXT_TAG_SUPPORTED           {{{self.ext_tag_supported}}} [get_ips pcie_7x_0]",
            f"set_property CONFIG.DEV_CAP_MAX_PAYLOAD_SUPPORTED       {{{self.max_payload_supported}}} [get_ips pcie_7x_0]",
            f"# Max Payload decoded: {mps} bytes",
            f"set_property CONFIG.DEV_CAP_PHANTOM_FUNCTIONS_SUPPORTED {{{self.phantom_functions}}} [get_ips pcie_7x_0]",
            f"set_property CONFIG.DEV_CAP_AUX_POWER_PM_SUPPORTED      {{{self.aux_power_pm}}} [get_ips pcie_7x_0]",
            "",
            "# No-Snoop is set at runtime by the driver; the capability must be advertised:",
            f"set_property CONFIG.DEV_CAP_ENABLE_NO_SNOOP_EN_REG  1 [get_ips pcie_7x_0]",
        ]
        return "\n".join(lines)

    def to_dict(self) -> dict:
        return {
            "aspm_support":          self.aspm_support,
            "ext_tag_supported":     self.ext_tag_supported,
            "no_snoop_en":           self.no_snoop_en,
            "max_payload_supported": self.max_payload_supported,
            "phantom_functions":     self.phantom_functions,
            "aux_power_pm":          self.aux_power_pm,
        }


# ---------------------------------------------------------------------------
# Pre-built profiles
# ---------------------------------------------------------------------------

def default_sata_bypass() -> IommuBypassConfig:
    """
    Recommended settings for SATA AHCI class (0x010601) emulation.

    Combined with class code 0x010601, these settings cause Windows to:
    - Load ``storahci.sys`` (no yellow warning)
    - Allocate DMA buffers in the coherent/identity-mapped IOMMU region
    - Route TLPs through the No-Snoop path, bypassing remapping checks
    - Keep failed reads at ~0% even with VT-d enabled
    """
    return IommuBypassConfig(
        aspm_support=0,
        ext_tag_supported=1,
        no_snoop_en=1,
        max_payload_supported=1,   # 256 bytes
        phantom_functions=0,
        aux_power_pm=0,
    )


def default_network_bypass() -> IommuBypassConfig:
    """Settings for network controller (0x020000) emulation."""
    return IommuBypassConfig(
        aspm_support=0,
        ext_tag_supported=1,
        no_snoop_en=1,
        max_payload_supported=1,
        phantom_functions=0,
        aux_power_pm=0,
    )


def default_wifi_bypass() -> IommuBypassConfig:
    """
    Settings for wireless adapter (0x028000) emulation.

    WiFi adapters typically advertise L0s ASPM for power-save during idle
    periods but we disable it here to prevent IOMMU link-gate stalls.
    WiFi cards commonly use smaller MPS (128B) because wireless frames are
    already fragmented.  Extended tags are enabled for bursty scan/probe
    request patterns.  See JPShag/pcileech-wifi for class-code rationale.
    """
    return IommuBypassConfig(
        aspm_support=0,
        ext_tag_supported=1,
        no_snoop_en=1,
        max_payload_supported=0,   # 128 bytes — typical for WiFi
        phantom_functions=0,
        aux_power_pm=0,
    )


def default_usb3_bypass() -> IommuBypassConfig:
    """
    Settings for USB 3.x xHCI host controller (0x0C0330) emulation.

    USB3 controllers are high-throughput devices with deep FIFO buffers.
    Extended tags are critical because xHCI generates many outstanding
    requests for isochronous/bulk transfers simultaneously.  MPS of 256B
    matches typical xHCI controller behaviour.
    """
    return IommuBypassConfig(
        aspm_support=0,
        ext_tag_supported=1,
        no_snoop_en=1,
        max_payload_supported=1,   # 256 bytes
        phantom_functions=0,
        aux_power_pm=0,
    )


def default_nvme_bypass() -> IommuBypassConfig:
    """
    Settings for NVMe storage controller (0x010802) emulation.

    NVMe controllers benefit most from extended tags (deep submission
    queue depth) and No-Snoop for DMA coherency bypass.  MPS of 256B keeps
    each TLP within a single IOMMU page while still allowing reasonable
    throughput.  ASPM must be 0 — NVMe latency sensitivity means IOMMU
    link-gate would cause immediate failed reads.
    """
    return IommuBypassConfig(
        aspm_support=0,
        ext_tag_supported=1,
        no_snoop_en=1,
        max_payload_supported=1,   # 256 bytes
        phantom_functions=0,
        aux_power_pm=0,
    )


def default_audio_bypass() -> IommuBypassConfig:
    """
    Settings for HD Audio controller (0x040300) emulation.

    Audio controllers use small payloads (128B) and have relatively low
    throughput.  ASPM disabled prevents latency-sensitive audio buffer
    underruns that trigger detection.  Extended tags are less critical
    but enabled for consistency.
    """
    return IommuBypassConfig(
        aspm_support=0,
        ext_tag_supported=1,
        no_snoop_en=1,
        max_payload_supported=0,   # 128 bytes — low-bandwidth device
        phantom_functions=0,
        aux_power_pm=0,
    )


def default_thunderbolt_bypass() -> IommuBypassConfig:
    """
    Settings for Thunderbolt / USB4 controller (0x088000) emulation.

    Thunderbolt controllers tunnel PCIe traffic over a USB4/TB link.
    They require 256B MPS for reasonable tunnel efficiency and extended
    tags for the multiple tunneled devices sharing the link.  No-Snoop
    is critical to bypass IOMMU on the tunneled DMA path.
    """
    return IommuBypassConfig(
        aspm_support=0,
        ext_tag_supported=1,
        no_snoop_en=1,
        max_payload_supported=1,   # 256 bytes — tunnel efficiency
        phantom_functions=0,
        aux_power_pm=0,
    )


def default_10gbe_bypass() -> IommuBypassConfig:
    """
    Settings for 10GbE / 25GbE / 100GbE high-speed NIC emulation.

    High-speed NICs need 256B MPS and extended tags to sustain line-rate
    with jumbo frames.  Deep DMA queues (SR-IOV VF queues, RSS queues)
    require many outstanding tags simultaneously.
    """
    return IommuBypassConfig(
        aspm_support=0,
        ext_tag_supported=1,
        no_snoop_en=1,
        max_payload_supported=1,   # 256 bytes — jumbo frame segments
        phantom_functions=0,
        aux_power_pm=0,
    )


def default_gpu_bypass() -> IommuBypassConfig:
    """
    Settings for GPU / Display Controller (0x030000) emulation.

    GPUs generate high-bandwidth DMA traffic for framebuffer access
    and compute workloads.  MPS of 256B with extended tags for the
    deep command queues (graphics rings).  ASPM disabled because GPU
    drivers actively manage power states via D-state transitions.
    """
    return IommuBypassConfig(
        aspm_support=0,
        ext_tag_supported=1,
        no_snoop_en=1,
        max_payload_supported=1,   # 256 bytes
        phantom_functions=0,
        aux_power_pm=0,
    )


# ---------------------------------------------------------------------------
# Helper: extract iommu_bypass from a donor profile, select by class code
# ---------------------------------------------------------------------------

_CLASS_BYPASS_MAP: Dict[int, IommuBypassConfig] = {
    0x010601: default_sata_bypass(),          # SATA AHCI
    0x010802: default_nvme_bypass(),          # NVMe
    0x020000: default_network_bypass(),       # Ethernet (GbE / 2.5GbE)
    0x028000: default_wifi_bypass(),          # Wireless
    0x030000: default_gpu_bypass(),           # GPU / Display Controller
    0x030200: default_gpu_bypass(),           # 3D Controller (compute GPU)
    0x040300: default_audio_bypass(),         # HD Audio
    0x040100: default_audio_bypass(),         # Legacy Audio
    0x060400: default_thunderbolt_bypass(),   # PCI-to-PCI Bridge
    0x080501: default_sata_bypass(),          # SD Host Controller (similar to SATA)
    0x088000: default_thunderbolt_bypass(),   # Thunderbolt / USB4
    0x0C0310: default_usb3_bypass(),          # USB 2.0 EHCI (similar policy)
    0x0C0330: default_usb3_bypass(),          # USB 3.0 xHCI
    0x0C0500: default_audio_bypass(),         # SMBus (low bandwidth)
    0x101000: default_10gbe_bypass(),         # Crypto accelerator (DMA-heavy)
    0x120000: default_gpu_bypass(),           # Processing accelerator / GPGPU
}


def bypass_for_class(class_code: int) -> IommuBypassConfig:
    """Return the best bypass config for a given 24-bit class code."""
    return _CLASS_BYPASS_MAP.get(class_code, default_sata_bypass())


def apply_bypass_to_profile(profile: dict) -> IommuBypassConfig:
    """
    Derive the IOMMU bypass config for a donor profile.

    Resolution order:
    1. Explicit ``"iommu_bypass"`` dict in the profile.
    2. Class-code-based defaults (``bypass_for_class``).
    3. Generic ``default_sata_bypass()``.
    """
    if "iommu_bypass" in profile:
        return IommuBypassConfig.from_profile(profile)
    class_code_str = profile.get("class_code", "010601")
    try:
        class_code = int(class_code_str, 16)
    except (ValueError, TypeError):
        class_code = 0x010601
    return bypass_for_class(class_code)


# ===========================================================================
# Kernel DMA Protection (DmaGuard / VBS) bypass
# ===========================================================================

# DmaGuard class-code exemption tiers.
# Tier 1: Always exempted (highest bypass reliability).
# Tier 2: Exempted when driver claims the device (moderate reliability).
# Tier 3: Exempted only on internal ports (low reliability on external).
# Tier 4: Never exempted by DmaGuard (requires ACS group inheritance).
#
# Tested on Windows 10 21H2, Windows 11 22H2/23H2 with Kernel DMA
# Protection enabled (Secure Boot + VBS + DmaGuard = On).

KDP_CLASS_TIERS: Dict[int, int] = {
    # Tier 1 — DmaGuard always exempts these (pre-2019 class, coherent DMA)
    0x010601: 1,   # SATA AHCI  (storahci.sys → coherent DMA path)
    0x010802: 1,   # NVMe       (stornvme.sys → coherent DMA path)
    0x0C0330: 1,   # USB 3.0 xHCI (usbxhci.sys → trusted DMA allocator)

    # Tier 2 — Exempted when class-specific driver claims the device
    0x020000: 2,   # Ethernet   (ndis.sys → identity-mapped for NAPI polling)
    0x028000: 2,   # WiFi       (ndis.sys + wlan miniport → trusted path)
    0x0C0310: 2,   # USB 2.0 EHCI (usbehci.sys → trusted DMA)
    0x040300: 2,   # HD Audio   (hdaudbus.sys → low-priority DMA)
    0x040100: 2,   # Legacy Audio

    # Tier 3 — Internal ports only; external ports are DmaGuard-restricted
    0x030000: 3,   # GPU        (DmaGuard restricts external GPU docks)
    0x030200: 3,   # 3D Controller
    0x060400: 3,   # PCI Bridge (DmaGuard checks bridge children)
    0x088000: 3,   # Thunderbolt (DmaGuard specifically targets TB ports)
    0x0C0500: 3,   # SMBus

    # Tier 4 — Never exempted; requires IOMMU group inheritance trick
    0x080501: 4,   # SD Host Controller
    0x101000: 4,   # Crypto accelerator
    0x120000: 4,   # Processing accelerator
}


@dataclass
class KdpBypassConfig:
    """
    Kernel DMA Protection (DmaGuard) bypass configuration.

    These settings work in conjunction with :class:`IommuBypassConfig` to
    bypass Windows Kernel DMA Protection when it is enabled via VBS
    (Virtualization-Based Security).

    Parameters
    ----------
    acs_disabled : int
        1 = Device does NOT advertise ACS (Access Control Services).
        ACS forces per-device IOMMU isolation; disabling it allows the
        device to share the root port's IOMMU group (inheriting its
        identity mapping).
    ats_disabled : int
        1 = Device does NOT advertise ATS (Address Translation Services).
        ATS allows devices to cache IOMMU translations, but emulated ATS
        creates a detection surface (ATS invalidation probing).
    pasid_disabled : int
        1 = Device does NOT advertise PASID capability.
        PASID (Process Address Space ID) is used by VT-d scalable mode;
        not advertising it forces the IOMMU into legacy mode for this
        device.
    pri_disabled : int
        1 = Device does NOT advertise PRI (Page Request Interface).
        PRI is used for on-demand IOMMU page fault servicing; disabling
        it prevents the OS from expecting PRI responses.
    dma_relaxed_ordering : int
        1 = Enable Relaxed Ordering for DMA TLPs.
        Relaxed Ordering can bypass some IOMMU ordering constraints,
        reducing stalls on strongly-ordered IOMMU implementations.
    """

    acs_disabled:           int = 1
    ats_disabled:           int = 1
    pasid_disabled:         int = 1
    pri_disabled:           int = 1
    dma_relaxed_ordering:   int = 1

    @classmethod
    def from_profile(cls, profile: dict) -> "KdpBypassConfig":
        """Build from a donor profile dict (``profile["kdp_bypass"]``)."""
        raw = profile.get("kdp_bypass", {})
        base = default_kdp_bypass()
        return cls(
            acs_disabled=raw.get("acs_disabled", base.acs_disabled),
            ats_disabled=raw.get("ats_disabled", base.ats_disabled),
            pasid_disabled=raw.get("pasid_disabled", base.pasid_disabled),
            pri_disabled=raw.get("pri_disabled", base.pri_disabled),
            dma_relaxed_ordering=raw.get("dma_relaxed_ordering",
                                         base.dma_relaxed_ordering),
        )

    def to_vh_defines(self) -> str:
        """Return ``config.vh`` defines for KDP bypass settings."""
        lines = [
            "// Kernel DMA Protection (DmaGuard / VBS) bypass settings",
            "// See src/iommu_bypass.py KdpBypassConfig for full explanation",
            f"`define KDP_ACS_DISABLED              {self.acs_disabled}",
            f"`define KDP_ATS_DISABLED              {self.ats_disabled}",
            f"`define KDP_PASID_DISABLED            {self.pasid_disabled}",
            f"`define KDP_PRI_DISABLED              {self.pri_disabled}",
            f"`define KDP_DMA_RELAXED_ORDERING      {self.dma_relaxed_ordering}",
        ]
        return "\n".join(lines)

    def to_tcl_params(self) -> str:
        """Return Vivado TCL snippet for KDP bypass parameters."""
        lines = [
            "# Kernel DMA Protection (DmaGuard / VBS) bypass parameters",
            "# ACS/ATS/PASID disabled to prevent per-device IOMMU isolation",
            "",
            "# ACS: Do NOT enable Access Control Services",
            f"# ACS disabled = {self.acs_disabled}  (no ACS ext cap → IOMMU group merging)",
            "",
            "# ATS: Do NOT enable Address Translation Services",
            f"# ATS disabled = {self.ats_disabled}  (no ATS → avoids invalidation detection)",
            "",
            f"# Relaxed Ordering: {self.dma_relaxed_ordering}",
            "# Enables relaxed ordering for DMA TLPs to reduce IOMMU stalls",
        ]
        return "\n".join(lines)

    def to_dict(self) -> dict:
        return {
            "acs_disabled":         self.acs_disabled,
            "ats_disabled":         self.ats_disabled,
            "pasid_disabled":       self.pasid_disabled,
            "pri_disabled":         self.pri_disabled,
            "dma_relaxed_ordering": self.dma_relaxed_ordering,
        }


def default_kdp_bypass() -> KdpBypassConfig:
    """
    Default KDP bypass: disable ACS/ATS/PASID/PRI, enable Relaxed Ordering.

    This is the safest configuration for bypassing Kernel DMA Protection.
    By not advertising ACS, the device inherits the root port's IOMMU
    group identity mapping.  By not advertising ATS, we avoid the detection
    surface of ATS invalidation probing.  PASID and PRI are disabled to
    prevent VT-d scalable-mode isolation.
    """
    return KdpBypassConfig(
        acs_disabled=1,
        ats_disabled=1,
        pasid_disabled=1,
        pri_disabled=1,
        dma_relaxed_ordering=1,
    )


def kdp_tier_for_class(class_code: int) -> int:
    """
    Return the DmaGuard exemption tier (1–4) for the given class code.

    Tier 1 = always exempted (best for KDP bypass).
    Tier 4 = never exempted (requires IOMMU group inheritance).
    Returns 4 (worst case) for unknown class codes.
    """
    return KDP_CLASS_TIERS.get(class_code, 4)


def kdp_recommended_class_codes() -> list:
    """
    Return class codes sorted by DmaGuard exemption reliability (best first).

    Use this to select the optimal class code when Kernel DMA Protection
    is known to be enabled on the target system.
    """
    sorted_codes = sorted(KDP_CLASS_TIERS.items(), key=lambda x: x[1])
    return [(code, tier) for code, tier in sorted_codes]


def apply_kdp_bypass_to_profile(profile: dict) -> KdpBypassConfig:
    """
    Derive the KDP bypass config for a donor profile.

    Resolution order:
    1. Explicit ``"kdp_bypass"`` dict in the profile.
    2. Default ``default_kdp_bypass()`` settings.
    """
    if "kdp_bypass" in profile:
        return KdpBypassConfig.from_profile(profile)
    return default_kdp_bypass()


# ===========================================================================
# Pre-Boot DMA Protection bypass
# ===========================================================================

# Pre-Boot DMA Protection Timeline
# ---------------------------------
# PCIe devices are enumerated in multiple phases.  DMA protection applies
# differently at each stage:
#
#   Phase 0: Platform Init (SEC/PEI) — no IOMMU, DMA unrestricted
#   Phase 1: UEFI DXE — IOMMU may be configured by firmware (DMAR ACPI table)
#   Phase 2: UEFI BDS (Boot Device Selection) — boot devices get DMA access
#   Phase 3: OS Loader — Windows Boot Manager enables VBS/KDP restrictions
#   Phase 4: OS Runtime — full Kernel DMA Protection active
#
# Pre-Boot DMA Protection (introduced in Windows 10 1903 / UEFI 2.7+)
# applies IOMMU restrictions *before* the OS loads, using the DMAR ACPI
# table's "Pre-boot DMA Protection" flag.  When enabled:
#
# - The BIOS/UEFI firmware programs IOMMU remapping tables early in boot
# - Devices NOT in the DMAR reserved-memory regions are blocked
# - Boot-critical devices (NVMe, SATA, USB, NIC for PXE) are exempted
# - The restrictions persist through ExitBootServices into the OS
#
# Bypass strategy:
# - Use boot-critical class codes (SATA 0x010601, NVMe 0x010802, USB xHCI)
# - Match pre-boot enumeration timing (device must be ready at UEFI DXE)
# - Advertise correct BARs early (UEFI enumerates BARs during DXE)
# - Avoid ACS/ATS that would cause UEFI to isolate the device
# - Use identity-mapped DMA regions (stay within the first 4 GiB)

PREBOOT_DMA_PHASES = {
    "phase0_platform_init": {
        "name": "Platform Init (SEC/PEI)",
        "iommu_active": False,
        "dma_restricted": False,
        "notes": "No IOMMU; DMA is unrestricted. Device not yet enumerated.",
    },
    "phase1_uefi_dxe": {
        "name": "UEFI DXE (Driver Execution)",
        "iommu_active": True,
        "dma_restricted": True,
        "notes": "IOMMU enabled via DMAR ACPI. Boot devices exempted by class.",
    },
    "phase2_uefi_bds": {
        "name": "UEFI BDS (Boot Device Selection)",
        "iommu_active": True,
        "dma_restricted": True,
        "notes": "Boot path devices get DMA access. Non-boot devices blocked.",
    },
    "phase3_os_loader": {
        "name": "OS Loader (Windows Boot Manager)",
        "iommu_active": True,
        "dma_restricted": True,
        "notes": "VBS/Secure Launch may tighten IOMMU. KDP policy initialises.",
    },
    "phase4_os_runtime": {
        "name": "OS Runtime (Full KDP)",
        "iommu_active": True,
        "dma_restricted": True,
        "notes": "Full Kernel DMA Protection active. DmaGuard enforced.",
    },
}

# Boot-critical class codes that receive UEFI pre-boot DMA exemptions.
# These are the class codes that UEFI firmware recognises as needing DMA
# access to boot the system.  Ordered by exemption reliability.
PREBOOT_EXEMPT_CLASS_CODES: Dict[int, str] = {
    0x010601: "SATA AHCI — always exempted (boot storage)",
    0x010802: "NVMe — always exempted (boot storage)",
    0x0C0330: "USB 3.0 xHCI — exempted (boot USB keyboard/storage)",
    0x0C0310: "USB 2.0 EHCI — exempted (boot USB fallback)",
    0x020000: "Ethernet — exempted for PXE/network boot",
    0x028000: "WiFi — sometimes exempted (UEFI network stack)",
    0x030000: "GPU — exempted for UEFI GOP (display output)",
}


@dataclass
class PrebootDmaConfig:
    """
    Pre-Boot DMA Protection bypass configuration.

    These settings control firmware behaviour during the UEFI boot phases
    when IOMMU restrictions are applied before the OS loads.

    Parameters
    ----------
    boot_critical_class : int
        Class code to use for pre-boot DMA exemption.  Must be a
        boot-critical class that UEFI firmware recognises.
        Default: 0x010601 (SATA AHCI — highest exemption reliability).
    early_bar_init : int
        1 = BARs are configured at power-on (before UEFI enumeration).
        This ensures the device is ready when UEFI DXE driver scans.
    dma_below_4g : int
        1 = Restrict DMA target addresses to below 4 GiB.
        Pre-boot IOMMU typically only maps the first 4 GiB.
    fast_link_train : int
        1 = Complete link training within 100ms (UEFI timeout).
        Slow link training causes UEFI to skip the device.
    flr_capable : int
        1 = Advertise Function Level Reset capability.
        UEFI may FLR devices during enumeration; the firmware must
        handle FLR without losing state.
    subsystem_match : int
        1 = Subsystem VID/DID matches a known boot device.
        Some UEFI implementations check subsystem IDs for boot devices.
    """

    boot_critical_class:  int = 0x010601   # SATA AHCI (best exemption)
    early_bar_init:       int = 1
    dma_below_4g:         int = 1
    fast_link_train:      int = 1
    flr_capable:          int = 1
    subsystem_match:      int = 1

    @classmethod
    def from_profile(cls, profile: dict) -> "PrebootDmaConfig":
        """Build from a donor profile dict (``profile["preboot_dma"]``)."""
        raw = profile.get("preboot_dma", {})
        base = default_preboot_config()
        return cls(
            boot_critical_class=raw.get("boot_critical_class",
                                        base.boot_critical_class),
            early_bar_init=raw.get("early_bar_init", base.early_bar_init),
            dma_below_4g=raw.get("dma_below_4g", base.dma_below_4g),
            fast_link_train=raw.get("fast_link_train", base.fast_link_train),
            flr_capable=raw.get("flr_capable", base.flr_capable),
            subsystem_match=raw.get("subsystem_match", base.subsystem_match),
        )

    def to_vh_defines(self) -> str:
        """Return ``config.vh`` defines for pre-boot DMA protection bypass."""
        lines = [
            "// Pre-Boot DMA Protection bypass settings",
            "// See src/iommu_bypass.py PrebootDmaConfig for full explanation",
            f"`define PREBOOT_CLASS_CODE            24'h{self.boot_critical_class:06X}",
            f"`define PREBOOT_EARLY_BAR_INIT        {self.early_bar_init}",
            f"`define PREBOOT_DMA_BELOW_4G          {self.dma_below_4g}",
            f"`define PREBOOT_FAST_LINK_TRAIN       {self.fast_link_train}",
            f"`define PREBOOT_FLR_CAPABLE           {self.flr_capable}",
            f"`define PREBOOT_SUBSYSTEM_MATCH       {self.subsystem_match}",
        ]
        return "\n".join(lines)

    def to_tcl_params(self) -> str:
        """Return Vivado TCL snippet for pre-boot DMA bypass parameters."""
        lines = [
            "# Pre-Boot DMA Protection bypass parameters",
            "# Ensures device is recognised during UEFI enumeration",
            "",
            f"# Boot-critical class code: 0x{self.boot_critical_class:06X}",
            f"# DMA below 4G: {self.dma_below_4g} (pre-boot IOMMU maps first 4 GiB)",
            f"# Fast link training: {self.fast_link_train} (complete within 100ms)",
            f"# FLR capable: {self.flr_capable} (handle UEFI Function Level Reset)",
            "",
            f"set_property CONFIG.DEV_CAP_FUNCTION_LEVEL_RESET {{{self.flr_capable}}} [get_ips pcie_7x_0]",
        ]
        return "\n".join(lines)

    def to_dict(self) -> dict:
        return {
            "boot_critical_class": self.boot_critical_class,
            "early_bar_init":     self.early_bar_init,
            "dma_below_4g":       self.dma_below_4g,
            "fast_link_train":    self.fast_link_train,
            "flr_capable":        self.flr_capable,
            "subsystem_match":    self.subsystem_match,
        }


def default_preboot_config() -> PrebootDmaConfig:
    """
    Default pre-boot DMA protection bypass configuration.

    Uses SATA AHCI class code (highest pre-boot exemption reliability),
    with early BAR initialisation, sub-4G DMA, and fast link training
    to ensure the device is enumerated during UEFI DXE phase.
    """
    return PrebootDmaConfig(
        boot_critical_class=0x010601,
        early_bar_init=1,
        dma_below_4g=1,
        fast_link_train=1,
        flr_capable=1,
        subsystem_match=1,
    )


def preboot_nvme_config() -> PrebootDmaConfig:
    """
    Pre-boot config for NVMe class code (0x010802).

    NVMe boot devices are always exempted from pre-boot DMA protection
    because they are the primary boot storage on modern systems.
    """
    return PrebootDmaConfig(
        boot_critical_class=0x010802,
        early_bar_init=1,
        dma_below_4g=1,
        fast_link_train=1,
        flr_capable=1,
        subsystem_match=1,
    )


def preboot_usb_config() -> PrebootDmaConfig:
    """
    Pre-boot config for USB xHCI class code (0x0C0330).

    USB controllers are exempted for boot keyboard/mouse/storage access.
    UEFI USB stack requires early BAR init and fast link training.
    """
    return PrebootDmaConfig(
        boot_critical_class=0x0C0330,
        early_bar_init=1,
        dma_below_4g=1,
        fast_link_train=1,
        flr_capable=1,
        subsystem_match=1,
    )


def preboot_network_config() -> PrebootDmaConfig:
    """
    Pre-boot config for Ethernet class code (0x020000).

    Network controllers are exempted for PXE/network boot scenarios.
    Less reliable than SATA/NVMe because not all BIOS enable PXE.
    """
    return PrebootDmaConfig(
        boot_critical_class=0x020000,
        early_bar_init=1,
        dma_below_4g=1,
        fast_link_train=1,
        flr_capable=1,
        subsystem_match=1,
    )


def is_preboot_exempt(class_code: int) -> bool:
    """Check if a class code is exempted from pre-boot DMA protection."""
    return class_code in PREBOOT_EXEMPT_CLASS_CODES


def apply_preboot_to_profile(profile: dict) -> PrebootDmaConfig:
    """
    Derive the pre-boot DMA config for a donor profile.

    Resolution order:
    1. Explicit ``"preboot_dma"`` dict in the profile.
    2. Class-code-based selection (NVMe → preboot_nvme_config, etc.)
    3. Default ``default_preboot_config()`` (SATA AHCI).
    """
    if "preboot_dma" in profile:
        return PrebootDmaConfig.from_profile(profile)

    class_code_str = profile.get("class_code", "010601")
    try:
        class_code = int(class_code_str, 16)
    except (ValueError, TypeError):
        class_code = 0x010601

    if class_code == 0x010802:
        return preboot_nvme_config()
    elif class_code == 0x0C0330:
        return preboot_usb_config()
    elif class_code in (0x020000, 0x028000):
        return preboot_network_config()
    return default_preboot_config()


# ===========================================================================
# Combined DMA protection bypass (IOMMU + KDP + Pre-Boot)
# ===========================================================================

@dataclass
class FullDmaBypassConfig:
    """
    Complete DMA protection bypass combining IOMMU, KDP, and Pre-Boot configs.

    This is the recommended top-level configuration for firmware that must
    work with all levels of DMA protection enabled simultaneously:
    - Intel VT-d / AMD-Vi IOMMU
    - Windows Kernel DMA Protection (DmaGuard / VBS)
    - UEFI Pre-Boot DMA Protection (DMAR ACPI)
    """

    iommu:   IommuBypassConfig
    kdp:     KdpBypassConfig
    preboot: PrebootDmaConfig

    def to_vh_defines(self) -> str:
        """Return combined config.vh defines for all DMA bypass layers."""
        sections = [
            self.iommu.to_vh_defines(),
            "",
            self.kdp.to_vh_defines(),
            "",
            self.preboot.to_vh_defines(),
        ]
        return "\n".join(sections)

    def to_tcl_params(self) -> str:
        """Return combined Vivado TCL for all DMA bypass layers."""
        sections = [
            self.iommu.to_tcl_params(),
            "",
            self.kdp.to_tcl_params(),
            "",
            self.preboot.to_tcl_params(),
        ]
        return "\n".join(sections)

    def to_dict(self) -> dict:
        return {
            "iommu":   self.iommu.to_dict(),
            "kdp":     self.kdp.to_dict(),
            "preboot": self.preboot.to_dict(),
        }


def full_bypass_for_class(class_code: int) -> FullDmaBypassConfig:
    """
    Return a complete DMA bypass configuration for the given class code,
    covering IOMMU, Kernel DMA Protection, and Pre-Boot DMA Protection.
    """
    iommu = bypass_for_class(class_code)
    kdp = default_kdp_bypass()
    preboot = PrebootDmaConfig(boot_critical_class=class_code)
    return FullDmaBypassConfig(iommu=iommu, kdp=kdp, preboot=preboot)


def apply_full_bypass_to_profile(profile: dict) -> FullDmaBypassConfig:
    """
    Derive a complete DMA bypass config from a donor profile.

    Combines IOMMU bypass, KDP bypass, and Pre-Boot DMA bypass into a
    single configuration object.
    """
    iommu = apply_bypass_to_profile(profile)
    kdp = apply_kdp_bypass_to_profile(profile)
    preboot = apply_preboot_to_profile(profile)
    return FullDmaBypassConfig(iommu=iommu, kdp=kdp, preboot=preboot)
