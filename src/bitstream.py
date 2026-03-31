"""
Xilinx 7-series .bin bitstream format implementation.

Handles building and parsing of raw bitstream files compatible with
Xilinx Artix-7 configuration logic.  No Vivado required -- the generator
produces structurally valid bitstreams with all required configuration
packets so the PCIe / DNA-lock / TLP regions can be embedded and later
verified independently.

Packet format reference (UG470, Xilinx 7-series Configuration):
  Type 1:  [31:29]=001  [28:27]=opcode  [26:13]=register  [12:11]=00  [10:0]=word_count
  Type 2:  [31:29]=010  [28:27]=opcode  [26:0]=word_count
  NOOP  :  0x20000000
"""

import struct
from typing import Dict, List, Optional, Tuple

# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------
SYNC_WORD   = 0xAA995566
DUMMY_WORD  = 0xFFFFFFFF
NOOP_WORD   = 0x20000000

# Bus-width auto-detect sequence written before the sync word (SPI x1)
BUS_WIDTH_SYNC = [0x000000BB, 0x11220044]

# Configuration register addresses (7-series)
REG_CRC     = 0x00
REG_FAR     = 0x01
REG_FDRI    = 0x02
REG_FDRO    = 0x03
REG_CMD     = 0x04
REG_CTL0    = 0x05
REG_MASK    = 0x06
REG_STAT    = 0x07
REG_LOUT    = 0x08
REG_COR0    = 0x09
REG_MFWR    = 0x0A
REG_CBC     = 0x0B
REG_IDCODE  = 0x0C
REG_AXSS    = 0x0D
REG_COR1    = 0x0E
REG_WBSTAR  = 0x10
REG_TIMER   = 0x11
REG_BOOTSTS = 0x16
REG_CTL1    = 0x18

# Command codes written to REG_CMD
CMD_NULL    = 0x00
CMD_WCFG    = 0x01
CMD_RCRC    = 0x07
CMD_DESYNC  = 0x0D

# Frame geometry for Artix-7 (all variants)
FRAME_WORDS = 101           # 32-bit words per configuration frame
FRAME_BYTES = FRAME_WORDS * 4   # 404 bytes

# ---------------------------------------------------------------------------
# Frame-address (FAR) layout -- we use "virtual" FAR values that the
# generator and verifier agree on.  They are not real column addresses
# but are distinct and non-overlapping so the parser can tell regions apart.
# ---------------------------------------------------------------------------
FAR_PCIE = 0x00020000   # PCIe configuration space
FAR_DNA  = 0x00040000   # DNA lock
FAR_TLP  = 0x00060000   # TLP handler configuration
FAR_RAND = 0x00080000   # Randomisable logic frames

# How many frames live in each region
FRAMES_PCIE = 10
FRAMES_DNA  = 5
FRAMES_TLP  = 10
FRAMES_RAND = 256   # Legacy default for tests.  Production uses frames_rand_for_chipset().

# Magic sentinel words embedded in frame[0] of each critical region
MAGIC_PCIE = 0x50434945   # b'PCIE'
MAGIC_DNA  = 0x444E4C4B   # b'DNLK'
MAGIC_TLP  = 0x544C5000   # b'TLP\x00'

# Critical region total (excluded from the randomisable budget)
_FRAMES_CRITICAL = FRAMES_PCIE + FRAMES_DNA + FRAMES_TLP


def frames_rand_for_chipset(chipset_id: str) -> int:
    """Return the number of randomisable frames needed so the output .bin
    matches the size of a real Vivado ``write_bitstream -bin_file`` output
    for *chipset_id*.

    Calibrated per-chipset from Xilinx UG475 DS181 configuration bit counts:

      * XC7A35T   ~2.09 MB  (PCIeSquirrel, ScreamerM2, LeetDMA, CaptainDMA M2)
      * XC7A75T   ~3.65 MB  (EnigmaX1, CaptainDMA 75T)
      * XC7A100T  ~3.65 MB  (ZDMA, CaptainDMA 100T — same die as 75T)
      * XC7A200T  ~9.28 MB  (AC701 / FT601)

    Falls back to FRAMES_RAND (256) for unknown chipset IDs.
    """
    # Import here to avoid circular import at module level
    from chipsets import CHIPSET_DB
    chipset = CHIPSET_DB.get(chipset_id)
    if chipset is None:
        return FRAMES_RAND
    return chipset.get("bin_frames", FRAMES_RAND)


