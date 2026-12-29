"""The walk that adds up what each area takes.

It is the slow part, so several processes share it: threads would take turns, because most of the work is Python's.
"""

import contextlib
import multiprocessing
import os
import re
import signal
from collections.abc import Callable, Iterable
from concurrent.futures import FIRST_COMPLETED, Future, ProcessPoolExecutor, wait
from dataclasses import dataclass, field
from typing import NamedTuple, TypeVar

from gvsh.areas.catalog import Patterns
from gvsh.areas.model import Area, AreaClass, Owner, OwnerKind
from gvsh.platforms import Folder, Platform, ReadError, Reason

T = TypeVar("T")

WORKERS = 4
# The walk gives way to whoever is working.
NICENESS = 10
# Directories that a process looks at before it hands back what is left, to be shared again.
BATCH = 1000
# Directories that are handed to a process at a time.
SHARE = 32
# https://bford.info/cachedir/
CACHE_TAG = "CACHEDIR.TAG"
CACHE_SIGNATURE = "Signature: 8a477f597d28d172789f06886806bc55"


@dataclass
class Tally:
    """What an area takes, in bytes; `links` has apart the files with several names, by what identifies them."""

    size: int = 0
    unread: int = 0
    links: dict[tuple[int, int], int] = field(default_factory=dict)


class Step(NamedTuple):
    """A directory to look at: where it is in the patterns and the area it is in."""

    path: str
    positions: tuple[int, ...]
    area: Area


class Walker:
    """Looks at directories. `stops` are those that another walk, or none, looks at."""

    def __init__(self, platform: Platform, patterns: Patterns, stops: frozenset[str]) -> None:
        self._platform = platform
        self._patterns = patterns
        self._stops = stops

    def walk(self, steps: Iterable[Step]) -> tuple[dict[Area, Tally], list[Step]]:
        """What was added up, and the directories that are left to look at."""
        tallies: dict[Area, Tally] = {}
        pending = list(steps)
        for _ in range(BATCH):
            if not pending:
                break
            step = pending.pop()
            try:
                folder = self._platform.folder(step.path)
            except ReadError as error:
                # One that is gone since it was listed takes nothing.
                if error.reason is not Reason.MISSING:
                    tallies.setdefault(step.area, Tally()).unread += 1
                continue
            area = self._refine(step.area, step.path, folder)
            tally = tallies.setdefault(area, Tally())
            tally.size += folder.size
            tally.unread += folder.unread
            tally.links.update(folder.links)
            pending.extend(self._inside(step, area, folder))
        return tallies, pending

    def _inside(self, step: Step, area: Area, folder: Folder) -> Iterable[Step]:
        for name in folder.folders:
            path = f"{step.path}/{name}"
            if path in self._stops:
                continue
            positions = self._patterns.step(step.positions, name) if step.positions else ()
            known = self._patterns.area(positions, path) if positions else None
            if known is None and name == "node_modules" and "package.json" in folder.files and _is_work(area):
                known = Area(path, area.owner, AreaClass.DOWNLOADABLE)
            yield Step(path, positions, known or area)

    def _refine(self, area: Area, path: str, folder: Folder) -> Area:
        """The area of a directory, which what is in it can tell apart from the one around."""
        if area.owner is None or area.owner.kind is OwnerKind.PERSON:
            if ".git" in folder.folders or ".git" in folder.files:
                return Area(path, Owner(OwnerKind.REPO, self._repo(path, folder)), AreaClass.OUTPUT)
        elif _is_work(area):
            # A virtual environment can carry the tag of the caches too, but it does not come back by itself.
            if "pyvenv.cfg" in folder.files:
                return Area(path, area.owner, AreaClass.DOWNLOADABLE)
            if CACHE_TAG in folder.files and self._text(f"{path}/{CACHE_TAG}").startswith(CACHE_SIGNATURE):
                return Area(path, area.owner, AreaClass.REGENERABLE)
        return area

    def _repo(self, path: str, folder: Folder) -> str:
        """The name of a repo: that of its remote `origin`, because a clone can be in a directory of any name."""
        if ".git" in folder.files:
            # Made with `git worktree`: it says where the main one is.
            main = re.match(r"gitdir: (/.+)/\.git/worktrees/[^/\n]+\n?\Z", self._text(f"{path}/.git"))
            path = main[1] if main else path
        section = re.search(r'^\[remote "origin"\]\n((?:[^\[].*\n?)*)', self._text(f"{path}/.git/config"), re.MULTILINE)
        url = re.search(r"^\s*url\s*=\s*(.+?)/*\s*$", section[1], re.MULTILINE) if section else None
        # Only its last part: an address can carry a password.
        name = re.split(r"[/:]", url[1])[-1].removesuffix(".git") if url else ""
        return path.rpartition("/")[2] if name in ("", ".", "..") else name

    def _text(self, path: str) -> str:
        try:
            return self._platform.text(path)
        except ReadError:
            return ""


def _is_work(area: Area) -> bool:
    return area.owner is not None and area.owner.kind is OwnerKind.REPO and area.area_class is AreaClass.OUTPUT


# Of each process: it inherits them, because a platform cannot be sent to it.
_walker: Walker
_aside: Callable[[], object]


def _start(walker: Walker, aside: Callable[[], object]) -> None:
    global _walker, _aside
    _walker, _aside = walker, aside
    # Ctrl-C reaches every process: the main one stops the others.
    signal.signal(signal.SIGINT, signal.SIG_IGN)
    with contextlib.suppress(OSError):
        os.nice(NICENESS)


def _walk(steps: list[Step]) -> tuple[dict[Area, Tally], list[Step]]:
    return _walker.walk(steps)


def _run_aside() -> object:
    return _aside()


def walk(walker: Walker, steps: Iterable[Step], aside: Callable[[], T]) -> tuple[dict[Area, Tally], T]:
    """What each area takes from `steps` down, and what `aside` gives, which runs meanwhile."""
    tallies: dict[Area, Tally] = {}
    context = multiprocessing.get_context("fork")
    pool = ProcessPoolExecutor(WORKERS + 1, context, _start, (walker, aside))
    try:
        beside = pool.submit(_run_aside)
        running: set[Future] = {pool.submit(_walk, [step]) for step in steps}
        while running:
            done, running = wait(running, return_when=FIRST_COMPLETED)
            for future in done:
                found, left = future.result()
                for area, tally in found.items():
                    total = tallies.setdefault(area, Tally())
                    total.size += tally.size
                    total.unread += tally.unread
                    total.links.update(tally.links)
                running |= {pool.submit(_walk, left[at : at + SHARE]) for at in range(0, len(left), SHARE)}
        return tallies, beside.result()
    finally:
        pool.shutdown(cancel_futures=True)
