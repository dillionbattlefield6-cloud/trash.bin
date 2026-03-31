#!/usr/bin/env bash
# ============================================================
#  run_gui.sh  —  Launch the DNA-Locked Artix-7 Bitstream GUI
#  Requirement: Xilinx Vivado must be installed.
#               Source settings64.sh (Linux) or settings64.bat (Windows)
#               before running if vivado is not already on PATH.
# ============================================================
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

# ── Check for Vivado ─────────────────────────────────────────
if command -v vivado &>/dev/null; then
    VIVADO_VER=$(vivado -version 2>&1 | grep -i "Vivado" | head -1 || true)
    echo "Found: ${VIVADO_VER}"
else
    echo "WARNING: Vivado is not on PATH."
    echo "         Source the Vivado environment first, e.g.:"
    echo "           source /opt/Xilinx/Vivado/2023.2/settings64.sh"
    echo "         The GUI will open but Vivado-based synthesis will not run."
    echo ""
fi

# ── Locate Python ────────────────────────────────────────────
PYTHON=""
for cmd in python3 python; do
    if command -v "$cmd" &>/dev/null; then
        PYTHON="$cmd"
        break
    fi
done

if [[ -z "$PYTHON" ]]; then
    echo "ERROR: Python is not installed or not on PATH."
    echo "       Install Python 3.8+ from https://www.python.org/"
    exit 1
fi

echo "Using $PYTHON $($PYTHON --version 2>&1)"

# ── Check tkinter is available ───────────────────────────────
if ! "$PYTHON" -c "import tkinter" 2>/dev/null; then
    echo "ERROR: tkinter is not available."
    echo "  On Ubuntu/Debian:  sudo apt-get install python3-tk"
    echo "  On Fedora/RHEL:    sudo dnf install python3-tkinter"
    echo "  On macOS (brew):   brew install python-tk"
    exit 1
fi

# ── Install / upgrade dependencies ───────────────────────────
echo "Installing dependencies..."
"$PYTHON" -m pip install --quiet --upgrade pip
"$PYTHON" -m pip install --quiet -r "$SCRIPT_DIR/requirements.txt"

# ── Launch the GUI ────────────────────────────────────────────
echo "Starting DNA-Locked Artix-7 Bitstream Generator GUI..."
cd "$SCRIPT_DIR"
exec "$PYTHON" gui.py "$@"
