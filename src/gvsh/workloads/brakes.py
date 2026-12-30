"""What limits a run, judged with the thresholds of a catalog, catalogs/brakes.json.

First what ran out, in this order: a missing program, memory, `/tmp`, disk and temperature. Then the share of the
run that was stalled or used, the furthest over its own threshold first. Free room is judged as under its threshold
and the margin to a limit as within it; a share, as reaching it. A filesystem is only blamed if its free room went
down during the run; if what it had at the start is not known, it is not judged.
"""

import json
import math
from collections.abc import Iterator
from enum import Enum
from importlib import resources
from typing import NamedTuple

from gvsh.workloads.model import Bottleneck, Room, Run

# What a shell ends with when there is no such program.
NOT_FOUND = 127


class Figure(str, Enum):
    """What a figure is, which also gives its unit."""

    EXIT = "exit"  # the exit code
    FREE = "free"  # percent of the whole that was left free, at its least
    MARGIN = "margin"  # Celsius left to the sensor's limit
    STALLED = "stalled"  # percent of the run with some task waiting
    BUSY = "busy"  # mean percent of use


class Thresholds(NamedTuple):
    memory_free_percent: float
    room_free_percent: float
    temperature_margin_celsius: float
    memory_stalled_percent: float
    io_stalled_percent: float
    cpu_stalled_percent: float
    gpu_mean_percent: float


class Brake(NamedTuple):
    """`value` reached `threshold`; `subject` is the disk, the sensor or the card."""

    bottleneck: Bottleneck
    figure: Figure
    value: float
    threshold: float
    subject: str | None = None


class Unjudged(NamedTuple):
    """A figure that is missing: nothing is known of it, which is not that it is fine."""

    bottleneck: Bottleneck
    figure: Figure
    subject: str | None = None


class Judgement(NamedTuple):
    """`brakes` has each bottleneck once, with its strongest proof and the worst of its subjects."""

    brakes: tuple[Brake, ...]
    unjudged: tuple[Unjudged, ...]


def parse_thresholds(data: object) -> Thresholds:
    """Raises ValueError, saying what is wrong."""
    if not isinstance(data, dict):
        raise ValueError("thresholds: not an object")
    for key in Thresholds._fields:
        if key not in data:
            raise ValueError(f"thresholds: {key} is missing")
    for key, value in data.items():
        if key not in Thresholds._fields:
            raise ValueError(f"thresholds: unknown key {key}")
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) or value <= 0:
            raise ValueError(f"thresholds: {key}: not a positive number")
        if key.endswith("_percent") and value > 100:
            raise ValueError(f"thresholds: {key}: over 100 percent")
    return Thresholds(**data)


def load_thresholds() -> Thresholds:
    path = resources.files("gvsh") / "catalogs" / "brakes.json"
    return parse_thresholds(json.loads(path.read_text(encoding="utf-8"))["thresholds"])


def _free(
    bottleneck: Bottleneck, total: int | None, least: int | None, threshold: float, subject: str | None = None
) -> Brake | Unjudged | None:
    if total is None or least is None or total <= 0:
        return Unjudged(bottleneck, Figure.FREE, subject)
    percent = 100 * least / total
    return Brake(bottleneck, Figure.FREE, percent, threshold, subject) if percent < threshold else None


def _filled(
    bottleneck: Bottleneck, room: Room | None, threshold: float, subject: str | None = None
) -> Brake | Unjudged | None:
    if room is None:
        return Unjudged(bottleneck, Figure.FREE, subject)
    found = _free(bottleneck, room.total, room.least_free, threshold, subject)
    if isinstance(found, Brake):
        # Without the start it cannot be told whether the run filled it.
        if room.start_free is None:
            return Unjudged(bottleneck, Figure.FREE, subject)
        if room.least_free >= room.start_free:
            return None
    return found


