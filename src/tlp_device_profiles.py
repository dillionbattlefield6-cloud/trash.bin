"""
TLP device behavioral profiles — per-device transaction-layer emulation data.

This module complements the lightweight donor profiles in donorrs/ with richer,
class-level behavioral tables used by the TLP encoder to make the emulated
endpoint behave realistically at the packet level.

Why this matters
----------------
Anti-cheat / driver-integrity systems that go beyond simple VID/DID checks may
profile PCIe traffic:
  * How quickly does the device respond to config reads?
  * Does it issue DMA bursts or trickle data?
  * Does it acknowledge completions inline or deferred?
  * Does it signal interrupts via MSI, MSI-X, or legacy INTx?

Matching these patterns to the donor class significantly raises the bar for
software-only detection.

Structure
---------
DEVICE_CLASS_PROFILES  — keyed by the 3-byte class code (e.g. "010601" for
                         SATA AHCI) with generic class defaults.
DEVICE_SPECIFIC_PROFILES — keyed by "<VID>:<DID>" (uppercase hex, no 0x prefix)
                           for fine-grained overrides on known silicon.

Each profile dict contains:
  interrupt_model    str   "msi" | "msix" | "intx" | "none"
  max_payload        int   Maximum Payload Size in bytes (128–4096)
  max_read_request   int   Max Read Request Size in bytes (128–4096)
  tx_fifo_depth      int   TX FIFO depth (entries, typically 8–256)
  rx_fifo_depth      int   RX FIFO depth (entries, typically 8–256)
  dma_burst_len      int   Typical DMA burst length in bytes
  completion_timeout str   PCIe completion timeout range (e.g. "50us-50ms")
  read_latency_us    int   Average memory-read completion latency (microseconds)
  write_latency_us   int   Average memory-write latency (microseconds)
  link_width         int   Physical link width (1, 4, 8, 16)
  link_speed         int   PCIe generation (1=Gen1 2.5GT/s, 2=Gen2 5GT/s,
                           3=Gen3 8GT/s, 4=Gen4 16GT/s).
                           NOTE: The Artix-7 target hardware is Gen1 only.
                           This field records the donor's native capability for
                           behavioral encoding; actual link negotiation is always
                           limited to Gen1.
  power_state        str   Operating power state "D0" | "D0uninitialized" | "D3hot"
  notes              str   Free-text annotation

Helper functions
----------------
get_profile(vid, did, class_code)
    Return the best-matching profile dict (specific > class > default).
merge_tlp_profile(base_caps, vid, did, class_code)
    Overlay a profile on top of a base capability dict (as used by the encoder).
"""

from __future__ import annotations
from typing import Dict, Optional

# ---------------------------------------------------------------------------
# Default profile — used when neither a specific nor a class profile exists
# ---------------------------------------------------------------------------
_DEFAULT_PROFILE: Dict = {
    "interrupt_model":  "msi",
    "max_payload":      128,
    "max_read_request": 4096,
    "tx_fifo_depth":    16,
    "rx_fifo_depth":    16,
    "dma_burst_len":    128,
    "completion_timeout": "50us-50ms",
    "read_latency_us":  149,
    "write_latency_us": 100,
    "link_width":       1,
    "link_speed":       1,
    "power_state":      "D0",
    "notes":            "Generic PCIe endpoint defaults",
}

