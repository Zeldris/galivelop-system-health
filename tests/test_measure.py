"""`gvsh measure <repo>` from end to end, with made-up repos, tiny commands and a home of its own."""

import contextlib
import functools
import io
import json
import os
import signal
import sys
import tempfile
import threading
import unittest
from importlib import resources
from pathlib import Path
from unittest import mock

from gvsh import workloads
from gvsh.cli import main
from gvsh.platforms import ReadError, Reason
from gvsh.platforms.linux import Linux
from gvsh.workloads import (
    Catalog,
    Caution,
    Checkout,
    Config,
    History,
    NotFound,
    NotMeasured,
    NoWorkload,
    Obstacle,
    Outcome,
    Problem,
    Repo,
    Room,
    Unread,
    Workload,
    default_path,
)
from tests.machines import SimulatedHost, gvrun_status
from tests.schemas import problems
from tests.test_sampling import Machine
from tests.test_workloads import run as made

SCHEMA = json.loads((resources.files("gvsh") / "schemas" / "gvsh.measure.0.schema.json").read_text(encoding="utf-8"))
DAY = "2000-01-01"
SECRET = "hunter2"  # gw-allow-secret
ODD = "a\x1b[31m\nb\udcff"


def sh(script, **fields):
    return Workload(("sh", "-c", script), own_turn=("gpu",), **fields)


class Computer(Machine):
    """A simulated machine whose clones are in real folders."""

    def __init__(self, **answers):
        super().__init__(**answers)
        self.files = Linux(Path("/"), {}, SimulatedHost(spaces={"*": (1000, 500, 500, 100, 100)}))

    def folder(self, path):
        return self.files.folder(path)

    def text(self, path):
        return self.files.text(path)

    def place(self, path):
        return self.files.place(path)


class Watched(Computer):
    """It makes the file `looked` once the turns have been looked at during the run, and that look has counted."""

    def __init__(self, looked, **answers):
        super().__init__(**answers)
        self.looked = looked
        self.asked = 0

    def output(self, *_):
        self.asked += 1
        if self.asked > 4:
            self.looked.touch()
        return gvrun_status()


class Input(io.StringIO):
    """A stdin that fails."""

    def __init__(self, error):
        super().__init__()
        self.error = error

    def readline(self, *_):
        raise self.error


class MeasureCase(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name).resolve()
        self.home, self.folder = self.root / "home", self.root / "work" / "example"
        self.home.mkdir()
        self.clone(self.folder, "example")
        self.here = str(self.folder)
        self.history = default_path(self.home)
        self.platform = Computer(home=str(self.home))
        self.workload = sh("echo hello; touch ran")
        # A runner in the background has it ignored.
        self.handle(signal.SIGINT, signal.default_int_handler)

    def handle(self, number, handler):
        self.addCleanup(signal.signal, number, signal.signal(number, handler))

    def clone(self, folder, name):
        (folder / ".git").mkdir(parents=True)
        url = f"https://someone:{SECRET}@example.com/someone/{name}.git"
        (folder / ".git" / "config").write_text(f'[remote "origin"]\n\turl = {url}\n')

    def measure(self, *argv, answer="yes\n", language="en", repo="example", **outputs):
        """(code, stdout, stderr); `answer` is what stdin has, or what it is, and `outputs` may say what `out` and
        `err` are: None is one closed from the start.
        """
        catalog = Catalog((
            Repo("example", DAY, self.workload),
            Repo("light", DAY, none=NoWorkload.TESTS_ONLY),
        ))
        here = {"side_effect": self.here} if isinstance(self.here, OSError) else {"return_value": self.here}
        out, err = (outputs.get(name, io.StringIO()) for name in ("out", "err"))
        environ = {"COLUMNS": "100", "PATH": os.environ.get("PATH", os.defpath)}
        with (
            mock.patch.dict(os.environ, environ, clear=True),
            mock.patch("gvsh.workloads.load_catalog", return_value=catalog),
            mock.patch("gvsh.cli.detect", return_value=self.platform),
            mock.patch("os.getcwd", **here),
            mock.patch("sys.stdin", io.StringIO(answer) if isinstance(answer, str) else answer),
            contextlib.redirect_stdout(out),
            contextlib.redirect_stderr(err),
        ):
            code = main(["measure", repo, *argv, "--lang", language])
        out, err = (output.getvalue() if output else "" for output in (out, err))
        self.assertNotIn(SECRET, out + err)
        return code, out, err

    def document(self, out):
        found = json.loads(out)
        self.assertEqual(list(problems(found, SCHEMA, SCHEMA)), [])
        return found

    def ran(self):
        return (self.folder / "ran").exists()

    def assert_untouched(self):
        self.assertFalse(self.ran())
        self.assertEqual(list(self.home.iterdir()), [])

    def launching(self, **given):
        """`launch` replaced by one that gives, or raises, this."""
        if isinstance(outcome := given.get("return_value"), Outcome):
            def launch(*_, save, **options):
                save(outcome.run)
                return outcome

            given = {"side_effect": launch}
        return mock.patch("gvsh.workloads.launch", **given)

    def measure_alone(self, *argv):
        """With a task long enough to tell that it is alone."""
        looked = self.folder / "looked"
        looked.unlink(missing_ok=True)
        self.platform = Watched(looked, home=str(self.home))
        self.workload = sh("echo hello; touch ran; while [ ! -e looked ]; do sleep 0.02; done")
        quick = functools.partial(workloads.launch, look_seconds=0.02, turns_seconds=0.02)
        with self.launching(new=quick):
            return self.measure(*argv)

    def outcome(self, left=None, **given):
        return Outcome(made(**{"repo": "example", **given}), self.home / "x.log", left)


