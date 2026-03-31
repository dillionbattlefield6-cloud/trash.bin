"""
FPGA_Data_Base reference index.

Maps local mirror paths to the upstream pcileech-fpga, LeechCore, and
MemProcFS source files that the generator's logic is derived from.

This module provides:
  - ``REF_BASE``: resolved path to ``FPGA_Data_Base/``
  - ``RTL_INDEX``: per-device RTL source files (pcileech-fpga)
  - ``LEECHCORE_INDEX``: key LeechCore C source files
  - ``MEMPROCFS_INDEX``: key MemProcFS / VMM source files
  - ``COE_INDEX``: shadow cfgspace + writemask COE files per device
  - ``LEECHCORE_DEVICE_IDS``: FPGA device ID constants from device_fpga.c
  - ``LEECHCORE_PERF_PROFILES``: per-device DMA timing profiles from device_fpga.c
  - Helper functions to resolve and verify paths at runtime.

All paths are relative to the repo root.  Nothing in this module is required
to build firmware — it exists so that other modules (and Copilot) can locate
the authoritative upstream source for any register map, protocol constant,
or timing parameter.
"""

from __future__ import annotations

from pathlib import Path
from typing import Dict, List, Optional

# ---------------------------------------------------------------------------
# Base path (relative to repo root)
# ---------------------------------------------------------------------------
_REPO_ROOT = Path(__file__).resolve().parent.parent
REF_BASE = _REPO_ROOT / "FPGA_Data_Base"

_FPGA = "pcileech-fpga-master"
_LC   = "LeechCore-master"
_MMPFS = "MemProcFS-master"
_PCIL  = "pcileech-master"

