"""
Shadow PCIe configuration-space helpers.

Converts a 4 KiB donor config-space dump into a Xilinx .coe file for
pcileech_cfgspace.coe initialisation, and generates writemask tables that
control which config-space registers the host may modify post-enumeration.

Background (from DMA-CFW-Guide / HeavenFYouMissed guide)
---------------------------------------------------------
Simply replaying a static config-space dump is not enough for realistic
device emulation.  The host OS and anti-cheat drivers expect certain
registers to be *writable* (e.g. Command, Status, Cache Line Size) and
others to be *read-only* (Vendor/Device ID).  If every write attempt is
silently ignored, host-side status bits never clear and the device fails
driver initialisation or triggers detection heuristics.

The writemask table encodes which bits of each DWORD in the 4 KiB config
space may be written to.  A ``1`` bit in the mask means the firmware
allows writes; a ``0`` bit means the firmware returns the original ROM
value regardless of what the host writes.

Standard PCIe writemask rules (Type 0 Endpoint):
  - 0x00 (VID/DID):       fully read-only → mask 0x00000000
  - 0x04 (Command/Status): Command writable, Status auto-clear → mask 0x0000FFFF
  - 0x0C (CLS/Lat/HDR/BIST): CLS + LatTimer writable → mask 0x0000FFFF
  - 0x10–0x24 (BARs):     BAR sizing bits writable → mask ~(bar_size-1)
  - 0x30 (Expansion ROM):  enable bit writable → mask 0x00000001
  - 0x3C (IntLine/IntPin): IntLine writable → mask 0x000000FF
  - Everything else:       read-only → mask 0x00000000

See also: pcileech-fpga ``pcileech_pcie_cfg_a7.sv`` writemask logic,
          JPShag/PCILeech-DMA-Firmware §3 (Advanced Config & Interrupts).
"""

from pathlib import Path
from typing import Dict, List, Optional

SHADOW_CONFIG_SIZE = 4096

# ---- Writemask defaults for a PCIe Type 0 Endpoint (DWORD index → mask) ----
# These cover the first 64 bytes (16 DWORDs) of config space; all remaining
# DWORDs default to 0x00000000 (read-only) unless overridden.
#
# Reference: PCIe Base Spec 3.0 §7.5 (Type 0 Configuration Space Header)
# Cross-checked against pcileech_pcie_cfg_a7.sv status-clear logic:
#   cfg_mgmt_di = {16'hFF00, 16'h0007}  (Status W1C all, Command BME+Mem+IO)
_DEFAULT_WRITEMASK: Dict[int, int] = {
    # [0x04] Command (lower 16b) + Status (upper 16b)
    # Command writable bits: IO(0), Memory(1), BME(2), ParityResp(6), SERR(8), INTxDis(10)
    # Status W1C bits: MasterDataParity(24), SigTargetAbort(27), RecTargetAbort(28),
    #                  RecMasterAbort(29), SigSystemError(30), DetParityError(31)
    0x01: 0xF9000547,
    # [0x0C] Cache Line Size + Latency Timer (lower 16b writable)
    0x03: 0x0000FFFF,
    # [0x30] Expansion ROM Base (enable bit only)
    0x0C: 0x00000001,
    # [0x3C] Interrupt Line (lower 8b writable); Interrupt Pin read-only
    0x0F: 0x000000FF,
}


