"""The probes over simulated machines, with every adapter, and once on the real one."""

import errno
import unittest
from datetime import datetime, timedelta, timezone

from gvsh.diagnosis import PROBES, Measure, Outcome, Probe, Reading, Unit, take
from gvsh.platforms import Capability, ReadError, Reason, detect
from tests.machines import (
    SimulatedHost,
    deck_host,
    each_adapter,
    failure,
    linux_pc,
    pc_host,
    steam_deck,
)

NOW = datetime(2000, 1, 1, tzinfo=timezone.utc)
READ, UNREADABLE, NOT_APPLICABLE = Outcome.READ, Outcome.UNREADABLE, Outcome.NOT_APPLICABLE
BLOCK = 4096


def values(readings, probe):
    """{(subject, quantity): value} of what a probe read."""
    return {(r.subject, r.quantity): r.value for r in readings if r.probe == probe and r.outcome is READ}


def failures(readings, probe):
    return [(r.source, r.reason) for r in readings if r.probe == probe and r.outcome is UNREADABLE]


def outcomes(readings, probe):
    return {r.outcome for r in readings if r.probe == probe}


class DiagnosisCase(unittest.TestCase):
    def on(self, files, host, check):
        each_adapter(self, files, lambda platform: check(take(platform, clock=lambda: NOW)), host=host)


class ProbeTest(DiagnosisCase):
    def test_deck(self):
        def check(readings):
            self.assertEqual({r.outcome for r in readings}, {READ})
            self.assertEqual(values(readings, "system"), {
                (None, "name"): "SteamOS",
                (None, "version"): "3.0",
                (None, "build"): "20000101.1",
                (None, "kernel"): "6.0.0-valve1-neptune",
            })
            disk = values(readings, "disk")
            self.assertEqual({subject for subject, _ in disk}, {"/", "/home", "/run/media/user/card"})
            self.assertEqual({key[1]: value for key, value in disk.items() if key[0] == "/home"}, {
                "total": 50000 * BLOCK,
                "used": 39000 * BLOCK,
                "available": 10000 * BLOCK,
                "access": "read-write",
                "inodes-total": 4000,
                "inodes-available": 3000,
            })
            self.assertNotIn(("/", "inodes-total"), disk)
            self.assertEqual(disk["/", "access"], "read-only")
            self.assertEqual(values(readings, "tmp"), {
                ("/tmp", "total"): 2000 * BLOCK,
                ("/tmp", "used"): 500 * BLOCK,
                ("/tmp", "available"): 1500 * BLOCK,
                ("/tmp", "access"): "read-write",
                ("/tmp", "inodes-total"): 900,
                ("/tmp", "inodes-available"): 800,
                ("/tmp", "quota-limit"): 6000000,
                ("/tmp", "quota-used"): 2048000,
            })
            self.assertEqual(values(readings, "memory"), {
                (None, "total"): 15000000 * 1024, (None, "available"): 9000000 * 1024})
            self.assertEqual(values(readings, "swap"), {
                (None, "total"): 7500000 * 1024, (None, "free"): 7000000 * 1024})
            self.assertEqual(values(readings, "temperature"), {
                ("acpitz temp1", "current"): 45.0,
                ("acpitz temp1", "critical"): 105.0,
                ("nvme Composite", "current"): 38.85,
                ("nvme Composite", "critical"): 84.85,
                ("amdgpu edge", "current"): 50.0,
            })
            self.assertEqual(values(readings, "battery"), {
                ("BAT1", "status"): "Discharging", ("BAT1", "charge"): 80, ("BAT1", "health"): 90.0})
            self.assertEqual(values(readings, "services"), {
                ("system", "failed-count"): 1,
                ("system", "failed"): "example.service",
                ("user", "failed-count"): 0,
            })

        self.on(steam_deck(), deck_host(), check)

    def test_what_a_machine_does_not_have(self):
        def check(readings):
            missing = [r.probe for r in readings if r.outcome is NOT_APPLICABLE]
            self.assertEqual(missing, ["swap", "battery"])
            self.assertEqual([r for r in readings if r.outcome is UNREADABLE], [])
            self.assertEqual(values(readings, "system"), {
                (None, "name"): "Example Linux", (None, "kernel"): "6.1.0-example"})
            self.assertNotIn(("/tmp", "quota-limit"), values(readings, "tmp"))
            # A healthy machine says so: it is not one without services.
            self.assertEqual(values(readings, "services"), {
                ("system", "failed-count"): 0, ("user", "failed-count"): 0})

        self.on(linux_pc(), pc_host(), check)

    def test_nothing_can_be_read(self):
        def check(readings):
            self.assertEqual([r.probe for r in readings if r.outcome is NOT_APPLICABLE], ["services"])
            for probe in ("system", "disk", "tmp", "memory", "swap", "temperature", "battery"):
                self.assertEqual(outcomes(readings, probe), {UNREADABLE}, probe)
            self.assertEqual(failures(readings, "system"), [
                ("/usr/lib/os-release", Reason.MISSING), ("/proc/sys/kernel/osrelease", Reason.MISSING)])

        self.on({}, SimulatedHost(quota=failure(errno.EPERM)), check)

    def test_one_failure_does_not_hide_the_rest(self):
        files = steam_deck()
        files["etc/os-release"] = "two words\n"
        files["sys/class/hwmon/hwmon1/temp1_input"] = "hot\n"
        files["sys/class/power_supply/BAT1/capacity"] = "full\n"
        host = deck_host()
        host.spaces["/home"] = failure(errno.EIO)
        host.answer = failure(errno.ENOSYS)
        host.failed["user"] = failure(errno.EIO)

        def check(readings):
            expected = {
                "system": ("/etc/os-release", Reason.MALFORMED),
                "disk": ("/home", Reason.FAILED),
                "tmp": ("/tmp", Reason.FAILED),
                "temperature": ("/sys/class/hwmon/hwmon1/temp1_input", Reason.MALFORMED),
                "battery": ("/sys/class/power_supply/BAT1/capacity", Reason.MALFORMED),
                "services": ("systemctl --user list-units --failed --output=json --no-pager", Reason.FAILED),
            }
            for probe, failed in expected.items():
                self.assertEqual(failures(readings, probe), [failed], probe)
                self.assertIn(READ, outcomes(readings, probe), probe)

        self.on(files, host, check)

    def test_quota_is_read_without_the_space(self):
        host = deck_host()
        del host.spaces["/tmp"]

        def check(readings):
            self.assertEqual(failures(readings, "tmp"), [("/tmp", Reason.MISSING)])
            self.assertIn(("/tmp", "quota-limit"), values(readings, "tmp"))

        self.on(steam_deck(), host, check)

    def test_equal_drives_differ_in_source(self):
        files = steam_deck()
        for name, content in list(files.items()):
            if "/hwmon1/" in name:
                files[name.replace("hwmon1", "hwmon9")] = content

        def check(readings):
            sources = [r.source for r in readings if (r.subject, r.quantity) == ("nvme Composite", "current")]
            self.assertEqual(sources, [f"/sys/class/hwmon/hwmon{n}/temp1_input" for n in (1, 9)])

        self.on(files, deck_host(), check)