class UsageTest(MeasureCase):
    def refused(self, *argv, text, **given):
        with self.subTest(argv=argv):
            code, out, err = self.measure(*argv, **given)
            self.assertEqual((code, out), (2, ""))
            self.assertTrue(err.startswith("usage: gvsh measure"), err)
            self.assertIn(text, err.splitlines()[-1])
            self.assertNotIn("\x1b", err)
            self.assert_untouched()

    def test_values(self):
        self.workload = sh("touch ran; : {a} {b}", values=("a", "b"))
        both = ("--value", "a=1", "--value", "b=2")
        self.refused(text="example needs --value NAME=VALUE for: a, b")
        self.refused("--value", "a=1", text="for: b")
        self.refused(*both, "--value", "c=3", text="does not ask for the value c (it asks for: a, b)")
        self.refused(*both, "--value", "=3", text="does not ask for the value")
        self.refused(*both, "--value", "a=1", text="the value a is repeated")
        self.refused("--value", "a=", "--value", "b=2", text="the value a is empty")
        for value in ("{out}", "x/{out}/y"):
            self.refused("--value", f"a={value}", "--value", "b=2", text="the value a cannot hold {out}")
        self.refused("--value", "a", text="--value goes as NAME=VALUE: a")
        self.refused("--value", ODD, text="NAME=VALUE: a\\x1b[31m\\nb\\xff")
        self.refused("--value", f"{ODD}=1", text="the value a\\x1b[31m\\nb\\xff")

    def test_values_of_a_repo_that_asks_for_none(self):
        self.refused("--value", "a=1", text="example asks for no values, and this one was given: a")
        self.refused("--value", "a=1", repo="light", text="light asks for no values")

    def test_limit(self):
        for limit in ("0", "-1", "-0.5", "abc", "", "nan", "inf", "1e400", "1e300", "1,5"):
            self.refused("--limit", limit, text="--limit goes in minutes, over 0: ")
        # argparse takes it for an option.
        self.refused_by_the_parser("--limit", "-inf")

    def refused_by_the_parser(self, *argv):
        code, out, err = self.measure(*argv)
        self.assertEqual((code, out), (2, ""))
        self.assertIn(f"option {argv[0]} needs a value", err)

    def test_options_without_their_value(self):
        for option in ("--value", "--folder", "--limit"):
            with self.subTest(option):
                self.refused_by_the_parser(option)
        self.refused("--folder=", text="option --folder needs a value")

    def test_the_question_cannot_be_skipped(self):
        self.refused("--yes", text="unrecognized arguments: --yes")


