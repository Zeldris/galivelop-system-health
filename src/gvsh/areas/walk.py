"""The walk that adds up what each area takes.

It is the slow part, so several processes share it: threads would take turns, because most of the work is Python's.
"""

import contextlib
import multiprocessing
import os
import posixpath
import re
import signal
from collections.abc import Callable, Iterable
from concurrent.futures import FIRST_COMPLETED, Future, ProcessPoolExecutor, wait
from concurrent.futures.process import BrokenProcessPool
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
# The tag is also in caches of downloads, so it is not enough to say that a cache comes back by itself.
REBUILT_CACHES = frozenset({".mypy_cache", ".pytest_cache", ".ruff_cache"})
CARGO_TARGET = ".rustc_info.json"
# All that a virtual environment has at its top: with anything else, somebody works in it.
VENV = "pyvenv.cfg"
VENV_FOLDERS = frozenset({"bin", "etc", "include", "lib", "lib64", "share"})
VENV_FILES = frozenset({VENV, "pyvenv.cfg.bak", ".gitignore", ".lock", CACHE_TAG})
# From <linux/prctl.h>.
PR_SET_PDEATHSIG = 1
# Seconds that a process has to end once it is told to: to stop what it runs, or to finish handing over a result.
STOP_SECONDS = 5
HAND_OVER_SECONDS = 0.2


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
        is_clone = ".git" in folder.folders
        # A worktree or a submodule.
        is_linked = ".git" in folder.files
        if area.owner is None or area.owner.kind is OwnerKind.PERSON:
            if is_clone or is_linked:
                return Area(path, Owner(OwnerKind.REPO, self._repo(path, folder)), AreaClass.OUTPUT)
        elif area.owner.kind is OwnerKind.REPO:
            if _is_work(area) and path == area.path:
                # The top of a repo is never less than its work.
                return area
            if is_clone:
                return Area(path, Owner(OwnerKind.REPO, self._repo(path, folder)), AreaClass.OUTPUT)
            if is_linked:
                # It can have changes that are nowhere else, also inside something that can be made again.
                return area if _is_work(area) else Area(path, area.owner, AreaClass.OUTPUT)
            if _is_work(area) and not folder.unread:
                return self._made(area, path, folder)
        return area

    def _made(self, area: Area, path: str, folder: Folder) -> Area:
        """The area of a directory in the work of a repo: apart if a tool made it."""
        # A virtual environment can carry the tag of the caches too, but it does not come back by itself.
        if VENV in folder.files:
            if VENV_FOLDERS.issuperset(folder.folders) and VENV_FILES.issuperset(folder.files):
                return Area(path, area.owner, AreaClass.DOWNLOADABLE)
        elif CACHE_TAG in folder.files and self._text(f"{path}/{CACHE_TAG}").startswith(CACHE_SIGNATURE):
            is_rebuilt = CARGO_TARGET in folder.files or posixpath.basename(path) in REBUILT_CACHES
            return Area(path, area.owner, AreaClass.REGENERABLE if is_rebuilt else None)
        return area

    def _repo(self, path: str, folder: Folder) -> str:
        """The name of a repo: that of its remote `origin`, because a clone can be in a directory of any name."""
        git = f"{path}/.git"
        if ".git" in folder.files:
            # Made with `git worktree`: it says where the main one is, which can be a bare one, `<name>.git`.
            pointer = re.match(r"gitdir: ([^\n\0]+)\n?\Z", self._text(git))
            target = posixpath.normpath(posixpath.join(path, pointer[1])) if pointer else ""
            main = re.fullmatch(r"(/.+\.git)/worktrees/[^/]+", target)
            if main:
                git = main[1]
                path = git.removesuffix(".git").rstrip("/")
        section = re.search(r'^\[remote "origin"\]\n((?:[^\[].*\n?)*)', self._text(f"{git}/config"), re.MULTILINE)
        url = re.search(r"^\s*url\s*=\s*(.+?)\s*$", section[1], re.MULTILINE) if section else None
        name = _last_part(url[1]) if url else ""
        return posixpath.basename(path) if name in ("", ".", "..") else name

    def _text(self, path: str) -> str:
        try:
            return self._platform.text(path)
        except ReadError:
            return ""


def _last_part(url: str) -> str:
    """The name at the end of the address of a repo; empty without one. The rest can carry a password or a token."""
    address = re.split(r"[?#]", url)[0]
    before, scheme, after = address.partition("://")
    rest = (after if scheme else before).rpartition("@")[2]
    route = rest.partition("/")[2] if scheme else rest
    return re.split(r"[/:]", route.rstrip("/"))[-1].removesuffix(".git")


