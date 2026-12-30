"""The command line in both languages."""

import argparse
import contextlib
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from gvsh import __version__
from gvsh.cli import main
from gvsh.platforms import ReadError, Reason
from gvsh.platforms.steamos import SteamOS
from tests.machines import ENVIRON, build, deck_host, steam_deck
from tests.schemas import problems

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

    def test_help_of_a_command(self):
        for argv in (("check", "-h"), ("check", "--help", "--json"), ("--help", "check")):
            with self.subTest(argv=argv):
                code, out, err = run(*argv, "--lang", "es")
                self.assertEqual((code, err), (0, ""))
                for fragment in ("uso: gvsh check [-h]", "sin cambiar nada", "opciones:", "--json"):
                    self.assertIn(fragment, out)

    def test_last_language_wins(self):
        self.assert_help("es", run("--lang", "en", "--lang", "es"))
        self.assertIn("uso: gvsh check", run("--lang", "en", "check", "-h", "--lang", "es")[1])
        self.assertIn("uso: gvsh check", run("--lang", "es", "check", "-h", LANG="en_US")[1])

    def test_language_after_the_end_of_options(self):
        code, _, err = run("--", "--lang", "en", LANG="es_ES")
        self.assertEqual(code, 2)
        self.assertTrue(err.startswith("uso: gvsh"), err)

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
            (("extra", "--version"), "gvsh: error de uso: orden no reconocida: extra --version (hay: check, space, needs, measure)",
             "gvsh: error: unknown command: extra --version (choose from: check, space, needs, measure)"),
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
        self.assert_usage_error(
            ("",), "uso: gvsh", "gvsh: error de uso: orden no reconocida: '' (hay: check, space, needs, measure)", LANG="es_ES"
        )
        self.assert_usage_error(
            ("check", "", "a b"), "usage: gvsh check", "gvsh: error: unrecognized arguments: '' 'a b'"
        )

    def test_in_a_command(self):
        self.assert_usage_error(("check", "--lang"), "usage: gvsh", "gvsh: error: option --lang needs a value")
        self.assert_usage_error(("check", "--json=1"), "usage: gvsh", "gvsh: error: option --json takes no value")
        self.assert_usage_error(
            ("check", "--lang", "fr"),
            "usage: gvsh check",
            "gvsh: error: invalid value for --lang: 'fr' (choose from: es, en)",
        )

    def test_no_colour(self):
        # Python 3.14 decides by stdout, or by this variable.
        _, out, err = run("--nope", FORCE_COLOR="1")
        self.assertNotIn("\x1b", out + err)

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


class CheckTest(unittest.TestCase):
    def check(self, *argv, **environ):
        """The output of `gvsh check` on the simulated Deck, which has no findings but one failed unit."""
        deck = SteamOS(build(self, steam_deck()), ENVIRON, deck_host())
        with mock.patch("gvsh.cli.detect", return_value=deck):
            code, out, err = run("check", *argv, **environ)
        self.assertEqual((code, err), (0, ""))
        return out

    def test_text(self):
        self.assertTrue(self.check(LANG="es_ES").startswith("AVISO: unidades de systemd fallidas en el sistema: 1."))
        self.assertTrue(self.check(LANG="en_US").startswith("WARNING: failed systemd units in the system: 1."))

    def test_json_is_not_translated(self):
        documents = [json.loads(self.check("--json", "--lang", language)) for language in ("es", "en")]
        for document in documents:
            self.assertEqual(document["kind"], "gvsh.report/0")
            self.assertEqual([finding["rule"] for finding in document["findings"]], ["failed-units"])
            for reading in [document, *document["readings"]]:
                del reading["at"]
        self.assertEqual(*documents)


class SpaceTest(unittest.TestCase):
    def space(self, *argv, **environ):
        """The output of `gvsh space` on the simulated Deck."""
        deck = SteamOS(build(self, {**steam_deck(), "home/user/notes/a": "1"}), ENVIRON, deck_host())
        with mock.patch("gvsh.cli.detect", return_value=deck):
            code, out, err = run("space", *argv, **environ)
        self.assertEqual((code, err), (0, ""))
        return out

    def test_text(self):
        self.assertIn("/home: 159,7 MB usados de 204,8 MB", self.space(LANG="es_ES"))
        self.assertIn("/home: 159.7 MB used of 204.8 MB", self.space(LANG="en_US"))

    def test_json_is_not_translated(self):
        documents = [json.loads(self.space("--json", "--lang", language)) for language in ("es", "en")]
        for document in documents:
            self.assertEqual(document["kind"], "gvsh.space/0")
            self.assertIn("/home/user/notes", [area["path"] for area in document["areas"]])
            del document["at"]
        self.assertEqual(*documents)


