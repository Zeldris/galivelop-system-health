"""Looks at the whole machine while a workload runs and gives the figures that a `Run` keeps. It launches nothing."""

from collections.abc import Callable
from typing import TypeVar

from gvsh import siblings
from gvsh.platforms import Platform, ReadError
from gvsh.workloads.model import Heat, Room, Unread

T = TypeVar("T")


class Sampler:
    """One run: `start` once before the launch, `look` and `look_at_turns` during it and `finish` once after the end.

    `own` are the resources whose turn is the workload's, such as "gpu"; `app` is the name that holds them in gvrun,
    None when the command takes the turn by itself and its name is not known. Then one busy slot without a name on
    one of `own` is taken as the workload's: some take the lock without writing who they are.

    What it cannot see of the others: a turn taken and left between two looks at them and, without `app`, somebody
    else that takes turns alternately with ours and gives no name, or the same one.
    """

    def __init__(self, platform: Platform, own: tuple[str, ...], app: str | None) -> None:
        self._platform = platform
        self._own = own
        self._app = app
        # As an ordered set: each failure once.
        self._unread: dict[Unread, None] = {}
        self._memory_total: int | None = None
        self._memory_least: int | None = None
        self._swap_total: int | None = None
        self._swap_start: int | None = None
        self._swap_peak: int | None = None
        self._disks: dict[str, Room] = {}
        self._tmp: Room | None = None
        # Whether `start` could not read them: what is first seen later has no known start.
        self._disks_blind = False
        self._tmp_blind = False
        # The stall totals by resource: at `start`, the last one seen and at `finish`.
        self._stalls_start: dict[str, int] = {}
        self._stalls_last: dict[str, int] = {}
        self._stalls_end: dict[str, int] = {}
        self._fallen: set[str] = set()
        self._gpus: dict[str, list[int]] = {}
        # By source: chip, label, highest and limit.
        self._sensors: dict[str, tuple[str, str, float, float | None]] = {}
        # Whether `start` could read the turns, and how many looks at the turns during the run counted.
        self._started = False
        self._turn_looks = 0
        self._others = False
        self._unsure = False
        self._holders: set[str] = set()

    def start(self) -> None:
        """The machine and the turns before the launch: ours is not taken yet, so any taken one is somebody else's."""
        self._stalls_start = self._look_at_machine(starting=True)
        if self._memory_total is not None:
            self._swap_start = self._swap_peak
        turns = self._read(lambda: siblings.turns(self._platform))
        if turns is None:
            return
        self._started = True
        self._note_doubts(turns)
        self._others |= any(resource.busy or resource.holders for resource in turns.resources)

    def look(self) -> None:
        """One look at the machine during the run."""
        self._look_at_machine()
        for use in self._items(self._platform.graphics_use):
            self._gpus.setdefault(use.card, []).append(use.percent)

    def look_at_turns(self, running: Callable[[], bool]) -> None:
        """One look at the turns of gvrun during the run, apart because it runs a command (see `siblings.TURNS`).

        It counts only if `running` still says so after reading them: once the command ends, its turn may be
        somebody else's.
        """
        try:
            turns = siblings.turns(self._platform)
        except ReadError as error:
            if running():
                self._fail(error)
                self._unsure = True
            return
        if not running():
            return
        self._turn_looks += 1
        self._note_doubts(turns)
        for resource in turns.resources:
            # A holder beyond a lowered capacity is not in `busy`.
            taken = max(resource.busy, len(resource.holders))
            if resource.name not in self._own:
                self._others |= taken > 0
                continue
            self._others |= taken > 1
            if self._app is None:
                self._holders.update(resource.holders)
                self._others |= len(self._holders) > 1
            else:
                self._others |= any(holder != self._app for holder in resource.holders)
                self._unsure |= resource.busy > len(resource.holders)

    def finish(self) -> None:
        """The machine after the end."""
        self._stalls_end = self._look_at_machine()

    def _note_doubts(self, turns: siblings.Turns) -> None:
        """Notes what of the turns could not be told or read."""
        for problem in turns.problems:
            self._fail(problem)
        self._unsure |= bool(turns.problems) or any(resource.unknown for resource in turns.resources)
        self._unsure |= not set(self._own) <= {resource.name for resource in turns.resources}

    def _look_at_machine(self, starting: bool = False) -> dict[str, int]:
        """Everything that is kept from every look; gives the stall totals of this one."""
        self._look_at_memory()
        stalls = self._look_at_stalls()
        self._look_at_disks(starting)
        self._look_at_tmp(starting)
        self._look_at_temperatures()
        return stalls

    def figures(self) -> dict[str, object]:
        """The arguments of `Run` that come from the machine."""
        told = self._started and self._turn_looks and not self._unsure
        alone = False if self._others else True if told else None
        return {
            "alone": alone,
            "memory_total": self._memory_total,
            "memory_least": self._memory_least,
            "swap_total": self._swap_total,
            "swap_start": self._swap_start,
            "swap_peak": self._swap_peak,
            "disks": dict(self._disks),
            "tmp": self._tmp,
            "stalled": {
                resource: self._stalls_end[resource] - first
                for resource, first in self._stalls_start.items()
                if resource in self._stalls_end and resource not in self._fallen
            },
            "gpus": {card: sum(percents) / len(percents) for card, percents in self._gpus.items()},
            "temperatures": self._temperatures(),
            "unread": tuple(self._unread),
        }

    def _temperatures(self) -> dict[str, Heat]:
        names = [f"{chip} {label}" for chip, label, _, _ in self._sensors.values()]
        found = {}
        for name, (source, (_, _, highest, limit)) in zip(names, self._sensors.items()):
            key = f"{name} ({source})" if names.count(name) > 1 else name
            found[key] = Heat(highest, limit)
        return found

    def _fail(self, error: ReadError) -> None:
        self._unread[Unread(error.source, error.reason)] = None

    def _read(self, reading: Callable[[], T]) -> T | None:
        try:
            return reading()
        except ReadError as error:
            self._fail(error)
            return None

    def _items(self, reading):
        """Those of a Listing, noting what it could not read."""
        listing = self._read(reading)
        if listing is None:
            return ()
        for problem in listing.problems:
            self._fail(problem)
        return listing.items

    def _look_at_memory(self) -> None:
        memory = self._read(self._platform.memory)
        if memory is None:
            return
        used = memory.swap_total - memory.swap_free
        if self._memory_total is None:
            self._memory_total = memory.total
            self._memory_least = memory.available
            self._swap_total = memory.swap_total
            self._swap_peak = used
        else:
            self._memory_least = min(self._memory_least, memory.available)
            self._swap_peak = max(self._swap_peak, used)

    def _look_at_stalls(self) -> dict[str, int]:
        found = {}
        for pressure in self._items(self._platform.pressure):
            if pressure.some < self._stalls_last.get(pressure.resource, 0):
                self._fallen.add(pressure.resource)
            self._stalls_last[pressure.resource] = found[pressure.resource] = pressure.some
        return found

    def _look_at_disks(self, starting: bool) -> None:
        listing = self._read(self._platform.disks)
        problems = () if listing is None else listing.problems
        for problem in problems:
            self._fail(problem)
        for space in () if listing is None else listing.items:
            if not space.read_only:
                seen = self._disks.get(space.target)
                self._disks[space.target] = _room(seen, space.total, space.available, self._disks_blind)
        if starting and (listing is None or problems):
            self._disks_blind = True

    def _look_at_tmp(self, starting: bool) -> None:
        space = self._read(self._platform.temporary)
        quota, failed = None, False
        try:
            quota = self._platform.temporary_quota()
        except ReadError as error:
            self._fail(error)
            failed = True
        # Without the quota, the room of the whole filesystem would pass for that of this user.
        if space is None or failed:
            self._tmp_blind |= starting
            return
        total, free = space.total, space.available
        if quota is not None:
            total = min(total, quota.limit)
            free = max(0, min(free, quota.limit - quota.used))
        self._tmp = _room(self._tmp, total, free, self._tmp_blind)

    def _look_at_temperatures(self) -> None:
        for sensor in self._items(self._platform.temperatures):
            chip, label, highest, limit = self._sensors.get(
                sensor.source, (sensor.chip, sensor.label, sensor.celsius, None)
            )
            limit = sensor.critical if limit is None else limit
            self._sensors[sensor.source] = (chip, label, max(highest, sensor.celsius), limit)


def _room(seen: Room | None, total: int, free: int, blind: bool) -> Room:
    if seen is None:
        return Room(total, None if blind else free, free)
    return seen._replace(least_free=min(seen.least_free, free))
