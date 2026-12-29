"""User-visible texts and the choice of their language.

Only what is printed for a person goes through here: machine-readable output is never translated.
"""

import json
import os
from collections.abc import Mapping
from importlib import resources

SUPPORTED = ("es", "en")
DEFAULT = "en"
# Looked up in this order; the first one that is not empty decides.
ENV_VARIABLES = ("GVSH_LANG", "LC_ALL", "LC_MESSAGES", "LANG")


def choose_language(option: str | None = None, environ: Mapping[str, str] | None = None) -> str:
    """The language for `--lang` (`option`) and the environment; DEFAULT when unsupported."""
    if option in SUPPORTED:
        return option
    environ = os.environ if environ is None else environ
    for name in ENV_VARIABLES:
        value = environ.get(name, "")
        if value:
            # es_ES.UTF-8, es-ES, es@euro -> es
            code = value.split(".")[0].split("@")[0].replace("-", "_").split("_")[0].lower()
            return code if code in SUPPORTED else DEFAULT
    return DEFAULT


def load_catalog(language: str) -> dict[str, str]:
    """The key -> template catalog of a supported language."""
    path = resources.files("gvsh") / "locales" / f"{language}.json"
    return json.loads(path.read_text(encoding="utf-8"))


class Texts:
    """The texts of one language: `texts(key, name=value)`."""

    def __init__(self, language: str) -> None:
        self.language = language
        self._catalog = load_catalog(language)

    def __call__(self, key: str, **values: object) -> str:
        """The text of `key`; an unknown key or a missing placeholder raises KeyError."""
        return self._catalog[key].format(**values)
