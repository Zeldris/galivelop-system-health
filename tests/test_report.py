"""The report as a JSON document, against its schema, and as text for a person."""

import errno
import json
import re
import unittest
from datetime import datetime, timezone
from importlib import resources

from gvsh.check import render
from gvsh.diagnosis import KIND, document, examine, load_rules
from gvsh.texts import SUPPORTED, Texts, load_catalog
from tests.machines import (
    SimulatedHost,
    deck_host,
    each_adapter,
    failure,
    linux_pc,
    meminfo,
    pc_host,
    steam_deck,
    units,
)

NOW = datetime(2000, 1, 1, tzinfo=timezone.utc)
TYPES = {"object": dict, "array": list, "string": str, "integer": int, "number": (int, float), "null": type(None)}


def problems(value, schema, root, path="$"):
    """What in `value` breaks `schema`, for the keywords that the schemas of gvsh use; any other is an error."""
    if "$ref" in schema:
        yield from problems(value, root["$defs"][schema["$ref"].removeprefix("#/$defs/")], root, path)
    types = schema.get("type", list(TYPES))
    if not any(isinstance(value, TYPES[name]) for name in ([types] if isinstance(types, str) else types)):
        yield f"{path}: {value!r} is not {types}"
        return
    for keyword, rule in schema.items():
        if keyword in ("$id", "$comment", "$defs", "$ref", "type", "additionalProperties"):
            continue
        elif keyword == "const":
            broken = value != rule
        elif keyword == "enum":
            broken = value not in rule
        elif keyword == "pattern":
            broken = not re.search(rule, value)
        elif keyword == "minLength":
            broken = len(value) < rule
        elif keyword == "minimum":
            broken = value is not None and value < rule
        elif keyword == "required":
            broken = not set(rule) <= set(value)
        elif keyword == "properties":
            broken = schema["additionalProperties"] is not False or not set(value) <= set(rule)
            for name in set(value) & set(rule):
                yield from problems(value[name], rule[name], root, f"{path}.{name}")
        elif keyword == "items":
            broken = False
            for index, item in enumerate(value):
                yield from problems(item, rule, root, f"{path}[{index}]")
        else:
            raise AssertionError(f"{path}: this test does not know {keyword!r}")
        if broken:
            yield f"{path}: {value!r} breaks {keyword} {rule!r}"


def bad_day():
    """The Deck with every rule broken, a name that is not UTF-8 and one that drives the terminal."""
    files = steam_deck()
    files["proc/meminfo"] = (
        "MemTotal: 1000 kB\nMemFree: 10 kB\nMemAvailable: 20 kB\nSwapTotal: 1000 kB\nSwapFree: 100 kB\n"
    )
    files["proc/self/mountinfo"] += (
        "44 25 8:1 / /run/media/user/\udcff\\012\x1b[31m rw shared:5 - ext4 /dev/sda1 rw\n"
    )
    files["sys/class/hwmon/hwmon1/temp1_input"] = "84850\n"
    files["sys/class/power_supply/BAT1/charge_full"] = "3500000\n"
    host = deck_host()
    host.spaces["/run/media/user/\udcff\n\x1b[31m"] = (1000, 10, 10, 100, 1)
    host.spaces["/tmp"] = (2000, 1500, 1500, 900, 9)
    host.answer = (6000000, 5000000)
    host.failed = {
        "system": units("dump@1.service", "dump@2.service", "a", "b", "c", "d", "e"),  # gw-allow-private: systemd units
        "user": units("mine.service"),
    }
    return files, host


class ReportCase(unittest.TestCase):
    def on(self, files, host, check):
        each_adapter(self, files, lambda platform: check(examine(platform, clock=lambda: NOW)), host=host)


