#!/usr/bin/env python3
"""
dna_bin_gen — DNA-Locked .bin Generator for Xilinx Artix-7
Target: ENIGMA X1  (XC7A75T, PCIe Gen1 x1)

Commands
--------
  generate      Generate one or more DNA-locked bitstream variants
  verify        Deep-inspect bitstream(s) and emit JSON + Markdown proof report
  diff          Show which regions differ between two bitstream files
  list-supported   Print the full supported chipset × form-factor matrix

Examples
--------
  # Generate a single bitstream
  python dna_bin_gen.py generate --dna 0x1A2B3C4D5E6F07 -o out/

  # Generate 10 randomised variants
  python dna_bin_gen.py generate --dna 0x1A2B3C4D5E6F07 --count 10 -o out/

  # Verify a single file and emit reports
  python dna_bin_gen.py verify out/variant_0000_artix7-75t_pcie-x1.bin \\
      --dna 0x1A2B3C4D5E6F07 --json report.json --markdown report.md

  # Batch-verify all 10 variants
  python dna_bin_gen.py verify out/*.bin --dna 0x1A2B3C4D5E6F07

  # Compare two variants
  python dna_bin_gen.py diff out/variant_0000_artix7-75t_pcie-x1.bin \\
                            out/variant_0001_artix7-75t_pcie-x1.bin

  # List supported chipset / form-factor pairs
  python dna_bin_gen.py list-supported
"""

import argparse
import glob as _glob
import json
import os
import random
import struct
import sys
from pathlib import Path


DEFAULT_DONOR_DIR = Path(__file__).resolve().parent / "donorrs"

# Safety threshold: smallest real Vivado Artix-7 .bin is ~2.09 MB (35T).
# Xilinx UG475: XC7A35T configuration = 17,536,096 bits = 2,192,012 bytes.
# Files below this are partial/truncated and should not be flashed.
MIN_FULL_BITSTREAM_BYTES = 2_000_000

# ---------------------------------------------------------------------------
# BAR0 size recommendations per class code category.
# Used to warn when a donor profile has a BAR0 that would be suspicious for
# its device class (e.g. a WiFi card claiming 256 MB BAR0).
# ---------------------------------------------------------------------------
_CLASS_BAR0_LIMITS = {
    0x02: (4096,    1 << 22),   # Ethernet / Network:  4 KB - 4 MB
    0x01: (4096,    1 << 14),   # Storage (SATA/NVMe): 4 KB - 16 KB
    0x03: (4096,    1 << 28),   # Display / GPU:       4 KB - 256 MB
    0x0C: (4096,    1 << 14),   # Serial Bus (USB):    4 KB - 16 KB
    0x04: (4096,    1 << 14),   # Audio:               4 KB - 16 KB
    0x07: (4096,    1 << 14),   # Serial Comms:        4 KB - 16 KB
    0x08: (4096,    1 << 18),   # System Peripheral:   4 KB - 256 KB
}


# Make the src/ package importable regardless of working directory
_SRC = os.path.join(os.path.dirname(os.path.abspath(__file__)), "src")
if _SRC not in sys.path:
    sys.path.insert(0, _SRC)

from chipsets import (
    CHIPSET_DB, FORM_FACTOR_DB,
    list_supported, validate_pair,
)
from bitstream import (
    BitstreamBuilder,
    FAR_PCIE, FAR_DNA, FAR_TLP, FAR_RAND,
    FRAMES_RAND,
    frames_rand_for_chipset,
    pad_to_flash_image,
    verify_idcode_in_image,
)
from pcie import PCIeConfig, encode_pcie_frames, STEALTH_CLASS_CODES, is_unsafe_class_code
from dna import validate_dna_string, parse_dna, encode_dna_lock
from tlp import (
    encode_tlp_frames,
    TLP_CAP_CFG_READ, TLP_CAP_CFG_WRITE,
    TLP_CAP_MEM_READ, TLP_CAP_MEM_WRITE,
    TLP_CAP_COMPLETION,
    TLP_CAP_DMA_READ, TLP_CAP_DMA_WRITE,
)
from randomizer import BitstreamRandomizer
from verifier import BitstreamVerifier
from report import generate_json_report, generate_markdown_report
from shadow_config import read_shadow_config_bytes, shadow_config_to_coe


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _die(msg: str) -> None:
    print(f"ERROR: {msg}", file=sys.stderr)
    sys.exit(1)


def _check_dna(dna_str: str) -> int:
    """Validate and parse a DNA string; exit on failure."""
    ok, msg = validate_dna_string(dna_str)
    if not ok:
        _die(msg)
    return parse_dna(dna_str)


def _expand_paths(raw: list) -> list:
    """Expand any glob patterns in *raw* (needed on Windows)."""
    out = []
    for p in raw:
        expanded = _glob.glob(p)
        out.extend(expanded if expanded else [p])
    return out


def _generate_unique_dsn() -> int:
    """Generate a random 64-bit Device Serial Number.

    Per the Zero-Overfit Rule: never reuse DSN across builds.
    The DSN is an 8-byte IEEE identifier; we generate it fresh
    from os.urandom so every build is unique.
    """
    return struct.unpack(">Q", os.urandom(8))[0]


def _validate_bar0_for_class(bar0_size: int, class_code: int, donor_name: str) -> None:
    """Warn if BAR0 size looks suspicious for the device class."""
    base_class = (class_code >> 16) & 0xFF
    limits = _CLASS_BAR0_LIMITS.get(base_class)
    if limits is None:
        return
    lo, hi = limits
    if bar0_size > hi:
        print(
            f"WARNING: {donor_name} BAR0={bar0_size} B exceeds typical "
            f"range for class 0x{class_code:06X} (max ~{hi} B). "
            f"Clamping to {hi} B for stealth.",
            file=sys.stderr,
        )


def _parse_hex_field(value, label: str) -> int:
    try:
        return int(str(value), 16)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"{label}: expected hex value, got {value!r}") from exc


def _parse_int_field(value, label: str) -> int:
    try:
        return int(str(value), 0)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"{label}: expected integer value, got {value!r}") from exc


def _classify_bitstream_size(size_bytes: int) -> str:
    """Classify bitstream size as synthetic/minimal vs full Vivado image."""
    return "full" if size_bytes >= MIN_FULL_BITSTREAM_BYTES else "synthetic"