class PlanTest(MeasureCase):
    def plan(self, *argv, language="en"):
        """What is shown before a question that gets no answer."""
        code, out, _ = self.measure(*argv, answer="", language=language)
        self.assertEqual(code, 1)
        self.assert_untouched()
        return out

    def test_all_that_there_is_to_know(self):
        self.workload = Workload(
            ("make", "{thing}", "{out}/x y", "--to", "{out}"),
            before=(("prepare", "two words"),),
            environment={"QUIET": "1"},
            turn=("gpu", "cpu"),
            values=("thing", "base"),
            changes=("{thing}/log", "~/.cache/example"),
            config=Config("{base}", {"to": "{out}/z", "none": None}, "EXAMPLE_CONFIG"),
            warnings=(Caution.DRAINS_QUEUE,),
        )
        found = self.plan("--value", "thing=~/it", "--value", "base=conf.json", "--limit", "1.5", language="es")
        self.assertEqual(found.splitlines(), [
            "Medir example lanzará en tu máquina:",
            "  Antes, sin medir: prepare 'two words'",
            f"  Orden: make {self.home}/it '{{out}}/x y' --to {{out}}",
            f"  Carpeta: {self.folder} (origin: https://example.com/someone/example.git)",
            "  Entorno: QUIET=1",
            f"  Configuración: EXAMPLE_CONFIG señalará una copia de {self.folder}/conf.json"
            ' con to = "{out}/z", none = null',
            "  {out} es una carpeta nueva en ~/.cache/gvsh, que se borra al acabar",
            "  Turno: gpu, cpu, lo coge gvsh; si está ocupado, no se mide",
            "  Tiempo máximo: 1,5 min cada orden; Ctrl-C la corta antes",
            "  Además de su salida normal, cambia: ~/it/log, ~/.cache/example",
            "  Aviso: también hará todo lo que ya tengas en su cola",
            "¿Lanzarlo? Escribe «sí»; con cualquier otra cosa no se lanza nada.",
        ])

    def test_the_least(self):
        self.assertEqual(self.plan().splitlines(), [
            "Measuring example will run on your machine:",
            "  Command: sh -c 'echo hello; touch ran'",
            f"  Folder: {self.folder} (origin: https://example.com/someone/example.git)",
            "  Turn: gpu, taken by the command itself; if it is busy, nothing is measured",
            "  Time limit: 60 min; Ctrl-C stops it earlier",
            'Run it? Type "yes"; with anything else nothing is run.',
        ])

    def test_what_could_not_be_looked_at_beside(self):
        beside = Checkout("/c", "u", (ReadError(ODD, Reason.DENIED),))
        with mock.patch("gvsh.workloads.find", return_value=beside):
            shown = self.plan()
        self.assertIn("this could not be looked at: a\\x1b[31m\\nb\\xff (permission denied)", shown)

    def test_nothing_drives_the_terminal(self):
        self.workload = sh(": {a}", values=("a",), changes=("{a}",), environment={"E": "{a}"})
        with mock.patch("gvsh.workloads.find", return_value=Checkout(f"/{ODD}", ODD)):
            shown = self.plan("--value", f"a={ODD}")
        self.assertNotIn("\x1b", shown)
        self.assertEqual(shown.count("a\\x1b[31m\\nb\\xff"), 5, shown)


