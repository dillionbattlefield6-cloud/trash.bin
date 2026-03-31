#!/usr/bin/env bash
# ============================================================
#  build.sh  —  Build DMA Firmware with Vivado
#
#  This script chains the Vivado build process after the GUI
#  has generated the configuration files.
#
#  Requirements:
#    - Xilinx Vivado must be installed and on PATH
#    - config.vh must exist in the output directory
#    - RTL sources must be present in the rtl/ directory
#
#  Usage:
#    ./build.sh [output_directory]
#
#  Example:
#    ./build.sh output
#    ./build.sh /home/user/projects/bruh3/output
# ============================================================

set -u  # Treat unset variables as errors; explicit checks handle failures

# ── Parse arguments ──────────────────────────────────────────
OUTPUT_DIR="${1:-output}"

# Get script directory
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$SCRIPT_DIR"

# Convert to absolute path
if [[ ! "$OUTPUT_DIR" = /* ]]; then
    OUTPUT_DIR="$SCRIPT_DIR/$OUTPUT_DIR"
fi

echo "============================================================"
echo "DMA Firmware Build"
echo "============================================================"
echo "Output directory: $OUTPUT_DIR"
echo ""

# ── Check for required files ─────────────────────────────────
if [ ! -d "$OUTPUT_DIR" ]; then
    echo "ERROR: Output directory does not exist: $OUTPUT_DIR"
    echo ""
    echo "Please run the GUI first to generate config.vh"
    echo ""
    exit 1
fi

if [ ! -f "$OUTPUT_DIR/config.vh" ]; then
    echo "ERROR: config.vh not found in $OUTPUT_DIR"
    echo ""
    echo "Please run the GUI first to generate the configuration files."
    echo ""
    exit 1
fi

echo "[OK] Found config.vh"
echo ""

# ── Check for Vivado ─────────────────────────────────────────
if ! command -v vivado &> /dev/null; then
    echo "ERROR: Vivado is not on PATH."
    echo ""
    echo "Please source the Vivado environment first:"
    echo "  source /opt/Xilinx/Vivado/2024.1/settings64.sh"
    echo ""
    echo "Or add Vivado to your system PATH."
    echo ""
    exit 1
fi

VIVADO_VERSION=$(vivado -version 2>&1 | grep -i "Vivado" | head -n1)
echo "[OK] Found: $VIVADO_VERSION"
if ! echo "$VIVADO_VERSION" | grep -q "2024.1"; then
    echo "WARNING: Vivado 2024.1 is recommended; detected $VIVADO_VERSION"
fi
echo ""

# ── Check for RTL sources ────────────────────────────────────
if [ ! -d "rtl" ]; then
    echo "============================================================"
    echo "ERROR: rtl/ directory not found."
    echo "============================================================"
    echo ""
    echo "The Vivado build requires pcileech-fpga RTL sources."
    echo ""
    echo "Setup instructions:"
    echo "  1. git clone https://github.com/ufrisk/pcileech-fpga"
    echo "  2. Copy the Artix-7 RTL files into this project:"
    echo "     cp -r pcileech-fpga/PCIeSquirrel/src/ rtl/"
    echo "  3. Re-run this script"
    echo ""
    echo "The GUI-generated config.vh and .bin files are ready — only"
    echo "the RTL sources are needed for Vivado synthesis."
    echo ""
    exit 1
fi

# Check rtl/ actually has Verilog files
if ! ls rtl/*.sv rtl/*.v 1> /dev/null 2>&1; then
    echo "ERROR: rtl/ directory exists but contains no .sv or .v files."
    echo "       Copy pcileech-fpga RTL sources into rtl/"
    exit 1
fi
echo "[OK] Found RTL sources in rtl/"

# ── Determine FPGA part, top module, and board XDC ───────────
PART="xc7a75tfgg484-2"
TOP="pcileech_enigma_x1_top"
XDC="$SCRIPT_DIR/constraints/enigma_x1.xdc"

# Auto-detect from .bin filename in output directory
if ls "$OUTPUT_DIR"/dma_artix7-35t_*.bin 1> /dev/null 2>&1; then
    PART="xc7a35tcsg324-2"
    TOP="pcileech_squirrel_top"
    XDC="$SCRIPT_DIR/constraints/squirrel_35t.xdc"
    echo "[Detected] Artix-7 35T (Squirrel/ScreamerM2/LeetDMA)"
elif ls "$OUTPUT_DIR"/dma_artix7-100t_*.bin 1> /dev/null 2>&1; then
    PART="xc7a100tfgg484-2"
    TOP="pcileech_enigma_x1_top"
    XDC="$SCRIPT_DIR/constraints/enigma_x1.xdc"
    echo "[Detected] Artix-7 100T (ZDMA / CaptainDMA 100T)"
elif ls "$OUTPUT_DIR"/dma_artix7-75t_*.bin 1> /dev/null 2>&1; then
    PART="xc7a75tfgg484-2"
    TOP="pcileech_enigma_x1_top"
    XDC="$SCRIPT_DIR/constraints/enigma_x1.xdc"
    echo "[Detected] Artix-7 75T (Enigma X1 / CaptainDMA 75T)"
fi
echo "Using FPGA part: $PART"
echo "Using top module: $TOP"
echo "Using constraints: $XDC"

# Verify XDC exists
if [ ! -f "$XDC" ]; then
    echo "WARNING: Board constraints not found: $XDC"
    if [ -f "$SCRIPT_DIR/rtl/constraints.xdc" ]; then
        XDC="$SCRIPT_DIR/rtl/constraints.xdc"
        echo "         Falling back to rtl/constraints.xdc"
    fi
fi
echo ""

# ── Build directory setup ────────────────────────────────────
BUILD_DIR="build_vivado"
if [ -d "$BUILD_DIR" ]; then
    echo "Cleaning previous build directory..."
    rm -rf "$BUILD_DIR"
fi

# ── Run Vivado build ─────────────────────────────────────────
echo "============================================================"
echo "Starting Vivado build process..."
echo "============================================================"
echo ""
echo "This will take several minutes depending on your hardware."
echo "Vivado will run synthesis, implementation, and bitstream generation."
echo ""

# Use vivado_randomized_build.tcl for the build
# Arguments: project_name part top src_dir xdc_file out_dir directive
vivado -mode batch -source "$SCRIPT_DIR/vivado_randomized_build.tcl" \
    -tclargs bruh3_dma "$PART" "$TOP" "$SCRIPT_DIR/rtl" "$XDC" "$OUTPUT_DIR" Explore

EXITCODE=$?

echo ""
echo "============================================================"
echo "Build Complete"
echo "============================================================"
echo ""

if [ $EXITCODE -ne 0 ]; then
    echo "ERROR: Vivado build failed with exit code $EXITCODE"
    echo ""
    echo "Check the Vivado logs in the $BUILD_DIR directory for details."
    echo "Common issues:"
    echo "  - Missing RTL sources in rtl/ directory"
    echo "  - Missing constraints file"
    echo "  - Syntax errors in RTL or config.vh"
    echo "  - Timing closure failures"
    echo ""
    exit $EXITCODE
fi

# ── Verify output files ──────────────────────────────────────
echo "Verifying output files..."
echo ""

ALL_OK=1

if [ -f "$OUTPUT_DIR/firmware.bin" ]; then
    echo "[OK] firmware.bin"
else
    echo "[MISSING] firmware.bin"
    ALL_OK=0
fi

# Check for .bit file in build directory
if [ -f "$BUILD_DIR/bruh3_dma.runs/impl_1/$TOP.bit" ]; then
    echo "[OK] $TOP.bit"
    # Copy .bit to output directory
    cp "$BUILD_DIR/bruh3_dma.runs/impl_1/$TOP.bit" "$OUTPUT_DIR/firmware.bit"
    echo "[OK] Copied firmware.bit to output directory"
else
    echo "[MISSING] $TOP.bit"
    ALL_OK=0
fi

if [ -f "$OUTPUT_DIR/config.vh" ]; then
    echo "[OK] config.vh"
else
    echo "[MISSING] config.vh"
    ALL_OK=0
fi

echo ""

if [ $ALL_OK -eq 1 ]; then
    echo "============================================================"
    echo "SUCCESS: All firmware files generated successfully!"
    echo "============================================================"
    echo ""
    echo "Output files in: $OUTPUT_DIR"
    echo "  - firmware.bit  (Xilinx bitstream for JTAG programming)"
    echo "  - firmware.bin  (SPI flash binary image)"
    echo "  - config.vh     (Verilog configuration header)"
    echo ""
    echo "You can now:"
    echo "  1. Program the FPGA via JTAG using firmware.bit"
    echo "  2. Flash to SPI ROM using firmware.bin"
    echo "  3. Use config.vh in your RTL project"
    echo ""
else
    echo "============================================================"
    echo "WARNING: Some files are missing"
    echo "============================================================"
    echo ""
    echo "The build completed but some expected output files were not generated."
    echo "Check the Vivado logs for errors."
    echo ""
fi

echo "Build directory: $BUILD_DIR"
echo "Output directory: $OUTPUT_DIR"
echo ""
