"""
PCIe capability block layout management and detection-signature evasion.

Background (from DMA-CFW-Guide)
--------------------------------
The default pcileech-fpga firmware places capabilities at fixed offsets:
  PM  @ 0x40   MSI @ 0x50   PCIe @ 0x60

That produces the well-known detection signature that anti-cheat systems scan for:
  0x40: 01 48 03 78 08 00 00 00 05 60 80 00 00 00 00 00
  0x60: 10 00 02 00 e2 8f XX XX XX XX XX XX 12 f4 03 00

This module lets you:
  1. Represent a donor card's real capability layout (read from Arbor).
  2. Generate a randomised layout that breaks the signature while keeping
     the pointer chain valid.
  3. Emit the Vivado IP-core parameter overrides (TCL snippet) and
     config.vh ``NEXTPTR`` defines that apply the new layout.

Capability block sizes (bytes, for collision detection)
  PM   = 8    MSI  = 24   PCIe = 60   AER = 44
  DSN  = 12   LTR  = 8    VSEC = 8+   L1SS = 16

Usage
-----
    from cap_layout import CapabilityLayout, randomise_layout

    # Build a layout matching your donor card
    layout = CapabilityLayout(pcie=0x40, pm=0xC8, msi=0xD0)

    # Or fully randomise one to break the default signature
    layout = randomise_layout()

    print(layout.to_tcl_params())
    print(layout.to_vh_defines())

    # Check whether a layout matches the known pcileech signature
    assert CapabilityLayout().matches_default_signature()
"""

from __future__ import annotations

import random
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Tuple


# ---------------------------------------------------------------------------
# Known detection signature (default pcileech-fpga layout)
# ---------------------------------------------------------------------------
_DEFAULT_PM_PTR   = 0x40
_DEFAULT_MSI_PTR  = 0x50
_DEFAULT_PCIE_PTR = 0x60

# Capability block minimum sizes in bytes (used for overlap detection)
_CAP_SIZES: Dict[str, int] = {
    # Standard capabilities (offsets 0x40–0xFF)
    "pm":    8,     # Power Management
    "msi":   24,    # Message Signaled Interrupts
    "msix":  12,    # MSI-X (table/PBA in BAR space) — JPShag §9
    "pcie":  60,    # PCI Express Capability
    "vpd":   8,     # Vital Product Data
    "slotid": 4,    # Slot Identification
    # Extended capabilities (offsets 0x100+, 4-byte aligned)
    "aer":   48,    # Advanced Error Reporting (0x100 standard offset)
    "dsn":   12,    # Device Serial Number
    "ltr":    8,    # Latency Tolerance Reporting
    "vsec":   8,    # Vendor-Specific Extended Capability (min; variable)
    "l1ss":  16,    # L1 Sub-States
    "acs":   8,     # Access Control Services
    "ari":   8,     # Alternative Routing-ID Interpretation
    "ats":   8,     # Address Translation Services
    "tph":   12,    # TLP Processing Hints
    "sriov": 64,    # Single Root I/O Virtualization
    "ptm":   12,    # Precision Time Measurement
    "dpc":   8,     # Downstream Port Containment
    "pasid": 8,     # Process Address Space ID
    "pri":   16,    # Page Request Interface
    "secpcie": 16,  # Secondary PCI Express Extended Capability
}

# Extended capability type IDs (for config-space header matching)
EXTENDED_CAP_IDS: Dict[str, int] = {
    "aer":    0x0001,
    "dsn":    0x0003,
    "acs":    0x000D,
    "ari":    0x000E,
    "ats":    0x000F,
    "sriov":  0x0010,
    "ltr":    0x0018,
    "tph":    0x0017,
    "l1ss":   0x001E,
    "ptm":    0x001F,
    "dpc":    0x001D,
    "pasid":  0x001B,
    "pri":    0x0013,
    "vsec":   0x000B,
    "secpcie": 0x0019,
}

# Valid alignment: capability pointers must be DWORD-aligned (multiples of 4)
# and must be ≥ 0x40 (PCI config header ends at 0x3F).
_MIN_CAP_OFFSET = 0x40
_MAX_CAP_OFFSET = 0xF8   # last valid start for a standard cap (0xFF is last byte)


# ---------------------------------------------------------------------------
# Data class
# ---------------------------------------------------------------------------

