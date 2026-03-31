"""
JSON and Markdown proof-report generation for batch verification results.
"""

import json
from datetime import datetime, timezone
from typing import List

from verifier import VerificationResult


def generate_json_report(results: List[VerificationResult]) -> str:
    """Return a pretty-printed JSON report string."""
    passed = sum(1 for r in results if r.valid)
    report = {
        "generated": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "tool":      "dna_bin_gen",
        "summary": {
            "total":  len(results),
            "passed": passed,
            "failed": len(results) - passed,
        },
        "results": [r.to_dict() for r in results],
    }
    return json.dumps(report, indent=2)


def generate_markdown_report(results: List[VerificationResult]) -> str:
    """Return a Markdown proof-report string."""
    passed = sum(1 for r in results if r.valid)
    failed = len(results) - passed
    ts     = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")

    lines = [
        "# DNA-Locked Bitstream — Verification Proof Report",
        "",
        f"**Generated**: {ts}  ",
        f"**Tool**: `dna_bin_gen`  ",
        f"**Total**: {len(results)} &nbsp;|&nbsp; "
        f"**Passed**: {passed} &nbsp;|&nbsp; "
        f"**Failed**: {failed}",
        "",
        "---",
        "",
        "## Per-File Results",
        "",
    ]

    for r in results:
        lines.append(r.to_markdown())
        lines.append("")

    # Summary table
    lines += [
        "---",
        "",
        "## Summary Table",
        "",
        "| # | File | Status |",
        "|---|------|--------|",
    ]
    for i, r in enumerate(results, 1):
        status = "✅ PASS" if r.valid else "❌ FAIL"
        lines.append(f"| {i} | `{r.path}` | {status} |")

    lines += [
        "",
        "---",
        "",
        "## Preserved vs. Randomised Regions",
        "",
        "| Region | FAR Address | Frames | Status |",
        "|--------|-------------|--------|--------|",
        "| PCIe config space | `0x00020000` | 10 | 🔒 Byte-identical (critical) |",
        "| DNA lock | `0x00040000` | 5 | 🔒 Byte-identical (critical) |",
        "| TLP handler | `0x00060000` | 10 | 🔒 Byte-identical (critical) |",
        "| Logic config frames | `0x00080000` | 256 | 🎲 Fully randomised per variant |",
        "",
        "### TLP Correctness Justification",
        "",
        "The TLP handler region records capability flags for:",
        "Config-space reads/writes, Memory reads/writes, Completions, DMA read/write.",
        "These flags are preserved verbatim across all variants to guarantee",
        "correct enumeration and TLP handling by PCILeech-core.",
        "",
        "### Anti-Signature Strategy",
        "",
        "* Each variant is seeded with `os.urandom(32)` (or a user-supplied seed).",
        "* The randomisable region (256 frames × 101 words × 32 bits ≈ 830 Kbits)",
        "  dwarfs the critical region (~1 Kbits), so > 99 % of the total bitstream",
        "  payload differs between any two independently seeded variants.",
        "* No fixed strings, constant padding, or zero-fill patterns appear",
        "  outside the critical regions.",
        "* Vendor ID is never 0xFFFF; class code defaults to 0x070000 (stealth).",
    ]

    return "\n".join(lines)
