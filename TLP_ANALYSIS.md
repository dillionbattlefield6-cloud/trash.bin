# TLP Activity Analysis - User Guide

## Overview

The TLP (Transaction Layer Packet) Activity Analyzer is a comprehensive software-based PCIe protocol analysis toolkit designed for lab environments where expensive hardware analyzers ($7,000+) are not available. This guide explains how to use the TLP analysis features to understand and validate PCIe device behavior.

## Quick Start

### Validating a Donor Profile

Check if a donor profile's TLP data is valid:

```bash
python tlp_capture.py validate --profile donorrs/intel_uhd_graphics.json
```

This will check:
- Link speed is valid (Gen1-4)
- Link width is valid (1, 4, 8, or 16)
- Max payload size is valid (128-4096 bytes)
- Max read request size is valid (128-4096 bytes)
- FIFO depths are reasonable

### Simulating TLP Activity

Simulate PCIe transaction activity based on a donor profile:

```bash
python tlp_capture.py simulate --profile donorrs/intel_uhd_graphics.json --duration 1000
```

Options:
- `--duration`: Simulation time in milliseconds (default: 1000ms)
- `--output`: Save analysis results to JSON file

Example output:
```
======================================================================
TLP Activity Analysis Report
======================================================================

Link Configuration:
  PCIe Generation: Gen2
  Link Width: x4

Packet Statistics:
  Total Packets: 13248
  Total Bytes: 2,037,760 (1990.00 KB)
  Payload Bytes: 1,878,784 (1834.75 KB)

Packet Breakdown by Type:
  Memory Read: 5256 (855,040 bytes)
  Memory Write: 3999 (1,023,744 bytes)
  Config Read: 653
  Config Write: 0
  Completions: 3340
  I/O Transactions: 0
  Messages: 0

Timing Analysis:
  Duration: 100.00 ms
  Min Packet Interval: 2 ns
  Max Packet Interval: 11100 ns
  Avg Packet Interval: 7548.80 ns

Bandwidth Utilization:
  Effective Bandwidth: 163.02 Mbps
  Utilization: 1.02%

Completion Tracking:
  Completed Requests: 0
  Pending Completions: 9904
  Completion Timeouts: 0
======================================================================
```

### Comparing Two Profiles

Compare TLP characteristics between two donor profiles:

```bash
python tlp_capture.py compare --profile1 donorrs/intel_uhd_graphics.json \
                               --profile2 donorrs/sk_hynix_gold.json
```

This will show:
- Side-by-side comparison of TLP parameters
- Behavioral simulation differences
- Bandwidth and performance characteristics

## Understanding TLP Analysis

### What is TLP?

Transaction Layer Packets (TLPs) are the fundamental units of communication in PCIe. They carry:
- Memory read/write requests
- Configuration space accesses
- I/O operations
- Completions with data
- Messages

### TLP Packet Types

The analyzer recognizes these TLP types:

**Request TLPs:**
- `MEM_READ_32/64`: Memory read requests (32/64-bit addressing)
- `MEM_WRITE_32/64`: Posted memory write requests
- `IO_READ/WRITE`: I/O space access (legacy)
- `CFG_READ/WRITE`: Configuration space access

**Completion TLPs:**
- `CPL`: Completion without data
- `CPL_DATA`: Completion with data (for reads)

**Messages:**
- `MSG`: Message without data
- `MSG_DATA`: Message with data

### Key Metrics

**Bandwidth Utilization:**
The analyzer calculates theoretical vs. actual bandwidth:
- Gen1 x1: ~2 Gbps (2.5 GT/s × 80% encoding efficiency)
- Gen2 x1: ~4 Gbps (5.0 GT/s × 80% encoding efficiency)
- Gen3 x1: ~7.88 Gbps (8.0 GT/s × 128/130 encoding efficiency)
- Gen4 x1: ~15.75 Gbps (16.0 GT/s × 128/130 encoding efficiency)

Multiply by lane count for x4, x8, x16.

**Completion Latency:**
Time between a read request and its completion. Typical values:
- Config reads: 1-10 µs
- Memory reads: 100-500 ns
- Message latency: varies by type

## Donor Profile TLP Fields

Each donor profile contains a `tlp_analysis` section:

```json
{
  "tlp_analysis": {
    "capabilities": 463,
    "link_width": 4,
    "link_speed": 2,
    "tx_fifo_depth": 32,
    "rx_fifo_depth": 32,
    "dma_bar_offset": 4096,
    "dma_enabled": true,
    "max_payload_size": 256,
    "max_read_request": 512,
    "device_behavior": {
      "typical_burst_size": 256,
      "avg_mem_read_latency_ns": 150,
      "avg_mem_write_latency_ns": 100,
      "supports_msi": true,
      "supports_msix": true,
      "completion_timeout_range": "50us-50ms"
    }
  }
}
```

