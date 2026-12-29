"""The probes: each reads one thing of the machine, through the platform and without changing anything."""

from collections.abc import Callable, Iterable, Iterator
from dataclasses import dataclass
from datetime import datetime, timezone

from gvsh.diagnosis.reading import Outcome, Reading, Unit
from gvsh.platforms import Answer, Capability, Platform, ReadError, Space


@dataclass(frozen=True)
class Measure:
    """A value a probe read; `take` makes it a Reading."""

    quantity: str
    value: int | float | str
    unit: Unit | None
    source: str
    subject: str | None = None


@dataclass(frozen=True)
class Probe:
    """`read` gives measures and the errors of what it could not read; raising one ends it, keeping what it gave.

    Giving nothing means that the machine does not have it. `needs` is the capability without which it is not run.
    """

    name: str
    read: Callable[[Platform], Iterator[Measure | ReadError]]
    needs: Capability | None = None


def _system(platform: Platform) -> Iterator[Measure | ReadError]:
    try:
        system = platform.system()
    except ReadError as error:
        yield error
    else:
        for quantity in ("name", "version", "build"):
            value = getattr(system, quantity)
            if value:
                yield Measure(quantity, value, None, system.source)
    kernel = platform.kernel()
    yield Measure("kernel", kernel.release, None, kernel.source)


def _space(space: Space) -> Iterator[Measure]:
    sizes = [("total", space.total), ("used", space.used), ("available", space.available)]
    for quantity, value in sizes:
        yield Measure(quantity, value, Unit.BYTES, space.target, space.target)
    access = "read-only" if space.read_only else "read-write"
    yield Measure("access", access, None, space.target, space.target)
    if space.inodes_total:
        yield Measure("inodes-total", space.inodes_total, Unit.COUNT, space.target, space.target)
        yield Measure("inodes-available", space.inodes_available, Unit.COUNT, space.target, space.target)


def _disk(platform: Platform) -> Iterator[Measure | ReadError]:
    disks = platform.disks()
    for space in disks.items:
        yield from _space(space)
    yield from disks.problems


def _tmp(platform: Platform) -> Iterator[Measure | ReadError]:
    try:
        yield from _space(platform.temporary())
    except ReadError as error:
        yield error
    quota = platform.temporary_quota()
    if quota is not None:
        yield Measure("quota-limit", quota.limit, Unit.BYTES, quota.target, quota.target)
        yield Measure("quota-used", quota.used, Unit.BYTES, quota.target, quota.target)


def _memory(platform: Platform) -> Iterator[Measure | ReadError]:
    memory = platform.memory()
    yield Measure("total", memory.total, Unit.BYTES, memory.source)
    yield Measure("available", memory.available, Unit.BYTES, memory.source)


def _swap(platform: Platform) -> Iterator[Measure | ReadError]:
    memory = platform.memory()
    if memory.swap_total:
        yield Measure("total", memory.swap_total, Unit.BYTES, memory.source)
        yield Measure("free", memory.swap_free, Unit.BYTES, memory.source)


def _temperature(platform: Platform) -> Iterator[Measure | ReadError]:
    sensors = platform.temperatures()
    for sensor in sensors.items:
        subject = f"{sensor.chip} {sensor.label}"
        yield Measure("current", sensor.celsius, Unit.CELSIUS, sensor.source, subject)
        if sensor.critical is not None:
            yield Measure("critical", sensor.critical, Unit.CELSIUS, sensor.source, subject)
    yield from sensors.problems


def _battery(platform: Platform) -> Iterator[Measure | ReadError]:
    batteries = platform.batteries()
    for battery in batteries.items:
        if battery.status:
            yield Measure("status", battery.status, None, battery.source, battery.name)
        if battery.percent is not None:
            yield Measure("charge", battery.percent, Unit.PERCENT, battery.source, battery.name)
        if battery.health_percent is not None:
            yield Measure("health", battery.health_percent, Unit.PERCENT, battery.source, battery.name)
    yield from batteries.problems


def _services(platform: Platform) -> Iterator[Measure | ReadError]:
    failed = platform.failed_units()
    for units in failed.items:
        yield Measure("failed-count", len(units.names), Unit.COUNT, units.source, units.manager)
        for name in units.names:
            yield Measure("failed", name, None, units.source, units.manager)
    yield from failed.problems


PROBES = (
    Probe("system", _system),
    Probe("disk", _disk),
    Probe("tmp", _tmp),
    Probe("memory", _memory),
    Probe("swap", _swap),
    Probe("temperature", _temperature, Capability.TEMPERATURE),
    Probe("battery", _battery, Capability.BATTERY),
    Probe("services", _services, Capability.SYSTEMD),
)


def now() -> datetime:
    """The time, with its zone."""
    return datetime.now(timezone.utc)


def take(
    platform: Platform, probes: Iterable[Probe] = PROBES, clock: Callable[[], datetime] = now
) -> tuple[Reading, ...]:
    """Run the probes over the machine: at least one reading for each, in their order. It does not raise ReadError."""
    capabilities = platform.capabilities()
    readings: list[Reading] = []
    for probe in probes:
        found: list[Measure | ReadError] = []
        if probe.needs is None or capabilities[probe.needs] is not Answer.NO:
            try:
                for result in probe.read(platform):
                    found.append(result)
            except ReadError as error:
                found.append(error)
        at = clock()
        if not found:
            readings.append(Reading(probe.name, at, Outcome.NOT_APPLICABLE))
        for result in found:
            if isinstance(result, ReadError):
                readings.append(
                    Reading(probe.name, at, Outcome.UNREADABLE, source=result.source, reason=result.reason)
                )
            else:
                readings.append(
                    Reading(
                        probe.name,
                        at,
                        Outcome.READ,
                        source=result.source,
                        subject=result.subject,
                        quantity=result.quantity,
                        value=result.value,
                        unit=result.unit,
                    )
                )
    return tuple(readings)