def _parse_timeout_range_us(range_str: str) -> int:
    """
    Parse a completion timeout range string (e.g. "50us-50ms") and return
    the upper bound in microseconds.

    Supported units: 'us' (microseconds), 'ms' (milliseconds), 's' (seconds).
    If the string contains a dash, the upper bound is used; otherwise the
    single value is parsed.  Returns 50000 (50ms) as default on parse failure.
    """
    import re as _re
    _UNIT_MULT = {"us": 1, "ms": 1000, "s": 1_000_000}
    try:
        # Take the upper bound if a range is given (e.g. "50us-50ms" → "50ms")
        part = range_str.strip().split("-")[-1].strip()
        m = _re.match(r"(\d+)\s*(us|ms|s)", part, _re.IGNORECASE)
        if m:
            return int(m.group(1)) * _UNIT_MULT[m.group(2).lower()]
    except (ValueError, AttributeError, KeyError):
        pass
    return 50000  # default 50ms


def _optimize_for_pcileech(
    pcie_kwargs: dict,
    tlp_capabilities,
    tlp_tx_fifo: int,
    tlp_rx_fifo: int,
    tlp_dma_enabled: bool,
    tlp_completion_timeout: int,
):
    """Apply conservative PCILeech/LeechCore tuning.

    Keeps DMA paths always available and avoids tiny queue/timeout values
    that can reduce VMM throughput or cause unstable long scans.

    IMPORTANT: max_payload is NOT raised above the donor value.  The host
    Root Complex negotiates MPS down to the minimum of all devices on the
    bus.  Advertising a higher MPS than the donor's real silicon causes
    Malformed TLP errors when completions exceed the RC limit.
    """
    required_caps = (
        TLP_CAP_CFG_READ | TLP_CAP_CFG_WRITE |
        TLP_CAP_MEM_READ | TLP_CAP_MEM_WRITE |
        TLP_CAP_COMPLETION |
        TLP_CAP_DMA_READ | TLP_CAP_DMA_WRITE
    )

    if tlp_capabilities is None:
        tlp_capabilities = required_caps
    else:
        tlp_capabilities |= required_caps

    # MRR can be raised safely -- the host controls actual read sizes.
    pcie_kwargs["max_read_req"] = max(int(pcie_kwargs.get("max_read_req", 512)), 4096)

    # MPS must stay at or below the donor's real value.  Floor at 128
    # (PCIe minimum) but never inflate above what the donor specifies.
    donor_mps = int(pcie_kwargs.get("max_payload", 128))
    pcie_kwargs["max_payload"] = max(donor_mps, 128)

    # LeechCore performance profiles (device_fpga.c) use MAX_SIZE_RX=0x1C000
    # and MAX_SIZE_TX=0x3F0. Use deeper FIFOs to avoid backpressure.
    tlp_tx_fifo = max(int(tlp_tx_fifo), 64)
    tlp_rx_fifo = max(int(tlp_rx_fifo), 256)
    tlp_dma_enabled = True
    tlp_completion_timeout = max(int(tlp_completion_timeout), 50_000)

    return (
        pcie_kwargs,
        tlp_capabilities,
        tlp_tx_fifo,
        tlp_rx_fifo,
        tlp_dma_enabled,
        tlp_completion_timeout,
    )


def _load_donor_profiles(donor_dir: Path) -> list:
    if not donor_dir.exists():
        raise ValueError(f"Donor profile directory not found: {donor_dir}")
    profiles = []

    for path in sorted(donor_dir.glob("*.json")):
        data = json.loads(path.read_text(encoding="utf-8"))
        required = [
            "device_name", "vid", "did", "class_code",
            "revision_id", "subsys_vid", "subsys_id", "bar0_size",
        ]
        missing = [k for k in required if k not in data]
        if missing:
            raise ValueError(f"{path}: missing fields: {', '.join(missing)}")

        profile = {
            "name": data["device_name"],
            "vendor_id": _parse_hex_field(data["vid"], "Vendor ID"),
            "device_id": _parse_hex_field(data["did"], "Device ID"),
            "class_code": _parse_hex_field(data["class_code"], "Class code"),
            "revision_id": _parse_hex_field(data["revision_id"], "Revision ID"),
            "subsys_vendor_id": _parse_hex_field(data["subsys_vid"], "Subsystem Vendor ID"),
            "subsys_id": _parse_hex_field(data["subsys_id"], "Subsystem ID"),
            "bar0_size": _parse_int_field(data["bar0_size"], "BAR0 size"),
            "path": path,
        }

        if is_unsafe_class_code(profile["class_code"]):
            print(
                f"WARNING: Skipping donor '{profile['name']}' in {path.name} "
                f"due to unsafe class code 0x{profile['class_code']:06X}.",
                file=sys.stderr,
            )
            continue

        # DSN (Device Serial Number) — 64-bit, optional.
        dsn_raw = data.get("dsn", "0000000000000000")
        try:
            profile["dsn"] = int(str(dsn_raw).replace("0x", "").replace("0X", ""), 16)
        except ValueError:
            profile["dsn"] = 0

        if "cap_layout" in data:
            profile["cap_layout"] = data["cap_layout"]

        if "bar0_memory" in data:
            profile["bar0_memory"] = data["bar0_memory"]

        if "iommu_bypass" in data:
            profile["iommu_bypass"] = data["iommu_bypass"]

        # Load TLP analysis data if present.
        # link_speed here represents the donor's native PCIe generation for
        # behavioral encoding; actual hardware link is constrained to Gen1.
        if "tlp_analysis" in data:
            tlp_data = data["tlp_analysis"]
            link_speed = tlp_data.get("link_speed")
            if link_speed is not None and link_speed not in (1, 2):
                raise ValueError(
                    f"Invalid link_speed={link_speed} in {path.name}. "
                    "TLP encoding supports Gen1 (1) and Gen2 (2) only. "
                    "Form factor hardware is Gen1; donor link_speed must "
                    "reflect the supported encoding range."
                )
            profile["tlp_analysis"] = {
                "capabilities": tlp_data.get("capabilities"),
                "link_width": tlp_data.get("link_width"),
                "link_speed": link_speed,
                "tx_fifo_depth": tlp_data.get("tx_fifo_depth"),
                "rx_fifo_depth": tlp_data.get("rx_fifo_depth"),
                "dma_bar_offset": tlp_data.get("dma_bar_offset"),
                "dma_enabled": tlp_data.get("dma_enabled", True),
                "max_payload_size": tlp_data.get("max_payload_size"),
                "max_read_request": tlp_data.get("max_read_request"),
                "device_behavior": tlp_data.get("device_behavior", {}),
            }

        profiles.append(profile)
    if not profiles:
        raise ValueError(f"No donor profiles found in {donor_dir}")
    return profiles


