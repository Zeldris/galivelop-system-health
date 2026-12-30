"""Catalog parity and language choice."""

import string
import unittest

from gvsh.texts import SUPPORTED, Texts, choose_language, load_catalog

# Keys whose text is legitimately the same in two languages.
SAME_IN_BOTH = {"measure.bottleneck.gpu"}


def placeholders(template: str) -> list[str]:
    return sorted(name for _, name, _, _ in string.Formatter().parse(template) if name is not None)


class CatalogTest(unittest.TestCase):
    def setUp(self):
        self.catalogs = {language: load_catalog(language) for language in SUPPORTED}
        self.reference = self.catalogs[SUPPORTED[0]]

    def test_same_keys(self):
        for language, catalog in self.catalogs.items():
            self.assertEqual(set(catalog), set(self.reference), f"keys of {language}")

    def test_same_named_placeholders(self):
        for language, catalog in self.catalogs.items():
            for key, template in catalog.items():
                names = placeholders(template)
                self.assertEqual(names, placeholders(self.reference.get(key, "")), f"{language}: {key}")
                for name in names:
                    self.assertTrue(name.isidentifier(), f"{language}: {key} has a positional placeholder")

    def test_translated(self):
        for index, first in enumerate(SUPPORTED):
            for second in SUPPORTED[index + 1 :]:
                same = {k for k, v in self.catalogs[first].items() if self.catalogs[second].get(k) == v}
                self.assertEqual(same - SAME_IN_BOTH, set(), f"{first} and {second} share these texts")

    def test_unknown_key_raises(self):
        with self.assertRaisesRegex(KeyError, "no.such.key"):
            Texts("en")("no.such.key")

    def test_missing_placeholder_raises(self):
        with self.assertRaisesRegex(KeyError, "message"):
            Texts("en")("cli.error", prog="gvsh")


class LanguageChoiceTest(unittest.TestCase):
    def test_cases(self):
        cases = [
            (None, {}, "en"),
            (None, {"LANG": "es_ES.UTF-8"}, "es"),
            (None, {"LANG": "es-ES"}, "es"),
            (None, {"LANG": "en_GB.UTF-8"}, "en"),
            (None, {"LANG": "C"}, "en"),
            (None, {"LANG": "POSIX"}, "en"),
            (None, {"LANG": "fr_FR.UTF-8"}, "en"),
            ("es", {"GVSH_LANG": "en", "LC_ALL": "en_US"}, "es"),
            ("en", {"GVSH_LANG": "es"}, "en"),
            (None, {"GVSH_LANG": "es", "LC_ALL": "en_US"}, "es"),
            (None, {"LC_ALL": "es_ES", "LC_MESSAGES": "en_US"}, "es"),
            (None, {"LC_MESSAGES": "es_ES", "LANG": "en_US"}, "es"),
            (None, {"GVSH_LANG": "", "LC_ALL": "", "LC_MESSAGES": "", "LANG": "es_ES"}, "es"),
            (None, {"LC_ALL": "C", "LANG": "es_ES"}, "en"),
            (None, {"GVSH_LANG": "fr", "LANG": "es_ES"}, "en"),
            ("fr", {"LANG": "es_ES"}, "es"),
        ]
        for option, environ, expected in cases:
            with self.subTest(option=option, environ=environ):
                self.assertEqual(choose_language(option, environ), expected)


if __name__ == "__main__":
    unittest.main()
