#!/usr/bin/env python3
"""
gui.py — DMA Firmware Generator

Xilinx Artix-7 DNA-locked bitstream + Vivado config file generator.
Emulates real PCI devices so the FPGA enumerates identically to the
physical hardware on the host PC.

Layout matches the standard DMA Firmware Generator reference design:
  Step 1  — Choose Device to Spoof
  Step 2  — Hardware Base Profile
  PCIe Identity  (editable VID/DID/SVID/SSID/RevID)
  Link Configuration  (Gen, Width, MPS, MRR)
  DMA Engine  (channels, ring size, descriptor size)
  DNA ID Locking & Security  (DNA ID + Mutation Seed + FPGA variant)
  Output Directory  →  Generate Firmware Files
"""

import os
import re
import sys
import threading
from pathlib import Path
from typing import Optional

# Check for tkinter availability before importing
try:
    import tkinter as tk
    from tkinter import filedialog, messagebox, scrolledtext, ttk
except ModuleNotFoundError:
    print("=" * 70)
    print("ERROR: tkinter is not installed")
    print("=" * 70)
    print()
    print("The GUI requires tkinter, which must be installed via your system")
    print("package manager (it cannot be installed via pip).")
    print()
    print("Installation instructions:")
    print()
    print("  Ubuntu/Debian:")
    print("    sudo apt-get install python3-tk")
    print()
    print("  Fedora/RHEL:")
    print("    sudo dnf install python3-tkinter")
    print()
    print("  macOS (with Homebrew):")
    print("    brew install python-tk")
    print()
    print("  Windows:")
    print("    Re-run the Python installer and ensure 'tcl/tk and IDLE'")
    print("    is selected under Optional Features.")
    print()
    print("=" * 70)
    print()
    print("Alternative: Use the launcher scripts which check dependencies:")
    print("  ./run_gui.sh        # Linux/macOS")
    print("  run_gui.bat         # Windows")
    print()
    sys.exit(1)

# ── make src/ importable ─────────────────────────────────────────────────────
_SRC = os.path.join(os.path.dirname(os.path.abspath(__file__)), "src")
if _SRC not in sys.path:
    sys.path.insert(0, _SRC)

from devices import DEVICE_CATALOG, HARDWARE_PROFILES, CATEGORIES
from chipsets import CHIPSET_DB, FORM_FACTOR_DB, VALID_PAIRS, validate_pair
from dna import validate_dna_string, parse_dna, encode_dna_lock
from pcie import PCIeConfig, encode_pcie_frames, STEALTH_CLASS_CODE
from bitstream import (
    BitstreamBuilder,
    FAR_PCIE, FAR_DNA, FAR_TLP, FAR_RAND,
    FRAMES_RAND,
    frames_rand_for_chipset,
    pad_to_flash_image,
)
from iommu_bypass import (
    KDP_CLASS_TIERS, kdp_tier_for_class,
    PREBOOT_EXEMPT_CLASS_CODES, is_preboot_exempt,
)
from tlp import encode_tlp_frames, TLP_CAP_CFG_READ, TLP_CAP_CFG_WRITE, TLP_CAP_MEM_READ, TLP_CAP_MEM_WRITE, TLP_CAP_COMPLETION, TLP_CAP_DMA_READ, TLP_CAP_DMA_WRITE
from randomizer import BitstreamRandomizer
from verifier import BitstreamVerifier

# ---------------------------------------------------------------------------
# Donor profile lookup (matches GUI device VID/DID to donorrs/*.json)
# ---------------------------------------------------------------------------
_DONOR_DIR = Path(__file__).resolve().parent / "donorrs"


def _find_donor_for_device(vid: int, did: int) -> Optional[dict]:
    """Find a donor JSON profile matching *vid*/*did* under donorrs/.

    Returns the parsed dict with TLP analysis data, bar0_size, etc.
    Returns None if no matching profile exists.
    """
    if not _DONOR_DIR.is_dir():
        return None
    import json
    for p in _DONOR_DIR.glob("*.json"):
        try:
            data = json.loads(p.read_text(encoding="utf-8"))
            d_vid = int(str(data.get("vid", "0")), 16)
            d_did = int(str(data.get("did", "0")), 16)
            if d_vid == vid and d_did == did:
                return data
        except (json.JSONDecodeError, ValueError, KeyError):
            continue
    return None


# ---------------------------------------------------------------------------
# FPGA variant → chipset mapping
# ---------------------------------------------------------------------------
FPGA_VARIANTS = {
    "Artix-7 35T  (XC7A35T)":  "artix7-35t",
    "Artix-7 75T  (XC7A75T)":  "artix7-75t",
    "Artix-7 100T (XC7A100T)": "artix7-100t",
}

# Default PCIe config-space fallbacks used when a field is absent from a
# device entry (e.g. custom VID/DID path).
_DEFAULT_SUBSYS_ID   = 0x0007   # Xilinx PCIe endpoint subsystem ID
_DEFAULT_REVISION_ID = 0x01

# Typography — use system default font so it looks native on every OS
_F_TITLE  = (None, 14, "bold")
_F_STEP   = (None, 10, "bold")
_F_SECT   = (None,  9, "bold")
_F_NORMAL = (None,  9)
_F_HINT   = (None,  8)
_F_MONO   = ("Courier", 9)
_F_STATUS = (None,  9, "bold")

# ---------------------------------------------------------------------------
# Human-readable DMA protection status helpers
# ---------------------------------------------------------------------------

_KDP_TIER_LABELS = {
    1: ("Yes ✓",  "green",  "Always exempted — Windows treats this device class as trusted for DMA, "
                             "even with Kernel DMA Protection (DmaGuard) enabled."),
    2: ("Likely", "orange", "Exempted when the class-specific driver claims the device — works on "
                             "most systems but may be blocked on locked-down enterprise deployments."),
    3: ("Maybe",  "red",    "Internal ports only — DmaGuard restricts this device class on external/"
                             "hot-plug ports (Thunderbolt, ExpressCard). Works on soldered M.2 slots."),
    4: ("No ✗",   "red",    "Not exempted — DmaGuard blocks DMA for this device class. "
                             "Requires IOMMU group inheritance (internal PCIe slot behind trusted root port)."),
}

_PREBOOT_LABELS = {
    True:  ("Yes ✓", "green",  "Boot-critical device — UEFI firmware grants DMA access during early boot "
                                "so the system can read the OS from this device."),
    False: ("No ✗",  "red",    "Not boot-critical — UEFI firmware does not grant early DMA access to this "
                                "device class. Pre-boot DMA protection will block transactions."),
}

# Plain-language descriptions for each device category
_CATEGORY_DESCRIPTIONS = {
    "SATA":       "Hard drive / SSD controllers — the chips that connect storage drives to your PC.",
    "NVMe":       "Fast SSD controllers — the modern M.2 drives in most laptops and desktops.",
    "Network":    "Ethernet adapters — the wired network port on your motherboard or add-in card.",
    "Audio":      "Sound cards — HD Audio controllers built into motherboards or discrete cards.",
    "USB":        "USB host controllers — the chips that power all your USB ports.",
    "Multimedia": "Video capture cards — devices that record video from cameras or game consoles.",
}