class AnswerTest(MeasureCase):
    def test_a_yes_in_any_language(self):
        for language in ("es", "en"):
            for answer in ("sí\n", "si\n", "SÍ\n", "si\u0301\n", "yes\n", " Yes \r\n", "yes"):
                with self.subTest(language=language, answer=answer):
                    with self.launching(return_value=self.outcome()) as launch:
                        self.assertEqual(self.measure(answer=answer, language=language)[0], 0)
                    launch.assert_called_once()

    def test_anything_else_is_a_no(self):
        unreadable = UnicodeDecodeError("utf-8", b"\xff", 0, 1, "x")
        closed = io.StringIO()
        closed.close()
        answers = ["no\n", "n\n", "s\n", "y\n", "\n", "", "yes please\n", "\nyes\n", "1\n", None, closed,
                   Input(OSError(5, "x")), Input(unreadable)]
        for answer in answers:
            for argv in ((), ("--json",)):
                launching = self.launching(side_effect=AssertionError("launched"))
                with self.subTest(answer=answer, argv=argv), launching as launch:
                    code, out, err = self.measure(*argv, answer=answer)
                    self.assertEqual(code, 1)
                    self.assertIn("example was not measured: nothing is run without a yes", err)
                    launch.assert_not_called()
                    self.assert_untouched()
                    if argv:
                        self.assertEqual(self.document(out)["attempt"], {
                            "log": None, "left": None, "saved": False,
                            "not_measured": {"reason": "declined", "detail": None},
                        })


    def test_nowhere_to_show_it(self):
        class Gone(io.StringIO):
            """A terminal that has gone."""

            def write(self, _):
                raise OSError(5, "x")

        texts = {"en": "there is nowhere to show what would be run", "es": "no hay dónde enseñar lo que se va a lanzar"}
        for closed in (None, Gone()):
            for answer in ("yes\n", "no\n"):
                launching = self.launching(side_effect=AssertionError("launched"))
                with self.subTest(closed=closed, answer=answer), launching:
                    for language, text in texts.items():
                        code, _, err = self.measure(answer=answer, language=language, out=closed)
                        self.assertEqual(code, 1)
                        self.assertIn(text, err)
                    code, out, _ = self.measure("--json", answer=answer, err=closed)
                    self.assertEqual(code, 1)
                    reason = {"reason": "not-shown", "detail": None}
                    self.assertEqual(self.document(out)["attempt"]["not_measured"], reason)
                    self.assert_untouched()

    def test_with_stderr_closed_nothing_of_it_goes_to_stdout(self):
        code, out, _ = self.measure(answer="no\n", err=None)
        self.assertEqual(code, 1)
        self.assertTrue(out.endswith("nothing is run.\n"), out)

    def test_what_was_typed_before_the_question_is_no_answer(self):
        person, terminal = os.openpty()
        self.addCleanup(os.close, person)

        class Terminal(io.TextIOWrapper):
            def readline(self, *_):
                # Now there is a question.
                os.write(person, b"no\n")
                return super().readline()

        os.write(person, b"yes\n")
        with Terminal(open(terminal, "rb"), encoding="utf-8") as answer:
            with self.launching(side_effect=AssertionError("launched")):
                code, _, err = self.measure(answer=answer)
        self.assertEqual(code, 1)
        self.assertIn("nothing is run without a yes", err)


