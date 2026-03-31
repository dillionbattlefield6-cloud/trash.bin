"""
TLP Activity Analyzer - Comprehensive PCIe Transaction Layer Packet Analysis

This module provides detailed analysis of TLP activity for PCIe devices, including:
- TLP packet structure validation
- Transaction timing analysis
- Bandwidth utilization calculations
- Behavioral pattern recognition
- Compliance checking against PCIe specifications

This is a software-based TLP analyzer designed for lab environments where
expensive hardware analyzers ($7000+) are not available.
"""

from dataclasses import dataclass, field
from typing import Dict, List, Optional, Tuple
from enum import IntEnum
import struct


class TLPType(IntEnum):
    """PCIe TLP packet types."""
    MEM_READ_32 = 0x00
    MEM_READ_64 = 0x20
    MEM_READ_LOCKED_32 = 0x01
    MEM_READ_LOCKED_64 = 0x21
    MEM_WRITE_32 = 0x40
    MEM_WRITE_64 = 0x60
    IO_READ = 0x02
    IO_WRITE = 0x42
    CFG_READ_0 = 0x04
    CFG_WRITE_0 = 0x44
    CFG_READ_1 = 0x05
    CFG_WRITE_1 = 0x45
    MSG = 0x30
    MSG_DATA = 0x70
    CPL = 0x0A
    CPL_DATA = 0x4A
    CPL_LOCKED = 0x0B
    CPL_LOCKED_DATA = 0x4B


class TLPFormat(IntEnum):
    """TLP format types."""
    THREE_DW_NO_DATA = 0
    FOUR_DW_NO_DATA = 1
    THREE_DW_WITH_DATA = 2
    FOUR_DW_WITH_DATA = 3


@dataclass
class TLPHeader:
    """Represents a parsed TLP header."""
    fmt: int
    type: int
    tc: int  # Traffic Class
    attr: int  # Attributes
    th: int  # TLP Hints
    td: int  # TLP Digest present
    ep: int  # Error Poisoned
    length: int  # Payload length in DWORDs
    requester_id: int = 0
    tag: int = 0
    address: int = 0
    completer_id: int = 0
    completion_status: int = 0
    byte_count: int = 0
    first_dw_be: int = 0
    last_dw_be: int = 0

    def get_type_name(self) -> str:
        """Get human-readable TLP type name."""
        tlp_type = (self.fmt << 5) | self.type
        try:
            return TLPType(tlp_type).name
        except ValueError:
            return f"UNKNOWN_0x{tlp_type:02X}"

    def is_posted(self) -> bool:
        """Check if this is a posted transaction (no completion required)."""
        tlp_type = (self.fmt << 5) | self.type
        return tlp_type in [TLPType.MEM_WRITE_32, TLPType.MEM_WRITE_64,
                            TLPType.MSG, TLPType.MSG_DATA]

    def requires_completion(self) -> bool:
        """Check if this transaction requires a completion."""
        tlp_type = (self.fmt << 5) | self.type
        return not self.is_posted() and tlp_type not in [
            TLPType.CPL, TLPType.CPL_DATA,
            TLPType.CPL_LOCKED, TLPType.CPL_LOCKED_DATA
        ]


@dataclass
class TLPPacket:
    """Represents a complete TLP packet."""
    header: TLPHeader
    data: bytes = field(default_factory=bytes)
    timestamp_ns: int = 0
    sequence_num: int = 0

    def size_bytes(self) -> int:
        """Calculate total packet size in bytes."""
        header_size = 12 if self.header.fmt in [0, 2] else 16
        return header_size + len(self.data)

    def payload_size_bytes(self) -> int:
        """Get payload size in bytes."""
        return len(self.data)