def _pcie_capability_writemask(cap_offset: int = 0x60) -> Dict[int, int]:
    """
    Return per-DWORD writemask entries for PCIe capability registers.

    The host OS writes to Device Control (MPS/MRRS negotiation), Link Control
    (ASPM, RCB, Common Clock), and Device Control 2 (completion timeout)
    during device initialisation.  If these writes are silently ignored,
    the device fails driver init or triggers detection.

    Register layout (relative to cap_offset, PCIe Capability Type 0x10):
      +0x00  Cap ID + Next Ptr          — read-only
      +0x02  PCIe Capabilities          — read-only
      +0x04  Device Capabilities        — read-only
      +0x08  Device Control / Status    — Control is writable [15:0]
      +0x0C  Link Capabilities          — read-only
      +0x10  Link Control / Status      — Control is writable [15:0]
      +0x14  Slot Capabilities          — read-only (endpoint has no slot)
      +0x18  Slot Control / Status      — read-only for endpoints
      +0x24  Device Capabilities 2      — read-only
      +0x28  Device Control 2 / Status 2— Control is writable [15:0]
      +0x2C  Link Capabilities 2        — read-only
      +0x30  Link Control 2 / Status 2  — Control is writable [15:0]

    References:
      - HeavenFYouMissed guide (writemask inconsistencies section)
      - JPShag/PCILeech-DMA-Firmware §8.1 (PCIe parameter emulation)
      - PCIe Base Spec 3.0 §7.8
    """
    masks: Dict[int, int] = {}
    base_dw = cap_offset // 4

    # Device Control (offset +0x08, DWORD = base + 2)
    masks[base_dw + 2] = 0x0000FFFF   # Device Control [15:0] writable
    # Link Control (offset +0x10, DWORD = base + 4)
    masks[base_dw + 4] = 0x0000FFFF   # Link Control [15:0] writable
    # Device Control 2 (offset +0x28, DWORD = base + 10)
    masks[base_dw + 10] = 0x0000FFFF  # Device Control 2 [15:0] writable
    # Link Control 2 (offset +0x30, DWORD = base + 12)
    masks[base_dw + 12] = 0x0000FFFF  # Link Control 2 [15:0] writable

    return masks


def _pm_capability_writemask(cap_offset: int = 0x40) -> Dict[int, int]:
    """
    Return per-DWORD writemask entries for Power Management capability.

    PM Control/Status register (offset +0x04) has writable fields:
      - PowerState [1:0], PME_En [8], Data_Select [12:9]

    References:
      - PCI PM Spec §3.2.4
      - JPShag §8.3 (power management emulation)
    """
    base_dw = cap_offset // 4
    return {
        base_dw + 1: 0x00001F03,  # PM Control: PowerState + PME_En + Data_Select
    }


def _msi_capability_writemask(cap_offset: int = 0x50) -> Dict[int, int]:
    """
    Return per-DWORD writemask entries for MSI capability.

    Message Control (offset +0x02) has writable fields:
      - MSI Enable [0], Multiple Message Enable [6:4]
    Message Address/Data registers are fully writable by the host.

    MSI Message Address format (bits [19:12] = Destination ID for CPU affinity):
      - Bits [31:20]: Fixed interrupt redirection hint (0xFEE)
      - Bits [19:12]: Destination ID (CPU affinity targeting)
      - Bits [11:4]:  Reserved
      - Bits [3]:     Redirection hint
      - Bits [2]:     Destination mode (0=physical, 1=logical)
      - Bits [1:0]:   Reserved (must be 0 for DWORD alignment)

    By making bits [19:12] writable, we allow the OS to steer interrupts
    to specific CPU cores for multi-core stealth and load balancing.

    References:
      - PCI Spec §6.8.1
      - Intel 64 and IA-32 Architectures Software Developer's Manual Vol 3A
        §10.11 (Message Signaled Interrupts)
      - JPShag §8.3 (interrupt emulation)
      - IMPROVEMENT_ANALYSIS.md §1.1 (Interrupt Affinity Masking)
    """
    base_dw = cap_offset // 4
    return {
        base_dw + 0: 0x00710000,  # Message Control bits [16+0], [16+4:16+6]
        base_dw + 1: 0xFFFFFFC0,  # Message Address: allow Dest ID [19:12] + RH/DM [3:2]
        base_dw + 2: 0x0000FFFF,  # Message Data [15:0]
    }


def _msix_capability_writemask(cap_offset: int = 0xB0) -> Dict[int, int]:
    """
    Return per-DWORD writemask entries for MSI-X capability.

    MSI-X Message Control (offset +0x02) has writable fields:
      - MSI-X Enable [15], Function Mask [14]
    MSI-X Table and PBA offsets are read-only (set at design time).

    The MSI-X Table itself lives in BAR space (not config space), but the
    Message Control register in config space must be writable so the host
    can enable/disable MSI-X and set the function mask.

    References:
      - PCI Spec §6.8.2 (MSI-X)
      - JPShag §9 (MSI-X configuration)
      - pcileech-fpga pcileech_pcie_cfg_a7.sv MSI-X handling
    """
    base_dw = cap_offset // 4
    return {
        # Message Control: bits [30:31] of the DWORD (MSI-X Enable + Function Mask)
        # Since Message Control is at offset+0x02, it's in the upper 16 bits of base_dw
        base_dw + 0: 0xC0000000,   # Enable [31] + Function Mask [30]
    }


