"""
Device catalog — real PCI Vendor/Device IDs for DMA firmware device spoofing.

Each entry carries the exact VID / DID / SubVID / SubDID / RevID from the
shipping silicon so the FPGA enumerates identically to the physical device on
the host PC.  Entries are grouped by category for the GUI category filter.

HARDWARE_PROFILES maps a profile name to DMA engine defaults (channels, ring
sizes, etc.).  Board-specific profiles (captindma75tv3, captindma100tv3,
enigma_x1) are included alongside device-matched profiles.
"""

DEVICE_CATALOG = [
    # ── SATA Controllers ──────────────────────────────────────────────────
    {
        "category": "SATA",
        "name":     "Marvell 88SE9215 PCIe SATA 6Gb/s",
        "vid":  0x1B4B, "did":  0x9215,
        "svid": 0x1B4B, "ssid": 0x9215, "rev": 0x11,
        "class_code": 0x010601,
        "profile": "marvell_9215",
        "gen": 2, "width": 1,
    },
    {
        "category": "SATA",
        "name":     "Marvell 88SE9172 PCIe SATA 6Gb/s",
        "vid":  0x1B4B, "did":  0x9172,
        "svid": 0x1B4B, "ssid": 0x9172, "rev": 0x11,
        "class_code": 0x010601,
        "profile": "marvell_9172",
        "gen": 2, "width": 1,
    },
    {
        "category": "SATA",
        "name":     "Marvell 88SE9230 PCIe SATA 6Gb/s (4-port)",
        "vid":  0x1B4B, "did":  0x9230,
        "svid": 0x1B4B, "ssid": 0x9230, "rev": 0x11,
        "class_code": 0x010601,
        "profile": "marvell_9230",
        "gen": 2, "width": 1,
    },
    {
        "category": "SATA",
        "name":     "ASMedia ASM1062 SATA 6Gb/s",
        "vid":  0x1B21, "did":  0x0612,
        "svid": 0x1B21, "ssid": 0x0612, "rev": 0x01,
        "class_code": 0x010601,
        "profile": "asm1062",
        "gen": 2, "width": 1,
    },
    {
        "category": "SATA",
        "name":     "ASMedia ASM1166 SATA 6Gb/s (6-port)",
        "vid":  0x1B21, "did":  0x1166,
        "svid": 0x1B21, "ssid": 0x1166, "rev": 0x00,
        "class_code": 0x010601,
        "profile": "asm1166",
        "gen": 2, "width": 1,
    },

    # ── NVMe / Storage ────────────────────────────────────────────────────
    {
        "category": "NVMe",
        "name":     "Samsung 970 EVO Plus NVMe (PM981a)",
        "vid":  0x144D, "did":  0xA808,
        "svid": 0x144D, "ssid": 0xA808, "rev": 0x00,
        "class_code": 0x010802,
        "profile": "samsung_pm981",
        "gen": 3, "width": 4,
    },
    {
        "category": "NVMe",
        "name":     "WD Black SN850X NVMe SSD",
        "vid":  0x15B7, "did":  0x5030,
        "svid": 0x15B7, "ssid": 0x5030, "rev": 0x01,
        "class_code": 0x010802,
        "profile": "wd_sn850x",
        "gen": 4, "width": 4,
    },
    {
        "category": "NVMe",
        "name":     "Intel 660p Series NVMe SSD",
        "vid":  0x8086, "did":  0xF1A8,
        "svid": 0x8086, "ssid": 0x390D, "rev": 0x03,
        "class_code": 0x010802,
        "profile": "intel_660p",
        "gen": 3, "width": 4,
    },

    # ── Network Adapters ──────────────────────────────────────────────────
    {
        "category": "Network",
        "name":     "Intel 82574L Gigabit Network Controller",
        "vid":  0x8086, "did":  0x10D3,
        "svid": 0x8086, "ssid": 0x10D4, "rev": 0x01,
        "class_code": 0x020000,
        "profile": "intel_82574",
        "gen": 1, "width": 1,
    },
    {
        "category": "Network",
        "name":     "Intel I350-AM2 Gigabit Network Adapter",
        "vid":  0x8086, "did":  0x1521,
        "svid": 0x8086, "ssid": 0x0001, "rev": 0x01,
        "class_code": 0x020000,
        "profile": "intel_i350",
        "gen": 1, "width": 1,
    },
    {
        "category": "Network",
        "name":     "Realtek RTL8111H Gigabit Ethernet",
        "vid":  0x10EC, "did":  0x8168,
        "svid": 0x10EC, "ssid": 0x0123, "rev": 0x15,
        "class_code": 0x020000,
        "profile": "rtl8111h",
        "gen": 1, "width": 1,
    },
    {
        "category": "Network",
        "name":     "Realtek RTL8125B 2.5GbE Controller",
        "vid":  0x10EC, "did":  0x8125,
        "svid": 0x10EC, "ssid": 0x0123, "rev": 0x05,
        "class_code": 0x020000,
        "profile": "rtl8125b",
        "gen": 2, "width": 1,
    },

    # ── Audio Controllers ─────────────────────────────────────────────────
    {
        "category": "Audio",
        "name":     "Realtek ALC1220 HD Audio (ASUS)",
        "vid":  0x10EC, "did":  0x1220,
        "svid": 0x1043, "ssid": 0x8694, "rev": 0x01,
        "class_code": 0x040300,
        "profile": "alc1220_asus",
        "gen": 1, "width": 1,
    },
    {
        "category": "Audio",
        "name":     "Intel 8 Series/C220 HD Audio Controller",
        "vid":  0x8086, "did":  0x8CA0,
        "svid": 0x1043, "ssid": 0x8576, "rev": 0x00,
        "class_code": 0x040300,
        "profile": "intel_hda_8series",
        "gen": 1, "width": 1,
    },
    {
        "category": "Audio",
        "name":     "Creative Sound Blaster Audigy 2",
        "vid":  0x1102, "did":  0x0004,
        "svid": 0x1102, "ssid": 0x2002, "rev": 0x04,
        "class_code": 0x040100,
        "profile": "audigy2",
        "gen": 1, "width": 1,
    },

    # ── USB Controllers ───────────────────────────────────────────────────
    {
        "category": "USB",
        "name":     "Intel USB 3.0 xHCI (7 Series / Panther Point)",
        "vid":  0x8086, "did":  0x1E31,
        "svid": 0x8086, "ssid": 0x7270, "rev": 0x04,
        "class_code": 0x0C0330,
        "profile": "intel_xhci_7series",
        "gen": 2, "width": 1,
    },
    {
        "category": "USB",
        "name":     "ASMedia ASM1042 USB 3.0 Host Controller",
        "vid":  0x1B21, "did":  0x1042,
        "svid": 0x1B21, "ssid": 0x1042, "rev": 0x00,
        "class_code": 0x0C0330,
        "profile": "asm1042",
        "gen": 1, "width": 1,
    },
    {
        "category": "USB",
        "name":     "Renesas uPD720201 USB 3.0 Host Controller",
        "vid":  0x1033, "did":  0x0194,
        "svid": 0x1033, "ssid": 0x0194, "rev": 0x03,
        "class_code": 0x0C0330,
        "profile": "renesas_720201",
        "gen": 1, "width": 1,
    },

    # ── Multimedia / Capture ──────────────────────────────────────────────
    {
        "category": "Multimedia",
        "name":     "Blackmagic Intensity Pro 4K",
        "vid":  0x1F4D, "did":  0x0103,
        "svid": 0x1F4D, "ssid": 0x0103, "rev": 0x01,
        "class_code": 0x048000,
        "profile": "bmd_intensity",
        "gen": 2, "width": 4,
    },
    {
        "category": "Multimedia",
        "name":     "AVerMedia Live Gamer Portable (BU110)",
        "vid":  0x1461, "did":  0xA332,
        "svid": 0x1461, "ssid": 0xA332, "rev": 0x00,
        "class_code": 0x048000,
        "profile": "avermedia_lgp",
        "gen": 2, "width": 1,
    },
]