# ---------------------------------------------------------------------------
# Class-level profiles  (keyed by 6-char hex class code, upper-case)
# ---------------------------------------------------------------------------
DEVICE_CLASS_PROFILES: Dict[str, Dict] = {

    # ── SATA AHCI (010601) ────────────────────────────────────────────────
    "010601": {
        "interrupt_model":  "msi",
        "max_payload":      128,
        "max_read_request": 4096,
        "tx_fifo_depth":    16,
        "rx_fifo_depth":    16,
        "dma_burst_len":    512,
        "completion_timeout": "50us-10ms",
        "read_latency_us":  155,
        "write_latency_us": 110,
        "link_width":       1,
        "link_speed":       2,
        "power_state":      "D0",
        "notes": "SATA AHCI: single-lane Gen2, moderate DMA bursts",
    },

    # ── NVMe (010802) ─────────────────────────────────────────────────────
    "010802": {
        "interrupt_model":  "msix",
        "max_payload":      256,
        "max_read_request": 4096,
        "tx_fifo_depth":    64,
        "rx_fifo_depth":    64,
        "dma_burst_len":    4096,
        "completion_timeout": "50us-50ms",
        "read_latency_us":  138,
        "write_latency_us": 92,
        "link_width":       4,
        "link_speed":       3,
        "power_state":      "D0",
        "notes": "NVMe: x4 Gen3, deep FIFOs, large DMA bursts, MSI-X",
    },

    # ── USB 3.x Host Controller (0c0330) ──────────────────────────────────
    "0C0330": {
        "interrupt_model":  "msi",
        "max_payload":      128,
        "max_read_request": 4096,
        "tx_fifo_depth":    16,
        "rx_fifo_depth":    16,
        "dma_burst_len":    128,
        "completion_timeout": "50us-10ms",
        "read_latency_us":  165,
        "write_latency_us": 120,
        "link_width":       1,
        "link_speed":       1,
        "power_state":      "D0",
        "notes": "USB 3.x xHCI: single-lane Gen1, MSI, low burst size",
    },

    # ── Network / Ethernet (020000) ───────────────────────────────────────
    "020000": {
        "interrupt_model":  "msix",
        "max_payload":      256,
        "max_read_request": 4096,
        "tx_fifo_depth":    256,
        "rx_fifo_depth":    256,
        "dma_burst_len":    1514,
        "completion_timeout": "50us-50ms",
        "read_latency_us":  145,
        "write_latency_us": 100,
        "link_width":       1,
        "link_speed":       2,
        "power_state":      "D0",
        "notes": "GbE NIC: x1 Gen2, MSI-X, large FIFO for burst traffic",
    },

    # ── Display / VGA (030000) ────────────────────────────────────────────
    "030000": {
        "interrupt_model":  "msi",
        "max_payload":      256,
        "max_read_request": 4096,
        "tx_fifo_depth":    32,
        "rx_fifo_depth":    32,
        "dma_burst_len":    256,
        "completion_timeout": "50us-50ms",
        "read_latency_us":  149,
        "write_latency_us": 100,
        "link_width":       4,
        "link_speed":       1,
        "power_state":      "D0",
        "notes": "Integrated graphics: x4 Gen1, moderate DMA, MSI",
    },

    # ── Serial Bus Controller / SMBus (0c0500) ────────────────────────────
    "0C0500": {
        "interrupt_model":  "intx",
        "max_payload":      128,
        "max_read_request": 4096,
        "tx_fifo_depth":    8,
        "rx_fifo_depth":    8,
        "dma_burst_len":    64,
        "completion_timeout": "50us-1ms",
        "read_latency_us":  180,
        "write_latency_us": 140,
        "link_width":       1,
        "link_speed":       1,
        "power_state":      "D0",
        "notes": "SMBus/I2C: simple, low throughput, may use INTx",
    },

    # ── Wireless (028000) ─────────────────────────────────────────────────
    "028000": {
        "interrupt_model":  "msix",
        "max_payload":      128,
        "max_read_request": 4096,
        "tx_fifo_depth":    64,
        "rx_fifo_depth":    64,
        "dma_burst_len":    1514,
        "completion_timeout": "50us-50ms",
        "read_latency_us":  150,
        "write_latency_us": 110,
        "link_width":       1,
        "link_speed":       2,
        "power_state":      "D0",
        "notes": "Wi-Fi PCIe: x1 Gen2, MSI-X, variable burst",
    },

    # ── Memory Controller (050000) ────────────────────────────────────────
    "050000": {
        "interrupt_model":  "none",
        "max_payload":      256,
        "max_read_request": 4096,
        "tx_fifo_depth":    32,
        "rx_fifo_depth":    32,
        "dma_burst_len":    4096,
        "completion_timeout": "50us-50ms",
        "read_latency_us":  135,
        "write_latency_us": 90,
        "link_width":       4,
        "link_speed":       3,
        "power_state":      "D0",
        "notes": "Memory / flash storage controller: x4 Gen3, high throughput",
    },

    # ── HD Audio Controller (040300) ──────────────────────────────────────
    "040300": {
        "interrupt_model":  "msi",
        "max_payload":      128,
        "max_read_request": 4096,
        "tx_fifo_depth":    8,
        "rx_fifo_depth":    8,
        "dma_burst_len":    128,
        "completion_timeout": "50us-10ms",
        "read_latency_us":  170,
        "write_latency_us": 130,
        "link_width":       1,
        "link_speed":       1,
        "power_state":      "D0",
        "notes": "HD Audio: x1 Gen1, MSI, low bandwidth, fixed buffer sizes",
    },

    # ── Legacy Audio Controller (040100) ──────────────────────────────────
    "040100": {
        "interrupt_model":  "intx",
        "max_payload":      128,
        "max_read_request": 4096,
        "tx_fifo_depth":    8,
        "rx_fifo_depth":    8,
        "dma_burst_len":    64,
        "completion_timeout": "50us-1ms",
        "read_latency_us":  175,
        "write_latency_us": 135,
        "link_width":       1,
        "link_speed":       1,
        "power_state":      "D0",
        "notes": "Legacy AC'97 audio: INTx, minimal DMA, Gen1 x1",
    },

    # ── USB 2.0 EHCI (0C0310) ────────────────────────────────────────────
    "0C0310": {
        "interrupt_model":  "intx",
        "max_payload":      128,
        "max_read_request": 4096,
        "tx_fifo_depth":    16,
        "rx_fifo_depth":    16,
        "dma_burst_len":    128,
        "completion_timeout": "50us-10ms",
        "read_latency_us":  165,
        "write_latency_us": 120,
        "link_width":       1,
        "link_speed":       1,
        "power_state":      "D0",
        "notes": "USB 2.0 EHCI: Gen1 x1, INTx, moderate DMA",
    },

    # ── SD Host Controller (080501) ───────────────────────────────────────
    "080501": {
        "interrupt_model":  "msi",
        "max_payload":      128,
        "max_read_request": 4096,
        "tx_fifo_depth":    8,
        "rx_fifo_depth":    8,
        "dma_burst_len":    512,
        "completion_timeout": "50us-10ms",
        "read_latency_us":  165,
        "write_latency_us": 120,
        "link_width":       1,
        "link_speed":       1,
        "power_state":      "D0",
        "notes": "SD Host Controller: Gen1 x1, low-bandwidth storage",
    },

    # ── Thunderbolt / USB4 Controller (088000) ────────────────────────────
    "088000": {
        "interrupt_model":  "msix",
        "max_payload":      256,
        "max_read_request": 4096,
        "tx_fifo_depth":    64,
        "rx_fifo_depth":    64,
        "dma_burst_len":    4096,
        "completion_timeout": "50us-50ms",
        "read_latency_us":  140,
        "write_latency_us": 95,
        "link_width":       4,
        "link_speed":       3,
        "power_state":      "D0",
        "notes": "Thunderbolt/USB4: x4 Gen3, MSI-X, PCIe tunneling bridge",
    },

    # ── PCI-to-PCI Bridge (060400) ────────────────────────────────────────
    "060400": {
        "interrupt_model":  "msix",
        "max_payload":      256,
        "max_read_request": 4096,
        "tx_fifo_depth":    32,
        "rx_fifo_depth":    32,
        "dma_burst_len":    256,
        "completion_timeout": "50us-50ms",
        "read_latency_us":  130,
        "write_latency_us": 85,
        "link_width":       4,
        "link_speed":       3,
        "power_state":      "D0",
        "notes": "PCIe Switch/Bridge: x4 Gen3, MSI-X, transparent forwarding",
    },

    # ── Crypto / Security Processor (101000) ──────────────────────────────
    "101000": {
        "interrupt_model":  "msix",
        "max_payload":      256,
        "max_read_request": 4096,
        "tx_fifo_depth":    32,
        "rx_fifo_depth":    32,
        "dma_burst_len":    4096,
        "completion_timeout": "50us-50ms",
        "read_latency_us":  142,
        "write_latency_us": 95,
        "link_width":       4,
        "link_speed":       3,
        "power_state":      "D0",
        "notes": "Encryption/Crypto accelerator: x4 Gen3, MSI-X, DMA-heavy",
    },

    # ── Processing Accelerator / GPGPU compute (120000) ───────────────────
    "120000": {
        "interrupt_model":  "msix",
        "max_payload":      256,
        "max_read_request": 4096,
        "tx_fifo_depth":    512,
        "rx_fifo_depth":    512,
        "dma_burst_len":    4096,
        "completion_timeout": "50us-100ms",
        "read_latency_us":  135,
        "write_latency_us": 90,
        "link_width":       16,
        "link_speed":       4,
        "power_state":      "D0",
        "notes": "Processing accelerator / GPGPU: x16 Gen4, MSI-X, high bandwidth",
    },
}

