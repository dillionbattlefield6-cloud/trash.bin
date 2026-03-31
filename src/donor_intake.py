"""
Donor card profile intake tool.

Purpose
-------
Translates raw data captured from a donor PCIe card (using Arbor or
Telescan PE) into a validated ``donorrs/`` JSON profile that the rest of
the toolchain can consume.

Key workflow (mirrors DMA-CFW-Guide §2 "Gathering the donor information")
--------------------------------------------------------------------------
1. Physical PCIe device is inserted into a spare slot on a **secondary**
   machine (never the machine you intend to use DMA on — duplicate IDs
   are detectable).
2. Arbor or Telescan PE scans the bus.
3. You record:
     • Vendor ID  (e.g. 0x10EC)
     • Device ID  (e.g. 0x8168)
     • Revision ID
     • Subsystem Vendor ID
     • Subsystem ID
     • BAR0 size  (in bytes, power-of-2, minimum 4 KiB)
     • Class code (6 hex digits, e.g. 020000 for Ethernet)
     • DSN upper/lower DWORDs (from Serial Number Register, if present)
     • Capability layout offsets (PM, MSI, PCIe capability start offsets)
     • Optionally: BAR0 memory dump from the Linux C-program described in
       the guide's TLP emulation section.

This module provides:
  • :class:`DonorData`      — validated intermediate representation
  • :func:`intake_from_dict` — build from a plain dict (CLI / GUI use)
  • :func:`build_profile`   — convert to final JSON-serialisable profile
  • :func:`intake_cli`      — interactive command-line intake wizard
"""

from __future__ import annotations

import json
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Optional, Tuple

# ---------------------------------------------------------------------------
# Donor data container
# ---------------------------------------------------------------------------


@dataclass
class DonorData:
    """
    All fields captured from the donor card.

    All integer ID fields accept either ``int`` or ``"0xHHHH"`` strings.
    """

    # PCIe identity (required)
    device_name:    str  = ""
    vendor_id:      int  = 0
    device_id:      int  = 0
    revision_id:    int  = 0
    subsys_vid:     int  = 0
    subsys_id:      int  = 0
    class_code:     int  = 0x020000   # default: Ethernet
    bar0_size:      int  = 4096

    # Device Serial Number — 64-bit, combine upper_dw + lower_dw
    # If the donor has no DSN capability, leave as 0.
    dsn:            int  = 0

    # Capability layout (optional; captured from Arbor capability view)
    cap_pm_offset:   Optional[int] = None
    cap_msi_offset:  Optional[int] = None
    cap_pcie_offset: Optional[int] = None
    cap_extra:       Dict[str, int] = field(default_factory=dict)

    # TLP behavioural data (optional; from Arbor decode or datasheet)
    link_width:     int  = 1
    link_speed:     int  = 1
    max_payload:    int  = 128
    max_read_req:   int  = 512
    tx_fifo_depth:  int  = 16
    rx_fifo_depth:  int  = 16
    dma_enabled:    bool = True

    # Extended capability offsets (for writemask generation)
    cap_msix_offset:  Optional[int] = None
    cap_aer_offset:   Optional[int] = None
    cap_ltr_offset:   Optional[int] = None
    cap_l1ss_offset:  Optional[int] = None

    # MSI-X BAR mapping (for BAR-space table/PBA generation)
    msix_table_size:   Optional[int] = None   # number of MSI-X vectors (1–2048)
    msix_table_bar:    int = 0                 # BAR index containing MSI-X table (0–5)
    msix_table_offset: Optional[int] = None   # byte offset of MSI-X table within BAR
    msix_pba_offset:   Optional[int] = None   # byte offset of PBA within BAR

    # BAR0 memory dump entries (list of [offset, value] pairs from C program)
    bar0_memory:    List[List[int]] = field(default_factory=list)

    # ------------------------------------------------------------------
    # Validation
    # ------------------------------------------------------------------

    def validate(self) -> Tuple[bool, List[str]]:
        errors: List[str] = []

        if not self.device_name.strip():
            errors.append("device_name must not be empty")
        if not (0 < self.vendor_id <= 0xFFFE):
            errors.append(f"vendor_id 0x{self.vendor_id:04X} is out of range (must be 1–0xFFFE)")
        if self.vendor_id == 0xFFFF:
            errors.append("vendor_id 0xFFFF is reserved by the PCIe spec")
        if not (0 <= self.device_id <= 0xFFFF):
            errors.append(f"device_id 0x{self.device_id:04X} out of range")
        if self.bar0_size < 4096 or (self.bar0_size & (self.bar0_size - 1)) != 0:
            errors.append(f"bar0_size {self.bar0_size} must be a power-of-2 ≥ 4096")
        if not (0 <= self.dsn <= 0xFFFFFFFFFFFFFFFF):
            errors.append("dsn must be a 64-bit value")
        if self.link_speed not in (1, 2, 3, 4):
            errors.append(f"link_speed {self.link_speed} must be 1–4 (Gen1–Gen4)")
        if self.link_width not in (1, 2, 4, 8, 16, 32):
            errors.append(f"link_width {self.link_width} must be 1/2/4/8/16/32")

        # LeechCore hard requirements
        if not self.dma_enabled:
            errors.append(
                "dma_enabled must be True — LeechCore requires DMA for "
                "memory reads via the Enigma X1"
            )
        VALID_MPS = {128, 256, 512, 1024, 2048, 4096}
        if self.max_payload not in VALID_MPS:
            errors.append(
                f"max_payload {self.max_payload} is not a valid PCIe MPS "
                f"(must be one of {sorted(VALID_MPS)})"
            )
        VALID_MRR = {128, 256, 512, 1024, 2048, 4096}
        if self.max_read_req not in VALID_MRR:
            errors.append(
                f"max_read_req {self.max_read_req} is not a valid PCIe MRRS "
                f"(must be one of {sorted(VALID_MRR)})"
            )

        return (len(errors) == 0, errors)