# ---------------------------------------------------------------------------
# RTL source index — per-device SystemVerilog files from pcileech-fpga
#
# These are the authoritative source for:
#   - rw register layouts (pcileech_fifo.sv, pcileech_pcie_cfg_a7.sv)
#   - Shadow cfgspace read/write path (pcileech_tlps128_cfgspace_shadow.sv)
#   - BAR controller (pcileech_tlps128_bar_controller.sv)
#   - TLP processing (pcileech_pcie_tlp_a7.sv)
#   - PCIe IP core wrapper (pcileech_pcie_a7.sv / pcileech_pcie_a7x4.sv)
# ---------------------------------------------------------------------------
RTL_INDEX: Dict[str, Dict[str, str]] = {
    "EnigmaX1": {
        "top":          f"{_FPGA}/EnigmaX1/src/pcileech_enigma_x1_top.sv",
        "fifo":         f"{_FPGA}/EnigmaX1/src/pcileech_fifo.sv",
        "cfg_a7":       f"{_FPGA}/EnigmaX1/src/pcileech_pcie_cfg_a7.sv",
        "tlp_a7":       f"{_FPGA}/EnigmaX1/src/pcileech_pcie_tlp_a7.sv",
        "pcie_a7":      f"{_FPGA}/EnigmaX1/src/pcileech_pcie_a7.sv",
        "shadow":       f"{_FPGA}/EnigmaX1/src/pcileech_tlps128_cfgspace_shadow.sv",
        "bar_ctrl":     f"{_FPGA}/EnigmaX1/src/pcileech_tlps128_bar_controller.sv",
        "mux":          f"{_FPGA}/EnigmaX1/src/pcileech_mux.sv",
        "ft601":        f"{_FPGA}/EnigmaX1/src/pcileech_ft601.sv",
        "com":          f"{_FPGA}/EnigmaX1/src/pcileech_com.sv",
    },
    "PCIeSquirrel": {
        "top":          f"{_FPGA}/PCIeSquirrel/src/pcileech_squirrel_top.sv",
        "fifo":         f"{_FPGA}/PCIeSquirrel/src/pcileech_fifo.sv",
        "cfg_a7":       f"{_FPGA}/PCIeSquirrel/src/pcileech_pcie_cfg_a7.sv",
        "tlp_a7":       f"{_FPGA}/PCIeSquirrel/src/pcileech_pcie_tlp_a7.sv",
        "pcie_a7":      f"{_FPGA}/PCIeSquirrel/src/pcileech_pcie_a7.sv",
        "shadow":       f"{_FPGA}/PCIeSquirrel/src/pcileech_tlps128_cfgspace_shadow.sv",
        "bar_ctrl":     f"{_FPGA}/PCIeSquirrel/src/pcileech_tlps128_bar_controller.sv",
    },
    "ScreamerM2": {
        "top":          f"{_FPGA}/ScreamerM2/src/pcileech_screamer_m2_top.sv",
        "fifo":         f"{_FPGA}/ScreamerM2/src/pcileech_fifo.sv",
        "cfg_a7":       f"{_FPGA}/ScreamerM2/src/pcileech_pcie_cfg_a7.sv",
        "shadow":       f"{_FPGA}/ScreamerM2/src/pcileech_tlps128_cfgspace_shadow.sv",
    },
    "CaptainDMA_75t": {
        "top":          f"{_FPGA}/CaptainDMA/75t484_x1/src/pcileech_75t484_x1_top.sv",
        "fifo":         f"{_FPGA}/CaptainDMA/75t484_x1/src/pcileech_fifo.sv",
        "cfg_a7":       f"{_FPGA}/CaptainDMA/75t484_x1/src/pcileech_pcie_cfg_a7.sv",
        "shadow":       f"{_FPGA}/CaptainDMA/75t484_x1/src/pcileech_tlps128_cfgspace_shadow.sv",
    },
    "CaptainDMA_35t_x1": {
        "top":          f"{_FPGA}/CaptainDMA/35t325_x1/src/pcileech_35t325_x1_top.sv",
        "fifo":         f"{_FPGA}/CaptainDMA/35t325_x1/src/pcileech_fifo.sv",
        "cfg_a7":       f"{_FPGA}/CaptainDMA/35t325_x1/src/pcileech_pcie_cfg_a7.sv",
        "shadow":       f"{_FPGA}/CaptainDMA/35t325_x1/src/pcileech_tlps128_cfgspace_shadow.sv",
    },
    "CaptainDMA_100t": {
        "top":          f"{_FPGA}/CaptainDMA/100t484-1/src/pcileech_100t484_x1_top.sv",
        "fifo":         f"{_FPGA}/CaptainDMA/100t484-1/src/pcileech_fifo.sv",
        "cfg_a7":       f"{_FPGA}/CaptainDMA/100t484-1/src/pcileech_pcie_cfg_a7.sv",
        "shadow":       f"{_FPGA}/CaptainDMA/100t484-1/src/pcileech_tlps128_cfgspace_shadow.sv",
    },
    "ZDMA_100T": {
        "fifo":         f"{_FPGA}/ZDMA/100T/src/pcileech_fifo.sv",
        "cfg_a7":       f"{_FPGA}/ZDMA/100T/src/pcileech_pcie_cfg_a7.sv",
        "pcie_a7x4":    f"{_FPGA}/ZDMA/100T/src/pcileech_pcie_a7x4.sv",
        "shadow":       f"{_FPGA}/ZDMA/100T/src/pcileech_tlps128_cfgspace_shadow.sv",
        "bar_ctrl":     f"{_FPGA}/ZDMA/100T/src/pcileech_tlps128_bar_controller.sv",
    },
    "AC701_FT601": {
        "top":          f"{_FPGA}/ac701_ft601/src/pcileech_ac701_ft601_top.sv",
        "fifo":         f"{_FPGA}/ac701_ft601/src/pcileech_fifo.sv",
        "cfg_a7":       f"{_FPGA}/ac701_ft601/src/pcileech_pcie_cfg_a7.sv",
        "pcie_a7x4":    f"{_FPGA}/ac701_ft601/src/pcileech_pcie_a7x4.sv",
        "shadow":       f"{_FPGA}/ac701_ft601/src/pcileech_tlps128_cfgspace_shadow.sv",
    },
}

