"""What the files of git say of a clone or a worktree. git is never run."""

import contextlib
import posixpath
import re
from dataclasses import dataclass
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
IP_V6 = re.compile(r"\[[^\[\]]*\]")
# A line that git would not take, but that says which address was meant.
BROKEN_URL = re.compile(r"url[ \t]*=([^\n]*)", re.IGNORECASE)
TRUE = re.compile(r"true|yes|on|[1-9][0-9]{0,8}", re.IGNORECASE)
FALSE = re.compile(r"false|no|off|0|", re.IGNORECASE)


class Origin(NamedTuple):
    """`name` is that of the repo of the remote `origin`, empty if it has none or it is not known; `url`, its address
    without what can be a secret. `main` is the main clone of a worktree, or the folder itself. `error` is what could
    not be read or understood of the files that say it: without it, an empty name is that there is no `origin`.
    `is_bare` is that the folder only keeps the repo, without its code; its worktrees are elsewhere. `guess` is the
    name that it seems to have when there is an `error`: enough to label it, not to tell whose it is.
    """

    name: str
    main: str
    error: ReadError | None = None
    worktree: bool = False
    submodule: bool = False
    url: str = ""
    is_bare: bool = False
    guess: str = ""


@dataclass
class Settings:
    """What the configs of a clone say, read in the order of git. `error` is the first thing in them that is not
    understood, or that can change the url in a way that is not looked into: another file, or `insteadOf`.
    """

    url: str = ""
    is_bare: bool = False
    has_worktree: bool = False
    has_own_config: bool = False
    error: ReadError | None = None


def read_origin(platform: Platform, path: str, folder: Folder) -> Origin:
    """The origin of a folder with `.git` in it, `folder` being what `platform` gives of `path`."""
    git, main, worktree, submodule = f"{path}/.git", path, False, False
    settings, is_bare = Settings(), False
    try:
        if ".git" in folder.files:
            pointer = re.match(r"gitdir: ([^\n\0]+?)[\r\n]*\Z", platform.text(git))
            if not pointer:
                raise ReadError(git, Reason.MALFORMED)
            git = posixpath.normpath(posixpath.join(path, pointer[1]))
            submodule = bool(re.search(r"(?:\.git|/worktrees/[^/]+)/modules/", git))
        config, own = None, git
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
        _read_config(settings, platform.text(f"{git}/config") if config is None else config, f"{git}/config")
        if settings.has_own_config:
            extra = _text(platform, f"{own}/config.worktree")
            if extra is not None:
                _read_config(settings, extra, f"{own}/config.worktree")
        if git != f"{path}/.git" and not worktree and "/modules/" in git and settings.has_worktree:
            # The git folder of a clone can be anywhere, so its path alone does not tell.
            submodule = True
        if settings.error:
            raise settings.error
        # The config of the main one does not speak of its worktrees. With `core.worktree` too, git works in neither.
        is_bare = settings.is_bare and not worktree
        name, shown = _address(settings.url, f"{git}/config") if settings.url else ("", "")
    except ReadError as error:
        return Origin("", main, error, worktree, submodule, is_bare=is_bare, guess=_guess(settings.url))
    return Origin(name, main, None, worktree, submodule, shown, is_bare)


def _text(platform: Platform, path: str) -> str | None:
    """The text of a file, None if it is not there."""
    try:
        return platform.text(path)
    except ReadError as error:
        if error.reason is Reason.MISSING:
            return None
        raise


def _read_config(settings: Settings, config: str, source: str) -> None:
    """Add to `settings` what a config says. What is not understood is skipped, and is the `error`."""
    unknown = ReadError(source, Reason.MALFORMED)
    if "\0" in config:
        settings.error = settings.error or unknown
    # git takes the end of the file for that of a line, also after a `\`.
    text = config.removeprefix("\ufeff").replace("\r\n", "\n") + "\n\n"
    section = ""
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
            settings.error = settings.error or unknown
            broken = BROKEN_URL.match(text, at)
            if broken and section == "remote.origin":
                settings.url = settings.url or broken[1].strip(' \t\r"')
            if text[at] == "[":
                section = ""
            at = text.index("\n", at)
            continue
        at = entry.end()
        value = None if entry[2] is None else _value(entry[2])
        if not _take(settings, section, entry[1].lower(), value):
            settings.error = settings.error or unknown


def _take(settings: Settings, section: str, key: str, value: str | None) -> bool:
    """Whether what an entry says is known; `value` is None without a `=`."""
    kind = section.partition(".")[0]
    if kind in ("include", "includeif") or (kind, key) == ("url", "insteadof"):
        return False
    if (section, key) == ("remote.origin", "url"):
        settings.url = settings.url or value or ""
        # An empty one forgets those before it, but not in every version of git.
        return bool(value)
    if (section, key) == ("core", "worktree"):
        settings.has_worktree = bool(value)
        return bool(value)
    if (section, key) in (("core", "bare"), ("extensions", "worktreeconfig")):
        is_on = value is None or bool(TRUE.fullmatch(value))
        if key == "bare":
            settings.is_bare = is_on
        else:
            settings.has_own_config = is_on
        return is_on or bool(FALSE.fullmatch(value))
    return True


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
    place = host.rpartition("@")[2]
    # A `/`, `?` or `#` in a password leaves part of it in what comes after, and the `@` behind.
    is_odd = bool(re.search("@.*/", rest, re.DOTALL))
    if scheme:
        # A folder can be a `@<name>`, but not one that could be the host after a password that ends in `/`.
        stray = "[^/]@|@[^/]*[.:@]"
        is_odd = is_odd or not HOST.fullmatch(place) or (scheme != "file://" and bool(re.search(stray, path)))
    else:
        around = IP_V6.sub("", host)
        user, separator, _ = around.partition(":")
        # Without a `:` before the first `/` it is a path of the machine, where a `@` is like any other character. So it
        # is after `<user>@<host>:`, which has the user already apart.
        stray = "@" if separator and "@" not in user else "@[^/]*:"
        is_local = url.startswith(("/", "./", "../")) and "//" not in url
        # `<helper>::<address>` has another address inside.
        is_odd = bool(rest) or "::" in around or "://" in url or (not is_local and bool(re.search(stray, path)))
    server, colon, start = IP_V6.sub("", place).partition(":")
    route = path if scheme else (start if colon else server) + path
    name = route.rstrip("/").rpartition("/")[2].removesuffix(".git")
    if is_odd or name in ("", ".", ".."):
        raise ReadError(source, Reason.MALFORMED)
    return name, f"{scheme or ''}{place}{path}"


def _guess(url: str) -> str:
    """The name that an address seems to have, also one that is not understood; empty if it could be a secret."""
    with contextlib.suppress(ReadError):
        return _address(url, "")[0]
    address = re.split(r"[?#]", url)[0]
    if "@" in url[len(address) :]:
        return ""
    before, scheme, after = address.partition("://")
    rest = (after if scheme else before).rpartition("@")[2]
    route = rest.partition("/")[2] if scheme else rest
    name = re.split(r"[/:]", route.rstrip("/"))[-1].removesuffix(".git")
    return "" if name in (".", "..") else name
