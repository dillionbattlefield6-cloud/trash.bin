"""
PCIe Extended Capability Register definitions.

Provides dataclass-style representations of PCIe extended capability
structures for AER, PCIe, MSI-X, ATS, and PASID.
"""

from __future__ import annotations
from dataclasses import dataclass, field


@dataclass
class AERRootControl:
    """AER Root Error Command register."""
    correctable_error_enable: bool = False
    non_fatal_error_enable: bool = False
    fatal_error_enable: bool = False


@dataclass
class AERRootStatus:
    """AER Root Error Status register."""
    err_cor_received: bool = False
    multi_err_cor_received: bool = False
    err_fatal_nonfatal_received: bool = False


@dataclass
class AERCapability:
    """Advanced Error Reporting capability."""
    id: int = 0x0001
    next: int = 0x0000
    ereg: AERRootControl = field(default_factory=AERRootControl)
    cpr: int = 0
    usable: bool = True


@dataclass
class PCIExpressControl:
    """PCIe Device Control register."""
    correctable_error_reporting: bool = False
    non_fatal_error_reporting: bool = False
    fatal_error_reporting: bool = False
    relaxed_ordering: bool = True
    max_payload_size: int = 0
    max_read_request_size: int = 2


@dataclass
class PCIExpressCapability:
    """PCI Express capability."""
    id: int = 0x000A
    next: int = 0x0000
    lcap: int = 0
    lctl: int = 0
    lsts: int = 0


@dataclass
class MSIXXControl:
    """MSI-X Message Control register."""
    table_size: int = 0
    function_mask: bool = False
    enable: bool = False


@dataclass
class MSIXXCapability:
    """MSI-X capability."""
    id: int = 0x000B
    next: int = 0x0000
    msg_ctrl: MSIXXControl = field(default_factory=MSIXXControl)
    legacy_vec: int = 0


@dataclass
class ATSControl:
    """ATS Control register."""
    enable: bool = False
    smallest_translation_unit: int = 0


@dataclass
class ATSCapability:
    """Address Translation Services capability."""
    id: int = 0x000C
    next: int = 0x0000
    control: ATSControl = field(default_factory=ATSControl)


@dataclass
class PASIDControl:
    """PASID Control register."""
    enable: bool = False
    execute_permission_supported: bool = False
    privileged_mode_supported: bool = False


@dataclass
class PASIDCapability:
    """Process Address Space ID capability."""
    id: int = 0x000D
    next: int = 0x0000
    control: PASIDControl = field(default_factory=PASIDControl)
