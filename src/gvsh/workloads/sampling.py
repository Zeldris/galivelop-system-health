"""Looks at the whole machine while a workload runs and gives the figures that a `Run` keeps. It launches nothing."""

from collections.abc import Callable
from typing import TypeVar

from gvsh import siblings
from gvsh.platforms import Platform, ReadError
from gvsh.workloads.model import Heat, Room, Unread

T = TypeVar("T")


class Sampler:
    """One run: look once before the launch and once after the end, with others between.

    `own` are the resources whose turn is the workload's, such as "gpu"; `app` is the name that holds them in gvrun,
    None when the command takes the turn by itself and its name is not known.

    What it cannot see of the others: a turn taken and left between two looks at them and, without `app`, another
    copy of the same application.
    """

    def __init__(self, platform: Platform, own: tuple[str, ...], app: str | None) -> None:
        self._platform = platform
        self._own = own
        self._app = app
        # As an ordered set: each failure once.
        self._unread: dict[Unread, None] = {}
        self._looks = 0
        self._memory_total: int | None = None
        self._memory_least: int | None = None
        self._swap_total: int | None = None
        self._swap_start: int | None = None
        self._swap_peak: int | None = None
        self._disks: dict[str, Room] = {}
        self._tmp: Room | None = None
        # Whether the room of /tmp was taken without knowing the quota.
        self._tmp_blind = False
        # By resource: first total, last one and how many.
        self._stalls: dict[str, tuple[int, int, int]] = {}
        self._fallen: set[str] = set()
        self._gpus: dict[str, list[int]] = {}
        # By source: chip, label, highest and limit.
        self._sensors: dict[str, tuple[str, str, float, float | None]] = {}
        self._turn_looks = 0
        self._others = False
        self._unsure = False
        self._holders: set[str] = set()

    def look(self) -> None:
        """One look at everything but the turns."""
        self._look_at_memory()
        self._look_at_stalls()
        self._look_at_gpus()
        self._look_at_disks()
        self._look_at_tmp()
        self._look_at_temperatures()
        self._looks += 1

    def look_at_turns(self) -> None:
        """One look at the turns of gvrun, apart because it takes about 0.2 s."""
        self._turn_looks += 1
        turns = self._read(lambda: siblings.turns(self._platform))
        if turns is None:
            self._unsure = True
            return
        for problem in turns.problems:
            self._fail(problem)
            self._unsure = True
        for resource in turns.resources:
            # A holder beyond a lowered capacity is not in `busy`.
            taken = max(resource.busy, len(resource.holders))
            if resource.name not in self._own:
                self._others |= taken > 0
            else:
                self._others |= taken > 1
                if self._app is None:
                    self._holders.update(resource.holders)
                    self._others |= len(self._holders) > 1
                else:
                    self._others |= any(holder != self._app for holder in resource.holders)
            self._unsure |= resource.unknown > 0 or resource.busy > len(resource.holders)

    def figures(self) -> dict[str, object]:
        """The arguments of `Run` that come from the machine."""
        alone = False if self._others else None if self._unsure or not self._turn_looks else True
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
                resource: last - first
                for resource, (first, last, count) in self._stalls.items()
                if count > 1 and resource not in self._fallen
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
        if self._looks == 0:
            self._swap_start = used

    def _look_at_stalls(self) -> None:
        for pressure in self._items(self._platform.pressure):
            first, last, count = self._stalls.get(pressure.resource, (pressure.some, pressure.some, 0))
            if pressure.some < last:
                self._fallen.add(pressure.resource)
            self._stalls[pressure.resource] = (first, pressure.some, count + 1)

    def _look_at_gpus(self) -> None:
        for use in self._items(self._platform.graphics_use):
            self._gpus.setdefault(use.card, []).append(use.percent)

    def _look_at_disks(self) -> None:
        for space in self._items(self._platform.disks):
            if not space.read_only:
                self._disks[space.target] = _room(self._disks.get(space.target), space.total, space.available)

    def _look_at_tmp(self) -> None:
        space = self._read(self._platform.temporary)
        blind = False
        try:
            quota = self._platform.temporary_quota()
        except ReadError as error:
            self._fail(error)
            quota, blind = None, True
        if space is None:
            return
        total, free = space.total, space.available
        if quota is not None:
            total = min(total, quota.limit)
            free = max(0, min(free, quota.limit - quota.used))
            # Against a room taken without the quota it would seem that the run filled it.
            if self._tmp_blind:
                self._tmp = None
        if self._tmp is None:
            self._tmp_blind = blind
        self._tmp = _room(self._tmp, total, free)

    def _look_at_temperatures(self) -> None:
        for sensor in self._items(self._platform.temperatures):
            chip, label, highest, limit = self._sensors.get(
                sensor.source, (sensor.chip, sensor.label, sensor.celsius, None)
            )
            limit = sensor.critical if limit is None else limit
            self._sensors[sensor.source] = (chip, label, max(highest, sensor.celsius), limit)


def _room(seen: Room | None, total: int, free: int) -> Room:
    if seen is None:
        return Room(total, free, free)
    return seen._replace(least_free=min(seen.least_free, free))
