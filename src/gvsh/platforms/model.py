"""Types of the platform context: what a machine answers, whatever adapter reads it.

Values here are codes and raw data for the later layers: nothing is translated and nothing is a sentence for a person.
"""

from collections.abc import Mapping, Sequence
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
    """`source` (a path as seen on the machine, or a command) could not be read, for `reason`."""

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
    """The operating system; rolling distributions have no version. In every type, `source` is where it was read."""

    id: str
    name: str
    version: str | None
    variant: str | None
    build: str | None
    source: str


@dataclass(frozen=True)
class Kernel:
    """The running kernel."""

    release: str
    source: str


@dataclass(frozen=True)
class Memory:
    """All in bytes. A machine without swap has `swap_total` 0."""

    total: int
    available: int
    swap_total: int
    swap_free: int
    source: str


@dataclass(frozen=True)
class Pressure:
    """How long tasks have stalled waiting for "cpu", "io" or "memory", in microseconds since the boot.

    `some` is the time in which at least one task waited; `full`, all of them at once, None where the kernel does
    not give it.
    """

    resource: str
    some: int
    full: int | None
    source: str


@dataclass(frozen=True)
class GraphicsUse:
    """How busy one GPU is now; `card` is the kernel's name for it, such as "card0"."""

    card: str
    percent: int
    source: str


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
class Space:
    """The room of the filesystem that holds `target`, in bytes; `available` is what a user can still write.

    A filesystem that does not count inodes, such as btrfs, has `inodes_total` 0. `read_only` says that it cannot
    be written; for a disk, at none of its visible mounts.
    """

    target: str
    total: int
    used: int
    available: int
    inodes_total: int
    inodes_available: int
    read_only: bool


@dataclass(frozen=True)
class Place:
    """Where a directory is or would be made: `path` is the real one of it, or of its nearest existing ancestor.

    `exists` says whether the directory itself is there, and `room` is that of the filesystem of `path`.
    """

    path: str
    exists: bool
    room: Space


@dataclass(frozen=True)
class Quota:
    """What this user may use of the filesystem that holds `target`, and what they use, in bytes."""

    target: str
    limit: int
    used: int


@dataclass(frozen=True)
class Temperature:
    """One temperature sensor; `critical` is None when the chip does not give it."""

    chip: str
    label: str
    celsius: float
    critical: float | None
    source: str


@dataclass(frozen=True)
class Battery:
    """A battery of the machine itself. `health_percent` is full capacity against design capacity."""

    name: str
    status: str
    percent: int | None
    health_percent: float | None
    source: str


@dataclass(frozen=True)
class FailedUnits:
    """The units that failed, often none, of one systemd manager: "system" or "user"."""

    manager: str
    names: tuple[str, ...]
    source: str


@dataclass(frozen=True)
class Folder:
    """One directory, without what its subdirectories hold.

    `size` is what the directory and its files take on the disk, in bytes. A file with several names is not in it
    but in `links`, as (what identifies the file, its bytes), so that it can be counted once. `files` are the names
    of the regular ones, and `folders` those of the directories; symbolic links are in neither. `unread` counts the
    entries that could not be asked.
    """

    size: int
    folders: tuple[str, ...]
    files: tuple[str, ...]
    links: tuple[tuple[tuple[int, int], int], ...]
    unread: int = 0


@dataclass(frozen=True)
class ContainerUsage:
    """What a container engine keeps of one kind: "images", "containers" or "volumes".

    `active` of the `count` are in use; `unused` is the part of `size` that no container, or no running one, needs.
    """

    engine: str
    kind: str
    count: int
    active: int
    size: int
    unused: int


class Platform(Protocol):
    """A machine. Each call reads it again; nothing is written or sent, and only commands that read are launched."""

    name: str

    def capabilities(self) -> Mapping[Capability, Answer]:
        """An answer for every Capability."""

    def layers(self) -> Mapping[Layer, Answer]:
        """The layers this machine has, each with whether a change there survives a system update.

        A layer the machine does not have is absent; one it could not be found out about is UNKNOWN.
        Surviving is not permission: nothing is installed in rootfs.
        """

    def system(self) -> System:
        """The operating system; raises ReadError."""

    def kernel(self) -> Kernel:
        """The running kernel; raises ReadError."""

    def memory(self) -> Memory:
        """Memory and swap; raises ReadError."""

    def pressure(self) -> Listing[Pressure]:
        """The stall totals by resource, cumulative: subtract two calls. Empty on a kernel that does not count them."""

    def graphics_use(self) -> Listing[GraphicsUse]:
        """The percentage of each GPU whose driver gives it; one that does not is absent, not idle."""

    def mounts(self) -> tuple[Mount, ...]:
        """The visible mounts, in the kernel's order: none that another one covers. Raises ReadError."""

    def disks(self) -> Listing[Space]:
        """The mounted disks, each once however many times it is mounted, `/` first; raises ReadError."""

    def temporary(self) -> Space:
        """The room where temporary files go; raises ReadError."""

    def temporary_quota(self) -> Quota | None:
        """This user's quota where temporary files go, None without one; raises ReadError."""

    def home(self) -> str:
        """This user's directory, without symbolic links; raises ReadError."""

    def folder(self, path: str) -> Folder:
        """What is right in a directory; raises ReadError, also when it is a symbolic link (MISSING)."""

    def text(self, path: str) -> str:
        """A small text file; raises ReadError."""

    def output(self, command: Sequence[str], seconds: int) -> str:
        """What a command prints, which must be one that only reads; raises ReadError, MISSING if it is not here."""

    def program(self, name: str, places: Sequence[str] = ()) -> str | None:
        """The executable `name` in PATH or else in `places`, None if in none; raises ReadError."""

    def place(self, path: str) -> Place:
        """The room for a directory, there or not; raises ReadError, MISSING through a link that leads nowhere."""

    def listening(self, port: int) -> bool:
        """Whether something listens on this TCP port of the machine; raises ReadError. Nothing is connected to."""

    def boxes(self) -> tuple[str, ...]:
        """The names of this user's containers, running or not; raises ReadError."""

    def unmounted_cards(self) -> Listing[str]:
        """The microSD slots without a mounted card, in it or not; raises ReadError."""

    def container_usage(self) -> Listing[ContainerUsage]:
        """What this user's containers take, by kind; empty without an engine that has kept anything."""

    def temperatures(self) -> Listing[Temperature]:
        """The temperature sensors, by chip and number."""

    def batteries(self) -> Listing[Battery]:
        """The machine's own batteries, not those of its peripherals."""

    def failed_units(self) -> Listing[FailedUnits]:
        """The failed systemd units: one item for the machine and one for this user."""