@dataclass
class CapabilityLayout:
    """
    PCIe standard-capability block offsets for a single endpoint.

    Parameters
    ----------
    pcie : int
        Offset of the PCIe Capability structure (Type 0x10).
    pm : int
        Offset of the Power Management Capability (Type 0x01).
    msi : int
        Offset of the MSI Capability (Type 0x05).
    extra : dict
        Additional capabilities by name → offset (e.g. {"aer": 0x100}).
    """

    pcie:  int = _DEFAULT_PCIE_PTR
    pm:    int = _DEFAULT_PM_PTR
    msi:   int = _DEFAULT_MSI_PTR
    extra: Dict[str, int] = field(default_factory=dict)

    # ------------------------------------------------------------------
    # Validation
    # ------------------------------------------------------------------

    def validate(self) -> Tuple[bool, List[str]]:
        """Return (ok, errors).  Checks alignment, range, and overlaps."""
        errors: List[str] = []
        offsets: Dict[str, int] = {"pcie": self.pcie, "pm": self.pm, "msi": self.msi}
        offsets.update(self.extra)

        for name, off in offsets.items():
            if off % 4 != 0:
                errors.append(f"{name}: offset 0x{off:02X} is not DWORD-aligned")
            if off < _MIN_CAP_OFFSET:
                errors.append(f"{name}: offset 0x{off:02X} < minimum 0x{_MIN_CAP_OFFSET:02X}")
            if off > _MAX_CAP_OFFSET:
                errors.append(
                    f"{name}: offset 0x{off:02X} > maximum standard-cap range 0x{_MAX_CAP_OFFSET:02X}"
                )

        # Overlap check (standard caps only — extended start at 0x100)
        standard = {k: v for k, v in offsets.items() if v < 0x100}
        items = sorted(standard.items(), key=lambda kv: kv[1])
        for i in range(len(items) - 1):
            name_a, off_a = items[i]
            name_b, off_b = items[i + 1]
            size_a = _CAP_SIZES.get(name_a, 8)
            if off_a + size_a > off_b:
                errors.append(
                    f"{name_a} (0x{off_a:02X}+{size_a}) overlaps {name_b} (0x{off_b:02X})"
                )

        return (len(errors) == 0, errors)

    # ------------------------------------------------------------------
    # Detection-signature check
    # ------------------------------------------------------------------

    def matches_default_signature(self) -> bool:
        """
        Return True if this layout matches the well-known pcileech default
        (PM@0x40, MSI@0x50, PCIe@0x60) that some anti-cheat systems detect.
        """
        return (
            self.pm   == _DEFAULT_PM_PTR   and
            self.msi  == _DEFAULT_MSI_PTR  and
            self.pcie == _DEFAULT_PCIE_PTR
        )

    # ------------------------------------------------------------------
    # Pointer-chain builder
    # ------------------------------------------------------------------

    def capabilities_ptr(self) -> int:
        """Return the value for the standard Capabilities Pointer register (0x34)."""
        # Points to the lowest-offset standard capability.
        standard = {"pcie": self.pcie, "pm": self.pm, "msi": self.msi}
        standard.update({k: v for k, v in self.extra.items() if v < 0x100})
        return min(standard.values())

    def next_ptr(self, cap_name: str) -> int:
        """
        Return the NEXT_PTR value for *cap_name* — the offset of the next
        capability in the ascending chain, or 0x00 for the last one.
        """
        standard = {"pcie": self.pcie, "pm": self.pm, "msi": self.msi}
        standard.update({k: v for k, v in self.extra.items() if v < 0x100})
        ordered = sorted(standard.items(), key=lambda kv: kv[1])
        names = [k for k, _ in ordered]
        try:
            idx = names.index(cap_name)
        except ValueError:
            return 0x00
        if idx == len(names) - 1:
            return 0x00
        return ordered[idx + 1][1]

    # ------------------------------------------------------------------
    # Output: Vivado TCL parameter overrides
    # ------------------------------------------------------------------

    def to_tcl_params(self) -> str:
        """
        Return a Vivado TCL snippet that applies this layout to
        ``pcie_7x_0_core_top`` (lock the core first with
        ``set_property is_managed false [get_files pcie_7x_0.xci]``).
        """
        lines = [
            "# Capability layout overrides — apply after locking the IP core",
            "# (set_property is_managed false [get_files pcie_7x_0.xci])",
            "",
        ]

        caps_ptr = self.capabilities_ptr()
        lines.append(f"set_property CONFIG.CAPABILITIES_PTR {{{caps_ptr:02X}}} [get_ips pcie_7x_0]")

        # Standard caps
        for cap, attr in (("pm", "PM"), ("msi", "MSI"), ("pcie", "PCIE")):
            off = getattr(self, cap)
            nxt = self.next_ptr(cap)
            lines.append(
                f"set_property CONFIG.{attr}_BASE_PTR    {{{off:02X}}} [get_ips pcie_7x_0]"
            )
            lines.append(
                f"set_property CONFIG.{attr}_CAP_NEXTPTR {{{nxt:02X}}} [get_ips pcie_7x_0]"
            )

        lines.append("")
        lines.append("# Regenerate the IP after applying parameters:")
        lines.append("# generate_target all [get_ips pcie_7x_0]")
        return "\n".join(lines)

    # ------------------------------------------------------------------
    # Output: config.vh defines
    # ------------------------------------------------------------------

    def to_vh_defines(self) -> str:
        """Return ``config.vh`` defines for the capability layout."""
        lines = [
            "// PCIe Capability Layout",
            f"`define CAP_PTR_START   8'h{self.capabilities_ptr():02X}",
            f"`define PM_BASE_PTR     8'h{self.pm:02X}",
            f"`define PM_NEXT_PTR     8'h{self.next_ptr('pm'):02X}",
            f"`define MSI_BASE_PTR    8'h{self.msi:02X}",
            f"`define MSI_NEXT_PTR    8'h{self.next_ptr('msi'):02X}",
            f"`define PCIE_BASE_PTR   8'h{self.pcie:02X}",
            f"`define PCIE_NEXT_PTR   8'h{self.next_ptr('pcie'):02X}",
        ]
        return "\n".join(lines)

    # ------------------------------------------------------------------
    # Serialisation (for donor profile JSON)
    # ------------------------------------------------------------------

    def to_dict(self) -> dict:
        d: dict = {"pcie": self.pcie, "pm": self.pm, "msi": self.msi}
        if self.extra:
            d["extra"] = self.extra
        return d

    @classmethod
    def from_dict(cls, data: dict) -> "CapabilityLayout":
        return cls(
            pcie=data.get("pcie", _DEFAULT_PCIE_PTR),
            pm=data.get("pm",   _DEFAULT_PM_PTR),
            msi=data.get("msi", _DEFAULT_MSI_PTR),
            extra=data.get("extra", {}),
        )


