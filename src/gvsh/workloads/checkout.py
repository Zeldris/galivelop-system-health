"""Finds the folder of a repo to measure, by its remote `origin`."""

import posixpath
from enum import Enum
from typing import NamedTuple

from gvsh.clones import Origin, read_origin
from gvsh.platforms import Platform, ReadError, Reason


class Problem(str, Enum):
    """Why there is no folder to measure."""

    OTHER_REPO = "other-repo"
    NOT_A_CHECKOUT = "not-a-checkout"
    UNREADABLE = "unreadable"
    NONE_FOUND = "none-found"
    SEVERAL = "several"


class Checkout(NamedTuple):
    """`folder` is its root and `origin` its address, without what can be a secret. `unread` is what beside it could
    not be read or judged, and so could have fitted too.
    """

    folder: str
    origin: str
    unread: tuple[ReadError, ...] = ()


class NotFound(Exception):
    """`folders` are the given one, the one that could not be judged, or those that fit if they are several. `other`
    is the repo that the given folder is of, if it has an `origin`. `unread` is what could not be read or judged, and
    so could have been the one.
    """

    def __init__(
        self,
        reason: Problem,
        folders: tuple[str, ...] = (),
        other: str | None = None,
        unread: tuple[ReadError, ...] = (),
    ) -> None:
        super().__init__(reason, folders, other, unread)
        self.reason = reason
        self.folders = folders
        self.other = other
        self.unread = unread


def find(platform: Platform, repo_name: str, here: str, folder: str | None = None) -> Checkout:
    """The checkout of `repo_name`: `folder` if given; if not, the clone or worktree that `here` is in; if not that
    one, the main clone beside it, or right in `here`. Raises NotFound.

    `here` is an absolute path, and a relative `folder` starts from it. No folder is looked for further than that,
    nor beside a clone if it is not known whose it is. One that only keeps a bare repo has no code, so it is none.
    """
    if folder is not None:
        return _given(platform, repo_name, _real(platform, posixpath.join(here, folder)))
    here = _real(platform, here)
    enclosing = _enclosing(platform, here)
    # A worktree can be far from its main one, which can be a bare one or that of a submodule, with nothing beside it.
    bases = {here}
    if enclosing:
        root, origin = enclosing
        if origin.name == repo_name:
            return Checkout(root, origin.url)
        bases = {root, origin.main or "/"}
    found: dict[str, str] = {}
    problems: dict[str, ReadError] = {}
    for parent in {here, *(posixpath.dirname(base) for base in bases if base != "/")}:
        _clones(platform, repo_name, parent, found, problems)
    unread = tuple(problems[source] for source in sorted(problems))
    if len(found) == 1:
        return Checkout(*found.popitem(), unread)
    raise NotFound(Problem.SEVERAL if found else Problem.NONE_FOUND, tuple(sorted(found)), unread=unread)


def _real(platform: Platform, path: str) -> str:
    """The path without links; as it is if there is nothing there. Raises NotFound."""
    try:
        place = platform.place(path)
    except ReadError as error:
        if error.reason is not Reason.MISSING:
            raise _unreadable(path, error) from None
    else:
        if place.exists:
            return place.path
    return path.rstrip("/") or "/"


def _given(platform: Platform, repo_name: str, path: str) -> Checkout:
    origin = _known(platform, path)
    if origin is None or origin.is_bare:
        raise NotFound(Problem.NOT_A_CHECKOUT, (path,))
    if origin.error:
        raise _unreadable(path, origin.error)
    if origin.name != repo_name:
        raise NotFound(Problem.OTHER_REPO, (path,), origin.name or None)
    return Checkout(path, origin.url)


def _enclosing(platform: Platform, here: str) -> tuple[str, Origin] | None:
    """The root of the clone or worktree that `here` is in. A submodule is part of the one around it.

    Raises NotFound at the first folder that cannot be judged: the one around it could be another.
    """
    path = here
    while True:
        origin = _known(platform, path)
        if origin and not origin.submodule and not origin.is_bare:
            if origin.error:
                raise _unreadable(path, origin.error)
            return path, origin
        if path == posixpath.dirname(path):
            return None
        path = posixpath.dirname(path)


def _clones(
    platform: Platform, repo_name: str, parent: str, found: dict[str, str], unread: dict[str, ReadError]
) -> None:
    """Add to `found` the main clones of the repo right in `parent`, with their address."""
    try:
        around = platform.folder(parent)
    except ReadError as error:
        if error.reason is not Reason.MISSING:
            unread[error.source] = error
        return
    if around.unread:
        unread[parent] = ReadError(parent, Reason.FAILED)
    for name in around.folders:
        path = posixpath.join(parent, name)
        try:
            origin = _origin(platform, path)
        except ReadError as error:
            unread[error.source] = error
            continue
        if origin is None or origin.worktree or origin.submodule or origin.is_bare:
            continue
        if origin.error:
            unread[origin.error.source] = origin.error
        elif origin.name == repo_name:
            found[path] = origin.url


def _known(platform: Platform, path: str) -> Origin | None:
    """As `_origin`, but raises NotFound."""
    try:
        return _origin(platform, path)
    except ReadError as error:
        raise _unreadable(path, error) from None


def _origin(platform: Platform, path: str) -> Origin | None:
    """The origin of a clone, a worktree or a submodule, None if it is none of them. Raises ReadError."""
    git = f"{path.rstrip('/')}/.git"
    try:
        folder = platform.folder(path)
        if ".git" in folder.folders or ".git" in folder.files:
            return read_origin(platform, path.rstrip("/"), folder)
        # A folder does not tell its links, nor what could not be asked: only a `.git` that is missing is none.
        platform.text(git)
    except ReadError as error:
        if error.reason is Reason.MISSING:
            return None
        raise
    raise ReadError(git, Reason.FAILED)


def _unreadable(path: str, error: ReadError) -> NotFound:
    return NotFound(Problem.UNREADABLE, (path,), unread=(error,))
