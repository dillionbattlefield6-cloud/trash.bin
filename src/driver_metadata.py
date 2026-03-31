"""
Driver metadata — parse, validate, and manage driver version information.
"""

from __future__ import annotations

import json
import re
from pathlib import Path


_SEMVER_RE = re.compile(r"^\d+\.\d+\.\d+$")

_DEFAULT_META = {
    "name": "bruh3_dma",
    "version": "1.0.0",
    "description": "DMA firmware generator",
    "author": "",
    "license": "MIT",
}


class DriverMetadata:
    """Load, validate, and save driver metadata."""

    def __init__(self):
        self.data: dict = {}
        self.driver_dir: str = str(Path(__file__).resolve().parent.parent)
        self._meta_path: Path = Path(self.driver_dir) / "driver_meta.json"

    def load_default(self):
        """Load metadata from the default driver_meta.json, or use built-in defaults."""
        if self._meta_path.exists():
            raw = self._meta_path.read_text(encoding="utf-8")
            self.data = json.loads(raw)
        else:
            self.data = dict(_DEFAULT_META)
            self.save()

    def load_json(self, json_str: str):
        """Parse metadata from a JSON string and validate it."""
        self.data = json.loads(json_str)
        version = self.data.get("version", "")
        if not _SEMVER_RE.match(version):
            raise ValueError(
                f"Invalid version format: {version!r} (expected semver X.Y.Z)"
            )

    def save(self):
        """Persist current metadata to the default path."""
        self._meta_path.write_text(
            json.dumps(self.data, indent=2) + "\n",
            encoding="utf-8",
        )