class RunTest(MeasureCase):
    def runs(self):
        return History(self.history).load().runs

    def test_a_measure(self):
        code, out, err = self.measure_alone()
        self.assertEqual((code, err), (0, ""))
        self.assertTrue(self.ran())
        run, = self.runs()
        self.assertEqual((run.repo, run.exit_code, run.alone), ("example", 0, True))
        self.assertIn("\nBaseline: ", out)
        self.assertIn("  What it printed: ~/.local/state/gvsh/output/example.log", out)
        self.assertEqual((self.home / ".local/state/gvsh/output/example.log").read_text(), "hello\n")
        self.assertNotIn("could not be deleted", out)
        # The second is not the baseline.
        self.assertIn("\nRun: ", self.measure_alone()[1])
        self.assertEqual(len(self.runs()), 2)

    def test_json(self):
        for number in range(2):
            code, out, err = self.measure_alone("--json")
            self.assertEqual(code, 0)
            found = self.document(out)
            self.assertEqual([repo["repo"] for repo in found["repos"]], ["example"])
            self.assertEqual([entry["baseline"] for entry in found["repos"][0]["runs"]], [number == 0])
            self.assertEqual((found["attempt"]["saved"], found["attempt"]["not_measured"]), (True, None))
            self.assertIn("Command: sh -c", err)
            self.assertIn("Run it?", err)

    def test_an_earlier_baseline_that_may_not_have_been_read(self):
        self.history.parent.mkdir(parents=True)
        texts = {"en": "An earlier baseline may be in the lines of the history that could not be read: 1",
                 "es": "Puede haber una partida anterior en las líneas del historial que no se pudieron leer: 1"}
        for language, text in texts.items():
            self.history.write_text("broken\n")
            with self.subTest(language):
                with self.launching(return_value=self.outcome()):
                    self.assertIn(text, self.measure(language=language)[1])
                # That one is the baseline already.
                with self.launching(return_value=self.outcome(start="2000-01-02T00:00:00+00:00")):
                    self.assertNotIn(text, self.measure(language=language)[1])

    def test_values_reach_the_command_with_the_home(self):
        self.workload = sh('printf "%s " {a} {b} x{c} {d} > ran', values=("a", "b", "c", "d"))
        given = [part for value in ("a=~/x", "b=k=v", "c=~other", "d=~") for part in ("--value", value)]
        self.assertEqual(self.measure(*given)[0], 0)
        self.assertEqual((self.folder / "ran").read_text(), f"{self.home}/x k=v x~other {self.home} ")
        self.assertEqual(self.runs()[0].values, {"a": f"{self.home}/x", "b": "k=v", "c": "~other", "d": str(self.home)})

    def test_the_limit(self):
        for argv, seconds in (((), 3600), (("--limit", "0.5"), 30)):
            with self.subTest(argv=argv), self.launching(return_value=self.outcome()) as launch:
                self.measure(*argv)
                self.assertEqual(launch.call_args.kwargs["limit"], seconds)

    def test_the_order_of_the_steps(self):
        steps = []

        def step(name, does):
            def noted(*given, **named):
                steps.append(name)
                return does(*given, **named)

            return noted

        class Asked(io.StringIO):
            def readline(self, *_):
                steps.append("ask" if "Run it?" in sys.stdout.getvalue() else "ask unseen")
                return "yes\n"

        with (
            mock.patch.object(History, "load", step("load", History.load)),
            mock.patch.object(History, "append", step("append", History.append)),
            mock.patch("gvsh.workloads.find", step("find", workloads.find)),
            mock.patch("gvsh.workloads.launch", step("launch", workloads.launch)),
        ):
            self.assertEqual(self.measure(answer=Asked())[0], 0)
        self.assertEqual(steps, ["load", "find", "ask", "launch", "append", "load"])

    def test_a_task_that_fails_is_saved_and_told(self):
        full = Room(1000, 10, 10)
        outcomes = {
            "exit": self.outcome(exit_code=3, tmp=full, disks={"/d": full}),
            "limit": self.outcome(timed_out=True, exit_code=0, tmp=full, disks={"/d": full}),
        }
        for name, outcome in outcomes.items():
            with self.subTest(name), self.launching(return_value=outcome):
                code, out, _ = self.measure()
                self.assertEqual(code, 1)
                self.assertIn("Already nearly full before: ", out)
                self.assertIn("disk /d: 1.0% was free", out)
                self.assertIn("temporary files (/tmp): 1.0% was free", out)
                self.assertIn("Not valid as a baseline", out)
                self.assertEqual(self.runs()[-1], outcome.run)

    def test_a_real_failure(self):
        self.workload = sh("exit 3")
        code, out, _ = self.measure()
        self.assertEqual((code, self.runs()[0].exit_code), (1, 3))
        self.assertIn("failed with code 3", out)

    def test_what_was_left_and_what_was_not_read(self):
        left = self.home / ".cache/gvsh/example-1"
        outcome = self.outcome(left=left, unread=(Unread(ODD, Reason.FAILED),))
        with self.launching(return_value=outcome):
            code, out, _ = self.measure()
            self.assertEqual(code, 0)
            self.assertIn("folder could not be deleted: ~/.cache/gvsh/example-1", out)
            self.assertIn("Failed readings (the figures may look better than they were): a\\x1b[31m\\nb\\xff", out)
            found = self.document(self.measure("--json")[1])
            self.assertEqual(found["attempt"]["left"], str(left))
            self.assertEqual(found["repos"][0]["runs"][0]["unread"][0]["reason"], "failed")


