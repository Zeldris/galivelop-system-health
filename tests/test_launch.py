"""The launcher of a workload, with tiny commands, a fake gvrun and a simulated machine."""

import json
import os
import signal
import stat
import tempfile
import time
import unittest
from datetime import datetime
from pathlib import Path
from unittest import mock

from gvsh.platforms import ReadError, Reason
from gvsh.workloads import Config, NotMeasured, Obstacle, Repo, Workload, fill, launch
from tests.machines import gvrun_status
from tests.test_sampling import Machine, memory

# Writes its arguments and runs what follows `--`, as `gvrun hold` does.
FAKE_GVRUN = """#!/bin/sh
printf '%s\\n' "$@" > "$GVRUN_ARGS"
while [ "$1" != "--" ]; do shift; done
shift
exec "$@"
"""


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

    def end_processes(self):
        for pid in self.started():
            if alive(pid):
                os.kill(pid, signal.SIGKILL)

    def started(self):
        return [int(word) for word in self.pids.read_text().split()] if self.pids.exists() else []

    def machine(self, **answers):
        return Machine(home=str(self.home), **answers)

    def launch(self, command, platform=None, values={}, limit=30.0, repo="example", **fields):
        fields.setdefault("own_turn", () if "turn" in fields else ("gpu",))
        workload = Workload(command, values=tuple(values), **fields)
        return launch(
            platform or self.machine(),
            Repo(repo, "2000-01-01", workload),
            self.folder,
            values,
            limit=limit,
            look_seconds=0.05,
            turns_seconds=0.05,
            grace_seconds=1.0,
        )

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
                # The third time is the first look at the turns during the run.
                if self.asked == 3:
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
                if self.asked > 3:
                    looked.touch()
                return gvrun_status()

        outcome = self.launch(sh("while [ ! -e looked ]; do sleep 0.02; done"), Watched(home=str(self.home)))
        self.assertIs(outcome.run.alone, True)

    def test_what_runs_on_after_a_normal_end_stays(self):
        self.launch(sh("sleep 60 & echo $! > pids"))
        self.assertTrue(alive(self.started()[0]))

    def test_what_cannot_be_deleted_is_told(self):
        if os.geteuid() == 0:
            self.skipTest("root deletes it all")
        outcome = self.launch(sh('mkdir "{out}/locked" && touch "{out}/locked/x" && chmod 500 "{out}/locked"'))
        self.addCleanup(lambda: (outcome.left / "locked").chmod(0o700))
        self.assertEqual(self.left_in_cache(), [outcome.left])


class RefusalTest(LaunchCase):
    def test_what_the_caller_gives_wrong(self):
        asking = Repo("example", "2000-01-01", Workload(("true", "{a}"), own_turn=("gpu",), values=("a",)))
        with self.assertRaisesRegex(ValueError, "missing value: a"):
            launch(self.machine(), asking, self.folder, {}, limit=1)
        for name in ("..", "a/b", ""):
            with self.subTest(name=name), self.assertRaisesRegex(ValueError, "not a repo name"):
                self.launch(("true",), repo=name)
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

    def test_before_fails_or_takes_too_long(self):
        cases = {"exit 3": (sh("exit 3"), 30.0), "over the limit": (sh("echo $$ > pids; sleep 60"), 1.5),
                 "No such file": (("gvsh-no-such-program",), 30.0)}
        for detail, (command, limit) in cases.items():
            with self.subTest(detail):
                error = self.refused(Obstacle.BEFORE, sh("touch ran"), before=(command,), limit=limit)
                self.assertIn(detail, error.detail)
        self.assertFalse((self.folder / "ran").exists())
        self.assertFalse(alive(self.started()[0]))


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
        script = "sleep 60 & echo $$ $! > pids; wait"
        for turn in ({"turn": ("cpu",)}, {"own_turn": ("cpu",)}):
            with self.subTest(turn=turn):
                run = self.launch(sh(script), limit=1.5, **turn).run
                self.assertEqual((run.timed_out, run.exit_code), (True, 143))
                for pid in self.started():
                    wait_until(lambda: not alive(pid))

    def test_what_ignores_sigterm_is_killed(self):
        run = self.launch(sh('trap "" TERM; sleep 60 & echo $$ $! > pids; wait'), limit=1.5).run
        self.assertEqual((run.timed_out, run.exit_code), (True, 137))
        for pid in self.started():
            wait_until(lambda: not alive(pid))

    def test_a_child_has_the_grace_after_its_leader_ended(self):
        child = "trap 'sleep 0.3; touch cleaned; exit' TERM; while :; do sleep 0.05; done"
        (self.folder / "child").write_text(child)
        run = self.launch(sh("sh child & echo $! > pids; wait"), limit=1.5).run
        self.assertTrue(run.timed_out)
        self.assertTrue((self.folder / "cleaned").exists())

    def test_an_interruption_or_an_error_of_a_look_leaves_nothing_running(self):
        ready = self.folder / "pids"

        for error in (KeyboardInterrupt, RuntimeError):

            class Broken(Machine):
                def memory(self):
                    if ready.exists() and len(ready.read_text().split()) == 2:
                        raise error("in a look")
                    return memory()

            with self.subTest(error=error.__name__):
                ready.unlink(missing_ok=True)
                with self.assertRaisesRegex(error, "in a look"):
                    self.launch(sh("sleep 60 & echo $$ $! > pids; wait"), Broken(home=str(self.home)))
                for pid in self.started():
                    wait_until(lambda: not alive(pid))
                self.assertEqual(self.left_in_cache(), [])


if __name__ == "__main__":
    unittest.main()
