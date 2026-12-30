"""The heavy task of a repo, one measured execution of it and what limits it. Plain data."""

from collections.abc import Iterable, Mapping
from enum import Enum
from types import MappingProxyType
from typing import NamedTuple

from gvsh.platforms import Reason

_NOTHING: Mapping = MappingProxyType({})


class NoWorkload(str, Enum):
    """Why a repo has no heavy task."""

    TESTS_ONLY = "tests-only"
    PLANNED = "planned"


class Caution(str, Enum):
    """What the person has to know before saying yes to a run."""

    DRAINS_QUEUE = "drains-queue"  # it also does what was already queued


class Bottleneck(str, Enum):
    MEMORY = "memory"
    DISK = "disk"
    TMP = "tmp"
    GPU = "gpu"
    CPU = "cpu"
    TEMPERATURE = "temperature"
    TOOL = "tool"


class Config(NamedTuple):
    """A config file that gvsh makes in `{out}`: the JSON of the file `base` with the keys of `set` replaced. The
    environment variable `variable` gets its path.
    """

    base: str
    set: Mapping[str, str | None]
    variable: str


class Workload(NamedTuple):
    """In `command`, `before`, `environment`, `config` and `changes`, `{out}` is a new folder that gvsh creates and
    deletes, and `{name}`, for each of `values`, is what the person supplies.

    `before` are run first and not measured. gvsh takes `turn` from gvrun around the command; `own_turn` the command
    takes by itself, so it must not be wrapped: it would wait for its own lock. `fresh` says that no leftovers of
    before count, because its output goes to `{out}`; false does not say that it resumes. `changes` are the paths,
    of the repo or under `~`, that it alters besides its normal output. `source` is the file of the repo that the
    command was taken from, which need not contain it literally; None if the repo is private.
    """

    command: tuple[str, ...]
    before: tuple[tuple[str, ...], ...] = ()
    environment: Mapping[str, str] = _NOTHING
    turn: tuple[str, ...] = ()
    own_turn: tuple[str, ...] = ()
    values: tuple[str, ...] = ()
    fresh: bool = False
    changes: tuple[str, ...] = ()
    config: Config | None = None
    warnings: tuple[Caution, ...] = ()
    source: str | None = None


class Room(NamedTuple):
    """Of a filesystem, in bytes: its size, what was free at the start, None if it could not be read then, and the
    least that was free.
    """

    total: int
    start_free: int | None
    least_free: int


class Heat(NamedTuple):
    """The highest temperature of a sensor, in Celsius, and its own limit if it is known."""

    highest: float
    limit: float | None = None


class Unread(NamedTuple):
    """A reading that failed."""

    source: str
    reason: Reason


class Run(NamedTuple):
    """One measured execution; `start` is ISO 8601 in UTC (see clock.py). What could not be read is None or absent,
    never 0. `alone` says that nobody else had a turn, and is None if it could not be told.

    Sizes are bytes. `disks` go by mount point; `stalled` are the microseconds of `some` that passed during the run,
    by resource ("cpu", "io", "memory"); `gpus` are the mean percent of each card; `temperatures` go by sensor.
    `values` are those the person supplied: they stay in the local state, never in the repo.
    """

    repo: str
    start: str
    seconds: float
    exit_code: int
    timed_out: bool
    alone: bool | None
    fresh: bool
    memory_total: int | None = None
    memory_least: int | None = None
    swap_total: int | None = None
    swap_start: int | None = None
    swap_peak: int | None = None
    disks: Mapping[str, Room] = _NOTHING
    tmp: Room | None = None
    stalled: Mapping[str, int] = _NOTHING
    gpus: Mapping[str, float] = _NOTHING
    temperatures: Mapping[str, Heat] = _NOTHING
    unread: tuple[Unread, ...] = ()
    values: Mapping[str, str] = _NOTHING

    @property
    def valid(self) -> bool:
        """Whether it can be a baseline."""
        return self.exit_code == 0 and not self.timed_out and self.alone is True


def baseline(runs: Iterable[Run], repo: str, values: Mapping[str, str]) -> Run | None:
    """The first valid one of the runs of `repo` with those `values`, given oldest first."""
    return next((run for run in runs if run.valid and run.repo == repo and run.values == values), None)