class NeedsTest(unittest.TestCase):
    def needs(self, *argv, **environ):
        """(code, stdout, stderr) of `gvsh needs` on the simulated Deck, with nothing of what the repos ask."""
        host = deck_host()
        host.spaces["*"] = host.spaces["/home"]
        deck = SteamOS(build(self, steam_deck()), ENVIRON, host)
        with mock.patch("gvsh.cli.detect", return_value=deck):
            return run("needs", *argv, **environ)

    def output(self, *argv, **environ):
        code, out, err = self.needs(*argv, **environ)
        self.assertEqual((code, err), (0, ""))
        return out

    def test_text(self):
        self.assertIn("galivelop-watch: le falta 1", self.output(LANG="es_ES"))
        self.assertIn("galivelop-watch: missing 1", self.output(LANG="en_US"))
        self.assertIn("git (para funcionar): no está instalado", self.output("galivelop-ade", LANG="es_ES"))
        self.assertIn("git (to run): not installed", self.output("galivelop-ade", LANG="en_US"))

    def test_json_is_not_translated(self):
        documents = [json.loads(self.output("--json", "--lang", language)) for language in ("es", "en")]
        schema = json.loads((SRC / "gvsh" / "schemas" / "gvsh.need.0.schema.json").read_text(encoding="utf-8"))
        for document in documents:
            self.assertEqual(list(problems(document, schema, schema)), [])
            self.assertGreater(len(document["repos"]), 10)
            del document["at"]
        self.assertEqual(*documents)

    def test_one_repo_wherever_the_options_are(self):
        orders = [
            ("--json", "galivelop-ade"),
            ("galivelop-ade", "--json"),
            ("--lang", "es", "galivelop-ade", "--json"),
            ("--json", "--lang=es", "galivelop-ade"),
        ]
        for argv in orders:
            with self.subTest(argv=argv):
                document = json.loads(self.output(*argv))
                self.assertEqual([repo["repo"] for repo in document["repos"]], ["galivelop-ade"])

    def test_unknown_repo(self):
        for language, message in (
            ("es", "gvsh: error de uso: repo desconocido: nothing-like-this (hay: galivelop-ade, "),
            ("en", "gvsh: error: unknown repo: nothing-like-this (choose from: galivelop-ade, "),
        ):
            with self.subTest(language):
                code, out, err = self.needs("nothing-like-this", "--lang", language)
                self.assertEqual((code, out), (2, ""))
                self.assertIn("gvsh needs [-h]", err)
                self.assertIn(message, err.splitlines()[-1])
                self.assertIn("galivelop-worlds)", err.splitlines()[-1])

    def test_unknown_repo_is_shown_safely(self):
        for name in ("a\x1b[31m\nb", ""):
            with self.subTest(name=name):
                code, _, err = self.needs(name, "--lang", "en")
                self.assertEqual(code, 2)
                self.assertIn("unknown repo:", err)
                self.assertNotIn("\x1b", err)
                self.assertNotIn("\nb", err)

    def test_one_repo_at_most(self):
        for argv in (("galivelop-ade", "galivelop-watch"), ("--json", "galivelop-ade", "galivelop-watch")):
            with self.subTest(argv=argv):
                code, _, err = self.needs(*argv, "--lang", "en")
                self.assertEqual(code, 2)
                self.assertIn("unrecognized arguments: galivelop-watch", err)


class MeasureTest(unittest.TestCase):
    HISTORY = ".local/state/gvsh/measures.jsonl"

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        # The history is read from the home the platform tells, so this one is a real folder.
        self.home = Path(folder.name)
        self.platform = mock.Mock()
        self.platform.home.return_value = folder.name

    def measure(self, *argv):
        with mock.patch("gvsh.cli.detect", return_value=self.platform):
            return run("measure", *argv)

    def test_nothing_is_created(self):
        for argv in ((), ("--json",)):
            with self.subTest(argv=argv):
                code, out, err = self.measure(*argv, "--lang", "en")
                self.assertEqual((code, err), (0, ""))
                self.assertIn("galivelop-ade", out)
                self.assertEqual(list(self.home.iterdir()), [])

    def test_json_is_not_translated(self):
        schema = json.loads((SRC / "gvsh" / "schemas" / "gvsh.measure.0.schema.json").read_text(encoding="utf-8"))
        documents = [json.loads(self.measure("--json", "--lang", language)[1]) for language in ("es", "en")]
        for document in documents:
            self.assertEqual(list(problems(document, schema, schema)), [])
            self.assertEqual((document["kind"], document["attempt"]), ("gvsh.measure/0", None))
            del document["at"]
        self.assertEqual(*documents)

    def test_text(self):
        self.assertIn("Con carga y sin medir: galivelop-ade, ", self.measure("--lang", "es")[1])
        self.assertIn("With a heavy task and not measured: galivelop-ade, ", self.measure("--lang", "en")[1])

    def test_an_unreadable_line_is_said(self):
        history = self.home / self.HISTORY
        history.parent.mkdir(parents=True)
        history.write_text("nonsense\n")
        code, out, err = self.measure("--lang", "en")
        self.assertEqual((code, err), (0, ""))
        self.assertIn("Lines of the history that could not be read: 1", out)
        self.assertEqual(history.read_text(), "nonsense\n")

    def test_a_folder_in_place_of_the_history(self):
        (self.home / self.HISTORY).mkdir(parents=True)
        for argv in ((), ("--json",)):
            with self.subTest(argv=argv):
                code, out, err = self.measure(*argv, "--lang", "en")
                self.assertEqual((code, out), (1, ""))
                self.assertIn("could not be read: ~/.local/state/gvsh/measures.jsonl (failed)", err)
                self.assertNotIn("Traceback", err)

    def test_history_denied(self):
        with mock.patch("gvsh.workloads.history.Path.read_bytes", side_effect=PermissionError(13, "denied")):
            code, out, err = self.measure("--lang", "es")
        self.assertEqual((code, out), (1, ""))
        self.assertIn("no se pudo leer el historial", err)
        self.assertIn("(sin permiso)", err)

    def test_no_home(self):
        self.platform.home.side_effect = ReadError("HOME", Reason.MISSING)
        code, out, err = self.measure("--lang", "en")
        self.assertEqual((code, out), (1, ""))
        self.assertIn("HOME (does not exist)", err)

    def test_the_options_to_measure_need_a_repo(self):
        for option, value in (("--value", "a=b"), ("--folder", "/x"), ("--limit", "5")):
            for language, text in (("en", f"option {option} needs a repo"), ("es", "solo vale con un repo")):
                with self.subTest(option=option, language=language):
                    code, out, err = self.measure(option, value, "--lang", language)
                    self.assertEqual((code, out), (2, ""))
                    self.assertIn(text, err)

    def test_unknown_repo(self):
        code, out, err = self.measure("a\x1b[31m", "--lang", "en")
        self.assertEqual((code, out), (2, ""))
        self.assertIn("unknown repo: 'a\\x1b[31m' (choose from: galivelop-ade, ", err)