class NotMeasuredTest(MeasureCase):
    def test_no_heavy_task(self):
        for language, text in (("es", "light: sin carga pesada, solo tiene tests\n"),
                               ("en", "light: no heavy task, it only has tests\n")):
            self.assertEqual(self.measure(repo="light", language=language, answer=None), (0, text, ""))
        code, out, err = self.measure("--json", repo="light")
        self.assertEqual((code, err), (0, ""))
        found = self.document(out)
        self.assertEqual((found["repos"][0]["none"], found["attempt"]), ("tests-only", None))
        self.assert_untouched()

    def test_an_unreadable_history_stops_before_anything(self):
        self.history.mkdir(parents=True)
        for argv in ((), ("--json",)):
            with self.subTest(argv=argv), self.launching(side_effect=AssertionError("launched")) as launch:
                code, out, err = self.measure(*argv)
                self.assertEqual((code, out), (1, ""))
                self.assertIn("history of measures could not be read: ~/.local/state/gvsh/measures.jsonl (failed)", err)
                launch.assert_not_called()

    def test_no_home(self):
        self.platform = Computer(home=ReadError("HOME", Reason.MISSING))
        code, out, err = self.measure()
        self.assertEqual((code, out), (1, ""))
        self.assertIn("HOME (does not exist)", err)

    def test_a_history_that_cannot_be_written(self):
        denied = mock.patch.object(History, "append", side_effect=PermissionError(13, "x"))
        with denied:
            code, out, err = self.measure()
            self.assertEqual(code, 1)
            self.assertIn("\nRun: ", out)
            self.assertIn("could not be saved in the history: ~/.local/state/gvsh/measures.jsonl (permission", err)
            code, out, _ = self.measure("--json")
        self.assertEqual(code, 1)
        found = self.document(out)
        self.assertFalse(found["attempt"]["saved"])
        self.assertEqual([entry["baseline"] for entry in found["repos"][0]["runs"]], [False])

    def test_a_history_that_cannot_be_read_again(self):
        real, calls = History.load, []

        def load(history):
            calls.append(1)
            if len(calls) == 2:
                raise OSError(5, "x")
            return real(history)

        with mock.patch.object(History, "load", load):
            code, out, err = self.measure_alone()
        self.assertEqual(code, 0)
        self.assertIn("\nBaseline: ", out)
        self.assertIn("could not be read", err)

    def test_what_the_launcher_refuses(self):
        log, left = self.home / "x.log", self.home / "left"
        for reason in Obstacle:
            error = NotMeasured(reason, ODD, log)
            error.left = left
            with self.subTest(reason.value), self.launching(side_effect=error):
                code, out, err = self.measure()
                self.assertEqual(code, 1)
                self.assertIn("example was not measured: ", err)
                self.assertIn(": a\\x1b[31m\\nb\\xff\n  What it printed: ~/x.log\n", err)
                self.assertIn("could not be deleted: ~/left", err)
                attempt = self.document(self.measure("--json")[1])["attempt"]
                self.assertEqual((attempt["log"], attempt["left"]), (str(log), str(left)))
                self.assertEqual(attempt["not_measured"]["reason"], reason.value)
                self.assertFalse(self.history.exists())

    def test_a_turn_that_is_taken(self):
        self.platform = Computer(home=str(self.home), output=gvrun_status(gpu="other"))
        code, _, err = self.measure()
        self.assertEqual(code, 1)
        self.assertIn("a turn is taken or awaited", err)
        self.assertFalse(self.ran())

    def test_the_folders_of_gvsh_cannot_be_made(self):
        (self.home / ".cache").write_text("")
        code, out, err = self.measure("--json")
        self.assertEqual(code, 1)
        self.assertEqual(self.document(out)["attempt"]["not_measured"]["reason"], "not-runnable")
        self.assertIn("the command cannot be run", err)
        self.assertFalse(self.ran())


