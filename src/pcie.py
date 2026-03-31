"""
PCIe configuration space encoding for PCILeech-compatible bitstreams.

The PCIe config is stored in a designated set of configuration frames
(FAR_PCIE).  Frame 0 carries a magic sentinel plus all required fields;
frames 1–9 are reserved zeros.

Critical fields preserved byte-identical across all variants:
  - Vendor ID / Device ID
  - Class Code (stealth range, default 0x070000)
  - BAR0 size mask  (≥ 4 KiB for DMA)
  - Subsystem IDs
  - TLP capability flags
"""

from dataclasses import dataclass
from typing import List, Optional, Tuple

from bitstream import FRAME_WORDS, MAGIC_PCIE, FAR_PCIE, FRAMES_PCIE

# ---------------------------------------------------------------------------
# Stealth class codes — chosen to blend into commodity hardware
#
# SAFE classes: Windows loads a tolerant driver or no driver at all.
# These will NOT cause yellow bangs in Device Manager.
#
# REMOVED (cause yellow bangs):
#   GPU (0x030000)     — inbox driver probes GPU regs → Code 43
#   Audio (0x040300)   — hdaudbus.sys probes GCAP → Code 10
#   USB xHCI (0x0C0330) — usbxhci.sys probes CAPLENGTH → Code 10
# ---------------------------------------------------------------------------
STEALTH_CLASS_CODES = {
    "serial":       0x070000,   # Simple Communication Controller  (default)
    "network":      0x028000,   # Network Controller — Other (safest, no inbox driver)
    "ethernet":     0x020000,   # Ethernet Controller (e1000/igb tolerant)
    "wifi":         0x028000,   # Wireless Network Adapter — lowest scrutiny
    "sata":         0x010601,   # SATA AHCI Controller — storahci.sys, shows uninitialized disk
    "nvme":         0x010802,   # NVMe Controller — stornvme.sys, needs BAR0 >= 16KB
    "multimedia":   0x048000,   # Multimedia — Other (generic, no probing)
    "thunderbolt":  0x088000,   # Thunderbolt / USB4 Controller
    "smbus":        0x0C0500,   # SMBus Controller (extremely low scrutiny)
    "bridge":       0x060400,   # PCI-to-PCI Bridge (transparent)
    "sd_host":      0x080501,   # SD Host Controller
}

UNSAFE_CLASS_CODES = {
    0x030000,  # GPU
    0x040300,  # HD Audio
    0x0C0330,  # USB xHCI
}


def is_unsafe_class_code(class_code: int) -> bool:
    return class_code in UNSAFE_CLASS_CODES


MIN_BAR0_SIZE = 4096          # 4 KiB — absolute minimum for DMA operations
SUPPORTED_MAX_PAYLOAD = {128, 256, 512, 1024, 2048, 4096}
SUPPORTED_MAX_READ_REQ = {128, 256, 512, 1024, 2048, 4096}

# ---------------------------------------------------------------------------
# PCIeConfig dataclass
# ---------------------------------------------------------------------------

@dataclass
class PCIeConfig:
    """All PCIe config-space parameters embedded in the bitstream."""
    vendor_id:        int   = 0x10EE   # Xilinx — never 0xFFFF
    device_id:        int   = 0x7024   # Artix-7 PCIe endpoint
    class_code:       int   = 0x070000 # Serial controller (stealth)
    revision_id:      int   = 0x01
    subsys_vendor_id: int   = 0x10EE
    subsys_id:        int   = 0x0007
    bar0_size:        int   = 4096     # bytes, must be power-of-2 ≥ 4096
    bar0_prefetchable: bool = False
    bar0_64bit:       bool  = False
    max_payload:      int   = 128      # bytes
    max_read_req:     int   = 512      # bytes
    link_speed:       int   = 1        # PCIe Gen1
    link_width:       int   = 1        # x1

    # ------------------------------------------------------------------
    def validate(self) -> Tuple[bool, List[str]]:
        """Return (ok, [error strings])."""
        errors: List[str] = []
        if self.vendor_id == 0xFFFF:
            errors.append("Vendor ID 0xFFFF is an automatic-fail condition")
        if self.vendor_id == 0x0000:
            errors.append("Vendor ID 0x0000 is reserved")
        if self.bar0_size < MIN_BAR0_SIZE:
            errors.append(
                f"BAR0 size {self.bar0_size} B is below the {MIN_BAR0_SIZE} B DMA minimum"
            )
        if self.bar0_size & (self.bar0_size - 1):
            errors.append("BAR0 size must be a power of 2")
        if is_unsafe_class_code(self.class_code):
            errors.append(
                f"Class code 0x{self.class_code:06X} is unsafe (GPU/Audio/USB xHCI)"
            )
        if (self.class_code >> 16) == 0xFF:
            errors.append("Class code base 0xFF is suspicious — use a stealth code")
        if self.max_payload not in SUPPORTED_MAX_PAYLOAD:
            errors.append(
                f"Max Payload Size {self.max_payload} B is not a supported PCIe value"
            )
        if self.max_read_req not in SUPPORTED_MAX_READ_REQ:
            errors.append(
                f"Max Read Request {self.max_read_req} B is not a supported PCIe value"
            )
        return len(errors) == 0, errors