class InterruptTest(unittest.TestCase):
    def test_ctrl_c(self):
        for command in ("check", "space", "needs", "measure"):
            with self.subTest(command), mock.patch("gvsh.cli.detect", side_effect=KeyboardInterrupt):
                self.assertEqual(run(command), (130, "", ""))


class SmokeTest(unittest.TestCase):
    def run_process(self, *argv, seconds=60, **environ):
        return subprocess.run(
            [sys.executable, "-B", "-m", "gvsh", *argv],
            env={"PYTHONPATH": str(SRC), **environ},
            capture_output=True,
            text=True,
            encoding="utf-8",
            timeout=seconds,
        )

    def test_python_dash_m(self):
        done = self.run_process("--version")
        self.assertEqual((done.returncode, done.stdout, done.stderr), (0, f"gvsh {__version__}\n", ""))

    def test_usage_error_exit_code(self):
        done = self.run_process("--nope", GVSH_LANG="en", PYTHONIOENCODING="utf-8")
        self.assertEqual((done.returncode, done.stdout), (2, ""))
        self.assertIn("gvsh: error: unrecognized arguments: --nope", done.stderr)

    def test_check_on_the_real_machine(self):
        done = self.run_process("check", "--json", PATH=os.environ.get("PATH", ""), PYTHONIOENCODING="ascii")
        self.assertEqual((done.returncode, done.stderr), (0, ""))
        self.assertEqual(json.loads(done.stdout)["kind"], "gvsh.report/0")

    @unittest.skipUnless(os.environ.get("CI"), "it walks every disk: half a minute on a full machine")
    def test_space_on_the_real_machine(self):
        environ = {name: os.environ[name] for name in ("PATH", "HOME") if name in os.environ}
        # How long it takes is up to the disks: over 60 s once on a CI runner (cb5ffdf, 3.10, 2026-12-29).
        done = self.run_process("space", "--json", seconds=180, PYTHONIOENCODING="ascii", **environ)
        self.assertEqual((done.returncode, done.stderr), (0, ""))
        document = json.loads(done.stdout)
        self.assertEqual(document["kind"], "gvsh.space/0")
        self.assertTrue(document["areas"])

    def test_needs_on_the_real_machine(self):
        environ = {name: os.environ[name] for name in ("PATH", "HOME", "XDG_RUNTIME_DIR") if name in os.environ}
        done = self.run_process("needs", "--json", PYTHONIOENCODING="ascii", **environ)
        self.assertEqual((done.returncode, done.stderr), (0, ""))
        document = json.loads(done.stdout)
        self.assertEqual(document["kind"], "gvsh.need/0")
        self.assertTrue(document["repos"])

    def test_measure_on_the_real_machine(self):
        environ = {name: os.environ[name] for name in ("PATH", "HOME") if name in os.environ}
        done = self.run_process("measure", "--json", PYTHONIOENCODING="ascii", **environ)
        self.assertEqual((done.returncode, done.stderr), (0, ""))
        self.assertEqual(json.loads(done.stdout)["kind"], "gvsh.measure/0")

    def test_output_without_accents(self):
        done = self.run_process(GVSH_LANG="es", PYTHONIOENCODING="ascii")
        self.assertEqual((done.returncode, done.stderr), (0, ""))
        self.assertIn("uso: gvsh [-h]", done.stdout)
        self.assertIn("Cuida la m\\xe1quina", done.stdout)


if __name__ == "__main__":
    unittest.main()