# ---------------------------------------------------------------------------
# Device-specific profiles  (keyed by "VID:DID" — 4-digit uppercase hex each)
# ---------------------------------------------------------------------------
DEVICE_SPECIFIC_PROFILES: Dict[str, Dict] = {

    # Intel UHD 630
    "8086:3E9B": {
        "interrupt_model":  "msi",
        "max_payload":      256,
        "max_read_request": 4096,
        "tx_fifo_depth":    32,
        "rx_fifo_depth":    32,
        "dma_burst_len":    256,
        "completion_timeout": "50us-50ms",
        "read_latency_us":  149,
        "write_latency_us": 100,
        "link_width":       4,
        "link_speed":       1,
        "power_state":      "D0",
        "notes": "Intel UHD 630 iGPU: x4 Gen1, MSI, no MSI-X",
    },

    # Intel I219-V GbE (common on motherboards)
    "8086:15B8": {
        "interrupt_model":  "msix",
        "max_payload":      256,
        "max_read_request": 4096,
        "tx_fifo_depth":    256,
        "rx_fifo_depth":    256,
        "dma_burst_len":    1514,
        "completion_timeout": "50us-50ms",
        "read_latency_us":  148,
        "write_latency_us": 100,
        "link_width":       1,
        "link_speed":       1,
        "power_state":      "D0",
        "notes": "Intel I219-V: x1 Gen1 MAC-PHY, MSI-X ring-based",
    },

    # Intel Wi-Fi 6E AX210
    "8086:2725": {
        "interrupt_model":  "msix",
        "max_payload":      128,
        "max_read_request": 4096,
        "tx_fifo_depth":    64,
        "rx_fifo_depth":    64,
        "dma_burst_len":    1514,
        "completion_timeout": "50us-50ms",
        "read_latency_us":  152,
        "write_latency_us": 108,
        "link_width":       1,
        "link_speed":       2,
        "power_state":      "D0",
        "notes": "Intel AX210 Wi-Fi 6E: x1 Gen2 PCIe, MSI-X",
    },

    # ASMedia USB 3.1
    "1B21:1242": {
        "interrupt_model":  "msi",
        "max_payload":      128,
        "max_read_request": 4096,
        "tx_fifo_depth":    16,
        "rx_fifo_depth":    16,
        "dma_burst_len":    128,
        "completion_timeout": "50us-10ms",
        "read_latency_us":  165,
        "write_latency_us": 120,
        "link_width":       1,
        "link_speed":       1,
        "power_state":      "D0",
        "notes": "ASMedia USB 3.1 xHCI: x1 Gen1, MSI",
    },

    # NVIDIA Quadro RTX 4000
    "10DE:1EB1": {
        "interrupt_model":  "msix",
        "max_payload":      256,
        "max_read_request": 4096,
        "tx_fifo_depth":    256,
        "rx_fifo_depth":    256,
        "dma_burst_len":    4096,
        "completion_timeout": "50us-50ms",
        "read_latency_us":  142,
        "write_latency_us": 95,
        "link_width":       16,
        "link_speed":       3,
        "power_state":      "D0",
        "notes": "NVIDIA Quadro RTX 4000: x16 Gen3, MSI-X, large bursts",
    },

    # Killer E3000 Ethernet
    "1969:E0C1": {
        "interrupt_model":  "msix",
        "max_payload":      256,
        "max_read_request": 4096,
        "tx_fifo_depth":    128,
        "rx_fifo_depth":    128,
        "dma_burst_len":    1514,
        "completion_timeout": "50us-50ms",
        "read_latency_us":  147,
        "write_latency_us": 100,
        "link_width":       1,
        "link_speed":       2,
        "power_state":      "D0",
        "notes": "Killer E3000 GbE: x1 Gen2, MSI-X, gaming-optimised",
    },

    # SK Hynix Gold P31 NVMe
    "1C5C:174A": {
        "interrupt_model":  "msix",
        "max_payload":      256,
        "max_read_request": 4096,
        "tx_fifo_depth":    64,
        "rx_fifo_depth":    64,
        "dma_burst_len":    4096,
        "completion_timeout": "50us-50ms",
        "read_latency_us":  140,
        "write_latency_us": 95,
        "link_width":       4,
        "link_speed":       3,
        "power_state":      "D0",
        "notes": "SK Hynix Gold P31: x4 Gen3 NVMe, MSI-X",
    },

    # Samsung 980 PRO NVMe
    "144D:A809": {
        "interrupt_model":  "msix",
        "max_payload":      256,
        "max_read_request": 4096,
        "tx_fifo_depth":    128,
        "rx_fifo_depth":    128,
        "dma_burst_len":    4096,
        "completion_timeout": "50us-50ms",
        "read_latency_us":  138,
        "write_latency_us": 92,
        "link_width":       4,
        "link_speed":       4,
        "power_state":      "D0",
        "notes": "Samsung 980 PRO: x4 Gen4, MSI-X, very low latency",
    },

    # Samsung 970 EVO Plus NVMe
    "144D:A808": {
        "interrupt_model":  "msix",
        "max_payload":      256,
        "max_read_request": 4096,
        "tx_fifo_depth":    64,
        "rx_fifo_depth":    64,
        "dma_burst_len":    4096,
        "completion_timeout": "50us-50ms",
        "read_latency_us":  140,
        "write_latency_us": 95,
        "link_width":       4,
        "link_speed":       3,
        "power_state":      "D0",
        "notes": "Samsung 970 EVO Plus: x4 Gen3 NVMe, MSI-X",
    },

    # Realtek RTL8111H Gigabit Ethernet
    "10EC:8168": {
        "interrupt_model":  "msi",
        "max_payload":      128,
        "max_read_request": 4096,
        "tx_fifo_depth":    16,
        "rx_fifo_depth":    16,
        "dma_burst_len":    1514,
        "completion_timeout": "50us-10ms",
        "read_latency_us":  160,
        "write_latency_us": 115,
        "link_width":       1,
        "link_speed":       1,
        "power_state":      "D0",
        "notes": "Realtek RTL8111H GbE: x1 Gen1, MSI, common on motherboards",
    },

    # Realtek RTL8125B 2.5GbE
    "10EC:8125": {
        "interrupt_model":  "msix",
        "max_payload":      256,
        "max_read_request": 4096,
        "tx_fifo_depth":    128,
        "rx_fifo_depth":    128,
        "dma_burst_len":    1514,
        "completion_timeout": "50us-50ms",
        "read_latency_us":  145,
        "write_latency_us": 100,
        "link_width":       1,
        "link_speed":       2,
        "power_state":      "D0",
        "notes": "Realtek RTL8125B 2.5GbE: x1 Gen2, MSI-X, gaming NICs",
    },

    # Broadcom BCM5720 Dual-Port GbE
    "14E4:165F": {
        "interrupt_model":  "msix",
        "max_payload":      256,
        "max_read_request": 4096,
        "tx_fifo_depth":    256,
        "rx_fifo_depth":    256,
        "dma_burst_len":    1514,
        "completion_timeout": "50us-50ms",
        "read_latency_us":  145,
        "write_latency_us": 100,
        "link_width":       1,
        "link_speed":       2,
        "power_state":      "D0",
        "notes": "Broadcom BCM5720 GbE: x1 Gen2, MSI-X, server/enterprise",
    },

    # Intel I225-V 2.5GbE (common on recent Intel motherboards)
    "8086:15F3": {
        "interrupt_model":  "msix",
        "max_payload":      256,
        "max_read_request": 4096,
        "tx_fifo_depth":    256,
        "rx_fifo_depth":    256,
        "dma_burst_len":    1514,
        "completion_timeout": "50us-50ms",
        "read_latency_us":  140,
        "write_latency_us": 95,
        "link_width":       1,
        "link_speed":       2,
        "power_state":      "D0",
        "notes": "Intel I225-V 2.5GbE: x1 Gen2, MSI-X, Dragon Range/Raptor Lake",
    },

    # Qualcomm Atheros QCA6174 Wi-Fi
    "168C:003E": {
        "interrupt_model":  "msix",
        "max_payload":      128,
        "max_read_request": 4096,
        "tx_fifo_depth":    32,
        "rx_fifo_depth":    32,
        "dma_burst_len":    1514,
        "completion_timeout": "50us-50ms",
        "read_latency_us":  155,
        "write_latency_us": 110,
        "link_width":       1,
        "link_speed":       1,
        "power_state":      "D0",
        "notes": "Qualcomm QCA6174 Wi-Fi 5: x1 Gen1, common in laptops",
    },

    # Intel Cannon Lake PCH SATA AHCI
    "8086:A352": {
        "interrupt_model":  "msi",
        "max_payload":      128,
        "max_read_request": 4096,
        "tx_fifo_depth":    16,
        "rx_fifo_depth":    16,
        "dma_burst_len":    512,
        "completion_timeout": "50us-10ms",
        "read_latency_us":  155,
        "write_latency_us": 110,
        "link_width":       1,
        "link_speed":       2,
        "power_state":      "D0",
        "notes": "Intel CNL PCH SATA: x1 Gen2, MSI, Z390/H370 chipsets",
    },

    # ── MSI-X NVMe SSDs ──────────────────────────────────────────────────

    # Western Digital WD Black SN850X NVMe
    "15B7:5030": {
        "interrupt_model":  "msix",
        "max_payload":      256,
        "max_read_request": 4096,
        "tx_fifo_depth":    128,
        "rx_fifo_depth":    128,
        "dma_burst_len":    4096,
        "completion_timeout": "50us-50ms",
        "read_latency_us":  136,
        "write_latency_us": 90,
        "link_width":       4,
        "link_speed":       4,
        "power_state":      "D0",
        "notes": "WD Black SN850X: x4 Gen4, MSI-X, 7300/6300 MB/s R/W",
    },

    # Western Digital WD Blue SN570 NVMe
    "15B7:5009": {
        "interrupt_model":  "msix",
        "max_payload":      128,
        "max_read_request": 4096,
        "tx_fifo_depth":    64,
        "rx_fifo_depth":    64,
        "dma_burst_len":    4096,
        "completion_timeout": "50us-50ms",
        "read_latency_us":  148,
        "write_latency_us": 100,
        "link_width":       4,
        "link_speed":       3,
        "power_state":      "D0",
        "notes": "WD Blue SN570: x4 Gen3, MSI-X, budget NVMe 3500 MB/s",
    },

    # Intel Optane 905P NVMe
    "8086:2700": {
        "interrupt_model":  "msix",
        "max_payload":      256,
        "max_read_request": 4096,
        "tx_fifo_depth":    128,
        "rx_fifo_depth":    128,
        "dma_burst_len":    4096,
        "completion_timeout": "50us-10ms",
        "read_latency_us":  130,
        "write_latency_us": 85,
        "link_width":       4,
        "link_speed":       3,
        "power_state":      "D0",
        "notes": "Intel Optane 905P: x4 Gen3, MSI-X, ultra-low latency 3D XPoint",
    },

    # Phison E18 (Corsair MP600 / Sabrent Rocket 4 Plus)
    "1987:5018": {
        "interrupt_model":  "msix",
        "max_payload":      256,
        "max_read_request": 4096,
        "tx_fifo_depth":    128,
        "rx_fifo_depth":    128,
        "dma_burst_len":    4096,
        "completion_timeout": "50us-50ms",
        "read_latency_us":  138,
        "write_latency_us": 92,
        "link_width":       4,
        "link_speed":       4,
        "power_state":      "D0",
        "notes": "Phison E18: x4 Gen4, MSI-X, Corsair MP600/Sabrent Rocket",
    },

    # Micron 2400 NVMe (OEM laptop SSD)
    "1344:5411": {
        "interrupt_model":  "msix",
        "max_payload":      256,
        "max_read_request": 4096,
        "tx_fifo_depth":    64,
        "rx_fifo_depth":    64,
        "dma_burst_len":    4096,
        "completion_timeout": "50us-50ms",
        "read_latency_us":  142,
        "write_latency_us": 95,
        "link_width":       4,
        "link_speed":       4,
        "power_state":      "D0",
        "notes": "Micron 2400: x4 Gen4, MSI-X, common laptop OEM SSD",
    },
}