def _aer_capability_writemask(cap_offset: int = 0x100) -> Dict[int, int]:
    """
    Return per-DWORD writemask entries for AER (Advanced Error Reporting)
    extended capability.

    AER registers that accept host writes (PCIe Base Spec §7.10):
      +0x04  Uncorrectable Error Status  — W1C (write-1-to-clear)
      +0x08  Uncorrectable Error Mask    — RW
      +0x0C  Uncorrectable Error Severity — RW
      +0x10  Correctable Error Status    — W1C
      +0x14  Correctable Error Mask      — RW
      +0x18  Advanced Error Capabilities — RW (ECRC enable bits)
      +0x1C  Header Log (4 DWORDs)      — RO
      +0x2C  Root Error Command          — RW (for Root Ports only; N/A for endpoints)

    For endpoint emulation we need Status (W1C) and Mask/Severity/Capabilities
    registers to be writable so the host driver can configure error reporting.

    References:
      - PCIe Base Spec 3.0 §7.10 (AER Extended Capability)
      - HeavenFYouMissed guide (extended capability emulation)
    """
    base_dw = cap_offset // 4
    return {
        base_dw + 1: 0xFFFFFFFF,   # Uncorrectable Error Status (W1C)
        base_dw + 2: 0xFFFFFFFF,   # Uncorrectable Error Mask (RW)
        base_dw + 3: 0xFFFFFFFF,   # Uncorrectable Error Severity (RW)
        base_dw + 4: 0xFFFFFFFF,   # Correctable Error Status (W1C)
        base_dw + 5: 0xFFFFFFFF,   # Correctable Error Mask (RW)
        base_dw + 6: 0x000000E0,   # AER Capabilities: ECRC Gen/Chk Enable + Cap
    }


def _ltr_capability_writemask(cap_offset: int = 0x250) -> Dict[int, int]:
    """
    Return per-DWORD writemask entries for LTR (Latency Tolerance Reporting)
    extended capability.

    LTR Max Snoop/No-Snoop Latency registers (offset +0x04) are writable
    by the host to set latency requirements.

    References:
      - PCIe Base Spec 3.0 §7.25 (LTR Extended Capability)
    """
    base_dw = cap_offset // 4
    return {
        base_dw + 1: 0xFFFFFFFF,   # Max Snoop Latency [15:0] + Max No-Snoop [31:16]
    }


def _l1ss_capability_writemask(cap_offset: int = 0x260) -> Dict[int, int]:
    """
    Return per-DWORD writemask entries for L1 Sub-States extended capability.

    L1SS Control 1 (offset +0x08) and Control 2 (offset +0x0C) are writable.

    References:
      - PCIe Base Spec 4.0 §7.8.3.3 (L1 PM Substates)
    """
    base_dw = cap_offset // 4
    return {
        base_dw + 2: 0x000000FF,   # L1SS Control 1: Enable bits [3:0] + CM/T_POWER [7:4]
        base_dw + 3: 0x000000FF,   # L1SS Control 2: T_POWER_ON [7:0]
    }


def _acs_capability_writemask(cap_offset: int = 0x140) -> Dict[int, int]:
    """
    Return per-DWORD writemask entries for ACS (Access Control Services)
    extended capability.

    ACS Control register (offset +0x06) has writable fields:
      - ACS Source Validation Enable [0]
      - ACS Translation Blocking Enable [1]
      - ACS P2P Request Redirect Enable [2]
      - ACS P2P Completion Redirect Enable [3]
      - ACS Upstream Forwarding Enable [4]
      - ACS P2P Egress Control Enable [5]
      - ACS Direct Translated P2P Enable [6]

    For KDP bypass, ACS is typically *not* advertised (to avoid per-device
    IOMMU isolation).  But when ACS is present (e.g., in a real donor
    config space), the control register must be writable.

    References:
      - PCIe Base Spec 3.0 §7.16 (ACS Extended Capability)
      - Kernel DMA Protection design docs (ACS isolation enforcement)
    """
    base_dw = cap_offset // 4
    return {
        # ACS Control is at offset +0x06 (upper 16 bits of DWORD at +0x04)
        base_dw + 1: 0x007F0000,   # ACS Control: bits [22:16] (7 enable bits)
    }