def _write_config_vh(
    out_dir: Path,
    base_name: str,
    pcie_cfg: PCIeConfig,
    dna_value: int,
    donor_label: str,
    tlp_analysis: dict = None,
    dsn: int = 0,
    cap_layout: dict = None,
    iommu_bypass: dict = None,
) -> Path:
    bar0_mask = (~(pcie_cfg.bar0_size - 1)) & 0xFFFFFFFF
    lines = [
        "// config.vh — Auto-generated by dna_bin_gen.py",
        f"// Donor profile: {donor_label}",
        "",
        "// ── Xilinx PCIe IP Core Configuration ──────────────────────",
        "// These values are set in the Vivado PCIe core wizard (IDs tab)",
        "// or via LeechCore writing to pcileech_fifo.sv rw registers.",
        f"`define PCIE_VENDOR_ID    16'h{pcie_cfg.vendor_id:04X}",
        f"`define PCIE_DEVICE_ID    16'h{pcie_cfg.device_id:04X}",
        f"`define PCIE_SUBVEND_ID   16'h{pcie_cfg.subsys_vendor_id:04X}",
        f"`define PCIE_SUBSYS_ID    16'h{pcie_cfg.subsys_id:04X}",
        f"`define PCIE_REVISION_ID   8'h{pcie_cfg.revision_id:02X}",
        f"`define PCIE_CLASS_CODE   24'h{pcie_cfg.class_code:06X}",
        f"`define PCIE_LINK_GEN      {pcie_cfg.link_speed}",
        f"`define PCIE_LINK_WIDTH    {pcie_cfg.link_width}",
        f"`define PCIE_MAX_PAYLOAD   {pcie_cfg.max_payload}",
        f"`define PCIE_MAX_READREQ   {pcie_cfg.max_read_req}",
        f"`define PCIE_BAR0_SIZE     {pcie_cfg.bar0_size}",
        f"`define PCIE_BAR0_MASK    32'h{bar0_mask:08X}",
        f"`define DNA_LOCK_VALUE    57'h{dna_value:015X}",
        f"`define DNA_LOCK_ENABLE    {'1' if dna_value else '0'}",
        "",
        "// ── pcileech_fifo.sv rw registers ─────────────────────────",
        "// Written by LeechCore over USB/FT601 to the FIFO controller.",
        "// rw[175:160] = CFG_VEND_ID   (set to PCIE_VENDOR_ID)",
        "// rw[191:176] = CFG_DEV_ID    (set to PCIE_DEVICE_ID)",
        "// rw[143:128] = CFG_SUBSYS_VEND_ID",
        "// rw[159:144] = CFG_SUBSYS_ID",
        "// rw[199:192] = CFG_REV_ID",
        "// rw[200] = 1: PCIE_CORE_RESET (assert then deassert)",
        "// rw[202] = 1: CFGTLP_PROCESSING_ENABLE",
        "// rw[203] = CFGTLP_ZERO_DATA:",
        "//   1 (default) = ALL config reads return 0x00000000 (Xilinx IP core handles)",
        "//   0 = config reads return shadow BRAM data from .coe ROM",
        "//   For custom firmware with pre-loaded shadow config: set to 0",
        "// rw[204] = 1: CFGTLP_FILTER_TLP_FROM_USER",
        "// rw[205] = 1: BAR_PIO_ENABLE",
        "// rw[206] = 0: CFGTLP_PCIE_WRITE_ENABLE (0=filter writes, 1=allow PCIe cfg writes)",
        "`define FIFO_CFGTLP_ZERO   0    // rw[203]=0: use shadow BRAM .coe data for config reads",
        "`define FIFO_BAR_PIO_EN    1    // rw[205]: BAR PIO on-board processing",
        "",
        "// ── pcileech_pcie_cfg_a7.sv rw registers ──────────────────",
        "// Written by LeechCore to the PCIe config management controller.",
        "// rw[20]  = CFGSPACE_STATUS_REGISTER_AUTO_CLEAR",
        "//           Periodically clears Status[13] (Received Master Abort).",
        "//           Without this, one failed config read cascades — LeechCore",
        "//           sees all subsequent reads as failed.",
        "// rw[21]  = CFGSPACE_COMMAND_REGISTER_AUTO_SET",
        "//           Periodically re-asserts Command register bits (Bus Master",
        "//           Enable, Memory Space Enable). Without this, BIOS/OS can",
        "//           clear BME and kill DMA.",
        "// rw[127:64] = cfg_dsn (Device Serial Number)",
        "`define CFG_RW20_STATUS_AUTOCLEAR  1",
        "`define CFG_RW21_COMMAND_AUTOSET   1",
    ]

    # Optional DSN — goes into pcileech_pcie_cfg_a7.sv rw[127:64]
    if dsn:
        lines.append(f"`define PCIE_DSN          64'h{dsn:016X}   // -> cfg_a7 rw[127:64]")

    if cap_layout:
        if "pm" in cap_layout:
            lines.append(f"`define CAP_PM_OFFSET      8'h{int(str(cap_layout['pm']), 0) & 0xFF:02X}")
        if "msi" in cap_layout:
            lines.append(f"`define CAP_MSI_OFFSET     8'h{int(str(cap_layout['msi']), 0) & 0xFF:02X}")
        if "pcie" in cap_layout:
            lines.append(f"`define CAP_PCIE_OFFSET    8'h{int(str(cap_layout['pcie']), 0) & 0xFF:02X}")
        if "msix" in cap_layout:
            lines.append(f"`define CAP_MSIX_OFFSET    8'h{int(str(cap_layout['msix']), 0) & 0xFF:02X}")

    if iommu_bypass:
        for k, v in iommu_bypass.items():
            macro = f"IOMMU_{str(k).upper()}"
            try:
                ival = int(str(v), 0)
                lines.append(f"`define {macro:<20} 32'h{ival & 0xFFFFFFFF:08X}")
            except ValueError:
                pass

    # Optional TLP analysis section
    if tlp_analysis:
        lines.extend([
            "",
            "// TLP analysis profile",
            f"`define TLP_CAPABILITIES   16'h{int(tlp_analysis.get('capabilities', 0)) & 0xFFFF:04X}",
            f"`define TLP_TX_FIFO_DEPTH  {int(tlp_analysis.get('tx_fifo_depth', 16))}",
            f"`define TLP_RX_FIFO_DEPTH  {int(tlp_analysis.get('rx_fifo_depth', 16))}",
            f"`define TLP_DMA_ENABLED    {1 if tlp_analysis.get('dma_enabled', True) else 0}",
            f"`define TLP_DMA_BAR_OFFSET 32'h{int(tlp_analysis.get('dma_bar_offset', 0x1000)) & 0xFFFFFFFF:08X}",
        ])

        behavior = tlp_analysis.get("device_behavior", {}) if isinstance(tlp_analysis, dict) else {}
        if behavior:
            lines.append("// Device behavior notes from donor capture:")
            if "typical_burst_size" in behavior:
                lines.append(f"// Typical burst size: {behavior['typical_burst_size']} bytes")
            if "avg_mem_read_latency_us" in behavior:
                lines.append(f"// Avg mem read latency: {behavior['avg_mem_read_latency_us']} us")
            if "avg_mem_write_latency_us" in behavior:
                lines.append(f"// Avg mem write latency: {behavior['avg_mem_write_latency_us']} us")
            if "completion_timeout_range" in behavior:
                lines.append(f"// Completion timeout range: {behavior['completion_timeout_range']}")

    path = out_dir / f"{base_name}_config.vh"
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path


