# 75T Firmware Flash — Enigma X1 / CaptainDMA 75T Complete Flashing Guide

**Target FPGA:** Xilinx XC7A75T-FGG484-2  
**SPI Flash:** 16 MB (128 Mbit) onboard SPI NOR  
**PCIe:** Gen2 x1 (5.0 GT/s, ~200 MB/s DMA throughput)  
**USB Bridge:** FTDI FT601Q (USB 3.0, 66 MHz FIFO clock)  
**JTAG Programmer:** WCH CH347 (USB 480 Mbps, JTAG + SPI)  

---

## Overview

This folder contains everything needed to flash a bruh3-generated firmware `.bin` onto an **Enigma X1** or **CaptainDMA 75T** DMA card. The process has three stages:

| Step | Folder | Purpose |
|------|--------|---------|
| **1. DLL Patch** | `1. DLL Patch/` | Install Visual C++ runtime DLLs required by the flash tool and DMA test |
| **2. Firmware Flash** | `2. Firmware_Flash_Tool/` | CH347FPGATool — writes the `.bin` to the FPGA's onboard SPI NOR flash |
| **3. DMA Test** | `3. FPGA DMA Test/` | Validates the flashed firmware works end-to-end with LeechCore/VMM |

---

## Prerequisites

### Hardware
- **Enigma X1** or **CaptainDMA 75T** board (XC7A75T-FGG484-2)
- **CH347 USB-JTAG programmer** (WCH CH347, USB VID `1A86` PID `55DD`)
- **USB 3.0 cable** (for FT601 data channel between DMA card and reader PC)
- **Two PCs**: Target PC (DMA card installed in PCIe slot) and Reader PC (connected via USB)

