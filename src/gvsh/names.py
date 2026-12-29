"""Names of the machine, such as paths, which can hold bytes that are not text and characters that drive a terminal."""

import re

# The surrogates that do not stand for a byte, which JSON can give as "\\ud800".
_UNENCODABLE = re.compile("[\ud800-\udc7f\udd00-\udfff]")


def utf8(name: str) -> str:
    """For programs: bytes that are not UTF-8 come as lone surrogates, which JSON readers reject; they become \\xNN,
    and the other lone surrogates U+FFFD."""
    name = _UNENCODABLE.sub("\ufffd", name)
    return name.encode("utf-8", "surrogateescape").decode("utf-8", "backslashreplace")


def plain(name: str) -> str:
    """For a person: also with what could break the line or drive the terminal escaped."""
    return "".join(
        char if char.isprintable() else char.encode("unicode_escape").decode("ascii") for char in utf8(name)
    )