class FolderTest(MeasureCase):
    def fails(self, error, *argv, text, hint):
        find = mock.patch("gvsh.workloads.find", side_effect=error) if error else contextlib.nullcontext()
        for language in ("es", "en"):
            with self.subTest(reason=error and error.reason, argv=argv, language=language), find:
                code, out, err = self.measure(*argv, language=language)
                self.assertEqual((code, out), (1, ""))
                self.assertEqual("--folder" in err, hint, err)
                self.assertNotIn("\x1b", err)
                if language == "en":
                    self.assertIn(text, err)
                self.assert_untouched()
        with find:
            code, out, _ = self.measure("--json", *argv)
        self.assertEqual(code, 1)
        return self.document(out)["attempt"]["not_measured"]

    def test_each_problem(self):
        unread = (ReadError(ODD, Reason.DENIED),)
        cases = (
            (NotFound(Problem.OTHER_REPO, ("/a",), "tool"), "/a is of another repo, tool", "/a: tool"),
            (NotFound(Problem.OTHER_REPO, ("/a",)), "/a is a clone without `origin`", "/a"),
            (NotFound(Problem.NOT_A_CHECKOUT, ("/a",)), "/a is not a clone with its code", "/a"),
            (NotFound(Problem.UNREADABLE, (ODD,), unread=unread), "it could not be read or is not a folder",
             "a\x1b[31m\nb\\xff, a\x1b[31m\nb\\xff: denied"),
            (NotFound(Problem.NONE_FOUND, unread=unread), "Not readable: a\\x1b[31m\\nb\\xff (permission denied)",
             "a\x1b[31m\nb\\xff: denied"),
            (NotFound(Problem.NONE_FOUND), "there is no clone of example", None),
            (NotFound(Problem.SEVERAL, ("/a", f"{self.home}/b")), "several clones of example: /a, ~/b",
             f"/a, {self.home}/b"),
        )
        self.assertEqual({error.reason for error, *_ in cases}, set(Problem))
        for error, text, detail in cases:
            for argv in ((), ("--folder", "/a")):
                found = self.fails(error, *argv, text=text, hint=not argv)
                self.assertEqual(found, {"reason": error.reason.value, "detail": detail})

    def test_the_folder_of_another_repo(self):
        other = self.home.parent / "other"
        self.clone(other, "tool")
        self.fails(None, "--folder", str(other), text="is of another repo, tool", hint=False)

    def test_a_folder_from_the_home_or_from_here(self):
        for folder, clone in (("~/mine", self.home / "mine"), ("../beside", self.folder.parent / "beside")):
            with self.subTest(folder):
                self.clone(clone, "example")
                self.assertEqual(self.measure("--folder", folder)[0], 0)
                self.assertTrue((clone / "ran").exists())
        self.assertFalse(self.ran())

    def test_the_current_folder_is_gone(self):
        self.here = FileNotFoundError(2, "x")
        text = "the current folder is gone or cannot be read"
        found = self.fails(None, text=text, hint=True)
        self.assertEqual(found, {"reason": "unreadable", "detail": ".: missing"})
        self.fails(None, "--folder", "x", text=text, hint=False)
        self.assertEqual(self.measure("--folder", str(self.folder))[0], 0)