# ---------------------------------------------------------------------------
# Randomiser
# ---------------------------------------------------------------------------

def randomise_layout(
    rng: Optional[random.Random] = None,
    avoid_signature: bool = True,
) -> CapabilityLayout:
    """
    Generate a randomised capability layout that:
      - Is DWORD-aligned and within range
      - Has no overlapping blocks
      - Does NOT reproduce the default pcileech signature
        (PM@0x40, MSI@0x50, PCIe@0x60)

    Parameters
    ----------
    rng : random.Random, optional
        Pass an seeded RNG for reproducible results; a fresh one is used
        otherwise.
    avoid_signature : bool
        When True (default), regenerates until the layout differs from the
        default signature.
    """
    if rng is None:
        rng = random.Random()

    # Candidate offsets: multiples of 4 in [0x40, 0xD0]
    candidates = list(range(_MIN_CAP_OFFSET, 0xD4, 4))

    for _ in range(1000):
        # Pick 3 non-overlapping offsets for PCIe (60 bytes), PM (8), MSI (24)
        pcie = rng.choice(candidates)
        # PM must not overlap with PCIe block
        pm_candidates = [
            o for o in candidates
            if abs(o - pcie) >= max(_CAP_SIZES["pcie"], _CAP_SIZES["pm"]) + 4
        ]
        if not pm_candidates:
            continue
        pm = rng.choice(pm_candidates)

        # MSI must not overlap PCIe or PM
        msi_candidates = [
            o for o in candidates
            if (abs(o - pcie) >= max(_CAP_SIZES["pcie"], _CAP_SIZES["msi"]) + 4)
            and (abs(o - pm) >= max(_CAP_SIZES["pm"], _CAP_SIZES["msi"]) + 4)
        ]
        if not msi_candidates:
            continue
        msi = rng.choice(msi_candidates)

        layout = CapabilityLayout(pcie=pcie, pm=pm, msi=msi)
        ok, _ = layout.validate()
        if not ok:
            continue
        if avoid_signature and layout.matches_default_signature():
            continue
        return layout

    # Fallback to a known-good non-default layout
    return CapabilityLayout(pcie=0x40, pm=0xC8, msi=0xD0)