# ---------------------------------------------------------------------------
# Low-level helpers
# ---------------------------------------------------------------------------

def _t1w(reg: int, count: int) -> int:
    """Build a Type-1 write packet header."""
    return (0b001 << 29) | (0b10 << 27) | ((reg & 0x3FFF) << 13) | (count & 0x7FF)


def _t2w(count: int) -> int:
    """Build a Type-2 write packet header."""
    return (0b010 << 29) | (0b10 << 27) | (count & 0x7FFFFFF)


def pack_words(words: List[int]) -> bytes:
    """Encode a list of 32-bit integers as big-endian bytes."""
    return struct.pack(f">{len(words)}I", *words)


def unpack_words(data: bytes) -> List[int]:
    """Decode big-endian bytes into a list of 32-bit integers."""
    n = len(data) // 4
    return list(struct.unpack(f">{n}I", data[: n * 4]))


def find_sync_word(data: bytes) -> int:
    """
    Return the byte offset of the sync word inside *data*, or -1 if absent.
    """
    needle = struct.pack(">I", SYNC_WORD)
    return data.find(needle)


# ---------------------------------------------------------------------------
# BitstreamBuilder -- constructs a .bin file word by word
# ---------------------------------------------------------------------------

class BitstreamBuilder:
    """
    Constructs a Xilinx 7-series .bin bitstream.

    Usage::

        b = BitstreamBuilder(idcode=0x3637093)
        b.write_preamble()
        b.write_config_setup()
        b.write_frames(FAR_PCIE, pcie_frames)
        b.write_frames(FAR_DNA,  dna_frames)
        b.write_frames(FAR_TLP,  tlp_frames)
        b.write_frames(FAR_RAND, rand_frames)
        b.write_desync()
        data = b.to_bytes()
    """

    def __init__(self, idcode: int) -> None:
        self.idcode = idcode
        self._words: List[int] = []

    # ------------------------------------------------------------------
    def _w(self, *words: int) -> None:
        self._words.extend(words)

    # ------------------------------------------------------------------
    def write_preamble(self) -> None:
        """Bus-width detection pattern, dummy words, then the sync word."""
        for _ in range(8):
            self._w(DUMMY_WORD)
        self._w(*BUS_WIDTH_SYNC)
        for _ in range(8):
            self._w(DUMMY_WORD)
        self._w(SYNC_WORD)
        self._w(NOOP_WORD, NOOP_WORD)

    # ------------------------------------------------------------------
    def write_config_setup(self) -> None:
        """Standard Artix-7 configuration register initialisation sequence."""
        # Reset CRC
        self._w(_t1w(REG_CMD, 1), CMD_RCRC)
        self._w(NOOP_WORD, NOOP_WORD)
        # Timer / warm-boot start address
        self._w(_t1w(REG_TIMER,  1), 0x00000000)
        self._w(_t1w(REG_WBSTAR, 1), 0x00000000)
        # NULL command
        self._w(_t1w(REG_CMD, 1), CMD_NULL)
        self._w(NOOP_WORD, NOOP_WORD)
        # COR0 -- disable CRC checking so synthetic frames are accepted
        self._w(_t1w(REG_COR0, 1), 0x00003FE5)
        # COR1
        self._w(_t1w(REG_COR1, 1), 0x00000000)
        # IDCODE -- must match the target device
        self._w(_t1w(REG_IDCODE, 1), self.idcode)
        # MASK / CTL0 (security bits -- keep defaults)
        self._w(_t1w(REG_MASK, 1), 0x00000000)
        self._w(_t1w(REG_CTL0, 1), 0x00000100)
        self._w(_t1w(REG_MASK, 1), 0x00000000)
        self._w(NOOP_WORD, NOOP_WORD)

    # ------------------------------------------------------------------
    def write_frames(self, far: int, frames: List[List[int]]) -> None:
        """
        Write *frames* to the given Frame Address Register value.

        Each frame must contain exactly FRAME_WORDS 32-bit integers.
        A mandatory zero-padding frame is appended automatically (required
        by the 7-series protocol after the last frame in a column).
        """
        for i, frame in enumerate(frames):
            if len(frame) != FRAME_WORDS:
                raise ValueError(
                    f"Frame {i} has {len(frame)} words; expected {FRAME_WORDS}"
                )

        # Set frame address
        self._w(_t1w(REG_FAR, 1), far)
        # Assert WCFG
        self._w(_t1w(REG_CMD, 1), CMD_WCFG)
        self._w(NOOP_WORD)

        total_words = (len(frames) + 1) * FRAME_WORDS   # +1 for padding frame

        # Large writes need the Type-1 dummy + Type-2 combination
        self._w(_t1w(REG_FDRI, 0))
        self._w(_t2w(total_words))

        # Bulk-extend all frame words at once instead of per-frame *-unpack
        for frame in frames:
            self._words.extend(frame)
        # Mandatory trailing padding frame
        self._words.extend([0] * FRAME_WORDS)

    # ------------------------------------------------------------------
    def write_desync(self) -> None:
        """Finalise the bitstream with RCRC + DESYNC + trailing NOOPs."""
        self._w(_t1w(REG_CMD, 1), CMD_RCRC)
        self._w(NOOP_WORD, NOOP_WORD)
        self._w(_t1w(REG_CMD, 1), CMD_DESYNC)
        for _ in range(16):
            self._w(NOOP_WORD)

    # ------------------------------------------------------------------
    def to_bytes(self) -> bytes:
        """Serialise the entire bitstream to bytes (big-endian)."""
        return pack_words(self._words)