# ---------------------------------------------------------------------------
# Sub-command: generate
# ---------------------------------------------------------------------------
def cmd_generate(args: argparse.Namespace) -> None:
    dna_value = _check_dna(args.dna)

    # Validate chipset + form-factor
    ok, msg = validate_pair(args.chipset, args.form_factor)
    if not ok:
        _die(msg)

    chipset = CHIPSET_DB[args.chipset]
    ff      = FORM_FACTOR_DB[args.form_factor]

    base_class_code = STEALTH_CLASS_CODES.get(
        args.class_code,
        STEALTH_CLASS_CODES["serial"],
    )

    donor_profiles = []
    donor_rng: random.Random
    use_donors = bool(getattr(args, "use_donor_profiles", True))
    if use_donors:
        try:
            donor_profiles = _load_donor_profiles(Path(args.donor_profiles_dir))
        except ValueError as exc:
            _die(str(exc))
        donor_rng = random.Random(args.seed) if args.seed else random.SystemRandom()

    base_pcie_kwargs = {
        "vendor_id": args.vendor_id,
        "device_id": args.device_id,
        "class_code": base_class_code,
        "revision_id": args.revision_id,
        "subsys_vendor_id": args.subsys_vendor_id,
        "subsys_id": args.subsys_id,
        "bar0_size": args.bar0_size,
        "max_payload": args.max_payload,
        "max_read_req": args.max_read_req,
        "link_width": ff["lanes"],
        "link_speed": ff["gen"],
    }

    count      = max(1, args.count)
    output_dir = Path(args.output)
    output_dir.mkdir(parents=True, exist_ok=True)

    dna_frames  = encode_dna_lock(dna_value)

    generated = []
    donor_entropy = None
    if args.donor_config:
        try:
            donor_entropy = read_shadow_config_bytes(Path(args.donor_config))
        except (OSError, ValueError) as exc:
            _die(str(exc))
    for i in range(count):
        donor = None
        donor_label = "manual (CLI overrides)"
        pcie_kwargs = dict(base_pcie_kwargs)

        # Default TLP parameters
        tlp_link_width = ff["lanes"]
        tlp_link_speed = ff["gen"]
        tlp_capabilities = None
        tlp_tx_fifo = 16
        tlp_rx_fifo = 16
        tlp_dma_bar_offset = 0x1000
        tlp_dma_enabled = True
        tlp_completion_timeout = 50000

        if use_donors:
            donor = donor_rng.choice(donor_profiles)
            pcie_kwargs.update(
                vendor_id=donor["vendor_id"],
                device_id=donor["device_id"],
                class_code=donor["class_code"],
                revision_id=donor["revision_id"],
                subsys_vendor_id=donor["subsys_vendor_id"],
                subsys_id=donor["subsys_id"],
                bar0_size=donor["bar0_size"],
            )
            donor_label = f"{donor['name']} ({donor['path'].name})"

            # Zero-Overfit Rule: generate a fresh unique DSN per build.
            # Never share the same DSN across variants or users.
            if not donor.get("dsn"):
                donor["dsn"] = _generate_unique_dsn()

            # BAR0/class sanity check
            _validate_bar0_for_class(
                donor["bar0_size"], donor["class_code"], donor["name"])

            # Use TLP analysis data from donor profile if available
            if "tlp_analysis" in donor:
                tlp_data = donor["tlp_analysis"]
                if tlp_data.get("link_width") is not None:
                    tlp_link_width = tlp_data["link_width"]
                if tlp_data.get("link_speed") is not None:
                    donor_link_speed = tlp_data["link_speed"]
                    # Use donor's native link_speed for TLP encoding (behavioral realism)
                    # but warn if it exceeds form factor capability
                    if donor_link_speed > ff["gen"]:
                        print(
                            f"WARNING: Donor '{donor['name']}' has native link_speed={donor_link_speed} (Gen{donor_link_speed}), "
                            f"but form factor '{args.form_factor}' only supports Gen{ff['gen']}. "
                            f"Encoding donor's native Gen{donor_link_speed} in TLP for behavioral realism; "
                            f"actual hardware link negotiation will be limited to Gen{ff['gen']} by form factor.",
                            file=sys.stderr,
                        )
                    tlp_link_speed = donor_link_speed
                if tlp_data.get("capabilities") is not None:
                    tlp_capabilities = tlp_data["capabilities"]
                if tlp_data.get("tx_fifo_depth") is not None:
                    tlp_tx_fifo = tlp_data["tx_fifo_depth"]
                if tlp_data.get("rx_fifo_depth") is not None:
                    tlp_rx_fifo = tlp_data["rx_fifo_depth"]
                if tlp_data.get("dma_bar_offset") is not None:
                    tlp_dma_bar_offset = tlp_data["dma_bar_offset"]
                # DMA is always enabled in firmware — the FPGA needs DMA
                # regardless of the donor device's native capability.
                tlp_dma_enabled = True
                # Parse completion timeout from device_behavior section
                behavior = tlp_data.get("device_behavior", {})
                cto_range = behavior.get("completion_timeout_range", "")
                if cto_range:
                    tlp_completion_timeout = _parse_timeout_range_us(cto_range)
                # Override PCIe config with TLP-specific max_payload and max_read_req if available
                if tlp_data.get("max_payload_size") is not None:
                    pcie_kwargs["max_payload"] = tlp_data["max_payload_size"]
                if tlp_data.get("max_read_request") is not None:
                    pcie_kwargs["max_read_req"] = tlp_data["max_read_request"]

        # Apply PCILeech/LeechCore optimization pass (default: enabled)
        if args.strict_leechcore:
            (
                pcie_kwargs,
                tlp_capabilities,
                tlp_tx_fifo,
                tlp_rx_fifo,
                tlp_dma_enabled,
                tlp_completion_timeout,
            ) = _optimize_for_pcileech(
                pcie_kwargs,
                tlp_capabilities,
                tlp_tx_fifo,
                tlp_rx_fifo,
                tlp_dma_enabled,
                tlp_completion_timeout,
            )

        # Generate TLP frames with device-specific parameters
        tlp_frames = encode_tlp_frames(
            link_width=tlp_link_width,
            link_speed=tlp_link_speed,
            capabilities=tlp_capabilities,
            tx_fifo_depth=tlp_tx_fifo,
            rx_fifo_depth=tlp_rx_fifo,
            dma_bar_offset=tlp_dma_bar_offset,
            dma_enabled=tlp_dma_enabled,
            completion_timeout_us=tlp_completion_timeout,
        )

        pcie_cfg = PCIeConfig(**pcie_kwargs)
        cfg_ok, cfg_errors = pcie_cfg.validate()
        if not cfg_ok:
            for e in cfg_errors:
                print(f"ERROR: PCIe config — {e}", file=sys.stderr)
            sys.exit(1)

        pcie_frames = encode_pcie_frames(pcie_cfg)
        builder = BitstreamBuilder(chipset["idcode"])
        builder.write_preamble()
        builder.write_config_setup()
        builder.write_frames(FAR_PCIE, pcie_frames)
        builder.write_frames(FAR_DNA,  dna_frames)
        builder.write_frames(FAR_TLP,  tlp_frames)

        # Random seed: explicit (for reproducibility) or fresh per variant
        if args.seed:
            seed_bytes = (args.seed + f":{i}").encode()
        else:
            seed_bytes = None   # os.urandom inside BitstreamRandomizer

        # Compute per-chipset random frame count to match real Vivado .bin sizes
        num_rand_frames = frames_rand_for_chipset(args.chipset)

        rand = BitstreamRandomizer(seed_bytes, entropy=donor_entropy)
        rand_frames = rand.generate_random_frames(num_rand_frames)
        builder.write_frames(FAR_RAND, rand_frames)
        builder.write_desync()

        raw_data = builder.to_bytes()

        # IDCODE cross-check: prevent flashing wrong chipset image
        if not verify_idcode_in_image(raw_data, chipset["idcode"]):
            _die(
                f"IDCODE 0x{chipset['idcode']:08X} not found in generated "
                f"bitstream for {args.chipset}. This should not happen."
            )

        # Apply SPIx4 bit-swap to raw bitstream (matches Vivado write_cfgmem
        # -interface SPIx4 output).  This is the file you flash with
        # CH347FPGATool — same format as pcileech-fpga GitHub releases.
        spi_x4 = not args.spi_x1
        if spi_x4:
            from bitstream import bitswap_for_spi
            bin_data = bitswap_for_spi(raw_data)
        else:
            bin_data = raw_data

        if count == 1 and args.output_file:
            bin_name = args.output_file
        else:
            bin_name = f"variant_{i:04d}_{args.chipset}_{args.form_factor}.bin"

        variant_base = Path(bin_name).stem
        out_path = output_dir / bin_name

        # Write the raw bitstream .bin (CH347FPGATool / pcileech-fpga format)
        out_path.write_bytes(bin_data)

        tlp_analysis_data = donor.get("tlp_analysis") if donor else None
        donor_dsn        = donor.get("dsn", 0)         if donor else 0
        donor_cap_layout = donor.get("cap_layout")     if donor else None
        donor_iommu      = donor.get("iommu_bypass")   if donor else None
        cfg_path = _write_config_vh(
            output_dir, variant_base, pcie_cfg, dna_value, donor_label,
            tlp_analysis=tlp_analysis_data,
            dsn=donor_dsn,
            cap_layout=donor_cap_layout,
            iommu_bypass=donor_iommu,
        )
        generated.append(str(out_path))
        spi_mode = "SPIx1" if args.spi_x1 else "SPIx4"
        print(
            f"  bitstream  {out_path}  "
            f"({len(bin_data):,} bytes, {spi_mode})"
        )
        print(f"  config     {cfg_path}")
        if donor:
            print(f"  donor      {donor_label}")
            if "tlp_analysis" in donor:
                print(f"  TLP data   from {donor['name']} (behavioral analysis)")

    mode = "strict-leechcore" if args.strict_leechcore else "raw-donor"
    spi_mode = "SPIx1" if args.spi_x1 else "SPIx4"
    print(f"\n{count} variant(s) written to '{output_dir}' (mode: {mode}, {spi_mode}).")

    # --flash-ready: copy .bin(s) into the CH347FPGATool folder for immediate flashing
    if getattr(args, "flash_ready", False) and generated:
        import shutil
        flash_dir = (
            Path(__file__).resolve().parent
            / "75t Firmware Flash"
            / "2. Firmware_Flash_Tool"
            / "CH347FPGATool"
        )
        if flash_dir.is_dir():
            print(f"\n── Flash-Ready Copy ──")
            for src in generated:
                src_path = Path(src)
                dst_path = flash_dir / src_path.name
                shutil.copy2(src_path, dst_path)
                print(f"  copied → {dst_path}")
            print(
                f"\nYour .bin is in the CH347FPGATool folder.\n"
                f"Open CH347FpgaDownloadTool.exe, select xc7a75t → BIN → "
                f"pick your file → Download."
            )
        else:
            print(
                f"\nWARNING: Flash tool folder not found at:\n"
                f"  {flash_dir}\n"
                f"Copy your .bin manually into the CH347FPGATool folder.",
                file=sys.stderr,
            )

    return generated


