"""Who takes what, and its document gvsh.space/0."""

from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import datetime

from gvsh.areas.catalog import Patterns, load_patterns
from gvsh.areas.model import Area
from gvsh.areas.walk import Step, Tally, Walker, walk
from gvsh.clock import now
from gvsh.names import utf8
from gvsh.platforms import ContainerUsage, Mount, Platform, ReadError, Space

KIND = "gvsh.space/0"
# Where a disk of the system is mounted: only what the catalog names is looked at there.
SYSTEM = ("/boot", "/efi", "/esp", "/etc", "/usr", "/var")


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


def _disk_finder(mounts: tuple[Mount, ...], disks: list[Space]) -> Callable[[str], str | None]:
    """What gives the target of the disk where a path is."""
    devices = {mount.target: mount.device for mount in mounts}
    targets = {devices.get(disk.target): disk.target for disk in disks}
    by_depth = sorted(devices, key=len, reverse=True)

    def find(path: str) -> str | None:
        target = next((target for target in by_depth if _above(path, target)), None)
        # In a container, `/` can be missing from the mounts.
        return targets.get(devices.get(target))

    return find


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

    others = [
        disk.target
        for disk in listing.items
        if disk.target != "/"
        and not (home and _above(home, disk.target))
        and not any(_above(disk.target, place) for place in SYSTEM)
    ]
    patterns = Patterns(load_patterns(home, others))
    find = _disk_finder(mounts, disks)
    targets = {mount.target for mount in mounts}
    roots = patterns.roots()
    # A walk does not go through a mount, so a place that is one is a start even if a wider place holds it.
    starts = {
        root for root in roots if root in targets or not any(root != wide and _above(root, wide) for wide in roots)
    }
    # What is in none of the disks can be a network share.
    known = {start for start in starts if find(start) is not None}
    stops = frozenset(targets | known)
    steps = [Step(start, *patterns.locate(start)) for start in sorted(known)]
    tallies, containers = walk(Walker(platform, patterns, stops), steps, platform.container_usage)
    if home in starts - known:
        tallies[Area(home)] = Tally(unread=1)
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
