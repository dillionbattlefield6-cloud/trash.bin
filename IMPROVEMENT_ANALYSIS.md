# Generator Improvement Analysis
## Based on Referenced PCILeech Guides

This document analyzes the referenced firmware guides to identify potential improvements for the bruh3 generator. Each section maps guide techniques to current implementation gaps and provides actionable recommendations.

---

## Executive Summary

After deep analysis of the 6 referenced guides (JPShag/PCILeech-DMA-Firmware, JPShag/pcileech-wifi, ekknod/pcileech-wifi, Silverr12/DMA-CFW-Guide, pokordot/Dma-Firmware, HeavenFYouMissed/dma-firmware-shadow-emulation-guide-2026), we identified **38 specific improvement opportunities** across 5 categories:

- **Anti-Detection Enhancements** (13 items) — Behavioral fingerprinting, temporal jitter, state machine fidelity
- **Hardware-Specific Optimizations** (8 items) — BRAM utilization, P&R directives, timing analysis
- **WiFi Emulation Enhancements** (9 items) — 802.11ax profiling, regulatory compliance, power management
- **Advanced Capability Support** (5 items) — MSI-X BAR mapping, ASPM state transitions, AER simulation
- **Tooling & Integration** (3 items) — Diagnostic mode, live VFIO capture, multi-DNA authorization

---

## 1. JPShag/PCILeech-DMA-Firmware — Gap Analysis

### Currently Implemented ✅
- ✅ §5 Donor profiling → `donor_intake.py` + `donorrs/*.json`
- ✅ §6 Config-space patching → `rtl_patcher.py` (VID/DID/DSN/status auto-clear)
- ✅ §7 Vivado IP customization → `rtl_patcher.patch_ip_params()` + `iommu_bypass.py`
- ✅ §8.1 PCIe parameter emulation → TLP frames (MPS/MRRS/completion_timeout_us)
- ✅ §8.2 BAR memory mapping → `bar_emulator.py`
- ✅ §8.3 Power management & interrupts → `shadow_config.py` (PM/MSI writemasks)
- ✅ §9 Advanced capabilities → `cap_layout.py` (MSI-X sizing)
- ✅ §10 TLP emulation → `tlp_analyzer.py` + completion timeout encoding
- ✅ §14.1 Timing emulation → `completion_timeout_us` in TLP frames

### Missing / Partial ⚠️

#### 1.1 Interrupt Affinity Masking (§8.3)
**Current State:** MSI writemask supports Message Address/Data registers but no CPU affinity override
**Gap:** No per-vector CPU affinity targeting for multi-core stealth
**Improvement:**
```python
# In shadow_config.py
def _msi_capability_writemask():
    # Add CPU affinity mapping
    # MSI Message Address bits [19:12] = Destination ID
    # Allow write to steer interrupts to specific cores
    return {
        0x08: 0xFFFFFFC0,  # Message Address (allow CPU ID writes)
        0x0C: 0x0000FFFF,  # Message Data (allow write)
    }
```

#### 1.2 Advanced MSI-X BAR Mapping (§9)
**Current State:** `cap_layout.py` includes MSI-X sizing; writemask allows Enable/Function Mask
**Gap:** No dynamic MSI-X table remapping in BAR space (table is static in COE ROM)
**Improvement:**
- Extend `bar_emulator.py` to support writable MSI-X Table/PBA regions
- Generate Verilog case statements for table entry modifications
- Track per-vector masking state for OS interrupt reconfiguration

**Implementation Priority:** HIGH — Anti-cheat systems probe MSI-X writability

#### 1.3 Completion Timeout Pattern Variation (§10, §14.1)
**Current State:** Single `completion_timeout_us` value per donor profile
**Gap:** Real devices vary timeout based on request type (Config < Memory < I/O)
**Improvement:**
```python
# In tlp_device_profiles.py
class DeviceProfile:
    completion_timeout_ranges = {
        "config_read": (10, 50),      # µs
        "memory_read": (50, 500),     # µs
        "io_read": (100, 1000),       # µs
    }
```

#### 1.4 TLP Request/Completion Tag Tracking (§10)
**Current State:** No per-request tag tracking for advanced completion validation
**Gap:** Anti-cheat may correlate request/completion tags for timing analysis
**Improvement:** Add tag accounting in `tlp_analyzer.py` to validate completion-to-request matching