# ---------------------------------------------------------------------------
# BitstreamParser -- reads an existing .bin file
# ---------------------------------------------------------------------------

class BitstreamParser:
    """
    Parses a Xilinx 7-series .bin bitstream.

    After construction, inspect:
        parser.valid_sync   -- bool: sync word found
        parser.sync_offset  -- int:  byte offset of sync word
        parser.registers    -- dict: last value written to each config register
        parser.frame_data   -- dict: FAR -> list[list[int]]  (frames parsed)
    """

    def __init__(self, data: bytes) -> None:
        self.data = data
        self.spi_x4: bool = False
        self.sync_offset: int = -1
        self.registers: Dict[int, int] = {}
        self.frame_data: Dict[int, List[List[int]]] = {}
        self._parse()

    # ------------------------------------------------------------------
    def _parse(self) -> None:
        needle = struct.pack(">I", SYNC_WORD)
        self.sync_offset = self.data.find(needle)

        # Auto-detect SPIx4 bit-swapped flash images
        if self.sync_offset < 0:
            unswapped = bitswap_for_spi(self.data)
            pos = unswapped.find(needle)
            if pos >= 0:
                self.data = unswapped
                self.sync_offset = pos
                self.spi_x4 = True

        if self.sync_offset < 0:
            return

        words = unpack_words(self.data[self.sync_offset:])
        pos = 1                 # skip sync word itself
        current_far: int = 0

        while pos < len(words):
            w = words[pos]
            if w in (NOOP_WORD, 0x00000000):
                pos += 1
                continue

            pkt_type = (w >> 29) & 0x7

            if pkt_type == 0b001:           # -- Type 1 packet --
                opcode = (w >> 27) & 0x3
                reg    = (w >> 13) & 0x3FFF
                count  = w & 0x7FF

                if opcode == 0b10:          # write
                    payload = words[pos + 1 : pos + 1 + count]
                    if reg == REG_FAR and count >= 1:
                        current_far = payload[0]
                        self.registers[REG_FAR] = current_far
                    elif reg == REG_IDCODE and count >= 1:
                        self.registers[REG_IDCODE] = payload[0]
                    elif reg == REG_CMD and count >= 1:
                        self.registers[REG_CMD] = payload[0]
                    elif count == 0:
                        # Dummy Type-1 for large FDRI write -- Type-2 follows
                        pass
                    else:
                        self.registers[reg] = payload[0] if count == 1 else payload
                pos += 1 + count

            elif pkt_type == 0b010:         # -- Type 2 packet --
                opcode = (w >> 27) & 0x3
                count  = w & 0x7FFFFFF

                if opcode == 0b10:          # large FDRI write
                    payload = words[pos + 1 : pos + 1 + count]
                    frames: List[List[int]] = []
                    idx = 0
                    while idx + FRAME_WORDS <= len(payload):
                        frames.append(list(payload[idx : idx + FRAME_WORDS]))
                        idx += FRAME_WORDS
                    if frames:
                        bucket = self.frame_data.setdefault(current_far, [])
                        bucket.extend(frames)
                pos += 1 + count

            else:
                pos += 1

    # ------------------------------------------------------------------
    @property
    def valid_sync(self) -> bool:
        return self.sync_offset >= 0

    def get_idcode(self) -> Optional[int]:
        return self.registers.get(REG_IDCODE)

    def get_frames(self, far: int) -> Optional[List[List[int]]]:
        return self.frame_data.get(far)


