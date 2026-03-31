# FPGA_Data_Base — Reference Source Index

Local mirrors of upstream pcileech-fpga, LeechCore, and MemProcFS used as the
**authoritative ground truth** for register maps, protocol constants, timing
parameters, and config-space handling.  These are **read-only references** —
they are not built as part of this repo.

## Contents

| Folder | Upstream | What We Reference |
|--------|----------|-------------------|
| `pcileech-fpga-master/` | [ufrisk/pcileech-fpga](https://github.com/ufrisk/pcileech-fpga) | RTL register maps, shadow cfgspace, BAR controller, TLP handler |
| `LeechCore-master/` | [ufrisk/LeechCore](https://github.com/ufrisk/LeechCore) | FPGA device IDs, performance profiles, config register protocol |
| `MemProcFS-master/` | [ufrisk/MemProcFS](https://github.com/ufrisk/MemProcFS) | VMM scatter read/write, DMA performance paths |
| `MemProcFS-plugins-master/` | [ufrisk/MemProcFS-plugins](https://github.com/ufrisk/MemProcFS-plugins) | Plugin reference for DMA workflows |
| `pcileech-master/` | [ufrisk/pcileech](https://github.com/ufrisk/pcileech) | Legacy PCILeech tooling and shellcode reference |

## Cross-Reference: Key Files → Generator Modules

### pcileech-fpga RTL → Our Generator

| Reference File | Our Module | What It Validates |
|---------------|-----------|-------------------|
| `EnigmaX1/src/pcileech_fifo.sv` | `src/rtl_patcher.py` | rw register layout: rw[203] cfgtlp_zero, rw[205] BAR PIO, VID/DID at rw[175:160]/rw[191:176] |
| `EnigmaX1/src/pcileech_pcie_cfg_a7.sv` | `src/rtl_patcher.py` | rw[20] status auto-clear, rw[21] command auto-set, rw[127:64] DSN, status clear timer at rw[672+:32] |
| `EnigmaX1/src/pcileech_tlps128_cfgspace_shadow.sv` | `src/shadow_config.py` | Shadow BRAM read path: `bram_rd_data_z = cfgtlp_zero ? 0 : bram_rd_data` |
| `EnigmaX1/ip/pcileech_cfgspace.coe` | `src/shadow_config.py` | COE format: 1024 × 32-bit words, hex radix, BRAM init data |
| `EnigmaX1/ip/pcileech_cfgspace_writemask.coe` | `src/shadow_config.py` | Writemask COE: per-DWORD write enable bits for config space |
| `EnigmaX1/ip/pcileech_bar_zero4k.coe` | `src/bar_emulator.py` | BAR0 4KB zero-init read/write memory |
| `EnigmaX1/src/pcileech_tlps128_bar_controller.sv` | `src/bar_emulator.py` | BAR read/write engine, per-BAR dispatch |
| `EnigmaX1/src/pcileech_pcie_tlp_a7.sv` | `src/tlp.py` | TLP processing pipeline, capability bitmask |
| `EnigmaX1/src/pcileech_pcie_a7.sv` | `src/chipsets.py` | Xilinx PCIe IP core wrapper, link parameters |

### LeechCore → Our Generator

| Reference File | Our Module | What It Validates |
|---------------|-----------|-------------------|
| `leechcore/device_fpga.c` | `src/chipsets.py` | DEVICE_ID constants (0x09=Enigma X1, 0x0C=Squirrel, etc.) |
| `leechcore/device_fpga.c` | `src/chipsets.py` | PERFORMANCE_PROFILES: MAX_SIZE_RX/TX, DELAY_READ/WRITE per device |
| `leechcore/device_fpga.c` | `src/rtl_patcher.py` | FPGA_REG_CORE/PCIE/SHADOWCFGSPACE register bank addresses |
| `leechcore/device_fpga.c` | `dna_bin_gen.py` | Custom firmware detection: VID:DID != 10EE:0666 → "FWCUST" flag |
| `includes/leechcore.h` | `src/tlp.py` | LC_CMD_FPGA_* command constants for TLP capability checks |

### MemProcFS → Our Generator

| Reference File | Our Module | What It Validates |
|---------------|-----------|-------------------|
| `vmm/vmmdll_scatter.c` | `src/tlp_device_profiles.py` | Scatter read/write sizes that drive FIFO depth requirements |
| `vmm/vmm.c` | `src/tlp_device_profiles.py` | DMA read chunking that determines max_read_request optimization |
| `includes/public.h` | `src/tlp.py` | Public API constants for DMA operations |

## Programmatic Access

The file `src/fpga_ref.py` provides runtime access to all indexed paths:

```python
from fpga_ref import get_rtl_file, get_coe_file, audit_references

# Get the Enigma X1 shadow cfgspace RTL
shadow_sv = get_rtl_file("EnigmaX1", "shadow")

# Get the writemask COE for PCIeSquirrel
wmask_coe = get_coe_file("PCIeSquirrel", "writemask")

# Verify all reference files exist
missing = audit_references()  # returns {} if all OK
```

## Notes

These folders are **not** required to build or run the generator.  They exist
to keep all reference sources local for offline auditing and consistency checks.
The `src/fpga_ref.py` module will gracefully return `None` for any file that
is not present.

## Optimization Report

See `FPGA_Data_Base/OPTIMIZATION_PATHS.md` for bottlenecks and improvement
paths derived from these reference sources.