# ---------------------------------------------------------------------------
# Builder
# ---------------------------------------------------------------------------


def _parse_hex(value, bits: int, label: str) -> int:
    """Accept int or '0xHHHH' string, validate bit width."""
    if isinstance(value, str):
        value = int(value, 0)
    if value < 0 or value >= (1 << bits):
        raise ValueError(f"{label}: value 0x{value:X} does not fit in {bits} bits")
    return value


def intake_from_dict(data: dict) -> DonorData:
    """
    Build a :class:`DonorData` from a plain dictionary.

    Suitable for calling from a GUI, a YAML config, or a test fixture.
    All integer fields accept hex strings (``"0x10EC"``) or plain integers.

    Minimal required keys: ``device_name``, ``vid``, ``did``,
    ``class_code``, ``revision_id``, ``subsys_vid``, ``subsys_id``,
    ``bar0_size``.
    """
    d = DonorData()
    d.device_name  = data["device_name"]
    d.vendor_id    = _parse_hex(data["vid"],        16, "vid")
    d.device_id    = _parse_hex(data["did"],        16, "did")
    d.revision_id  = _parse_hex(data["revision_id"], 8, "revision_id")
    d.subsys_vid   = _parse_hex(data["subsys_vid"], 16, "subsys_vid")
    d.subsys_id    = _parse_hex(data["subsys_id"],  16, "subsys_id")
    d.class_code   = _parse_hex(data["class_code"], 24, "class_code")
    d.bar0_size    = int(data["bar0_size"])

    # DSN — accept "XXXXXXXXXXXXXXXX" (16 hex chars), two DWORDs, or a single int
    if "dsn" in data:
        raw = data["dsn"]
        if isinstance(raw, dict):
            upper = int(str(raw.get("upper", "0")), 16)
            lower = int(str(raw.get("lower", "0")), 16)
            d.dsn = (upper << 32) | lower
        elif isinstance(raw, str) and raw.startswith("0x"):
            d.dsn = int(raw, 16)
        elif isinstance(raw, str):
            d.dsn = int(raw, 16)
        else:
            d.dsn = int(raw)

    # DSN from separate upper/lower fields (Arbor style)
    if "dsn_upper" in data and "dsn_lower" in data:
        upper = int(str(data["dsn_upper"]).replace(" ", ""), 16)
        lower = int(str(data["dsn_lower"]).replace(" ", ""), 16)
        d.dsn = (upper << 32) | lower

    # Capability layout
    if "cap_pm_offset" in data:
        d.cap_pm_offset = int(str(data["cap_pm_offset"]), 0)
    if "cap_msi_offset" in data:
        d.cap_msi_offset = int(str(data["cap_msi_offset"]), 0)
    if "cap_pcie_offset" in data:
        d.cap_pcie_offset = int(str(data["cap_pcie_offset"]), 0)
    d.cap_extra = data.get("cap_extra", {})

    # TLP behavioural
    d.link_width   = int(data.get("link_width",    1))
    d.link_speed   = int(data.get("link_speed",    1))
    d.max_payload  = int(data.get("max_payload",   128))
    d.max_read_req = int(data.get("max_read_req",  4096))
    d.tx_fifo_depth = int(data.get("tx_fifo_depth", 16))
    d.rx_fifo_depth = int(data.get("rx_fifo_depth", 16))
    d.dma_enabled  = bool(data.get("dma_enabled",  True))

    # BAR0 memory
    d.bar0_memory = data.get("bar0_memory", [])

    # Extended capabilities
    if "cap_msix_offset" in data:
        d.cap_msix_offset = int(str(data["cap_msix_offset"]), 0)
    if "cap_aer_offset" in data:
        d.cap_aer_offset = int(str(data["cap_aer_offset"]), 0)
    if "cap_ltr_offset" in data:
        d.cap_ltr_offset = int(str(data["cap_ltr_offset"]), 0)
    if "cap_l1ss_offset" in data:
        d.cap_l1ss_offset = int(str(data["cap_l1ss_offset"]), 0)

    # MSI-X BAR mapping
    if "msix_table_size" in data:
        d.msix_table_size = int(data["msix_table_size"])
    if "msix_table_bar" in data:
        d.msix_table_bar = int(data["msix_table_bar"])
    if "msix_table_offset" in data:
        d.msix_table_offset = int(str(data["msix_table_offset"]), 0)
    if "msix_pba_offset" in data:
        d.msix_pba_offset = int(str(data["msix_pba_offset"]), 0)

    return d


