"""Who takes what, and its document gvsh.space/0."""

from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass
from datetime import datetime
from typing import NamedTuple

from gvsh.areas.catalog import Pattern, Patterns, load_patterns
from gvsh.areas.model import Area, AreaClass
from gvsh.areas.walk import Step, Tally, Walker, walk
from gvsh.clock import now
from gvsh.names import utf8
from gvsh.platforms import ContainerUsage, Mount, Platform, ReadError, Space

KIND = "gvsh.space/0"
# Where a disk of the system is mounted: only what the catalog names is looked at there.
SYSTEM = ("/boot", "/efi", "/esp", "/etc", "/sysroot", "/usr", "/var")
# Where the disks of the person are mounted when the only writable place is /var, as in Fedora Atomic.
NOT_SYSTEM = ("/var/mnt", "/var/media", "/var/run/media")


@dataclass(frozen=True)
class AreaUsage:
    """What an area takes. `disk` is the target of its disk, None if unknown.

    `unread` counts what could not be looked at in it: unless it is 0, `size` falls short.
    """

    area: Area
    disk: str | None
    size: int
    unread: int


@dataclass(frozen=True)
class Survey:
    """`disks` includes /tmp when it is a filesystem of its own. `areas` goes by path.

    `unmounted_cards` are the microSD slots whose card, in or not, could not be looked at.
    """

    at: datetime
    home: str | None
    disks: tuple[Space, ...]
    areas: tuple[AreaUsage, ...]
    containers: tuple[ContainerUsage, ...]
    unmounted_cards: tuple[str, ...]
    problems: tuple[ReadError, ...]


def _above(path: str, target: str) -> bool:
    """Whether `path` is `target` or is under it."""
    return target == "/" or path == target or path.startswith(f"{target}/")


def _is_system(path: str) -> bool:
    return any(_above(path, place) for place in SYSTEM) and not any(_above(path, place) for place in NOT_SYSTEM)


def _moved(path: str, source: str, target: str) -> str:
    """`path`, which is in `source`, if it were in `target`."""
    rest = path[len(source.rstrip("/")) :].strip("/")
    return f"{target.rstrip('/')}/{rest}" if rest else target


class _Place(NamedTuple):
    """A directory of a filesystem, whatever the paths that show it."""

    device: str | None
    directory: str


class _Tree:
    """The mounts, and what each path shows."""

    def __init__(self, mounts: Iterable[Mount]) -> None:
        self.mounts = {mount.target: mount for mount in mounts}
        self._by_depth = sorted(self.mounts, key=len, reverse=True)

    def mount(self, path: str) -> Mount | None:
        """The one that holds `path`; None in a container where `/` is missing from the mounts."""
        return next((self.mounts[target] for target in self._by_depth if _above(path, target)), None)

    def place(self, path: str) -> _Place:
        mount = self.mount(path)
        return _Place(None, path) if mount is None else _Place(mount.device, _moved(path, mount.target, mount.subtree))

    def shown(self, place: _Place, start: str) -> str | None:
        """The path of `place` in a walk from `start`; None if it does not get there."""
        top = self.place(start)
        if top.device != place.device or not _above(place.directory, top.directory):
            return None
        path = _moved(place.directory, top.directory, start)
        return path if self.mount(path) is self.mount(start) else None

    def inside(self, path: str) -> list[str]:
        """The mounts that cut a walk from `path`."""
        mount = self.mount(path)
        return [
            target
            for target in self.mounts
            if target != path and _above(target, path) and self.mount(target.rpartition("/")[0] or "/") is mount
        ]


def _disk_finder(tree: _Tree, disks: list[Space]) -> Callable[[str], str | None]:
    """What gives the target of the disk where a path is."""
    # Without a mount for `/`, its device is None, as that of the paths that no mount holds.
    targets = {tree.place(disk.target).device: disk.target for disk in disks}
    return lambda path: targets.get(tree.place(path).device)


