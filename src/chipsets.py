"""
Supported chipset and form-factor database for the DNA-locked .bin generator.
Target ecosystem: Xilinx Artix-7 family, PCIe Gen1/Gen2.

Includes a comprehensive hardware device table mapping all known pcileech-fpga
compatible devices to their FPGA, PCIe generation, and performance data.
Sources: ufrisk/pcileech-fpga device table, vendor documentation.
"""

# ---------------------------------------------------------------------------
# Chipset definitions
# ---------------------------------------------------------------------------
CHIPSET_DB = {
    "artix7-75t": {
        "name": "Xilinx Artix-7 75T (XC7A75T)",
        "family": "artix7",
        "part": "XC7A75T",
        "vivado_part": "xc7a75tfgg484-2",
        "package": "FGG484",
        "idcode": 0x3637093,
        "dna_bits": 57,
        "total_frames": 25344,
        "frame_words": 101,   # 32-bit words per configuration frame
        "bram_frames": 3000,
        # Xilinx UG475 DS181: XC7A75T configuration = 30,606,304 bits = 3,825,788 bytes.
        "datasheet_bytes": 3_825_788,
        # bin_frames calibrated to produce 3,825,864 bytes (datasheet + 76B header/alignment).
        "bin_frames": 9440,
        # SPI flash capacity in bytes.  EnigmaX1 / CaptainDMA 75T boards
        # ship with 16 MB (128 Mbit) SPI NOR flash.  OpenOCD expects the
        # full flash image padded with 0xFF to this size.
        "spi_flash_bytes": 16 * 1024 * 1024,   # 16 MB
        "top_module": "pcileech_enigma_x1_top",
        "xdc": "constraints/enigma_x1.xdc",
        "description": "ENIGMA X1 / CaptainDMA 75T primary target",
    },
    "artix7-35t": {
        "name": "Xilinx Artix-7 35T (XC7A35T)",
        "family": "artix7",
        "part": "XC7A35T",
        "vivado_part": "xc7a35tcsg324-2",
        "package": "CSG324",
        "idcode": 0x362C093,
        "dna_bits": 57,
        "total_frames": 11440,
        "frame_words": 101,
        "bram_frames": 1200,
        # Xilinx UG475 DS181: XC7A35T configuration = 17,536,096 bits = 2,192,012 bytes.
        "datasheet_bytes": 2_192_012,
        # bin_frames calibrated to produce 2,192,088 bytes (datasheet + 76B header/alignment).
        "bin_frames": 5396,
        "spi_flash_bytes": 8 * 1024 * 1024,    # 8 MB (PCIeSquirrel/ScreamerM2)
        "top_module": "pcileech_squirrel_top",
        "xdc": "constraints/squirrel_35t.xdc",
        "description": "CaptainDMA 4.1th / LeetDMA / PCIeSquirrel target",
    },
    "artix7-100t": {
        "name": "Xilinx Artix-7 100T (XC7A100T)",
        "family": "artix7",
        "part": "XC7A100T",
        "vivado_part": "xc7a100tfgg484-2",
        "package": "FGG484",
        "idcode": 0x3631093,
        "dna_bits": 57,
        "total_frames": 34880,
        "frame_words": 101,
        "bram_frames": 4800,
        # Xilinx UG475 DS181: XC7A100T configuration = 30,606,304 bits = 3,825,788 bytes.
        "datasheet_bytes": 3_825_788,
        # bin_frames identical to 75T (same configuration bitstream size).
        "bin_frames": 9440,
        "spi_flash_bytes": 32 * 1024 * 1024,   # 32 MB (ZDMA)
        "top_module": "pcileech_enigma_x1_top",
        "xdc": "constraints/enigma_x1.xdc",
        "description": "ZDMA / CaptainDMA 100T high-capacity target",
    },
    "artix7-200t": {
        "name": "Xilinx Artix-7 200T (XC7A200T)",
        "family": "artix7",
        "part": "XC7A200T",
        "vivado_part": "xc7a200tfbg676-2",
        "package": "FBG676",
        "idcode": 0x3636093,
        "dna_bits": 57,
        "total_frames": 52160,
        "frame_words": 101,
        "bram_frames": 6400,
        # Xilinx UG475 DS181: XC7A200T configuration = 77,845,216 bits = 9,730,652 bytes.
        "datasheet_bytes": 9_730_652,
        # bin_frames calibrated to produce 9,730,824 bytes (datasheet + 172B header/alignment).
        "bin_frames": 24056,
        "spi_flash_bytes": 32 * 1024 * 1024,   # 32 MB (AC701)
        "top_module": "pcileech_ac701_top",
        "xdc": "constraints/enigma_x1.xdc",
        "description": "AC701 / FT601 development board target",
    },
}

