"""The known needs, catalogs/needs.json: what each Galivelop repo asks of the machine."""

import json
import re
from importlib import resources
from typing import NamedTuple

from gvsh.needs.model import Kind, Need, Use

CONSTRAINT = re.compile(r"(>=|==)(\d+(?:\.\d+)*)")


class Tool(NamedTuple):
    """`places` are where it can be besides PATH; `version` are the arguments that make it say its version, or with
    `lists` those of all that it has installed."""

    places: tuple[str, ...] = ()
    version: tuple[str, ...] = ()
    lists: bool = False


class Repo(NamedTuple):
    """`read` is the day its needs were read."""

    name: str
    read: str
    needs: tuple[Need, ...]


class Catalog(NamedTuple):
    tools: dict[str, Tool]
    ports: dict[str, int]
    repos: tuple[Repo, ...]


def _need(entry: dict) -> Need:
    if "space" in entry:
        kind, name = Kind.SPACE, entry["space"]
    elif "service" in entry:
        kind, name = Kind.SERVICE, entry["service"]
    else:
        kind, name = Kind.TOOL, entry["tool"]
    return Need(
        kind,
        name,
        Use(entry["use"]),
        entry.get("version"),
        entry.get("bytes"),
        entry.get("box"),
        tuple(entry.get("folders", ())),
        entry["source"],
    )


def load_catalog() -> Catalog:
    path = resources.files("gvsh") / "catalogs" / "needs.json"
    data = json.loads(path.read_text(encoding="utf-8"))
    return Catalog(
        {
            name: Tool(tuple(entry.get("places", ())), tuple(entry.get("version", ())), entry.get("lists", False))
            for name, entry in data["tools"].items()
        },
        {name: entry["port"] for name, entry in data["services"].items()},
        tuple(
            Repo(entry["repo"], entry["read"], tuple(_need(need) for need in entry["needs"])) for entry in data["repos"]
        ),
    )