# ---------------------------------------------------------------------------
# COE file index — shadow config space + writemask + BAR initialization
# ---------------------------------------------------------------------------
COE_INDEX: Dict[str, Dict[str, str]] = {
    "EnigmaX1": {
        "cfgspace":         f"{_FPGA}/EnigmaX1/ip/pcileech_cfgspace.coe",
        "writemask":        f"{_FPGA}/EnigmaX1/ip/pcileech_cfgspace_writemask.coe",
        "bar_zero4k":       f"{_FPGA}/EnigmaX1/ip/pcileech_bar_zero4k.coe",
    },
    "PCIeSquirrel": {
        "cfgspace":         f"{_FPGA}/PCIeSquirrel/ip/pcileech_cfgspace.coe",
        "writemask":        f"{_FPGA}/PCIeSquirrel/ip/pcileech_cfgspace_writemask.coe",
        "bar_zero4k":       f"{_FPGA}/PCIeSquirrel/ip/pcileech_bar_zero4k.coe",
    },
    "ScreamerM2": {
        "cfgspace":         f"{_FPGA}/ScreamerM2/ip/pcileech_cfgspace.coe",
        "writemask":        f"{_FPGA}/ScreamerM2/ip/pcileech_cfgspace_writemask.coe",
        "bar_zero4k":       f"{_FPGA}/ScreamerM2/ip/pcileech_bar_zero4k.coe",
    },
    "AC701_FT601": {
        "cfgspace":         f"{_FPGA}/ac701_ft601/ip/pcileech_cfgspace.coe",
        "writemask":        f"{_FPGA}/ac701_ft601/ip/pcileech_cfgspace_writemask.coe",
        "bar_zero4k":       f"{_FPGA}/ac701_ft601/ip/pcileech_bar_zero4k.coe",
    },
}

# ---------------------------------------------------------------------------
# LeechCore source index — host-side FPGA communication and initialization
#
# Authoritative source for:
#   - FPGA device ID constants (DEVICE_ID_ENIGMA_X1, etc.)
#   - Performance profiles (MAX_SIZE_RX/TX, DELAY_READ/WRITE, etc.)
#   - Config register read/write protocol (FPGA_REG_CORE, FPGA_REG_PCIE)
#   - Shadow cfgspace USB write path (FPGA_REG_SHADOWCFGSPACE)
#   - rw register byte offsets and semantics
# ---------------------------------------------------------------------------
LEECHCORE_INDEX: Dict[str, str] = {
    "device_fpga":      f"{_LC}/leechcore/device_fpga.c",
    "leechcore_main":   f"{_LC}/leechcore/leechcore.c",
    "device_file":      f"{_LC}/leechcore/device_file.c",
    "device_vmm":       f"{_LC}/leechcore/device_vmm.c",
    "public_h":         f"{_LC}/includes/leechcore.h",
}

# ---------------------------------------------------------------------------
# MemProcFS source index — VMM DMA read/write paths
#
# Authoritative source for:
#   - Scatter read/write API (vmmdll_scatter.c)
#   - Process memory read paths (vmmproc.c)
#   - DMA performance tuning (vmm.c)
# ---------------------------------------------------------------------------
MEMPROCFS_INDEX: Dict[str, str] = {
    "vmmdll_scatter":   f"{_MMPFS}/vmm/vmmdll_scatter.c",
    "vmm_main":         f"{_MMPFS}/vmm/vmm.c",
    "vmmdll":           f"{_MMPFS}/vmm/vmmdll.c",
    "vmmdll_core":      f"{_MMPFS}/vmm/vmmdll_core.c",
    "vmmproc":          f"{_MMPFS}/vmm/vmmproc.c",
    "public_h":         f"{_MMPFS}/includes/public.h",
}

# ---------------------------------------------------------------------------
# LeechCore FPGA device ID constants
#
# Source: FPGA_Data_Base/LeechCore-master/leechcore/device_fpga.c
# These must match the bitstream FPGA_ID value so LeechCore selects
# the correct performance profile at connect time.
# ---------------------------------------------------------------------------
LEECHCORE_DEVICE_IDS: Dict[str, int] = {
    "SP605_FT601":          0x00,
    "PCIESCREAMER":         0x01,
    "AC701_FT601":          0x02,
    "PCIESCREAMER_R2":      0x03,
    "PCIESCREAMER_M2":      0x04,
    "NETV2_UDP":            0x05,
    "FT2232H":              0x08,
    "ENIGMA_X1":            0x09,
    "ENIGMA_X2":            0x0A,
    "PCIESCREAMER_M2_X4":   0x0B,
    "PCIESQUIRREL":         0x0C,
}