class DocumentTest(ReportCase):
    def setUp(self):
        path = resources.files("gvsh") / "schemas" / f"{KIND.replace('/', '.')}.schema.json"
        self.schema = json.loads(path.read_text(encoding="utf-8"))

    def test_follows_its_schema(self):
        machines = {
            "deck": (steam_deck(), deck_host()),
            "pc": (linux_pc(), pc_host()),
            "bad day": bad_day(),
            "nothing": ({}, SimulatedHost(quota=failure(errno.EPERM))),
        }
        for name, (files, host) in machines.items():
            def check(report):
                text = json.dumps(document(report), allow_nan=False)
                self.assertEqual(list(problems(json.loads(text), self.schema, self.schema)), [])

            with self.subTest(machine=name):
                self.on(files, host, check)

    def test_the_schema_names_its_kind(self):
        self.assertEqual(self.schema["$id"], KIND)

    def test_the_schema_rejects(self):
        def check(report):
            for change in ({"kind": "gvsh.report/1"}, {"extra": 1}, {"at": "yesterday"}, {"unjudged": [-1]}):
                self.assertNotEqual(list(problems({**document(report), **change}, self.schema, self.schema)), [])

        self.on(linux_pc(), pc_host(), check)

    def test_findings_point_to_their_readings(self):
        def check(report):
            result = document(report)
            finding = next(f for f in result["findings"] if f["rule"] == "swap")
            proof = [result["readings"][position] for position in finding["readings"]]
            self.assertEqual([(r["probe"], r["quantity"], r["value"]) for r in proof], [
                ("swap", "total", 1000 * 1024), ("swap", "free", 100 * 1024)])
            self.assertEqual((finding["value"], finding["threshold"], finding["unit"]), (90.0, 80, "percent"))
            self.assertEqual(finding["available"], 100 * 1024)
            unjudged = [result["readings"][position] for position in result["unjudged"]]
            self.assertEqual([(r["probe"], r["subject"], r["quantity"], r["value"]) for r in unjudged], [
                ("disk", "/", "access", "read-only"), ("temperature", "amdgpu edge", "current", 50.0)])

        self.on(*bad_day(), check)

    def test_bytes_that_are_not_text(self):
        def check(report):
            subjects = {finding["subject"] for finding in document(report)["findings"]}
            self.assertIn("/run/media/user/\\xff\n\x1b[31m", subjects)
            # A lone surrogate cannot be encoded: strict readers reject it.
            json.dumps(document(report), ensure_ascii=False).encode("utf-8")

        self.on(*bad_day(), check)