# ---------------------------------------------------------------------------
# Hardware profiles — DMA engine defaults.
#
# Board-specific profiles at the top of the list.  captindma75tv3 /
# captindma100tv3 are the standard PCILeech-FPGA profiles and give the
# highest DMA throughput for the Artix-7 75T / 100T boards.
# Use one of those unless you have a specific reason to match a device driver.
# ---------------------------------------------------------------------------
HARDWARE_PROFILES = {
    # PCILeech FPGA board profiles
    "captindma75tv3":      {"dma_channels": 4, "ring_size": 512,  "desc_size": 64},
    "captindma100tv3":     {"dma_channels": 4, "ring_size": 512,  "desc_size": 64},
    "enigma_x1":           {"dma_channels": 2, "ring_size": 256,  "desc_size": 64},
    # Device-matched profiles
    "marvell_9215":        {"dma_channels": 2, "ring_size": 256,  "desc_size": 64},
    "marvell_9172":        {"dma_channels": 2, "ring_size": 256,  "desc_size": 64},
    "marvell_9230":        {"dma_channels": 2, "ring_size": 256,  "desc_size": 64},
    "asm1062":             {"dma_channels": 1, "ring_size": 128,  "desc_size": 64},
    "asm1166":             {"dma_channels": 1, "ring_size": 128,  "desc_size": 64},
    "samsung_pm981":       {"dma_channels": 4, "ring_size": 1024, "desc_size": 64},
    "wd_sn850x":           {"dma_channels": 4, "ring_size": 1024, "desc_size": 64},
    "intel_660p":          {"dma_channels": 2, "ring_size": 512,  "desc_size": 64},
    "intel_82574":         {"dma_channels": 2, "ring_size": 256,  "desc_size": 64},
    "intel_i350":          {"dma_channels": 2, "ring_size": 256,  "desc_size": 64},
    "rtl8111h":            {"dma_channels": 1, "ring_size": 256,  "desc_size": 64},
    "rtl8125b":            {"dma_channels": 2, "ring_size": 512,  "desc_size": 64},
    "alc1220_asus":        {"dma_channels": 1, "ring_size": 128,  "desc_size": 64},
    "intel_hda_8series":   {"dma_channels": 1, "ring_size": 128,  "desc_size": 64},
    "audigy2":             {"dma_channels": 1, "ring_size": 128,  "desc_size": 32},
    "intel_xhci_7series":  {"dma_channels": 2, "ring_size": 256,  "desc_size": 64},
    "asm1042":             {"dma_channels": 1, "ring_size": 128,  "desc_size": 64},
    "renesas_720201":      {"dma_channels": 1, "ring_size": 128,  "desc_size": 64},
    "bmd_intensity":       {"dma_channels": 4, "ring_size": 512,  "desc_size": 64},
    "avermedia_lgp":       {"dma_channels": 2, "ring_size": 256,  "desc_size": 64},
}