### Software
- **Python 3.10+** (for bitstream generation and pre-flash validation)
- **Windows 10/11** (CH347FPGATool is Windows-only; the GUI is Qt6-based)
- **CH347 drivers** — installed automatically when CH347 is plugged in, or from [WCH CH347 GitHub](https://github.com/WCHSoftGroup/ch347)

### Generated Firmware
Before flashing, generate a firmware `.bin` using bruh3:

```bash
# Generate a DNA-locked firmware for 75T (Enigma X1)
python dna_bin_gen.py generate \
    --dna 0x<YOUR_57BIT_DNA> \
    --chipset artix7-75t \
    --form-factor pcie-x1-gen2 \
    -o output/ \
    --output-file firmware.bin

# ALWAYS pre-validate before flashing
python dna_bin_gen.py preflash output/firmware.bin --chipset artix7-75t
```

The output `firmware.bin` will be **3,825,864 bytes (3.65 MB)**, SPIx4 bit-swapped, ready for CH347FPGATool.

---

## Step 1: DLL Patch

### What It Does

Installs Visual C++ runtime libraries required by CH347FPGATool and the DMA test tool. These are standard Microsoft redistributable DLLs.

### Instructions

1. Open `1. DLL Patch/`
2. Copy the contents of `System32/` to `C:\Windows\System32\`
3. Copy the contents of `SysWOW64/` to `C:\Windows\SysWOW64\`

> **⚠ IMPORTANT:** Do **NOT** replace existing files. Only add files that are missing. Windows already has these DLLs if you have Visual Studio or the VC++ Redistributable installed. If a file already exists, skip it.

### Files Provided

| Folder | Files | Purpose |
|--------|-------|---------|
| `System32/` | `ucrtbase.dll`, `vcruntime140.dll`, `vcruntime140_1.dll` + debug variants | 64-bit Universal CRT + VC++ runtime |
| `SysWOW64/` | `ucrtbase.dll`, `vcruntime140.dll` + debug variants | 32-bit Universal CRT + VC++ runtime |

### Alternative

Instead of manually copying DLLs, install the [Visual C++ Redistributable](https://learn.microsoft.com/en-us/cpp/windows/latest-supported-vc-redist):
- **x64**: `vc_redist.x64.exe`
- **x86**: `vc_redist.x86.exe`

---

## Step 2: Firmware Flash Tool (CH347FPGATool)

### Tool Overview

**CH347FPGATool** (`CH347FpgaDownloadTool.exe`) is a Qt6-based GUI application that programs Xilinx FPGAs via the WCH CH347 USB-JTAG interface. It uses OpenOCD internally for JTAG communication and SPI flash programming.

### How It Works (Technical Details)

The flash process for `.bin` files follows this sequence:

1. **JTAG Chain Detection** — CH347 scans the JTAG chain and reads the FPGA's IDCODE
2. **BSCAN Proxy Upload** — A small boundary-scan bitstream (`bscan_spi_xc7a75t.bit`) is loaded into the FPGA via JTAG. This proxy routes SPI flash commands through the FPGA's JTAG TAP
3. **SPI Flash Identification** — The tool reads the SPI flash JEDEC ID to determine capacity and page size
4. **Erase + Program** — The SPI flash is sector-erased, then the `.bin` file is written page-by-page
5. **Verify** — Each written page is read back and compared (optional but recommended)
6. **FPGA Reset** — A soft reset is issued so the FPGA loads the new configuration from SPI flash

### Step-by-Step Instructions

1. **Connect the CH347 programmer** to the Enigma X1's JTAG header via USB
2. **Launch** `2. Firmware_Flash_Tool/CH347FPGATool/CH347FpgaDownloadTool.exe`
3. **Verify CH347 detected** — The bottom status area should show "Device Connected" or similar
4. **Select FPGA Model**: Choose **`xc7a75t`** from the dropdown
   - This ensures the correct BSCAN proxy (`bscan_spi_xc7a75t.bit`) is used
   - Using the wrong FPGA model will fail at IDCODE verification
5. **Select Download Type**: Choose **BIN file** (writes to SPI flash, persistent across power cycles)
   - BIT mode writes to FPGA RAM only (volatile, lost on power cycle) — not what you want
6. **Select Clock Speed**: **10 MHz** (default, reliable for all cable lengths)
   - 15 MHz and 30 MHz are faster but may fail with long/low-quality USB cables
7. **Select Download File**: Browse to your bruh3-generated `.bin` file
   - Expected size: **3,825,864 bytes** for XC7A75T (artix7-75t)
   - The tool accepts raw SPIx4-encoded `.bin` files directly
8. **Click Download** — Progress bar shows sector erase + page program progress
9. **Wait for completion** — The tool will automatically reset the FPGA after programming
10. **Power cycle the target PC** — Unplug power, hold power button 15 sec, reconnect

### Firmware Compatibility Requirements

For a bruh3-generated `.bin` to be compatible with CH347FPGATool:

| Requirement | Expected Value | How bruh3 Ensures It |
|-------------|---------------|---------------------|
| **File format** | Raw `.bin` (not `.bit`) | `dna_bin_gen.py generate` outputs `.bin` by default |
| **SPIx4 encoding** | Bit-reversed bytes | Default SPIx4 mode; use `--spi-x1` only for x1 bus |
| **IDCODE** | `0x03637093` (XC7A75T) | Embedded in bitstream header, cross-verified at generation |
| **File size** | 3,825,864 bytes | Calibrated from Xilinx UG475 DS181: 30,606,304 config bits |
| **Sync word** | `0xAA995566` (bit-swapped in SPIx4) | Written in preamble, auto-detected by parser |
| **SPI flash** | ≤ 16 MB (128 Mbit) | Raw bitstream is 3.65 MB; fits in 16 MB flash with room |
| **Sector alignment** | 4 KB boundaries | `bitstream.py` sector_align pads to 4 KiB |

### CH347FPGATool Directory Structure

```
2. Firmware_Flash_Tool/CH347FPGATool/
├── CH347FpgaDownloadTool.exe    # Main GUI application (Qt6)
├── Qt6Core.dll                  # Qt6 runtime
├── Qt6Gui.dll
├── Qt6Svg.dll
├── Qt6Widgets.dll
├── libgcc_s_seh-1.dll           # MinGW runtime
├── libstdc++-6.dll
├── libwinpthread-1.dll
├── opengl32sw.dll               # Software OpenGL fallback
├── D3Dcompiler_47.dll           # DirectX shader compiler
├── FPGABit/                     # BSCAN proxy bitstreams for all supported FPGAs
│   ├── bscan_spi_xc7a75t.bit   # ← Used for Enigma X1 / CaptainDMA 75T
│   ├── bscan_spi_xc7a35t.bit   # For PCIeSquirrel / ScreamerM2 / LeetDMA
│   ├── bscan_spi_xc7a100t.bit  # For ZDMA / CaptainDMA 100T
│   ├── bscan_spi_xc7a200t.bit  # For AC701 / FT601
│   └── ... (60+ FPGA variants)
├── OpenOCD_CH347/               # Bundled OpenOCD with CH347 driver support
│   ├── bin/
│   │   ├── openocd.exe          # OpenOCD executable
│   │   ├── ch347.cfg            # CH347 JTAG adapter configuration
│   │   ├── libhidapi-0.dll      # HID API for CH347 communication
│   │   └── libusb-1.0.dll       # USB backend
│   ├── scripts/                 # OpenOCD target/board scripts
│   └── share/                   # OpenOCD data files
├── platforms/                   # Qt platform plugins
├── styles/                      # Qt style plugins
├── translations/                # Qt i18n files
└── README.md                    # Original CH347FPGATool documentation (Chinese)
```

### BSCAN Proxy Bitstreams

The `FPGABit/` directory contains pre-built boundary-scan SPI proxy bitstreams for each supported FPGA. These are small bitstreams that configure the FPGA to act as a bridge between JTAG and SPI flash.

| File | FPGA | Used By |
|------|------|---------|
| `bscan_spi_xc7a75t.bit` | XC7A75T | **Enigma X1, CaptainDMA 75T** |
| `bscan_spi_xc7a35t.bit` | XC7A35T | PCIeSquirrel, ScreamerM2, LeetDMA, CaptainDMA M2/4.1th |
| `bscan_spi_xc7a100t.bit` | XC7A100T | ZDMA, CaptainDMA 100T |
| `bscan_spi_xc7a200t.bit` | XC7A200T | AC701 / FT601 |

> **⚠ Critical:** Selecting the wrong FPGA model in CH347FPGATool loads the wrong BSCAN proxy, which will fail because the IDCODE won't match the physical silicon.

### OpenOCD Configuration

The bundled OpenOCD is pre-configured for CH347 with:

```tcl
# 75t Firmware Flash/2. Firmware_Flash_Tool/CH347FPGATool/OpenOCD_CH347/bin/ch347.cfg
adapter driver ch347
ch347 vid_pid 0x1a86 0x55dd    # WCH CH347 USB identifiers
adapter speed 10000             # 10 MHz JTAG TCK (safe default)
source [find cpld/xilinx-xc7.cfg]
```

**Key settings:**
- **VID/PID `1A86:55DD`** — WCH CH347 in JTAG mode
- **10 MHz TCK** — Reliable default. Can increase to 15-30 MHz if cable quality permits
- **`xilinx-xc7.cfg`** — Xilinx 7-series JTAG TAP configuration (supports Artix-7, Kintex-7, Virtex-7)

---

## Step 3: FPGA DMA Test

### What It Does

After flashing, the DMA test tool validates that the firmware works end-to-end:
- LeechCore can detect and communicate with the FPGA over FT601 USB 3.0
- VMM (Virtual Memory Manager) can initialize and read target PC memory
- DMA read/write speed meets performance thresholds

### Test Setup

The DMA test runs on the **Reader PC** (the PC connected to the DMA card via USB), NOT the target PC.

1. **Install drivers** on the Reader PC:
   - FTDI FT601 drivers (installed automatically or from [FTDI](https://ftdichip.com/drivers/d3xx-drivers/))
   - LeechCore drivers (from the test tool or [LeechCore releases](https://github.com/ufrisk/LeechCore/releases))

2. **Power cycle the Target PC** after flashing:
   - Unplug the power cable from the target PC
   - Hold the power button for 15 seconds (drains capacitors, ensures clean PCIe enumeration)
   - Plug power back in and boot normally

3. **Connect USB** — Plug the USB 3.0 cable from the DMA card to the Reader PC

4. **Run the test** — Launch `3. FPGA DMA Test/lone-dma-test.exe` on the Reader PC

### Test Tool Files

| File | Purpose |
|------|---------|
| `lone-dma-test.exe` | Main DMA test executable |
| `leechcore.dll` | LeechCore library — FPGA communication layer |
| `vmm.dll` | MemProcFS VMM — virtual memory manager |
| `FTD3XX.dll` | FTDI D3XX driver — USB 3.0 communication with FT601 |
| `dbghelp.dll` | Windows debug helper (symbol resolution) |
| `symsrv.dll` | Symbol server client |
| `vcruntime140.dll` | Visual C++ runtime |
| `Symbols/` | Windows kernel PDB symbols for VMM operation |
| `troubleshoot.txt` | Common issues and solutions |

### Interpreting Results

| Result | Meaning | Action |
|--------|---------|--------|
| **PASS** | DMA firmware working correctly | Done! |
| **VMM INIT FAILED** | LeechCore can't establish VMM connection | Power cycle target PC; check USB cable; verify drivers installed on Reader PC |
| **SPEED FAILED** | DMA works but throughput is below threshold | Try different USB cable; use USB 3.0 port; try GPU PCIe slot; check BIOS settings |
| **FAIL (but DMA works)** | Some metrics below threshold but usable | The DMA is functional; speed issues are usually cable/port related |

### Troubleshooting

1. **VMM INIT FAILED**
   - Power cycle the target PC (unplug, hold power 15 sec, replug)
   - Ensure FTDI FT601 drivers are installed on the Reader PC
   - Try a different USB 3.0 cable (short, high-quality)
   - Verify the DMA card appears in Device Manager on the target PC (no yellow bang)

2. **SPEED FAILED**
   - Use a USB 3.0 (blue) port, not USB 2.0
   - Try a different USB cable — cable quality dramatically affects throughput
   - Install the DMA card in the GPU PCIe slot (full x16, best signal integrity)
   - Check BIOS settings:
     - Enable "Above 4G Decoding" (if available)
     - Disable "Resizable BAR" / "Smart Access Memory" (can interfere)
     - Set PCIe link speed to "Auto" or "Gen2"

3. **Device not detected on target PC**
   - Verify firmware was flashed successfully (CH347FPGATool should report success)
   - Run `python dna_bin_gen.py preflash firmware.bin --chipset artix7-75t` to validate the image
   - Ensure the DNA value used during generation matches your FPGA die
   - Check that the donor profile's class code is Device Manager safe (see table below)

---

## Firmware Compatibility Matrix

### Bitstream Sizes (Must Match Exactly)

| Chipset | Raw `.bin` Size | Xilinx Config Bits | SPI Flash | Flash Tool FPGA Selection |
|---------|----------------|--------------------|-----------|-----------------------------|
| **XC7A75T** | **3,825,864 B** | 30,606,304 | 16 MB | **xc7a75t** |
| XC7A35T | 2,192,088 B | 17,536,096 | 8 MB | xc7a35t |
| XC7A100T | 3,825,864 B | 30,606,304 | 32 MB | xc7a100t |
| XC7A200T | 9,730,824 B | 77,845,216 | 32 MB | xc7a200t |

> **Size validation is critical.** A `.bin` that is too small or too large for the target FPGA indicates generation error. Always run `preflash` before flashing.

### Device Manager Safe Class Codes

These class codes are guaranteed to NOT cause yellow bangs on the target PC:

| Code | Description | Why It's Safe |
|------|-------------|---------------|
| **0x028000** | Network Other | **Safest.** No inbox driver probes hardware registers |
| **0x020000** | Ethernet | Safe. Standard NIC, driver tolerates empty BAR |
| **0x010601** | SATA AHCI | `storahci.sys` loads, sees no drives, shows uninitialized disk |
| **0x010802** | NVMe | `stornvme.sys` reads CAP register. Requires BAR0 ≥ 16 KB |
| **0x0C0500** | SMBus | Extremely tolerant. No probing |
| **0x088000** | Thunderbolt | Generic system device. No hardware probing |

**NEVER flash firmware with these class codes:**

| Code | Description | Failure Mode |
|------|-------------|-------------|
| ~~0x030000~~ | GPU | Inbox driver probes GPU regs → **Code 43** |
| ~~0x040300~~ | HD Audio | `hdaudbus.sys` probes GCAP → **Code 10** |
| ~~0x0C0330~~ | USB xHCI | `usbxhci.sys` probes CAPLENGTH → **Code 10** |

### Pin Mapping (Board-Specific)

The Enigma X1 uses specific pin assignments. **Using wrong pin constraints bricks the card until re-flashed.**

| Signal | Enigma X1 Pin | CaptainDMA 75T | Squirrel 35T |
|--------|--------------|----------------|--------------|
| `pcie_perst_n` | **C13** | C13 (same) | A14 (different!) |
| `pcie_clk_p` | F10 | F10 | — |
| `ft601_clk` | K18 | K18 | — |
| LED[0] | G21 (active-low) | G21 | — |
| LED[1] | G22 (active-low) | G22 | — |

> The Enigma X1 and CaptainDMA 75T share the same FGG484 package pinout. The Squirrel 35T uses CSG324 — completely different pins.

---

## Pre-Flash Validation Checklist

Before flashing any `.bin`, run the automated pre-flight check:

```bash
python dna_bin_gen.py preflash output/firmware.bin --chipset artix7-75t
```

The validator checks:

| Check | What It Validates | Failure Impact |
|-------|------------------|---------------|
| **IDCODE** | Matches XC7A75T (`0x03637093`) | Wrong FPGA → brick until re-flash |
| **File size** | Plausible for target chipset | Truncated/corrupt → boot failure |
| **Sync word** | Present in bitstream | Missing → FPGA won't configure |
| **VID** | Not `0x0000` or `0xFFFF` | Invalid VID → invisible on PCIe bus |
| **BAR0** | ≥ 4096 bytes | Too small → DMA engine can't map |
| **MRR** | ≥ 4096 for throughput | Low MRR → reduced DMA speed |
| **TLP caps** | All 7 required caps present | Missing caps → LeechCore DMA failure |
| **DMA enabled** | DMA flag set in TLP config | Disabled → no memory access |
| **DNA lock** | DNA region present and valid | Missing → firmware runs on any card (no lock) |

---

## End-to-End Workflow

```
┌─────────────────────────────────────────────────────────────┐
│  1. Generate Firmware                                        │
│     python dna_bin_gen.py generate --dna 0x... \            │
│       --chipset artix7-75t --form-factor pcie-x1-gen2 \     │
│       -o output/ --output-file firmware.bin                  │
│                                                              │
│  2. Pre-Flash Validate                                       │
│     python dna_bin_gen.py preflash output/firmware.bin \     │
│       --chipset artix7-75t                                   │
│                                                              │
│  3. Install DLLs (if needed)                                 │
│     Copy 1. DLL Patch/ files to C:\Windows\ (don't replace) │
│                                                              │
│  4. Flash via CH347                                          │
│     - Connect CH347 to Enigma X1 JTAG                       │
│     - Open CH347FpgaDownloadTool.exe                         │
│     - Select: xc7a75t → BIN → 10MHz → firmware.bin          │
│     - Click Download                                         │
│                                                              │
│  5. Power Cycle Target PC                                    │
│     - Unplug power cable                                     │
│     - Hold power button 15 seconds                           │
│     - Reconnect and boot                                     │
│                                                              │
│  6. Test DMA                                                 │
│     - Connect USB 3.0 from DMA card to Reader PC             │
│     - Run lone-dma-test.exe on Reader PC                     │
│     - Expect: VMM init + speed test PASS                     │
└─────────────────────────────────────────────────────────────┘
```

---

## Technical Notes

### SPIx4 Bit-Swap Format

bruh3 generates `.bin` files in **SPIx4 format** by default. This means every byte has its bits reversed (MSB↔LSB) to match how the Xilinx 7-series reads data from a 4-bit SPI bus. This is the same format produced by Vivado's `write_cfgmem -interface SPIx4`.

CH347FPGATool expects this format when writing `.bin` files to SPI flash. The bit-swap is handled automatically by `bitstream.py`:

```python
# Bit-reversal for SPIx4 compatibility
_BITSWAP_TABLE = bytes(int(f"{b:08b}"[::-1], 2) for b in range(256))
data.translate(_BITSWAP_TABLE)
```

If you need SPIx1 format (rare, for direct JTAG programming without SPI flash), use `--spi-x1`.

### SPI Flash Layout

The Enigma X1's 16 MB SPI NOR flash has this layout after programming:

```
Offset        Content                    Size
0x000000      Bitstream (SPIx4)          ~3.65 MB (3,825,864 B)
0x3A6000      Erased (0xFF padding)      ~12.35 MB
0xFFFFFF      End of 16 MB flash
```

The FPGA reads configuration starting from address 0x000000 on power-up. The remaining space is unused erased flash (0xFF).

### Configuration Sequence on Power-Up

1. FPGA asserts `INIT_B` low while clearing configuration memory
2. FPGA reads SPI flash starting at address 0x000000
3. Bus-width auto-detect sequence identifies SPIx4 mode
4. Sync word `0xAA995566` triggers configuration state machine
5. IDCODE is verified against the physical silicon
6. Configuration registers are loaded (COR0, CTL0, MASK, etc.)
7. Frame data is written to configuration memory
8. DESYNC command releases the configuration state machine
9. FPGA enters user mode — PCIe link training begins
10. FT601 USB bridge initializes — LeechCore can now connect

### Xilinx Configuration Reference

- **UG470** — 7-Series FPGAs Configuration User Guide (packet format, register map)
- **UG475 / DS181** — 7-Series FPGAs Data Sheet: Configuration (bitstream sizes)
- **UG473** — 7-Series FPGAs Memory Resources User Guide (BRAM, frame geometry)

---

## Version History

| Date | Change |
|------|--------|
| Current | Initial integration with bruh3 firmware generator |
| — | CH347FPGATool v1.0 (WCH original, Qt6 build) |
| — | OpenOCD with CH347 adapter driver support |
