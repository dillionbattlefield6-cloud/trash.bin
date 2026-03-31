#!/usr/bin/env python3
"""
TLP Capture Utility - Software-based PCIe Transaction Layer Packet Analyzer

This utility provides tools for capturing and analyzing PCIe TLP activity,
designed as an affordable alternative to expensive hardware protocol analyzers.

Features:
- Simulated TLP capture from device profiles
- Real-time TLP activity monitoring
- Behavioral pattern analysis
- Compliance checking
- Performance profiling

Usage:
  python tlp_capture.py simulate --profile donorrs/intel_uhd_graphics.json --duration 1000
  python tlp_capture.py analyze --input capture.tlp
  python tlp_capture.py compare --profile1 profile1.json --profile2 profile2.json
"""

import argparse
import json
import os
import random
import sys
from pathlib import Path
from typing import Dict, List

# Make the src/ package importable
_SRC = os.path.join(os.path.dirname(os.path.abspath(__file__)), "src")
if _SRC not in sys.path:
    sys.path.insert(0, _SRC)

from tlp_analyzer import TLPAnalyzer, TLPType, TLPFormat
import struct


def _die(msg: str) -> None:
    print(f"ERROR: {msg}", file=sys.stderr)
    sys.exit(1)


def simulate_tlp_activity(
    tlp_profile: Dict,
    duration_ms: int = 1000,
    link_speed: int = 1,
    link_width: int = 1
) -> TLPAnalyzer:
    """
    Simulate TLP activity based on a device profile.

    Models realistic PCIe DMA read behaviour as seen on Enigma X1 / pcileech
    hardware: the device issues 4 KiB MRd requests, receives a chain of
    MPS-sized CplD TLPs, then issues the next read.  Background cfg reads
    and occasional writes are interleaved at realistic rates.

    Parameters:
    -----------
    tlp_profile : dict
        TLP analysis data from donor profile
    duration_ms : int
        Simulation duration in milliseconds
    link_speed : int
        PCIe generation (1-4)
    link_width : int
        PCIe lanes (1, 4, 8, 16)

    Returns:
    --------
    TLPAnalyzer
        Analyzer with simulated packet data
    """
    analyzer = TLPAnalyzer(link_speed=link_speed, link_width=link_width)

    # Extract behavioral parameters from donor profile
    behavior = tlp_profile.get("device_behavior", {})
    max_payload = tlp_profile.get("max_payload_size", 128)
    max_read_req = tlp_profile.get("max_read_request", 4096)
    avg_read_latency_us = behavior.get("avg_mem_read_latency_us", 149)
    avg_write_latency_us = behavior.get("avg_mem_write_latency_us", 100)

    # DMA page read size — pcileech always reads 4 KiB pages, clamped to MRR
    dma_read_size = min(4096, max_read_req)
    # Number of CplD TLPs needed to satisfy one read (MPS-sized chunks)
    cpls_per_read = max(1, dma_read_size // max_payload)

    # Convert latency to nanoseconds for the simulation clock.
    # Profile values are in microseconds matching real hardware measurements:
    #   Enigma X1 captures: avg 149 μs, min 115 μs, max 465 μs, ~6500 reads/sec
    avg_cycle_ns = avg_read_latency_us * 1000

    # Jitter parameters — Gaussian with stddev ~15% of mean, clamped to
    # realistic min/max observed on real hardware.
    jitter_stddev_ns = int(avg_cycle_ns * 0.15)
    min_cycle_ns = max(50_000, int(avg_cycle_ns * 0.65))
    max_cycle_ns = int(avg_cycle_ns * 3.2)

    # Background traffic rates
    cfg_read_interval_ns = 1_000_000_000  # ~1 cfg read per second (OS polling)
    write_probability = 0.02              # 2% of cycles include a small write

    duration_ns = duration_ms * 1_000_000

    # Use a fixed requester ID (BDF of the DMA device) with rotating tags
    requester_id = 0x0100  # Bus 1, Dev 0, Fn 0 — typical secondary slot
    completer_id = 0x0000  # Root complex
    tag_counter = 0

    print(f"Simulating TLP activity for {duration_ms}ms...")
    print(f"Link: Gen{link_speed} x{link_width}, MPS={max_payload}, MRR={max_read_req}")
    print(f"DMA read: {dma_read_size}B → {cpls_per_read} completions @ ~{avg_cycle_ns // 1000}μs cycle")

    timestamp_ns = 0
    next_cfg_read_ns = random.randint(0, cfg_read_interval_ns)
    reads_issued = 0
    reads_failed = 0

    while timestamp_ns < duration_ns:
        # ── Background cfg read (OS driver polling config space) ──────
        if timestamp_ns >= next_cfg_read_ns:
            packet_data = _generate_cfg_read_tlp()
            analyzer.add_packet(packet_data, timestamp_ns)
            timestamp_ns += 2_000  # cfg read takes ~2 μs round trip
            # Cfg completion (1 DW back from root complex)
            cpl_data = _generate_completion_tlp(4, completer_id, requester_id, tag_counter & 0xFF)
            analyzer.add_packet(cpl_data, timestamp_ns)
            timestamp_ns += 500
            next_cfg_read_ns = timestamp_ns + cfg_read_interval_ns + random.randint(-100_000_000, 100_000_000)

        # ── DMA read cycle (the main workload) ───────────────────────
        current_tag = tag_counter & 0xFF
        tag_counter += 1

        # 1) Issue MRd TLP for one 4 KiB page
        read_addr = random.randint(0x100000, 0x10BFFFFF) & 0xFFFFF000  # page-aligned within real memory map
        read_tlp = _generate_mem_read_tlp(dma_read_size, requester_id, current_tag, read_addr)
        analyzer.add_packet(read_tlp, timestamp_ns)

        # 2) Simulate completion latency with realistic jitter
        cycle_time = int(random.gauss(avg_cycle_ns, jitter_stddev_ns))
        cycle_time = max(min_cycle_ns, min(cycle_time, max_cycle_ns))

        # Time for the first completion to arrive (~60% of total latency)
        first_cpl_delay = int(cycle_time * 0.6)
        # Remaining completions arrive in a tight burst (~40% spread evenly)
        remaining_time = cycle_time - first_cpl_delay
        cpl_spacing = max(100, remaining_time // max(1, cpls_per_read - 1)) if cpls_per_read > 1 else 0

        cpl_timestamp = timestamp_ns + first_cpl_delay

        # 3) Simulate occasional failed reads (~1.5% like real hardware)
        if random.random() < 0.015:
            reads_failed += 1
            # Failed read — no completions, just advance the clock
            timestamp_ns += cycle_time
            reads_issued += 1
            continue

        # 4) Generate CplD chain
        bytes_remaining = dma_read_size
        for c in range(cpls_per_read):
            chunk = min(max_payload, bytes_remaining)
            cpl_data = _generate_completion_tlp(chunk, completer_id, requester_id, current_tag)
            analyzer.add_packet(cpl_data, cpl_timestamp)
            bytes_remaining -= chunk
            if c < cpls_per_read - 1:
                cpl_timestamp += cpl_spacing

        reads_issued += 1

        # 5) Occasional small write (DMA write-back, status update)
        if random.random() < write_probability:
            write_ts = cpl_timestamp + random.randint(500, 2_000)
            write_size = random.choice([4, 8, 16, 32, 64])
            write_tlp = _generate_mem_write_tlp(write_size)
            analyzer.add_packet(write_tlp, write_ts)

        # 6) Advance to next read cycle
        timestamp_ns += cycle_time

    read_rate = reads_issued / (duration_ms / 1000) if duration_ms > 0 else 0
    fail_pct = (reads_failed / reads_issued * 100) if reads_issued > 0 else 0
    print(f"Simulated {analyzer.stats.total_packets} packets, "
          f"{reads_issued} DMA reads ({read_rate:.0f}/sec), "
          f"{reads_failed} failed ({fail_pct:.2f}%)")
    return analyzer


def _generate_mem_read_tlp(length_bytes: int = 4096,
                           requester_id: int = 0x0100,
                           tag: int = 0,
                           address: int = 0) -> bytes:
    """Generate a memory read TLP packet with specific routing fields."""
    fmt = TLPFormat.THREE_DW_NO_DATA
    type_ = 0x00  # MEM_READ_32
    length_dw = (length_bytes + 3) // 4

    dw0 = (fmt << 29) | (type_ << 24) | (length_dw & 0x3FF)
    dw1 = (requester_id << 16) | (tag << 8) | 0xFF
    dw2 = address & 0xFFFFFFFC

    return struct.pack('>III', dw0, dw1, dw2)


def _generate_mem_write_tlp(length_bytes: int = 64) -> bytes:
    """Generate a memory write TLP packet with data."""
    fmt = TLPFormat.THREE_DW_WITH_DATA
    type_ = 0x00  # MEM_WRITE_32: 5-bit type field is 0x00, fmt=2 encodes "with data"
    length_dw = (length_bytes + 3) // 4

    dw0 = (fmt << 29) | (type_ << 24) | (length_dw & 0x3FF)
    dw1 = (0x0100 << 16) | (random.randint(0, 0xFF) << 8) | 0x0F
    dw2 = random.randint(0, 0xFFFFFFFC) & 0xFFFFFFFC

    header = struct.pack('>III', dw0, dw1, dw2)
    payload = os.urandom(length_bytes)
    return header + payload


def _generate_cfg_read_tlp() -> bytes:
    """Generate a configuration read TLP packet."""
    fmt = TLPFormat.THREE_DW_NO_DATA
    type_ = 0x04  # CFG_READ_0

    dw0 = (fmt << 29) | (type_ << 24) | 1  # Length = 1 DW
    dw1 = (0x0000 << 16) | (random.randint(0, 0xFF) << 8) | 0x0F  # root complex requester
    dw2 = random.choice([0x000, 0x004, 0x008, 0x00C, 0x010,
                         0x02C, 0x034, 0x03C, 0x040, 0x050,
                         0x060, 0x100, 0x110])  # common cfg offsets

    return struct.pack('>III', dw0, dw1, dw2)


def _generate_completion_tlp(length_bytes: int = 128,
                             completer_id: int = 0x0000,
                             requester_id: int = 0x0100,
                             tag: int = 0) -> bytes:
    """Generate a completion TLP packet with data and specific routing."""
    fmt = TLPFormat.THREE_DW_WITH_DATA
    type_ = 0x0A  # CPL_DATA
    length_dw = (length_bytes + 3) // 4

    dw0 = (fmt << 29) | (type_ << 24) | (length_dw & 0x3FF)
    # DW1 for CplD: completer_id[31:16] | status[15:13] | byte_count[11:0]
    dw1 = (completer_id << 16) | (0 << 13) | (length_bytes & 0xFFF)
    # DW2 for CplD: requester_id[31:16] | tag[15:8] | lower_addr[6:0]
    dw2 = (requester_id << 16) | (tag << 8) | 0x00

    header = struct.pack('>III', dw0, dw1, dw2)
    payload = os.urandom(length_bytes)
    return header + payload


def cmd_simulate(args: argparse.Namespace) -> None:
    """Simulate TLP activity from a donor profile."""
    profile_path = Path(args.profile)
    if not profile_path.exists():
        _die(f"Profile not found: {profile_path}")

    # Load donor profile
    try:
        with open(profile_path, 'r') as f:
            donor_data = json.load(f)
    except Exception as e:
        _die(f"Failed to load profile: {e}")

    if "tlp_analysis" not in donor_data:
        _die(f"Profile {profile_path.name} does not contain TLP analysis data")

    tlp_profile = donor_data["tlp_analysis"]
    link_speed = tlp_profile.get("link_speed", 1)
    link_width = tlp_profile.get("link_width", 1)

    print(f"\nSimulating TLP activity for: {donor_data['device_name']}")
    print(f"Profile: {profile_path.name}")
    print("-" * 60)

    # Run simulation
    analyzer = simulate_tlp_activity(
        tlp_profile,
        duration_ms=args.duration,
        link_speed=link_speed,
        link_width=link_width
    )

    # Generate report
    print("\n" + analyzer.generate_report())

    # DMA Speed Test summary (matches pcileech/Vmm speed test output format)
    stats = analyzer.get_statistics()
    latency = analyzer.get_completion_latency_stats()
    duration_sec = args.duration / 1000.0
    total_reads = stats.mem_read_packets
    failed_reads = total_reads - stats.completed_requests
    fail_pct = (failed_reads / total_reads * 100) if total_reads > 0 else 0
    read_rate = int(total_reads / duration_sec) if duration_sec > 0 else 0

    print("\n== Speed Test Results (4kB Reads) ==")
    print(f"Total Read Speed: {read_rate}/sec")
    print(f"Total Reads: {total_reads}")
    print(f"Failed Reads: {failed_reads} ({fail_pct:.2f}%)")
    if latency["count"] > 0:
        print(f"Fastest Read: {int(latency['min_ns'] / 1000)} \u03bcs")
        print(f"Slowest Read: {int(latency['max_ns'] / 1000)} \u03bcs")
        print(f"Average Read: {int(latency['avg_ns'] / 1000)} \u03bcs")

    if fail_pct < 2.0 and read_rate > 5000:
        print(f"\n[i] Test Result: EXCELLENT")
    elif fail_pct < 5.0 and read_rate > 3000:
        print(f"\n[i] Test Result: GOOD")
    elif fail_pct < 10.0:
        print(f"\n[i] Test Result: ACCEPTABLE")
    else:
        print(f"\n[i] Test Result: POOR")

    # Export to JSON if requested
    if args.output:
        output_path = Path(args.output)
        data = analyzer.export_to_dict()
        data["device_name"] = donor_data["device_name"]
        data["profile"] = str(profile_path)
        data["speed_test"] = {
            "read_rate_per_sec": read_rate,
            "total_reads": total_reads,
            "failed_reads": failed_reads,
            "fail_percent": round(fail_pct, 2),
            "fastest_us": int(latency["min_ns"] / 1000) if latency["count"] > 0 else 0,
            "slowest_us": int(latency["max_ns"] / 1000) if latency["count"] > 0 else 0,
            "average_us": int(latency["avg_ns"] / 1000) if latency["count"] > 0 else 0,
        }

        with open(output_path, 'w') as f:
            json.dump(data, f, indent=2)
        print(f"\nAnalysis exported to: {output_path}")


def cmd_compare(args: argparse.Namespace) -> None:
    """Compare TLP profiles from two donor profiles."""
    profile1_path = Path(args.profile1)
    profile2_path = Path(args.profile2)

    if not profile1_path.exists():
        _die(f"Profile not found: {profile1_path}")
    if not profile2_path.exists():
        _die(f"Profile not found: {profile2_path}")

    # Load both profiles
    with open(profile1_path, 'r') as f:
        donor1 = json.load(f)
    with open(profile2_path, 'r') as f:
        donor2 = json.load(f)

    if "tlp_analysis" not in donor1 or "tlp_analysis" not in donor2:
        _die("Both profiles must contain TLP analysis data")

    tlp1 = donor1["tlp_analysis"]
    tlp2 = donor2["tlp_analysis"]

    print("\n" + "=" * 70)
    print("TLP Profile Comparison")
    print("=" * 70)
    print(f"\nProfile 1: {donor1['device_name']}")
    print(f"Profile 2: {donor2['device_name']}")
    print("-" * 70)

    # Compare key metrics
    metrics = [
        ("Link Speed", "link_speed", lambda x: f"Gen{x}"),
        ("Link Width", "link_width", lambda x: f"x{x}"),
        ("Capabilities", "capabilities", lambda x: f"0x{x:03X}"),
        ("TX FIFO Depth", "tx_fifo_depth", str),
        ("RX FIFO Depth", "rx_fifo_depth", str),
        ("Max Payload Size", "max_payload_size", lambda x: f"{x} bytes"),
        ("Max Read Request", "max_read_request", lambda x: f"{x} bytes"),
        ("DMA Enabled", "dma_enabled", str),
    ]

    print(f"\n{'Metric':<25} {'Profile 1':<20} {'Profile 2':<20} {'Match':<10}")
    print("-" * 70)

    for metric_name, key, formatter in metrics:
        val1 = tlp1.get(key, "N/A")
        val2 = tlp2.get(key, "N/A")
        match = "✓" if val1 == val2 else "✗"

        val1_str = formatter(val1) if val1 != "N/A" else "N/A"
        val2_str = formatter(val2) if val2 != "N/A" else "N/A"

        print(f"{metric_name:<25} {val1_str:<20} {val2_str:<20} {match:<10}")

    # Simulate both and compare behavioral differences
    print("\n" + "=" * 70)
    print("Simulating behavioral patterns...")
    print("=" * 70)

    analyzer1 = simulate_tlp_activity(tlp1, duration_ms=100,
                                     link_speed=tlp1.get("link_speed", 1),
                                     link_width=tlp1.get("link_width", 1))

    analyzer2 = simulate_tlp_activity(tlp2, duration_ms=100,
                                     link_speed=tlp2.get("link_speed", 1),
                                     link_width=tlp2.get("link_width", 1))

    stats1 = analyzer1.get_statistics()
    stats2 = analyzer2.get_statistics()

    print(f"\n{'Behavioral Metric':<30} {'Profile 1':<20} {'Profile 2':<20}")
    print("-" * 70)
    print(f"{'Total Packets':<30} {stats1.total_packets:<20} {stats2.total_packets:<20}")
    print(f"{'Bandwidth (Mbps)':<30} {stats1.effective_bandwidth_mbps:<20.2f} {stats2.effective_bandwidth_mbps:<20.2f}")
    print(f"{'Memory Writes':<30} {stats1.mem_write_packets:<20} {stats2.mem_write_packets:<20}")
    print(f"{'Memory Reads':<30} {stats1.mem_read_packets:<20} {stats2.mem_read_packets:<20}")
    print(f"{'Completions':<30} {stats1.completion_packets:<20} {stats2.completion_packets:<20}")

    print("\n" + "=" * 70)


def cmd_validate(args: argparse.Namespace) -> None:
    """Validate TLP profile against PCIe specifications."""
    profile_path = Path(args.profile)
    if not profile_path.exists():
        _die(f"Profile not found: {profile_path}")

    with open(profile_path, 'r') as f:
        donor_data = json.load(f)

    if "tlp_analysis" not in donor_data:
        _die("Profile does not contain TLP analysis data")

    tlp = donor_data["tlp_analysis"]

    print("\n" + "=" * 70)
    print("TLP Profile Validation")
    print("=" * 70)
    print(f"\nDevice: {donor_data['device_name']}")
    print(f"Profile: {profile_path.name}")
    print("-" * 70)

    errors = []
    warnings = []

    # Validate link speed
    link_speed = tlp.get("link_speed", 0)
    if link_speed not in [1, 2, 3, 4]:
        errors.append(f"Invalid link_speed: {link_speed} (must be 1-4)")
    elif link_speed > 1:
        warnings.append(f"Link speed Gen{link_speed} exceeds Artix-7 capability (Gen1)")

    # Validate link width
    link_width = tlp.get("link_width", 0)
    if link_width not in [1, 4, 8, 16]:
        errors.append(f"Invalid link_width: {link_width} (must be 1, 4, 8, or 16)")

    # Validate max payload size
    mps = tlp.get("max_payload_size", 0)
    if mps not in [128, 256, 512, 1024, 2048, 4096]:
        errors.append(f"Invalid max_payload_size: {mps} (must be 128, 256, 512, 1024, 2048, or 4096)")

    # Validate max read request
    mrr = tlp.get("max_read_request", 0)
    if mrr not in [128, 256, 512, 1024, 2048, 4096]:
        errors.append(f"Invalid max_read_request: {mrr} (must be 128, 256, 512, 1024, 2048, or 4096)")

    # Validate FIFO depths
    tx_fifo = tlp.get("tx_fifo_depth", 0)
    rx_fifo = tlp.get("rx_fifo_depth", 0)
    if tx_fifo < 8:
        warnings.append(f"TX FIFO depth {tx_fifo} is very small (recommended: >= 16)")
    if rx_fifo < 8:
        warnings.append(f"RX FIFO depth {rx_fifo} is very small (recommended: >= 16)")

    # Print results
    if errors:
        print("\n❌ ERRORS:")
        for err in errors:
            print(f"  - {err}")
    else:
        print("\n✓ No errors found")

    if warnings:
        print("\n⚠ WARNINGS:")
        for warn in warnings:
            print(f"  - {warn}")
    else:
        print("✓ No warnings")

    print("\n" + "=" * 70)

    sys.exit(1 if errors else 0)


def main():
    parser = argparse.ArgumentParser(
        description="TLP Capture & Analysis Utility - Software PCIe Protocol Analyzer",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=__doc__
    )

    subparsers = parser.add_subparsers(dest="command", required=True)

    # Simulate command
    simulate_parser = subparsers.add_parser(
        "simulate",
        help="Simulate TLP activity from a donor profile"
    )
    simulate_parser.add_argument(
        "--profile",
        required=True,
        help="Path to donor profile JSON file"
    )
    simulate_parser.add_argument(
        "--duration",
        type=int,
        default=1000,
        help="Simulation duration in milliseconds (default: 1000)"
    )
    simulate_parser.add_argument(
        "--output",
        help="Output file for analysis results (JSON format)"
    )

    # Compare command
    compare_parser = subparsers.add_parser(
        "compare",
        help="Compare TLP profiles from two donor profiles"
    )
    compare_parser.add_argument(
        "--profile1",
        required=True,
        help="First donor profile"
    )
    compare_parser.add_argument(
        "--profile2",
        required=True,
        help="Second donor profile"
    )

    # Validate command
    validate_parser = subparsers.add_parser(
        "validate",
        help="Validate TLP profile against PCIe specifications"
    )
    validate_parser.add_argument(
        "--profile",
        required=True,
        help="Path to donor profile JSON file"
    )

    args = parser.parse_args()

    if args.command == "simulate":
        cmd_simulate(args)
    elif args.command == "compare":
        cmd_compare(args)
    elif args.command == "validate":
        cmd_validate(args)


if __name__ == "__main__":
    main()
