"""What the files of git say of a clone or a worktree. git is never run."""

import posixpath
import re
from typing import NamedTuple

from gvsh.platforms import Folder, Platform, ReadError


class Origin(NamedTuple):
    """`name` is that of the repo of the remote `origin`, empty if it does not say one. `main` is the main clone of a
    worktree, or the folder itself. `error` is what kept from being read the files that say it.
    """

    name: str
    main: str
    error: ReadError | None = None
    submodule: bool = False


def read_origin(platform: Platform, path: str, folder: Folder) -> Origin:
    """The origin of a folder with `.git` in it, `folder` being what `platform` gives of `path`."""
    git, main = f"{path}/.git", path
    if ".git" in folder.files:
        # Made with `git worktree`: it says where the main one is, which can be a bare one, `<name>.git`.
        try:
            content = platform.text(git)
        except ReadError as error:
            return Origin("", path, error)
        pointer = re.match(r"gitdir: ([^\n\0]+)\n?\Z", content)
        target = posixpath.normpath(posixpath.join(path, pointer[1])) if pointer else ""
        found = re.fullmatch(r"(/.+\.git)/worktrees/[^/]+", target)
        if not found:
            # A submodule, or something that is not known: there is no `config` under a file.
            return Origin("", path, submodule=bool(re.search(r"\.git/(?:worktrees/[^/]+/)?modules/", target)))
        git = found[1]
        main = git.removesuffix(".git").rstrip("/")
    try:
        config = platform.text(f"{git}/config")
    except ReadError as error:
        return Origin("", main, error)
    section = re.search(r'^\[remote "origin"\]\n((?:[^\[].*\n?)*)', config, re.MULTILINE)
    url = re.search(r"^\s*url\s*=\s*(.+?)\s*$", section[1], re.MULTILINE) if section else None
    name = _last_part(url[1]) if url else ""
    return Origin("" if name in (".", "..") else name, main)


def _last_part(url: str) -> str:
    """The name at the end of the address of a repo; empty without one. The rest can carry a password or a token."""
    address = re.split(r"[?#]", url)[0]
    before, scheme, after = address.partition("://")
    rest = (after if scheme else before).rpartition("@")[2]
    route = rest.partition("/")[2] if scheme else rest
    return re.split(r"[/:]", route.rstrip("/"))[-1].removesuffix(".git")