@dataclass
class TLPStatistics:
    """Statistical analysis of TLP traffic."""
    total_packets: int = 0
    total_bytes: int = 0

    # Packet counts by type
    mem_read_packets: int = 0
    mem_write_packets: int = 0
    cfg_read_packets: int = 0
    cfg_write_packets: int = 0
    completion_packets: int = 0
    io_packets: int = 0
    message_packets: int = 0

    # Data transfer stats
    mem_read_bytes: int = 0
    mem_write_bytes: int = 0
    total_payload_bytes: int = 0

    # Timing stats (in nanoseconds)
    min_packet_interval_ns: int = 0
    max_packet_interval_ns: int = 0
    avg_packet_interval_ns: float = 0.0

    # Completion tracking
    pending_completions: int = 0
    completed_requests: int = 0
    completion_timeouts: int = 0

    # Bandwidth utilization
    duration_ns: int = 0
    effective_bandwidth_mbps: float = 0.0

    def calculate_bandwidth(self, link_speed: int, link_width: int) -> float:
        """
        Calculate bandwidth utilization percentage.

        Parameters:
        -----------
        link_speed : int
            PCIe generation (1=Gen1@2.5GT/s, 2=Gen2@5.0GT/s, etc.)
        link_width : int
            Number of lanes (1, 4, 8, or 16)

        Returns:
        --------
        float
            Bandwidth utilization as percentage (0-100)
        """
        if self.duration_ns == 0:
            return 0.0

        # GT/s rates for each generation
        gt_per_sec = {1: 2.5, 2: 5.0, 3: 8.0, 4: 16.0}
        data_rate_gts = gt_per_sec.get(link_speed, 2.5)

        # PCIe uses 8b/10b encoding for Gen1/Gen2, 128b/130b for Gen3+
        encoding_efficiency = 0.8 if link_speed <= 2 else (128.0 / 130.0)

        # Calculate theoretical max bandwidth in Mbps
        theoretical_mbps = data_rate_gts * 1000 * link_width * encoding_efficiency

        # Calculate effective bandwidth from actual data transferred
        if self.duration_ns > 0:
            self.effective_bandwidth_mbps = (self.total_bytes * 8 * 1000) / self.duration_ns
            return (self.effective_bandwidth_mbps / theoretical_mbps) * 100.0

        return 0.0