# ---------------------------------------------------------------------------
# Public helpers
# ---------------------------------------------------------------------------

def _normalise_class(class_code: str) -> str:
    """Return upper-case 6-char hex class code, stripping 0x prefix."""
    return class_code.upper().lstrip("0X").zfill(6)[-6:]


def get_profile(
    vid: Optional[int] = None,
    did: Optional[int] = None,
    class_code: Optional[str] = None,
) -> Dict:
    """
    Return the best-matching TLP behavioral profile.

    Resolution order:
      1. Device-specific profile  (VID:DID match)
      2. Class-level profile      (3-byte class code match)
      3. Built-in defaults

    Parameters
    ----------
    vid : int, optional
        PCIe Vendor ID (16-bit integer).
    did : int, optional
        PCIe Device ID (16-bit integer).
    class_code : str, optional
        6-hex-char class code, e.g. ``"010601"`` or ``"0x010601"``.

    Returns
    -------
    dict
        Copy of the matched profile (safe to mutate).
    """
    # 1. Device-specific
    if vid is not None and did is not None:
        key = f"{vid:04X}:{did:04X}"
        if key in DEVICE_SPECIFIC_PROFILES:
            return dict(DEVICE_SPECIFIC_PROFILES[key])

    # 2. Class-level
    if class_code is not None:
        key = _normalise_class(class_code)
        if key in DEVICE_CLASS_PROFILES:
            return dict(DEVICE_CLASS_PROFILES[key])

    # 3. Default
    return dict(_DEFAULT_PROFILE)