def build_profile(donor: DonorData) -> dict:
    """
    Convert a validated :class:`DonorData` into a ``donorrs/``-style JSON
    profile dict (same schema as the existing donor JSON files, extended
    with ``dsn``, ``cap_layout``, and ``bar0_memory``).
    """
    ok, errors = donor.validate()
    if not ok:
        raise ValueError("Donor data validation failed:\n  " + "\n  ".join(errors))

    profile: dict = {
        "device_name":  donor.device_name,
        "vid":          f"{donor.vendor_id:04X}",
        "did":          f"{donor.device_id:04X}",
        "class_code":   f"{donor.class_code:06X}",
        "revision_id":  f"{donor.revision_id:02X}",
        "subsys_vid":   f"{donor.subsys_vid:04X}",
        "subsys_id":    f"{donor.subsys_id:04X}",
        "bar0_size":    str(donor.bar0_size),
    }

    # DSN (write as 16-char hex string without 0x prefix)
    profile["dsn"] = f"{donor.dsn:016X}"

    # Capability layout (only if at least one offset was supplied)
    if any(v is not None for v in (donor.cap_pm_offset, donor.cap_msi_offset, donor.cap_pcie_offset)):
        from cap_layout import CapabilityLayout
        profile["cap_layout"] = CapabilityLayout(
            pcie=donor.cap_pcie_offset or 0x60,
            pm=donor.cap_pm_offset     or 0x40,
            msi=donor.cap_msi_offset   or 0x50,
            extra=donor.cap_extra,
        ).to_dict()

    # TLP analysis
    profile["tlp_analysis"] = {
        "capabilities": 463,            # default: all standard caps
        "link_width":   donor.link_width,
        "link_speed":   min(donor.link_speed, 2),  # clamp to encoder range
        "tx_fifo_depth": donor.tx_fifo_depth,
        "rx_fifo_depth": donor.rx_fifo_depth,
        "dma_bar_offset": 4096,
        "dma_enabled":  donor.dma_enabled,
        "max_payload_size":  donor.max_payload,
        "max_read_request":  donor.max_read_req,
        "device_behavior": {
            "typical_burst_size":       donor.max_payload,
            "avg_mem_read_latency_us":  149,
            "avg_mem_write_latency_us": 100,
            "supports_msi":  True,
            "supports_msix": donor.cap_msix_offset is not None,
            "completion_timeout_range": "50us-50ms",
        },
    }

    # Extended capability offsets (for shadow writemask generation)
    ext_caps = {}
    if donor.cap_msix_offset is not None:
        ext_caps["msix_offset"] = donor.cap_msix_offset
    if donor.cap_aer_offset is not None:
        ext_caps["aer_offset"] = donor.cap_aer_offset
    if donor.cap_ltr_offset is not None:
        ext_caps["ltr_offset"] = donor.cap_ltr_offset
    if donor.cap_l1ss_offset is not None:
        ext_caps["l1ss_offset"] = donor.cap_l1ss_offset
    if ext_caps:
        profile["extended_capabilities"] = ext_caps

    # MSI-X BAR mapping (table/PBA location in BAR space)
    if donor.msix_table_size is not None:
        profile["msix_bar_mapping"] = {
            "table_size": donor.msix_table_size,
            "table_bar": donor.msix_table_bar,
        }
        if donor.msix_table_offset is not None:
            profile["msix_bar_mapping"]["table_offset"] = donor.msix_table_offset
        if donor.msix_pba_offset is not None:
            profile["msix_bar_mapping"]["pba_offset"] = donor.msix_pba_offset

    # BAR0 memory dump
    if donor.bar0_memory:
        profile["bar0_memory"] = donor.bar0_memory

    return profile