def _ats_capability_writemask(cap_offset: int = 0x150) -> Dict[int, int]:
    """
    Return per-DWORD writemask entries for ATS (Address Translation Services)
    extended capability.

    ATS Control register (offset +0x06) has writable fields:
      - ATS Enable [15] — enables ATS for this function
      - Smallest Translation Unit (STU) [4:0] — page size hint

    For KDP bypass, ATS is typically *not* advertised (to avoid the
    detection surface of ATS invalidation probing).  When ATS is present,
    the Control register must be writable so the host can enable/disable it.

    References:
      - PCIe Base Spec 3.0 §10.5 (ATS Capability)
      - IOMMU Spec §2.4 (ATS Invalidation)
    """
    base_dw = cap_offset // 4
    return {
        # ATS Control is at offset +0x06 (upper 16 bits of DWORD at +0x04)
        base_dw + 1: 0x801F0000,   # ATS Enable [31] + STU [20:16]
    }


def _pasid_capability_writemask(cap_offset: int = 0x160) -> Dict[int, int]:
    """
    Return per-DWORD writemask entries for PASID extended capability.

    PASID Control register (offset +0x06) has writable fields:
      - PASID Enable [0]
      - Execute Permission Enable [1]
      - Privileged Mode Enable [2]

    References:
      - PCIe Base Spec 4.0 §6.20 (PASID Extended Capability)
    """
    base_dw = cap_offset // 4
    return {
        # PASID Control is at offset +0x06 (upper 16 bits of DWORD at +0x04)
        base_dw + 1: 0x00070000,   # PASID Enable + ExecPerm + PrivMode
    }


def _pri_capability_writemask(cap_offset: int = 0x170) -> Dict[int, int]:
    """
    Return per-DWORD writemask entries for PRI (Page Request Interface)
    extended capability.

    PRI Control register (offset +0x04):
      - PRI Enable [0]
      - PRI Reset [1]
    PRI Status register (offset +0x06):
      - Response Failure [0] (W1C)
      - Unexpected Page Request Group Index [1] (W1C)
      - Stopped [8] (RO)

    References:
      - PCIe Base Spec 4.0 §6.20.2 (PRI Extended Capability)
    """
    base_dw = cap_offset // 4
    return {
        # PRI Control [15:0] + Status [31:16] — Control writable, Status W1C
        base_dw + 1: 0x00030003,   # Control: Enable+Reset; Status: W1C bits
        base_dw + 2: 0xFFFFFFFF,   # Outstanding Page Request Capacity (RW for sizing)
    }


def read_shadow_config_bytes(path: Path) -> bytes:
    """Read and validate a 4 KiB config-space dump from *path*."""
    data = path.read_bytes()
    if len(data) != SHADOW_CONFIG_SIZE:
        raise ValueError(
            f"Shadow config must be {SHADOW_CONFIG_SIZE} bytes, got {len(data)} bytes"
        )
    return data


def shadow_config_to_words(data: bytes, endianness: str = "little") -> List[int]:
    """Convert raw config-space bytes to 32-bit words."""
    if endianness not in ("little", "big"):
        raise ValueError("Endianness must be 'little' or 'big'")
    words = []
    for i in range(0, len(data), 4):
        words.append(int.from_bytes(data[i:i + 4], endianness))
    return words


def format_coe(words: List[int]) -> str:
    """Format 32-bit words into Xilinx COE format (hex, radix 16)."""
    lines = [
        "memory_initialization_radix=16;",
        "memory_initialization_vector=",
    ]
    for i in range(0, len(words), 8):
        chunk = ", ".join(f"{w:08X}" for w in words[i:i + 8])
        terminator = "," if i + 8 < len(words) else ";"
        lines.append(f"  {chunk}{terminator}")
    return "\n".join(lines)


def shadow_config_to_coe(data: bytes, endianness: str = "little") -> str:
    """Convert raw config-space bytes into COE format."""
    return format_coe(shadow_config_to_words(data, endianness))


# ---------------------------------------------------------------------------
# Writemask generation
# ---------------------------------------------------------------------------