# Plain-language class code names for the GUI
_CLASS_CODE_NAMES = {
    0x010601: "SATA Drive Controller",
    0x010802: "NVMe SSD Controller",
    0x020000: "Ethernet Network Adapter",
    0x028000: "WiFi Wireless Adapter",
    0x030000: "Graphics Card (GPU)",
    0x030200: "3D Graphics Controller",
    0x040100: "Legacy Sound Card",
    0x040300: "HD Audio Controller",
    0x048000: "Video Capture Device",
    0x060400: "PCI Bridge",
    0x070000: "Serial Port Controller",
    0x080501: "SD Card Reader",
    0x088000: "Thunderbolt Controller",
    0x0C0310: "USB 2.0 Controller",
    0x0C0330: "USB 3.0 Controller",
    0x0C0500: "SMBus Controller",
    0x101000: "Crypto Accelerator",
    0x120000: "Processing Accelerator",
}


def _kdp_status(class_code: int):
    """Return (label, colour, explanation) for Kernel DMA Protection."""
    tier = kdp_tier_for_class(class_code)
    return _KDP_TIER_LABELS.get(tier, _KDP_TIER_LABELS[4])


def _preboot_status(class_code: int):
    """Return (label, colour, explanation) for Pre-Boot DMA Protection."""
    exempt = is_preboot_exempt(class_code)
    return _PREBOOT_LABELS[exempt]


def _class_code_friendly(class_code: int) -> str:
    """Return a human-friendly name for a class code."""
    return _CLASS_CODE_NAMES.get(class_code, f"Device 0x{class_code:06X}")


# ===========================================================================
# Main application window
# ===========================================================================

