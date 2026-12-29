"""The command line in both languages."""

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

    def test_errors_raised_by_argparse(self):
        for argv in (("--lang",), ("--version=1",)):
            with self.subTest(argv=argv):
                joined = " ".join(argv)
                self.assert_usage_error(
                    argv, "uso: gvsh", f"gvsh: error de uso: línea de órdenes no válida: {joined}", LANG="es_ES"
                )
                self.assert_usage_error(argv, "usage: gvsh", f"gvsh: error: invalid command line: {joined}")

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
    def test_python_dash_m(self):
        done = subprocess.run(
            [sys.executable, "-B", "-m", "gvsh", "--version"],
            env={"PYTHONPATH": str(SRC)},
            capture_output=True,
            text=True,
            timeout=60,
        )
        self.assertEqual((done.returncode, done.stdout, done.stderr), (0, f"gvsh {__version__}\n", ""))


if __name__ == "__main__":
    unittest.main()