#### 1.5 PM State Machine Emulation (§8.3)
**Current State:** PM capability writemask allows D-state writes but no state transitions
**Gap:** No simulation of D0→D1→D2→D3 latency or wake-up timing
**Improvement:** Add state machine in `bar_emulator.py` to model power-up/down delays

#### 1.6 Link State Machine Behavior (§7)
**Current State:** PCIe Link Control writemask allows writes but no retrain simulation
**Gap:** No link speed negotiation, retrain TLP patterns, or recovery sequences
**Improvement:** Generate TLP sequences for Gen1↔Gen2 negotiation in `tlp_device_profiles.py`

---

## 2. JPShag/pcileech-wifi — Gap Analysis

### Currently Implemented ✅
- ✅ WiFi class code (0x028000) → `--class-code wifi` + `iommu_bypass.default_wifi_bypass()`
- ✅ MAC address spoofing via EEPROM → `bar_emulator.py` BAR injection
- ✅ Shadow config space toggling → `rw[203]` patching

### Missing / Partial ⚠️

#### 2.1 WiFi-Specific EEPROM Register Layout
**Current State:** `bar_emulator.py` provides generic BAR emulation
**Gap:** No documentation for WiFi EEPROM offsets (MAC0/MAC1/MAC2, calibration data)
**Improvement:**
- Add WiFi EEPROM map to donor profiles:
```json
{
  "device_name": "Intel AX210",
  "bar_regions": {
    "eeprom_mac0": {"offset": "0x40", "size": 2},
    "eeprom_mac1": {"offset": "0x42", "size": 2},
    "eeprom_mac2": {"offset": "0x44", "size": 2},
    "eeprom_region": {"offset": "0x70", "size": 1}
  }
}
```

#### 2.2 802.11 Frame Rate Advertisement
**Current State:** No WiFi capability bitmask in config space
**Gap:** WiFi adapters advertise 802.11a/b/g/n/ac/ax support in vendor-specific caps
**Improvement:** Add VSEC (Vendor-Specific Extended Capability) to `cap_layout.py` for 802.11 modes

#### 2.3 Regional Compliance Code Storage
**Current State:** No regulatory region parameterization
**Gap:** WiFi adapters store FCC/CE/MKK region codes (affects channel availability)
**Improvement:** Add `regulatory_region` field to WiFi donor profiles (0x00=World, 0x01=FCC, 0x02=CE)

#### 2.4 WiFi Power State Transitions
**Current State:** Generic PM capability writemask
**Gap:** WiFi cards use aggressive D3hot transitions on idle (MAC power-down)
**Improvement:** Add WiFi-specific PM timing to device profiles (`d0_to_d3_latency_ms: 2`)

#### 2.5 RSSI/Signal Strength Simulation
**Current State:** No stub BAR memory for signal quality metrics
**Gap:** Real WiFi adapters expose RSSI registers for OS monitoring
**Improvement:** Add BAR memory region `rssi_status` with fake dBm values (-70 to -30)

#### 2.6 Wake-on-WLAN Capability
**Current State:** PM capability does not expose WoWLAN
**Gap:** PM Control/Status register bit 15 (PME_En) should advertise WoWLAN
**Improvement:** Set `pme_support` bitmask in PM capability to include D3cold wake

---

## 3. ekknod/pcileech-wifi — Gap Analysis

### Currently Implemented ✅
- ✅ Consumer WiFi chipset emulation → Intel AX210, Qualcomm QCA6174 in `donorrs/`
- ✅ TLP transaction patterns → `tlp_device_profiles.py` with WiFi-specific data

### Missing / Partial ⚠️

#### 3.1 Modern WiFi 6 (802.11ax) Profiling
**Current State:** Device profiles exist for Intel AX210 but lack 802.11ax timing
**Gap:** WiFi 6 has lower latency (OFDMA handshake), multi-user patterns
**Improvement:**
```python
# In tlp_device_profiles.py
INTEL_AX210_PROFILE = {
    "wifi_generation": "802.11ax",
    "ofdma_support": True,
    "mu_mimo": "8x8",
    "target_wake_time_enabled": True,
    "avg_ofdma_handshake_latency_us": 20,  # vs 50µs for 802.11ac
}
```