def save_profile(profile: dict, output_path: Path) -> None:
    """Serialise *profile* to *output_path* with standard formatting."""
    output_path.write_text(json.dumps(profile, indent=2) + "\n", encoding="utf-8")


# ---------------------------------------------------------------------------
# Interactive CLI intake wizard
# ---------------------------------------------------------------------------


def _prompt(label: str, default: str = "", required: bool = True) -> str:
    suffix = f" [{default}]" if default else (" (required)" if required else " (optional, press Enter to skip)")
    while True:
        raw = input(f"  {label}{suffix}: ").strip()
        if not raw:
            if default:
                return default
            if not required:
                return ""
            print("    → This field is required.")
            continue
        return raw


def intake_cli(output_dir: Optional[Path] = None) -> Path:
    """
    Interactive wizard that prompts for all donor card fields and writes a
    ``donorrs/`` JSON profile.

    Returns the path of the written file.
    """
    if output_dir is None:
        output_dir = Path(__file__).resolve().parent.parent / "donorrs"

    print()
    print("=" * 60)
    print("  Donor Card Profile Intake")
    print("  (DMA-CFW-Guide §2 — Gathering the donor information)")
    print("=" * 60)
    print()
    print("  ⚠  IMPORTANT: Use a donor card installed in a SEPARATE machine.")
    print("     Do NOT use IDs from hardware already in your main PC —")
    print("     duplicate IDs on the same machine can be detected.")
    print()

    data: dict = {}

    data["device_name"]  = _prompt("Device name (e.g. 'Realtek RTL8111H GbE')")
    data["vid"]          = _prompt("Vendor ID (hex, e.g. 10EC)")
    data["did"]          = _prompt("Device ID (hex, e.g. 8168)")
    data["revision_id"]  = _prompt("Revision ID (hex, e.g. 06)", default="00")
    data["subsys_vid"]   = _prompt("Subsystem Vendor ID (hex)")
    data["subsys_id"]    = _prompt("Subsystem ID (hex)")
    data["class_code"]   = _prompt("Class code (6 hex digits, e.g. 020000 for Ethernet)", default="020000")
    data["bar0_size"]    = _prompt("BAR0 size in bytes (power-of-2, e.g. 4096 or 16384)", default="4096")

    print()
    print("  DSN — Device Serial Number")
    print("  (In Arbor: Extended Capabilities → Serial Number Register)")
    print("  Leave blank if your donor card has no DSN capability.")
    upper_raw = _prompt("DSN upper DWORD (8 hex chars, e.g. 01000000)", default="00000000", required=False)
    lower_raw = _prompt("DSN lower DWORD (8 hex chars, e.g. 684CE000)", default="00000000", required=False)
    if upper_raw or lower_raw:
        data["dsn_upper"] = upper_raw or "00000000"
        data["dsn_lower"] = lower_raw or "00000000"

    print()
    print("  Capability Layout")
    print("  (In Arbor: PCI Config → Capabilities list)")
    print("  Leave blank to use pcileech defaults (PM@0x40, MSI@0x50, PCIe@0x60).")
    data["cap_pm_offset"]   = _prompt("PM capability offset (hex, e.g. 40)",   default="40",  required=False)
    data["cap_msi_offset"]  = _prompt("MSI capability offset (hex, e.g. 50)",  default="50",  required=False)
    data["cap_pcie_offset"] = _prompt("PCIe capability offset (hex, e.g. 60)", default="60",  required=False)

    print()
    print("  TLP Behavioural Data")
    data["link_width"]   = _prompt("Link width  (1/2/4/8/16)", default="1")
    data["link_speed"]   = _prompt("Link speed  (1=Gen1, 2=Gen2, 3=Gen3, 4=Gen4)", default="1")
    data["max_payload"]  = _prompt("Max Payload Size bytes (128/256/512)", default="128")
    data["max_read_req"] = _prompt("Max Read Request bytes (128/256/512/1024/2048/4096)", default="512")

    print()
    donor = intake_from_dict(data)
    ok, errors = donor.validate()
    if not ok:
        print("\n  ✗ Validation errors:")
        for e in errors:
            print(f"    - {e}")
        sys.exit(1)

    profile = build_profile(donor)

    slug = donor.device_name.lower().replace(" ", "_").replace("/", "_")
    slug = "".join(c for c in slug if c.isalnum() or c == "_")[:40]
    out_path = output_dir / f"{slug}.json"

    save_profile(profile, out_path)
    print(f"\n  ✓ Profile written: {out_path}")
    return out_path


