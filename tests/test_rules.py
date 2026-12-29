"""The rules: what is a finding, how bad it is and what cannot be judged."""

import unittest
from datetime import datetime, timezone

from gvsh.diagnosis import (
    METRICS,
    PROBES,
    Group,
    Outcome,
    Reading,
    Rule,
    Severity,
    Unit,
    Unjudged,
    judge,
    load_rules,
)
from gvsh.platforms import Reason

NOW = datetime(2000, 1, 1, tzinfo=timezone.utc)
CRITICAL, WARNING, INFO = Severity.CRITICAL, Severity.WARNING, Severity.INFO


def read(probe, subject=None, source="/source", **quantities):
    """The readings of one subject; `quota_limit` is the quantity "quota-limit"."""
    return [
        Reading(probe, NOW, Outcome.READ, source, subject, name.replace("_", "-"), value)
        for name, value in quantities.items()
    ]


def found(readings, rules=None):
    """[(rule, severity, subject)] with the rules of the catalog."""
    findings, _ = judge(readings, rules or load_rules())
    return [(finding.rule, finding.severity, finding.measured.subject) for finding in findings]


def not_judged(readings, rules=None):
    """[(why, subject, quantities of the proof)] with the rules of the catalog."""
    _, unjudged = judge(readings, rules or load_rules())
    return [(item.why, item.subject, [r.quantity for r in item.readings]) for item in unjudged]


class CatalogTest(unittest.TestCase):
    def test_rules_are_sound(self):
        rules = load_rules()
        self.assertEqual(len({rule.id for rule in rules}), len(rules))
        for rule in rules:
            with self.subTest(rule=rule.id):
                self.assertIn(rule.probe, {probe.name for probe in PROBES})
                self.assertIn(rule.metric, METRICS)
                self.assertTrue(rule.thresholds)
                # Worst first, and the worse the further.
                values = list(rule.thresholds.values())
                self.assertEqual(values, sorted(set(values), reverse=METRICS[rule.metric].high_is_bad))
                self.assertEqual(list(rule.thresholds), [s for s in Severity if s in rule.thresholds])


class SpaceTest(unittest.TestCase):
    def test_reaching_a_threshold_is_enough(self):
        for used, severity in ((8499, None), (8500, WARNING), (9499, WARNING), (9500, CRITICAL), (10000, CRITICAL)):
            with self.subTest(used=used):
                readings = read("disk", "/home", used=used, available=10000 - used)
                self.assertEqual(found(readings), [("disk-space", severity, "/home")] if severity else [])

    def test_reserved_blocks_do_not_count(self):
        # 80 % of the total, but only 10 of what is left can be written: 88,9 %, as in df.
        readings = read("disk", "/", total=100, used=80, available=10)
        (finding,), _ = judge(readings, load_rules())
        self.assertAlmostEqual(finding.measured.value, 100 * 80 / 90)
        self.assertEqual(finding.measured.available, 10)
        self.assertEqual([r.quantity for r in finding.measured.readings], ["used", "available"])

    def test_what_cannot_be_written_is_not_a_finding(self):
        full = {"used": 100, "available": 0, "inodes_total": 10, "inodes_available": 0}
        self.assertEqual(found(read("disk", "/", access="read-only", **full)), [])
        self.assertEqual(len(found(read("disk", "/", access="read-write", **full))), 2)
        # Said once, though neither space nor inodes are judged.
        self.assertEqual(
            not_judged(read("disk", "/", access="read-only", **full)), [(Unjudged.READ_ONLY, "/", ["access"])])

    def test_quota_of_temporary_files(self):
        cases = [
            # (used, available, quota limit, quota used): (severity, room left)
            ((10, 90, 50, 49), (CRITICAL, 1)),
            ((98, 2, 50, 10), (CRITICAL, 2)),
            ((10, 90, 50, 60), (CRITICAL, 0)),
            ((10, 90, 50, 10), None),
        ]
        for (used, available, limit, mine), expected in cases:
            with self.subTest(used=used, limit=limit, mine=mine):
                readings = read("tmp", "/tmp", used=used, available=available, quota_limit=limit, quota_used=mine)
                findings, _ = judge(readings, load_rules())
                given = [(finding.severity, finding.measured.available) for finding in findings]
                self.assertEqual(given, [expected] if expected else [])

    def test_quota_without_the_space(self):
        self.assertEqual(
            found(read("tmp", "/tmp", quota_limit=100, quota_used=90)), [("tmp-space", WARNING, "/tmp")]
        )

    def test_nothing_to_divide_by(self):
        cases = [
            (read("disk", "/", used=0, available=0), "/", ["used", "available"]),
            (read("tmp", "/tmp", used=0, available=0, quota_limit=0, quota_used=0), "/tmp",
             ["used", "available", "quota-limit", "quota-used"]),
            (read("memory", total=0, available=0), None, ["total", "available"]),
            (read("swap", total=0, free=0), None, ["total", "free"]),
        ]
        for readings, subject, quantities in cases:
            with self.subTest(probe=readings[0].probe):
                self.assertEqual(found(readings), [])
                self.assertEqual(not_judged(readings), [(Unjudged.NO_ROOM, subject, quantities)])

    def test_nothing_read_is_not_said(self):
        self.assertEqual(not_judged(read("tmp", "/tmp", quota_limit=100)), [])

    def test_an_empty_room_neither_fills_nor_leaves_room(self):
        readings = read("tmp", "/tmp", used=0, available=0, quota_limit=1000, quota_used=850)
        (finding,), unjudged = judge(readings, load_rules())
        measured = finding.measured
        self.assertEqual((measured.value, measured.available, unjudged), (85.0, 150, ()))
        self.assertEqual([r.quantity for r in measured.readings], ["quota-limit", "quota-used"])

    def test_inodes(self):
        readings = read("disk", "/home", used=1, available=99, inodes_total=100, inodes_available=4)
        self.assertEqual(found(readings), [("disk-inodes", CRITICAL, "/home")])


