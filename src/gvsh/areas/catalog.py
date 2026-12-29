"""The known areas, catalogs/areas.json: patterns of paths with their owner and their class.

A pattern goes component by component, with `*` for any part of one. It can start with `~` or with a place, such as
`{disk}`, which stands for several paths. A directory that no pattern names belongs to the area it is in.
"""

import fnmatch
import json
import re
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from importlib import resources

from gvsh.areas.model import Area, AreaClass, Owner, OwnerKind

HOME = "~"
DISK = "{disk}"
# As the name of an owner: what the wildcard of the pattern stands for.
MATCHED = "*"


@dataclass(frozen=True)
class Pattern:
    """`path` is absolute, with its places already replaced."""

    path: str
    owner: Owner | None = None
    area_class: AreaClass | None = None


@dataclass
class _Node:
    """A component of one or more patterns. `rank` says how exact it and those above are: the highest wins."""

    rank: tuple[int, ...] = ()
    pattern: Pattern | None = None
    exact: dict[str, int] = field(default_factory=dict)
    globs: dict[str, tuple[re.Pattern[str], int]] = field(default_factory=dict)


def load_patterns(home: str | None, disks: Iterable[str]) -> tuple[Pattern, ...]:
    """The patterns of the catalog for a machine; without a home directory, those that need it are left out."""
    path = resources.files("gvsh") / "catalogs" / "areas.json"
    catalog = json.loads(path.read_text(encoding="utf-8"))
    places: dict[str, Sequence[str]] = {
        HOME: [] if home is None else [_literal(home)],
        DISK: [_literal(disk) for disk in disks],
    }
    for name, paths in catalog["places"].items():
        places[name] = [expanded for path in paths for expanded in _expand(path, places)]
    patterns = []
    for entry in catalog["areas"]:
        owner = entry.get("owner")
        for path in entry["paths"]:
            for expanded in _expand(path, places):
                patterns.append(Pattern(
                    expanded,
                    owner and Owner(OwnerKind(owner["kind"]), owner.get("name")),
                    AreaClass(entry["class"]) if "class" in entry else None,
                ))
    return tuple(patterns)


def _literal(path: str) -> str:
    """A pattern for this very path, which can have the wildcards' own characters in its name."""
    return re.sub(r"([*?[])", r"[\1]", path)


def _expand(path: str, places: Mapping[str, Sequence[str]]) -> list[str]:
    first, slash, rest = path.partition("/")
    if not first:
        return [path]
    return [place.rstrip("/") + slash + rest for place in places[first]]


class Patterns:
    """Patterns ready to be followed from `/` down, one component at a time.

    Where a walk is, is a tuple of positions that only this class understands; it is empty where no pattern can
    match any more, which makes the rest of the walk cheap.
    """

    def __init__(self, patterns: Iterable[Pattern]) -> None:
        self._nodes = [_Node()]
        self.start: tuple[int, ...] = (0,)
        for pattern in patterns:
            if not pattern.path.strip("/"):
                # A home directory that is `/`, as in some containers.
                continue
            position = 0
            for part in pattern.path.strip("/").split("/"):
                position = self._child(position, part)
            # The first one of the catalog stays, so that places that are the same path do not change it.
            self._nodes[position].pattern = self._nodes[position].pattern or pattern

    def _child(self, position: int, part: str) -> int:
        node = self._nodes[position]
        plain = re.sub(r"\[([*?[])\]", r"\1", part)
        is_glob = re.search(r"[*?[]", re.sub(r"\[[*?[]\]", "", part)) is not None
        if not is_glob and plain in node.exact:
            return node.exact[plain]
        if is_glob and part in node.globs:
            return node.globs[part][1]
        self._nodes.append(_Node((*node.rank, (0 if part == "*" else 1) if is_glob else 2)))
        child = len(self._nodes) - 1
        if is_glob:
            node.globs[part] = re.compile(fnmatch.translate(part)), child
        else:
            node.exact[plain] = child
        return child

    def step(self, positions: tuple[int, ...], name: str) -> tuple[int, ...]:
        """Where the walk is after entering the directory `name`."""
        found = []
        for position in positions:
            node = self._nodes[position]
            if name in node.exact:
                found.append(node.exact[name])
            found.extend(child for glob, child in node.globs.values() if glob.match(name))
        return tuple(found)

    def area(self, positions: tuple[int, ...], path: str) -> Area | None:
        """The area that starts at `path`, by the most exact of the patterns that name it; None if none does."""
        nodes = [self._nodes[position] for position in positions if self._nodes[position].pattern is not None]
        if not nodes:
            return None
        node = max(nodes, key=lambda node: node.rank)
        owner = node.pattern.owner
        if owner is not None and owner.name == MATCHED:
            wildcard = next(depth for depth, exactness in enumerate(node.rank) if exactness < 2)
            owner = owner._replace(name=path.strip("/").split("/")[wildcard])
        return Area(path, owner, node.pattern.area_class)

    def locate(self, path: str) -> tuple[tuple[int, ...], Area]:
        """Where a walk that starts at `path` is, and its area, which can be a wider one."""
        positions = self.start
        area = None
        walked = ""
        for name in path.strip("/").split("/"):
            walked += f"/{name}"
            positions = self.step(positions, name)
            area = self.area(positions, walked) or area
        return positions, area or Area(path)

    def roots(self) -> tuple[str, ...]:
        """The directories that the patterns name, each one up to its first wildcard."""
        found = set()

        def follow(position: int, path: str) -> None:
            node = self._nodes[position]
            if position and (node.pattern is not None or node.globs):
                found.add(path)
            for name, child in node.exact.items():
                follow(child, f"{path}/{name}")

        follow(0, "")
        return tuple(sorted(found))