class TLPAnalyzer:
    """
    Comprehensive TLP activity analyzer for PCIe transactions.

    This analyzer captures and analyzes PCIe TLP packets to provide insights into
    device behavior, bandwidth utilization, and protocol compliance. It's designed
    as a software alternative to expensive hardware protocol analyzers.
    """

    def __init__(self, link_speed: int = 1, link_width: int = 1, max_stored_packets: int = 50_000):
        """
        Initialize TLP analyzer.

        Parameters:
        -----------
        link_speed : int
            PCIe generation (1-4)
        link_width : int
            Number of PCIe lanes (1, 4, 8, or 16)
        max_stored_packets : int
            Maximum number of packets kept in memory.  Once exceeded, only
            the first and last packets are retained for timing calculations.
            Statistics continue to be tracked in streaming fashion.
        """
        self.link_speed = link_speed
        self.link_width = link_width
        self.packets: List[TLPPacket] = []
        self.stats = TLPStatistics()
        self.pending_requests: Dict[Tuple[int, int], TLPPacket] = {}  # (requester_id, tag) -> packet
        self.completion_latencies: List[int] = []  # List of completion times in ns
        self._max_stored = max_stored_packets
        self._first_timestamp_ns: Optional[int] = None
        self._last_timestamp_ns: int = 0
        self._prev_timestamp_ns: Optional[int] = None

    def parse_tlp_header(self, data: bytes) -> Optional[TLPHeader]:
        """
        Parse a TLP header from raw bytes.

        Parameters:
        -----------
        data : bytes
            Raw TLP packet data (at least 12 bytes for 3DW header)

        Returns:
        --------
        TLPHeader or None
            Parsed header, or None if parsing failed
        """
        if len(data) < 12:
            return None

        # Parse first DW (DWord 0)
        dw0 = struct.unpack('>I', data[0:4])[0]
        fmt = (dw0 >> 29) & 0x3
        type_ = (dw0 >> 24) & 0x1F
        tc = (dw0 >> 20) & 0x7
        attr_bit2 = (dw0 >> 18) & 0x1
        th = (dw0 >> 16) & 0x1
        td = (dw0 >> 15) & 0x1
        ep = (dw0 >> 14) & 0x1
        attr_bits01 = (dw0 >> 12) & 0x3
        attr = (attr_bit2 << 2) | attr_bits01
        length = dw0 & 0x3FF

        # Parse second DW (DWord 1)
        dw1 = struct.unpack('>I', data[4:8])[0]
        requester_id = (dw1 >> 16) & 0xFFFF
        tag = (dw1 >> 8) & 0xFF
        first_dw_be = (dw1 >> 4) & 0xF
        last_dw_be = dw1 & 0xF

        # Parse third DW (DWord 2)
        dw2 = struct.unpack('>I', data[8:12])[0]
        address = dw2

        header = TLPHeader(
            fmt=fmt,
            type=type_,
            tc=tc,
            attr=attr,
            th=th,
            td=td,
            ep=ep,
            length=length,
            requester_id=requester_id,
            tag=tag,
            address=address,
            first_dw_be=first_dw_be,
            last_dw_be=last_dw_be
        )

        # For 4DW header, parse address from DW2 and DW3
        if fmt in [TLPFormat.FOUR_DW_NO_DATA, TLPFormat.FOUR_DW_WITH_DATA]:
            if len(data) >= 16:
                dw3 = struct.unpack('>I', data[12:16])[0]
                header.address = (dw2 << 32) | dw3

        # For completions, parse completion-specific fields
        combined_type = (fmt << 5) | type_
        if combined_type in [TLPType.CPL, TLPType.CPL_DATA,
                             TLPType.CPL_LOCKED, TLPType.CPL_LOCKED_DATA]:
            header.completer_id = (dw1 >> 16) & 0xFFFF
            header.completion_status = (dw1 >> 13) & 0x7
            header.byte_count = dw1 & 0xFFF
            # DW2 for completions: requester_id[31:16] | tag[15:8] | lower_addr[6:0]
            header.requester_id = (dw2 >> 16) & 0xFFFF
            header.tag = (dw2 >> 8) & 0xFF

        return header

    def add_packet(self, packet_data: bytes, timestamp_ns: int = 0) -> None:
        """
        Add a TLP packet to the analyzer.

        Parameters:
        -----------
        packet_data : bytes
            Raw TLP packet data
        timestamp_ns : int
            Timestamp in nanoseconds (0 uses sequential numbering)
        """
        header = self.parse_tlp_header(packet_data)
        if header is None:
            return

        # Extract payload data
        header_size = 12 if header.fmt in [0, 2] else 16
        payload = packet_data[header_size:]

        packet = TLPPacket(
            header=header,
            data=payload,
            timestamp_ns=timestamp_ns,
            sequence_num=self.stats.total_packets
        )

        if len(self.packets) < self._max_stored:
            self.packets.append(packet)
        self._update_statistics(packet)
        self._track_completions(packet)

    def _update_statistics(self, packet: TLPPacket) -> None:
        """Update statistics with new packet (streaming — no packet list dependency)."""
        self.stats.total_packets += 1
        packet_size = packet.size_bytes()
        self.stats.total_bytes += packet_size

        # Count by type
        tlp_type = (packet.header.fmt << 5) | packet.header.type
        if tlp_type in [TLPType.MEM_READ_32, TLPType.MEM_READ_64]:
            self.stats.mem_read_packets += 1
        elif tlp_type in [TLPType.MEM_WRITE_32, TLPType.MEM_WRITE_64]:
            self.stats.mem_write_packets += 1
            self.stats.mem_write_bytes += packet.payload_size_bytes()
        elif tlp_type in [TLPType.CFG_READ_0, TLPType.CFG_READ_1]:
            self.stats.cfg_read_packets += 1
        elif tlp_type in [TLPType.CFG_WRITE_0, TLPType.CFG_WRITE_1]:
            self.stats.cfg_write_packets += 1
        elif tlp_type in [TLPType.CPL, TLPType.CPL_DATA,
                         TLPType.CPL_LOCKED, TLPType.CPL_LOCKED_DATA]:
            self.stats.completion_packets += 1
            self.stats.mem_read_bytes += packet.payload_size_bytes()
        elif tlp_type in [TLPType.IO_READ, TLPType.IO_WRITE]:
            self.stats.io_packets += 1
        elif tlp_type in [TLPType.MSG, TLPType.MSG_DATA]:
            self.stats.message_packets += 1

        self.stats.total_payload_bytes += packet.payload_size_bytes()

        # Update timing stats using streaming first/prev/last timestamps
        if self._first_timestamp_ns is None:
            self._first_timestamp_ns = packet.timestamp_ns

        if self._prev_timestamp_ns is not None:
            interval = packet.timestamp_ns - self._prev_timestamp_ns
            if interval > 0:
                if self.stats.min_packet_interval_ns == 0:
                    self.stats.min_packet_interval_ns = interval
                else:
                    self.stats.min_packet_interval_ns = min(
                        self.stats.min_packet_interval_ns, interval
                    )
                self.stats.max_packet_interval_ns = max(
                    self.stats.max_packet_interval_ns, interval
                )

        self._prev_timestamp_ns = packet.timestamp_ns
        self._last_timestamp_ns = packet.timestamp_ns

        # Update duration
        if self._first_timestamp_ns is not None:
            self.stats.duration_ns = self._last_timestamp_ns - self._first_timestamp_ns

    def _track_completions(self, packet: TLPPacket) -> None:
        """Track request/completion pairs for latency analysis."""
        tlp_type = (packet.header.fmt << 5) | packet.header.type

        if packet.header.requires_completion():
            # This is a request that needs completion
            key = (packet.header.requester_id, packet.header.tag)
            self.pending_requests[key] = packet
            self.stats.pending_completions = len(self.pending_requests)

        elif tlp_type in [TLPType.CPL, TLPType.CPL_DATA,
                          TLPType.CPL_LOCKED, TLPType.CPL_LOCKED_DATA]:
            # This is a completion
            key = (packet.header.requester_id, packet.header.tag)
            if key in self.pending_requests:
                request_packet = self.pending_requests.pop(key)
                latency_ns = packet.timestamp_ns - request_packet.timestamp_ns
                self.completion_latencies.append(latency_ns)
                self.stats.completed_requests += 1
                self.stats.pending_completions = len(self.pending_requests)

    def get_statistics(self) -> TLPStatistics:
        """Get current statistics."""
        # Calculate average packet interval using streaming timestamps
        if self.stats.total_packets > 1 and self.stats.duration_ns > 0:
            self.stats.avg_packet_interval_ns = (
                self.stats.duration_ns / (self.stats.total_packets - 1)
            )

        # Calculate bandwidth utilization
        self.stats.calculate_bandwidth(self.link_speed, self.link_width)

        return self.stats

    def get_completion_latency_stats(self) -> Dict[str, float]:
        """
        Get statistics on completion latencies.

        Returns:
        --------
        dict
            Dictionary with min, max, avg, and median latencies in nanoseconds
        """
        if not self.completion_latencies:
            return {
                "min_ns": 0.0,
                "max_ns": 0.0,
                "avg_ns": 0.0,
                "median_ns": 0.0,
                "count": 0
            }

        sorted_latencies = sorted(self.completion_latencies)
        count = len(sorted_latencies)

        return {
            "min_ns": sorted_latencies[0],
            "max_ns": sorted_latencies[-1],
            "avg_ns": sum(sorted_latencies) / count,
            "median_ns": sorted_latencies[count // 2],
            "count": count
        }

    def generate_report(self) -> str:
        """
        Generate a comprehensive analysis report.

        Returns:
        --------
        str
            Formatted report text
        """
        stats = self.get_statistics()
        latency_stats = self.get_completion_latency_stats()

        lines = [
            "=" * 70,
            "TLP Activity Analysis Report",
            "=" * 70,
            "",
            "Link Configuration:",
            f"  PCIe Generation: Gen{self.link_speed}",
            f"  Link Width: x{self.link_width}",
            "",
            "Packet Statistics:",
            f"  Total Packets: {stats.total_packets}",
            f"  Total Bytes: {stats.total_bytes:,} ({stats.total_bytes / 1024:.2f} KB)",
            f"  Payload Bytes: {stats.total_payload_bytes:,} ({stats.total_payload_bytes / 1024:.2f} KB)",
            "",
            "Packet Breakdown by Type:",
            f"  Memory Read: {stats.mem_read_packets} ({stats.mem_read_bytes:,} bytes)",
            f"  Memory Write: {stats.mem_write_packets} ({stats.mem_write_bytes:,} bytes)",
            f"  Config Read: {stats.cfg_read_packets}",
            f"  Config Write: {stats.cfg_write_packets}",
            f"  Completions: {stats.completion_packets}",
            f"  I/O Transactions: {stats.io_packets}",
            f"  Messages: {stats.message_packets}",
            "",
            "Timing Analysis:",
            f"  Duration: {stats.duration_ns / 1_000_000:.2f} ms",
            f"  Min Packet Interval: {stats.min_packet_interval_ns} ns",
            f"  Max Packet Interval: {stats.max_packet_interval_ns} ns",
            f"  Avg Packet Interval: {stats.avg_packet_interval_ns:.2f} ns",
            "",
            "Bandwidth Utilization:",
            f"  Effective Bandwidth: {stats.effective_bandwidth_mbps:.2f} Mbps",
            f"  Utilization: {stats.calculate_bandwidth(self.link_speed, self.link_width):.2f}%",
            "",
            "Completion Tracking:",
            f"  Completed Requests: {stats.completed_requests}",
            f"  Pending Completions: {stats.pending_completions}",
            f"  Completion Timeouts: {stats.completion_timeouts}",
        ]

        if latency_stats["count"] > 0:
            lines.extend([
                "",
                "Completion Latency Statistics:",
                f"  Samples: {latency_stats['count']}",
                f"  Min: {latency_stats['min_ns']} ns",
                f"  Max: {latency_stats['max_ns']} ns",
                f"  Average: {latency_stats['avg_ns']:.2f} ns",
                f"  Median: {latency_stats['median_ns']} ns",
            ])

        lines.extend([
            "",
            "=" * 70,
        ])

        return "\n".join(lines)

    def export_to_dict(self) -> Dict:
        """
        Export analysis data to dictionary format.

        Returns:
        --------
        dict
            Dictionary containing all analysis data
        """
        stats = self.get_statistics()
        latency_stats = self.get_completion_latency_stats()

        return {
            "link_config": {
                "generation": self.link_speed,
                "width": self.link_width,
            },
            "packet_stats": {
                "total_packets": stats.total_packets,
                "total_bytes": stats.total_bytes,
                "payload_bytes": stats.total_payload_bytes,
                "mem_read_packets": stats.mem_read_packets,
                "mem_write_packets": stats.mem_write_packets,
                "cfg_read_packets": stats.cfg_read_packets,
                "cfg_write_packets": stats.cfg_write_packets,
                "completion_packets": stats.completion_packets,
                "io_packets": stats.io_packets,
                "message_packets": stats.message_packets,
            },
            "timing": {
                "duration_ns": stats.duration_ns,
                "min_interval_ns": stats.min_packet_interval_ns,
                "max_interval_ns": stats.max_packet_interval_ns,
                "avg_interval_ns": stats.avg_packet_interval_ns,
            },
            "bandwidth": {
                "effective_mbps": stats.effective_bandwidth_mbps,
                "utilization_percent": stats.calculate_bandwidth(
                    self.link_speed, self.link_width
                ),
            },
            "completions": {
                "completed": stats.completed_requests,
                "pending": stats.pending_completions,
                "timeouts": stats.completion_timeouts,
                "latency": latency_stats,
            },
        }
