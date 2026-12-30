"""What the files of git say of a clone or a worktree. git is never run."""

import posixpath
import re
from typing import NamedTuple

from gvsh.platforms import Folder, Platform, ReadError, Reason

# The syntax of the files of git, as in its config.c. Blanks and comments go between any two of the others.
BLANK = re.compile(r"(?:[ \t\r\n]|[#;][^\n]*\n)*")
HEADER = re.compile(r'\[([A-Za-z0-9.-]+)(?:[ \t\r]+"((?:[^"\\\n]|\\[^\n])*)")?\]')
ESCAPE = r'\\[tbn"\\\n]'
ENTRY = re.compile(
    rf'([A-Za-z][A-Za-z0-9-]*)[ \t]*(?:\n|=((?:[^"\\\n#;]|{ESCAPE}|"(?:[^"\\\n]|{ESCAPE})*")*)(?:[#;][^\n]*)?\n)'
)
ESCAPED = {"\\t": "\t", "\\b": "\b", "\\n": "\n", '\\"': '"', "\\\\": "\\", "\\\n": ""}
# Scheme, host with whatever goes before it, path, and the query or fragment.
ADDRESS = re.compile(r"([A-Za-z][A-Za-z0-9+.-]*://)?([^/?#]*)([^?#]*)(.*)", re.DOTALL)
HOST = re.compile(r"(?:\[[^\[\]]*\]|[^:\[\]]*)(?::[0-9]*)?")


class Origin(NamedTuple):
    """`name` is that of the repo of the remote `origin`, empty if it has none or it is not known; `url`, its address
    without what can be a secret. `main` is the main clone of a worktree, or the folder itself. `error` is what could
    not be read or understood of the files that say it: without it, an empty name is that there is no `origin`.
    """

    name: str
    main: str
    error: ReadError | None = None
    worktree: bool = False
    submodule: bool = False
    url: str = ""


def read_origin(platform: Platform, path: str, folder: Folder) -> Origin:
    """The origin of a folder with `.git` in it, `folder` being what `platform` gives of `path`."""
    git, main, worktree, submodule = f"{path}/.git", path, False, False
    try:
        if ".git" in folder.files:
            pointer = re.match(r"gitdir: ([^\n\0]+?)[\r\n]*\Z", platform.text(git))
            if not pointer:
                raise ReadError(git, Reason.MALFORMED)
            git = posixpath.normpath(posixpath.join(path, pointer[1]))
            submodule = bool(re.search(r"(?:\.git|/worktrees/[^/]+)/modules/", git))
        config = None
        common = _text(platform, f"{git}/commondir")
        if common is None:
            config = _text(platform, f"{git}/config")
            if config is None and re.fullmatch(r"/.+/worktrees/[^/]+", git):
                # What git keeps of the worktree is gone, but where it was says whose it is.
                common = "../.."
        if common is not None:
            worktree, submodule = True, False
            git = posixpath.normpath(posixpath.join(git, common.rstrip("\r\n")))
            # The main one can be a bare one, `<name>.git` or not.
            main = git.removesuffix(".git").rstrip("/")
        source = f"{git}/config"
        url = _origin_url(platform.text(source) if config is None else config, source)
        name, shown = _address(url, source) if url else ("", "")
    except ReadError as error:
        return Origin("", main, error, worktree, submodule)
    return Origin(name, main, None, worktree, submodule, shown)


def _text(platform: Platform, path: str) -> str | None:
    """The text of a file, None if it is not there."""
    try:
        return platform.text(path)
    except ReadError as error:
        if error.reason is Reason.MISSING:
            return None
        raise


def _origin_url(config: str, source: str) -> str:
    """The first url of the remote `origin`, empty without one. Raises ReadError if something in the file is not
    understood, or can change the url in a way that is not looked into: another file, or `insteadOf`.
    """
    unknown = ReadError(source, Reason.MALFORMED)
    if "\0" in config:
        raise unknown
    # git takes the end of the file for that of a line, also after a `\`.
    text = config.removeprefix("\ufeff").replace("\r\n", "\n") + "\n\n"
    section = found = ""
    at = 0
    while (at := BLANK.match(text, at).end()) < len(text):
        if header := HEADER.match(text, at):
            at = header.end()
            section = header[1].lower()
            if header[2] is not None:
                section += "." + re.sub(r"\\(.)", r"\1", header[2])
            continue
        entry = ENTRY.match(text, at)
        if not entry or not section:
            raise unknown
        at = entry.end()
        kind, key = section.partition(".")[0], entry[1].lower()
        if kind in ("include", "includeif") or (kind, key) == ("url", "insteadof"):
            raise unknown
        if (section, key) == ("remote.origin", "url"):
            url = _value(entry[2] or "")
            if not url:
                # An empty one forgets those before it, but not in every version of git.
                raise unknown
            found = found or url
    return found


def _value(raw: str) -> str:
    """A value without its quotes, its escapes and the blanks around it."""
    value, end, is_quoted = "", 0, False
    for piece in re.findall(r"\\[\s\S]|[\s\S]", raw):
        if piece in " \t\r" and not is_quoted:
            value += piece if value else ""
            continue
        if piece == '"':
            is_quoted = not is_quoted
        else:
            value += ESCAPED.get(piece, piece)
        end = len(value)
    return value[:end]


def _address(url: str, source: str) -> tuple[str, str]:
    """The name at the end of the address of a repo, and the address without user, password, query nor fragment.
    Raises ReadError if it has no name, or if what is a secret in it cannot be told apart.
    """
    scheme, host, path, rest = ADDRESS.fullmatch(url).groups()
    host = host.rpartition("@")[2]
    route = path if scheme else host.partition(":")[2] + path if ":" in host else host + path
    name = route.rstrip("/").rpartition("/")[2].removesuffix(".git")
    if name in ("", ".", "..") or (not HOST.fullmatch(host) if scheme else rest):
        raise ReadError(source, Reason.MALFORMED)
    return name, f"{scheme or ''}{host}{path}"