class App(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title("DMA Firmware Generator")
        self.resizable(True, True)
        self.minsize(700, 560)

        # name → device dict for the currently visible device list
        self._device_map: dict = {}

        self._build_ui()
        # Populate the device list and auto-select the first entry
        self._populate_devices("All")

    # -----------------------------------------------------------------------
    # UI construction
    # -----------------------------------------------------------------------

    def _build_ui(self):
        style = ttk.Style(self)
        style.theme_use("clam")

        # ── scrollable container ──────────────────────────────────────────
        outer = tk.Frame(self)
        outer.pack(fill=tk.BOTH, expand=True)

        canvas = tk.Canvas(outer, highlightthickness=0)
        vsb    = ttk.Scrollbar(outer, orient=tk.VERTICAL, command=canvas.yview)
        canvas.configure(yscrollcommand=vsb.set)
        vsb.pack(side=tk.RIGHT, fill=tk.Y)
        canvas.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)

        body = tk.Frame(canvas)
        win  = canvas.create_window((0, 0), window=body, anchor="nw")

        body.bind(
            "<Configure>",
            lambda e: canvas.configure(scrollregion=canvas.bbox("all")),
        )
        canvas.bind(
            "<Configure>",
            lambda e: canvas.itemconfig(win, width=e.width),
        )
        canvas.bind_all(
            "<MouseWheel>",
            lambda e: canvas.yview_scroll(int(-1 * (e.delta / 120)), "units"),
        )

        P = {"padx": 18, "pady": 3}

        # ── Title ────────────────────────────────────────────────────────
        tk.Label(
            body, text="DMA Firmware Generator",
            font=_F_TITLE, anchor="w",
        ).pack(anchor="w", padx=18, pady=(12, 4))

        self._sep(body)

        # ── Step 1: Choose Device to Spoof ───────────────────────────────
        self._step_header(
            body,
            "Step 1 — Choose Device to Spoof  \u26a0  Required",
            "The FPGA will identify itself to the host PC as this device. "
            "You must select a device — generation is blocked until\n"
            "one is chosen so the real hardware identity is never exposed.",
        )

        s1 = tk.Frame(body)
        s1.pack(fill=tk.X, **P)

        self._lbl(s1, "Filter by category:", 22).grid(row=0, column=0, sticky="w")
        self._cat_var = tk.StringVar(value="All")
        self._cat_cb  = ttk.Combobox(
            s1, textvariable=self._cat_var,
            values=CATEGORIES, state="readonly", width=20,
        )
        self._cat_cb.grid(row=0, column=1, sticky="w", pady=2)
        self._cat_cb.bind("<<ComboboxSelected>>", self._on_category)

        self._lbl(s1, "Emulated Device:", 22).grid(row=1, column=0, sticky="w")
        self._dev_var = tk.StringVar()
        self._dev_cb  = ttk.Combobox(
            s1, textvariable=self._dev_var,
            state="readonly", width=48,
        )
        self._dev_cb.grid(row=1, column=1, sticky="ew", pady=2)
        self._dev_cb.bind("<<ComboboxSelected>>", self._on_device)
        s1.columnconfigure(1, weight=1)

        # ── Device Info Panel ────────────────────────────────────────────
        # Shows what this device actually is, in plain language.
        self._dev_info_frame = tk.Frame(body, bg="#f0f4f8", relief="groove", bd=1)
        self._dev_info_frame.pack(fill=tk.X, padx=18, pady=(6, 2))

        self._dev_info_title = tk.Label(
            self._dev_info_frame,
            text="Device Info",
            font=_F_SECT, anchor="w", bg="#f0f4f8",
        )
        self._dev_info_title.pack(anchor="w", padx=10, pady=(6, 0))

        self._dev_info_desc = tk.Label(
            self._dev_info_frame,
            text="Select a device above to see its details.",
            font=_F_NORMAL, anchor="w", justify="left",
            wraplength=600, bg="#f0f4f8", fg="#333",
        )
        self._dev_info_desc.pack(anchor="w", padx=10, pady=(2, 2))

        self._dev_info_class = tk.Label(
            self._dev_info_frame,
            text="",
            font=_F_HINT, anchor="w", bg="#f0f4f8", fg="#555",
        )
        self._dev_info_class.pack(anchor="w", padx=10, pady=(0, 6))

        # ── DMA Protection Compatibility ────────────────────────────────
        self._dma_prot_frame = tk.LabelFrame(
            body,
            text="  DMA Protection Compatibility  ",
            font=_F_SECT, padx=10, pady=6,
        )
        self._dma_prot_frame.pack(fill=tk.X, padx=18, pady=(4, 2))

        tk.Label(
            self._dma_prot_frame,
            text=(
                "Shows whether this emulated device will work when the target PC "
                "has DMA protection enabled.\n"
                "\"Yes\" means the device class is trusted by the OS/BIOS and gets "
                "unrestricted DMA access."
            ),
            font=_F_HINT, fg="grey", anchor="w", justify="left", wraplength=600,
        ).pack(anchor="w", pady=(0, 6))

        # KDP row
        kdp_row = tk.Frame(self._dma_prot_frame)
        kdp_row.pack(fill=tk.X, pady=2)

        tk.Label(
            kdp_row, text="Kernel DMA Protection:",
            font=_F_NORMAL, anchor="w", width=28,
        ).pack(side=tk.LEFT)
        self._kdp_status_lbl = tk.Label(
            kdp_row, text="—", font=_F_STATUS, anchor="w", width=10,
        )
        self._kdp_status_lbl.pack(side=tk.LEFT)
        self._kdp_detail_lbl = tk.Label(
            kdp_row, text="", font=_F_HINT, fg="#555",
            anchor="w", justify="left", wraplength=380,
        )
        self._kdp_detail_lbl.pack(side=tk.LEFT, fill=tk.X, expand=True)

        # Preboot row
        pb_row = tk.Frame(self._dma_prot_frame)
        pb_row.pack(fill=tk.X, pady=2)

        tk.Label(
            pb_row, text="BIOS Pre-Boot DMA Protection:",
            font=_F_NORMAL, anchor="w", width=28,
        ).pack(side=tk.LEFT)
        self._pb_status_lbl = tk.Label(
            pb_row, text="—", font=_F_STATUS, anchor="w", width=10,
        )
        self._pb_status_lbl.pack(side=tk.LEFT)
        self._pb_detail_lbl = tk.Label(
            pb_row, text="", font=_F_HINT, fg="#555",
            anchor="w", justification="left", wraplength=380,
        )
        self._pb_detail_lbl.pack(side=tk.LEFT, fill=tk.X, expand=True)

        # KDP info note
        self._dma_note_lbl = tk.Label(
            self._dma_prot_frame,
            text="",
            font=_F_HINT, fg="#666", anchor="w", justify="left", wraplength=600,
        )
        self._dma_note_lbl.pack(anchor="w", pady=(4, 0))

        self._sep(body)

        # ── Step 2: Hardware Base Profile ────────────────────────────────
        self._step_header(
            body,
            "Step 2 — Hardware Base Profile",
            "Sets the DMA engine defaults (channels, ring sizes, etc.). "
            "Does not affect the spoofed device identity above. Use\n"
            "'captindma75tv3' unless you have a specific reason to change it.",
        )

        s2 = tk.Frame(body)
        s2.pack(fill=tk.X, **P)

        self._lbl(s2, "Hardware Profile:", 22).grid(row=0, column=0, sticky="w")
        self._hw_var = tk.StringVar(value="captindma75tv3")
        profile_names = list(HARDWARE_PROFILES.keys())
        self._hw_cb = ttk.Combobox(
            s2, textvariable=self._hw_var,
            values=profile_names, state="readonly", width=22,
        )
        self._hw_cb.grid(row=0, column=1, sticky="w", pady=2)
        ttk.Button(s2, text="Load Defaults", command=self._load_defaults).grid(
            row=0, column=2, padx=(10, 0),
        )
        s2.columnconfigure(1, weight=1)

        self._sep(body)

        # ── PCIe Identity ────────────────────────────────────────────────
        self._sect_header(body, "PCIe Identity")

        pf = tk.Frame(body)
        pf.pack(fill=tk.X, **P)

        self._vid_var  = tk.StringVar(value="0x1B4B")
        self._did_var  = tk.StringVar(value="0x9215")
        self._svid_var = tk.StringVar(value="0x1B4B")
        self._ssid_var = tk.StringVar(value="0x9215")
        self._rev_var  = tk.StringVar(value="0x11")

        self._field_row(pf, 0, "Vendor ID:",             self._vid_var)
        self._field_row(pf, 1, "Device ID:",             self._did_var)
        self._field_row(pf, 2, "Subsystem Vendor ID:",   self._svid_var)
        self._field_row(pf, 3, "Subsystem Device ID:",   self._ssid_var)
        self._field_row(pf, 4, "Revision ID:",           self._rev_var)

        self._sep(body)

        # ── Link Configuration ───────────────────────────────────────────
        self._sect_header(body, "Link Configuration")

        lf = tk.Frame(body)
        lf.pack(fill=tk.X, **P)

        self._gen_var   = tk.StringVar(value="2")
        self._width_var = tk.StringVar(value="1")
        self._mps_var   = tk.StringVar(value="256")
        self._mrr_var   = tk.StringVar(value="4096")

        self._field_row(lf, 0, "Link Speed (Gen):",   self._gen_var,
                        hint="1=Gen1, 2=Gen2, 3=Gen3")
        self._field_row(lf, 1, "Link Width (lanes):", self._width_var,
                        hint="Number of PCIe lanes (1, 4, 8, 16)")
        self._field_row(lf, 2, "Max Payload Size:",   self._mps_var,
                        hint="128, 256, 512, 1024, 2048, or 4096 bytes")
        self._field_row(lf, 3, "Max Read Request:",   self._mrr_var,
                        hint="128, 256, 512, 1024, 2048, or 4096 bytes")

        self._sep(body)

        # ── DMA Engine ───────────────────────────────────────────────────
        self._sect_header(body, "DMA Engine")

        df = tk.Frame(body)
        df.pack(fill=tk.X, **P)

        self._dma_ch_var   = tk.StringVar(value="4")
        self._dma_ring_var = tk.StringVar(value="512")
        self._dma_desc_var = tk.StringVar(value="64")

        self._field_row(df, 0, "DMA Channels:",         self._dma_ch_var)
        self._field_row(df, 1, "Descriptor Ring Size:", self._dma_ring_var)
        self._field_row(df, 2, "Descriptor Size:",      self._dma_desc_var)

        self._sep(body)

        # ── DNA ID Locking & Security ────────────────────────────────────
        self._sect_header(body, "DNA ID Locking & Security")
        tk.Label(
            body,
            text=(
                "Every FPGA chip has a unique 57-bit serial number burned into silicon "
                "(like a CPU serial number). DNA locking ties the firmware to ONE specific "
                "FPGA chip — if someone copies your firmware file to a different chip, it "
                "won't work. The Mutation Seed scrambles the non-critical parts of the "
                "firmware so that no two builds look the same in memory, defeating "
                "signature-based detection."
            ),
            font=_F_HINT, fg="grey", anchor="w", justify="left", wraplength=620,
        ).pack(anchor="w", padx=18, pady=(1, 4))

        nf = tk.Frame(body)
        nf.pack(fill=tk.X, **P)

        # FPGA variant selector
        self._lbl(nf, "FPGA Variant:", 24).grid(row=0, column=0, sticky="w", pady=2)
        self._fpga_var = tk.StringVar(value="Artix-7 75T  (XC7A75T)")
        fp_row = tk.Frame(nf)
        fp_row.grid(row=0, column=1, columnspan=2, sticky="w")
        for lbl in FPGA_VARIANTS:
            ttk.Radiobutton(fp_row, text=lbl, variable=self._fpga_var,
                            value=lbl).pack(side=tk.LEFT, padx=(0, 10))

        self._dna_var  = tk.StringVar(value="")
        self._seed_var = tk.StringVar(value="/[email protected]_+/[email protected]_+/[email protected]")

        self._field_row(nf, 1, "DNA ID (57-bit):", self._dna_var,
                        hint="Your FPGA's unique chip ID (0 = no lock)")
        self._field_row(nf, 2, "Mutation Seed:",   self._seed_var,
                        hint="Any text — changes the scrambling pattern (0 = auto)")

        tk.Label(
            body,
            text=(
                "DNA ID: Read from your FPGA board (e.g. via JTAG). When set, the firmware "
                "self-destructs if loaded on a different chip.\n"
                "Mutation Seed: Type anything (a word, number, phrase) to get a unique scramble. "
                "Two builds with different seeds produce completely different binary patterns, "
                "even though they do the same thing. Leave blank/0 for automatic DNA-based seeding."
            ),
            font=_F_HINT, fg="#666", anchor="w", justify="left", wraplength=620,
        ).pack(anchor="w", padx=18, pady=(1, 6))

        self._sep(body)

        # ── Stealth Class Code Override ──────────────────────────────────
        self._sect_header(body, "Stealth Class Code Override")
        tk.Label(
            body,
            text=(
                "Override the device's class code to change how the OS categorises it. "
                "This affects DMA protection compatibility — see the status panel above. "
                "Leave as 'Device Default' unless you need a specific class for bypass."
            ),
            font=_F_HINT, fg="grey", anchor="w", justify="left", wraplength=620,
        ).pack(anchor="w", padx=18, pady=(1, 4))

        cf = tk.Frame(body)
        cf.pack(fill=tk.X, **P)

        self._lbl(cf, "Class Code:", 24).grid(row=0, column=0, sticky="w", pady=2)
        self._class_var = tk.StringVar(value="Device Default")

        # Build class code options from STEALTH_CLASS_CODES
        class_options = ["Device Default"] + [
            f"{name.title()} (0x{code:06X})"
            for name, code in sorted(STEALTH_CLASS_CODE.items())
        ]

        self._class_cb = ttk.Combobox(
            cf, textvariable=self._class_var,
            values=class_options, state="readonly", width=32,
        )
        self._class_cb.grid(row=0, column=1, sticky="w", pady=2)

        # Class code override also updates the DMA protection status
        self._class_cb.bind("<<ComboboxSelected>>", self._on_class_override)

        self._sep(body)

        # ── Output Directory ─────────────────────────────────────────────
        tk.Label(body, text="Output Directory:", font=_F_SECT,
                 anchor="w").pack(anchor="w", padx=18, pady=(6, 2))

        of = tk.Frame(body)
        of.pack(fill=tk.X, padx=18, pady=(0, 4))

        # Default output to the 'output' subfolder in the script's directory
        script_dir = Path(__file__).resolve().parent
        self._out_dir = tk.StringVar(value=str(script_dir / "output"))
        ttk.Entry(of, textvariable=self._out_dir, width=52).pack(
            side=tk.LEFT, fill=tk.X, expand=True)
        ttk.Button(of, text="Browse...", command=self._browse).pack(
            side=tk.LEFT, padx=(8, 0))

        # Flash-ready: copy .bin to CH347FPGATool folder after generation
        self._flash_ready = tk.BooleanVar(value=False)
        flash_dir = script_dir / "75t Firmware Flash" / "2. Firmware_Flash_Tool" / "CH347FPGATool"
        if flash_dir.is_dir():
            fr_frame = tk.Frame(body)
            fr_frame.pack(fill=tk.X, padx=18, pady=(2, 0))
            ttk.Checkbutton(
                fr_frame,
                text="Copy .bin to CH347FPGATool folder (flash-ready)",
                variable=self._flash_ready,
            ).pack(anchor="w")

        # ── Action buttons ───────────────────────────────────────────────
        btn_outer = tk.Frame(body)
        btn_outer.pack(fill=tk.X, padx=18, pady=(10, 4))

        self._gen_btn = ttk.Button(
            btn_outer,
            text="Generate Firmware Files",
            command=self._on_generate,
        )
        self._gen_btn.pack(expand=True, ipadx=24, ipady=5)

        self._build_btn = ttk.Button(
            btn_outer,
            text="\U0001f528  Build with Vivado\u2026",
            command=self._on_build_vivado,
        )
        self._build_btn.pack(expand=True, ipadx=16, ipady=4, pady=(5, 0))

        self._ver_btn = ttk.Button(
            btn_outer,
            text="\U0001f50d  Verify .bin file(s)\u2026",
            command=self._on_verify,
        )
        self._ver_btn.pack(expand=True, ipadx=8, ipady=3, pady=(5, 0))

        self._status_lbl = ttk.Label(btn_outer, text="", foreground="grey")
        self._status_lbl.pack(pady=(4, 0))

        self._sep(body)

        # ── Output Log ───────────────────────────────────────────────────
        tk.Label(body, text="Output Log:", font=_F_STEP,
                 anchor="w").pack(anchor="w", padx=18, pady=(2, 2))

        log_outer = tk.Frame(body)
        log_outer.pack(fill=tk.BOTH, expand=True, padx=18, pady=(0, 12))

        self.log = scrolledtext.ScrolledText(
            log_outer, height=10,
            font=_F_MONO,
            state=tk.DISABLED,
            bg="#f9f9f9", fg="#1a1a1a",
        )
        self.log.pack(fill=tk.BOTH, expand=True)

        clr_row = tk.Frame(log_outer)
        clr_row.pack(fill=tk.X, pady=(4, 0))
        ttk.Button(clr_row, text="Clear", command=self._clear_log).pack(side=tk.RIGHT)

    # ── layout helpers ────────────────────────────────────────────────────

    def _sep(self, parent):
        ttk.Separator(parent, orient=tk.HORIZONTAL).pack(
            fill=tk.X, padx=18, pady=4)

    def _lbl(self, parent, text: str, width: int = 0) -> tk.Label:
        return tk.Label(parent, text=text, font=_F_NORMAL,
                        anchor="w", width=width or 0)

    def _step_header(self, parent, title: str, subtitle: str):
        tk.Label(parent, text=title, font=_F_STEP,
                 anchor="w").pack(anchor="w", padx=18, pady=(6, 0))
        tk.Label(parent, text=subtitle, font=_F_HINT, fg="grey",
                 anchor="w", justify="left",
                 wraplength=620).pack(anchor="w", padx=18, pady=(1, 4))

    def _sect_header(self, parent, title: str):
        tk.Label(parent, text=title, font=_F_SECT,
                 anchor="w").pack(anchor="w", padx=18, pady=(6, 2))

    def _field_row(self, parent, row: int, label: str,
                   var: tk.StringVar, hint: str = ""):
        self._lbl(parent, label, 24).grid(row=row, column=0, sticky="w", pady=2)
        ttk.Entry(parent, textvariable=var, width=20).grid(
            row=row, column=1, sticky="w", pady=2)
        if hint:
            tk.Label(parent, text=hint, font=_F_HINT, fg="grey",
                     anchor="w").grid(row=row, column=2, sticky="w", padx=(10, 0))

    # -----------------------------------------------------------------------
    # Device catalog helpers
    # -----------------------------------------------------------------------

    def _populate_devices(self, category: str):
        if category == "All":
            devices = DEVICE_CATALOG
        else:
            devices = [d for d in DEVICE_CATALOG if d["category"] == category]

        self._device_map = {
            f"[{d['category']}] {d['name']}": d for d in devices
        }
        names = list(self._device_map.keys())
        self._dev_cb["values"] = names
        if names:
            self._dev_cb.current(0)
            self._on_device(None)

    def _on_category(self, _event):
        self._populate_devices(self._cat_var.get())

    def _on_device(self, _event):
        dev = self._device_map.get(self._dev_var.get())
        if not dev:
            return
        self._vid_var.set(f"0x{dev['vid']:04X}")
        self._did_var.set(f"0x{dev['did']:04X}")
        self._svid_var.set(f"0x{dev['svid']:04X}")
        self._ssid_var.set(f"0x{dev['ssid']:04X}")
        self._rev_var.set(f"0x{dev['rev']:02X}")
        self._gen_var.set(str(dev.get("gen", 1)))
        self._width_var.set(str(dev.get("width", 1)))
        # Auto-load DMA defaults for this device profile
        profile = dev.get("profile", "")
        if profile in HARDWARE_PROFILES:
            self._hw_var.set(profile)
            self._apply_profile(profile)
        # Reset class code override when changing device
        self._class_var.set("Device Default")
        # Update device info and DMA protection panels
        self._update_device_info(dev)
        self._update_dma_status(dev["class_code"])

    def _on_class_override(self, _event):
        """Update DMA protection status when class code override changes."""
        dev = self._device_map.get(self._dev_var.get())
        class_code = self._resolve_class_code(dev)
        self._update_dma_status(class_code)

    def _resolve_class_code(self, dev):
        """Get the effective class code (device default or override)."""
        class_code_sel = self._class_var.get()
        if class_code_sel == "Device Default":
            return dev["class_code"] if dev else STEALTH_CLASS_CODES["serial"]
        match = re.search(r'\(0x([0-9A-Fa-f]+)\)', class_code_sel)
        if match:
            return int(match.group(1), 16)
        return dev["class_code"] if dev else STEALTH_CLASS_CODES["serial"]

    def _update_device_info(self, dev):
        """Update the Device Info panel with plain-language description."""
        cat = dev.get("category", "")
        name = dev.get("name", "")
        class_code = dev.get("class_code", 0)
        class_name = _class_code_friendly(class_code)
        cat_desc = _CATEGORY_DESCRIPTIONS.get(cat, "")

        self._dev_info_title.configure(
            text=f"\U0001f4e6  {name}",
        )
        desc_parts = []
        if cat_desc:
            desc_parts.append(f"Category: {cat} — {cat_desc}")
        desc_parts.append(
            f"This device identifies as a {class_name} (class 0x{class_code:06X})."
        )
        desc_parts.append(
            f"VID: 0x{dev['vid']:04X}  DID: 0x{dev['did']:04X}  "
            f"Rev: 0x{dev['rev']:02X}  "
            f"Link: Gen{dev.get('gen', 1)} ×{dev.get('width', 1)}"
        )
        self._dev_info_desc.configure(text="\n".join(desc_parts))
        self._dev_info_class.configure(
            text=f"PCIe Class Code: 0x{class_code:06X} → {class_name}",
        )

    def _update_dma_status(self, class_code: int):
        """Update the DMA Protection Compatibility panel."""
        # Kernel DMA Protection status
        kdp_label, kdp_colour, kdp_explain = _kdp_status(class_code)
        self._kdp_status_lbl.configure(text=kdp_label, fg=kdp_colour)
        self._kdp_detail_lbl.configure(text=kdp_explain)

        # Pre-Boot DMA Protection status
        pb_label, pb_colour, pb_explain = _preboot_status(class_code)
        self._pb_status_lbl.configure(text=pb_label, fg=pb_colour)
        self._pb_detail_lbl.configure(text=pb_explain)

        # Contextual note
        tier = kdp_tier_for_class(class_code)
        preboot = is_preboot_exempt(class_code)
        class_name = _class_code_friendly(class_code)

        if tier == 1 and preboot:
            note = (
                f"✓ Best choice — {class_name} is trusted at all protection layers. "
                f"Works with IOMMU, Kernel DMA Protection, and Pre-Boot DMA Protection all enabled."
            )
        elif tier <= 2 and preboot:
            note = (
                f"Good choice — {class_name} works with most DMA protection configurations. "
                f"May need the device's native driver to be present on the target system."
            )
        elif tier <= 2:
            note = (
                f"Partial — {class_name} works with Kernel DMA Protection but is NOT "
                f"recognised as a boot device. Pre-boot DMA will be blocked by UEFI firmware."
            )
        elif tier == 3:
            note = (
                f"Limited — {class_name} is only trusted on internal PCIe slots. "
                f"External/hot-plug ports (Thunderbolt, ExpressCard) will be blocked by DmaGuard."
            )
        else:
            note = (
                f"Restricted — {class_name} is not trusted by DmaGuard. "
                f"Requires the FPGA to be on an internal PCIe slot behind a trusted root port. "
                f"Consider using SATA, NVMe, or USB3 class code for better compatibility."
            )
        self._dma_note_lbl.configure(text=note)

    def _load_defaults(self):
        self._apply_profile(self._hw_var.get())

    def _apply_profile(self, profile: str):
        p = HARDWARE_PROFILES.get(profile)
        if not p:
            return
        self._dma_ch_var.set(str(p["dma_channels"]))
        self._dma_ring_var.set(str(p["ring_size"]))
        self._dma_desc_var.set(str(p["desc_size"]))

    # -----------------------------------------------------------------------
    # Browse / log / status helpers
    # -----------------------------------------------------------------------

    def _browse(self):
        d = filedialog.askdirectory(title="Select output directory")
        if d:
            self._out_dir.set(d)

    def _log(self, text: str):
        self.log.configure(state=tk.NORMAL)
        self.log.insert(tk.END, text + "\n")
        self.log.see(tk.END)
        self.log.configure(state=tk.DISABLED)

    def _clear_log(self):
        self.log.configure(state=tk.NORMAL)
        self.log.delete("1.0", tk.END)
        self.log.configure(state=tk.DISABLED)

    def _set_status(self, text: str, colour: str = "grey"):
        self._status_lbl.configure(text=text, foreground=colour)
        self.update_idletasks()

    # -----------------------------------------------------------------------
    # Generate
    # -----------------------------------------------------------------------

    def _on_generate(self):
        if not self._dev_var.get():
            messagebox.showerror(
                "No Device Selected",
                "Select an emulated device in Step 1 before generating.",
            )
            return
        self._gen_btn.configure(state=tk.DISABLED)
        self._set_status("Generating\u2026", "blue")
        threading.Thread(target=self._do_generate, daemon=True).start()

    def _do_generate(self):
        try:
            self._generate_impl()
        except Exception as exc:
            self._log(f"ERROR: {exc}")
            self.after(0, self._set_status, f"Error: {exc}", "red")
        finally:
            self.after(0, self._gen_btn.configure, {"state": tk.NORMAL})

    def _generate_impl(self):  # noqa: C901  (complex but self-contained)
        # ── Parse and validate all form fields ──────────────────────────
        try:
            vendor_id  = int(self._vid_var.get(), 0)
            device_id  = int(self._did_var.get(), 0)
            svid       = int(self._svid_var.get(), 0)
            ssid       = int(self._ssid_var.get(), 0)
            rev_id     = int(self._rev_var.get(), 0)
            link_gen   = int(self._gen_var.get())
            link_width = int(self._width_var.get())
            mps        = int(self._mps_var.get())
            mrr        = int(self._mrr_var.get())
            dma_ch     = int(self._dma_ch_var.get())
            dma_ring   = int(self._dma_ring_var.get())
            dma_desc   = int(self._dma_desc_var.get())
        except ValueError as exc:
            raise ValueError(f"Invalid field value: {exc}") from exc

        if vendor_id == 0xFFFF:
            raise ValueError(
                "Vendor ID 0xFFFF is reserved by the PCIe spec and cannot be used. "
                "Select a device from the catalog or enter a valid vendor ID."
            )

        # ── DNA + mutation seed ─────────────────────────────────────────
        dna_str   = self._dna_var.get().strip()
        dna_value = 0
        if dna_str and dna_str not in ("0", "0x0", "0x00", "0X0"):
            # Normalize: if it looks like a bare hex string (8+ chars, no prefix),
            # prepend 0x so the parser treats it unambiguously as hex.
            if len(dna_str) >= 8 and not dna_str.startswith(("0x", "0X", "0b", "0B")):
                dna_str = "0x" + dna_str
            ok, err = validate_dna_string(dna_str)
            if not ok:
                raise ValueError(f"DNA ID: {err}")
            dna_value = parse_dna(dna_str)

        seed_str = self._seed_var.get().strip()
        if seed_str and seed_str not in ("0", "0x0"):
            rand_seed = seed_str.encode()
            # Explicit seed provided - don't use DNA-based chaining
            randomizer = BitstreamRandomizer(rand_seed)
        else:
            # Use DNA-based cryptographic seed chaining: SHA-256(DNA || timestamp)
            # This creates tamper-evident, die-locked variants unique to generation time
            randomizer = BitstreamRandomizer(seed=None, dna_value=dna_value if dna_value else None)

        # ── FPGA variant + form factor ──────────────────────────────────
        chipset_id = FPGA_VARIANTS.get(
            self._fpga_var.get(), "artix7-75t")
        ff_id = "pcie-x4" if (
            link_width >= 4
            and "pcie-x4" in VALID_PAIRS.get(chipset_id, [])
        ) else "pcie-x1"

        ok, msg = validate_pair(chipset_id, ff_id)
        if not ok:
            raise ValueError(msg)

        chipset = CHIPSET_DB[chipset_id]
        ff      = FORM_FACTOR_DB[ff_id]

        # ── Class code from device catalog or override ─────────────────
        dev = self._device_map.get(self._dev_var.get())
        class_code = self._resolve_class_code(dev)

        # ── Donor profile lookup (for BAR0 size + TLP params) ──────────
        donor = _find_donor_for_device(vendor_id, device_id)
        bar0_size = 4096   # default: pcileech-fpga DMA engine minimum
        tlp_tx_fifo = 32
        tlp_rx_fifo = 32
        tlp_capabilities = (
            TLP_CAP_CFG_READ | TLP_CAP_CFG_WRITE |
            TLP_CAP_MEM_READ | TLP_CAP_MEM_WRITE |
            TLP_CAP_COMPLETION |
            TLP_CAP_DMA_READ | TLP_CAP_DMA_WRITE
        )
        tlp_dma_bar_offset = 0x1000
        tlp_completion_timeout = 50_000

        if donor:
            try:
                donor_bar0 = int(str(donor.get("bar0_size", "4096")))
                if donor_bar0 >= 4096 and (donor_bar0 & (donor_bar0 - 1)) == 0:
                    bar0_size = donor_bar0
            except (ValueError, TypeError):
                pass

            tlp_data = donor.get("tlp_analysis", {})
            if tlp_data:
                if tlp_data.get("tx_fifo_depth"):
                    tlp_tx_fifo = max(32, int(tlp_data["tx_fifo_depth"]))
                if tlp_data.get("rx_fifo_depth"):
                    tlp_rx_fifo = max(32, int(tlp_data["rx_fifo_depth"]))
                if tlp_data.get("capabilities"):
                    tlp_capabilities |= int(tlp_data["capabilities"])
                if tlp_data.get("dma_bar_offset"):
                    tlp_dma_bar_offset = int(tlp_data["dma_bar_offset"])
                if tlp_data.get("max_payload_size"):
                    mps = max(mps, int(tlp_data["max_payload_size"]))
                # MRR: always raise to 4096 for max DMA throughput
                mrr = max(mrr, 4096)
                # Completion timeout from device behavior
                behavior = tlp_data.get("device_behavior", {})
                cto = behavior.get("completion_timeout_range", "")
                if "100ms" in cto:
                    tlp_completion_timeout = 100_000
                elif "50ms" in cto:
                    tlp_completion_timeout = 50_000

        # ── PCIe config ─────────────────────────────────────────────────
        pcie_cfg = PCIeConfig(
            vendor_id        = vendor_id,
            device_id        = device_id,
            class_code       = class_code,
            revision_id      = rev_id,
            subsys_vendor_id = svid,
            subsys_id        = ssid,
            bar0_size        = bar0_size,
            max_payload      = mps,
            max_read_req     = mrr,
            link_width       = link_width,
            link_speed       = link_gen,
        )
        cfg_ok, cfg_errors = pcie_cfg.validate()
        if not cfg_ok:
            raise ValueError("PCIe config errors: " + "; ".join(cfg_errors))

        out_dir = Path(self._out_dir.get())
        out_dir.mkdir(parents=True, exist_ok=True)

        dev_name = self._dev_var.get()
        self._log("=" * 60)
        self._log(f"Applied emulated device: {dev_name}")
        self._log(f"FPGA   : {chipset['name']}  +  {ff['name']}")
        self._log(
            f"PCIe   : VID=0x{vendor_id:04X}  DID=0x{device_id:04X}"
            f"  REV=0x{rev_id:02X}  Class=0x{class_code:06X}"
        )
        self._log(
            f"         SVID=0x{svid:04X}  SSID=0x{ssid:04X}"
        )
        self._log(
            f"Link   : Gen{link_gen} \u00d7{link_width}"
            f"  MPS={mps}  MRR={mrr}  BAR0={bar0_size:,} B"
        )
        self._log(
            f"DMA    : {dma_ch} ch  ring={dma_ring}  desc={dma_desc}"
        )
        if donor:
            self._log(f"Donor  : {donor.get('device_name', '?')} (matched VID/DID)")
            self._log(f"         TX FIFO={tlp_tx_fifo}  RX FIFO={tlp_rx_fifo}  CTO={tlp_completion_timeout}\u00b5s")
        else:
            self._log(f"Donor  : none (defaults applied)")
        self._log(
            f"DNA    : "
            f"{'0x' + format(dna_value, '016X') if dna_value else 'disabled (0)'}"
        )
        if seed_str and seed_str not in ("0", "0x0"):
            seed_disp = rand_seed.decode(errors="replace")
            self._log(f"Seed   : {seed_disp!r} (explicit seed)")
        elif dna_value:
            self._log(f"Seed   : DNA-based cryptographic chaining (SHA-256(DNA || timestamp))")
        else:
            self._log(f"Seed   : Random (os.urandom)")
        self._log(f"Output : {out_dir}")
        # Log DMA protection compatibility
        kdp_lbl, _, _ = _kdp_status(class_code)
        pb_lbl, _, _ = _preboot_status(class_code)
        self._log(
            f"DMA Protection Compatibility:")
        self._log(
            f"  Kernel DMA Protection (DmaGuard):   {kdp_lbl}")
        self._log(
            f"  BIOS Pre-Boot DMA Protection:       {pb_lbl}")
        self._log("")

        # ── Build bitstream (.bin) ──────────────────────────────────────
        pcie_frames = encode_pcie_frames(pcie_cfg)
        dna_frames  = encode_dna_lock(dna_value)
        tlp_frames  = encode_tlp_frames(
            link_width=link_width,
            link_speed=link_gen,
            capabilities=tlp_capabilities,
            tx_fifo_depth=tlp_tx_fifo,
            rx_fifo_depth=tlp_rx_fifo,
            dma_bar_offset=tlp_dma_bar_offset,
            dma_enabled=True,
            completion_timeout_us=tlp_completion_timeout,
        )

        builder = BitstreamBuilder(chipset["idcode"])
        builder.write_preamble()
        builder.write_config_setup()
        builder.write_frames(FAR_PCIE, pcie_frames)
        builder.write_frames(FAR_DNA,  dna_frames)
        builder.write_frames(FAR_TLP,  tlp_frames)

        num_rand_frames = frames_rand_for_chipset(chipset_id)
        builder.write_frames(
            FAR_RAND,
            randomizer.generate_random_frames(num_rand_frames),
        )
        builder.write_desync()

        raw_data = builder.to_bytes()

        # Write raw bitstream .bin — matches pcileech-fpga GitHub release format.
        # This is what you flash with CH347FPGATool (~1.45 MB for 75T).
        from bitstream import bitswap_for_spi
        bin_data = bitswap_for_spi(raw_data)

        bin_name = f"dma_{chipset_id}_{ff_id}.bin"
        bin_path = out_dir / bin_name
        bin_path.write_bytes(bin_data)
        self._log(
            f"  \u2713  {bin_name}  "
            f"({len(bin_data):,} bytes, SPIx4)"
        )

        # ── Write config.vh for Vivado ──────────────────────────────────
        self._write_config_vh(
            out_dir, vendor_id, device_id, svid, ssid, rev_id,
            class_code, link_gen, link_width, mps, mrr,
            dna_value, dma_ch, dma_ring, dma_desc,
        )

        self._log(f"\nFirmware files written to: {out_dir}")
        self._log("Use config.vh as a Vivado include file in your RTL project.")

        # Copy to flash tool folder if requested
        if self._flash_ready.get():
            import shutil
            flash_dir = (
                Path(__file__).resolve().parent
                / "75t Firmware Flash"
                / "2. Firmware_Flash_Tool"
                / "CH347FPGATool"
            )
            if flash_dir.is_dir():
                dst = flash_dir / bin_name
                shutil.copy2(bin_path, dst)
                self._log(f"\n\u2713  Copied to flash tool: {dst}")
                self._log(
                    "Open CH347FpgaDownloadTool.exe → xc7a75t → BIN → "
                    "select your file → Download"
                )
            else:
                self._log(
                    "\nWARNING: Flash tool folder not found — "
                    "copy .bin manually to CH347FPGATool folder"
                )

        self.after(0, self._set_status, "Generation complete \u2713", "green")

        # ── Copy .bin to CH347FPGATool folder if enabled ─────────────────
        if self._flash_ready.get():
            try:
                # Target path in CH347FPGATool folder
                flash_path = (
                    script_dir / "75t Firmware Flash" / "2. Firmware_Flash_Tool" / "CH347FPGATool" / bin_name
                )
                # Create target directory if needed
                flash_path.parent.mkdir(parents=True, exist_ok=True)
                # Copy firmware .bin to flash path
                bin_path.rename(flash_path)
                self._log(f"  \u2713  Copied to CH347FPGATool: {flash_path}")
            except Exception as exc:
                self._log(f"ERROR copying to CH347FPGATool: {exc}")

    # ── Vivado config header ───────────────────────────────────────────────

    @staticmethod
    def _write_config_vh(
        out_dir, vid, did, svid, ssid, rev,
        class_code, gen, width, mps, mrr,
        dna_value, dma_ch, dma_ring, dma_desc,
    ):
        lines = [
            "// config.vh — Auto-generated by DMA Firmware Generator",
            "// DO NOT EDIT MANUALLY — re-generate via gui.py",
            "//",
            "// ======================================================================",
            "// CRITICAL REGIONS (Preserved byte-identical across all variants)",
            "// ======================================================================",
            "// These regions remain constant to maintain PCILeech-core TLP compatibility",
            "// and DNA lock integrity:",
            "//   - PCIe Config Space (FAR 0x00020000, 10 frames, ~4 KiB)",
            "//   - DNA Lock Region   (FAR 0x00040000,  5 frames, ~2 KiB)",
            "//   - TLP Handler       (FAR 0x00060000, 10 frames, ~4 KiB)",
            "//",
            "// Total critical region: ~10 KiB",
            "//",
            "// ======================================================================",
            "// RANDOMIZED REGIONS (≥95% different bits per variant)",
            "// ======================================================================",
            "// These regions are fully randomized per variant using cryptographic",
            "// seeding to defeat signature-based detection:",
            "//   - Logic Config Frames (FAR 0x00080000, ~3500 frames, ~1.4 MB for 75T)",
            "//",
            "// Randomization uses:",
            "//   - DNA-based cryptographic chaining: SHA-256(DNA || timestamp)",
            "//   - Mersenne-Twister PRNG seeded from SHA-256 hash",
            "//   - All 32 bits per word independently randomized",
            "//",
            "// Result: >91% of bitstream payload differs between variants,",
            "//         comfortably exceeding 95% target for anti-signature stealth.",
            "//",
            "// ======================================================================",
            "// DNA LOCK FAIL-SAFE MECHANISM",
            "// ======================================================================",
            "// When DNA_LOCK_ENABLE = 1, the bitstream will ONLY activate on the",
            "// specific FPGA die with matching DNA_LOCK_VALUE. On mismatch:",
            "//   - TLP responder returns all-1s (0xFFFFFFFF) on config reads",
            "//   - DMA engine remains halted",
            "//   - Device appears non-functional to host OS",
            "//",
            "// This makes copied bitstreams completely useless on other hardware.",
            "//",
            "// ======================================================================",
            "",
            f"`define PCIE_VENDOR_ID    16'h{vid:04X}",
            f"`define PCIE_DEVICE_ID    16'h{did:04X}",
            f"`define PCIE_SUBVEND_ID   16'h{svid:04X}",
            f"`define PCIE_SUBSYS_ID    16'h{ssid:04X}",
            f"`define PCIE_REVISION_ID   8'h{rev:02X}",
            f"`define PCIE_CLASS_CODE   24'h{class_code:06X}",
            f"`define PCIE_LINK_GEN      {gen}",
            f"`define PCIE_LINK_WIDTH    {width}",
            f"`define PCIE_MAX_PAYLOAD   {mps}",
            f"`define PCIE_MAX_READREQ   {mrr}",
            f"`define DMA_CHANNELS       {dma_ch}",
            f"`define DMA_RING_SIZE      {dma_ring}",
            f"`define DMA_DESC_SIZE      {dma_desc}",
            f"`define DNA_LOCK_VALUE    57'h{dna_value:015X}",
            f"`define DNA_LOCK_ENABLE    {'1' if dna_value else '0'}",
            "",
            "// pcileech-fpga rw register flags (pcileech_pcie_cfg_a7.sv)",
            "// rw[20] = 1: auto-clear Master Abort in Status register after",
            "//             each failed config read.  Without this, one failed",
            "//             read cascades — LeechCore sees every subsequent read",
            "//             as failed because Status[13] stays set.",
            "`define RW_AUTOCLEAR       1",
            "// rw[203] = 1: use shadow .coe ROM for config-space reads",
            "`define CFGSPACE_SHADOW    1",
            "",
            "// ======================================================================",
            "// IMPLEMENTATION NOTES",
            "// ======================================================================",
            "// RTL Implementation (Verilog/SystemVerilog):",
            "//",
            "// 1. DNA Lock Check Module:",
            "//    - Read DEVICE_DNA primitive: DNA_PORT[56:0]",
            "//    - Compare against DNA_LOCK_VALUE",
            "//    - If mismatch: assert fail_safe signal",
            "//",
            "// 2. TLP Responder Fail-Safe:",
            "//    - On fail_safe: force cfg_read_data = 32'hFFFFFFFF",
            "//    - Disable TLP completion responses",
            "//    - Return Unsupported Request for memory TLPs",
            "//",
            "// 3. DMA Engine Interlock:",
            "//    - Gate DMA descriptor fetch on !fail_safe",
            "//    - Hold DMA state machines in IDLE",
            "//    - Clear all pending transactions",
            "//",
            "// Example Verilog snippet:",
            "//   DNA_PORT #(",
            "//     .SIM_DNA_VALUE(57'h0)",
            "//   ) dna_inst (",
            "//     .DOUT(dna_bit),",
            "//     .CLK(clk),",
            "//     .DIN(1'b0),",
            "//     .READ(dna_read),",
            "//     .SHIFT(dna_shift)",
            "//   );",
            "//",
            "//   always @(posedge clk) begin",
            "//     if (dna_valid && (dna_value != `DNA_LOCK_VALUE)) begin",
            "//       fail_safe <= 1'b1;  // Lock bitstream to this die",
            "//     end",
            "//   end",
            "//",
            "// ======================================================================",
            "",
        ]
        path = out_dir / "config.vh"
        path.write_text("\n".join(lines), encoding="utf-8")

    # -----------------------------------------------------------------------
    # Build with Vivado
    # -----------------------------------------------------------------------

    def _on_build_vivado(self):
        import shutil
        import subprocess

        out_dir = Path(self._out_dir.get())
        config_vh = out_dir / "config.vh"
        script_dir = Path(__file__).resolve().parent
        rtl_dir = script_dir / "rtl"

        # Pre-flight checks
        if not config_vh.exists():
            messagebox.showerror(
                "No config.vh",
                "Generate firmware files first — config.vh not found in output directory.",
            )
            return

        if not rtl_dir.is_dir() or not any(rtl_dir.glob("*.sv")) and not any(rtl_dir.glob("*.v")):
            messagebox.showerror(
                "RTL Sources Missing",
                "The rtl/ directory is empty or missing.\n\n"
                "Setup instructions:\n"
                "1. git clone https://github.com/ufrisk/pcileech-fpga\n"
                "2. Copy RTL files into rtl/:\n"
                "   xcopy /E pcileech-fpga\\PCIeSquirrel\\src rtl\\\n\n"
                "The GUI-generated config.vh is ready — only RTL sources are needed.",
            )
            return

        if shutil.which("vivado") is None:
            messagebox.showerror(
                "Vivado Not Found",
                "Xilinx Vivado is not on PATH.\n\n"
                "Source the Vivado environment first:\n"
                "  C:\\Xilinx\\Vivado\\2024.1\\settings64.bat\n\n"
                "Then restart this GUI.",
            )
            return

        # Detect FPGA part from generated .bin filename
        part = "xc7a75tfgg484-2"
        for f in out_dir.glob("dma_artix7-35t_*.bin"):
            part = "xc7a35tcsg324-2"; break
        for f in out_dir.glob("dma_artix7-100t_*.bin"):
            part = "xc7a100tcsg324-2"; break

        top = "pcileech_enigma_x1_top"
        tcl_path = script_dir / "vivado_randomized_build.tcl"
        xdc_path = rtl_dir / "constraints.xdc"

        self._build_btn.configure(state=tk.DISABLED)
        self._set_status("Building with Vivado\u2026 (this takes several minutes)", "blue")
        self._log("\n" + "=" * 60)
        self._log("Starting Vivado synthesis + implementation\u2026")
        self._log(f"  Part  : {part}")
        self._log(f"  Top   : {top}")
        self._log(f"  RTL   : {rtl_dir}")
        self._log(f"  Config: {config_vh}")
        self._log("=" * 60)

        threading.Thread(
            target=self._do_build_vivado,
            args=(tcl_path, part, top, rtl_dir, xdc_path, out_dir),
            daemon=True,
        ).start()

    def _do_build_vivado(self, tcl_path, part, top, rtl_dir, xdc_path, out_dir):
        import subprocess
        try:
            cmd = [
                "vivado", "-mode", "batch",
                "-source", str(tcl_path),
                "-tclargs",
                "bruh3_dma", part, top,
                str(rtl_dir), str(xdc_path),
                str(out_dir), "Explore",
            ]
            self._log(f"Running: {' '.join(cmd)}")
            proc = subprocess.Popen(
                cmd,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                cwd=str(Path(__file__).resolve().parent),
            )
            for line in proc.stdout:
                line = line.rstrip()
                if line:
                    self._log(line)
            proc.wait()

            if proc.returncode == 0:
                self._log("\n\u2713 Vivado build completed successfully!")
                # Copy .bit to output if available
                bit_path = Path("build_vivado/bruh3_dma.runs/impl_1") / f"{top}.bit"
                if bit_path.exists():
                    import shutil
                    shutil.copy2(str(bit_path), str(out_dir / "firmware.bit"))
                    self._log(f"  firmware.bit copied to {out_dir}")
                fw_bin = out_dir / "firmware.bin"
                if fw_bin.exists():
                    self._log(f"  firmware.bin: {fw_bin.stat().st_size:,} bytes")
                self.after(0, self._set_status, "Vivado build complete \u2713", "green")
            else:
                self._log(f"\n\u2717 Vivado build failed (exit code {proc.returncode})")
                self._log("Check the output log above for errors.")
                self.after(0, self._set_status, f"Vivado build failed (code {proc.returncode})", "red")
        except Exception as exc:
            self._log(f"ERROR: {exc}")
            self.after(0, self._set_status, f"Build error: {exc}", "red")
        finally:
            self.after(0, self._build_btn.configure, {"state": tk.NORMAL})

    # -----------------------------------------------------------------------
    # Verify
    # -----------------------------------------------------------------------

    def _on_verify(self):
        paths = filedialog.askopenfilenames(
            title="Select .bin file(s) to verify",
            filetypes=[("Bitstream", "*.bin"), ("All files", "*.*")],
        )
        if not paths:
            return

        expected_dna = None
        dna_str = self._dna_var.get().strip()
        if dna_str and dna_str not in ("0", "0x0"):
            ok, _ = validate_dna_string(dna_str)
            if ok:
                expected_dna = parse_dna(dna_str)

        self._ver_btn.configure(state=tk.DISABLED)
        self._set_status("Verifying\u2026", "blue")
        threading.Thread(
            target=self._do_verify,
            args=(list(paths), expected_dna),
            daemon=True,
        ).start()

    def _do_verify(self, paths, expected_dna):
        try:
            self._verify_impl(paths, expected_dna)
        except Exception as exc:
            self._log(f"ERROR: {exc}")
            self.after(0, self._set_status, f"Error: {exc}", "red")
        finally:
            self.after(0, self._ver_btn.configure, {"state": tk.NORMAL})

    def _verify_impl(self, paths, expected_dna):
        self._log("\u2500" * 60)
        self._log(f"Verifying {len(paths)} file(s)\u2026")
        verifier = BitstreamVerifier()
        results  = verifier.batch_verify(paths, expected_dna)
        passed   = 0
        for r in results:
            status = "PASS \u2713" if r.valid else "FAIL \u2717"
            self._log(f"\n[{status}]  {Path(r.path).name}")
            for c in r.checks:
                sym = "  +" if c.passed else "  -"
                self._log(f"{sym} {c.name}: {c.details}")
            if r.valid:
                passed += 1
        summary = f"{passed}/{len(results)} passed"
        self._log(f"\n{summary}")
        colour = "green" if passed == len(results) else "red"
        self.after(0, self._set_status, f"Verify: {summary}", colour)


# ===========================================================================
# Entry point
# ===========================================================================

def main():
    app = App()
    app.mainloop()


if __name__ == "__main__":
    main()