# All available filter categories in display order
CATEGORIES = ["All"] + sorted({d["category"] for d in DEVICE_CATALOG})


def expand_device_class(class_code: int) -> list:
    """Return catalog devices matching the given PCI class code.

    Tries an exact match first.  If nothing matches, falls back to the
    top-level class byte (bits [23:16]) so that related sub-classes are
    still returned (e.g. 0x0C0010 FireWire matches 0x0C0330 USB 3.x).
    """
    exact = [d for d in DEVICE_CATALOG if d.get("class_code") == class_code]
    if exact:
        return exact
    top = class_code >> 16
    return [d for d in DEVICE_CATALOG if (d.get("class_code", 0) >> 16) == top]

def device_config_status_report(devices: list) -> str:
    """Generate a plain-text Device Configuration Status Report.

    Parameters
    ----------
    devices : list[dict]
        Device dicts — accepts both catalog-style keys (``vid``/``did``)
        and long-form keys (``vendor_id``/``device_id``).

    Returns
    -------
    str
        Multi-line report text.
    """
    lines = ["Device Configuration Status Report", "=" * 50, ""]
    for d in devices:
        vid = d.get("vid", d.get("vendor_id", 0))
        did = d.get("did", d.get("device_id", 0))
        name = d.get("name", f"Device 0x{vid:04X}:0x{did:04X}")
        gen = d.get("gen", d.get("link_speed", 1))
        width = d.get("width", d.get("link_width", 1))
        class_code = d.get("class_code", 0)

        lines.append(f"--- {name} ---")

        # PCI Bus Information
        if any(k in d for k in ("bus", "device", "function")):
            lines.append("PCI Bus Information:")
            lines.append(f"  Bus Number:      {d.get('bus', 0)}")
            lines.append(f"  Device Number:   {d.get('device', 0)}")
            lines.append(f"  Function Number: {d.get('function', 0)}")

        # Link Information
        lines.append("Link Information:")
        lines.append(f"  Link Speed: Gen{gen}")
        lines.append(f"  Link Width: x{width}")

        # KDP Status
        try:
            from iommu_bypass import kdp_tier_for_class
            tier = kdp_tier_for_class(class_code)
        except Exception:
            tier = 4
        bypass = "Yes" if tier <= 2 else "No"
        lines.append("KDP Status:")
        lines.append(f"  Tier:   {tier}")
        lines.append(f"  Bypass: {bypass}")
        lines.append("")

    return "\n".join(lines)
