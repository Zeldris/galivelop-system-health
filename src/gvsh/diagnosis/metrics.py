"""What rules compare: each metric turns the readings of one probe into numbers with the readings that prove them."""

from collections import Counter
from collections.abc import Callable, Iterable, Iterator
from dataclasses import dataclass

from gvsh.diagnosis.reading import Reading, Unit


@dataclass(frozen=True)
class Group:
    """How many things of one kind there are."""

    name: str
    count: int


@dataclass(frozen=True)
class Measured:
    """A number to compare, or None if the machine does not give what it takes to judge the readings.

    `available` is the room left in bytes, when the metric is about room; `groups` is what a count is made of,
    largest first.
    """

    value: float | None
    readings: tuple[Reading, ...]
    subject: str | None = None
    available: int | None = None
    groups: tuple[Group, ...] = ()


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
        if "access" in found and found["access"].value == "read-only":
            continue
        rooms: list[tuple[int, int]] = []
        proof: list[Reading] = []
        if "used" in found and "available" in found:
            rooms.append((found["used"].value, found["available"].value))
            proof += found["used"], found["available"]
        if "quota-limit" in found and "quota-used" in found:
            limit, used = found["quota-limit"].value, found["quota-used"].value
            rooms.append((used, max(limit - used, 0)))
            proof += found["quota-limit"], found["quota-used"]
        percentages = [100 * used / (used + available) for used, available in rooms if used + available]
        if percentages:
            available = min(available for _, available in rooms)
            yield Measured(max(percentages), tuple(proof), proof[0].subject, available)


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
            if "total" in found and rest in found and found["total"].value:
                total, left = found["total"], found[rest]
                yield Measured(100 * (total.value - left.value) / total.value, (total, left), None, left.value)

    return measure


def _margin_to_limit(readings: Iterable[Reading]) -> Iterator[Measured]:
    """Degrees left before the sensor's own critical temperature; some chips give a zero instead of none."""
    for found in _subjects(readings):
        if "current" not in found:
            continue
        current, limit = found["current"], found.get("critical")
        if limit is None or limit.value <= 0:
            yield Measured(None, (current,), current.subject)
        else:
            yield Measured(limit.value - current.value, (current, limit), current.subject)


def _battery_health(readings: Iterable[Reading]) -> Iterator[Measured]:
    for reading in readings:
        if reading.quantity == "health":
            yield Measured(reading.value, (reading,), reading.subject)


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


METRICS = {
    "space-used": Metric(Unit.PERCENT, True, _space_used),
    "inodes-used": Metric(Unit.PERCENT, True, _inodes_used),
    "memory-used": Metric(Unit.PERCENT, True, _used("available")),
    "swap-used": Metric(Unit.PERCENT, True, _used("free")),
    "margin-to-limit": Metric(Unit.CELSIUS, False, _margin_to_limit),
    "battery-health": Metric(Unit.PERCENT, False, _battery_health),
    "failed-units": Metric(Unit.COUNT, True, _failed_units),
}