def _data_mounts(tree: _Tree, disks: Iterable[Space], home: str | None) -> tuple[list[str], list[str]]:
    """The mounts that are not of the system nor in a place of the catalog, and which places are a `{disk}`.

    A disk of the system can be mounted elsewhere too, whole or in part: that shows nothing that is not of the system.
    """

    def holds_home(target: str) -> bool:
        return home is not None and _above(home, target)

    known = Patterns(load_patterns(home, ())).roots()
    data, places = [], []
    for disk in disks:
        mounts = [mount for mount in tree.mounts.values() if mount.device == tree.place(disk.target).device]
        found = []
        for mount in mounts:
            if mount.target == "/" or holds_home(mount.target) or _is_system(mount.target):
                continue
            in_catalog = any(_above(mount.target, root) for root in known)
            if in_catalog and mount.target != disk.target:
                continue
            if any(_shows_system(mount, other, holds_home(other.target)) for other in mounts):
                continue
            found.append((len(mount.subtree), in_catalog, len(mount.target), mount.target))
        chosen: list[str] = []
        for *_, target in sorted(found):
            if all(tree.shown(tree.place(target), other) is None for other in chosen):
                chosen.append(target)
        data += [target for *_, target in found]
        places += chosen
    return data, places


def _shows_system(mount: Mount, other: Mount, holds_home: bool) -> bool:
    """Whether `mount` shows what `other`, of the same disk, has as part of the system."""
    if other.target == "/" and _above(other.subtree, mount.subtree):
        return True
    if not _above(mount.subtree, other.subtree):
        return False
    return other.target == "/" or holds_home or (_is_system(other.target) and mount.subtree != other.subtree)


def _once(tree: _Tree, candidates: Iterable[str], rank: Callable[[str], int]) -> tuple[list[str], set[str]]:
    """Where to start and what to leave out, so that each directory of `candidates` is looked at by one path.

    Of the paths that show a directory, the one of highest rank stays and, among equals, that of the widest walk.
    """
    pending: dict[_Place, set[str]] = {}
    for path in candidates:
        pending.setdefault(tree.place(path), set()).add(path)
    starts: list[str] = []
    left_out: set[str] = set()

    def reached(place: _Place) -> Iterable[str]:
        for start in starts:
            path = tree.shown(place, start)
            if path and not any(_above(path, out) and _above(out, start) for out in left_out):
                yield path

    while pending:
        # From the top of each filesystem down: the walks that could get to a place are already decided.
        place = min(pending, key=lambda place: len(place.directory))
        walked = set(reached(place))
        paths = pending.pop(place) | walked
        best = min(paths, key=lambda path: (-rank(path), path not in walked, len(path), path))
        if best not in walked:
            starts.append(best)
        paths.remove(best)
        left_out |= paths
        # What a mount hides in the path that stays can still be seen by the others.
        for target in tree.inside(best):
            for path in paths:
                hidden = _moved(target, best, path)
                if tree.mount(hidden) is tree.mount(path):
                    pending.setdefault(tree.place(hidden), set()).add(hidden)
    return starts, left_out


def _ranking(home: str | None, catalog: Iterable[Pattern], patterns: Patterns) -> Callable[[str], int]:
    """How much the catalog says of a path, to choose among those that show the same directory."""
    owned = Patterns(pattern for pattern in catalog if pattern.owner is not None).roots()

    def rank(path: str) -> int:
        # Nearly all of the catalog hangs from it.
        if path == home:
            return 3
        area = patterns.locate(path)[1]
        # Not when a place around gives the owner: a bind in a cache does not make a cache of what it shows.
        if area.owner is not None and area.path == path:
            return 2
        return 1 if any(_above(root, path) for root in owned) else 0

    return rank


def _step(tree: _Tree, patterns: Patterns, start: str) -> Step:
    """Where a walk starts. A mount inside an area is one apart: it can be of another disk.

    What it shows was put there by somebody, so it does not come back as the rest of a cache does.
    """
    positions, area = patterns.locate(start)
    if start in tree.mounts and area.path != start:
        is_kept = area.area_class in (AreaClass.OUTPUT, AreaClass.PERSONAL)
        area = Area(start, area.owner, area.area_class if is_kept else None)
    return Step(start, positions, area)


def _not_looked_at(
    tree: _Tree, patterns: Patterns, home: str | None, find: Callable[[str], str | None]
) -> set[Area]:
    """What is in none of the disks, such as a network share, where the catalog or a walk gets to. It is not touched."""
    roots = patterns.roots()

    def in_catalog(path: str) -> bool:
        return any(_above(path, root) for root in roots)

    paths = {target for target in tree.mounts if find(target) is None and target in roots}
    # Those that cut a walk; one inside another that is not looked at adds nothing.
    paths |= {
        target
        for target in tree.mounts
        if find(target) is None and in_catalog(target) and find(target.rpartition("/")[0] or "/") is not None
    }
    # Whether the places of the catalog are there cannot be asked, so the mount that would hold them is what is said.
    for mount in (tree.mount(root) for root in roots if find(root) is None):
        if mount is not None and not in_catalog(mount.target) and not (home and _above(home, mount.target)):
            paths.add(mount.target)
    if home and find(home) is None:
        paths.add(home)
    return {patterns.locate(path)[1]._replace(path=path) for path in paths}


