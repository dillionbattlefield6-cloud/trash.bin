# FPGA_Data_Base — Bottlenecks & Optimization Paths

This document translates the local reference sources into actionable guidance
for producing the most stable and highest-throughput `.bin` files.

All findings are derived from the authoritative sources under `FPGA_Data_Base/`.

## 1. LeechCore Performance Profiles — Hard Throughput Limits

**Source:** `FPGA_Data_Base/LeechCore-master/leechcore/device_fpga.c`

LeechCore throttles DMA throughput using device-specific profiles. These
profiles define **MAX_SIZE_RX/TX**, **DELAY_READ/WRITE**, and retry behavior.

### Key constraints
- **MAX_SIZE_TX** is only `0x3F0` (1008 bytes) on most FT601 devices
  - This caps the maximum payload per write request
  - TLP TX FIFO depth must be large enough to absorb this without stalling
- **MAX_SIZE_RX** is `0x1C000` (114,688 bytes)
  - This drives large read bursts; RX FIFO must be deep enough
- **DELAY_READ / DELAY_WRITE** add intentional pacing (300–500 µs typical)

### Optimization path
- **Raise TLP TX/RX FIFO depths** in donor profiles to match MAX_SIZE_RX/TX
  - TX FIFO: 64–128 entries minimum for stable throughput
  - RX FIFO: 256–512 entries for bursty reads
- **Preserve `MRR=4096`** — LeechCore assumes large read sizes

---

## 2. MemProcFS Scatter Read Path — Small Read Optimization

**Source:** `FPGA_Data_Base/MemProcFS-master/vmm/vmmdll_scatter.c`

The scatter read path aggressively optimizes **small reads (≤0x400 bytes)** by
shrinking MEM scatter entries when only a single page is needed.

### Bottleneck
- If the FPGA response latency is high, MemProcFS will stall on many small
  reads (page table walks, PTE scanning, kernel memory probes).

### Optimization path
- **Lower completion timeout for latency-sensitive profiles** (e.g. 1–5 ms)
- **Increase RX FIFO** to reduce backpressure during scatter bursts

---

## 3. pcileech-fpga cfgspace shadow behavior — Critical correctness

**Source:** `FPGA_Data_Base/pcileech-fpga-master/EnigmaX1/src/pcileech_tlps128_cfgspace_shadow.sv`

RTL logic:
```
bram_rd_data_z = cfgtlp_zero ? 0 : bram_rd_data
```

### Bottleneck / risk
- If `rw[203]=1`, **all config reads return 0x00000000**.
- This breaks driver initialization for any realistic device identity.

### Optimization path
- For custom firmware: **set `rw[203]=0`** so the donor config-space shadow
  BRAM is active at enumeration time.

---

## 4. Config-Space Writemask Accuracy — Driver Stability

**Source:** `FPGA_Data_Base/pcileech-fpga-master/EnigmaX1/ip/pcileech_cfgspace_writemask.coe`

The default COE writemask in pcileech-fpga is **all 0xFFFFFFFF**, which allows
writes to fields that should be read-only (VID/DID/ClassCode). This is a
behavioral giveaway and can break OS-level probing.

### Optimization path
- Use strict PCIe-spec writemasks:
  - **Command register**: only IO/MEM/BME/Parity/SERR/INTx bits writable
  - **Status register**: only W1C bits writable
  - **VID/DID**: fully read-only

---

## 5. Link Speed Encoding vs. Actual Hardware

**Source:** `FPGA_Data_Base/pcileech-fpga-master/EnigmaX1/src/pcileech_pcie_cfg_a7.sv`

The FPGA hardware link is Gen1/Gen2 depending on the device, but encoding
Gen2 in the TLP handler improves behavioral realism for donor devices.

### Optimization path
- **Keep hardware Gen1/Gen2 form-factor constraints**
- **Allow TLP encoding to reflect donor native Gen2** (already supported)

---

## Action Checklist (for better `.bin` files)

| Area | Action | Why It Matters |
|------|--------|----------------|
| FIFO Depths | Set TX ≥64, RX ≥256 | Matches LeechCore MAX_SIZE_RX/TX |
| Config Shadow | `rw[203]=0` | Enables donor config space at enumeration |
| Writemasks | Use spec-correct masks | Avoids driver failures & probes |
| MRR | Keep 4096 | Maximizes DMA throughput |
| Completion Timeout | Use donor upper bound or 1–50ms | Prevents stall on scatter reads |
| BAR0 Size | ≥16KB for NVMe | Required by stornvme.sys |

---

## Cross-Reference Map

- **LeechCore profiles:** `FPGA_Data_Base/LeechCore-master/leechcore/device_fpga.c`
- **MemProcFS scatter:** `FPGA_Data_Base/MemProcFS-master/vmm/vmmdll_scatter.c`
- **cfgspace shadow:** `FPGA_Data_Base/pcileech-fpga-master/EnigmaX1/src/pcileech_tlps128_cfgspace_shadow.sv`
- **writemask COE:** `FPGA_Data_Base/pcileech-fpga-master/EnigmaX1/ip/pcileech_cfgspace_writemask.coe`
- **RTL register maps:** `FPGA_Data_Base/pcileech-fpga-master/EnigmaX1/src/pcileech_fifo.sv`, `pcileech_pcie_cfg_a7.sv`

---

## Summary

The dominant bottlenecks are **host-imposed** (LeechCore perf profile limits
and MemProcFS scatter read sizing). The generator should continue to encode
large MRR (4096), high RX/TX FIFO depths, and correct config-space writemasks
so the FPGA can keep up with the host’s expected DMA behavior.
