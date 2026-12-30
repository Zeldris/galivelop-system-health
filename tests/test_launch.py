"""The launcher of a workload, with tiny commands, a fake gvrun and a simulated machine."""

import json
import os
import shutil
import signal
import stat
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from datetime import datetime
from pathlib import Path
from unittest import mock

from gvsh.platforms import ReadError, Reason
from gvsh.workloads import Config, Interrupted, NotMeasured, Obstacle, Repo, Workload, fill, launch
from gvsh.workloads.launch import _family, _look_up, _signal
from tests.machines import gvrun_status
from tests.test_sampling import Machine, memory, stalls

# Writes its arguments, runs what follows `--` and forwards to it the signals it gets, as `gvrun hold` does. With
# GVRUN_ALONE it waits for a signal instead of running it.
FAKE_GVRUN = f"""#!{sys.executable} -ISB
import os, signal, subprocess, sys, time

FORWARD = {{signal.SIGINT, signal.SIGTERM, signal.SIGHUP, signal.SIGQUIT}}
TAKEN = FORWARD | {{signal.SIGCHLD}}
before = signal.pthread_sigmask(signal.SIG_BLOCK, TAKEN)
with open(os.environ["GVRUN_ARGS"], "w") as file:
    print(*sys.argv[1:], sep="\\n", file=file)
if "GVRUN_ALONE" in os.environ:
    with open("pids", "w") as file:
        print(os.getpid(), file=file)
    sys.exit(128 + signal.sigwait(FORWARD))
order = sys.argv[sys.argv.index("--") + 1:]
try:
    child = subprocess.Popen(order, preexec_fn=lambda: signal.pthread_sigmask(signal.SIG_SETMASK, before))
except FileNotFoundError:
    sys.exit(127)
while child.poll() is None:
    info = signal.sigtimedwait(TAKEN, 1.0)
    if info and info.si_signo != signal.SIGCHLD:
        # Two equal signals at once would count as one.
        time.sleep(0.2)
        child.send_signal(info.si_signo)
sys.exit(128 - child.returncode if child.returncode < 0 else child.returncode)
"""

# Notes each signal it gets, and ends half a second after the first.
COUNTER = """
import os, signal
SIGNALS = {signal.SIGINT, signal.SIGTERM}
signal.pthread_sigmask(signal.SIG_BLOCK, SIGNALS)
with open("pids", "w") as file:
    print(os.getpid(), file=file)
got = [signal.sigwait(SIGNALS)]
while info := signal.sigtimedwait(SIGNALS, 0.5):
    got.append(info.si_signo)
with open("got", "w") as file:
    print(*map(int, got), file=file)
"""


def elsewhere(script):
    """Shell code that runs the script in a session of its own, once it has written its number."""
    return f"setsid sh -c 'echo $$ >> pids; {script}'"


def sh(script):
    return ("sh", "-c", script)


def alive(pid):
    try:
        content = Path(f"/proc/{pid}/stat").read_bytes()
    except OSError:
        return False
    return content.rsplit(b")", 1)[1].split()[0] not in (b"Z", b"X")


def wait_until(condition, seconds=30.0):
    deadline = time.monotonic() + seconds
    while not condition():
        if time.monotonic() > deadline:
            raise AssertionError("the condition never held")
        time.sleep(0.02)


class FillTest(unittest.TestCase):
    workload = Workload(
        ("run", "{a}", "{out}/x"),
        before=(("prepare", "{a}"),),
        environment={"E": "{a}"},
        config=Config("{a}", {"k": "{out}/y", "n": None}, "V"),
        changes=("~/{a}",),
        values=("a",),
    )

    def test_everywhere_and_only_once(self):
        found = fill(self.workload, {"a": "{out}"}, "/o")
        self.assertEqual(found.command, ("run", "{out}", "/o/x"))
        self.assertEqual(found.before, (("prepare", "{out}"),))
        self.assertEqual(dict(found.environment), {"E": "{out}"})
        self.assertEqual((found.config.base, dict(found.config.set)), ("{out}", {"k": "/o/y", "n": None}))
        self.assertEqual(found.changes, ("~/{out}",))

    def test_a_missing_or_unasked_value(self):
        with self.assertRaisesRegex(ValueError, "missing value: a"):
            fill(self.workload, {}, "/o")
        with self.assertRaisesRegex(ValueError, "not asked for: b"):
            fill(self.workload, {"a": "1", "b": "2"}, "/o")