def _ran_out(run: Run, thresholds: Thresholds) -> Iterator[Brake | Unjudged | None]:
    if run.exit_code == NOT_FOUND:
        yield Brake(Bottleneck.TOOL, Figure.EXIT, run.exit_code, NOT_FOUND)

    yield _free(Bottleneck.MEMORY, run.memory_total, run.memory_least, thresholds.memory_free_percent)
    yield _filled(Bottleneck.TMP, run.tmp, thresholds.room_free_percent)

    disks = [
        _filled(Bottleneck.DISK, room, thresholds.room_free_percent, target) for target, room in run.disks.items()
    ]
    if not run.disks:
        disks = [Unjudged(Bottleneck.DISK, Figure.FREE)]
    yield from sorted(disks, key=lambda found: found.value if isinstance(found, Brake) else math.inf)

    if not run.temperatures:
        yield Unjudged(Bottleneck.TEMPERATURE, Figure.MARGIN)
    hot = []
    for sensor, heat in run.temperatures.items():
        # Some chips give a zero instead of no limit.
        if heat.limit is None or heat.limit <= 0:
            yield Unjudged(Bottleneck.TEMPERATURE, Figure.MARGIN, sensor)
        elif heat.limit - heat.highest <= thresholds.temperature_margin_celsius:
            margin = heat.limit - heat.highest
            limit = thresholds.temperature_margin_celsius
            hot.append(Brake(Bottleneck.TEMPERATURE, Figure.MARGIN, margin, limit, sensor))
    yield from sorted(hot, key=lambda brake: brake.value)


def _shares(run: Run, thresholds: Thresholds) -> Iterator[Brake | Unjudged]:
    """Each share that could be had, whether it reaches its threshold or not."""
    for bottleneck, resource, threshold in (
        (Bottleneck.MEMORY, "memory", thresholds.memory_stalled_percent),
        (Bottleneck.DISK, "io", thresholds.io_stalled_percent),
        (Bottleneck.CPU, "cpu", thresholds.cpu_stalled_percent),
    ):
        microseconds = run.stalled.get(resource)
        if microseconds is None or run.seconds <= 0:
            yield Unjudged(bottleneck, Figure.STALLED)
        else:
            percent = microseconds / (run.seconds * 10_000)
            yield Brake(bottleneck, Figure.STALLED, percent, threshold)

    if not run.gpus:
        yield Unjudged(Bottleneck.GPU, Figure.BUSY)
    else:
        card = max(run.gpus, key=run.gpus.__getitem__)
        yield Brake(Bottleneck.GPU, Figure.BUSY, run.gpus[card], thresholds.gpu_mean_percent, card)


def full_before(run: Run, thresholds: Thresholds) -> tuple[Brake, ...]:
    """`/tmp` and the disks that had less room than the threshold without the run filling them, so that they are not
    among its brakes. One of which the free room at the start is not known is left to `judge`, as unjudged.
    """
    rooms = [(Bottleneck.TMP, None, run.tmp), *((Bottleneck.DISK, target, room) for target, room in run.disks.items())]
    found = []
    for bottleneck, subject, room in rooms:
        if room is None or room.start_free is None or room.least_free < room.start_free:
            continue
        short = _free(bottleneck, room.total, room.least_free, thresholds.room_free_percent, subject)
        if isinstance(short, Brake):
            found.append(short)
    return tuple(found)


def judge(run: Run, thresholds: Thresholds) -> Judgement:
    """The bottlenecks of a run, strongest first, and what could not be judged."""
    brakes: list[Brake] = []
    unjudged: list[Unjudged] = []
    shares: list[Brake] = []
    for found in _shares(run, thresholds):
        if isinstance(found, Unjudged):
            unjudged.append(found)
        elif found.value >= found.threshold:
            shares.append(found)
    first: list[Brake] = []
    missing: list[Unjudged] = []
    for found in _ran_out(run, thresholds):
        if isinstance(found, Brake):
            first.append(found)
        elif found is not None:
            missing.append(found)
    shares.sort(key=lambda brake: brake.value / brake.threshold, reverse=True)
    for brake in (*first, *shares):
        if all(brake.bottleneck is not kept.bottleneck for kept in brakes):
            brakes.append(brake)
    return Judgement(tuple(brakes), tuple(missing + unjudged))