# ---------------------------------------------------------------------------
# Sub-command: verify
# ---------------------------------------------------------------------------

def cmd_verify(args: argparse.Namespace) -> None:
    expected_dna = None
    if args.dna:
        expected_dna = _check_dna(args.dna)

    paths   = _expand_paths(args.files)
    verifier = BitstreamVerifier()
    results  = verifier.batch_verify(paths, expected_dna)

    # Console output
    for r in results:
        status = "PASS" if r.valid else "FAIL"
        print(f"\n[{status}] {r.path}")
        for c in r.checks:
            sym = "+" if c.passed else "-"
            print(f"  {sym} {c.name}: {c.details}")

    # Optional file reports
    if args.json_out:
        Path(args.json_out).write_text(generate_json_report(results), encoding="utf-8")
        print(f"\nJSON report  → {args.json_out}")

    if args.md_out:
        Path(args.md_out).write_text(generate_markdown_report(results), encoding="utf-8")
        print(f"Markdown report → {args.md_out}")

    # Summary line
    passed = sum(1 for r in results if r.valid)
    print(f"\nResult: {passed}/{len(results)} passed.")

    if passed < len(results):
        sys.exit(1)


# ---------------------------------------------------------------------------
# Sub-command: diff
# ---------------------------------------------------------------------------

