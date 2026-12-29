"""The command line in both languages."""

import argparse
import contextlib
import io
import os
import subprocess
import sys
import unittest
from pathlib import Path
from unittest import mock

from gvsh import __version__
from gvsh.cli import main

SRC = Path(__file__).resolve().parent.parent / "src"


def run(*argv, **environ):
    """main() with only `environ` as environment: (code, stdout, stderr)."""
    out, err = io.StringIO(), io.StringIO()
    with mock.patch.dict(os.environ, {"COLUMNS": "100", **environ}, clear=True):
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = main(list(argv))
    return code, out.getvalue(), err.getvalue()


HELP = {
    "es": [
        "uso: gvsh [-h]",
        "Cuida la máquina",
        "opciones:",
        "enseña esta ayuda y sale",
        "enseña la versión y sale",
        "idioma de los textos",
    ],
    "en": [
        "usage: gvsh [-h]",
        "Looks after the machine",
        "options:",
        "show this help and exit",
        "show the version and exit",
        "language of the texts",
    ],
}


class HelpTest(unittest.TestCase):
    def assert_help(self, language, result):
        code, out, err = result
        self.assertEqual((code, err), (0, ""))
        for fragment in HELP[language]:
            self.assertIn(fragment, out)
        other = HELP["en" if language == "es" else "es"]
        for fragment in other:
            self.assertNotIn(fragment, out)

    def test_no_arguments_and_help(self):
        for language in HELP:
            for argv in ((), ("-h",), ("--help",), ("--help", "--version")):
                with self.subTest(language=language, argv=argv):
                    self.assert_help(language, run(*argv, "--lang", language))

    def test_language_from_environment(self):
        self.assert_help("es", run("--help", LANG="es_ES.UTF-8"))
        self.assert_help("en", run("--help", LANG="C"))

    def test_reads_sys_argv(self):
        with mock.patch.object(sys, "argv", ["gvsh", "--version"]):
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                self.assertEqual(main(), 0)
        self.assertEqual(out.getvalue(), f"gvsh {__version__}\n")


class VersionTest(unittest.TestCase):
    def test_version(self):
        for language in HELP:
            with self.subTest(language=language):
                self.assertEqual(run("--version", f"--lang={language}"), (0, f"gvsh {__version__}\n", ""))


class UsageErrorTest(unittest.TestCase):
    def assert_usage_error(self, argv, usage, message, **environ):
        code, out, err = run(*argv, **environ)
        self.assertEqual((code, out), (2, ""))
        self.assertTrue(err.startswith(usage), err)
        self.assertEqual(err.splitlines()[-1], message)

    def test_messages(self):
        cases = [
            (("--nope",), "gvsh: error de uso: argumentos no reconocidos: --nope",
             "gvsh: error: unrecognized arguments: --nope"),
            (("extra", "--version"), "gvsh: error de uso: argumentos no reconocidos: extra",
             "gvsh: error: unrecognized arguments: extra"),
            (("--vers",), "gvsh: error de uso: argumentos no reconocidos: --vers",
             "gvsh: error: unrecognized arguments: --vers"),
        ]
        for argv, spanish, english in cases:
            with self.subTest(argv=argv):
                self.assert_usage_error(argv, "uso: gvsh", spanish, LANG="es_ES")
                self.assert_usage_error(argv, "usage: gvsh", english, LANG="en_US")

    def test_option_at_fault(self):
        lang = ("la opción --lang necesita un valor", "option --lang needs a value")
        version = ("la opción --version no admite un valor", "option --version takes no value")
        help_ = ("la opción -h/--help no admite un valor", "option -h/--help takes no value")
        cases = [
            (("--lang",), lang),
            (("--help", "--lang"), lang),
            (("--lang", "--version"), lang),
            (("--version=1",), version),
            (("-h=1",), help_),
            (("--help=",), help_),
        ]
        for argv, (spanish, english) in cases:
            with self.subTest(argv=argv):
                self.assert_usage_error(argv, "uso: gvsh", f"gvsh: error de uso: {spanish}", LANG="es_ES")
                self.assert_usage_error(argv, "usage: gvsh", f"gvsh: error: {english}")

    def test_empty_argument_is_visible(self):
        self.assert_usage_error(("",), "uso: gvsh", "gvsh: error de uso: argumentos no reconocidos: ''", LANG="es_ES")
        self.assert_usage_error(("", "a b"), "usage: gvsh", "gvsh: error: unrecognized arguments: '' 'a b'")

    def test_error_reported_through_error_method(self):
        def reject(parser, args=None, namespace=None):
            parser.error("argparse's own English text")

        with mock.patch.object(argparse.ArgumentParser, "parse_known_args", reject):
            self.assert_usage_error(
                ("a b",), "uso: gvsh", "gvsh: error de uso: línea de órdenes no válida: 'a b'", LANG="es_ES"
            )
            self.assert_usage_error(("",), "usage: gvsh", "gvsh: error: invalid command line: ''")

    def test_bad_language(self):
        self.assert_usage_error(
            ("--lang", "fr"),
            "uso: gvsh",
            "gvsh: error de uso: valor no válido para --lang: 'fr' (vale: es, en)",
            LANG="es_ES",
        )
        self.assert_usage_error(
            ("--lang=",), "usage: gvsh", "gvsh: error: invalid value for --lang: '' (choose from: es, en)"
        )

    def test_option_beats_environment_in_errors(self):
        self.assert_usage_error(
            ("--nope", "--lang", "en"), "usage: gvsh", "gvsh: error: unrecognized arguments: --nope", LANG="es_ES"
        )


class SmokeTest(unittest.TestCase):
    def run_process(self, *argv, **environ):
        return subprocess.run(
            [sys.executable, "-B", "-m", "gvsh", *argv],
            env={"PYTHONPATH": str(SRC), **environ},
            capture_output=True,
            text=True,
            encoding="utf-8",
            timeout=60,
        )

    def test_python_dash_m(self):
        done = self.run_process("--version")
        self.assertEqual((done.returncode, done.stdout, done.stderr), (0, f"gvsh {__version__}\n", ""))

    def test_usage_error_exit_code(self):
        done = self.run_process("--nope", GVSH_LANG="en", PYTHONIOENCODING="utf-8")
        self.assertEqual((done.returncode, done.stdout), (2, ""))
        self.assertIn("gvsh: error: unrecognized arguments: --nope", done.stderr)

    def test_output_without_accents(self):
        done = self.run_process(GVSH_LANG="es", PYTHONIOENCODING="ascii")
        self.assertEqual((done.returncode, done.stderr), (0, ""))
        self.assertIn("uso: gvsh [-h]", done.stdout)
        self.assertIn("Cuida la m\\xe1quina", done.stdout)


if __name__ == "__main__":
    unittest.main()
