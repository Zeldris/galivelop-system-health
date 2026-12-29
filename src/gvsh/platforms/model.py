"""Types of the platform context: what a machine answers, whatever adapter reads it.

Values here are codes and raw data for the later layers: nothing is translated and nothing is a sentence for a person.
"""

from collections.abc import Mapping
from dataclasses import dataclass
from enum import Enum
from typing import Generic, Protocol, TypeVar

T = TypeVar("T")


class Answer(str, Enum):
    """Yes, no, or it could not be found out. It has no truth value: compare it."""

    YES = "yes"
    NO = "no"
    UNKNOWN = "unknown"

    def __bool__(self) -> bool:
        raise TypeError("an Answer has no truth value (UNKNOWN is neither): compare it, e.g. `is Answer.YES`")


class Capability(str, Enum):
    """Something a machine offers or not."""

    BATTERY = "battery"
    TEMPERATURE = "temperature"
    MICROSD = "microsd"
    POWER_CONTROL = "power-control"
    STEAM = "steam"
    SYSTEMD = "systemd"
    FLATPAK = "flatpak"
    CONTAINERS = "containers"


class Layer(str, Enum):
    """Where a change lives."""

    HOME = "home"
    FLATPAK = "flatpak"
    BOX = "box"
    ETC_KEPT = "etc-kept"
    ROOTFS = "rootfs"
    FIRMWARE = "firmware"


class Reason(str, Enum):
    """Why something could not be read. FAILED also covers a sensor that declares a fault."""

    MISSING = "missing"
    DENIED = "denied"
    MALFORMED = "malformed"
    FAILED = "failed"


class ReadError(Exception):
    """`source` (a path as seen on the machine) could not be read, for `reason`."""

    def __init__(self, source: str, reason: Reason) -> None:
        super().__init__(source, reason)
        self.source = source
        self.reason = reason


@dataclass(frozen=True)
class Listing(Generic[T]):
    """What could be read of several things, and what could not."""

    items: tuple[T, ...]
    problems: tuple[ReadError, ...] = ()


@dataclass(frozen=True)
class System:
    """The operating system; rolling distributions have no version."""

    id: str
    name: str
    version: str | None
    variant: str | None
    build: str | None
    kernel: str


@dataclass(frozen=True)
class Memory:
    """All in bytes. A machine without swap has `swap_total` 0."""

    total: int
    available: int
    swap_total: int
    swap_free: int


@dataclass(frozen=True)
class Mount:
    """A mounted filesystem. `subtree` is the directory of the filesystem that is mounted at `target`."""

    target: str
    source: str
    fstype: str
    device: str
    subtree: str
    read_only: bool


@dataclass(frozen=True)
class Temperature:
    """One temperature sensor; `critical` is None when the chip does not give it."""

    chip: str
    label: str
    celsius: float
    critical: float | None


@dataclass(frozen=True)
class Battery:
    """A battery of the machine itself. `health_percent` is full capacity against design capacity."""

    name: str
    status: str
    percent: int | None
    health_percent: float | None


class Platform(Protocol):
    """A machine. Each call reads it again; nothing is written, launched or sent."""

    name: str

    def capabilities(self) -> Mapping[Capability, Answer]:
        """An answer for every Capability."""

    def layers(self) -> Mapping[Layer, Answer]:
        """The layers this machine has, each with whether a change there survives a system update.

        A layer the machine does not have is absent; one it could not be found out about is UNKNOWN.
        Surviving is not permission: nothing is installed in rootfs.
        """

    def system(self) -> System:
        """The operating system and kernel; raises ReadError."""

    def memory(self) -> Memory:
        """Memory and swap; raises ReadError."""

    def mounts(self) -> tuple[Mount, ...]:
        """Mounts in the kernel's order: when a target repeats, the last one is the visible one. Raises ReadError."""

    def temperatures(self) -> Listing[Temperature]:
        """The temperature sensors, by chip and number."""

    def batteries(self) -> Listing[Battery]:
        """The machine's own batteries, not those of its peripherals."""