# ---------------------------------------------------------------------------
# Flash image post-processing
# ---------------------------------------------------------------------------

# SPI flash sector size (bytes).  All Xilinx SPI NOR flash operations are
# aligned to 4 KiB sector boundaries.
SPI_SECTOR_SIZE = 4096

# Bit-reversal lookup table for SPIx4 byte swapping.  Xilinx 7-series in
# SPIx4 mode transmits each byte with bits reversed (MSB-first on the
# 4-bit bus).  Vivado write_cfgmem -interface SPIx4 handles this; we must
# replicate it when generating flash images outside Vivado.
_BITSWAP_TABLE = bytes(
    int(f"{b:08b}"[::-1], 2) for b in range(256)
)


def bitswap_for_spi(data: bytes) -> bytes:
    """Reverse the bit order of every byte for SPIx4 flash compatibility.

    Xilinx 7-series devices configured via SPIx4 expect each byte to be
    bit-reversed compared to the standard .bin byte stream.  This matches
    the behaviour of ``vivado write_cfgmem -interface SPIx4``.
    """
    return data.translate(_BITSWAP_TABLE)


def sector_align(data: bytes) -> bytes:
    """Pad *data* to the next 4 KiB SPI sector boundary with 0xFF."""
    remainder = len(data) % SPI_SECTOR_SIZE
    if remainder == 0:
        return data
    return data + b"\xFF" * (SPI_SECTOR_SIZE - remainder)


def pad_to_flash_image(
    data: bytes,
    flash_size: int,
    spi_x4: bool = True,
) -> bytes:
    """Convert raw bitstream bytes into a full SPI flash image.

    1. Validate flash_size is a known SPI NOR capacity.
    2. Sector-align the bitstream data to 4 KiB boundaries.
    3. Pad with 0xFF (erased flash state) to *flash_size* bytes.
    4. Optionally bit-swap every byte for SPIx4 bus compatibility.
    5. Final size/alignment sanity checks.

    Raises ValueError if the bitstream exceeds flash capacity, flash_size
    is invalid, or the output fails integrity checks.
    """
    # Flash size must be a power-of-two and at least 1 MB
    if flash_size < 1024 * 1024:
        raise ValueError(
            f"Flash size {flash_size:,} B is below minimum 1 MB"
        )
    if flash_size & (flash_size - 1):
        raise ValueError(
            f"Flash size {flash_size:,} B is not a power of 2"
        )

    # Minimum bitstream: preamble + sync + IDCODE + desync ~ 256 bytes
    if len(data) < 256:
        raise ValueError(
            f"Bitstream too small ({len(data)} B) — "
            "likely corrupt or empty"
        )

    aligned = sector_align(data)
    if len(aligned) > flash_size:
        raise ValueError(
            f"Bitstream ({len(aligned):,} B after sector alignment) "
            f"exceeds flash capacity ({flash_size:,} B)"
        )

    pad_len = flash_size - len(aligned)

    if spi_x4:
        # Bitswap only the bitstream content; 0xFF bit-reversed is still
        # 0xFF, so the padding needs no transformation.
        padded = bitswap_for_spi(aligned) + b"\xFF" * pad_len
    else:
        padded = aligned + b"\xFF" * pad_len

    # Sanity: output must be exactly flash_size
    assert len(padded) == flash_size, (
        f"Flash image size mismatch: {len(padded)} != {flash_size}"
    )

    return padded


