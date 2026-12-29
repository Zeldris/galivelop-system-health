"""The machine, behind one interface: the other contexts use this and never an adapter or /sys."""

from collections.abc import Mapping
from pathlib import Path

from gvsh.platforms.host import Host
from gvsh.platforms.linux import Linux
from gvsh.platforms.model import (
    Answer,
    Battery,
    Capability,
    ContainerUsage,
    FailedUnits,
    Folder,
    GraphicsUse,
    Kernel,
    Layer,
    Listing,
    Memory,
    Mount,
    Place,
    Platform,
    Pressure,
    Quota,
    ReadError,
    Reason,
    Space,
    System,
    Temperature,
)
from gvsh.platforms.steamos import SteamOS

__all__ = [
    "Answer",
    "Battery",
    "Capability",
    "ContainerUsage",
    "FailedUnits",
    "Folder",
    "GraphicsUse",
    "Kernel",
    "Layer",
    "Listing",
    "Memory",
    "Mount",
    "Place",
    "Platform",
    "Pressure",
    "Quota",
    "ReadError",
    "Reason",
    "Space",
    "System",
    "Temperature",
    "detect",
]


def detect(
    root: Path = Path("/"), environ: Mapping[str, str] | None = None, host: Host | None = None
) -> Platform:
    """The adapter for the machine at `root`; `environ` (os.environ) is used for PATH and HOME only.

    `host` answers what is not in a file; by default, the running machine.

    If os-release cannot be read it is a plain Linux, whose `system()` reports the failure.
    """
    linux = Linux(root, environ, host)
    try:
        distribution = linux.system_id()
    except ReadError:
        return linux
    return SteamOS(root, environ, host) if distribution == SteamOS.name else linux
