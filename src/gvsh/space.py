"""What `gvsh space` prints for a person."""

from collections import defaultdict
from collections.abc import Iterable, Iterator

from gvsh.amounts import size
from gvsh.areas import Area, AreaClass, AreaUsage, Owner, OwnerKind, Survey
from gvsh.names import plain
from gvsh.platforms import Space
from gvsh.texts import Texts

# The rest are only added up: the JSON has them all.
OWNERS_SHOWN = 10
AREAS_SHOWN = 5


def _largest(sizes: dict, shown: int) -> tuple[list, list]:
    """The (key, size) pairs, largest first: those that are named and the others."""
    ordered = sorted(sizes.items(), key=lambda pair: -pair[1])
    return ordered[:shown], ordered[shown:]


def _add_up(pairs: Iterable[tuple[object, int]]) -> dict:
    sums: dict = defaultdict(int)
    for key, value in pairs:
        sums[key] += value
    return sums


class _Page:
    def __init__(self, found: Survey, texts: Texts) -> None:
        self._found = found
        self._texts = texts

    def _path(self, path: str) -> str:
        home = self._found.home
        if home and (path == home or path.startswith(f"{home}/")):
            path = f"~{path[len(home):]}"
        return plain(path)

    def _owner(self, owner: Owner) -> str:
        if owner.kind is OwnerKind.APP:
            return plain(owner.name)
        return self._texts(f"owner.{owner.kind.value}", name=plain(owner.name or ""))

    def _class(self, area_class: AreaClass | None) -> str:
        return self._texts(f"class.{area_class.value if area_class else 'unknown'}")

    def _line(self, value: int, text: str) -> str:
        return f"  {size(value, self._texts):>9}  {text}"

    def _list(self, sizes: dict[str, int]) -> str:
        """Areas in one line, largest first."""
        shown, others = _largest(sizes, AREAS_SHOWN)
        items = [f"{self._path(path)} ({size(value, self._texts)})" for path, value in shown]
        if others:
            items.append(self._texts("space.more", count=len(others)))
        return ", ".join(items)

    def _disk(self, disk: Space) -> Iterator[str]:
        """The disk and, largest first, its owners; what has none and what is not shared out go last."""
        texts = self._texts
        yield texts(
            "space.disk",
            disk=plain(disk.target),
            **{name: size(getattr(disk, name), texts) for name in ("used", "total", "available")},
        )
        usages = [usage for usage in self._found.areas if usage.disk == disk.target and usage.size > 0]
        shown, others = _largest(
            _add_up((usage.area.owner, usage.size) for usage in usages if usage.area.owner), OWNERS_SHOWN
        )
        for owner, total in shown:
            classes = _add_up((usage.area.area_class, usage.size) for usage in usages if usage.area.owner == owner)
            parts, _ = _largest(classes, len(classes))
            split = ", ".join(
                self._class(area_class) + (f" {size(value, texts)}" if len(parts) > 1 else "")
                for area_class, value in parts
            )
            yield self._line(total, f"{self._owner(owner)}: {split}")
        if others:
            yield self._line(sum(value for _, value in others), texts("space.more_owners", count=len(others)))
        unknown = {usage.area.path: usage.size for usage in usages if usage.area.owner is None}
        if unknown:
            yield self._line(sum(unknown.values()), texts("space.no_owner", items=self._list(unknown)))
        rest = disk.used - sum(usage.size for usage in usages)
        if rest > 0:
            yield self._line(rest, texts("space.rest"))
        elif rest < 0:
            yield f"  {texts('space.over')}"

    def _classes(self) -> Iterator[str]:
        sums = _add_up((usage.area.area_class, usage.size) for usage in self._found.areas if usage.size > 0)
        if not sums:
            return
        yield self._texts("space.classes")
        for area_class in (*AreaClass, None):
            if area_class in sums:
                yield self._line(sums[area_class], self._class(area_class))

    def _regenerable(self) -> Iterator[str]:
        sizes = {usage.area: usage.size for usage in self._found.areas if _comes_back(usage)}
        if not sizes:
            return
        yield self._texts("space.regenerable")
        shown, others = _largest(sizes, AREAS_SHOWN)
        area: Area
        for area, value in shown:
            yield self._line(value, f"{self._path(area.path)} ({self._owner(area.owner)})")
        if others:
            yield self._line(sum(value for _, value in others), self._texts("space.more", count=len(others)))

    def _containers(self) -> Iterator[str]:
        engines = dict.fromkeys(usage.engine for usage in self._found.containers)
        for engine in engines:
            yield self._texts("space.containers", engine=engine)
            for usage in self._found.containers:
                if usage.engine == engine:
                    kind = self._texts(f"container.{usage.kind}", count=usage.count, active=usage.active)
                    unused = size(usage.unused, self._texts)
                    yield self._line(usage.size, self._texts("space.container", kind=kind, unused=unused))

    def _unseen(self) -> Iterator[str]:
        found, texts = self._found, self._texts
        lines = [texts("space.no_card", slot=plain(slot)) for slot in found.unmounted_cards]
        # Without a disk it was not entered on purpose, so it is not said to take more.
        elsewhere = [usage.area.path for usage in found.areas if usage.unread and usage.disk is None]
        lines += [texts("space.elsewhere", path=self._path(path)) for path in elsewhere[:AREAS_SHOWN]]
        if len(elsewhere) > AREAS_SHOWN:
            lines.append(texts("space.more", count=len(elsewhere) - AREAS_SHOWN))
        unread = {usage.area.path: usage.unread for usage in found.areas if usage.unread and usage.disk is not None}
        shown, others = _largest(unread, AREAS_SHOWN)
        lines += [texts("space.unread", path=self._path(path), count=count) for path, count in shown]
        if others:
            lines.append(texts("space.unread_more", count=len(others)))
        lines += [f"{plain(error.source)} ({texts(f'reason.{error.reason.value}')})" for error in found.problems]
        if lines:
            yield texts("space.unseen")
            yield from (f"  {line}" for line in lines)

    def blocks(self) -> Iterator[list[str]]:
        # Those with nothing to tell go together, one line each.
        alone = []
        for disk in self._found.disks:
            lines = list(self._disk(disk))
            if len(lines) > 1:
                yield lines
            else:
                alone += lines
        yield alone
        for block in (self._classes, self._regenerable, self._containers, self._unseen):
            yield list(block())


def _comes_back(usage: AreaUsage) -> bool:
    return usage.area.area_class is AreaClass.REGENERABLE and usage.size > 0


def render(found: Survey, texts: Texts) -> str:
    """The disks with who takes what, what each class adds up to, and what could not be looked at."""
    return "\n\n".join("\n".join(block) for block in _Page(found, texts).blocks() if block)