class LaunchCase(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        root = Path(directory.name).resolve()
        self.home, self.folder, programs = root / "home", root / "repo", root / "bin"
        for path in (self.home, self.folder, programs):
            path.mkdir()
        gvrun = programs / "gvrun"
        gvrun.write_text(FAKE_GVRUN)
        gvrun.chmod(0o755)
        self.arguments = root / "gvrun-args"
        environment = mock.patch.dict(
            os.environ, {"PATH": f"{programs}:{os.environ['PATH']}", "GVRUN_ARGS": str(self.arguments)}
        )
        environment.start()
        self.addCleanup(environment.stop)
        self.pids = self.folder / "pids"
        self.addCleanup(self.end_processes)

        # A runner in the background has it ignored, and what it launches would too.
        self.handle(signal.SIGINT, signal.default_int_handler)

    def handle(self, number, handler):
        self.addCleanup(signal.signal, number, signal.signal(number, handler))

    def end_processes(self):
        """Kills whatever runs in the folder, which only what the test launched does."""

        def running():
            found = []
            for path in Path("/proc").glob("[0-9]*"):
                try:
                    if os.readlink(path / "cwd") == str(self.folder):
                        found.append(int(path.name))
                except OSError:
                    pass
            return found

        def ended():
            for pid in running():
                try:
                    os.kill(pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass
            return not running()

        wait_until(ended)

    def started(self):
        return [int(word) for word in self.pids.read_text().split()] if self.pids.exists() else []

    def machine(self, **answers):
        return Machine(home=str(self.home), **answers)

    def launch(self, command, platform=None, values={}, limit=30.0, repo="example", graces=(0.5, 0.5),
               look_seconds=0.05, save=lambda run: None, stopping=lambda: None, **fields):
        fields.setdefault("own_turn", () if "turn" in fields else ("gpu",))
        workload = Workload(command, values=tuple(values), **fields)
        return launch(
            platform or self.machine(),
            Repo(repo, "2000-01-01", workload),
            self.folder,
            values,
            limit=limit,
            look_seconds=look_seconds,
            turns_seconds=0.05,
            interrupt_seconds=graces[0],
            grace_seconds=graces[1],
            save=save,
            stopping=stopping,
        )

    def launch_to_the_limit(self, command, ready=1, **given):
        """The limit is over when it starts to count, which is not until that many numbers are in `pids`."""
        real = subprocess.Popen

        def popen(*arguments, **options):
            process = real(*arguments, **options)
            try:
                wait_until(lambda: len(self.started()) == ready)
            except BaseException:
                process.kill()
                process.wait()
                raise
            return process

        with mock.patch("subprocess.Popen", popen):
            return self.launch(command, limit=0.001, **given)

    def assert_ended(self, count):
        self.assertEqual(len(self.started()), count)
        for pid in self.started():
            wait_until(lambda: not alive(pid))

    def refused(self, reason, command, **given):
        with self.assertRaises(NotMeasured) as raised:
            self.launch(command, **given)
        self.assertIs(raised.exception.reason, reason, raised.exception.detail)
        self.assertEqual(self.left_in_cache(), [])
        return raised.exception

    def left_in_cache(self):
        cache = self.home / ".cache/gvsh"
        return list(cache.iterdir()) if cache.exists() else []


class RunTest(LaunchCase):
    def test_a_run_with_its_log_folder_and_environment(self):
        script = 'echo "$E {out} $(pwd)"; echo bad >&2; cat; [ -d "{out}" ] && stat -c %a "{out}"'
        outcome = self.launch(
            sh(script), before=(sh("echo before $E"),), environment={"E": "{a}"}, values={"a": "v"}, fresh=True
        )
        self.assertEqual((outcome.run.repo, outcome.run.exit_code, outcome.run.timed_out), ("example", 0, False))
        self.assertEqual((outcome.run.fresh, dict(outcome.run.values)), (True, {"a": "v"}))
        self.assertIsNotNone(datetime.fromisoformat(outcome.run.start).utcoffset())
        self.assertEqual(outcome.run.memory_total, 1000)
        self.assertIsNone(outcome.left)
        self.assertEqual(self.left_in_cache(), [])
        before, printed, error, mode = outcome.log.read_text().splitlines()
        name, out, cwd = printed.split()
        self.assertEqual((before, name, error, mode), ("before v", "v", "bad", "700"))
        self.assertEqual((Path(out).parent, cwd), (self.home / ".cache/gvsh", str(self.folder)))
        self.assertEqual(outcome.log, self.home / ".local/state/gvsh/output/example.log")
        self.assertEqual(stat.S_IMODE(outcome.log.stat().st_mode), 0o600)
        self.assertEqual(stat.S_IMODE(outcome.log.parent.stat().st_mode), 0o700)

    def test_the_log_starts_anew(self):
        self.launch(sh("echo first"))
        self.assertEqual(self.launch(sh("echo second")).log.read_text(), "second\n")

    def test_a_turn_of_gvsh_goes_through_gvrun(self):
        self.launch(("true",), turn=("gpu", "cpu"))
        self.assertEqual(
            self.arguments.read_text().split(), ["hold", "gpu,cpu", "--timeout", "0", "--app", "gvsh", "--", "true"]
        )

    def test_an_own_turn_is_not_wrapped(self):
        self.assertEqual(self.launch(sh("exit 75")).run.exit_code, 75)
        self.assertFalse(self.arguments.exists())

    def test_the_codes_of_gvrun_are_not_a_measure(self):
        for code, reason in ((75, Obstacle.BUSY), (125, Obstacle.GVRUN), (126, Obstacle.NOT_RUNNABLE)):
            with self.subTest(code=code):
                error = self.refused(reason, sh(f"exit {code}"), turn=("cpu",))
                self.assertEqual(error.detail, f"exit {code}")
                self.assertTrue(error.log.exists())

    def test_a_missing_program(self):
        for turn in ({"turn": ("cpu",)}, {"own_turn": ("cpu",)}):
            with self.subTest(turn=turn):
                self.assertEqual(self.launch(("gvsh-no-such-program",), **turn).run.exit_code, 127)

    def test_a_command_that_cannot_be_run(self):
        (self.folder / "plain").write_text("")
        self.refused(Obstacle.NOT_RUNNABLE, ("./plain",))

    def test_without_gvrun(self):
        with mock.patch.dict(os.environ, {"PATH": "/nonexistent"}):
            self.refused(Obstacle.GVRUN, ("true",), turn=("cpu",))

    def test_end_by_a_signal(self):
        self.assertEqual(self.launch(sh("kill -TERM $$")).run.exit_code, 143)

    def test_the_seconds_end_with_the_process_not_with_the_look(self):
        looking = self.folder / "looking"

        class Slow(Machine):
            asked = 0

            def output(self, *_):
                self.asked += 1
                # The fourth time is the first look at the turns during the run.
                if self.asked == 4:
                    looking.touch()
                    time.sleep(3)
                return gvrun_status()

        outcome = self.launch(sh("while [ ! -e looking ]; do sleep 0.02; done"), Slow(home=str(self.home)))
        self.assertTrue(looking.exists())
        self.assertLess(outcome.run.seconds, 2.5)

    def test_alone_is_told_from_the_looks(self):
        looked = self.folder / "looked"

        class Watched(Machine):
            asked = 0

            def output(self, *_):
                self.asked += 1
                # At the second look during the run, the first one has counted.
                if self.asked > 4:
                    looked.touch()
                return self.during if self.asked > 3 else gvrun_status()

        script = sh("while [ ! -e looked ]; do sleep 0.02; done")
        cases = (
            ({"own_turn": ("gpu",)}, gvrun_status(gpu="any"), True),
            ({"turn": ("cpu",)}, gvrun_status(cpu=("gvsh", None)), True),
            ({"turn": ("cpu",)}, gvrun_status(cpu=("other", None)), False),
            ({"turn": ("cpu",)}, gvrun_status(cpu=("gvsh", None), gpu="other"), False),
        )
        for turn, during, alone in cases:
            with self.subTest(turn=turn, alone=alone):
                looked.unlink(missing_ok=True)
                platform = Watched(home=str(self.home))
                platform.during = during
                self.assertIs(self.launch(script, platform, **turn).run.alone, alone)

    def test_a_look_that_outlives_the_command_does_not_count(self):
        case = self

        class Late(Machine):
            asked = 0

            def output(self, *_):
                self.asked += 1
                # At the second look during the run, the first one has counted.
                if self.asked < 5:
                    return gvrun_status()
                if self.asked == 5:
                    wait_until(case.started)
                    (case.folder / "looked").touch()
                    wait_until(lambda: not alive(case.started()[0]))
                    # What waits for the command has yet to tell it.
                    time.sleep(0.3)
                return gvrun_status(gpu="other")

        script = sh("echo $$ > pids; while [ ! -e looked ]; do sleep 0.02; done")
        self.assertIs(self.launch(script, Late(home=str(self.home)), turn=("cpu",)).run.alone, True)

    def test_the_machine_is_looked_at_before_during_and_after(self):
        # The least is the third answer: only looks during the run get there.
        answers = [memory(500), memory(400), memory(200), memory(400)]
        run = self.launch(("sleep", "1"), self.machine(memory=answers)).run
        self.assertEqual(run.memory_least, 200)
        # Too short for a look: only the end can tell it.
        run = self.launch(("true",), self.machine(pressure=[stalls(io=5), stalls(io=9)]), look_seconds=60).run
        self.assertEqual(run.stalled, {"io": 4})

    def test_the_code_with_sigchld_ignored(self):
        self.handle(signal.SIGCHLD, signal.SIG_IGN)
        self.assertEqual(self.launch(sh("exit 101")).run.exit_code, 101)
        self.assertEqual(signal.getsignal(signal.SIGCHLD), signal.SIG_IGN)

    def test_a_code_that_cannot_be_read_is_not_a_measure(self):
        self.handle(signal.SIGCHLD, signal.SIG_IGN)
        found = []

        def refused():
            for given in ({}, {"before": (("true",),)}):
                try:
                    found.append(self.launch(("true",), **given))
                except NotMeasured as error:
                    found.append(error.reason)

        # Out of the main thread SIGCHLD cannot be changed.
        thread = threading.Thread(target=refused)
        thread.start()
        thread.join()
        self.assertEqual(found, [Obstacle.CODE_UNKNOWN] * 2)

    def test_what_runs_on_after_a_normal_end_stays(self):
        self.launch(sh("sleep 60 & echo $! > pids"), graces=(0, 0))
        self.assertTrue(alive(self.started()[0]))

    def test_what_cannot_be_deleted_is_told(self):
        if os.geteuid() == 0:
            self.skipTest("root deletes it all")
        outcome = self.launch(sh('mkdir "{out}/locked" && touch "{out}/locked/x" && chmod 500 "{out}/locked"'))
        self.addCleanup(lambda: (outcome.left / "locked").chmod(0o700))
        self.assertEqual(self.left_in_cache(), [outcome.left])

    def test_what_cannot_be_deleted_is_told_without_a_measure(self):
        if os.geteuid() == 0:
            self.skipTest("root deletes it all")
        script = 'mkdir "{out}/locked" && touch "{out}/locked/x" && chmod 500 "{out}/locked"; exit 75'
        with self.assertRaises(NotMeasured) as raised:
            self.launch(sh(script), turn=("cpu",))
        left = raised.exception.left
        self.addCleanup(lambda: (left / "locked").chmod(0o700))
        self.assertEqual(self.left_in_cache(), [left])

    def test_a_signal_once_it_is_measured_loses_nothing(self):
        real, saved = shutil.rmtree, []

        def save(run):
            signal.raise_signal(signal.SIGINT)
            saved.append(run.exit_code)

        def rmtree(*arguments, **options):
            signal.raise_signal(signal.SIGINT)
            real(*arguments, **options)

        cases = (("saving", save, real), ("deleting", lambda run: saved.append(run.exit_code), rmtree))
        for step, given, delete in cases:
            with self.subTest(step), mock.patch("shutil.rmtree", delete):
                saved.clear()
                with self.assertRaises(Interrupted) as raised:
                    self.launch(sh("exit 3"), save=given)
                self.assertEqual((saved, raised.exception.left, self.left_in_cache()), ([3], None, []))

    def test_it_is_saved_once_its_folder_gave_the_space_back(self):
        left = []
        self.launch(sh("exit 1"), save=lambda run: left.append(self.left_in_cache()))
        self.assertEqual(left, [[]])

    def test_another_signal_does_not_cut_the_deletion(self):
        real = shutil.rmtree

        def rmtree(*arguments, **options):
            signal.raise_signal(signal.SIGINT)
            real(*arguments, **options)

        ends = {"interrupted": "kill -INT $PPID; exec sleep 60", "not measured": "exit 75"}
        for name, script in ends.items():
            with self.subTest(name), mock.patch("shutil.rmtree", rmtree), self.assertRaises(Interrupted) as raised:
                self.launch(sh(f"touch {{out}}/x; {script}"), turn=("cpu",))
            self.assertEqual((raised.exception.left, self.left_in_cache()), (None, []))

    def test_an_interruption_tells_what_could_not_be_deleted(self):
        with mock.patch("shutil.rmtree"), self.assertRaises(Interrupted) as raised:
            self.launch(sh("kill -INT $PPID; exec sleep 60"))
        self.assertEqual(self.left_in_cache(), [raised.exception.left])

    def test_an_old_log_becomes_private_and_a_link_is_refused(self):
        log = self.launch(("true",)).log
        log.chmod(0o644)
        log.parent.chmod(0o755)
        self.launch(("true",))
        self.assertEqual([stat.S_IMODE(path.stat().st_mode) for path in (log, log.parent)], [0o600, 0o700])
        log.unlink()
        log.symlink_to(self.home / "elsewhere")
        with self.assertRaisesRegex(OSError, "example.log"):
            self.launch(("true",))
        self.assertFalse((self.home / "elsewhere").exists())
        self.assertEqual(self.left_in_cache(), [])


class RefusalTest(LaunchCase):
    def test_what_the_caller_gives_wrong(self):
        asking = Repo("example", "2000-01-01", Workload(("true", "{a}"), own_turn=("gpu",), values=("a",)))
        with self.assertRaisesRegex(ValueError, "missing value: a"):
            launch(self.machine(), asking, self.folder, {}, limit=1)
        for name in ("..", "a/b", ""):
            with self.subTest(name=name), self.assertRaisesRegex(ValueError, "not a repo name"):
                self.launch(("true",), repo=name)
        for limit in (0, -1, float("inf"), float("nan"), 1e300):
            with self.subTest(limit=limit), self.assertRaisesRegex(ValueError, "not a limit"):
                self.launch(("true",), limit=limit)
        self.assertFalse((self.home / ".local").exists())

    def test_no_folder(self):
        self.folder.rmdir()
        self.refused(Obstacle.NO_FOLDER, ("true",))

    def test_busy(self):
        cases = {
            "holder": gvrun_status(gpu="other"),
            "slot without a name": gvrun_status(gpu="x").replace('"holder": {"app": "x", "pid": 7}', '"holder": {}'),
            "waiting": gvrun_status(waits=("other",)),
            "a resource that is not ours": gvrun_status(cpu=("other",)),
        }
        for name, status in cases.items():
            with self.subTest(name):
                self.assertIsNone(self.refused(Obstacle.BUSY, ("true",), platform=self.machine(output=status)).log)

    def test_turns_not_known(self):
        cases = {
            "not answering": (ReadError("gvrun status --json", Reason.FAILED), ("gpu",)),
            "a problem": (gvrun_status(warnings=("status.bad_resources",)), ("gpu",)),
            "an unknown slot": (gvrun_status().replace('"busy": false', '"busy": null', 1), ("gpu",)),
            "a resource is missing": (gvrun_status(), ("npu",)),
        }
        for name, (status, own) in cases.items():
            with self.subTest(name):
                self.refused(Obstacle.TURNS_UNKNOWN, ("true",), platform=self.machine(output=status), own_turn=own)

    def test_taken_during_before(self):
        platform = self.machine(output=[gvrun_status(), gvrun_status(gpu="other")])
        self.refused(Obstacle.BUSY, sh("touch ran"), platform=platform, before=(sh("touch prepared"),))
        self.assertTrue((self.folder / "prepared").exists())
        self.assertFalse((self.folder / "ran").exists())

    def test_taken_just_before_the_launch(self):
        platform = self.machine(output=[gvrun_status(), gvrun_status(), gvrun_status(gpu="other")])
        self.refused(Obstacle.BUSY, sh("touch ran"), platform=platform, turn=("cpu",))
        self.assertFalse((self.folder / "ran").exists())

    def test_before_fails(self):
        for detail, command in {"exit 3": sh("exit 3"), "No such file": ("gvsh-no-such-program",)}.items():
            with self.subTest(detail):
                self.assertIn(detail, self.refused(Obstacle.BEFORE, sh("touch ran"), before=(command,)).detail)
        self.assertFalse((self.folder / "ran").exists())

    def test_before_takes_too_long(self):
        with self.assertRaises(NotMeasured) as raised:
            self.launch_to_the_limit(sh("touch ran"), before=(sh("echo $$ > pids; exec sleep 60"),))
        self.assertIs(raised.exception.reason, Obstacle.BEFORE)
        self.assertIn("over the limit", raised.exception.detail)
        self.assertFalse((self.folder / "ran").exists())
        self.assert_ended(1)


class ConfigTest(LaunchCase):
    config = Config("{base}", {"out": "{out}/o", "gone": None}, "CONFIG")

    def test_made_from_the_base(self):
        (self.folder / "base.json").write_text('{"keep": 1, "out": "old", "gone": "x"}')
        script = 'cat "$CONFIG"; echo; echo "$CONFIG"'
        outcome = self.launch(sh(script), config=self.config, values={"base": "base.json"})
        document, path = outcome.log.read_text().splitlines()
        out = Path(path).parent
        self.assertEqual(json.loads(document), {"keep": 1, "out": f"{out}/o", "gone": None})
        self.assertEqual(out.parent, self.home / ".cache/gvsh")

    def test_it_cannot_be_made(self):
        (self.folder / "list.json").write_text("[]")
        (self.folder / "broken.json").write_text("{")
        for base in ("none.json", "list.json", "broken.json"):
            with self.subTest(base):
                error = self.refused(Obstacle.CONFIG, ("true",), config=self.config, values={"base": base})
                self.assertIn(base, error.detail)


class StopTest(LaunchCase):
    def test_at_the_limit_the_whole_group_ends(self):
        # What a shell leaves in the background ignores SIGINT.
        script = "sleep 60 & echo $$ $! > pids; wait"
        for turn in ({"turn": ("cpu",)}, {"own_turn": ("cpu",)}):
            with self.subTest(turn=turn):
                self.pids.unlink(missing_ok=True)
                run = self.launch_to_the_limit(sh(script), ready=2, **turn).run
                self.assertEqual((run.timed_out, run.exit_code), (True, 130))
                self.assert_ended(2)

    def test_what_only_cleans_with_sigint(self):
        script = f"trap 'kill $!; touch cleaned; exit 1' INT; {elsewhere('exec sleep 60')} & echo $$ >> pids; wait"
        run = self.launch_to_the_limit(sh(script), ready=2, graces=(30, 30)).run
        self.assertEqual((run.timed_out, run.exit_code), (True, 1))
        self.assertTrue((self.folder / "cleaned").exists())
        self.assert_ended(2)

    def test_a_child_in_another_session_gets_sigterm_as_soon_as_the_group_ends(self):
        child = elsewhere('trap "touch ended; exit" TERM; while :; do sleep 0.05; done')
        began = time.monotonic()
        self.launch_to_the_limit(sh(f"{child} & echo $$ >> pids; wait"), ready=2, graces=(60, 60))
        self.assertLess(time.monotonic() - began, 40)
        self.assertTrue((self.folder / "ended").exists())
        self.assert_ended(2)

    def test_behind_gvrun_the_command_gets_one_sigint(self):
        self.launch_to_the_limit((sys.executable, "-ISBc", COUNTER), turn=("cpu",), graces=(30, 30))
        self.assertEqual((self.folder / "got").read_text().split(), ["2"])

    def test_gvrun_alone_gets_the_sigint(self):
        with mock.patch.dict(os.environ, {"GVRUN_ALONE": "1"}):
            run = self.launch_to_the_limit(("true",), turn=("cpu",), graces=(30, 30)).run
        self.assertEqual((run.timed_out, run.exit_code), (True, 130))

    def test_a_code_of_gvrun_at_the_limit_is_a_measure(self):
        script = "trap 'exit 75' INT; sleep 60 & echo $$ > pids; wait"
        run = self.launch_to_the_limit(sh(script), turn=("cpu",)).run
        self.assertEqual((run.timed_out, run.exit_code), (True, 75))

    def test_what_ignores_the_signals_is_killed(self):
        script = f"trap '' INT TERM; {elsewhere('exec sleep 60')} & sleep 60 & echo $$ $! >> pids; wait"
        run = self.launch_to_the_limit(sh(script), ready=3).run
        self.assertEqual((run.timed_out, run.exit_code), (True, 137))
        self.assert_ended(3)

    def test_an_interruption_of_the_wait_kills_at_once(self):
        # It interrupts us when it gets the SIGINT of the limit.
        script = f"trap 'kill -INT $PPID' INT; trap '' TERM; {elsewhere('exec sleep 60')} & echo $$ >> pids; " \
                 "while :; do wait; done"
        began = time.monotonic()
        with self.assertRaises(KeyboardInterrupt):
            self.launch_to_the_limit(sh(script), ready=2, graces=(60, 60))
        self.assertLess(time.monotonic() - began, 40)
        self.assert_ended(2)

    def test_the_stop_is_told_once_the_command_has_its_signal(self):
        told = []

        def stopping():
            wait_until((self.folder / "got").exists)
            told.append(1)

        script = "trap 'touch got; exit 1' INT; echo $$ > pids; while :; do sleep 0.05; done"
        self.launch_to_the_limit(sh(script), graces=(30, 30), stopping=stopping)
        self.assertEqual(told, [1])
        self.launch(("true",), stopping=stopping)
        self.assertEqual(told, [1])

    def test_what_fails_when_it_tells_the_stop_leaves_nothing_running(self):
        for error in (KeyboardInterrupt, RuntimeError):
            with self.subTest(error=error.__name__), self.assertRaisesRegex(error, "telling"):
                self.pids.unlink(missing_ok=True)
                self.launch_to_the_limit(
                    sh("trap '' INT TERM; sleep 60 & echo $$ $! > pids; wait"), ready=2, graces=(60, 60),
                    stopping=mock.Mock(side_effect=error("telling")),
                )
            self.assert_ended(2)

    def test_what_no_longer_descends_from_it_stays(self):
        script = f"({elsewhere('exec sleep 60')} &); echo $$ >> pids; exec sleep 60"
        self.launch_to_the_limit(sh(script), ready=2)
        self.assertEqual([alive(pid) for pid in self.started()].count(True), 1)

    def test_a_child_has_the_grace_after_its_leader_ended(self):
        child = "trap 'sleep 0.3; touch cleaned; exit' TERM; echo $$ > pids; while :; do sleep 0.05; done"
        (self.folder / "child").write_text(child)
        run = self.launch_to_the_limit(sh("sh child & wait"), graces=(0.2, 30)).run
        self.assertTrue(run.timed_out)
        self.assertTrue((self.folder / "cleaned").exists())

    def test_an_error_once_the_leader_ended_ends_the_group(self):
        test = self

        class Broken(Machine):
            def memory(self):
                if len(test.started()) == 2:
                    (test.folder / "looking").touch()
                    wait_until(lambda: not alive(test.started()[0]))
                    raise RuntimeError("in a look")
                return memory()

        script = "sleep 60 & echo $$ $! > pids; while [ ! -e looking ]; do sleep 0.02; done"
        with self.assertRaisesRegex(RuntimeError, "in a look"):
            self.launch(sh(script), Broken(home=str(self.home)))
        self.assert_ended(2)

    def test_a_signal_during_the_launch(self):
        real = subprocess.Popen
        got = []
        self.handle(signal.SIGTERM, lambda number, _: got.append(number))
        self.handle(signal.SIGHUP, signal.SIG_IGN)
        handlers = [signal.getsignal(number) for number in (signal.SIGINT, signal.SIGTERM)]

        def popen(*arguments, **options):
            process = real(*arguments, **options)
            self.pids.write_text(str(process.pid))
            self.assertEqual(signal.getsignal(signal.SIGHUP), signal.SIG_IGN)
            for number in signals:
                signal.raise_signal(number)
            return process

        with mock.patch("subprocess.Popen", popen):
            signals = [signal.SIGTERM]
            self.assertEqual(self.launch(("true",)).run.exit_code, 0)
            self.assertEqual(got, [signal.SIGTERM])
            signals = [signal.SIGINT, signal.SIGTERM]
            with self.assertRaises(KeyboardInterrupt):
                self.launch(("sleep", "60"))
        self.assertEqual(got, [signal.SIGTERM] * 2)
        self.assert_ended(1)
        self.assertEqual([signal.getsignal(number) for number in (signal.SIGINT, signal.SIGTERM)], handlers)

    def test_a_number_that_passed_to_another_process_is_not_signalled(self):
        process = subprocess.Popen(("sleep", "60"), cwd=self.folder)
        self.addCleanup(process.wait)
        self.addCleanup(process.kill)
        (number, start), _, _ = _look_up(process.pid)
        with mock.patch("signal.pidfd_send_signal") as sent:
            _signal((number, start - 1), signal.SIGKILL)
            sent.assert_not_called()
            _signal((number, start), signal.SIGKILL)
            sent.assert_called_once()

    def test_a_process_that_ends_while_proc_is_read(self):
        real = os.listdir("/proc")
        # Above the highest number that Linux gives.
        with mock.patch("os.listdir", return_value=[*real, "4194305"]):
            group, _ = _family(os.getpgrp(), {(4194305, 1)})
        self.assertIn(os.getpid(), {number for number, _ in group})
        _signal((4194305, 1), signal.SIGKILL)

    def test_an_interruption_or_an_error_of_a_look_leaves_nothing_running(self):
        ready = self.folder / "pids"

        for error in (KeyboardInterrupt, RuntimeError, FileNotFoundError):

            class Broken(Machine):
                raised = False

                def memory(self):
                    # Only once: the look after the end must not hide that this one was taken for something else.
                    if not self.raised and ready.exists() and len(ready.read_text().split()) == 2:
                        self.raised = True
                        raise error("in a look")
                    return memory()

            with self.subTest(error=error.__name__):
                ready.unlink(missing_ok=True)
                with self.assertRaisesRegex(error, "in a look"):
                    self.launch(sh("sleep 60 & echo $$ $! > pids; wait"), Broken(home=str(self.home)))
                self.assert_ended(2)
                self.assertEqual(self.left_in_cache(), [])


if __name__ == "__main__":
    unittest.main()
