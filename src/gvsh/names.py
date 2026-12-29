"""Names of the machine, such as paths, which can hold bytes that are not text and characters that drive a terminal."""


def utf8(name: str) -> str:
    """For programs: bytes that are not UTF-8 come as lone surrogates, which JSON readers reject; they become \\xNN."""
    return name.encode("utf-8", "surrogateescape").decode("utf-8", "backslashreplace")


def plain(name: str) -> str:
    """For a person: also with what could break the line or drive the terminal escaped."""
    return "".join(
        char if char.isprintable() else char.encode("unicode_escape").decode("ascii") for char in utf8(name)
    )