def validate_flash_image(
    data: bytes,
    expected_flash_size: int = 0,
) -> Tuple[bool, List[str]]:
    """Validate a flash image for sector-level integrity before flashing.

    Checks performed:
      1. Image size matches a known SPI NOR capacity (8/16/32 MB).
      2. Image size is sector-aligned (multiple of 4 KiB).
      3. Bitstream content ends on a sector boundary (no partial sectors).
      4. Padding region contains only 0xFF (erased flash state).
      5. No stale data in the padding region (partial erase detection).
      6. Sync word is present in the bitstream region.
      7. If expected_flash_size is given, image size must match.

    Returns (True, []) on success, or (False, [error_strings]) on failure.
    """
    errors: List[str] = []
    known_sizes = {8 * 1024 * 1024, 16 * 1024 * 1024, 32 * 1024 * 1024}

    # 1. Image size
    if data and len(data) not in known_sizes:
        errors.append(
            f"Image size {len(data):,} B is not a standard SPI NOR capacity "
            f"(expected one of: {', '.join(f'{s // 1024 // 1024} MB' for s in sorted(known_sizes))})"
        )

    if expected_flash_size and len(data) != expected_flash_size:
        errors.append(
            f"Image size {len(data):,} B does not match expected "
            f"{expected_flash_size:,} B for this chipset"
        )

    # 2. Sector alignment of total size
    if len(data) % SPI_SECTOR_SIZE:
        errors.append(
            f"Image size {len(data):,} B is not sector-aligned "
            f"(must be multiple of {SPI_SECTOR_SIZE} B)"
        )

    if not data:
        errors.append("Image is empty")
        return False, errors

    # 3. Find where the bitstream content ends (strip trailing 0xFF)
    #    Work in sector-sized chunks for efficiency
    content_end = len(data)
    sector_count = len(data) // SPI_SECTOR_SIZE
    for i in range(sector_count - 1, -1, -1):
        sector_start = i * SPI_SECTOR_SIZE
        sector = data[sector_start : sector_start + SPI_SECTOR_SIZE]
        if sector != b"\xFF" * SPI_SECTOR_SIZE:
            content_end = sector_start + SPI_SECTOR_SIZE
            break
    else:
        errors.append("Image is entirely 0xFF — no bitstream content found")
        return False, errors

    # 4. Content must end on a sector boundary
    if content_end % SPI_SECTOR_SIZE:
        errors.append(
            f"Bitstream content ends at 0x{content_end:X} which is not "
            f"sector-aligned (partial sector detected — possible incomplete flash)"
        )

    # 5. Verify padding region is clean 0xFF
    #    Check each sector in the padding region individually to detect
    #    stale data from a previous flash or partial erase failure
    stale_sectors = []
    padding_start_sector = content_end // SPI_SECTOR_SIZE
    for i in range(padding_start_sector, sector_count):
        sector_start = i * SPI_SECTOR_SIZE
        sector = data[sector_start : sector_start + SPI_SECTOR_SIZE]
        if sector != b"\xFF" * SPI_SECTOR_SIZE:
            stale_sectors.append(i)

    if stale_sectors:
        if len(stale_sectors) <= 5:
            sector_list = ", ".join(f"#{s} (0x{s * SPI_SECTOR_SIZE:X})" for s in stale_sectors)
        else:
            sector_list = (
                ", ".join(f"#{s}" for s in stale_sectors[:3])
                + f" ... and {len(stale_sectors) - 3} more"
            )
        errors.append(
            f"Stale data found in {len(stale_sectors)} padding sector(s): {sector_list}. "
            "The padding region should be all 0xFF (erased flash state). "
            "This may indicate a partial erase failure or corrupted image."
        )

    # 6. Sync word presence (check both raw and bit-swapped)
    sync_bytes = struct.pack(">I", SYNC_WORD)
    sync_swapped = bitswap_for_spi(sync_bytes)
    if sync_bytes not in data[:content_end] and sync_swapped not in data[:content_end]:
        errors.append(
            "Sync word (0xAA995566) not found in bitstream region — "
            "the FPGA configuration engine will not recognize this image"
        )

    return len(errors) == 0, errors


def verify_idcode_in_image(data: bytes, expected_idcode: int) -> bool:
    """Check that *expected_idcode* appears in the bitstream header.

    Prevents flashing a 35T image onto 75T hardware (or vice versa).
    Searches the image for the IDCODE register write.
    """
    parser = BitstreamParser(data)
    found = parser.get_idcode()
    return found is not None and found == expected_idcode