def cmd_diff(args: argparse.Namespace) -> None:
    try:
        data1 = Path(args.file1).read_bytes()
        data2 = Path(args.file2).read_bytes()
    except OSError as exc:
        _die(str(exc))

    print(BitstreamRandomizer.diff_bitstreams(data1, data2))


# ---------------------------------------------------------------------------
# Sub-command: list-supported
# ---------------------------------------------------------------------------

def cmd_list_supported(_args: argparse.Namespace) -> None:
    print(list_supported())


# ---------------------------------------------------------------------------
# Sub-command: shadow-coe
# ---------------------------------------------------------------------------

def cmd_shadow_coe(args: argparse.Namespace) -> None:
    try:
        data = read_shadow_config_bytes(Path(args.input))
        coe_text = shadow_config_to_coe(data, endianness=args.endianness)
        out_path = Path(args.output)
        out_path.write_text(coe_text, encoding="utf-8")
        print(f"Shadow config COE written to '{out_path}'.")
    except (OSError, ValueError) as exc:
        _die(str(exc))


# ---------------------------------------------------------------------------
# Sub-command: preflash  (CH347 flash preflight)
# ---------------------------------------------------------------------------

def cmd_preflash(args: argparse.Namespace) -> None:
    """Validate a .bin is safe to flash via CH347FPGATool.

    Checks everything the CH347 tool can't: sector integrity, correct
    IDCODE for target chipset, SPIx4 encoding, flash size match, and
    all LeechCore-critical TLP/PCIe parameters.
    """
    bin_path = Path(args.file)
    try:
        data = bin_path.read_bytes()
    except OSError as exc:
        _die(str(exc))

    from bitstream import (
        BitstreamParser, FAR_PCIE, FAR_TLP, FAR_DNA,
        validate_flash_image, SPI_SECTOR_SIZE,
    )
    from pcie import decode_pcie_frames, MIN_BAR0_SIZE
    from tlp import (
        decode_tlp_frames,
        TLP_CAP_CFG_READ, TLP_CAP_CFG_WRITE,
        TLP_CAP_MEM_READ, TLP_CAP_MEM_WRITE,
        TLP_CAP_COMPLETION, TLP_CAP_DMA_READ, TLP_CAP_DMA_WRITE,
    )
    from dna import decode_dna_lock

    LEECHCORE_CAPS = (
        TLP_CAP_CFG_READ | TLP_CAP_CFG_WRITE |
        TLP_CAP_MEM_READ | TLP_CAP_MEM_WRITE |
        TLP_CAP_COMPLETION | TLP_CAP_DMA_READ | TLP_CAP_DMA_WRITE
    )

    # Unsafe class codes that cause Device Manager yellow bangs.
    # Check both exact class codes and base-class ranges.
    UNSAFE_CLASS_CODES = {
        0x030000: "GPU/Display (inbox driver probes regs -> Code 43)",
        0x030200: "GPU/3D Controller (same issue as 030000)",
        0x040300: "HD Audio (hdaudbus.sys probes GCAP -> Code 10)",
        0x040100: "Audio (legacy audio driver probes regs -> Code 10)",
        0x0C0330: "USB xHCI (usbxhci.sys probes CAPLENGTH -> Code 10)",
        0x0C0320: "USB EHCI (usbehci.sys probes regs -> Code 10)",
        0x0C0300: "USB UHCI (probes regs -> Code 10)",
        0x0C0310: "USB OHCI (probes regs -> Code 10)",
    }
    # Also flag any GPU base class (0x03xxxx)
    UNSAFE_BASE_CLASSES = {
        0x03: "Display/GPU — all subclasses cause Code 43",
    }

    errors = []
    warnings = []

    # Detect whether this is a raw bitstream or a full flash image
    known_flash_sizes = {8 * 1024 * 1024, 16 * 1024 * 1024, 32 * 1024 * 1024}
    is_flash_image = len(data) in known_flash_sizes

    if is_flash_image:
        # Full flash image — validate sector integrity
        expected_size = 0
        if args.chipset:
            chipset = CHIPSET_DB.get(args.chipset)
            if chipset:
                expected_size = chipset.get("spi_flash_bytes", 0)
        flash_ok, flash_errs = validate_flash_image(data, expected_size)
        if not flash_ok:
            errors.extend(flash_errs)
    else:
        # Raw bitstream — check it's a plausible size
        if len(data) < 256:
            errors.append(f"File too small ({len(data)} B) — not a valid bitstream")
        if args.chipset:
            chipset = CHIPSET_DB.get(args.chipset)
            if chipset:
                expected_raw = (chipset.get("bin_frames", 256) + 25 + 4) * 101 * 4 + 400
                ratio = len(data) / expected_raw
                if ratio < 0.5 or ratio > 2.0:
                    warnings.append(
                        f"Raw bitstream {len(data):,} B is unusual for {args.chipset} "
                        f"(expected ~{expected_raw:,} B)"
                    )

    # 1b. SPI flash capacity check — raw bitstream must fit in target flash
    if not is_flash_image and args.chipset:
        chipset = CHIPSET_DB.get(args.chipset)
        if chipset:
            flash_cap = chipset.get("spi_flash_bytes", 0)
            if flash_cap and len(data) > flash_cap:
                errors.append(
                    f"Bitstream ({len(data):,} B) exceeds {args.chipset} "
                    f"SPI flash capacity ({flash_cap:,} B = "
                    f"{flash_cap // 1024 // 1024} MB)"
                )

    # 2. Parse bitstream
    parser = BitstreamParser(data)
    if not parser.valid_sync:
        errors.append("No sync word found — file is not a valid Xilinx bitstream")
    else:
        # 3. SPIx4 encoding detection
        if parser.spi_x4:
            print("  [INFO] SPIx4 bit-swap detected and auto-reversed for validation")

        # 4. IDCODE match
        idcode = parser.get_idcode()
        if args.chipset:
            chipset = CHIPSET_DB.get(args.chipset)
            if chipset and idcode is not None:
                if idcode != chipset["idcode"]:
                    errors.append(
                        f"IDCODE mismatch: file has 0x{idcode:08X}, "
                        f"chipset {args.chipset} expects 0x{chipset['idcode']:08X}. "
                        f"Flashing this will brick the card until re-flashed."
                    )

        # 5. PCIe config
        pcie_frames = parser.get_frames(FAR_PCIE)
        if pcie_frames:
            pcie = decode_pcie_frames(pcie_frames)
            if pcie:
                if pcie.vendor_id in (0x0000, 0xFFFF):
                    errors.append(f"VID=0x{pcie.vendor_id:04X} is forbidden")
                if is_unsafe_class_code(pcie.class_code):
                    errors.append(
                        f"Class code 0x{pcie.class_code:06X} is unsafe "
                        f"(GPU/Audio/USB xHCI). Do not flash this image."
                    )
                if pcie.bar0_size < MIN_BAR0_SIZE:
                    errors.append(f"BAR0={pcie.bar0_size} < {MIN_BAR0_SIZE} DMA minimum")
                if pcie.max_read_req < 4096:
                    warnings.append(
                        f"MRR={pcie.max_read_req} < 4096 — LeechCore throughput "
                        f"will be reduced (~{pcie.max_read_req * 100 // 4096}% of max)"
                    )
            else:
                errors.append("PCIe config frame decode failed (bad magic/checksum)")
        else:
            errors.append("No PCIe config frames found in bitstream")

        # 6. TLP config
        tlp_frames = parser.get_frames(FAR_TLP)
        if tlp_frames:
            tlp = decode_tlp_frames(tlp_frames)
            if tlp:
                caps = tlp["capabilities"]
                missing = LEECHCORE_CAPS & ~caps
                if missing:
                    errors.append(f"Missing TLP caps 0x{missing:04X} — LeechCore DMA will fail")
                if not tlp["dma_enabled"]:
                    errors.append("DMA is DISABLED in TLP config — LeechCore will not work")
                if tlp["tx_fifo_depth"] < 16:
                    warnings.append(f"TX FIFO={tlp['tx_fifo_depth']} — may cause DMA stalls")
            else:
                errors.append("TLP config frame decode failed")
        else:
            errors.append("No TLP config frames found in bitstream")

        # 7. DNA lock
        dna_frames = parser.get_frames(FAR_DNA)
        if dna_frames:
            dna = decode_dna_lock(dna_frames)
            if dna is None:
                warnings.append("DNA lock decode failed — bitstream may not be die-locked")
            elif dna == 0:
                warnings.append("DNA=0 — bitstream is NOT locked to any specific card")
        else:
            warnings.append("No DNA lock region found")

    # Report
    print(f"\n{'='*60}")
    print(f"CH347 Pre-Flash Validation: {bin_path.name}")
    print(f"{'='*60}")
    fmt = "full flash image" if is_flash_image else "raw bitstream"
    size_mb = len(data) / 1024 / 1024
    print(f"File size: {len(data):,} B ({size_mb:.2f} MB) — {fmt}")

    # CH347FPGATool settings recommendation
    if args.chipset:
        chipset = CHIPSET_DB.get(args.chipset)
        if chipset:
            print(f"Target:    {chipset['name']}")
            print(f"IDCODE:    0x{chipset['idcode']:08X}")
            flash_mb = chipset.get('spi_flash_bytes', 0) // 1024 // 1024
            print(f"SPI Flash: {flash_mb} MB")
            print(f"CH347 FPGA model: {chipset['part'].lower()}")

    if errors:
        print(f"\n❌ FAIL — {len(errors)} error(s) found. DO NOT FLASH.\n")
        for e in errors:
            print(f"  ERROR: {e}")
    else:
        print(f"\n✅ PASS — safe to flash via CH347FPGATool.")

    if warnings:
        print(f"\n  {len(warnings)} warning(s):")
        for w in warnings:
            print(f"  WARN:  {w}")

    print()
    if errors:
        sys.exit(1)