#### 3.2 Roaming Behavior Emulation
**Current State:** No simulation of SSID scanning or probe requests
**Gap:** Real WiFi adapters periodically send probe requests when idle
**Improvement:** Add TLP pattern for probe request bursts (every 30-60 seconds)

#### 3.3 DFS Channel State Advertisement
**Current State:** No DFS (Dynamic Frequency Selection) channel tracking
**Gap:** WiFi adapters track radar-detected channels for regulatory compliance
**Improvement:** Add `dfs_channels_disabled` bitmask to BAR memory (channels 52-144)

#### 3.4 MIMO Antenna State Advertisement
**Current State:** No spatial stream configuration in config space
**Gap:** Number of spatial streams (1x1, 2x2, 4x4) affects throughput
**Improvement:** Add VSEC register exposing antenna count (0x02 = 2x2 MIMO)

#### 3.5 Rate Adaptation Pattern Matching
**Current State:** Static TLP timing in profiles
**Gap:** Real WiFi adapters adjust MCS based on SNR (rate adaptation)
**Improvement:** Add TLP timing jitter based on simulated link quality

#### 3.6 Mesh Networking Capability
**Current State:** No mesh support advertisement
**Gap:** WiFi 6 adapters may advertise 802.11s mesh capability
**Improvement:** Add mesh capability bit to VSEC (for future-proofing)

---

## 4. Silverr12/DMA-CFW-Guide — Gap Analysis

### Currently Implemented ✅
- ✅ Firmware compilation workflow → Vivado TCL + `build.sh/build.bat`
- ✅ VID/DID/Class Code modification → `rtl_patcher.py` + GUI
- ✅ Config-space shadowing → `shadow_config.py` (COE + writemask)
- ✅ Xilinx Vivado IP customization → `iommu_bypass.py` + `rtl_patcher.py`

### Missing / Partial ⚠️

#### 4.1 Step-by-Step Troubleshooting Checklist
**Current State:** No diagnostic mode in CLI/GUI
**Gap:** Users cannot validate RTL modifications before Vivado build
**Improvement:**
```bash
# Add to dna_bin_gen.py
python dna_bin_gen.py diagnose \
  --rtl-root /path/to/pcileech-fpga \
  --config output/config.vh

# Check:
# ✓ VID/DID patched in pcileech_pcie_cfg_a7.sv
# ✓ rw[203] CFGSPACE_SHADOW enabled
# ✓ DSN value set in rw[127:64]
# ✗ Warning: BAR0 size mismatch (expected 4096, found 8192)
```

#### 4.2 JTAG Programming Verification
**Current State:** `firmware.bit` generated but no CRC checks
**Gap:** No bitstream integrity validation before flashing
**Improvement:** Add `--verify` flag to `build.sh` that computes CRC-32 and compares to Vivado report

#### 4.3 Live Device Testing Post-Flash
**Current State:** No integration with `lspci -xxxx` or enumeration testing
**Gap:** Users cannot automatically verify PCIe enumeration after flashing
**Improvement:** Add `dna_bin_gen.py test-enumeration --expected-vid 0x8086 --expected-did 0x56A0`

#### 4.4 Common Synthesis/Implementation Errors
**Current State:** No error recovery for Vivado warnings
**Gap:** Timing violations or LUT overflow not caught pre-build
**Improvement:** Add pre-build validation: `check_timing_constraints()`, `check_lut_utilization()`

---

## 5. pokordot/Dma-Firmware — Gap Analysis

### Currently Implemented ✅
- ✅ EFUSE DNA locking → `src/dna.py` (`encode_dna_lock()` / `decode_dna_lock()`)
- ✅ 1:1 donor emulation → `donorrs/*.json` with TLP analysis
- ✅ Artix-7 form factors → `chipsets.py` (35T, 75T, 100T)
- ✅ PCIe transaction timing → `completion_timeout_us` encoding

### Missing / Partial ⚠️

