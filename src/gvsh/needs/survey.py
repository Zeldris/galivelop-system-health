"""Each need against the machine, and its document gvsh.need/0. It only reads."""

import os
import re
from collections.abc import Callable, Hashable
from dataclasses import dataclass
from datetime import datetime
from typing import NamedTuple, TypeVar

from gvsh.clock import now
from gvsh.names import utf8
from gvsh.needs.catalog import CONSTRAINT, Catalog, Tool, load_catalog
from gvsh.needs.model import Found, Kind, Need, Result, Status, Why
from gvsh.platforms import Platform, ReadError, Reason

KIND = "gvsh.need/0"
# Blender takes a while to start.
VERSION_SECONDS = 30
_VERSION = re.compile(r"\d+(?:\.\d+)+")
# The program that enters a box: without it, what is in one cannot be used.
BOX_PROGRAM = "distrobox"

T = TypeVar("T")


class RepoNeeds(NamedTuple):
    repo: str
    read: str
    results: tuple[Result, ...]


@dataclass(frozen=True)
class Survey:
    at: datetime
    home: str | None
    repos: tuple[RepoNeeds, ...]


def _numbers(version: str) -> tuple[int, ...]:
    return tuple(int(part) for part in version.split("."))


def satisfies(version: str, constraint: str) -> bool:
    """Numbers against numbers, the shortest padded with zeros."""
    operator, wanted = CONSTRAINT.fullmatch(constraint).groups()
    have, want = _numbers(version), _numbers(wanted)
    length = max(len(have), len(want))
    have += (0,) * (length - len(have))
    want += (0,) * (length - len(want))
    return have == want if operator == "==" else have >= want