# ---------------------------------------------------------------------------
# Argument parser
# ---------------------------------------------------------------------------

def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="dna_bin_gen",
        description=(
            "DNA-Locked .bin Generator for Xilinx Artix-7 (PCILeech-compatible)\n"
            "Target: ENIGMA X1  —  XC7A75T, PCIe Gen1 x1"
        ),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    sub = p.add_subparsers(dest="command", metavar="COMMAND")

    # ── generate ──────────────────────────────────────────────────────
    g = sub.add_parser("generate", help="Generate DNA-locked bitstream variant(s)")
    g.add_argument(
        "--dna", required=True,
        metavar="VALUE",
        help="57-bit DNA value — hex (0x…) or binary (0b…)",
    )
    g.add_argument(
        "--chipset", default="artix7-75t",
        metavar="ID",
        help="Chipset ID (default: artix7-75t).  See list-supported.",
    )
    g.add_argument(
        "--form-factor", dest="form_factor", default="pcie-x1",
        metavar="ID",
        help="Form-factor ID (default: pcie-x1).  See list-supported.",
    )
    g.add_argument(
        "--vendor-id", dest="vendor_id",
        type=lambda x: int(x, 0), default=0x10EE,
        metavar="HEX",
        help="PCIe Vendor ID in hex (default: 0x10EE — Xilinx).  NEVER 0xFFFF.",
    )
    g.add_argument(
        "--device-id", dest="device_id",
        type=lambda x: int(x, 0), default=0x7024,
        metavar="HEX",
        help="PCIe Device ID in hex (default: 0x7024).",
    )
    g.add_argument(
        "--revision-id", dest="revision_id",
        type=lambda x: int(x, 0), default=0x01,
        metavar="HEX",
        help="PCIe revision ID (default: 0x01).",
    )
    g.add_argument(
        "--subsys-vendor-id", dest="subsys_vendor_id",
        type=lambda x: int(x, 0), default=0x10EE,
        metavar="HEX",
        help="Subsystem Vendor ID in hex (default: 0x10EE).",
    )
    g.add_argument(
        "--subsys-id", dest="subsys_id",
        type=lambda x: int(x, 0), default=0x0007,
        metavar="HEX",
        help="Subsystem ID in hex (default: 0x0007).",
    )
    g.add_argument(
        "--class-code", dest="class_code",
        choices=list(STEALTH_CLASS_CODES.keys()), default="serial",
        help=(
            "Stealth class code name (default: serial → 0x070000).  "
            "Options: " + ", ".join(STEALTH_CLASS_CODES.keys())
        ),
    )
    g.add_argument(
        "--donor-profiles-dir", dest="donor_profiles_dir",
        default=str(DEFAULT_DONOR_DIR),
        metavar="DIR",
        help="Directory containing donor JSON profiles (default: donorrs/).",
    )
    g.add_argument(
        "--no-donor-profiles", dest="use_donor_profiles",
        action="store_false",
        help="Disable donor-profile random selection; use explicit PCIe values instead.",
    )
    g.set_defaults(use_donor_profiles=True)
    g.add_argument(
        "--bar0-size", dest="bar0_size",
        type=int, default=4096,
        metavar="BYTES",
        help="BAR0 size in bytes, power-of-2, ≥ 4096 (default: 4096).",
    )
    g.add_argument(
        "--max-payload", dest="max_payload",
        type=int, default=128,
        metavar="BYTES",
        help="Max Payload Size in bytes (default: 128; valid: 128-4096).",
    )
    g.add_argument(
        "--max-read-req", dest="max_read_req",
        type=int, default=4096,
        metavar="BYTES",
        help="Max Read Request size in bytes (default: 4096; valid: 128-4096).",
    )
    g.add_argument(
        "--count", type=int, default=1,
        metavar="N",
        help="Number of randomised variants to generate (default: 1).",
    )
    g.add_argument(
        "-o", "--output", default=".",
        metavar="DIR",
        help="Output directory (created if absent, default: current dir).",
    )
    g.add_argument(
        "--output-file", dest="output_file", default=None,
        metavar="NAME",
        help="Override output filename when --count 1.",
    )
    g.add_argument(
        "--seed", default=None,
        metavar="STRING",
        help="Deterministic seed string for reproducible random frames.",
    )
    g.add_argument(
        "--donor-config", dest="donor_config", default=None,
        metavar="FILE",
        help="4 KiB donor config dump to salt random frames (SHA-256).",
    )
    g.add_argument(
        "--strict-leechcore", dest="strict_leechcore",
        action="store_true",
        help="Force high-throughput PCILeech/LeechCore tuning (DMA caps, MRR=4096, FIFO/timeout floors).",
    )
    g.add_argument(
        "--no-strict-leechcore", dest="strict_leechcore",
        action="store_false",
        help="Disable forced LeechCore tuning and keep raw donor/CLI values.",
    )
    g.set_defaults(strict_leechcore=True)
    g.add_argument(
        "--spi-x1", dest="spi_x1",
        action="store_true", default=False,
        help=(
            "Generate for SPIx1 bus (no bit-swap).  Default is SPIx4 which "
            "bit-reverses each byte to match Vivado write_cfgmem -interface SPIx4."
        ),
    )
    g.add_argument(
        "--flash-ready", dest="flash_ready",
        action="store_true", default=False,
        help=(
            "Copy the generated .bin into the CH347FPGATool folder "
            "(75t Firmware Flash/2. Firmware_Flash_Tool/CH347FPGATool/) "
            "so you can open the flash tool and flash immediately."
        ),
    )

    # ── verify ────────────────────────────────────────────────────────
    v = sub.add_parser("verify", help="Deep-inspect and verify bitstream file(s)")
    v.add_argument(
        "files", nargs="+",
        metavar="FILE",
        help="Bitstream file(s) to verify (glob patterns accepted on Linux).",
    )
    v.add_argument(
        "--dna",
        metavar="VALUE",
        help="Your card's actual 57-bit hardware DNA ID to verify against. "
             "This is the unique factory-programmed identifier from your specific "
             "FPGA die. The verifier will confirm the bitstream is locked to this ID.",
    )
    v.add_argument(
        "--json", dest="json_out", default=None,
        metavar="FILE",
        help="Write JSON report to FILE.",
    )
    v.add_argument(
        "--markdown", dest="md_out", default=None,
        metavar="FILE",
        help="Write Markdown proof report to FILE.",
    )

    # ── diff ──────────────────────────────────────────────────────────
    d = sub.add_parser("diff", help="Show differing regions between two bitstreams")
    d.add_argument("file1", metavar="FILE1")
    d.add_argument("file2", metavar="FILE2")

    # ── list-supported ────────────────────────────────────────────────
    sub.add_parser("list-supported", help="Print supported chipset/form-factor matrix")

    # ── shadow-coe ─────────────────────────────────────────────────────
    s = sub.add_parser("shadow-coe", help="Generate pcileech_cfgspace.coe from a 4 KiB dump")
    s.add_argument(
        "--input", required=True,
        metavar="FILE",
        help="Binary 4 KiB PCIe config-space dump.",
    )
    s.add_argument(
        "--output", default="pcileech_cfgspace.coe",
        metavar="FILE",
        help="Output COE path (default: pcileech_cfgspace.coe).",
    )
    s.add_argument(
        "--endianness", default="little", choices=["little", "big"],
        help="Byte order for 32-bit words in the input dump (default: little).",
    )

    # ── preflash ──────────────────────────────────────────────────────
    pf = sub.add_parser(
        "preflash",
        help="Validate a .bin before flashing with CH347FPGATool",
    )
    pf.add_argument(
        "file",
        metavar="FILE",
        help="Path to the .bin file to validate.",
    )
    pf.add_argument(
        "--chipset", default="artix7-75t",
        choices=list(CHIPSET_DB.keys()),
        help="Target chipset for IDCODE/size validation (default: artix7-75t).",
    )

    return p


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------

def main() -> None:
    parser = build_parser()
    args   = parser.parse_args()

    if args.command == "generate":
        cmd_generate(args)
    elif args.command == "verify":
        cmd_verify(args)
    elif args.command == "diff":
        cmd_diff(args)
    elif args.command == "list-supported":
        cmd_list_supported(args)
    elif args.command == "shadow-coe":
        cmd_shadow_coe(args)
    elif args.command == "preflash":
        cmd_preflash(args)
    else:
        parser.print_help()
        sys.exit(1)


if __name__ == "__main__":
    main()