### Field Descriptions

**capabilities** (bitmask):
- Bit 0: Config Read
- Bit 1: Config Write
- Bit 2: Memory Read
- Bit 3: Memory Write
- Bit 6: Completion
- Bit 8: DMA Read
- Bit 9: DMA Write

Default value: 463 (0x1CF) = all basic capabilities

**link_speed** (1-2):
- 1 = Gen1 (2.5 GT/s)
- 2 = Gen2 (5.0 GT/s)

**Note:** Donor profile ingestion currently supports Gen1/Gen2 only. Form factor hardware is Gen1; higher generations are rejected during parsing to match the supported encoding range.

**link_width** (1, 4, 8, 16):
Number of PCIe lanes

**tx_fifo_depth / rx_fifo_depth**:
FIFO buffer depths in entries. Typical values:
- Low-bandwidth devices: 8-16
- Medium-bandwidth: 16-32
- High-bandwidth: 64-128+

**max_payload_size** (128, 256, 512, 1024, 2048, 4096):
Maximum TLP payload size in bytes. Common values:
- Chipset/legacy devices: 128-256
- Network cards: 256-512
- NVMe/high-performance: 512-4096

**max_read_request** (128, 256, 512, 1024, 2048, 4096):
Maximum read request size in bytes. Often larger than max_payload_size.

**device_behavior** (reference data):
Additional behavioral characteristics for simulation:
- `typical_burst_size`: Common transaction size
- `avg_mem_read_latency_ns`: Average read latency
- `avg_mem_write_latency_ns`: Average write latency
- `supports_msi/msix`: Interrupt capabilities
- `completion_timeout_range`: Timeout range

## Using the TLP Analyzer in Code

### Python API Example

```python
from src.tlp_analyzer import TLPAnalyzer
import struct

# Create analyzer
analyzer = TLPAnalyzer(link_speed=2, link_width=4)

# Add TLP packets (example: memory read)
dw0 = (0 << 29) | (0x00 << 24) | 16  # 3DW, MEM_READ, 16 DWORDs
dw1 = (0x1234 << 16) | (0xAB << 8) | 0xFF
dw2 = 0x10000000  # Address
packet = struct.pack('>III', dw0, dw1, dw2)
analyzer.add_packet(packet, timestamp_ns=1000)

# Get statistics
stats = analyzer.get_statistics()
print(f"Total packets: {stats.total_packets}")
print(f"Bandwidth: {stats.effective_bandwidth_mbps:.2f} Mbps")

# Generate report
print(analyzer.generate_report())

# Export to dict for JSON serialization
data = analyzer.export_to_dict()
```

## Troubleshooting

### "Invalid link_speed" error

Ensure link_speed is 1 or 2. Gen3/Gen4 donor values are not accepted by the parser.

### Low bandwidth utilization

PCIe bandwidth utilization is often low in typical workloads. High utilization (>50%) is only seen during sustained bulk transfers like:
- Large file copies
- Video streaming
- High-speed storage operations

## Advanced Topics

### Creating Custom Donor Profiles

To create a new donor profile with TLP data:

1. Capture the real device's PCIe configuration space
2. Measure typical transaction patterns
3. Record link negotiation results
4. Create JSON with all fields

See existing profiles in `donorrs/` for examples.

### Interpreting Simulation Results

The simulator generates realistic transaction patterns based on:
- Device type (storage, network, graphics, etc.)
- Typical burst sizes
- Read/write ratios
- Latency characteristics

Results are statistical approximations, not exact replicas of hardware behavior.

### Form Factor Constraints

Current hardware targets (Artix-7) have these limits:
- PCIe Gen1 only (2.5 GT/s)
- x1 or x4 lane configurations
- Limited to form factors defined in `src/chipsets.py`

TLP encoding supports Gen1-4 for future hardware compatibility and behavioral emulation.

## Performance Tips

### Simulation Duration

- Short simulations (10-100ms): Quick validation
- Medium simulations (100-1000ms): Pattern analysis
- Long simulations (1000+ms): Bandwidth profiling

Longer simulations provide more accurate statistical data but take more time to process.

### Profile Comparison

When comparing profiles, focus on:
- Link speed/width differences (major bandwidth impact)
- Max payload size (affects efficiency)
- FIFO depths (affects burst handling)
- Behavioral latencies (affects responsiveness)

## References

### PCIe Specifications & Documentation

- PCIe Base Specification 3.0 / 4.0 / 5.0 — Transaction Layer encoding, completion
  timeout mechanisms, MPS/MRRS negotiation rules