# ---------------------------------------------------------------------------
# Form-factor definitions
# ---------------------------------------------------------------------------
FORM_FACTOR_DB = {
    "pcie-x1": {
        "name": "PCIe Gen1 x1",
        "spec": "PCIe 1.0",
        "lanes": 1,
        "gen": 1,
        "board": "ENIGMA X1",
        "description": "Single-lane PCIe Gen1 (2.5 GT/s, ~200 MB/s)",
    },
    "pcie-x4": {
        "name": "PCIe Gen1 x4",
        "spec": "PCIe 1.0",
        "lanes": 4,
        "gen": 1,
        "board": "Custom",
        "description": "Quad-lane PCIe Gen1 (2.5 GT/s per lane)",
    },
    # Gen2 form factors — most pcileech-fpga devices (EnigmaX1, CaptainDMA,
    # LeetDMA, ZDMA, ScreamerM2) actually negotiate Gen2 x1 for ~190-220 MB/s
    # throughput (see ufrisk/pcileech-fpga device table).  Gen2 encoding
    # uses 5.0 GT/s per lane vs Gen1's 2.5 GT/s.
    "pcie-x1-gen2": {
        "name": "PCIe Gen2 x1",
        "spec": "PCIe 2.0",
        "lanes": 1,
        "gen": 2,
        "board": "ENIGMA X1 / CaptainDMA / LeetDMA",
        "description": "Single-lane PCIe Gen2 (5.0 GT/s, ~190 MB/s typical)",
    },
    "pcie-x4-gen2": {
        "name": "PCIe Gen2 x4",
        "spec": "PCIe 2.0",
        "lanes": 4,
        "gen": 2,
        "board": "ZDMA / AC701",
        "description": "Quad-lane PCIe Gen2 (5.0 GT/s per lane, ~1000 MB/s for ZDMA)",
    },
}

# ---------------------------------------------------------------------------
# Valid chipset + form-factor pairings
# ---------------------------------------------------------------------------
VALID_PAIRS = {
    "artix7-75t":  ["pcie-x1", "pcie-x4", "pcie-x1-gen2", "pcie-x4-gen2"],
    "artix7-35t":  ["pcie-x1", "pcie-x1-gen2"],
    "artix7-100t": ["pcie-x1", "pcie-x4", "pcie-x1-gen2", "pcie-x4-gen2"],
    "artix7-200t": ["pcie-x1", "pcie-x4", "pcie-x1-gen2", "pcie-x4-gen2"],
}


