"""
Minimal ACPI device node abstraction for PCIe device enumeration testing.
"""

from __future__ import annotations

from typing import Any, Dict, Optional


# ACPI path identifiers
AC_PID = "/PCI@0"
AC_DEV = "ACMEDevice@1"


class ACPIDeviceNode:
    """Represents a single ACPI device node on the PCI bus."""

    _VALID_SIGNATURES = {b"VIP"}

    def __init__(
        self,
        parent_path: str,
        device_name: str,
        *,
        signature: bytes = b"VIP",
        properties: Optional[Dict[str, Any]] = None,
    ):
        if signature not in self._VALID_SIGNATURES:
            raise ValueError(
                f"Invalid ACPI signature {signature!r}; "
                f"expected one of {self._VALID_SIGNATURES}"
            )
        self.signature: bytes = signature
        self.length: int = 36
        self.path: str = f"{parent_path}/{device_name}"
        self.properties: Dict[str, Any] = dict(properties) if properties else {}

    def to_dict(self) -> Dict[str, Any]:
        """Serialize to dict, excluding private (underscore-prefixed) properties."""
        d: Dict[str, Any] = {
            "signature": self.signature.decode(),
            "length": self.length,
            "path": self.path,
        }
        for k, v in self.properties.items():
            if not k.startswith("_"):
                d[k] = v
        return d
