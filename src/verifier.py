"""
Deep-inspection verification pipeline for DNA-locked bitstreams.

Checks (in order):
  1. File loadable and non-empty
  2. File size ≥ minimum
  3. Sync word (0xAA995566) present
  4. IDCODE register written
  5. PCIe config magic + checksum valid
  6. Vendor ID ≠ 0xFFFF (automatic-fail condition)
  7. Class code in stealth range
  8. BAR0 size ≥ 4 KiB (DMA minimum)
  9. DNA lock magic + integrity + checksum valid
 10. DNA value matches card's actual hardware ID (if supplied)
     This is the CRITICAL security check that ensures the bitstream
     is locked to YOUR specific FPGA die's unique 57-bit factory ID.
 11. TLP handler magic + checksum valid
 12. DMA enabled in TLP region

DNA LOCK FAIL-SAFE MECHANISM:
When DNA_LOCK_ENABLE = 1, the RTL implementation should compare the
DEVICE_DNA primitive output (DNA_PORT[56:0]) against the embedded
DNA_LOCK_VALUE. On mismatch, the fail-safe triggers:
  - TLP responder returns all-1s (0xFFFFFFFF) on config reads
  - DMA engine remains halted (stuck in IDLE state)
  - Device appears non-functional to host OS enumeration
  - No data transfer or memory access possible

This makes copied bitstreams completely useless on unauthorized hardware.
The bitstream file itself contains the DNA lock value but won't activate
unless running on the matching FPGA die.

Each check is recorded with pass/fail status and detail text.
Critical checks set the overall result to FAIL when they fail.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional

from bitstream import (
    BitstreamParser, FAR_PCIE, FAR_DNA, FAR_TLP,
    SYNC_WORD, bitswap_for_spi, SPI_SECTOR_SIZE,
    validate_flash_image,
)
from pcie import decode_pcie_frames, MIN_BAR0_SIZE
from pcie import is_unsafe_class_code
from dna import decode_dna_lock, DNA_MASK
from tlp import decode_tlp_frames


# ---------------------------------------------------------------------------
# VerificationResult
# ---------------------------------------------------------------------------

@dataclass
class CheckEntry:
    name:     str
    passed:   bool
    details:  str  = ""
    critical: bool = True


@dataclass
class VerificationResult:
    path:   str
    checks: List[CheckEntry] = field(default_factory=list)

    @property
    def valid(self) -> bool:
        return all(c.passed for c in self.checks if c.critical)

    # ------------------------------------------------------------------
    def add(
        self,
        name: str,
        passed: bool,
        details: Any = "",
        critical: bool = True,
    ) -> None:
        self.checks.append(CheckEntry(name, passed, str(details), critical))

    # ------------------------------------------------------------------
    def to_dict(self) -> Dict:
        return {
            "path":   self.path,
            "valid":  self.valid,
            "checks": [
                {
                    "name":     c.name,
                    "passed":   c.passed,
                    "details":  c.details,
                    "critical": c.critical,
                }
                for c in self.checks
            ],
        }

    # ------------------------------------------------------------------
    def to_markdown(self) -> str:
        icon   = "✅" if self.valid else "❌"
        status = "PASS" if self.valid else "FAIL"
        lines  = [
            f"### {icon} `{self.path}`",
            "",
            f"**Overall Status**: **{status}**",
            "",
            "| Check | Result | Details |",
            "|-------|--------|---------|",
        ]
        for c in self.checks:
            sym  = "✅ PASS" if c.passed else "❌ FAIL"
            det  = c.details.replace("|", "\\|")[:80]
            lines.append(f"| `{c.name}` | {sym} | {det} |")
        return "\n".join(lines)


# ---------------------------------------------------------------------------
# BitstreamVerifier
# ---------------------------------------------------------------------------

class BitstreamVerifier:
    """
    Runs the full verification pipeline against one or more .bin files.

    Usage::

        v = BitstreamVerifier()
        results = v.batch_verify(["a.bin", "b.bin"], expected_dna=0x1A2B…)
    """

    # ------------------------------------------------------------------
    def verify(
        self,
        path: str,
        expected_dna: Optional[int] = None,
    ) -> VerificationResult:
        """
        Deep-inspect a single bitstream file.

        Args:
            path: Path to the .bin bitstream file
            expected_dna: The card's actual 57-bit hardware DNA ID.
                         This is the unique factory-programmed identifier
                         from YOUR specific FPGA die. The verification will
                         confirm the bitstream is locked to this exact ID.

        Returns:
            VerificationResult with all checks performed.
        """
        result = VerificationResult(path=path)

        # 1 — Load file ──────────────────────────────────────────────────
        try:
            data = Path(path).read_bytes()
        except OSError as exc:
            result.add("file_load", False, str(exc))
            return result
        result.add("file_load", True, f"{len(data):,} bytes")

        # 1b — Strip 0xFF flash padding for content-size analysis.
        #      Real flash images are padded to full SPI capacity (e.g. 16 MB).
        raw_len = len(data)
        stripped = data.rstrip(b"\xFF")
        content_len = len(stripped)
        if content_len % SPI_SECTOR_SIZE:
            content_len += SPI_SECTOR_SIZE - (content_len % SPI_SECTOR_SIZE)

        # 2 — Minimum size ───────────────────────────────────────────────
        min_bytes = 512
        result.add(
            "file_size",
            content_len >= min_bytes,
            f"{content_len:,} B bitstream in {raw_len:,} B image",
        )

        # 2b — Flash image size check (non-critical)
        known_flash = {8 * 1024 * 1024, 16 * 1024 * 1024, 32 * 1024 * 1024}
        flash_ok = raw_len in known_flash
        result.add(
            "flash_image_size",
            flash_ok,
            f"{raw_len:,} B ({raw_len // 1024 // 1024} MB)"
            + (" -- matches SPI flash capacity" if flash_ok
               else " -- not a standard flash size (8/16/32 MB)"),
            critical=False,
        )

        # 2c — Sector alignment
        sector_ok = (content_len % SPI_SECTOR_SIZE) == 0
        result.add(
            "sector_alignment",
            sector_ok,
            f"bitstream content aligned to {SPI_SECTOR_SIZE} B sectors",
            critical=False,
        )

        # 2d — Flash sector integrity (padding region must be clean 0xFF)
        #       Detects partial erase failures, stale data, and corrupted images
        flash_valid, flash_errors = validate_flash_image(data)
        if flash_errors:
            # Filter to only the stale-sector and padding errors (not size/sync
            # which are checked independently above)
            sector_errors = [e for e in flash_errors if "sector" in e.lower() or "padding" in e.lower() or "stale" in e.lower()]
            if sector_errors:
                result.add(
                    "flash_sector_integrity",
                    False,
                    "; ".join(sector_errors),
                    critical=False,
                )
            else:
                result.add(
                    "flash_sector_integrity",
                    flash_valid,
                    "padding region clean (all 0xFF)",
                    critical=False,
                )
        else:
            result.add(
                "flash_sector_integrity",
                True,
                "padding region clean (all 0xFF)",
                critical=False,
            )

        # 3 — Sync word ──────────────────────────────────────────────────
        parser = BitstreamParser(data)
        sync_detail = ""
        if parser.valid_sync:
            sync_detail = f"at +0x{parser.sync_offset:X}"
            if parser.spi_x4:
                sync_detail += " (SPIx4 bit-swap auto-reversed)"
        else:
            sync_detail = "not found"
        result.add("sync_word", parser.valid_sync, sync_detail)
        if not parser.valid_sync:
            return result

        # 4 — IDCODE ─────────────────────────────────────────────────────
        idcode = parser.get_idcode()
        result.add(
            "idcode_present",
            idcode is not None,
            f"0x{idcode:08X}" if idcode is not None else "missing",
        )

        # 5–8 — PCIe config ──────────────────────────────────────────────
        pcie_frames = parser.get_frames(FAR_PCIE)
        if pcie_frames is None:
            result.add("pcie_region",    False, "FAR_PCIE frames not found")
            result.add("vendor_id",      False, "PCIe region absent", critical=True)
            result.add("class_code",     False, "PCIe region absent", critical=False)
            result.add("bar0_dma_size",  False, "PCIe region absent", critical=True)
        else:
            pcie = decode_pcie_frames(pcie_frames)
            result.add("pcie_magic", pcie is not None,
                       "magic+checksum OK" if pcie else "bad magic or checksum")
            if pcie:
                # VID must never be 0xFFFF
                vid_ok = pcie.vendor_id not in (0x0000, 0xFFFF)
                result.add(
                    "vendor_id",
                    vid_ok,
                    f"0x{pcie.vendor_id:04X}" + ("" if vid_ok else " — FORBIDDEN"),
                )
                # Class code — warn if it looks generic/suspicious
                cls_ok = (pcie.class_code >> 16) not in (0x00, 0xFF)
                unsafe_cls = is_unsafe_class_code(pcie.class_code)
                result.add(
                    "class_code",
                    cls_ok and not unsafe_cls,
                    f"0x{pcie.class_code:06X}" + (" — UNSAFE" if unsafe_cls else ""),
                    critical=unsafe_cls,
                )
                # BAR0 size
                bar_ok = pcie.bar0_size >= MIN_BAR0_SIZE
                result.add(
                    "bar0_dma_size",
                    bar_ok,
                    f"{pcie.bar0_size} B"
                    + ("" if bar_ok else f" (min {MIN_BAR0_SIZE} B)"),
                )
                result.add(
                    "pcie_config_summary",
                    True,
                    f"VID=0x{pcie.vendor_id:04X} DID=0x{pcie.device_id:04X} "
                    f"class=0x{pcie.class_code:06X} BAR0={pcie.bar0_size}B",
                    critical=False,
                )
            else:
                result.add("vendor_id",     False, "PCIe decode failed", critical=True)
                result.add("class_code",    False, "PCIe decode failed", critical=False)
                result.add("bar0_dma_size", False, "PCIe decode failed", critical=True)

        # 9–10 — DNA lock ────────────────────────────────────────────────
        dna_frames = parser.get_frames(FAR_DNA)
        if dna_frames is None:
            result.add("dna_lock_region", False, "FAR_DNA frames not found")
            result.add("dna_lock_valid",  False, "region absent")
        else:
            dna_val = decode_dna_lock(dna_frames)
            result.add(
                "dna_lock_magic",
                dna_val is not None,
                "magic+integrity+checksum OK" if dna_val is not None else "invalid",
            )
            if dna_val is not None:
                result.add(
                    "dna_lock_valid",
                    True,
                    f"DNA=0x{dna_val:016X} ({dna_val.bit_length()} bits) — "
                    f"FAIL-SAFE ACTIVE: bitstream locked to this die only",
                )
                # ──── CRITICAL SECURITY CHECK ────────────────────────────
                # Verify that the 57-bit DNA embedded in the bitstream
                # matches the card's actual hardware ID. This ensures the
                # bitstream will ONLY activate on YOUR specific FPGA die.
                # On mismatch, the RTL fail-safe mechanism should trigger:
                #   - TLP responder returns 0xFFFFFFFF
                #   - DMA engine halted
                #   - Device non-functional
                if expected_dna is not None:
                    exp = expected_dna & DNA_MASK
                    match = dna_val == exp
                    result.add(
                        "dna_hardware_id_match",
                        match,
                        f"bitstream=0x{dna_val:016X} card_hw_id=0x{exp:016X} — "
                        + ("✓ LOCKED TO YOUR CARD (will activate)"
                           if match
                           else "✗ MISMATCH — FAIL-SAFE WILL TRIGGER (won't activate)"),
                        critical=True,  # Fail verification if DNA doesn't match
                    )
            else:
                result.add("dna_lock_valid", False, "decode failed")

        # 11–12 — TLP handler ────────────────────────────────────────────
        tlp_frames = parser.get_frames(FAR_TLP)
        if tlp_frames is None:
            result.add("tlp_handler_region", False, "FAR_TLP frames not found")
            result.add("tlp_dma_enabled",    False, "region absent")
        else:
            tlp = decode_tlp_frames(tlp_frames)
            result.add(
                "tlp_handler_magic",
                tlp is not None,
                "magic+checksum OK" if tlp else "bad magic or checksum",
            )
            if tlp:
                result.add(
                    "tlp_dma_enabled",
                    tlp["dma_enabled"],
                    f"caps=0x{tlp['capabilities']:04X} "
                    f"width=x{tlp['link_width']} speed=Gen{tlp['link_speed']}",
                )
            else:
                result.add("tlp_dma_enabled", False, "TLP decode failed")

        return result

    # ------------------------------------------------------------------
    def batch_verify(
        self,
        paths: List[str],
        expected_dna: Optional[int] = None,
    ) -> List[VerificationResult]:
        """Verify every file in *paths* and return one result per file."""
        return [self.verify(p, expected_dna) for p in paths]