def merge_tlp_profile(
    base_caps: Dict,
    vid: Optional[int] = None,
    did: Optional[int] = None,
    class_code: Optional[str] = None,
) -> Dict:
    """
    Overlay device-specific TLP behavioral fields onto *base_caps*.

    This is the main integration point for the TLP encoder.  Pass in the
    raw donor-profile ``tlp_analysis`` dict and get back an enriched copy
    with any missing or generic fields filled from the per-device table.

    Fields present in *base_caps* are **not** overwritten; the profile
    only fills gaps.

    Parameters
    ----------
    base_caps : dict
        Existing ``tlp_analysis``-style dict (may be empty ``{}``).
    vid, did, class_code
        Forwarded to :func:`get_profile`.

    Returns
    -------
    dict
        Merged profile dict.
    """
    profile = get_profile(vid=vid, did=did, class_code=class_code)
    merged = dict(profile)
    merged.update(base_caps)   # donor values win
    return merged


def list_specific_profiles() -> list:
    """Return a sorted list of all VID:DID keys with a specific profile."""
    return sorted(DEVICE_SPECIFIC_PROFILES.keys())


def list_class_profiles() -> list:
    """Return a sorted list of all class-code keys with a class profile."""
    return sorted(DEVICE_CLASS_PROFILES.keys())
