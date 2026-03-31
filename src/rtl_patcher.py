"""
RTL patch helper for external pcileech-fpga sources.

Safely rewrites vendor/device IDs, status auto-clear, DSN fields, and
Vivado IP-core parameters (link speed/width, ASPM, extended tags, max
payload, class code) in pcileech_pcie_cfg_a7.sv and pcie_7x_0_core_top.v.

Key patches applied per the DMA-CFW-Guide:
  - VID / DID — identify as the donor device
  - DSN        — rw[127:64] in pcileech_pcie_cfg_a7.sv
  - rw[20]     — master-abort auto-clear flag (must be 1)
  - IP params  — LINK_CAP_MAX_LINK_SPEED, LINK_CAP_ASPM_SUPPORT,
                 DEV_CAP_EXT_TAG_SUPPORTED, DEV_CAP_MAX_PAYLOAD_SUPPORTED
                 (these eliminate ~1.5% failed reads under VT-d / IOMMU)
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, Optional, Tuple, Union


HexValue = Union[int, str]


@dataclass(frozen=True)
class PatchSummary:
    vendor_id_updates: int
    device_id_updates: int
    rw_updates: int
    dsn_updates: int
    ip_param_updates: int = 0
    cfgspace_shadow_updates: int = 0
    rw21_command_autoset_updates: int = 0


def _parse_hex(value: HexValue, bits: int, label: str) -> int:
    if isinstance(value, str):
        value = int(value, 0)
    if value < 0 or value >= (1 << bits):
        defaulter(f"{label} must fit in {bits} bits")
    return value


def _sub_at_least_one(pattern: str, repl: str, text: str, label: str) -> Tuple[str, int]:
    new_text, count = re.subn(pattern, repl, text, flags=re.MULTILINE)
    if count == 0:
        raise ValueError(f"Could not locate {label} in RTL text")
    return new_text, count


def _sub_exactly_one(pattern: str, repl: str, text: str, label: str) -> Tuple[str, int]:
    new_text, count = re.subn(pattern, repl, text, flags=re.MULTILINE)
    if count == 0:
        raise ValueError(f"Could not locate {label} in RTL text")
    if count > 1:
        raise ValueError(f"Found multiple matches for {label}; refine the input")
    return new_text, count


def patch_rtl_text(
    text: str,
    vendor_id: HexValue,
    device_id: HexValue,
    dsn: Optional[HexValue] = None,
    rw_autoclear: Optional[int] = None,
    rw_command_autoset: Optional[int] = None,
    cfgspace_shadow: Optional[int] = None,
) -> Tuple[str, PatchSummary]:
    """Patch RTL text with new VID/DID, optional DSN, rw auto-clear, and shadow cfg.

    Parameters
    ----------
    rw_autoclear : int, optional
        Set ``rw[20]`` in ``pcileech_pcie_cfg_a7.sv``.
        1 = periodically clear Status[13] (Received Master Abort).
    rw_command_autoset : int, optional
        Set ``rw[21]`` in ``pcileech_pcie_cfg_a7.sv``.
        1 = periodically re-assert Command register bits (BME + Memory + IO).
        The RTL writes 0x0007 to the Command register on each timer tick.
    cfgspace_shadow : int, optional
        Controls ``rw[203]`` (CFGTLP_ZERO_DATA) in ``pcileech_fifo.sv``.

        - ``1`` = shadow BRAM data is returned for config reads (use this
          when a custom .coe ROM is loaded — the donor config space is
          visible to the host immediately at PCIe enumeration).
        - ``0`` = all config reads return 0x00000000 (factory default;
          the Xilinx PCIe IP core's built-in config space handles reads
          until LeechCore writes custom values over USB and clears this).

        For custom firmware with pre-loaded shadow config: set to ``1``.
    """
    vid = _parse_hex(vendor_id, 16, "Vendor ID")
    did = _parse_hex(device_id, 16, "Device ID")

    vendor_patterns = [
        r"(cfg_vendorid\s*=\s*16'h)([0-9A-Fa-f]{4})",
        r"(\.cfg_vendorid\s*\(\s*16'h)([0-9A-Fa-f]{4})",
        r"(PARAM_VID\s*=\s*16'h)([0-9A-Fa-f]{4})",
        r"(\.PARAM_VID\s*\(\s*16'h)([0-9A-Fa-f]{4})",
    ]
    device_patterns = [
        r"(cfg_deviceid\s*=\s*16'h)([0-9A-Fa-f]{4})",
        r"(\.cfg_deviceid\s*\(\s*16'h)([0-9A-Fa-f]{4})",
        r"(PARAM_DID\s*=\s*16'h)([0-9A-Fa-f]{4})",
        r"(\.PARAM_DID\s*\(\s*16'h)([0-9A-Fa-f]{4})",
    ]

    vendor_updates = 0
    for pattern in vendor_patterns:
        if re.search(pattern, text, flags=re.MULTILINE):
            text, count = _sub_at_least_one(
                pattern, rf"\g<1>{vid:04X}", text, "cfg_vendorid"
            )
            vendor_updates += count
            break
    if vendor_updates == 0:
        raise ValueError("Could not locate cfg_vendorid in RTL text")

    device_updates = 0
    for pattern in device_patterns:
        if re.search(pattern, text, flags=re.MULTILINE):
            text, count = _sub_at_least_one(
                pattern, rf"\g<1>{did:04X}", text, "cfg_deviceid"
            )
            device_updates += count
            break
    if device_updates == 0:
        raise ValueError("Could not locate cfg_deviceid in RTL text")

    rw_updates = 0
    if rw_autoclear is not None:
        if rw_autoclear not in (0, 1):
            raise ValueError("rw_autoclear must be 0 or 1")
        # Match rw[20] <= 0; in pcileech_pcie_cfg_a7.sv initialvalues task
        rw20_patterns = [
            r"(rw\[20\]\s*<=\s*)([01])\b",
            r"(rw\[20\]\s*=\s*)([01])\b",
        ]
        for pattern in rw20_patterns:
            if re.search(pattern, text, flags=re.MULTILINE):
                text, rw_updates = _sub_exactly_one(
                    pattern,
                    rf"\g<1>{rw_autoclear}",
                    text,
                    "rw[20] status auto-clear",
                )
                break
        if rw_updates == 0:
            raise ValueError("Could not locate rw[20] in RTL text")

    rw21_updates = 0
    if rw_command_autoset is not None:
        if rw_command_autoset not in (0, 1):
            raise ValueError("rw_command_autoset must be 0 or 1")
        # Match rw[21] <= 0; in pcileech_pcie_cfg_a7.sv initialvalues task
        rw21_patterns = [
            r"(rw\[21\]\s*<=\s*)([01])\b",
            r"(rw\[21\]\s*=\s*)([01])\b",
        ]
        for pattern in rw21_patterns:
            if re.search(pattern, text, flags=re.MULTILINE):
                text, rw21_updates = _sub_exactly_one(
                    pattern,
                    rf"\g<1>{rw_command_autoset}",
                    text,
                    "rw[21] command auto-set",
                )
                break
        if rw21_updates == 0:
            raise ValueError("Could not locate rw[21] in RTL text")

    dsn_updates = 0
    if dsn is not None:
        dsn_value = _parse_hex(dsn, 64, "DSN")
        dsn_patterns = [
            r"(rw\[127:64\]\s*=\s*64'h)([0-9A-Fa-f]{16})",
            r"(parameter\s+DSN\s*=\s*64'h)([0-9A-Fa-f]{16})",
        ]
        for pattern in dsn_patterns:
            if re.search(pattern, text, flags=re.MULTILINE):
                text, dsn_updates = _sub_exactly_one(
                    pattern,
                    rf"\g<1>{dsn_value:016X}",
                    text,
                    "DSN",
                )
                break
        if dsn_updates == 0:
            raise ValueError("Could not locate DSN field in RTL text")

    # rw[203] — CFGTLP_ZERO_DATA flag in pcileech_fifo.sv.
    #
    # RTL semantics (pcileech_tlps128_cfgspace_shadow.sv):
    #   wire [31:0] bram_rd_data_z = dshadow2fifo.cfgtlp_zero ? 32'h00000000 : bram_rd_data;
    #
    # When rw[203]=1: config reads return shadow BRAM data (from COE file).
    #   This is what you want for custom firmware with a pre-loaded shadow
    #   config space that should be visible immediately at PCIe enumeration,
    #   BEFORE LeechCore connects over USB.
    #
    # When rw[203]=0 (default): ALL config reads return 0x00000000.
    #   The shadow BRAM data is IGNORED. The Xilinx PCIe IP core's built-in
    #   config space handles everything. LeechCore writes custom values over
    #   USB to the shadow BRAM, then clears this bit to enable them.
    cfgspace_updates = 0
    if cfgspace_shadow is not None:
        if cfgspace_shadow not in (0, 1):
            raise ValueError("cfgspace_shadow must be 0 or 1")
        cfgspace_patterns = [
            r"(rw\[203\]\s*(?:<=|=)\s*)([01])\b",
            r"(CFGSPACE_SHADOW\s*=\s*)([01])\b",
        ]
        for pattern in cfgspace_patterns:
            if re.search(pattern, text, flags=re.MULTILINE):
                text, cfgspace_updates = _sub_exactly_one(
                    pattern,
                    rf"\g<1>{cfgspace_shadow}",
                    text,
                    "cfgspace_shadow (rw[203])",
                )
                break

    summary = PatchSummary(
        vendor_id_updates=vendor_updates,
        device_id_updates=device_updates,
        rw_updates=rw_updates,
        dsn_updates=dsn_updates,
        cfgspace_shadow_updates=cfgspace_updates,
        rw21_command_autoset_updates=rw21_updates,
    )
    return text, summary


# ---------------------------------------------------------------------------
# IP core parameter patching (pcie_7x_0_core_top.v)
# ---------------------------------------------------------------------------

# Maps friendly param name → regex matching the Verilog parameter line
_IP_PARAM_PATTERNS: Dict[str, str] = {
    # Link capabilities — match donor speed; keep Gen1 for Artix-7 target
    "LINK_CAP_MAX_LINK_SPEED":
        r"(parameter\s+LINK_CAP_MAX_LINK_SPEED\s*=\s*)(\w+)",
    "LINK_CAP_MAX_LINK_WIDTH":
        r"(parameter\s+LINK_CAP_MAX_LINK_WIDTH\s*=\s*)(\w+)",

    # ASPM — set to 0 to eliminate IOMMU-gating failed reads under VT-d
    "LINK_CAP_ASPM_SUPPORT":
        r"(parameter\s+LINK_CAP_ASPM_SUPPORT\s*=\s*)(\w+)",

    # Extended tags — increases outstanding requests from 32 → 256 (helps under VT-d)
    "DEV_CAP_EXT_TAG_SUPPORTED":
        r"(parameter\s+DEV_CAP_EXT_TAG_SUPPORTED\s*=\s*)(\w+)",

    # Max Payload — keep small (0=128B / 1=256B) to stay within one IOMMU page
    "DEV_CAP_MAX_PAYLOAD_SUPPORTED":
        r"(parameter\s+DEV_CAP_MAX_PAYLOAD_SUPPORTED\s*=\s*)(\w+)",

    # Phantom functions — keep 0 to avoid unmapped requester IDs
    "DEV_CAP_PHANTOM_FUNCTIONS_SUPPORTED":
        r"(parameter\s+DEV_CAP_PHANTOM_FUNCTIONS_SUPPORTED\s*=\s*)(\w+)",

    # Power management
    "PM_CAP_VERSION":
        r"(parameter\s+PM_CAP_VERSION\s*=\s*)(\w+)",
    "PM_CAP_D1SUPPORT":
        r"(parameter\s+PM_CAP_D1SUPPORT\s*=\s*)(\w+)",

    # MSI
    "MSI_CAP_64_BIT_ADDR_CAPABLE":
        r"(parameter\s+MSI_CAP_64_BIT_ADDR_CAPABLE\s*=\s*)(\w+)",

    # Endpoint L0s / L1 latency
    "DEV_CAP_ENDPOINT_L0S_LATENCY":
        r"(parameter\s+DEV_CAP_ENDPOINT_L0S_LATENCY\s*=\s*)(\w+)",
    "DEV_CAP_ENDPOINT_L1_LATENCY":
        r"(parameter\s+DEV_CAP_ENDPOINT_L1_LATENCY\s*=\s*)(\w+)",

    # Link control 2 — match donor negotiated speed
    "LINK_CTRL2_TARGET_LINK_SPEED":
        r"(parameter\s+LINK_CTRL2_TARGET_LINK_SPEED\s*=\s*)(\w+)",

    # ACS — Access Control Services (KDP bypass: keep disabled)
    "ACS_CAP_ENABLE":
        r"(parameter\s+ACS_CAP_ENABLE\s*=\s*)(\w+)",

    # ATS — Address Translation Services (KDP bypass: keep disabled)
    "ATS_CAP_ENABLE":
        r"(parameter\s+ATS_CAP_ENABLE\s*=\s*)(\w+)",

    # Relaxed Ordering — enables RO for DMA TLPs (KDP bypass)
    "DEV_CAP_RELAXED_ORDERING":
        r"(parameter\s+DEV_CAP_RELAXED_ORDERING\s*=\s*)(\w+)",

    # FLR (Function Level Reset) capability
    "DEV_CAP_FUNCTION_LEVEL_RESET":
        r"(parameter\s+DEV_CAP_FUNCTION_LEVEL_RESET\s*=\s*)(\w+)",
}


def patch_ip_params(
    text: str,
    params: Dict[str, Union[int, str]],
) -> Tuple[str, int]:
    """
    Patch Vivado IP core parameter values in *pcie_7x_0_core_top.v*.

    Parameters
    ----------
    text : str
        Full contents of ``pcie_7x_0_core_top.v``.
    params : dict
        Mapping of param name → new value.  Use the keys defined in
        ``_IP_PARAM_PATTERNS``.  Values may be int or string.

    Returns
    -------
    (patched_text, total_substitutions)
    """
    total = 0
    for name, value in params.items():
        pattern = _IP_PARAM_PATTERNS.get(name)
        if pattern is None:
            raise ValueError(
                f"Unknown IP parameter '{name}'. "
                f"Valid names: {sorted(_IP_PARAM_PATTERNS)}"
            )
        repl = rf"\g<1>{value}"
        new_text, count = re.subn(pattern, repl, text, flags=re.MULTILINE)
        if count == 0:
            # Parameter not found in this file — skip silently (may be in xci)
            continue
        text = new_text
        total += count
    return text, total


def patch_ip_file(
    path: Path,
    params: Dict[str, Union[int, str]],
) -> int:
    """Patch a ``pcie_7x_0_core_top.v`` file and write it back.  Returns substitution count."""
    original = path.read_text(encoding="utf-8")
    updated, count = patch_ip_params(original, params)
    if updated != original:
        path.write_text(updated, encoding="utf-8")
    return count


def iommu_bypass_params(
    aspm: int = 0,
    ext_tag: int = 1,
    max_payload: int = 1,
    phantom: int = 0,
    link_speed: int = 1,
    link_width: int = 1,
    acs_enable: int = 0,
    ats_enable: int = 0,
    relaxed_ordering: int = 1,
) -> Dict[str, Union[int, str]]:
    """
    Return an IP-param dict pre-filled with IOMMU/VT-d bypass values.

    These are the settings that eliminate the ~1.55% failed reads seen when
    VT-d is enabled (caused by IOMMU remapping stalls):
      - ASPM = 0        → disables link power-gate that causes remapping misses
      - ExtTag = 1      → 256 outstanding requests, reduces tag-collision drops
      - MaxPayload ≤ 1  → TLPs stay within one IOMMU page (no multi-page TLB miss)
      - Phantom = 0     → single requester ID, no unmapped phantom entries
      - ACS = 0         → disables per-device IOMMU isolation (KDP bypass)
      - ATS = 0         → disables address translation services (KDP bypass)
      - Relaxed Ordering = 1 → reduces IOMMU ordering stalls

    Parameters
    ----------
    aspm : int
        LINK_CAP_ASPM_SUPPORT (0 = none recommended).
    ext_tag : int
        DEV_CAP_EXT_TAG_SUPPORTED (1 = 8-bit tags recommended).
    max_payload : int
        DEV_CAP_MAX_PAYLOAD_SUPPORTED encoded (0=128B, 1=256B).
    phantom : int
        DEV_CAP_PHANTOM_FUNCTIONS_SUPPORTED (0 recommended).
    link_speed : int
        LINK_CAP_MAX_LINK_SPEED (1=Gen1 for Artix-7).
    link_width : int
        LINK_CAP_MAX_LINK_WIDTH (1=x1 for Enigma X1).
    acs_enable : int
        ACS_CAP_ENABLE (0 = disabled, recommended for KDP bypass).
    ats_enable : int
        ATS_CAP_ENABLE (0 = disabled, recommended for KDP bypass).
    relaxed_ordering : int
        DEV_CAP_RELAXED_ORDERING (1 = enabled, reduces IOMMU stalls).
    """
    return {
        "LINK_CAP_MAX_LINK_SPEED":             link_speed,
        "LINK_CAP_MAX_LINK_WIDTH":             link_width,
        "LINK_CAP_ASPM_SUPPORT":               aspm,
        "DEV_CAP_EXT_TAG_SUPPORTED":           ext_tag,
        "DEV_CAP_MAX_PAYLOAD_SUPPORTED":       max_payload,
        "DEV_CAP_PHANTOM_FUNCTIONS_SUPPORTED": phantom,
        "LINK_CTRL2_TARGET_LINK_SPEED":        link_speed,
        "ACS_CAP_ENABLE":                      acs_enable,
        "ATS_CAP_ENABLE":                      ats_enable,
        "DEV_CAP_RELAXED_ORDERING":            relaxed_ordering,
    }


def patch_rtl_file(
    path: Path,
    vendor_id: HexValue,
    device_id: HexValue,
    dsn: Optional[HexValue] = None,
    rw_autoclear: Optional[int] = None,
    rw_command_autoset: Optional[int] = None,
    cfgspace_shadow: Optional[int] = None,
) -> PatchSummary:
    """Patch a single RTL file and write changes back to disk."""
    original = path.read_text(encoding="utf-8")
    updated, summary = patch_rtl_text(
        original, vendor_id, device_id, dsn=dsn, rw_autoclear=rw_autoclear,
        rw_command_autoset=rw_command_autoset, cfgspace_shadow=cfgspace_shadow,
    )
    if updated != original:
        path.write_text(updated, encoding="utf-8")
    return summary


def locate_cfg_file(rtl_root: Path) -> Path:
    """Locate pcileech_pcie_cfg_a7.sv under *rtl_root*."""
    matches = list(rtl_root.rglob("pcileech_pcie_cfg_a7.sv"))
    if not matches:
        raise FileNotFoundError("pcileech_pcie_cfg_a7.sv not found under rtl_root")
    if len(matches) > 1:
        raise FileNotFoundError(
            "Multiple pcileech_pcie_cfg_a7.sv files found; pass --cfg-file"
        )
    return matches[0]