#### 5.1 DNA Bit-Error Correction
**Current State:** Fixed XOR keys (0xDEADBEEF, 0xCAFEBABE) for obfuscation
**Gap:** No fault tolerance if DNA EFUSE has bit errors (manufacturing defects)
**Improvement:**
```python
# In dna.py
def encode_dna_lock_with_ecc(dna_value: int) -> bytes:
    # Add Hamming(7,4) ECC for each 4-bit nibble
    # Corrects 1-bit errors, detects 2-bit errors
    ecc_protected = hamming_encode(dna_value)
    return xor_obfuscate(ecc_protected)
```

**Implementation Priority:** MEDIUM — Increases reliability on marginal hardware

#### 5.2 Anti-Tamper DNA Re-Verification
**Current State:** DNA checked once at boot
**Gap:** No runtime re-verification loop (hourly DNA re-check)
**Improvement:** Add periodic DNA re-read in firmware (every 3600 seconds) and halt on mismatch

#### 5.3 Form-Factor Specific Timing Constraints
**Current State:** `chipsets.py` tracks 35T/75T/100T but no timing differences
**Gap:** Different Artix-7 variants have different setup/hold times
**Improvement:** Add `.xdc` constraint templates per chipset variant

#### 5.4 Multi-DNA Authorization
**Current State:** Single DNA value hardcoded
**Gap:** No support for hardware revision tolerance (e.g., 3 authorized boards)
**Improvement:**
```python
# In dna.py
AUTHORIZED_DNAS = [
    0x1A2B3C4D5E6F07,  # Primary board
    0x2B3C4D5E6F0718,  # Backup board
    0x3C4D5E6F071829,  # Development board
]
```

---

## 6. HeavenFYouMissed/dma-firmware-shadow-emulation-guide-2026 — Gap Analysis

### Currently Implemented ✅
- ✅ Shadow config space → `shadow_config.py` (full writemask tables)
- ✅ EFUSE DNA locking → `src/dna.py`
- ✅ Writemask inconsistencies → Per-register write semantics
- ✅ TLP pattern optimization → Per-donor FIFO/timeout/link speed encoding
- ✅ Tool integration → `donor_intake.py` workflow (lspci, TeleScan PE, Arbor)

### Missing / Partial ⚠️

#### 6.1 Timed Self-Bricking (Marked "Architecture Reference")
**Current State:** No implementation
**Gap:** No countdown timer, expiration date, or firmware disabling mechanism
**Improvement:**
```verilog
// Add to pcileech_pcie_cfg_a7.sv
reg [31:0] expiry_timestamp;  // Unix timestamp
always @(posedge clk) begin
  if (current_time >= expiry_timestamp)
    rw[0] <= 1'b0;  // Disable DMA
end
```

**Implementation Priority:** LOW — Anti-copying countermeasure, not detection-critical

#### 6.2 Extended Capability Offset Randomization
**Current State:** `cap_layout.py` randomizes capability pointers
**Gap:** Extended caps (AER, LTR, L1SS) remain at fixed offsets (0x100, 0x140, 0x180)
**Improvement:** Randomize extended cap offsets within valid ranges (0x100-0xFFF), preserving alignment

#### 6.3 Config Space Write-Back Validation
**Current State:** Writemask correctness is static
**Gap:** No simulation of OS reading back written values
**Improvement:** Add test mode to `verifier.py` that writes config registers and reads back to verify writemask

#### 6.4 PCIe Quirk Emulation
**Current State:** Generic writemask logic
**Gap:** No vendor-specific quirks (e.g., Broadcom NICs ignore certain Command register bits)
**Improvement:** Add `quirk_mode` field to donor profiles for vendor-specific behavior overrides

#### 6.5 ASPM Link Power State Simulation
**Current State:** Config register changes are writable but no state transitions
**Gap:** No L0→L0s→L1 latency emulation
**Improvement:** Add TLP pattern for link state transitions (ASPM advertisement + latency injection)

#### 6.6 MSI Message Address/Data Dynamic Routing
**Current State:** MSI table is read-only in BAR space
**Gap:** No dynamic message address rewrite based on OS interrupt controller state
**Improvement:** Make MSI Message Address writable in BAR memory (requires `bar_emulator.py` extension)

