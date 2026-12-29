"""What gvrun and gmod answer, as readings, with every adapter."""

import errno
import json
import os
import unittest
from unittest import mock

from gvsh import siblings
from gvsh.diagnosis import Outcome, take
from gvsh.platforms import ReadError, Reason, detect
from gvsh.platforms.host import Host
from tests.machines import (
    deck_host,
    each_adapter,
    failure,
    gmod_detect,
    gmod_inventory,
    gvrun_status,
    steam_deck,
)

COMMANDS = {
    "turns": "gvrun status --json",
    "hardware": "gmod detect --json",
    "models": "gmod inventory --json",
}
MIB = 1024 * 1024


class SiblingCase(unittest.TestCase):
    def read(self, probe, output, check):
        """Run `check` over the readings of `probe` when its command gives `output`, with the rest as always."""
        host = deck_host()
        host.tools[" ".join(COMMANDS[probe].split()[:2])] = output

        def judge(platform):
            check([reading for reading in take(platform) if reading.probe == probe])

        each_adapter(self, steam_deck(), judge, host=host)

    def values(self, probe, output, expected, failures=()):
        def check(readings):
            read = [r for r in readings if r.outcome is Outcome.READ]
            self.assertEqual([(r.subject, r.quantity, r.value) for r in read], expected)
            failed = [(r.source, r.reason) for r in readings if r.outcome is Outcome.UNREADABLE]
            self.assertEqual(failed, list(failures))

        self.read(probe, output, check)


class TurnsTest(SiblingCase):
    def test_free(self):
        self.values("turns", gvrun_status(), [
            ("gpu", "capacity", 1), ("gpu", "busy", 0), ("gpu", "waiting", 0),
            ("cpu", "capacity", 2), ("cpu", "busy", 0), ("cpu", "waiting", 0),
        ])

    def test_busy(self):
        output = gvrun_status("gvoice", ["gvig", "gvid"], ("gvig", None), ["example:7b"])
        self.values("turns", output, [
            ("gpu", "capacity", 1), ("gpu", "busy", 1), ("gpu", "waiting", 2), ("gpu", "holder", "gvoice"),
            ("cpu", "capacity", 2), ("cpu", "busy", 1), ("cpu", "waiting", 0), ("cpu", "holder", "gvig"),
            ("ollama", "loaded", "example:7b"),
        ])

    def test_what_gvrun_cannot_tell(self):
        status = json.loads(gvrun_status(warnings=["status.bad_resources", "status.dead_record"]))
        status["resources"] = {"gpu": {"busy": None, "holder": {}, "capacity": 1, "waits": []}}
        self.values(
            "turns", json.dumps(status),
            [("gpu", "capacity", 1), ("gpu", "waiting", 0)],
            [("gvrun status --json: gpu", Reason.FAILED), ("/state/resources.json", Reason.MALFORMED)],
        )

    def test_a_holder_without_a_record(self):
        status = json.loads(gvrun_status("x"))
        status["resources"]["gpu"]["holder"] = {}
        self.read("turns", json.dumps(status), lambda readings: self.assertEqual(
            [(r.quantity, r.value) for r in readings if r.subject == "gpu"],
            [("capacity", 1), ("busy", 1), ("waiting", 0)]))

    def test_a_busy_slot_with_a_null_holder(self):
        status = json.loads(gvrun_status("x"))
        status["resources"]["gpu"]["holder"] = None
        self.read("turns", json.dumps(status), lambda readings: self.assertEqual(
            [(r.quantity, r.value) for r in readings if r.subject == "gpu"],
            [("capacity", 1), ("busy", 1), ("waiting", 0)]))

    def test_a_slot_over_a_lowered_capacity(self):
        for first, busy, holders in ((None, 0, ["b"]), ("a", 1, ["a", "b"])):
            status = json.loads(gvrun_status(cpu=(first, "b")))
            status["resources"]["cpu"]["capacity"] = 1
            expected = [("capacity", 1), ("busy", busy), ("waiting", 0)] + [("holder", app) for app in holders]
            with self.subTest(first=first):
                self.read("turns", json.dumps(status), lambda readings: self.assertEqual(
                    [(r.quantity, r.value) for r in readings if r.subject == "cpu"], expected))


class HardwareTest(SiblingCase):
    def test_shared_memory(self):
        self.values("hardware", gmod_detect(), [
            ("cpu", "name", "Example APU"), ("cpu", "cores", 4), ("cpu", "threads", 8),
            (None, "memory", 14000 * MIB),
            ("gpu 0", "name", "Example GPU"), ("gpu 0", "memory-kind", "shared"),
            (None, "compute-api", "vulkan"), (None, "compute-api", "cpu"),
        ])

    def test_two_equal_cards(self):
        card = {"name": "Card", "vendor": None, "integrated": False, "vramMiB": 8000, "sharedMemory": False}
        output = gmod_detect(gpus=[card, card], cpu={"model": None, "cores": None, "threads": 2}, ramMiB=None)
        self.values("hardware", output, [
            ("cpu", "threads", 2),
            ("gpu 0", "name", "Card"), ("gpu 0", "memory-kind", "own"), ("gpu 0", "memory", 8000 * MIB),
            ("gpu 1", "name", "Card"), ("gpu 1", "memory-kind", "own"), ("gpu 1", "memory", 8000 * MIB),
            (None, "compute-api", "vulkan"), (None, "compute-api", "cpu"),
        ])