class _Machine:
    """The platform, asked once for each thing whatever needs it; what could not be read is kept too."""

    def __init__(self, platform: Platform, catalog: Catalog) -> None:
        self._platform = platform
        self._catalog = catalog
        self._answers: dict[Hashable, tuple[object, ReadError | None]] = {}

    def _once(self, key: Hashable, ask: Callable[[], T]) -> T:
        if key not in self._answers:
            try:
                self._answers[key] = ask(), None
            except ReadError as error:
                self._answers[key] = None, error
        value, error = self._answers[key]
        if error is not None:
            raise error
        return value

    def home(self) -> str:
        return self._once("home", self._platform.home)

    def _expand(self, path: str) -> str:
        """Raises ReadError when `~` is in it and there is no home."""
        if path != "~" and not path.startswith("~/"):
            return path
        return self.home().rstrip("/") + path[1:] or "/"

    def _places(self, name: str) -> tuple[list[str], ReadError | None]:
        """Where the catalogue says it can be besides PATH, and why one of those cannot be known."""
        places, unread = [], None
        for place in self._catalog.tools.get(name, Tool()).places:
            try:
                places.append(self._expand(place))
            except ReadError as error:
                unread = error
        return places, unread

    def _program(self, name: str) -> str | None:
        def ask() -> str | None:
            places, unread = self._places(name)
            found = self._platform.program(name, places)
            if found is None and unread is not None:
                raise unread
            return found

        return self._once(("program", name), ask)

    def _versions(self, name: str, path: str) -> tuple[str, ...]:
        command = (path, *self._catalog.tools[name].version)
        output = self._once(("version", path), lambda: self._platform.output(command, VERSION_SECONDS))
        return tuple(_VERSION.findall(output))

    def check(self, need: Need) -> Result:
        check = {Kind.TOOL: self._tool, Kind.SPACE: self._space, Kind.SERVICE: self._service}[need.kind]
        try:
            return check(need)
        except ReadError as error:
            return Result(need, Status.UNKNOWN, Why.UNREAD, problem=error)

    def _tool(self, need: Need) -> Result:
        try:
            path = self._program(need.name)
        except ReadError as error:
            # A folder that does the job makes up for not having looked everywhere.
            folder = self._folder(need)[0]
            if folder is None:
                raise error
            return Result(need, Status.MET, found=Found(folder))
        if path is not None:
            return self._found(need, path)
        folder, unread = self._folder(need)
        if folder is not None:
            return Result(need, Status.MET, found=Found(folder))
        if unread is not None:
            raise unread
        if need.box is not None and need.box in self._once("boxes", self._platform.boxes):
            if self._once(("program", BOX_PROGRAM), lambda: self._platform.program(BOX_PROGRAM)) is not None:
                return Result(need, Status.UNKNOWN, Why.BOXED)
        return Result(need, Status.MISSING, Why.ABSENT)

    def _folder(self, need: Need) -> tuple[str | None, ReadError | None]:
        """The first of the folders that do the job that is there, and what could not be looked at."""
        unread = None
        for folder in need.folders:
            try:
                path = self._expand(folder)
                place = self._once(("place", path), lambda: self._platform.place(path))
            except ReadError as error:
                unread = unread or error
                continue
            if place.exists:
                return place.path, None
        return None, unread

    def _found(self, need: Need, path: str) -> Result:
        """With a version asked, the one of PATH and then that of each place: the first that has it wins. If none does,
        one that could not be read keeps it from being said to be missing."""
        if need.version is None:
            return Result(need, Status.MET, found=Found(path))
        places, lost = self._places(need.name)
        others = (f"{place.rstrip('/')}/{need.name}" for place in places if os.path.isabs(place))
        short = doubt = None
        for candidate in dict.fromkeys((path, *others)):
            try:
                result = self._judge(need, candidate)
            except ReadError as error:
                # A place without the program is not one that could not be read.
                if candidate == path or error.reason is not Reason.MISSING:
                    doubt = doubt or Result(need, Status.UNKNOWN, Why.UNREAD, problem=error)
                continue
            if result.status is Status.MET:
                return result
            if result.status is Status.UNKNOWN:
                doubt = doubt or result
            else:
                short = short or result
        if lost is not None:
            doubt = doubt or Result(need, Status.UNKNOWN, Why.UNREAD, problem=lost)
        return doubt or short

    def _judge(self, need: Need, path: str) -> Result:
        """The version of one program against the one asked; raises ReadError."""
        versions = self._versions(need.name, path)
        # An empty list says that it is not installed; a program that does not say its own version says nothing.
        if not versions and not self._catalog.tools[need.name].lists:
            return Result(need, Status.UNKNOWN, Why.NO_VERSION, Found(path))
        good = [version for version in versions if satisfies(version, need.version)]
        found = Found(path, max(good or versions, key=_numbers, default=None))
        if good:
            return Result(need, Status.MET, found=found)
        return Result(need, Status.MISSING, Why.VERSION, found)

    def _space(self, need: Need) -> Result:
        folder = self._expand(need.name)
        place = self._once(("place", folder), lambda: self._platform.place(folder))
        available = 0 if place.room.read_only else place.room.available
        if available >= need.bytes:
            return Result(need, Status.MET, there=available)
        # What is already in it counts; without it being there, nothing is.
        held, problem = self._once(("held", place.path), lambda: self._held(place.path)) if place.exists else (0, None)
        there = held + available
        if there >= need.bytes:
            return Result(need, Status.MET, there=there)
        if problem is not None:
            return Result(need, Status.UNKNOWN, Why.UNREAD, problem=problem)
        return Result(need, Status.MISSING, Why.ROOM, there=there)

    def _held(self, path: str) -> tuple[int, ReadError | None]:
        """The bytes under a directory, a file with several names once, and what could not be looked at."""
        size, links, problem = 0, {}, None
        pending = [path]
        while pending:
            directory = pending.pop()
            try:
                folder = self._platform.folder(directory)
            except ReadError as error:
                # One that is gone since it was listed holds nothing.
                if error.reason is not Reason.MISSING:
                    problem = problem or error
                continue
            if folder.unread:
                problem = problem or ReadError(directory, Reason.FAILED)
            size += folder.size
            links.update(folder.links)
            pending += (f"{directory.rstrip('/')}/{name}" for name in folder.folders)
        return size + sum(links.values()), problem

    def _service(self, need: Need) -> Result:
        port = self._catalog.ports[need.name]
        if self._once(("port", port), lambda: self._platform.listening(port)):
            return Result(need, Status.MET)
        return Result(need, Status.MISSING, Why.SILENT)


def survey_needs(
    platform: Platform, repo: str | None = None, catalog: Catalog | None = None, clock: Callable[[], datetime] = now
) -> Survey:
    """The needs of `repo`, or of all of them, against the machine. Nothing changes and nothing is sent."""
    catalog = load_catalog() if catalog is None else catalog
    at = clock()
    machine = _Machine(platform, catalog)
    repos = tuple(
        RepoNeeds(entry.name, entry.read, tuple(machine.check(need) for need in entry.needs))
        for entry in catalog.repos
        if repo is None or entry.name == repo
    )
    try:
        home = machine.home()
    except ReadError:
        home = None
    return Survey(at, home, repos)


def document(found: Survey) -> dict[str, object]:
    """The survey as `gvsh.need/0`."""

    def name(value: str | None) -> str | None:
        return None if value is None else utf8(value)

    def need(result: Result) -> dict[str, object]:
        asked = result.need
        return {
            "kind": asked.kind.value,
            "name": name(asked.name),
            "use": asked.use.value,
            "version": asked.version,
            "bytes": asked.bytes,
            "there": result.there,
            "status": result.status.value,
            "why": result.why and result.why.value,
            "found": result.found and {"path": name(result.found.path), "version": result.found.version},
            "box": name(asked.box),
            "source": name(asked.source),
            "problem": result.problem
            and {"source": name(result.problem.source), "reason": result.problem.reason.value},
        }

    return {
        "kind": KIND,
        "at": found.at.isoformat(),
        "repos": [
            {"repo": entry.repo, "read": entry.read, "needs": [need(result) for result in entry.results]}
            for entry in found.repos
        ],
    }