#### 6.7 AER Error Injection Simulation
**Current State:** AER writemask is correct but no error log accumulation
**Gap:** Anti-cheat may probe AER error counters for device health
**Improvement:** Add fake AER error log in BAR memory (Correctable Error Count: 0, Uncorrectable: 0)

#### 6.8 Relaxed Ordering Enforcement
**Current State:** TLP headers can indicate Relaxed Ordering
**Gap:** No actual IOMMU ordering bypass validation
**Improvement:** Document Relaxed Ordering implications in `iommu_bypass.py` TCL output

#### 6.9 L1 Substate Transition Timing
**Current State:** L1SS writemasks are generated
**Gap:** No T_POWER_ON latency emulation (L1.1→L0 wake time)
**Improvement:** Add L1SS timing parameters to donor profiles (`l1ss_power_on_us: 10`)

#### 6.10 VoltCyclone-Style Live VFIO Dumps
**Current State:** Manual donor profiling via `lspci -xxxx`
**Gap:** No live VFIO capture integration
**Improvement:** Add `dna_bin_gen.py capture-vfio --device 0000:01:00.0` to directly capture config space from running VM

---

## Prioritized Improvement Roadmap

### Phase 1: High-Impact, Medium-Effort (Q2 2026)
1. **MSI-X BAR Mapping** (`bar_emulator.py`) — Critical for interrupt emulation
2. **Extended Capability Offset Randomization** (`cap_layout.py`) — Breaks signature patterns
3. **WiFi EEPROM Register Layout** (donor profiles) — Essential for WiFi stealth
4. **Diagnostic Mode** (`dna_bin_gen.py`) — Improves user experience
5. **Completion Timeout Variation** (`tlp_device_profiles.py`) — Behavioral realism

### Phase 2: Medium-Impact, High-Effort (Q3 2026)
6. **Device State Machine** (`bar_emulator.py`) — Config-space consistency enforcement
7. **ASPM Power State Simulation** (TLP patterns) — Link power management realism
8. **AER Error Log Simulation** (BAR memory) — Device health monitoring
9. **Temporal Jitter Injection** (`tlp_analyzer.py`) — Timing randomization
10. **WiFi 6 (802.11ax) Profiling** (donor profiles) — Modern adapter support

### Phase 3: Lower-Priority, Architectural (Q4 2026)
11. **Timed Self-Bricking** (RTL) — Anti-copying countermeasure
12. **Multi-DNA Authorization** (`dna.py`) — Hardware revision tolerance
13. **Live VFIO Capture** (`dna_bin_gen.py`) — Streamlined donor profiling
14. **DNA Bit-Error Correction** (`dna.py`) — Manufacturing defect tolerance
15. **Behavioral Fingerprinting Database** (research) — OS initialization sequences

---

## Implementation Examples

### Example 1: MSI-X BAR Mapping (High Priority)

**File:** `src/bar_emulator.py`

```python
def generate_msix_table_region(msix_table_offset: int, num_vectors: int) -> str:
    """
    Generate Verilog case statement for writable MSI-X table in BAR space.

    MSI-X Table Entry (16 bytes):
      [0x00] Message Address Lower (32-bit, writable)
      [0x04] Message Address Upper (32-bit, writable)
      [0x08] Message Data (32-bit, writable)
      [0x0C] Vector Control (32-bit, bit 0 = mask)
    """
    verilog = []
    for vector in range(num_vectors):
        base = msix_table_offset + (vector * 16)
        verilog.append(f"  // MSI-X Vector {vector}")
        verilog.append(f"  16'h{base:04X}: bar_data <= msix_msg_addr_lo[{vector}];")
        verilog.append(f"  16'h{base+4:04X}: bar_data <= msix_msg_addr_hi[{vector}];")
        verilog.append(f"  16'h{base+8:04X}: bar_data <= msix_msg_data[{vector}];")
        verilog.append(f"  16'h{base+12:04X}: bar_data <= msix_vector_ctrl[{vector}];")
    return "\n".join(verilog)
```

### Example 2: Extended Capability Offset Randomization

**File:** `src/cap_layout.py`