class TakeTest(DiagnosisCase):
    def taken(self, probe, files=None, clock=lambda: NOW):
        found = []
        each_adapter(self, files or {}, lambda platform: found.append(take(platform, [probe], clock)))
        self.assertEqual(found[0], found[1])
        return found[0]

    def test_readings(self):
        def read(platform):
            yield Measure("size", 3, Unit.BYTES, "/a", "one")
            yield ReadError("/b", Reason.DENIED)
            yield Measure("name", "x", None, "/c")
            raise ReadError("/d", Reason.MISSING)

        self.assertEqual(self.taken(Probe("example", read)), (
            Reading("example", NOW, READ, "/a", "one", "size", 3, Unit.BYTES),
            Reading("example", NOW, UNREADABLE, "/b", reason=Reason.DENIED),
            Reading("example", NOW, READ, "/c", None, "name", "x"),
            Reading("example", NOW, UNREADABLE, "/d", reason=Reason.MISSING),
        ))

    def test_needs(self):
        def read(platform):
            yield Measure("size", 3, Unit.BYTES, "/a")

        probe = Probe("example", read, Capability.BATTERY)
        self.assertEqual(self.taken(probe, linux_pc()), (Reading("example", NOW, NOT_APPLICABLE),))
        self.assertEqual(self.taken(probe, steam_deck())[0].outcome, READ)
        # Not knowing whether the machine has it is no reason to skip it.
        self.assertEqual(self.taken(probe, {})[0].outcome, READ)

    def test_every_probe_answers(self):
        self.assertEqual(len({probe.name for probe in PROBES}), len(PROBES))
        for files in (steam_deck(), linux_pc(), {}):
            self.on(files, None, lambda readings: self.assertEqual(
                list(dict.fromkeys(r.probe for r in readings)), [probe.name for probe in PROBES]))

    def test_real_machine(self):
        before = datetime.now(timezone.utc)
        readings = take(detect())
        self.assertEqual({r.probe for r in readings}, {probe.name for probe in PROBES})
        for reading in readings:
            self.assertEqual(reading.at.utcoffset(), timedelta(0))
            self.assertTrue(before <= reading.at <= datetime.now(timezone.utc))
        for probe in ("system", "disk", "tmp", "memory"):
            self.assertIn(READ, outcomes(readings, probe), probe)


if __name__ == "__main__":
    unittest.main()
