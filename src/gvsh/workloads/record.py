"""A `Run` as JSON data and back, for the local state."""

import math
from collections.abc import Callable
from types import MappingProxyType

from gvsh.platforms import Reason
from gvsh.workloads.model import Heat, Room, Run, Unread


def to_data(run: Run) -> dict:
    data = run._asdict()
    data["disks"] = {target: room._asdict() for target, room in run.disks.items()}
    data["tmp"] = None if run.tmp is None else run.tmp._asdict()
    data["stalled"] = dict(run.stalled)
    data["gpus"] = dict(run.gpus)
    data["temperatures"] = {sensor: heat._asdict() for sensor, heat in run.temperatures.items()}
    data["unread"] = [{"source": unread.source, "reason": unread.reason.value} for unread in run.unread]
    data["values"] = dict(run.values)
    return data


def _fail(what: str, problem: str) -> None:
    raise ValueError(f"{what}: {problem}")


def _object(value: object, kind: type, what: str) -> dict:
    """The fields of the NamedTuple `kind` that `value` has. Only one with a default may be missing, and any other
    key is left out: what is saved must survive a field being added by this gvsh or by a newer one.
    """
    if not isinstance(value, dict):
        _fail(what, "not an object")
    for key in kind._fields:
        if key not in value and key not in kind._field_defaults:
            _fail(what, f"{key} is missing")
    return {key: value[key] for key in kind._fields if key in value}


def _text(value: object, what: str) -> str:
    if not isinstance(value, str):
        _fail(what, "not a text")
    return value


def _flag(value: object, what: str) -> bool:
    if not isinstance(value, bool):
        _fail(what, "not true or false")
    return value


def _whole(value: object, what: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        _fail(what, "not a whole number")
    return value


def _number(value: object, what: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        _fail(what, "not a number")
    if isinstance(value, float) and not math.isfinite(value):
        _fail(what, "not a finite number")
    return value


def _optional(read: Callable) -> Callable:
    return lambda value, what: None if value is None else read(value, what)


def _mapping(read: Callable) -> Callable:
    def mapping(value: object, what: str) -> MappingProxyType:
        if not isinstance(value, dict):
            _fail(what, "not an object")
        return MappingProxyType({_text(key, what): read(item, f"{what}: {key}") for key, item in value.items()})

    return mapping


def _room(value: object, what: str) -> Room:
    readers = {"total": _whole, "start_free": _optional(_whole), "least_free": _whole}
    return Room(**{key: readers[key](item, f"{what}: {key}") for key, item in _object(value, Room, what).items()})


def _heat(value: object, what: str) -> Heat:
    readers = {"highest": _number, "limit": _optional(_number)}
    return Heat(**{key: readers[key](item, f"{what}: {key}") for key, item in _object(value, Heat, what).items()})


def _unread(value: object, what: str) -> tuple[Unread, ...]:
    if not isinstance(value, list):
        _fail(what, "not a list")
    found = []
    for item in value:
        data = _object(item, Unread, what)
        reason = _text(data["reason"], f"{what}: reason")
        if reason not in [known.value for known in Reason]:
            _fail(what, f"unknown reason {reason}")
        found.append(Unread(_text(data["source"], f"{what}: source"), Reason(reason)))
    return tuple(found)


_READERS = {
    "repo": _text,
    "start": _text,
    "seconds": _number,
    "exit_code": _whole,
    "timed_out": _flag,
    "alone": _optional(_flag),
    "fresh": _flag,
    "memory_total": _optional(_whole),
    "memory_least": _optional(_whole),
    "swap_total": _optional(_whole),
    "swap_start": _optional(_whole),
    "swap_peak": _optional(_whole),
    "disks": _mapping(_room),
    "tmp": _optional(_room),
    "stalled": _mapping(_whole),
    "gpus": _mapping(_number),
    "temperatures": _mapping(_heat),
    "unread": _unread,
    "values": _mapping(_text),
}


def from_data(data: object) -> Run:
    """The `Run` that `to_data` gave; raises ValueError, saying what is wrong."""
    return Run(**{key: _READERS[key](value, key) for key, value in _object(data, Run, "run").items()})
