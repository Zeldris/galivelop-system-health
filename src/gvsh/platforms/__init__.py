"""The machine, behind one interface: the other contexts use this and never an adapter or /sys."""

from collections.abc import Mapping
from pathlib import Path

from gvsh.platforms.linux import Linux
from gvsh.platforms.model import (
    Answer,
    Battery,
    Capability,
    Layer,
    Listing,
    Memory,
    Mount,
    Platform,
    ReadError,
    Reason,
    System,
    Temperature,
)
from gvsh.platforms.steamos import SteamOS

__all__ = [
    "Answer",
    "Battery",
    "Capability",
    "Layer",
    "Listing",
    "Memory",
    "Mount",
    "Platform",
    "ReadError",
    "Reason",
    "System",
    "Temperature",
    "detect",
]


def detect(root: Path = Path("/"), environ: Mapping[str, str] | None = None) -> Platform:
    """The adapter for the machine at `root`; `environ` (os.environ) is used for PATH and HOME only.

    If os-release cannot be read it is a plain Linux, whose `system()` reports the failure.
    """
    linux = Linux(root, environ)
    try:
        distribution = linux.system_id()
    except ReadError:
        return linux
    return SteamOS(root, environ) if distribution == SteamOS.name else linux