class ModelsTest(SiblingCase):
    def test_none(self):
        self.values("models", gmod_inventory(), [(None, "stored-count", 0)])

    def test_inventory(self):
        output = gmod_inventory(
            [("a:q4", "complete", 10, "/models"), ("a:q4", "partial", 4, "/old")],
            [("a.gguf", 2, 10)],
            ["/closed"],
        )
        self.values("models", output, [
            (None, "stored-count", 2),
            ("a:q4", "state", "complete"), ("a:q4", "size", 10),
            ("a:q4", "state", "partial"), ("a:q4", "size", 4),
            ("a.gguf", "copies", 2), ("a.gguf", "reclaimable", 10),
        ], [("/closed", Reason.FAILED)])
        self.read("models", output, lambda readings: self.assertEqual(
            [r.source for r in readings if r.quantity == "state"], ["/models", "/old"]))


class FailureTest(SiblingCase):
    def test_a_tool_that_does_not_answer(self):
        cases = [(failure(errno.ENOENT), Reason.MISSING), (failure(errno.EIO), Reason.FAILED)]
        for probe, source in COMMANDS.items():
            for answer, reason in cases:
                with self.subTest(probe=probe, reason=reason):
                    self.values(probe, answer, [], [(source, reason)])

    def test_a_contract_that_is_not_known(self):
        good = {"turns": gvrun_status("x"), "hardware": gmod_detect(), "models": gmod_inventory([("a", "b", 1, "/")])}
        changes = {
            "turns": [
                {"schema": "gvrun.status/1"}, {"resources": []}, {"ollama": None}, {"warnings": [1]},
                {"resources": {"gpu": {"busy": 1, "holder": {}, "capacity": 1, "waits": []}}},
                {"resources": {"gpu": {"busy": True, "holder": [], "capacity": 1, "waits": []}}},
                {"resources": {"gpu": {"busy": True, "holder": {}, "capacity": True, "waits": []}}},
                {"resources": {"gpu": {"busy": False, "holder": {}, "capacity": 10**400, "waits": []}}},
                *({"warnings": [{"code": "status.bad_resources", "params": params}]} for params in (None, [], "x")),
            ],
            "hardware": [{"schema": "gmod.machine/1"}, {"cpu": {}}, {"ramMiB": "8"}, {"ramMiB": -1}, {"gpus": [{}]},
                         {"ramMiB": 10**400}, {"ramMiB": 2**62}],
            "models": [{"schema": None}, {"variants": {}}, {"duplicates": [{"name": "a"}]}, {"problems": None}],
        }
        for probe, source in COMMANDS.items():
            document = json.loads(good[probe])
            texts = ["", "[]", "null", "[" * 100_000]
            texts += [json.dumps({**document, **change}) for change in changes[probe]]
            texts += [json.dumps({k: v for k, v in document.items() if k != "schema"})]
            for text in texts:
                with self.subTest(probe=probe, text=text[:120]):
                    self.values(probe, text, [], [(source, Reason.MALFORMED)])

    def test_unknown_fields_are_ignored(self):
        document = {**json.loads(gmod_detect()), "new": 1}
        self.read("hardware", json.dumps(document), lambda readings: self.assertEqual(
            {r.outcome for r in readings}, {Outcome.READ}))


class RealMachineTest(unittest.TestCase):
    def test_python_tools_leave_nothing_next_to_their_code(self):
        with mock.patch.dict(os.environ):
            os.environ.pop("PYTHONDONTWRITEBYTECODE", None)
            self.assertEqual(Host().run("python3", "-c", "import sys; print(sys.dont_write_bytecode)"), "True\n")

    def installed(self, ask):
        """What it prints must be understood; a tool that is not there or lacks the command checks nothing."""
        try:
            ask(detect())
        except ReadError as error:
            if error.reason not in (Reason.MISSING, Reason.FAILED):
                raise
            self.skipTest(f"{error.source}: {error.reason.value}")

    def test_installed_gvrun_status_keeps_its_contract(self):
        self.installed(siblings.turns)

    def test_installed_gmod_detect_keeps_its_contract(self):
        self.installed(siblings.hardware)

    def test_installed_gmod_inventory_keeps_its_contract(self):
        self.installed(siblings.models)


if __name__ == "__main__":
    unittest.main()