class OtherRulesTest(unittest.TestCase):
    def test_memory_and_swap(self):
        self.assertEqual(found(read("memory", total=100, available=5)), [("memory", CRITICAL, None)])
        self.assertEqual(found(read("memory", total=100, available=16)), [])
        # Full swap with memory to spare is not an emergency.
        self.assertEqual(found(read("swap", total=100, free=0)), [("swap", WARNING, None)])

    def test_temperature_against_its_own_limit(self):
        for current, severity in ((94.9, None), (95.0, WARNING), (100.0, CRITICAL), (120.0, CRITICAL)):
            with self.subTest(current=current):
                readings = read("temperature", "chip edge", current=current, critical=100.0)
                self.assertEqual(found(readings), [("temperature", severity, "chip edge")] if severity else [])

    def test_temperature_without_a_limit_is_not_judged(self):
        readings = [
            *read("temperature", "a", current=99.0),
            *read("temperature", "b", current=99.0, critical=0.0),
            *read("temperature", "c", current=20.0, critical=100.0),
        ]
        findings, unjudged = judge(readings, load_rules())
        self.assertEqual(findings, ())
        self.assertEqual(
            [(item.subject, item.why) for item in unjudged], [("a", Unjudged.NO_LIMIT), ("b", Unjudged.NO_LIMIT)])

    def test_equal_drives_are_judged_apart(self):
        readings = [
            *read("temperature", "nvme Composite", "/hwmon1", current=20.0, critical=80.0),
            *read("temperature", "nvme Composite", "/hwmon2", current=80.0, critical=80.0),
        ]
        (finding,), _ = judge(readings, load_rules())
        self.assertEqual({r.source for r in finding.measured.readings}, {"/hwmon2"})

    def test_battery(self):
        for health, severity in ((81.0, None), (80.0, INFO), (60.0, WARNING)):
            with self.subTest(health=health):
                readings = read("battery", "BAT1", status="Full", charge=1, health=health)
                self.assertEqual(found(readings), [("battery-health", severity, "BAT1")] if severity else [])

    def test_battery_without_its_design_capacity(self):
        readings = [
            *read("battery", "BAT0", "/status", status="Full"),
            *read("battery", "BAT0", "/charge", charge=90),
            *read("battery", "BAT1", health=90.0, charge=1),
        ]
        self.assertEqual(not_judged(readings), [(Unjudged.NO_DESIGN_CAPACITY, "BAT0", ["status", "charge"])])

    def test_two_rules_of_a_metric_do_not_repeat_what_is_not_judged(self):
        rules = [Rule(name, "memory", "memory-used", {INFO: 0}) for name in ("one", "two")]
        self.assertEqual(
            not_judged(read("memory", total=0, available=0), rules),
            [(Unjudged.NO_ROOM, None, ["total", "available"])])

    def test_failed_units_are_grouped(self):
        names = ["b.service", "dump@1.service", "dump@2.service", "app-x@y.service"]  # gw-allow-private: systemd units
        readings = read("services", "system", failed_count=len(names))
        for name in names:
            readings += read("services", "system", failed=name)
        readings += read("services", "user", failed_count=0)
        (finding,), _ = judge(readings, load_rules())
        self.assertEqual((finding.severity, finding.measured.subject, finding.measured.value), (WARNING, "system", 4))
        self.assertEqual(
            finding.measured.groups, (Group("dump@", 2), Group("b.service", 1), Group("app-x@", 1))
        )
        self.assertEqual(len(finding.measured.readings), 5)


class JudgeTest(unittest.TestCase):
    def test_worst_first_then_the_order_of_the_rules(self):
        readings = [
            *read("battery", "BAT1", health=70.0),
            *read("memory", total=100, available=1),
            *read("disk", "/a", used=90, available=10),
            *read("disk", "/b", used=99, available=1),
        ]
        self.assertEqual(found(readings), [
            ("disk-space", CRITICAL, "/b"),
            ("memory", CRITICAL, None),
            ("disk-space", WARNING, "/a"),
            ("battery-health", INFO, "BAT1"),
        ])

    def test_only_what_was_read_counts(self):
        readings = [
            Reading("memory", NOW, Outcome.UNREADABLE, "/proc/meminfo", reason=Reason.MISSING),
            Reading("battery", NOW, Outcome.NOT_APPLICABLE),
        ]
        self.assertEqual(judge(readings, load_rules()), ((), ()))

    def test_a_rule_sees_only_its_probe(self):
        rule = Rule("mine", "disk", "space-used", {INFO: 0})
        readings = [*read("tmp", "/tmp", used=1, available=1), *read("disk", "/", used=1, available=1)]
        (finding,), _ = judge(readings, [rule])
        self.assertEqual((finding.measured.subject, finding.threshold, finding.unit), ("/", 0, Unit.PERCENT))


if __name__ == "__main__":
    unittest.main()