def generate_writemask(
    bar_sizes: Optional[Dict[int, int]] = None,
    extra_masks: Optional[Dict[int, int]] = None,
    cap_pcie_offset: Optional[int] = None,
    cap_pm_offset: Optional[int] = None,
    cap_msi_offset: Optional[int] = None,
    cap_msix_offset: Optional[int] = None,
    cap_aer_offset: Optional[int] = None,
    cap_ltr_offset: Optional[int] = None,
    cap_l1ss_offset: Optional[int] = None,
    cap_acs_offset: Optional[int] = None,
    cap_ats_offset: Optional[int] = None,
    cap_pasid_offset: Optional[int] = None,
    cap_pri_offset: Optional[int] = None,
) -> List[int]:
    """
    Generate a 1024-entry (4 KiB) writemask table for a PCIe Type 0 endpoint.

    Each entry corresponds to one DWORD in the config space.  A ``1`` bit
    means the host is permitted to write that bit; a ``0`` bit means the
    firmware always returns the ROM value.

    Parameters
    ----------
    bar_sizes : dict[int, int], optional
        Mapping of BAR index (0–5) → size in bytes.  The writemask for
        each BAR is set to ``~(size - 1) & 0xFFFFFFFF`` so the host can
        detect the BAR's address-decode granularity.
        Default: ``{0: 4096}`` (single 4 KiB BAR0).
    extra_masks : dict[int, int], optional
        Additional per-DWORD-index overrides.  Merged on top of the
        standard defaults and BAR masks.
    cap_pcie_offset : int, optional
        Byte offset of the PCIe Capability structure.  If provided, writable
        registers (Device Control, Link Control, etc.) are unmasked.
        Default: ``0x60`` (standard pcileech layout).
    cap_pm_offset : int, optional
        Byte offset of the Power Management Capability.
        Default: ``0x40``.
    cap_msi_offset : int, optional
        Byte offset of the MSI Capability.
        Default: ``0x50``.
    cap_msix_offset : int, optional
        Byte offset of the MSI-X Capability.  If None, MSI-X writemask
        is not applied (device doesn't have MSI-X).
    cap_aer_offset : int, optional
        Byte offset of the AER Extended Capability (usually ≥ 0x100).
        If None, AER writemask is not applied.
    cap_ltr_offset : int, optional
        Byte offset of the LTR Extended Capability.
        If None, LTR writemask is not applied.
    cap_l1ss_offset : int, optional
        Byte offset of the L1 Sub-States Extended Capability.
        If None, L1SS writemask is not applied.
    cap_acs_offset : int, optional
        Byte offset of the ACS Extended Capability.
        If None, ACS writemask is not applied.
        For KDP bypass, ACS is typically NOT advertised.
    cap_ats_offset : int, optional
        Byte offset of the ATS Extended Capability.
        If None, ATS writemask is not applied.
        For KDP bypass, ATS is typically NOT advertised.
    cap_pasid_offset : int, optional
        Byte offset of the PASID Extended Capability.
        If None, PASID writemask is not applied.
    cap_pri_offset : int, optional
        Byte offset of the PRI Extended Capability.
        If None, PRI writemask is not applied.

    Returns
    -------
    list[int]
        1024 32-bit mask values (one per DWORD in the 4 KiB space).
    """
    num_dwords = SHADOW_CONFIG_SIZE // 4
    mask = [0x00000000] * num_dwords

    # Apply standard Type 0 endpoint masks
    for dw_idx, mval in _DEFAULT_WRITEMASK.items():
        if dw_idx < num_dwords:
            mask[dw_idx] = mval

    # Apply BAR masks (BARs live at DWORD indices 4–9, i.e. offsets 0x10–0x24)
    if bar_sizes is None:
        bar_sizes = {0: 4096}
    for bar_idx, size in bar_sizes.items():
        if not (0 <= bar_idx <= 5):
            continue
        if size < 16 or (size & (size - 1)) != 0:
            continue  # skip invalid sizes
        dw_idx = 4 + bar_idx   # BAR0 → DWORD 4, BAR5 → DWORD 9
        mask[dw_idx] = (~(size - 1)) & 0xFFFFFFFF

    # Apply PCIe capability writemasks
    pcie_off = cap_pcie_offset if cap_pcie_offset is not None else 0x60
    for dw_idx, mval in _pcie_capability_writemask(pcie_off).items():
        if 0 <= dw_idx < num_dwords:
            mask[dw_idx] |= mval

    # Apply PM capability writemasks
    pm_off = cap_pm_offset if cap_pm_offset is not None else 0x40
    for dw_idx, mval in _pm_capability_writemask(pm_off).items():
        if 0 <= dw_idx < num_dwords:
            mask[dw_idx] |= mval

    # Apply MSI capability writemasks
    msi_off = cap_msi_offset if cap_msi_offset is not None else 0x50
    for dw_idx, mval in _msi_capability_writemask(msi_off).items():
        if 0 <= dw_idx < num_dwords:
            mask[dw_idx] |= mval

    # Apply MSI-X capability writemasks (if device supports MSI-X)
    if cap_msix_offset is not None:
        for dw_idx, mval in _msix_capability_writemask(cap_msix_offset).items():
            if 0 <= dw_idx < num_dwords:
                mask[dw_idx] |= mval

    # Apply AER extended capability writemasks (offset ≥ 0x100)
    if cap_aer_offset is not None:
        for dw_idx, mval in _aer_capability_writemask(cap_aer_offset).items():
            if 0 <= dw_idx < num_dwords:
                mask[dw_idx] |= mval

    # Apply LTR extended capability writemasks
    if cap_ltr_offset is not None:
        for dw_idx, mval in _ltr_capability_writemask(cap_ltr_offset).items():
            if 0 <= dw_idx < num_dwords:
                mask[dw_idx] |= mval

    # Apply L1SS extended capability writemasks
    if cap_l1ss_offset is not None:
        for dw_idx, mval in _l1ss_capability_writemask(cap_l1ss_offset).items():
            if 0 <= dw_idx < num_dwords:
                mask[dw_idx] |= mval

    # Apply ACS extended capability writemasks (KDP-related)
    if cap_acs_offset is not None:
        for dw_idx, mval in _acs_capability_writemask(cap_acs_offset).items():
            if 0 <= dw_idx < num_dwords:
                mask[dw_idx] |= mval

    # Apply ATS extended capability writemasks (KDP-related)
    if cap_ats_offset is not None:
        for dw_idx, mval in _ats_capability_writemask(cap_ats_offset).items():
            if 0 <= dw_idx < num_dwords:
                mask[dw_idx] |= mval

    # Apply PASID extended capability writemasks (KDP-related)
    if cap_pasid_offset is not None:
        for dw_idx, mval in _pasid_capability_writemask(cap_pasid_offset).items():
            if 0 <= dw_idx < num_dwords:
                mask[dw_idx] |= mval

    # Apply PRI extended capability writemasks (KDP-related)
    if cap_pri_offset is not None:
        for dw_idx, mval in _pri_capability_writemask(cap_pri_offset).items():
            if 0 <= dw_idx < num_dwords:
                mask[dw_idx] |= mval

    # Apply caller overrides
    if extra_masks:
        for dw_idx, mval in extra_masks.items():
            if 0 <= dw_idx < num_dwords:
                mask[dw_idx] = mval & 0xFFFFFFFF

    return mask


