"""What rules compare: each metric turns the readings of one probe into numbers with the readings that prove them."""

from collections import Counter
from collections.abc import Callable, Iterable, Iterator
from dataclasses import dataclass
from enum import Enum

from gvsh.diagnosis.reading import Reading, Unit


@dataclass(frozen=True)
class Group:
    """How many things of one kind there are."""

    name: str
    count: int


class Unjudged(str, Enum):
    """Why what was read cannot be judged, in the order in which it is told."""

    NO_LIMIT = "no-limit"
    READ_ONLY = "read-only"
    NO_ROOM = "no-room"
    NO_DESIGN_CAPACITY = "no-design-capacity"


@dataclass(frozen=True)
class Measured:
    """A number to compare, or None, with `why`, if the machine does not give what it takes to judge the readings.

    `available` is the room left in bytes, when the metric is about room; `groups` is what a count is made of,
    the ones to name first.
    """

    value: float | None
    readings: tuple[Reading, ...]
    subject: str | None = None
    available: int | None = None
    groups: tuple[Group, ...] = ()
    why: Unjudged | None = None


@dataclass(frozen=True)
class Metric:
    """`measure` takes readings with a value, all of one probe. `high_is_bad` says which side of a threshold is."""

    unit: Unit
    high_is_bad: bool
    measure: Callable[[Iterable[Reading]], Iterator[Measured]]


def _subjects(readings: Iterable[Reading]) -> Iterator[dict[str, Reading]]:
    """The readings of each subject by quantity. Equal subjects, such as two NVMe drives, differ in source."""
    found: dict[tuple[str | None, str | None], dict[str, Reading]] = {}
    for reading in readings:
        found.setdefault((reading.subject, reading.source), {})[reading.quantity] = reading
    yield from found.values()


def _space_used(readings: Iterable[Reading]) -> Iterator[Measured]:
    """The fullest of the filesystem and the quota, and the room that both leave.

    What cannot be written is as full as whoever made it wanted. The percentage is that of `df`: it leaves out the
    blocks reserved for root.
    """
    for found in _subjects(readings):
        access = found.get("access")
        if access and access.value == "read-only":
            yield Measured(None, (access,), access.subject, why=Unjudged.READ_ONLY)
            continue
        # (used, available) and the two readings that say so.
        pairs: list[tuple[int, int, tuple[Reading, Reading]]] = []
        if "used" in found and "available" in found:
            used, available = found["used"], found["available"]
            pairs.append((used.value, available.value, (used, available)))
        if "quota-limit" in found and "quota-used" in found:
            limit, used = found["quota-limit"], found["quota-used"]
            pairs.append((used.value, max(limit.value - used.value, 0), (limit, used)))
        if not pairs:
            continue
        # A pair that adds up to nothing measures nothing: it neither fills nor leaves room.
        rooms = [pair for pair in pairs if pair[0] + pair[1]]
        proof = tuple(reading for _, _, readings in rooms or pairs for reading in readings)
        if not rooms:
            yield Measured(None, proof, proof[0].subject, why=Unjudged.NO_ROOM)
            continue
        percentage = max(100 * used / (used + available) for used, available, _ in rooms)
        yield Measured(percentage, proof, proof[0].subject, min(available for _, available, _ in rooms))


def _inodes_used(readings: Iterable[Reading]) -> Iterator[Measured]:
    for found in _subjects(readings):
        if "access" in found and found["access"].value == "read-only":
            continue
        if "inodes-total" in found and "inodes-available" in found:
            total, available = found["inodes-total"], found["inodes-available"]
            yield Measured(
                100 * (total.value - available.value) / total.value, (total, available), total.subject
            )


def _used(rest: str) -> Callable[[Iterable[Reading]], Iterator[Measured]]:
    """What is used of "total" when `rest` is the quantity of what is not."""

    def measure(readings: Iterable[Reading]) -> Iterator[Measured]:
        for found in _subjects(readings):
            if "total" in found and rest in found:
                total, left = found["total"], found[rest]
                if not total.value:
                    yield Measured(None, (total, left), why=Unjudged.NO_ROOM)
                    continue
                yield Measured(100 * (total.value - left.value) / total.value, (total, left), None, left.value)

    return measure


def _margin_to_limit(readings: Iterable[Reading]) -> Iterator[Measured]:
    """Degrees left before the sensor's own critical temperature; some chips give a zero instead of none."""
    for found in _subjects(readings):
        if "current" not in found:
            continue
        current, limit = found["current"], found.get("critical")
        if limit is None or limit.value <= 0:
            yield Measured(None, (current,), current.subject, why=Unjudged.NO_LIMIT)
        else:
            yield Measured(limit.value - current.value, (current, limit), current.subject)


def _battery_health(readings: Iterable[Reading]) -> Iterator[Measured]:
    batteries: dict[str | None, list[Reading]] = {}
    for reading in readings:
        batteries.setdefault(reading.subject, []).append(reading)
    for battery, found in batteries.items():
        health = next((reading for reading in found if reading.quantity == "health"), None)
        if health is None:
            yield Measured(None, tuple(found), battery, why=Unjudged.NO_DESIGN_CAPACITY)
        else:
            yield Measured(health.value, (health,), battery)


def _failed_units(readings: Iterable[Reading]) -> Iterator[Measured]:
    """The failed units of each manager, with the instances of a template (`name@instance`) counted together."""
    managers: dict[str | None, list[Reading]] = {}
    for reading in readings:
        managers.setdefault(reading.subject, []).append(reading)
    for manager, found in managers.items():
        names: Counter[str] = Counter()
        for reading in found:
            if reading.quantity == "failed":
                template, at, _ = reading.value.partition("@")
                names[template + at] += 1
        groups = tuple(Group(name, count) for name, count in names.most_common())
        yield Measured(names.total(), tuple(found), manager, groups=groups)


def _repeated_models(readings: Iterable[Reading]) -> Iterator[Measured]:
    """The bytes that all the extra copies take; names can be repeated, so both readings go by their order."""
    found = list(readings)
    copies = [reading for reading in found if reading.quantity == "copies"]
    sizes = [reading for reading in found if reading.quantity == "reclaimable"]
    files = sorted(zip(copies, sizes), key=lambda pair: (-pair[1].value, -pair[0].value))
    if files:
        yield Measured(
            sum(size.value for _, size in files),
            tuple(reading for pair in files for reading in pair),
            groups=tuple(Group(count.subject, count.value) for count, _ in files),
        )


METRICS = {
    "space-used": Metric(Unit.PERCENT, True, _space_used),
    "inodes-used": Metric(Unit.PERCENT, True, _inodes_used),
    "memory-used": Metric(Unit.PERCENT, True, _used("available")),
    "swap-used": Metric(Unit.PERCENT, True, _used("free")),
    "margin-to-limit": Metric(Unit.CELSIUS, False, _margin_to_limit),
    "battery-health": Metric(Unit.PERCENT, False, _battery_health),
    "failed-units": Metric(Unit.COUNT, True, _failed_units),
    "repeated-models": Metric(Unit.BYTES, True, _repeated_models),
}