class SignalTest(MeasureCase):
    NUMBERS = (signal.SIGTERM, signal.SIGHUP)

    def setUp(self):
        super().setUp()
        self.got = []
        for number in self.NUMBERS:
            self.handle(number, self.note)

    def note(self, number, _):
        self.got.append(number)

    def assert_given_back(self):
        self.assertEqual([signal.getsignal(number) for number in self.NUMBERS], [self.note] * 2)

    def test_while_the_task_runs(self):
        for number in (signal.SIGINT, *self.NUMBERS):
            with self.subTest(number=number):
                # Once the last `sleep` is there: a shell that gets SIGINT while it forks goes on.
                signaller = f"{{ sleep 0.2; kill -{int(number)} $PPID; }} &"
                self.workload = sh(f"touch ran; {signaller} sleep 0.9 && touch late")
                self.assertEqual(self.measure("--json")[:2], (130, ""))
                self.assertTrue(self.ran())
                self.assertFalse((self.folder / "late").exists())
                self.assertEqual(self.got, [])
                self.assertFalse(self.history.exists())
                self.assertEqual(list((self.home / ".cache/gvsh").iterdir()), [])
                self.assert_given_back()

    def test_what_comes_after_the_first_lets_it_clean_up(self):
        for first, second in ((1, 1), (15, 1), (1, 15), (2, 1), (2, 15)):
            with self.subTest(first=first, second=second):
                self.assertTrue(self.is_cleaned(first, second))

    def test_another_sigint_forces_the_end(self):
        for first in (1, 2, 15):
            with self.subTest(first=first):
                self.assertFalse(self.is_cleaned(first, 2, 60))

    def is_cleaned(self, first, second, seconds=0.3):
        """Whether the task ends its cleaning, which takes some seconds, with a second signal in the middle."""
        cleaned = self.folder / "cleaned"
        cleaned.unlink(missing_ok=True)
        clean = f"trap - INT; kill -{second} $PPID; sleep {seconds}; touch cleaned; exit 1"
        self.workload = sh(f"trap '{clean}' INT; kill -{first} $PPID; while :; do sleep 0.05; done")
        self.assertEqual(self.measure()[0], 130)
        self.assertEqual(self.got, [])
        self.assertEqual(list((self.home / ".cache/gvsh").iterdir()), [])
        self.assert_given_back()
        return cleaned.exists()

    def test_the_wait_is_told(self):
        self.workload = sh("kill -INT $PPID; exec sleep 60")
        texts = {"en": "stopping the task and waiting for it to clean up", "es": "parando la carga y esperando"}
        for language, text in texts.items():
            with self.subTest(language):
                code, _, err = self.measure(language=language)
                self.assertEqual((code, err.count(text), err.count("\n")), (130, 1, 1))

    def test_a_screen_that_takes_nothing_in_does_not_stop_the_stop(self):
        taken, waits = threading.Event(), []
        self.addCleanup(taken.set)

        class Paused(io.StringIO):
            def write(self, text):
                if "stopping the task" in text:
                    waits.append("blocked")
                    waits.append("free" if taken.wait(20) else "gave up")
                return super().write(text)

        self.workload = sh("touch ran; exec sleep 60")
        with mock.patch("gvsh.measure.TELL_SECONDS", 0.05):
            self.measure("--limit", "0.01", err=Paused())
        self.assertEqual(waits, ["blocked"])
        self.assertTrue(self.ran())
        self.assertEqual([run.timed_out for run in History(self.history).load().runs], [True])

    def test_what_an_interruption_leaves_is_told(self):
        self.workload = sh("kill -INT $PPID; exec sleep 60")
        with mock.patch("shutil.rmtree"):
            code, out, err = self.measure("--json")
        self.assertEqual((code, out), (130, ""))
        left, = (self.home / ".cache/gvsh").iterdir()
        self.assertIn(f"could not be deleted: ~/.cache/gvsh/{left.name}\n", err)

    def test_while_it_is_saved(self):
        real = History.append

        def append(history, run):
            signal.raise_signal(number)
            real(history, run)

        texts = {"en": "the run had ended and is saved", "es": "la medida había acabado y está guardada"}
        for number in (signal.SIGINT, *self.NUMBERS):
            for language, text in texts.items():
                with self.subTest(number=number, language=language), mock.patch.object(History, "append", append):
                    self.history.unlink(missing_ok=True)
                    code, _, err = self.measure(language=language)
                    self.assertEqual((code, len(History(self.history).load().runs)), (130, 1))
                    self.assertIn(text, err)

    def test_while_it_fails_to_be_saved(self):
        def append(*_):
            signal.raise_signal(signal.SIGTERM)
            raise PermissionError(13, "x")

        with mock.patch.object(History, "append", append):
            code, _, err = self.measure()
        self.assertEqual(code, 130)
        self.assertIn("could not be saved in the history", err)
        self.assertNotIn("is saved", err)

    def test_at_the_question(self):
        for number in (signal.SIGINT, *self.NUMBERS):
            class Signalled(io.StringIO):
                def readline(self, *_):
                    signal.raise_signal(number)
                    return "yes\n"

            with self.subTest(number=number):
                self.assertEqual(self.measure(answer=Signalled())[0], 130)
                self.assertEqual(self.got, [])
                self.assert_untouched()
                self.assert_given_back()

    def test_given_back_whatever_happens(self):
        self.measure()
        self.assert_given_back()
        with self.launching(side_effect=RuntimeError("boom")), self.assertRaisesRegex(RuntimeError, "boom"):
            self.measure()
        self.assert_given_back()

    def test_an_ignored_one_stays_ignored(self):
        signal.signal(signal.SIGHUP, signal.SIG_IGN)
        self.workload = sh("kill -HUP $PPID; touch ran")
        self.assertEqual(self.measure()[0], 0)
        self.assertTrue(self.ran())
        self.assertEqual(signal.getsignal(signal.SIGHUP), signal.SIG_IGN)


if __name__ == "__main__":
    unittest.main()