def survey(platform: Platform, clock: Callable[[], datetime] = now) -> Survey:
    """Look at the disks. Nothing changes and nothing is sent."""
    at = clock()
    problems: list[ReadError] = []
    home = None
    try:
        home = platform.home()
    except ReadError as error:
        problems.append(error)
    try:
        mounts = platform.mounts()
        listing = platform.disks()
    except ReadError as error:
        # Without the mounts, a walk could enter a network share.
        containers = platform.container_usage()
        return Survey(at, home, (), (), containers.items, (), (*problems, error, *containers.problems))
    disks = list(listing.items)
    problems += listing.problems
    try:
        temporary = platform.temporary()
        devices = {mount.target: mount.device for mount in mounts}
        own = devices.get(temporary.target)
        if own is not None and own not in {devices.get(disk.target) for disk in disks}:
            disks.append(temporary)
    except ReadError as error:
        problems.append(error)

    tree = _Tree(mounts)
    find = _disk_finder(tree, disks)
    data, places = _data_mounts(tree, listing.items, home)
    catalog = load_patterns(home, places)
    patterns = Patterns(catalog)
    roots = patterns.roots()
    # A walk does not go through a mount, so each one inside a place is looked at apart.
    cuts = [target for target in tree.mounts if any(_above(target, root) for root in roots)]
    known = [path for path in (*roots, *cuts, *data) if find(path) is not None]
    starts, left_out = _once(tree, known, _ranking(home, catalog, patterns))
    steps = [_step(tree, patterns, start) for start in sorted(starts)]
    walker = Walker(platform, patterns, frozenset(left_out.union(tree.mounts)))
    tallies, containers = walk(walker, steps, platform.container_usage)
    for area in _not_looked_at(tree, patterns, home, find):
        tallies.setdefault(area, Tally()).unread += 1
    problems += containers.problems
    try:
        cards = platform.unmounted_cards()
        problems += cards.problems
    except ReadError as error:
        problems.append(error)
        cards = None
    return Survey(
        at,
        home,
        tuple(disks),
        _usages(tallies, find),
        containers.items,
        cards.items if cards else (),
        tuple(problems),
    )


def _usages(tallies: Mapping[Area, Tally], disk: Callable[[str], str | None]) -> tuple[AreaUsage, ...]:
    """The areas by path. A file with names in several counts in the first one."""
    counted: set[tuple[int, int]] = set()
    usages = []
    for area in sorted(tallies, key=lambda area: area.path):
        tally = tallies[area]
        size = tally.size + sum(size for link, size in tally.links.items() if link not in counted)
        counted.update(tally.links)
        usages.append(AreaUsage(area, disk(area.path), size, tally.unread))
    return tuple(usages)


def document(found: Survey) -> dict[str, object]:
    """The survey as `gvsh.space/0`."""

    def name(value: str | None) -> str | None:
        return None if value is None else utf8(value)

    return {
        "kind": KIND,
        "at": found.at.isoformat(),
        "disks": [
            {
                "target": name(disk.target),
                "total": disk.total,
                "used": disk.used,
                "available": disk.available,
                "read_only": disk.read_only,
            }
            for disk in found.disks
        ],
        "areas": [
            {
                "path": name(usage.area.path),
                "disk": name(usage.disk),
                "owner": usage.area.owner
                and {"kind": usage.area.owner.kind.value, "name": name(usage.area.owner.name)},
                "class": usage.area.area_class and usage.area.area_class.value,
                "bytes": usage.size,
                "unread": usage.unread,
            }
            for usage in found.areas
        ],
        "containers": [
            {
                "engine": usage.engine,
                "kind": usage.kind,
                "count": usage.count,
                "active": usage.active,
                "bytes": usage.size,
                "unused": usage.unused,
            }
            for usage in found.containers
        ],
        "unmounted_cards": [name(slot) for slot in found.unmounted_cards],
        "problems": [{"source": name(error.source), "reason": error.reason.value} for error in found.problems],
    }
