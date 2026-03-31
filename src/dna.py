"""
57-bit DNA validation, parsing, and frame-level lock encoding.

The Xilinx Artix-7 DEVICE_DNA primitive exposes a 57-bit factory-programmed
identifier unique to each die.  This module:

  1. Validates user-supplied DNA strings (hex OR binary, with or without
     the 0x / 0b prefix).
  2. Encodes the DNA value into a tamper-evident lock region embedded in
     the bitstream (FAR_DNA frames).
  3. Decodes and verifies that region during the verification pass.

Lock region frame-0 layout (32-bit words, big-endian):
  [0]  MAGIC_DNA  (0x444E4C4B — 'DNLK')
  [1]  Format version  (0x00000001)
  [2]  Obfuscated DNA-lo  = dna[31:0]  XOR _KEY_LO
  [3]  Obfuscated DNA-hi  = dna[56:32] XOR _KEY_HI
  [4]  SHA-256-derived 32-bit checksum of the raw DNA
  [5]  DNA bit-width field (57)
  [6]  Lock-enabled flag  (0x00000001)
  [7]  Raw DNA-lo  (for in-field readback)
  [8]  Raw DNA-hi
  [9]  Integrity word = XOR of words [0..8]
  [10..100]  reserved zeros
"""

import hashlib
import re
import struct
from typing import List, Optional, Tuple

from bitstream import FRAME_WORDS, MAGIC_DNA, FAR_DNA, FRAMES_DNA

# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------
DNA_BITS = 57
DNA_MASK = (1 << DNA_BITS) - 1

# Obfuscation keys — split across two 32-bit halves
_KEY_LO: int = 0x1A2B3C4D
_KEY_HI: int = 0x00E5F607   # only lower 25 bits significant


# ---------------------------------------------------------------------------
# Validation helpers
# ---------------------------------------------------------------------------

def validate_dna_string(dna_str: str) -> Tuple[bool, str]:
    """
    Check that *dna_str* is a valid 57-bit DNA value.

    Accepted formats:
      - Hex with prefix:    0x1A2B3C4D5E6F07   (up to 15 hex digits)
      - Hex without prefix: 1A2B3C4D5E6F07
      - Binary with prefix: 0b101...            (up to 57 binary digits)
      - Binary w/o prefix:  101...              (up to 57 binary digits)

    Returns (True, "") on success or (False, error_message) on failure.
    """
    if not dna_str or not dna_str.strip():
        return False, "DNA string is empty"

    s = dna_str.strip()

    # ── Hex (with prefix) ───────────────────────────────────────────────
    if s.lower().startswith("0x"):
        hex_body = s[2:]
        if not re.fullmatch(r"[0-9a-fA-F]{1,16}", hex_body):
            return False, (
                f"Invalid hex DNA '{hex_body}': "
                "expected 1–16 hexadecimal digits (≤ 57 bits)"
            )
        if int(hex_body, 16) > DNA_MASK:
            return False, (
                f"DNA value 0x{int(hex_body,16):X} exceeds the "
                f"57-bit maximum (0x{DNA_MASK:X})"
            )
        return True, ""

    # ── Binary (with prefix) ────────────────────────────────────────────
    if s.lower().startswith("0b"):
        bin_body = s[2:]
        if not re.fullmatch(r"[01]{1,57}", bin_body):
            return False, (
                f"Invalid binary DNA '{bin_body}': "
                "expected 1–57 binary digits"
            )
        if int(bin_body, 2) > DNA_MASK:
            return False, "DNA value exceeds the 57-bit maximum"
        return True, ""

    # ── Raw hex (no prefix, 1–16 hex chars that include A–F) ───────────
    if re.fullmatch(r"[0-9a-fA-F]{1,16}", s):
        # Disambiguate pure-binary strings (only 0/1) only if len > 16 — not
        # possible here, so treat as hex when non-binary chars are present.
        # Pure-decimal / pure-binary strings also match; treat as hex if they
        # contain any of [2-9a-fA-F], otherwise fall through to binary check.
        if re.search(r"[2-9a-fA-F]", s):
            val = int(s, 16)
            if val > DNA_MASK:
                return False, (
                    f"DNA value 0x{val:X} exceeds the 57-bit maximum"
                )
            return True, ""

    # ── Raw binary (no prefix, up to 57 digits of 0/1) ──────────────────
    if re.fullmatch(r"[01]{1,57}", s):
        if int(s, 2) > DNA_MASK:
            return False, "DNA value exceeds the 57-bit maximum"
        return True, ""

    # ── Pure decimal digits that don't fit the above ────────────────────
    if re.fullmatch(r"[0-9]{1,16}", s):
        val = int(s, 16)   # treat ambiguous numeric-only strings as hex
        if val > DNA_MASK:
            return False, (
                f"DNA value 0x{val:X} exceeds the 57-bit maximum"
            )
        return True, ""

    return False, (
        f"Cannot parse DNA '{dna_str}'. "
        "Use hex (0x… or hex digits) or binary (0b… or binary digits)."
    )


