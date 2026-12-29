"""Numbers for a person, in their language."""

from gvsh.texts import Texts

SIZES = ("B", "kB", "MB", "GB", "TB")


def number(value: float, texts: Texts) -> str:
    """With one decimal, unless it is a whole number."""
    text = str(value) if isinstance(value, int) else f"{value:.1f}"
    return text.replace(".", texts("format.decimal_mark"))


def size(value: float, texts: Texts) -> str:
    """Bytes, in the unit that suits them."""
    step = 0
    while value >= 1000 and step < len(SIZES) - 1:
        value /= 1000
        step += 1
    return f"{number(value, texts)} {SIZES[step]}"