# ---------------------------------------------------------------------------
# PCILeech-FPGA compatible hardware device table
# Source: ufrisk/pcileech-fpga device table, vendor documentation
# ---------------------------------------------------------------------------
PCILEECH_DEVICE_TABLE = {
    "enigma-x1": {
        "name": "Enigma X1",
        "vendor": "Enigma-X1",
        "fpga": "artix7-75t",
        "package": "XC7A75T-FGG484",
        "vivado_part": "xc7a75tfgg484-2",
        "connection": "USB-C",
        "pcie_gen": 2,
        "pcie_lanes": 1,
        "form_factor": "pcie-x1-gen2",
        "transfer_speed_mbps": 200,
        "firmware_version": "4.14+",
        "form": "PCIe Card",
        "xdc": "constraints/enigma_x1.xdc",
        "top_module": "pcileech_enigma_x1_top",
        "pcie_perst_pin": "C13",
        "ft601_clk_pin": "K18",
        "led_pins": ["J1", "H1"],
        "notes": "Primary target for this project; Gen2 x1 single-lane",
        # LeechCore integration (source: FPGA_Data_Base/LeechCore-master/leechcore/device_fpga.c)
        "leechcore_device_id": 0x09,
        "leechcore_perf": {
            "max_size_rx": 0x1C000,
            "max_size_tx": 0x3F0,
            "delay_read": 300,
            "delay_write": 25,
            "delay_probe_read": 500,
            "retry_on_error": 1,
        },
        # RTL reference (source: FPGA_Data_Base/pcileech-fpga-master/EnigmaX1/)
        "rtl_ref": "EnigmaX1",
    },
    "captaindma-75t": {
        "name": "CaptainDMA 75T",
        "vendor": "CaptainDMA",
        "fpga": "artix7-75t",
        "package": "XC7A75T-FGG484",
        "vivado_part": "xc7a75tfgg484-2",
        "connection": "USB-C",
        "pcie_gen": 2,
        "pcie_lanes": 1,
        "form_factor": "pcie-x1-gen2",
        "transfer_speed_mbps": 200,
        "firmware_version": "4.14+",
        "form": "PCIe Card",
        "xdc": "constraints/enigma_x1.xdc",
        "top_module": "pcileech_enigma_x1_top",
        "pcie_perst_pin": "D1",
        "notes": "75T variant, same FGG484 pinout as Enigma X1",
        # Uses same LeechCore profile as Enigma X1 (same FPGA + FT601 transport)
        "leechcore_device_id": 0x09,
        "leechcore_perf": {
            "max_size_rx": 0x1C000,
            "max_size_tx": 0x3F0,
            "delay_read": 300,
            "delay_write": 25,
            "delay_probe_read": 500,
            "retry_on_error": 1,
        },
        "rtl_ref": "CaptainDMA_75t",
    },
    "captaindma-100t": {
        "name": "CaptainDMA 100T",
        "vendor": "CaptainDMA",
        "fpga": "artix7-100t",
        "package": "XC7A100T-FGG484",
        "vivado_part": "xc7a100tfgg484-2",
        "connection": "USB-C",
        "pcie_gen": 2,
        "pcie_lanes": 1,
        "form_factor": "pcie-x1-gen2",
        "transfer_speed_mbps": 220,
        "firmware_version": "4.14+",
        "form": "PCIe Card",
        "xdc": "constraints/enigma_x1.xdc",
        "top_module": "pcileech_enigma_x1_top",
        "pcie_perst_pin": "D1",
        "notes": "100T high-capacity, same FGG484 pinout as 75T boards",
        "leechcore_device_id": 0x09,
        "leechcore_perf": {
            "max_size_rx": 0x1C000,
            "max_size_tx": 0x3F0,
            "delay_read": 300,
            "delay_write": 25,
            "delay_probe_read": 500,
            "retry_on_error": 1,
        },
        "rtl_ref": "CaptainDMA_100t",
    },
    "captaindma-m2": {
        "name": "CaptainDMA M2",
        "vendor": "CaptainDMA",
        "fpga": "artix7-35t",
        "package": "XC7A35T-CSG324",
        "vivado_part": "xc7a35tcsg324-2",
        "connection": "USB-C",
        "pcie_gen": 2,
        "pcie_lanes": 1,
        "form_factor": "pcie-x1-gen2",
        "transfer_speed_mbps": 190,
        "firmware_version": "4.15+",
        "form": "M.2 Key M",
        "xdc": "constraints/squirrel_35t.xdc",
        "top_module": "pcileech_squirrel_top",
        "pcie_perst_pin": "A14",
        "notes": "M.2 form factor, CSG324 package",
        "leechcore_device_id": 0x04,  # ScreamerM2 profile (same CSG324 + FT601)
        "leechcore_perf": {
            "max_size_rx": 0x1C000,
            "max_size_tx": 0x3F0,
            "delay_read": 300,
            "delay_write": 25,
            "delay_probe_read": 500,
            "retry_on_error": 1,
        },
        "rtl_ref": "CaptainDMA_35t_x1",
    },
    "captaindma-4.1th": {
        "name": "CaptainDMA 4.1th",
        "vendor": "CaptainDMA",
        "fpga": "artix7-35t",
        "package": "XC7A35T-CSG324",
        "vivado_part": "xc7a35tcsg324-2",
        "connection": "USB-C",
        "pcie_gen": 2,
        "pcie_lanes": 1,
        "form_factor": "pcie-x1-gen2",
        "transfer_speed_mbps": 190,
        "firmware_version": "4.14+",
        "form": "PCIe Card",
        "xdc": "constraints/squirrel_35t.xdc",
        "top_module": "pcileech_squirrel_top",
        "pcie_perst_pin": "A14",
        "notes": "35T variant, CSG324 package, budget-friendly",
        "leechcore_device_id": 0x04,
        "leechcore_perf": {
            "max_size_rx": 0x1C000,
            "max_size_tx": 0x3F0,
            "delay_read": 300,
            "delay_write": 25,
            "delay_probe_read": 500,
            "retry_on_error": 1,
        },
        "rtl_ref": "CaptainDMA_35t_x1",
    },
    "leetdma": {
        "name": "LeetDMA",
        "vendor": "Enigma-X1",
        "fpga": "artix7-35t",
        "package": "XC7A35T-CSG324",
        "vivado_part": "xc7a35tcsg324-2",
        "connection": "USB-C",
        "pcie_gen": 2,
        "pcie_lanes": 1,
        "form_factor": "pcie-x1-gen2",
        "transfer_speed_mbps": 190,
        "firmware_version": "4.14+",
        "form": "PCIe Card",
        "xdc": "constraints/squirrel_35t.xdc",
        "top_module": "pcileech_squirrel_top",
        "pcie_perst_pin": "A14",
        "notes": "Enigma-X1 budget line, 35T CSG324 single-lane",
        "leechcore_device_id": 0x0C,  # PCIeSquirrel profile
        "leechcore_perf": {
            "max_size_rx": 0x1C000,
            "max_size_tx": 0x3F0,
            "delay_read": 300,
            "delay_write": 25,
            "delay_probe_read": 500,
            "retry_on_error": 1,
        },
        "rtl_ref": "PCIeSquirrel",
    },
    "zdma": {
        "name": "ZDMA",
        "vendor": "LightingZ",
        "fpga": "artix7-100t",
        "package": "XC7A100T-FGG484",
        "vivado_part": "xc7a100tfgg484-2",
        "connection": "Thunderbolt3",
        "pcie_gen": 2,
        "pcie_lanes": 4,
        "form_factor": "pcie-x4-gen2",
        "transfer_speed_mbps": 1000,
        "firmware_version": "4.17+",
        "form": "PCIe Card",
        "xdc": "constraints/enigma_x1.xdc",
        "top_module": "pcileech_enigma_x1_top",
        "pcie_perst_pin": "D1",
        "notes": "Highest throughput (1000 MB/s); Gen2 x4 via TB3, FGG484 package",
        # ZDMA uses driver-supplied profile (custom plugin)
        "leechcore_device_id": 0x11,
        "leechcore_perf": {
            "max_size_rx": 0x30000,
            "max_size_tx": 0x13F0,
            "delay_read": 300,
            "delay_write": 15,
            "delay_probe_read": 500,
            "retry_on_error": 1,
        },
        "rtl_ref": "ZDMA_100T",
    },
    "screamer-m2": {
        "name": "ScreamerM2",
        "vendor": "LambdaConcept",
        "fpga": "artix7-35t",
        "package": "XC7A35T-CSG324",
        "vivado_part": "xc7a35tcsg324-2",
        "connection": "USB3/USB-C",
        "pcie_gen": 2,
        "pcie_lanes": 1,
        "form_factor": "pcie-x1-gen2",
        "transfer_speed_mbps": 190,
        "firmware_version": "4.14+",
        "form": "M.2 Key M",
        "xdc": "constraints/squirrel_35t.xdc",
        "top_module": "pcileech_squirrel_top",
        "pcie_perst_pin": "A14",
        "notes": "LambdaConcept M.2 device, CSG324 package",
        "leechcore_device_id": 0x04,
        "leechcore_perf": {
            "max_size_rx": 0x1C000,
            "max_size_tx": 0x3F0,
            "delay_read": 300,
            "delay_write": 25,
            "delay_probe_read": 500,
            "retry_on_error": 1,
        },
        "rtl_ref": "ScreamerM2",
    },
    "screamer-pcie-squirrel": {
        "name": "Screamer PCIe Squirrel",
        "vendor": "LambdaConcept",
        "fpga": "artix7-35t",
        "package": "XC7A35T-CSG324",
        "vivado_part": "xc7a35tcsg324-2",
        "connection": "USB-C",
        "pcie_gen": 2,
        "pcie_lanes": 1,
        "form_factor": "pcie-x1-gen2",
        "transfer_speed_mbps": 190,
        "firmware_version": "4.14+",
        "form": "PCIe Card",
        "xdc": "constraints/squirrel_35t.xdc",
        "top_module": "pcileech_squirrel_top",
        "pcie_perst_pin": "A14",
        "notes": "LambdaConcept original PCIe form factor, CSG324 package",
        "leechcore_device_id": 0x0C,
        "leechcore_perf": {
            "max_size_rx": 0x1C000,
            "max_size_tx": 0x3F0,
            "delay_read": 300,
            "delay_write": 25,
            "delay_probe_read": 500,
            "retry_on_error": 1,
        },
        "rtl_ref": "PCIeSquirrel",
    },
    "ac701-ft601": {
        "name": "AC701 / FT601",
        "vendor": "Xilinx (Dev)",
        "fpga": "artix7-200t",
        "package": "XC7A200T-FBG676",
        "vivado_part": "xc7a200tfbg676-2",
        "connection": "USB3",
        "pcie_gen": 2,
        "pcie_lanes": 4,
        "form_factor": "pcie-x4-gen2",
        "transfer_speed_mbps": 190,
        "firmware_version": "4.14+",
        "form": "Development Board",
        "xdc": "constraints/enigma_x1.xdc",
        "top_module": "pcileech_ac701_top",
        "notes": "Xilinx development board, FBG676 package, Gen2 x4",
        "leechcore_device_id": 0x02,
        "leechcore_perf": {
            "max_size_rx": 0x1C000,
            "max_size_tx": 0x3F0,
            "delay_read": 300,
            "delay_write": 0,
            "delay_probe_read": 500,
            "retry_on_error": 1,
        },
        "rtl_ref": "AC701_FT601",
    },
}


