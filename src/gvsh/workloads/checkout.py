"""Finds the folder of a repo to measure, by its remote `origin`."""

import posixpath
from enum import Enum

from gvsh.clones import Origin, read_origin
from gvsh.platforms import Folder, Platform, ReadError, Reason


class Problem(str, Enum):
    """Why there is no folder to measure."""

    OTHER_REPO = "other-repo"
    NOT_A_CHECKOUT = "not-a-checkout"
    UNREADABLE = "unreadable"
    NONE_FOUND = "none-found"
    SEVERAL = "several"


class NotFound(Exception):
    """`folders` are the given one, or those that fit if they are several. `other` is the repo that the given folder
    is of, if it is known. `unread` is what could not be read, and so could have been the one.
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


def find(platform: Platform, repo_name: str, here: str, folder: str | None = None) -> str:
    """The root of the checkout of `repo_name`: `folder` if given; if not, the clone or worktree that `here` is in; if
    not that one, the main clone beside it, or right in `here`. Raises NotFound.

    `here` is an absolute path, and a relative `folder` starts from it. No folder is looked for further than that.
    """
    here = _real(platform, here)
    if folder is not None:
        return _given(platform, repo_name, _real(platform, posixpath.join(here, folder)))
    unread: dict[str, ReadError] = {}
    enclosing = _enclosing(platform, here, unread)
    base = here
    if enclosing:
        root, origin = enclosing
        if origin.name == repo_name:
            return root
        base = origin.main or "/"
    found: set[str] = set()
    beside = posixpath.dirname(base)
    for parent in {here, beside} if beside != base else {here}:
        found.update(_clones(platform, repo_name, parent, unread))
    if len(found) == 1:
        return found.pop()
    if found:
        raise NotFound(Problem.SEVERAL, tuple(sorted(found)))
    raise NotFound(Problem.NONE_FOUND, unread=tuple(unread[source] for source in sorted(unread)))


def _real(platform: Platform, path: str) -> str:
    """The path without links; as it is if there is no directory there to resolve, which looking at it will say."""
    try:
        place = platform.place(path)
    except ReadError:
        return path.rstrip("/") or "/"
    return place.path if place.exists else path.rstrip("/") or "/"


def _given(platform: Platform, repo_name: str, path: str) -> str:
    unread: dict[str, ReadError] = {}
    folder = _look(platform, path, unread)
    if folder is not None and _is_checkout(folder):
        origin = read_origin(platform, path, folder)
        _note(origin.error, unread)
        if origin.name == repo_name:
            return path
        if not unread:
            raise NotFound(Problem.OTHER_REPO, (path,), origin.name or None)
    if unread:
        raise NotFound(Problem.UNREADABLE, (path,), unread=tuple(unread.values()))
    raise NotFound(Problem.NOT_A_CHECKOUT, (path,))


def _enclosing(platform: Platform, here: str, unread: dict[str, ReadError]) -> tuple[str, Origin] | None:
    """The root of the clone or worktree that `here` is in. A submodule is part of the one around it."""
    path = here
    while True:
        folder = _look(platform, path, unread)
        if folder is not None and _is_checkout(folder):
            origin = read_origin(platform, path, folder)
            _note(origin.error, unread)
            if origin.name or not origin.submodule:
                return path, origin
        if path == posixpath.dirname(path):
            return None
        path = posixpath.dirname(path)


def _clones(platform: Platform, repo_name: str, parent: str, unread: dict[str, ReadError]) -> list[str]:
    """The main clones of the repo right in `parent`."""
    around = _look(platform, parent, unread)
    if around is None:
        return []
    if around.unread:
        _note(ReadError(parent, Reason.FAILED), unread)
    found = []
    for name in around.folders:
        path = posixpath.join(parent, name)
        folder = _look(platform, path, unread)
        if folder is None:
            continue
        if ".git" not in folder.folders:
            if folder.unread:
                _note(ReadError(path, Reason.FAILED), unread)
            continue
        origin = read_origin(platform, path, folder)
        _note(origin.error, unread)
        if origin.name == repo_name:
            found.append(path)
    return found


def _look(platform: Platform, path: str, unread: dict[str, ReadError]) -> Folder | None:
    try:
        return platform.folder(path)
    except ReadError as error:
        _note(error, unread)
        return None


def _note(error: ReadError | None, unread: dict[str, ReadError]) -> None:
    """Keep what could not be read; what is not there is not one of those."""
    if error is not None and error.reason is not Reason.MISSING:
        unread[error.source] = error


def _is_checkout(folder: Folder) -> bool:
    return ".git" in folder.folders or ".git" in folder.files