# ---------------------------------------------------------------------------
# Encode / decode helpers
# ---------------------------------------------------------------------------

def encode_pcie_frames(config: PCIeConfig) -> List[List[int]]:
    """
    Serialise *config* into FRAMES_PCIE configuration frames.

    Frame 0 layout (all words are 32-bit big-endian):
      [0]  MAGIC_PCIE
      [1]  format version (0x00000001)
      [2]  VendorID[15:0] | DeviceID[31:16]
      [3]  RevisionID[7:0] | ClassCode[31:8]
      [4]  SubsysVendorID[15:0] | SubsysID[31:16]
      [5]  BAR0 PCI mask  (~(size-1) | flags)
      [6]  BAR0 size in bytes
      [7]  MaxPayload[15:0] | MaxReadReq[31:16]
      [8]  LinkSpeed[7:0] | LinkWidth[15:8]
      [9]  TLP capability flags
      [10] XOR checksum of words [0..9]
      [11..100] reserved zeros
    """
    f0: List[int] = [0] * FRAME_WORDS

    f0[0] = MAGIC_PCIE
    f0[1] = 0x00000001
    f0[2] = (config.vendor_id & 0xFFFF) | ((config.device_id & 0xFFFF) << 16)
    f0[3] = (config.revision_id & 0xFF) | ((config.class_code & 0xFFFFFF) << 8)
    f0[4] = (config.subsys_vendor_id & 0xFFFF) | ((config.subsys_id & 0xFFFF) << 16)

    bar0_flags  = 0x00
    if config.bar0_prefetchable:
        bar0_flags |= 0x08
    if config.bar0_64bit:
        bar0_flags |= 0x04
    bar0_mask   = (~(config.bar0_size - 1)) & 0xFFFFFFFF
    f0[5] = bar0_mask | bar0_flags
    f0[6] = config.bar0_size & 0xFFFFFFFF

    f0[7] = (config.max_payload & 0xFFFF) | ((config.max_read_req & 0xFFFF) << 16)
    f0[8] = (config.link_speed & 0xFF)    | ((config.link_width  & 0xFF)    << 8)
    f0[9] = 0x00000347   # TLP caps: CfgRd|CfgWr|MemRd|MemWr|Cpl|DMArd|DMAwr

    chk = 0
    for i in range(10):
        chk ^= f0[i]
    f0[10] = chk

    frames: List[List[int]] = [f0]
    for _ in range(FRAMES_PCIE - 1):
        frames.append([0] * FRAME_WORDS)
    return frames


def decode_pcie_frames(frames: List[List[int]]) -> Optional[PCIeConfig]:
    """
    Deserialise a PCIeConfig from frame data returned by BitstreamParser.
    Returns None if the magic sentinel or checksum is invalid.
    """
    if not frames:
        return None
    f = frames[0]
    if len(f) < FRAME_WORDS:
        return None
    if f[0] != MAGIC_PCIE:
        return None

    # Verify checksum
    chk = 0
    for i in range(10):
        chk ^= f[i]
    if chk != f[10]:
        return None

    cfg = PCIeConfig()
    cfg.vendor_id        = f[2] & 0xFFFF
    cfg.device_id        = (f[2] >> 16) & 0xFFFF
    cfg.revision_id      = f[3] & 0xFF
    cfg.class_code       = (f[3] >> 8) & 0xFFFFFF
    cfg.subsys_vendor_id = f[4] & 0xFFFF
    cfg.subsys_id        = (f[4] >> 16) & 0xFFFF
    cfg.bar0_size        = f[6]
    cfg.max_payload      = f[7] & 0xFFFF
    cfg.max_read_req     = (f[7] >> 16) & 0xFFFF
    cfg.link_speed       = f[8] & 0xFF
    cfg.link_width       = (f[8] >> 8) & 0xFF
    return cfg