def list_supported() -> str:
    """Return a formatted table of all supported chipset/form-factor pairs."""
    col_w = [26, 18, 14, 8]
    sep = "-" * sum(col_w)
    hdr = (
        f"{'Chipset':<{col_w[0]}}"
        f"{'Form Factor':<{col_w[1]}}"
        f"{'Board':<{col_w[2]}}"
        f"{'Lanes':<{col_w[3]}}"
    )

    lines = [
        "Supported Chipset + Form-Factor Matrix",
        "=" * sum(col_w),
        hdr,
        sep,
    ]

    for chipset_id, chipset in CHIPSET_DB.items():
        for ff_id in VALID_PAIRS.get(chipset_id, []):
            ff = FORM_FACTOR_DB[ff_id]
            lines.append(
                f"{chipset['name']:<{col_w[0]}}"
                f"{ff['name']:<{col_w[1]}}"
                f"{ff['board']:<{col_w[2]}}"
                f"x{ff['lanes']:<{col_w[3]-1}}"
            )

    lines += [
        "",
        "Chipset Details:",
    ]
    for cid, c in CHIPSET_DB.items():
        lines.append(
            f"  {cid:<16}  IDCODE=0x{c['idcode']:08X}  "
            f"DNA={c['dna_bits']}-bit  frames={c['total_frames']}"
        )

    # Known pcileech-fpga hardware
    lines += [
        "",
        "Known PCILeech-FPGA Hardware Devices:",
        "-" * 80,
    ]
    dev_hdr = f"  {'Device':<24} {'FPGA':<14} {'PCIe':<10} {'Speed':<12} {'Form':}"
    lines.append(dev_hdr)
    lines.append("  " + "-" * 76)
    for dev_id, dev in PCILEECH_DEVICE_TABLE.items():
        pcie_str = f"Gen{dev['pcie_gen']} x{dev['pcie_lanes']}"
        speed_str = f"{dev['transfer_speed_mbps']} MB/s"
        lines.append(
            f"  {dev['name']:<24} {dev['fpga']:<14} {pcie_str:<10} {speed_str:<12} {dev['form']}"
        )

    return "\n".join(lines)


def validate_pair(chipset_id: str, form_factor_id: str):
    """
    Validate a chipset + form-factor pair.

    Returns:
        (True, "")          on success
        (False, error_msg)  on failure
    """
    if chipset_id not in CHIPSET_DB:
        valid_ids = ", ".join(CHIPSET_DB.keys())
        return False, f"Unknown chipset '{chipset_id}'. Valid options: {valid_ids}"

    if form_factor_id not in FORM_FACTOR_DB:
        valid_ffs = ", ".join(FORM_FACTOR_DB.keys())
        return False, f"Unknown form factor '{form_factor_id}'. Valid options: {valid_ffs}"

    if form_factor_id not in VALID_PAIRS.get(chipset_id, []):
        valid_ffs = ", ".join(VALID_PAIRS.get(chipset_id, []))
        return False, (
            f"Form factor '{form_factor_id}' is not supported for '{chipset_id}'. "
            f"Supported form factors: {valid_ffs}"
        )

    return True, ""
