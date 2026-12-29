"""What a repo asks of the machine, and what was found of it."""

from enum import Enum
from typing import NamedTuple

from gvsh.platforms import ReadError


class Kind(str, Enum):
    TOOL = "tool"
    SPACE = "space"
    SERVICE = "service"


class Use(str, Enum):
    """What the repo needs it for; `extra` is optional."""

    RUN = "run"
    BUILD = "build"
    CHECK = "check"
    EXTRA = "extra"


class Status(str, Enum):
    MET = "met"
    MISSING = "missing"
    UNKNOWN = "unknown"


class Why(str, Enum):
    """Why it is missing (the first four) or unknown (the rest)."""

    ABSENT = "absent"
    VERSION = "version"
    ROOM = "room"
    SILENT = "silent"
    UNREAD = "unread"
    BOXED = "boxed"
    NO_VERSION = "no-version"


class Need(NamedTuple):
    """`name` is that of a tool or a service, or the folder where room is asked. `source` is the file of the repo
    that says so, if it can be told."""

    kind: Kind
    name: str
    use: Use
    version: str | None = None
    bytes: int | None = None
    box: str | None = None
    folders: tuple[str, ...] = ()
    source: str | None = None


class Found(NamedTuple):
    """What is there: a program or a folder that does the job, and its version if it was read."""

    path: str
    version: str | None = None


class Result(NamedTuple):
    """A need against the machine. `there` is, for room, the bytes there are: those in the folder and the free ones.

    `problem` is what could not be read, when that is why.
    """

    need: Need
    status: Status
    why: Why | None = None
    found: Found | None = None
    problem: ReadError | None = None
    there: int | None = None
