"""
TLP (Transaction Layer Packet) handler configuration region.

Embedded in FAR_TLP frames so the verifier can confirm that the
bitstream is wired up to handle PCIe TLPs correctly (Config-space
reads/writes, Memory reads/writes, Completions, DMA).

Frame-0 layout:
  [0]  MAGIC_TLP  (0x544C5000)
  [1]  Version    (0x00000002)
  [2]  Capability flags (see TLP_CAP_* below)
  [3]  Link width (1, 4, 8, or 16)
  [4]  Link speed (1=Gen1, 2=Gen2, 3=Gen3, 4=Gen4)
       Note: Encoding supports Gen1-4. Hardware target (Artix-7) is Gen1 only.
       Donor values encode native speed for behavioral realism.
  [5]  TX FIFO depth (entries)
  [6]  RX FIFO depth (entries)
  [7]  DMA BAR offset
  [8]  DMA enabled flag
  [9]  Completion timeout (microseconds, 0 = default 50000)
       Used for accurate timing emulation per JPShag §14.1.
       Common ranges: 50-50000 (50us-50ms), 1000-100000 (1ms-100ms).
  [10] XOR checksum of words [0..9]
  [11..100]  reserved zeros
"""

from typing import Dict, List, Optional

from bitstream import FRAME_WORDS, MAGIC_TLP, FAR_TLP, FRAMES_TLP

# ---------------------------------------------------------------------------
# TLP capability flag bits
# ---------------------------------------------------------------------------
TLP_CAP_CFG_READ   = 0x0001
TLP_CAP_CFG_WRITE  = 0x0002
TLP_CAP_MEM_READ   = 0x0004
TLP_CAP_MEM_WRITE  = 0x0008
TLP_CAP_IO_READ    = 0x0010
TLP_CAP_IO_WRITE   = 0x0020
TLP_CAP_COMPLETION = 0x0040
TLP_CAP_DMA_READ   = 0x0100
TLP_CAP_DMA_WRITE  = 0x0200

# Default: everything a PCILeech-core endpoint needs
TLP_FLAGS_DEFAULT = (
    TLP_CAP_CFG_READ  | TLP_CAP_CFG_WRITE  |
    TLP_CAP_MEM_READ  | TLP_CAP_MEM_WRITE  |
    TLP_CAP_COMPLETION |
    TLP_CAP_DMA_READ  | TLP_CAP_DMA_WRITE
)
TLP_FLAGS_SUPPORTED = TLP_FLAGS_DEFAULT


def prune_tlp_caps(capabilities: int) -> int:
    """Mask capability bits to those supported by the firmware."""
    return capabilities & TLP_FLAGS_SUPPORTED


def encode_tlp_frames(
    link_width: int = 1,
    link_speed: int = 1,
    capabilities: Optional[int] = None,
    tx_fifo_depth: int = 16,
    rx_fifo_depth: int = 16,
    dma_bar_offset: int = 0x1000,
    dma_enabled: bool = True,
    completion_timeout_us: int = 50000,
) -> List[List[int]]:
    """
    Encode TLP handler configuration into FRAMES_TLP configuration frames.

    Parameters
    ----------
    link_width : int
        PCIe link width (1, 4, 8, or 16 lanes).
    link_speed : int
        PCIe generation (1=Gen1@2.5GT/s, 2=Gen2@5.0GT/s, 3=Gen3@8.0GT/s, 4=Gen4@16.0GT/s).
        Note: Encoding supports Gen1-4. Hardware target (Artix-7) is Gen1 only.
        Donor values encode native speed for behavioral realism.
    tx_fifo_depth : int
        TX FIFO depth in entries.  Typical values: 8–16 (low-bandwidth),
        16–32 (medium), 64–128+ (high-bandwidth like NVMe/GPU).
        Sourced from donor profile ``tlp_analysis.tx_fifo_depth``.
    rx_fifo_depth : int
        RX FIFO depth in entries.  Same ranges as *tx_fifo_depth*.
        Sourced from donor profile ``tlp_analysis.rx_fifo_depth``.
    dma_bar_offset : int
        Base address offset for the DMA engine BAR region.
        Sourced from donor profile ``tlp_analysis.dma_bar_offset``.
    dma_enabled : bool
        Whether DMA is enabled in the TLP handler (default True).
    completion_timeout_us : int
        Completion timeout in microseconds.  Controls how long the device
        waits for a completion TLP before signalling a timeout error.
        Sourced from donor profile ``tlp_analysis.device_behavior.completion_timeout_range``.
        Typical values: 50000 (50ms default), 1000 (1ms aggressive),
        100000 (100ms relaxed for GPUs).
        Per JPShag §14.1, matching the donor's timeout range improves
        emulation accuracy and avoids driver-side timeout mismatches.
    """
    f0: List[int] = [0] * FRAME_WORDS
    f0[0] = MAGIC_TLP
    f0[1] = 0x00000002           # version (2 = includes completion timeout)
    caps = TLP_FLAGS_DEFAULT if capabilities is None else prune_tlp_caps(capabilities)
    f0[2] = caps                 # capability flags
    f0[3] = link_width & 0xFF
    f0[4] = link_speed & 0xFF
    f0[5] = tx_fifo_depth & 0xFFFFFFFF
    f0[6] = rx_fifo_depth & 0xFFFFFFFF
    f0[7] = dma_bar_offset & 0xFFFFFFFF
    f0[8] = 0x00000001 if dma_enabled else 0x00000000
    f0[9] = completion_timeout_us & 0xFFFFFFFF

    chk = 0
    for i in range(10):
        chk ^= f0[i]
    f0[10] = chk

    frames: List[List[int]] = [f0]
    for _ in range(FRAMES_TLP - 1):
        frames.append([0] * FRAME_WORDS)
    return frames


def decode_tlp_frames(frames: List[List[int]]) -> Optional[Dict]:
    """
    Decode TLP handler configuration from frame data.
    Returns a dict of fields on success, or None on bad magic / checksum.
    """
    if not frames:
        return None
    f = frames[0]
    if len(f) < FRAME_WORDS:
        return None
    if f[0] != MAGIC_TLP:
        return None

    version = f[1]

    # Version 2: checksum covers words [0..9], stored in [10]
    if version >= 2:
        chk = 0
        for i in range(10):
            chk ^= f[i]
        if chk != f[10]:
            return None
        return {
            "capabilities":           f[2],
            "link_width":             f[3],
            "link_speed":             f[4],
            "tx_fifo_depth":          f[5],
            "rx_fifo_depth":          f[6],
            "dma_bar_offset":         f[7],
            "dma_enabled":            bool(f[8]),
            "completion_timeout_us":  f[9],
        }

    # Version 1 (legacy): checksum covers words [0..8], stored in [9]
    chk = 0
    for i in range(9):
        chk ^= f[i]
    if chk != f[9]:
        return None

    return {
        "capabilities":           f[2],
        "link_width":             f[3],
        "link_speed":             f[4],
        "tx_fifo_depth":          f[5],
        "rx_fifo_depth":          f[6],
        "dma_bar_offset":         f[7],
        "dma_enabled":            bool(f[8]),
        "completion_timeout_us":  50000,  # default for v1 frames
    }