- Xilinx 7-Series FPGAs PCIe Block User Guide (UG480) — Artix-7 PCIe IP core
  TLP handling, buffer depth configuration, link training
- TLP format documentation in `src/tlp_analyzer.py`

### Recommended GitHub Repositories

- **[ufrisk/pcileech-fpga](https://github.com/ufrisk/pcileech-fpga)** — Reference
  FPGA DMA toolkit.  The TLP handler in pcileech processes config-space reads/writes,
  memory reads/writes, completions, and DMA transfers.  All modern devices (EnigmaX1,
  CaptainDMA, ZDMA) negotiate at Gen2 x1 (5.0 GT/s, ~190 MB/s) — our form factor
  database includes Gen2 to match this.  Key TLP-relevant files:
  - `pcileech_pcie_cfg_a7.sv` — config-space TLP handler
  - `pcileech_fifo.sv` — `rw[203]` shadow COE flag; FIFO buffer management
  - `pcileech_tlps128_bar_controller.sv` — BAR memory read/write TLP responses

- **[JPShag/PCILeech-DMA-Firmware](https://github.com/JPShag/PCILeech-DMA-Firmware)** —
  The guide's §10 (TLP Emulation) and §14.1 (Timing Accuracy) are especially relevant:
  - **Completion timeout matching**: The host driver expects completions within a
    device-specific timeout window.  Mismatches cause driver timeout errors that
    trigger detection.  Our TLP frames now encode `completion_timeout_us` from
    the donor profile's `device_behavior.completion_timeout_range`.
  - **MPS/MRRS negotiation**: The host negotiates Max Payload Size and Max Read
    Request Size during device enumeration.  The donor profile values must match
    what the real device advertises.  Our `tlp_analysis.max_payload_size` and
    `max_read_request` fields drive this.
  - **Request/completion matching**: Every MemRd TLP must produce a matching
    completion with correct byte count and requester ID.  Our TLP capability
    flags (`TLP_CAP_COMPLETION`) indicate this is supported.
  - **FIFO depth sizing**: The guide explains that undersized FIFOs cause
    back-pressure that alters TLP timing patterns — a detection vector.  Our
    per-donor FIFO depth encoding (`tx_fifo_depth`/`rx_fifo_depth`) addresses
    this.

- **[JPShag/pcileech-wifi](https://github.com/JPShag/pcileech-wifi)** — WiFi adapter
  emulation demonstrates minimal TLP activity patterns.  WiFi devices have lower
  TLP throughput than storage or GPU devices, making them less likely to trigger
  behavioral detection based on high DMA activity.  The `EEPROM_MAC0/1/2` register
  overrides in `PIO_EP_MEM_ACCESS.v` show how BAR TLP responses can be spoofed.

- **[HeavenFYouMissed/dma-firmware-shadow-emulation-guide-2026](https://github.com/HeavenFYouMissed/dma-firmware-shadow-emulation-guide-2026)** —
  The guide's TLP pattern optimisation section explains:
  - **Behavioral fingerprinting**: Anti-cheat systems monitor TLP timing, burst
    patterns, and request depths.  If FIFO depths don't match the donor, burst
    sizes will differ from what the driver expects.
  - **Completion latency**: Response timing must approximate the real device.
    Our `device_behavior.avg_mem_read_latency_ns` and `avg_mem_write_latency_ns`
    fields capture this for reference.
  - **Config-space TLP behaviour**: Writemask inconsistencies cause detection when
    the OS probes registers (writes a value, reads back, checks if bits stuck).
    Our PCIe/PM/MSI capability writemasks in `shadow_config.py` address this.

- **[aws/aws-fpga](https://github.com/aws/aws-fpga)** — AWS FPGA development kit;
  demonstrates PCIe IP core TLP buffer configuration and completion timeout
  parameter tuning in Vivado.

### TLP Frame Fields (v2 Encoding)

| Word | Field | Source |
|------|-------|--------|
| [0] | `MAGIC_TLP` | Fixed sentinel |
| [1] | Version (2) | Format version |
| [2] | Capability flags | `tlp_analysis.capabilities` |
| [3] | Link width | `tlp_analysis.link_width` |
| [4] | Link speed | `tlp_analysis.link_speed` (donor-native Gen1-4) |
| [5] | TX FIFO depth | `tlp_analysis.tx_fifo_depth` |
| [6] | RX FIFO depth | `tlp_analysis.rx_fifo_depth` |
| [7] | DMA BAR offset | `tlp_analysis.dma_bar_offset` |
| [8] | DMA enabled | `tlp_analysis.dma_enabled` |
| [9] | Completion timeout (µs) | `device_behavior.completion_timeout_range` (upper bound) |
| [10] | XOR checksum | Integrity check over [0..9] |

### Extended Capability Impact on TLP Behavior

Extended capabilities affect TLP processing patterns in ways that behavioral
analysis systems may detect:

**AER (Advanced Error Reporting)**
- When AER is present, the device must handle error TLPs (Uncorrectable/Correctable)
  correctly.  Error reporting enables the host to send ECRC-protected TLPs and
  expect proper error acknowledgment.  If the emulated device advertises AER
  capability but doesn't process error TLPs correctly, it becomes a detection vector.
- Our writemask generation (`shadow_config.py`) ensures AER registers are writable
  where required (error status W1C, masks RW, ECRC enable bits).

**LTR (Latency Tolerance Reporting)**
- LTR affects ASPM negotiation timing.  When a device reports LTR capability,
  the OS expects it to send LTR messages indicating latency requirements.
  The writemask allows the host to set Max Snoop/No-Snoop latency values.
- Important for laptop targets where aggressive power management is active.

**MSI-X vs MSI**
- MSI-X enables per-queue interrupt steering (critical for NVMe and NICs).
  The interrupt model must match the donor: if the donor uses MSI-X, the
  emulated device must advertise MSI-X capability and handle MSI-X table
  reads/writes in BAR space.
- Our `tlp_device_profiles.py` tracks `interrupt_model` per device to ensure
  correct MSI vs MSI-X selection.

### FIFO Depth Behavioral Fingerprinting

TX/RX FIFO depths create observable behavioral patterns:

| Device Class | Typical TX FIFO | Typical RX FIFO | Pattern |
|-------------|----------------|----------------|---------|
| SATA AHCI | 16 | 16 | Moderate, steady DMA bursts |
| NVMe | 64-128 | 64-128 | Deep queues, high throughput |
| GbE NIC | 16-256 | 16-256 | Variable, bursty traffic |
| USB 3.x | 16 | 16 | Moderate, isochronous patterns |
| WiFi | 32-64 | 32-64 | Bursty scan/probe patterns |
| Audio | 8 | 8 | Small, periodic transfers |
| SMBus | 8 | 8 | Minimal, infrequent |

Mismatched FIFO depths can be detected by monitoring:
1. Outstanding request depth (max concurrent pending TLPs)
2. Completion coalescing behavior (deep FIFOs batch more completions)
3. Back-pressure signaling frequency

### Completion Timeout Range Matching

The completion timeout must match the donor device's behavior to avoid driver-side
timeout errors and detection:

| Range String | Upper Bound (µs) | Typical Devices |
|-------------|-----------------|----------------|
| `50us-1ms` | 1000 | SMBus, legacy controllers |
| `50us-10ms` | 10000 | SATA, USB, basic NICs |
| `50us-50ms` | 50000 | NVMe, WiFi, high-perf NICs |
| `50us-100ms` | 100000 | GPUs, complex controllers |

Our `_parse_timeout_range_us()` in `dna_bin_gen.py` extracts the upper bound
from the donor profile's `device_behavior.completion_timeout_range` string and
encodes it into the TLP v2 frame for accurate timing emulation.

### Device-Specific Profile Database

`tlp_device_profiles.py` provides behavioral reference data for 15+ real devices:

**Samsung 980 PRO** (144D:A809) — Gen4 x4 NVMe, 128-deep FIFOs, 50-70ns latency
**Realtek RTL8111H** (10EC:8168) — Gen1 x1 GbE, 16-deep FIFOs, MSI, common motherboard NIC
**Realtek RTL8125B** (10EC:8125) — Gen2 x1 2.5GbE, 128-deep FIFOs, MSI-X, gaming boards
**Intel I225-V** (8086:15F3) — Gen2 x1 2.5GbE, 256-deep FIFOs, Raptor Lake/Dragon Range
**Broadcom BCM5720** (14E4:165F) — Gen2 x1 GbE, 256-deep FIFOs, enterprise/server NIC
**Qualcomm QCA6174** (168C:003E) — Gen1 x1 WiFi 5, 32-deep FIFOs, laptop ubiquitous

These profiles are automatically selected via `get_profile(vid, did, class_code)`
with resolution order: device-specific → class-level → defaults.

## Support

For issues or questions:
1. Check donor profile validation: `python tlp_capture.py validate --profile <file>`
2. Review test cases in `tests/test_all.py`
3. Examine source code in `src/tlp_analyzer.py`
4. Check TLP device profiles: `src/tlp_device_profiles.py`
5. Examine extended capability support: `src/shadow_config.py`, `src/cap_layout.py`

## License

This TLP analyzer is part of the bruh3 DNA-locked bitstream generator project.