class TextTest(ReportCase):
    def test_every_rule_has_its_text(self):
        def check(report):
            self.assertEqual({finding.rule for finding in report.findings}, {rule.id for rule in load_rules()})
            for language in SUPPORTED:
                text = render(report, Texts(language))
                self.assertEqual(len(text.split("\n\n")[0].splitlines()), len(report.findings))

        self.on(*bad_day(), check)

    def test_no_text_without_a_rule(self):
        rules = {rule.id for rule in load_rules()}
        for key in load_catalog("en"):
            if key.startswith("finding."):
                self.assertIn(key.split(".")[1], rules)

    def test_spanish(self):
        def check(report):
            lines = render(report, Texts("es")).splitlines()
            self.assertEqual(lines[0], (
                "CRÍTICO: en los archivos temporales (/tmp) está gastado el 99,0 % de los inodos. "
                "Si se acaban, no caben más archivos aunque quede sitio."))
            self.assertIn("CRÍTICO: el disco /run/media/user/\\xff\\n\\x1b[31m está al 99,0 % y quedan 41,0 kB.", lines)
            self.assertIn("CRÍTICO: nvme Composite está a 84,8 °C y su límite es 84,8 °C.", lines)
            self.assertIn("NOTA: la batería BAT1 conserva el 70,0 % de su capacidad de fábrica.", lines)
            self.assertIn((
                "AVISO: unidades de systemd fallidas en el sistema: 7. "
                "Son dump@ (2), a (1), b (1), c (1), d (1), y 1 más."), lines)
            self.assertEqual(lines[-2:], [
                "Sin límite conocido, no se sabe si están bien: amdgpu edge (50,0 °C)",
                "En solo lectura, no se juzga si están llenos: /",
            ])

        self.on(*bad_day(), check)

    def test_nothing_to_report(self):
        def check(report):
            self.assertEqual(render(report, Texts("en")).splitlines(), [
                "Nothing to report.",
                "",
                "Without a known limit, so it cannot be told if they are fine: nct6775 temp1 (33.0 °C)",
                "Does not apply to this machine: swap, battery",
            ])

        self.on(linux_pc(), pc_host(), check)

    def says(self, files, host, language, expected):
        self.on(files, host, lambda report: self.assertEqual(
            render(report, Texts(language)).splitlines(), expected))

    def test_a_disk_written_somewhere_is_judged(self):
        files = linux_pc()
        files["proc/self/mountinfo"] = (
            "20 1 8:2 / / ro - ext4 /dev/sda2 rw\n21 20 8:2 /home /home rw - ext4 /dev/sda2 rw\n")
        host = pc_host()
        host.spaces["/"] = (1000, 1, 1, 0, 0)
        host.read_only = ("/",)
        self.says(files, host, "es", [
            "CRÍTICO: el disco / está al 99,9 % y quedan 4,1 kB.",
            "",
            "Sin límite conocido, no se sabe si están bien: nct6775 temp1 (33,0 °C)",
            "No aplica a esta máquina: intercambio, batería",
        ])

    def test_each_reason_has_its_line(self):
        files = steam_deck()
        files["proc/meminfo"] = meminfo(0, 0, 0, 0)
        del files["sys/class/power_supply/BAT1/charge_full_design"]
        host = deck_host()
        host.read_only = ("/", "/tmp")
        host.answer = None
        cases = {
            "es": [
                "AVISO: unidades de systemd fallidas en el sistema: 1. Son example.service (1).",
                "",
                "Sin límite conocido, no se sabe si están bien: amdgpu edge (50,0 °C)",
                "En solo lectura, no se juzga si están llenos: /tmp, /",
                "Sin espacio que medir, no se sabe si están bien: memoria",
                "Sin capacidad de fábrica conocida, no se sabe si están bien: BAT1",
                "No aplica a esta máquina: intercambio",
            ],
            "en": [
                "WARNING: failed systemd units in the system: 1. They are example.service (1).",
                "",
                "Without a known limit, so it cannot be told if they are fine: amdgpu edge (50.0 °C)",
                "Read-only, so whether they are full is not judged: /tmp, /",
                "No room to measure, so it cannot be told if they are fine: memory",
                "Without a known factory capacity, so it cannot be told if they are fine: BAT1",
                "Does not apply to this machine: swap",
            ],
        }
        for language, expected in cases.items():
            with self.subTest(language=language):
                self.says(files, host, language, expected)

    def test_a_quota_over_a_statvfs_of_zeros(self):
        host = pc_host()
        host.spaces["/tmp"] = (0, 0, 0, 0, 0)
        host.answer = (1_000_000_000, 850_000_000)

        def check(report):
            self.assertEqual(render(report, Texts("es")).splitlines()[0], (
                "AVISO: los archivos temporales (/tmp) están al 85,0 % y quedan 150,0 MB. "
                "Si se llenan, fallan compilaciones, subidas y tests."))
            (finding,) = document(report)["findings"]
            proof = [document(report)["readings"][position]["quantity"] for position in finding["readings"]]
            self.assertEqual(proof, ["quota-limit", "quota-used"])

        self.on(linux_pc(), host, check)

    def test_more_counts_units(self):
        host = pc_host()
        names = [f"{t}@{n}.service" for t in "abcdef" for n in "12"]  # gw-allow-private: systemd units
        host.failed["system"] = units(*names)

        def check(report):
            self.assertEqual(render(report, Texts("es")).splitlines()[0], (
                "AVISO: unidades de systemd fallidas en el sistema: 12. "
                "Son a@ (2), b@ (2), c@ (2), d@ (2), e@ (2), y 2 más."))

        self.on(linux_pc(), host, check)

    def test_what_could_not_be_read_is_said(self):
        def check(report):
            lines = render(report, Texts("en")).splitlines()
            self.assertEqual(lines[:3], ["Nothing to report in what could be read.", "", "Could not be read:"])
            self.assertIn("  memory: /proc/meminfo (does not exist)", lines)
            self.assertIn("  temporary files: /tmp (permission denied)", lines)

        self.on({}, SimulatedHost(quota=failure(errno.EPERM)), check)


class ReadOnlyTest(unittest.TestCase):
    def test_examining_changes_nothing(self):
        """Invariant 1: the tree is the same after, and only commands that list were run."""
        host = deck_host()

        def check(platform):
            root = platform._root
            before = {path: path.lstat() for path in root.rglob("*")}
            examine(platform)
            self.assertEqual({p: s.st_mtime_ns for p, s in before.items()},
                             {p: p.lstat().st_mtime_ns for p in root.rglob("*")})
            for asked in host.asked:
                self.assertTrue(asked.startswith("/") or "list-units" in asked, asked)

        each_adapter(self, steam_deck(), check, host=host)


if __name__ == "__main__":
    unittest.main()