def _is_work(area: Area) -> bool:
    return area.owner is not None and area.owner.kind is OwnerKind.REPO and area.area_class is AreaClass.OUTPUT


# Of each process: it inherits them, because a platform cannot be sent to it.
_walker: Walker
_aside: Callable[[], object]
_is_working = False
_is_ending = False


def _start(walker: Walker, aside: Callable[[], object], parent: int) -> None:
    global _walker, _aside
    _walker, _aside = walker, aside
    _end_with(parent)
    signal.signal(signal.SIGALRM, signal.SIG_DFL)
    signal.signal(signal.SIGTERM, _end)
    # Ctrl-C reaches every process: the main one stops the others.
    signal.signal(signal.SIGINT, signal.SIG_IGN)
    with contextlib.suppress(OSError):
        os.nice(NICENESS)


def _end_with(parent: int) -> None:
    """Have this process told to end when `parent` does, however it does; where that cannot be asked, go on."""
    with contextlib.suppress(ImportError, AttributeError, OSError):
        # Python can be built without it.
        import ctypes

        ctypes.CDLL(None).prctl(PR_SET_PDEATHSIG, ctypes.c_ulong(signal.SIGTERM))
    if os.getppid() != parent:
        # It ended before it was asked.
        os._exit(1)


def _end(*_: object) -> None:
    """End this process. An exception lets what it is doing stop the command that it runs.

    Between tasks it can be handing over a result, and half of one would leave the main process waiting for the rest.
    """
    global _is_ending
    if _is_ending:
        return
    _is_ending = True
    # The alarm ends the process if nothing else does.
    signal.setitimer(signal.ITIMER_REAL, STOP_SECONDS if _is_working else HAND_OVER_SECONDS)
    if _is_working:
        _stop_commands()
        raise SystemExit(1)


def _stop_commands() -> None:
    """Kill what this process runs: one that is only just starting has nobody yet who would do it on the exception."""
    main = os.getpid()
    with contextlib.suppress(OSError), open(f"/proc/{main}/task/{main}/children", encoding="ascii") as children:
        for child in map(int, children.read().split()):
            with contextlib.suppress(ProcessLookupError):
                if os.getpgid(child) == child:
                    os.killpg(child, signal.SIGKILL)
                else:
                    os.kill(child, signal.SIGKILL)


def _work(task: Callable[[], T]) -> T:
    """Run a task of the pool, which would catch the exception that ends the process and go on."""
    global _is_working
    try:
        _is_working = True
        if _is_ending:
            os._exit(1)
        return task()
    except SystemExit:
        os._exit(1)
    finally:
        _is_working = False


def _walk(steps: list[Step]) -> tuple[dict[Area, Tally], list[Step]]:
    return _work(lambda: _walker.walk(steps))


def _run_aside() -> object:
    return _work(_aside)


def walk(walker: Walker, steps: Iterable[Step], aside: Callable[[], T]) -> tuple[dict[Area, Tally], T]:
    """What each area takes from `steps` down, and what `aside` gives, which runs meanwhile.

    If a process is killed, as when memory runs out, the others end too. What was added up stays, and what was left
    counts as unread: to walk it again could take the memory again.
    """
    tallies: dict[Area, Tally] = {}
    running: dict[Future, list[Step]] = {}

    def share(steps: list[Step]) -> None:
        try:
            running[pool.submit(_walk, steps)] = steps
        except BrokenProcessPool:
            lose(steps)

    def lose(steps: list[Step]) -> None:
        for step in steps:
            tallies.setdefault(step.area, Tally()).unread += 1

    others = multiprocessing.active_children()
    context = multiprocessing.get_context("fork")
    pool = ProcessPoolExecutor(WORKERS + 1, context, _start, (walker, aside, os.getpid()))
    try:
        beside = pool.submit(_run_aside)
        for step in steps:
            share([step])
        while running:
            for future in wait(running, return_when=FIRST_COMPLETED).done:
                shared = running.pop(future)
                try:
                    found, left = future.result()
                except BrokenProcessPool:
                    lose(shared)
                    continue
                for area, tally in found.items():
                    total = tallies.setdefault(area, Tally())
                    total.size += tally.size
                    total.unread += tally.unread
                    total.links.update(tally.links)
                for at in range(0, len(left), SHARE):
                    share(left[at : at + SHARE])
        try:
            return tallies, beside.result()
        except BrokenProcessPool:
            return tallies, aside()
    except BaseException:
        # The pool would wait for what they are doing.
        for process in multiprocessing.active_children():
            if process not in others:
                process.terminate()
        raise
    finally:
        pool.shutdown(cancel_futures=True)
