"""The heavy task of each Galivelop repo, or why it has none: catalogs/workloads.json."""

import json
import re
from datetime import date
from importlib import resources
from types import MappingProxyType
from typing import NamedTuple

from gvsh.workloads.model import Caution, Config, NoWorkload, Workload

# The folder that gvsh makes for the run.
OUT = "out"
TURNS = ("cpu", "gpu")
_NAME = re.compile(r"[a-z][a-z_]*")
_PLACEHOLDER = re.compile(r"\{([a-z][a-z_]*)\}")


class Repo(NamedTuple):
    """`read` is the day it was read. It has a `workload` or else `none`, why it has none."""

    name: str
    read: str
    workload: Workload | None = None
    none: NoWorkload | None = None


class Catalog(NamedTuple):
    repos: tuple[Repo, ...]


def _require(condition: bool, problem: str) -> None:
    if not condition:
        raise ValueError(problem)


def _keys(entry: object, required: set[str], optional: set[str], what: str) -> None:
    _require(isinstance(entry, dict), f"{what}: not an object")
    for key in sorted(required - entry.keys()):
        _require(False, f"{what}: {key} is missing")
    for key in sorted(entry.keys() - required - optional):
        _require(False, f"{what}: unknown key {key}")


def _text(value: object, what: str) -> str:
    _require(isinstance(value, str) and value != "", f"{what}: not a non-empty text")
    return value


def _texts(value: object, what: str) -> tuple[str, ...]:
    _require(isinstance(value, list), f"{what}: not a list")
    return tuple(_text(item, what) for item in value)


def _command(value: object, what: str) -> tuple[str, ...]:
    command = _texts(value, what)
    _require(bool(command), f"{what}: empty command")
    return command


def _placeholders(texts: list[str], what: str) -> set[str]:
    found = set()
    for text in texts:
        found.update(_PLACEHOLDER.findall(text))
        rest = _PLACEHOLDER.sub("", text)
        _require("{" not in rest and "}" not in rest, f"{what}: stray brace in {text}")
    return found


def _config(entry: object, environment: dict, repo: str) -> Config:
    what = f"{repo}: config"
    _keys(entry, {"base", "set", "variable"}, set(), what)
    base = _text(entry["base"], f"{what}: base")
    changed = entry["set"]
    _require(isinstance(changed, dict) and bool(changed), f"{what}: set: not a non-empty object")
    for value in changed.values():
        if value is not None:
            _text(value, f"{what}: set")
    variable = _text(entry["variable"], f"{what}: variable")
    _require(variable not in environment, f"{what}: variable {variable} is already in environment")
    return Config(base, MappingProxyType(dict(changed)), variable)


def _workload(entry: object, repo: str) -> Workload:
    optional = {"before", "environment", "turn", "own_turn", "values", "fresh", "changes", "config", "warnings"}
    _keys(entry, {"command", "source"}, optional, repo)

    command = _command(entry["command"], f"{repo}: command")
    before = entry.get("before", [])
    _require(isinstance(before, list), f"{repo}: before: not a list")
    before = tuple(_command(item, f"{repo}: before") for item in before)

    environment = entry.get("environment", {})
    _require(isinstance(environment, dict), f"{repo}: environment: not an object")
    for value in environment.values():
        _text(value, f"{repo}: environment")

    turn = _texts(entry.get("turn", []), f"{repo}: turn")
    own_turn = _texts(entry.get("own_turn", []), f"{repo}: own_turn")
    _require(bool(turn) != bool(own_turn), f"{repo}: exactly one of turn and own_turn")
    taken = turn or own_turn
    _require(set(taken) <= set(TURNS), f"{repo}: unknown turn")
    _require(len(set(taken)) == len(taken), f"{repo}: repeated turn")

    values = _texts(entry.get("values", []), f"{repo}: values")
    for name in values:
        _require(_NAME.fullmatch(name) is not None and name != OUT, f"{repo}: values: bad name {name}")
    _require(len(set(values)) == len(values), f"{repo}: values: repeated name")

    changes = _texts(entry.get("changes", []), f"{repo}: changes")
    for path in changes:
        parts = path.split("/")
        # `~name` is the home of somebody else.
        inside = parts[0] != "" and (parts[0] == "~" or not parts[0].startswith("~")) and ".." not in parts
        _require(inside, f"{repo}: changes: not of the repo nor under ~: {path}")

    config = _config(entry["config"], environment, repo) if "config" in entry else None

    warnings = _texts(entry.get("warnings", []), f"{repo}: warnings")
    for code in warnings:
        _require(code in [known.value for known in Caution], f"{repo}: unknown warning {code}")
    _require(len(set(warnings)) == len(warnings), f"{repo}: repeated warning")
    warnings = tuple(Caution(code) for code in warnings)

    source = entry["source"]
    if source is not None:
        parts = _text(source, f"{repo}: source").split("/")
        inside = parts[0] != "" and not parts[0].startswith("~") and ".." not in parts
        _require(inside, f"{repo}: source: not of the repo: {source}")

    texts = [*command, *(part for item in before for part in item), *environment.values(), *changes]
    if config is not None:
        texts += [config.base, *(value for value in config.set.values() if value is not None)]
    used = _placeholders(texts, repo)
    for name in sorted(used - set(values) - {OUT}):
        _require(False, f"{repo}: {{{name}}} is not in values")
    for name in values:
        _require(name in used, f"{repo}: value {name} is not used")

    fresh = entry.get("fresh", False)
    _require(isinstance(fresh, bool), f"{repo}: fresh: not true or false")
    _require(not fresh or OUT in used, f"{repo}: fresh without {{{OUT}}}")
    environment = MappingProxyType(dict(environment))
    return Workload(
        command, before, environment, turn, own_turn, values, fresh, changes, config, warnings, source
    )


def _repo(entry: object) -> Repo:
    _keys(entry, {"repo", "read"}, {"workload", "none"}, "repo")
    name = _text(entry["repo"], "repo")
    read = _text(entry["read"], f"{name}: read")
    try:
        written = date.fromisoformat(read).isoformat()
    except ValueError:
        written = None
    _require(read == written, f"{name}: read: not a date")
    _require(("workload" in entry) != ("none" in entry), f"{name}: exactly one of workload and none")
    if "workload" in entry:
        return Repo(name, read, _workload(entry["workload"], name))
    reason = _text(entry["none"], f"{name}: none")
    _require(reason in [known.value for known in NoWorkload], f"{name}: unknown reason {reason}")
    return Repo(name, read, none=NoWorkload(reason))


def parse_catalog(data: object) -> Catalog:
    """Raises ValueError, saying what is wrong."""
    _keys(data, {"repos"}, set(), "catalog")
    _require(isinstance(data["repos"], list), "catalog: repos: not a list")
    repos = tuple(_repo(entry) for entry in data["repos"])
    names = [repo.name for repo in repos]
    for name in names:
        _require(names.count(name) == 1, f"{name}: repeated repo")
    return Catalog(repos)


def load_catalog() -> Catalog:
    path = resources.files("gvsh") / "catalogs" / "workloads.json"
    return parse_catalog(json.loads(path.read_text(encoding="utf-8")))