# ---------------------------------------------------------------------------
# Entry point (python -m donor_intake or python donor_intake.py)
# ---------------------------------------------------------------------------

if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(
        description="Build a donor profile JSON from raw Arbor / Telescan PE data."
    )
    parser.add_argument(
        "--from-json", metavar="FILE",
        help="Read donor fields from a JSON file instead of interactive prompts.",
    )
    parser.add_argument(
        "--output-dir", metavar="DIR", default=None,
        help="Directory to write the profile into (default: donorrs/).",
    )
    args = parser.parse_args()

    out_dir = Path(args.output_dir) if args.output_dir else None

    if args.from_json:
        with open(args.from_json, encoding="utf-8") as fh:
            raw = json.load(fh)
        donor = intake_from_dict(raw)
        ok, errors = donor.validate()
        if not ok:
            for e in errors:
                print(f"ERROR: {e}", file=sys.stderr)
            sys.exit(1)
        profile = build_profile(donor)
        if out_dir is None:
            out_dir = Path(__file__).resolve().parent.parent / "donorrs"
        slug = donor.device_name.lower().replace(" ", "_")[:40]
        slug = "".join(c for c in slug if c.isalnum() or c == "_")
        out_path = out_dir / f"{slug}.json"
        save_profile(profile, out_path)
        print(f"Profile written: {out_path}")
    else:
        intake_cli(out_dir)
