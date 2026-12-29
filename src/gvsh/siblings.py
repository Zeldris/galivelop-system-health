"""What the other Galivelop tools know about the machine: gvsh asks them instead of finding it out again.

`gvrun` owns the turns of the GPU and the CPU; `gmod`, the description of the hardware and the inventory of models.
Every function raises ReadError: MISSING if the tool is not here, MALFORMED if it does not answer with the contract
that is known, FAILED if it fails (a version without that command does). Unknown fields are ignored.
"""

import json
from collections.abc import Callable
from dataclasses import dataclass
from typing import TypeVar

from gvsh.platforms import Platform, ReadError, Reason

T = TypeVar("T")

# Command and schema of its answer. None of them writes or leaves the machine; gvrun asks the local Ollama
# (measured with strace on a Steam Deck, 2026-12-29: 0.2 s each).
TURNS = (("gvrun", "status", "--json"), "gvrun.status/0")
HARDWARE = (("gmod", "detect", "--json"), "gmod.machine/0")
MODELS = (("gmod", "inventory", "--json"), "gmod.inventory/0")
# gmod gives nvidia-smi 10 s (read in the code of galivelop-models v0.7.2, 2026-12-29); the three calls stay under the
# minute of the diagnosis.
SECONDS = 15
MIB = 1024 * 1024


@dataclass(frozen=True)
class Resource:
    """Something gvrun gives turns of, such as "gpu". `unknown` slots could not be told free or busy.

    `holders` are the applications that have a turn and say who they are; `waiting` counts those that want one.
    A slot beyond a capacity that was lowered is not in `busy` or `unknown`, but its holder still has a turn.
    """

    name: str
    capacity: int
    busy: int
    unknown: int
    holders: tuple[str, ...]
    waiting: int


@dataclass(frozen=True)
class Turns:
    """The resources and the models that Ollama has in memory, none if it is not running."""

    resources: tuple[Resource, ...]
    loaded: tuple[str, ...]
    problems: tuple[ReadError, ...]
    source: str


@dataclass(frozen=True)
class Processor:
    """The CPU; what gmod does not know is None."""

    name: str | None
    cores: int | None
    threads: int


@dataclass(frozen=True)
class Graphics:
    """A GPU. `memory`, in bytes, is its own; with `shared_memory` it uses that of the system."""

    name: str
    memory: int | None
    shared_memory: bool


@dataclass(frozen=True)
class Hardware:
    """What there is to run models with; `memory` is that of the system, in bytes."""

    processor: Processor | None
    memory: int | None
    graphics: tuple[Graphics, ...]
    compute_apis: tuple[str, ...]
    source: str


@dataclass(frozen=True)
class StoredModel:
    """A model of gmod's catalog in one folder. `state` is "complete" or what is wrong, such as "partial"."""

    id: str
    state: str
    size: int
    folder: str


@dataclass(frozen=True)
class RepeatedFile:
    """A file of a model that is several times on the disks; `reclaimable` is what the extra copies take."""

    name: str
    copies: int
    reclaimable: int


@dataclass(frozen=True)
class Models:
    """The models in the folders that gmod knows; repeated files are told by name and size, without reading them."""

    stored: tuple[StoredModel, ...]
    repeated: tuple[RepeatedFile, ...]
    problems: tuple[ReadError, ...]
    source: str


def _is(value: object, kind: type[T]) -> T:
    if not isinstance(value, kind) or (kind is int and isinstance(value, bool)):
        raise TypeError(value)
    return value


def _count(value: object) -> int:
    # A larger one does not fit the float of the text output.
    if not 0 <= _is(value, int) < 2**63:
        raise ValueError(value)
    return value


def _maybe(value: object, read: Callable[[object], T]) -> T | None:
    return None if value is None else read(value)


def _text(value: object) -> str:
    return _is(value, str)


def _ask(
    platform: Platform, contract: tuple[tuple[str, ...], str], read: Callable[[dict, str], T]
) -> T:
    """What `read` makes of the document and its source."""
    command, schema = contract
    source = " ".join(command)
    output = platform.output(command, SECONDS)
    try:
        document = _is(json.loads(output), dict)
        if document["schema"] != schema:
            raise ValueError(document["schema"])
        return read(document, source)
    except (ValueError, TypeError, KeyError, RecursionError):
        raise ReadError(source, Reason.MALFORMED) from None


def _resource(name: str, entry: dict) -> Resource:
    # The gpu is its only slot; a holder without a valid record is {}.
    slots = _is(entry["slots"], list) if "slots" in entry else [entry]
    busy = [_maybe(slot["busy"], lambda value: _is(value, bool)) for slot in slots]
    holders = [
        (_maybe(slot["holder"], lambda value: _is(value, dict)) or {}).get("app")
        for slot, taken in zip(slots, busy)
        if taken
    ]
    capacity = _count(entry["capacity"])
    # gvrun also lists the slots still held from before the capacity was lowered.
    counted = [taken for slot, taken in zip(slots, busy) if "slots" not in entry or _count(slot["slot"]) < capacity]
    return Resource(
        name,
        capacity,
        counted.count(True),
        counted.count(None),
        tuple(holder for holder in holders if isinstance(holder, str)),
        len(_is(entry["waits"], list)),
    )


def _turns(document: dict, source: str) -> Turns:
    problems = []
    for warning in _is(document["warnings"], list):
        # Then gvrun gives the gpu alone. Its other warnings are for `gvrun doctor`.
        if warning["code"] == "status.bad_resources":
            path = _is(warning["params"], dict).get("path")
            problems.append(ReadError(path if isinstance(path, str) else source, Reason.MALFORMED))
    return Turns(
        tuple(_resource(name, entry) for name, entry in _is(document["resources"], dict).items()),
        tuple(_text(name) for name in _is(document["ollama"]["loaded"], list)),
        tuple(problems),
        source,
    )


def _hardware(document: dict, source: str) -> Hardware:
    def mebibytes(value: object) -> int:
        return _count(_count(value) * MIB)

    return Hardware(
        _maybe(
            document["cpu"],
            lambda cpu: Processor(
                _maybe(cpu["model"], _text), _maybe(cpu["cores"], _count), _count(cpu["threads"])
            ),
        ),
        _maybe(document["ramMiB"], mebibytes),
        tuple(
            Graphics(_text(gpu["name"]), _maybe(gpu["vramMiB"], mebibytes), _is(gpu["sharedMemory"], bool))
            for gpu in _is(document["gpus"], list)
        ),
        tuple(_text(api) for api in _is(document["computeApis"], list)),
        source,
    )


def _models(document: dict, source: str) -> Models:
    return Models(
        tuple(
            StoredModel(
                _text(variant["id"]), _text(place["state"]), _count(place["bytes"]), _text(place["path"])
            )
            for variant in _is(document["variants"], list)
            for place in _is(variant["locations"], list)
        ),
        tuple(
            RepeatedFile(_text(file["name"]), len(_is(file["copies"], list)), _count(file["reclaimableBytes"]))
            for file in _is(document["duplicates"], list)
        ),
        tuple(ReadError(_text(problem["path"]), Reason.FAILED) for problem in _is(document["problems"], list)),
        source,
    )


def turns(platform: Platform) -> Turns:
    """Who is using the GPU and the CPU, and who waits, according to gvrun."""
    return _ask(platform, TURNS, _turns)


def hardware(platform: Platform) -> Hardware:
    """What the machine has to run models with, according to gmod."""
    return _ask(platform, HARDWARE, _hardware)


def models(platform: Platform) -> Models:
    """The AI models on the disks, according to gmod."""
    return _ask(platform, MODELS, _models)
