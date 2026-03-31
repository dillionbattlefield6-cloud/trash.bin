#!/usr/bin/env python3
"""
rtl_orchestrator — patch external pcileech-fpga RTL and run Vivado batch builds.
"""

from __future__ import annotations

import argparse
import os
import subprocess
import sys
from pathlib import Path

_SRC = os.path.join(os.path.dirname(os.path.abspath(__file__)), "src")
if _SRC not in sys.path:
    sys.path.insert(0, _SRC)

from rtl_patcher import locate_cfg_file, patch_rtl_file


def _die(msg: str) -> None:
    print(f"ERROR: {msg}", file=sys.stderr)
    sys.exit(1)


def cmd_patch(args: argparse.Namespace) -> None:
    try:
        if args.cfg_file:
            cfg_path = Path(args.cfg_file)
        else:
            cfg_path = locate_cfg_file(Path(args.rtl_root))
        summary = patch_rtl_file(
            cfg_path,
            vendor_id=args.vendor_id,
            device_id=args.device_id,
            dsn=args.dsn,
            rw_autoclear=args.rw_autoclear,
            cfgspace_shadow=args.cfgspace_shadow,
        )
    except (OSError, ValueError) as exc:
        _die(str(exc))

    print(f"Patched: {cfg_path}")
    print(
        f"  VID updates           : {summary.vendor_id_updates}\n"
        f"  DID updates           : {summary.device_id_updates}\n"
        f"  RW updates            : {summary.rw_updates}\n"
        f"  DSN updates           : {summary.dsn_updates}\n"
        f"  CFGSPACE_SHADOW updates: {summary.cfgspace_shadow_updates}"
    )


def cmd_build(args: argparse.Namespace) -> None:
    cmd = [
        args.vivado,
        "-mode",
        "batch",
        "-source",
        args.tcl,
        "-notrace",
    ]
    if args.tclargs:
        cmd.extend(["-tclargs", *args.tclargs])
    try:
        subprocess.run(cmd, check=True)
    except (OSError, subprocess.CalledProcessError) as exc:
        _die(str(exc))


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="rtl_orchestrator",
        description="Patch external pcileech-fpga RTL and run Vivado builds.",
    )
    sub = p.add_subparsers(dest="command", metavar="COMMAND")

    patch = sub.add_parser("patch", help="Patch pcileech_pcie_cfg_a7.sv fields")
    patch.add_argument(
        "--rtl-root",
        default=".",
        metavar="DIR",
        help="Root directory containing pcileech-fpga RTL (default: .).",
    )
    patch.add_argument(
        "--cfg-file",
        default=None,
        metavar="FILE",
        help="Explicit path to pcileech_pcie_cfg_a7.sv (overrides --rtl-root).",
    )
    patch.add_argument(
        "--vendor-id",
        required=True,
        metavar="HEX",
        help="PCIe Vendor ID (hex, e.g. 0x8086).",
    )
    patch.add_argument(
        "--device-id",
        required=True,
        metavar="HEX",
        help="PCIe Device ID (hex, e.g. 0x56A0).",
    )
    patch.add_argument(
        "--dsn",
        default=None,
        metavar="HEX",
        help="Optional 64-bit Device Serial Number to inject into rw[127:64].",
    )
    patch.add_argument(
        "--rw-autoclear",
        type=int,
        choices=[0, 1],
        default=None,
        metavar="0|1",
        help="Set rw auto-clear parameter (0 or 1).",
    )
    patch.add_argument(
        "--cfgspace-shadow",
        type=int,
        choices=[0, 1],
        default=None,
        metavar="0|1",
        help="Set rw[203] CFGSPACE_SHADOW flag (0 or 1). When 1, the firmware "
             "uses the shadow .coe ROM for all config-space reads instead of "
             "IP core defaults.",
    )

    build = sub.add_parser("build", help="Run Vivado batch build")
    build.add_argument(
        "--vivado",
        default="vivado",
        metavar="BIN",
        help="Vivado executable (default: vivado).",
    )
    build.add_argument(
        "--tcl",
        default="vivado_randomized_build.tcl",
        metavar="FILE",
        help="Tcl script to run (default: vivado_randomized_build.tcl).",
    )
    build.add_argument(
        "--tclargs",
        nargs="*",
        default=[],
        metavar="ARG",
        help="Arguments passed through to the Tcl script.",
    )

    return p


def main() -> None:
    parser = build_parser()
    args = parser.parse_args()
    if args.command == "patch":
        cmd_patch(args)
    elif args.command == "build":
        cmd_build(args)
    else:
        parser.print_help()
        sys.exit(1)


if __name__ == "__main__":
    main()
