"""Installed package version helper without importing CLI or surface modules."""

from __future__ import annotations

import os
import sys
from functools import lru_cache


def _read_dist_info_version() -> str | None:
    seen: set[str] = set()
    for entry in sys.path:
        if not entry or entry in seen:
            continue
        seen.add(entry)
        try:
            with os.scandir(entry) as it:
                for item in it:
                    lower = item.name.lower()
                    if not (lower.startswith("mosscode-") and lower.endswith(".dist-info")):
                        continue
                    meta_path = os.path.join(item.path, "METADATA")
                    try:
                        with open(meta_path, encoding="utf-8", errors="replace") as handle:
                            found_name = False
                            found_version: str | None = None
                            for line in handle:
                                if line in ("\n", "\r\n"):
                                    break
                                if line.startswith("Name: "):
                                    found_name = line[6:].strip().lower() == "mosscode"
                                elif line.startswith("Version: "):
                                    found_version = line[9:].strip()
                                if found_name and found_version:
                                    return found_version
                    except OSError:
                        continue
        except OSError:
            continue
    return None


@lru_cache(maxsize=1)
def version() -> str:
    fast = _read_dist_info_version()
    if fast:
        return fast
    from importlib.metadata import PackageNotFoundError
    from importlib.metadata import version as _installed_version

    try:
        return _installed_version("mosscode")
    except PackageNotFoundError:
        return "0+unknown"