# ---------------------------------------------------------------------------
# Convenience: build layout from Arbor-captured offsets
# ---------------------------------------------------------------------------

def layout_from_arbor(
    pm_offset: int,
    msi_offset: int,
    pcie_offset: int,
    extra: Optional[Dict[str, int]] = None,
) -> CapabilityLayout:
    """
    Build a CapabilityLayout from offsets read in Arbor's capability view.

    Parameters
    ----------
    pm_offset : int
        Offset of Power Management capability (e.g. 0x50).
    msi_offset : int
        Offset of MSI capability.
    pcie_offset : int
        Offset of PCIe capability.
    extra : dict, optional
        Additional capabilities by short name, e.g. {"dsn": 0x100, "aer": 0x150}.
    """
    layout = CapabilityLayout(
        pcie=pcie_offset, pm=pm_offset, msi=msi_offset,
        extra=extra or {},
    )
    ok, errors = layout.validate()
    if not ok:
        raise ValueError("Invalid capability layout from Arbor data: " + "; ".join(errors))
    return layout

# ---------------------------------------------------------------------------
# Extended capability randomization
# ---------------------------------------------------------------------------

def randomise_extended_caps(
    cap_names: List[str],
    rng: Optional[random.Random] = None,
    first_offset: int = 0x100,
) -> Dict[str, int]:
    """
    Generate randomized extended capability offsets within PCIe extended config space.

    Extended capabilities live in the range 0x100-0xFFF (256B-4095B) and must be
    DWORD-aligned. This function randomizes their offsets to break signature patterns
    while ensuring no overlaps.

    Parameters
    ----------
    cap_names : list[str]
        List of extended capability names to randomize (e.g., ["aer", "ltr", "l1ss"]).
        Must be keys in _CAP_SIZES and EXTENDED_CAP_IDS.
    rng : random.Random, optional
        Seeded RNG for reproducible results; a fresh one is used otherwise.
    first_offset : int
        Offset for the first extended capability (default 0x100 per PCIe spec).

    Returns
    -------
    dict[str, int]
        Mapping of capability name → offset.

    Raises
    ------
    ValueError
        If capability names are invalid or if space is exhausted.

    Notes
    -----
    - Extended caps are chained via a "Next Capability Offset" field in each header.
    - Each extended cap header is 4 bytes (ID + Version + Next Pointer).
    - Minimum spacing between caps: cap_size + 4 bytes (for next pointer).
    - Maximum offset: 0xFFC (preserve 4-byte next pointer space).

    References
    ----------
    - PCIe Base Spec 3.0 §7.9 (Extended Capabilities)
    - IMPROVEMENT_ANALYSIS.md §2 (Extended Capability Offset Randomization)
    - HeavenFYouMissed guide (extended cap signature breaking)

    Example
    -------
    >>> extra_caps = randomise_extended_caps(["aer", "ltr", "l1ss"], seed=42)
    >>> print(extra_caps)
    {'aer': 0x100, 'ltr': 0x148, 'l1ss': 0x158}
    """
    if rng is None:
        rng = random.Random()

    # Validate capability names
    for cap_name in cap_names:
        if cap_name not in _CAP_SIZES:
            raise ValueError(f"Unknown capability '{cap_name}' (not in _CAP_SIZES)")
        if cap_name not in EXTENDED_CAP_IDS:
            raise ValueError(f"'{cap_name}' is not an extended capability (not in EXTENDED_CAP_IDS)")

    offsets: Dict[str, int] = {}
    current_offset = first_offset

    for cap_name in cap_names:
        offsets[cap_name] = current_offset
        cap_size = _CAP_SIZES[cap_name]

        # Add capability size + random padding (0-64 bytes)
        # Random padding breaks predictable offset patterns
        padding = rng.choice([0, 4, 8, 16, 32, 64])
        current_offset += cap_size + padding

        # Ensure DWORD alignment (PCIe spec requirement)
        current_offset = (current_offset + 3) & ~3

        # Prevent overflow into reserved space
        if current_offset > 0xFFC:
            raise ValueError(
                f"Extended capability space exhausted at '{cap_name}' "
                f"(offset would be 0x{current_offset:03X} > 0xFFC)"
            )

    return offsets