def writemask_to_coe(mask: List[int]) -> str:
    """Format a writemask table as a Xilinx COE file (hex, radix 16)."""
    return format_coe(mask)


def writemask_to_sv_case(mask: List[int], indent: int = 8) -> str:
    """
    Generate a SystemVerilog ``case`` fragment for writemask logic.

    This is designed to drop into ``pcileech_pcie_cfg_a7.sv`` to control
    which config-space registers accept host writes.  Only non-zero
    mask entries are emitted; the ``default`` arm returns ``32'h00000000``
    (fully read-only).

    Parameters
    ----------
    mask : list[int]
        1024-entry writemask (from :func:`generate_writemask`).
    indent : int
        Number of spaces to indent case arms.
    """
    pad = " " * indent
    lines = [
        f"{pad}// Auto-generated writemask — shadow_config.py",
        f"{pad}// Controls which config-space bits accept host writes",
        f"{pad}case (cfg_addr[11:2])",
    ]
    for dw_idx, mval in enumerate(mask):
        if mval == 0:
            continue
        lines.append(f"{pad}  10'd{dw_idx}: cfg_writemask = 32'h{mval:08X};")
    lines.append(f"{pad}  default:  cfg_writemask = 32'h00000000;")
    lines.append(f"{pad}endcase")
    return "\n".join(lines)