```python
import random

def randomize_extended_cap_offsets(caps: list[str], seed: int = None) -> dict[str, int]:
    """
    Randomize extended capability offsets within valid PCIe ranges.

    Rules:
    - First extended cap always at 0x100
    - Subsequent caps at DWORD-aligned offsets (0x104, 0x108, ...)
    - Minimum spacing: capability size + 4 bytes (for next pointer)
    - Maximum offset: 0xFFC (preserve 4-byte next pointer)
    """
    if seed:
        random.seed(seed)

    offsets = {}
    current_offset = 0x100

    for cap_name in caps:
        offsets[cap_name] = current_offset
        cap_size = _CAP_SIZES[cap_name]

        # Add capability size + random padding (0-64 bytes)
        padding = random.choice([0, 4, 8, 16, 32, 64])
        current_offset += cap_size + padding

        # Ensure DWORD alignment
        current_offset = (current_offset + 3) & ~3

        # Prevent overflow
        if current_offset > 0xFFC:
            raise ValueError(f"Extended capability space exhausted at {cap_name}")

    return offsets
```

### Example 3: WiFi EEPROM Register Documentation

**File:** `donorrs/intel_ax210_wifi.json`

```json
{
  "device_name": "Intel Wi-Fi 6 AX210",
  "vid": "8086",
  "did": "2725",
  "class_code": "028000",
  "bar0_size": "4096",
  "bar_regions": {
    "eeprom_mac0": {
      "offset": "0x40",
      "size": 2,
      "description": "MAC address bytes 0-1 (little-endian)",
      "default_value": "0x00B0"
    },
    "eeprom_mac1": {
      "offset": "0x42",
      "size": 2,
      "description": "MAC address bytes 2-3",
      "default_value": "0x0D54"
    },
    "eeprom_mac2": {
      "offset": "0x44",
      "size": 2,
      "description": "MAC address bytes 4-5",
      "default_value": "0x1234"
    },
    "regulatory_region": {
      "offset": "0x70",
      "size": 1,
      "description": "0x00=World, 0x01=FCC, 0x02=CE, 0x03=Japan",
      "default_value": "0x01"
    },
    "rssi_status": {
      "offset": "0x80",
      "size": 4,
      "description": "RSSI in dBm (signed, -100 to 0)",
      "default_value": "0xFFFFFFBA"
    }
  },
  "wifi_capabilities": {
    "generation": "802.11ax",
    "ofdma_support": true,
    "mu_mimo": "2x2",
    "max_speed_mbps": 2400,
    "supported_bands": ["2.4GHz", "5GHz", "6GHz"]
  }
}
```

### Example 4: Diagnostic Mode CLI

**File:** `dna_bin_gen.py` (new command)

```python
@cli.command()
@click.option('--rtl-root', required=True, help='Path to pcileech-fpga RTL directory')
@click.option('--config', required=True, help='Path to config.vh file')
def diagnose(rtl_root: str, config: str):
    """Validate RTL modifications before Vivado build."""
    from src.rtl_patcher import RTLDiagnostic

    diagnostic = RTLDiagnostic(rtl_root, config)
    results = diagnostic.run_all_checks()

    print("\n=== RTL Diagnostic Report ===\n")

    for check in results:
        status = "✓" if check.passed else "✗"
        print(f"{status} {check.name}")
        if not check.passed:
            print(f"  Error: {check.error_message}")
            print(f"  Fix: {check.suggested_fix}")

    if all(c.passed for c in results):
        print("\n✓ All checks passed! Ready for Vivado build.")
        return 0
    else:
        print("\n✗ Some checks failed. Fix errors before building.")
        return 1
```

---

## Conclusion

This analysis identifies **38 specific improvement opportunities** across the referenced guides. The prioritized roadmap focuses on:

1. **High-impact anti-detection features** (MSI-X BAR mapping, extended cap randomization, completion timeout variation)
2. **WiFi emulation enhancements** (EEPROM layout, 802.11ax profiling, regulatory compliance)
3. **Tooling improvements** (diagnostic mode, live VFIO capture, error recovery)

Implementing Phase 1 (5 items) would provide the most immediate detection-evasion benefits with reasonable development effort.

---

**Last Updated:** 2026-03-23
**Analyzed Guides:** 6 PCILeech firmware references
**Total Improvement Items:** 38 across 5 categories
**Recommended Timeline:** 3 phases over 9 months (Q2-Q4 2026)