# ---------------------------------------------------------------------------
# LeechCore performance profiles
#
# Source: FPGA_Data_Base/LeechCore-master/leechcore/device_fpga.c
#         const DEVICE_PERFORMANCE PERFORMANCE_PROFILES[]
#
# These drive DMA throughput.  The generator embeds compatible timing
# in TLP behavioral profiles so the firmware's transaction patterns
# match what LeechCore expects for each device class.
# ---------------------------------------------------------------------------
LEECHCORE_PERF_PROFILES: Dict[str, Dict] = {
    "SP605_FT601": {
        "device_id": 0x00,
        "max_size_rx": 0x1F000,
        "max_size_tx": 0x2000,
        "delay_read": 400,
        "delay_write": 175,
        "delay_probe_read": 500,
        "retry_on_error": 0,
        "f_tiny": 0,
    },
    "PCIESCREAMER_R1": {
        "device_id": 0x01,
        "max_size_rx": 0x1C000,
        "max_size_tx": 0x3F0,
        "delay_read": 500,
        "delay_write": 0,
        "delay_probe_read": 1000,
        "retry_on_error": 1,
        "f_tiny": 0,
    },
    "AC701_FT601": {
        "device_id": 0x02,
        "max_size_rx": 0x1C000,
        "max_size_tx": 0x3F0,
        "delay_read": 300,
        "delay_write": 0,
        "delay_probe_read": 500,
        "retry_on_error": 1,
        "f_tiny": 0,
    },
    "PCIESCREAMER_R2": {
        "device_id": 0x03,
        "max_size_rx": 0x1C000,
        "max_size_tx": 0x3F0,
        "delay_read": 400,
        "delay_write": 0,
        "delay_probe_read": 750,
        "retry_on_error": 1,
        "f_tiny": 0,
    },
    "SCREAMER_M2": {
        "device_id": 0x04,
        "max_size_rx": 0x1C000,
        "max_size_tx": 0x3F0,
        "delay_read": 300,
        "delay_write": 25,
        "delay_probe_read": 500,
        "retry_on_error": 1,
        "f_tiny": 0,
    },
    "ENIGMA_X1": {
        "device_id": 0x09,
        "max_size_rx": 0x1C000,
        "max_size_tx": 0x3F0,
        "delay_read": 300,
        "delay_write": 25,
        "delay_probe_read": 500,
        "retry_on_error": 1,
        "f_tiny": 0,
    },
    "PCIESQUIRREL": {
        "device_id": 0x0C,
        "max_size_rx": 0x1C000,
        "max_size_tx": 0x3F0,
        "delay_read": 300,
        "delay_write": 25,
        "delay_probe_read": 500,
        "retry_on_error": 1,
        "f_tiny": 0,
    },
}


# ---------------------------------------------------------------------------
# Helper functions
# ---------------------------------------------------------------------------

def ref_path(relative: str) -> Path:
    """Resolve a reference path relative to FPGA_Data_Base/."""
    return REF_BASE / relative


def verify_ref_exists(relative: str) -> bool:
    """Return True if the reference file exists on disk."""
    return (REF_BASE / relative).is_file()


def get_rtl_file(device: str, component: str) -> Optional[Path]:
    """Return the resolved path to a device RTL source file, or None."""
    entry = RTL_INDEX.get(device, {}).get(component)
    if entry is None:
        return None
    p = REF_BASE / entry
    return p if p.is_file() else None


def get_coe_file(device: str, coe_type: str) -> Optional[Path]:
    """Return the resolved path to a device COE file, or None."""
    entry = COE_INDEX.get(device, {}).get(coe_type)
    if entry is None:
        return None
    p = REF_BASE / entry
    return p if p.is_file() else None


def get_leechcore_file(name: str) -> Optional[Path]:
    """Return the resolved path to a LeechCore source file, or None."""
    entry = LEECHCORE_INDEX.get(name)
    if entry is None:
        return None
    p = REF_BASE / entry
    return p if p.is_file() else None


def audit_references() -> Dict[str, List[str]]:
    """Check all indexed reference paths and return missing files by category."""
    missing: Dict[str, List[str]] = {}
    for device, files in RTL_INDEX.items():
        for comp, rel in files.items():
            if not (REF_BASE / rel).is_file():
                missing.setdefault(f"RTL/{device}", []).append(comp)
    for device, files in COE_INDEX.items():
        for coe_type, rel in files.items():
            if not (REF_BASE / rel).is_file():
                missing.setdefault(f"COE/{device}", []).append(coe_type)
    for name, rel in LEECHCORE_INDEX.items():
        if not (REF_BASE / rel).is_file():
            missing.setdefault("LeechCore", []).append(name)
    for name, rel in MEMPROCFS_INDEX.items():
        if not (REF_BASE / rel).is_file():
            missing.setdefault("MemProcFS", []).append(name)
    return missing