def parse_dna(dna_str: str) -> int:
    """
    Parse a DNA string and return its integer value.
    Raises ValueError if the string is invalid.
    """
    ok, msg = validate_dna_string(dna_str)
    if not ok:
        raise ValueError(msg)

    s = dna_str.strip()

    if s.lower().startswith("0x"):
        return int(s[2:], 16) & DNA_MASK
    if s.lower().startswith("0b"):
        return int(s[2:], 2) & DNA_MASK
    # Pure binary string
    if re.fullmatch(r"[01]{1,57}", s) and not re.search(r"[2-9a-fA-F]", s):
        return int(s, 2) & DNA_MASK
    # Hex (with or without non-binary digits)
    return int(s, 16) & DNA_MASK


# ---------------------------------------------------------------------------
# Checksum
# ---------------------------------------------------------------------------

def _dna_checksum(dna_value: int) -> int:
    """Return a 32-bit SHA-256–derived checksum for *dna_value*."""
    raw = struct.pack(">Q", dna_value & DNA_MASK)
    digest = hashlib.sha256(raw).digest()
    return struct.unpack(">I", digest[:4])[0]


# ---------------------------------------------------------------------------
# Frame encode / decode
# ---------------------------------------------------------------------------

def encode_dna_lock(dna_value: int) -> List[List[int]]:
    """
    Encode *dna_value* (57-bit integer) into FRAMES_DNA configuration frames.
    The encoding is tamper-evident: the integrity word detects any single-word
    corruption of the critical fields.
    """
    dna_value &= DNA_MASK

    dna_lo = dna_value & 0xFFFFFFFF
    dna_hi = (dna_value >> 32) & 0x1FFFFFF   # 25 bits

    chksum = _dna_checksum(dna_value)

    f0: List[int] = [0] * FRAME_WORDS
    f0[0] = MAGIC_DNA
    f0[1] = 0x00000001                          # version
    f0[2] = dna_lo ^ _KEY_LO                    # obfuscated lo
    f0[3] = dna_hi ^ _KEY_HI                    # obfuscated hi
    f0[4] = chksum
    f0[5] = DNA_BITS
    f0[6] = 0x00000001                          # lock enabled
    f0[7] = dna_lo                              # raw lo (readback)
    f0[8] = dna_hi                              # raw hi (readback)

    integrity = 0
    for i in range(9):
        integrity ^= f0[i]
    f0[9] = integrity

    frames: List[List[int]] = [f0]
    for _ in range(FRAMES_DNA - 1):
        frames.append([0] * FRAME_WORDS)
    return frames


def decode_dna_lock(frames: List[List[int]]) -> Optional[int]:
    """
    Decode and verify the DNA lock region.
    Returns the 57-bit DNA integer on success, or None on any failure
    (bad magic, integrity mismatch, checksum mismatch, lock disabled).
    """
    if not frames:
        return None
    f = frames[0]
    if len(f) < FRAME_WORDS:
        return None

    if f[0] != MAGIC_DNA:
        return None
    if f[6] != 0x00000001:       # lock must be enabled
        return None

    # Integrity check
    integrity = 0
    for i in range(9):
        integrity ^= f[i]
    if integrity != f[9]:
        return None

    # Verify obfuscated copies are consistent with raw values
    dna_lo = f[7]
    dna_hi = f[8]
    if f[2] != (dna_lo ^ _KEY_LO):
        return None
    if f[3] != (dna_hi ^ _KEY_HI):
        return None

    dna_value = ((dna_hi << 32) | dna_lo) & DNA_MASK

    # Checksum verification
    if f[4] != _dna_checksum(dna_value):
        return None

    return dna_value
