"""The text of `gvsh measure`, over made-up runs."""

import unittest

from gvsh.measure_page import render, render_run
from gvsh.platforms import Reason
from gvsh.texts import SUPPORTED, Texts
from gvsh.workloads import (
    Bottleneck,
    Caution,
    Figure,
    Heat,
    NoWorkload,
    Obstacle,
    Problem,
    Refusal,
    Room,
    Stored,
    Unread,
    load_catalog,
)
from tests.test_workloads import THRESHOLDS, run

REPOS = load_catalog().repos


def made(**given):
    return run(**{"repo": "galivelop-ade", **given})


def page(*runs, unreadable=(), language="en", home="/home/user"):
    return render(Stored(tuple(runs), tuple(unreadable)), REPOS, THRESHOLDS, Texts(language), home)


def one(language="en", **given):
    return render_run(made(**given), THRESHOLDS, Texts(language), "/home/user")


class PageTest(unittest.TestCase):
    def test_empty_history(self):
        shown = page()
        self.assertTrue(shown.startswith("With a heavy task and not measured: galivelop-ade, "), shown)
        self.assertIn("Without a heavy task:\n  galivelop-artifacts: it only has tests", shown)
        self.assertIn("  galivelop-beta-tester: it is not built yet", shown)
        self.assertNotIn("could not be read", shown)

    def test_baseline_and_latest(self):
        shown = page(
            made(start="2000-01-01T10:00:00+00:00"),
            made(start="2000-01-02T10:00:00+00:00"),
            made(start="2000-01-03T10:00:00+00:00"),
        )
        self.assertEqual(
            shown.split("\n\n")[0],
            "galivelop-ade:\n"
            "  Baseline: 2000-01-01 10:00 UTC, 1 min 40 sec, ended well\n"
            "    No bottleneck was found.\n"
            "  Latest: 2000-01-03 10:00 UTC, 1 min 40 sec, ended well\n"
            "    No bottleneck was found.",
        )
        self.assertNotIn("Latest", page(made()))
        self.assertNotIn("galivelop-ade, ", shown)

    def test_several_values_of_one_repo(self):
        shown = page(made(values={"config": "/home/user/a.json"}), made(values={"config": "b"}, exit_code=1))
        self.assertIn("  Baseline (config=~/a.json): ", shown)
        self.assertIn("  Latest (config=b): ", shown)
        self.assertEqual(shown.count("Baseline ("), 1)

    def test_runs_of_a_repo_no_longer_in_the_catalogue(self):
        shown = page(made(repo="gone"), made(repo="a\x1b"), made(repo="gone"))
        self.assertEqual(shown, f"{page()}\n\nMeasured but no longer in the catalogue: a\\x1b, gone")
        self.assertNotIn("catalogue", page(made()))

    def test_why_it_is_not_a_baseline(self):
        cases = [
            (dict(exit_code=2), "failed with code 2", "Not valid as a baseline: it failed"),
            (dict(exit_code=-9, timed_out=True), "stopped by the time limit", "it was stopped by the time limit"),
            (dict(alone=False), "ended well", "Not valid as a baseline: it was not alone"),
            (dict(alone=None), "ended well", "it is unknown whether it was alone"),
            (dict(exit_code=1, alone=False), "failed with code 1", "it failed, it was not alone"),
        ]
        for given, outcome, why in cases:
            with self.subTest(given=given):
                shown = one(**given)
                self.assertIn(outcome, shown)
                self.assertIn(why, shown)
        self.assertNotIn("baseline", one())

    def test_brakes(self):
        shown = one(memory_least=10, disks={"/home/user/d": Room(1000, 500, 20)})
        self.assertIn("  Bottleneck: memory: 1.0% was left free, under 5%\n", shown)
        self.assertIn("  Also: disk ~/d: 2.0% was left free, under 5%", shown)

    def test_exit_127(self):
        self.assertIn("Bottleneck: missing program: the command ended with code 127", one(exit_code=127))

    def test_no_temperatures_is_not_fine(self):
        shown = one(temperatures={})
        self.assertIn("No bottleneck was found in what could be looked at.", shown)
        self.assertIn("Not judged: temperature (margin to its limit)", shown)

    def test_failed_readings(self):
        shown = one(unread=(Unread("/proc/meminfo", Reason.DENIED),))
        self.assertIn("the figures may look better than they were): /proc/meminfo (permission denied)", shown)
        self.assertNotIn("No bottleneck was found.", shown)

    def test_full_before_only_when_it_failed(self):
        full = Room(1000, 10, 10)
        for given in (dict(exit_code=1), dict(timed_out=True)):
            with self.subTest(given=given):
                self.assertIn("Already nearly full before: temporary files (/tmp): 1.0%", one(tmp=full, **given))
        self.assertNotIn("Already nearly full", one(tmp=full))
        self.assertNotIn("Already nearly full", one(exit_code=1))

    def test_full_before_tells_what_was_free_at_the_start(self):
        disks = {"/a": Room(1000, 500, 1), "/b": Room(1000, 20, 19)}
        shown = one(exit_code=1, disks=disks)
        self.assertIn("Already nearly full before: disk /b: 2.0% was free, under 5%", shown)
        self.assertIn(
            "Ya estaban casi llenos antes: disco /b: había libre un 2,0 %, menos del 5 %",
            one("es", exit_code=1, disks=disks),
        )

    def test_leftovers_of_before(self):
        for language, text in (("en", "It may have used leftovers from before."), ("es", "restos de antes")):
            with self.subTest(language=language):
                self.assertIn(text, one(language, fresh=False))
                self.assertNotIn(text, one(language))

    def test_rounding_does_not_reach_the_threshold(self):
        self.assertIn("4.96% was left free, under 5%", one(memory_least=496, memory_total=10000))
        self.assertIn("4.999% was left free", one(memory_least=4999, memory_total=100000))
        self.assertIn("4.96 °C from its limit (margin: 5 °C)", one(temperatures={"cpu": Heat(95.04, 100)}))
        self.assertIn(
            "9.96% was free, under 10%",
            render_run(
                made(exit_code=1, tmp=Room(10000, 996, 996)),
                THRESHOLDS._replace(room_free_percent=10),
                Texts("en"),
            ),
        )

    def test_a_sensor_over_its_limit(self):
        hot = {"cpu": Heat(104.5, 100)}
        self.assertIn("temperature cpu: it went 4.5 °C over its limit", one(temperatures=hot))
        self.assertIn("temperatura cpu: pasó su límite en 4,5 °C", one("es", temperatures=hot))
        self.assertIn("went 0.02 °C over", one(temperatures={"cpu": Heat(100.02, 100)}))

    def test_unreadable_lines(self):
        shown = page(unreadable=(2, 5))
        self.assertIn("With a heavy task and no measure that can be read: galivelop-ade", shown)
        self.assertTrue(shown.endswith("Lines of the history that could not be read: 2, 5"), shown)

    def test_names_that_drive_a_terminal_or_are_not_utf8(self):
        odd = "a\x1b[31m\nb\udcff"
        shown = one(
            start=odd,
            exit_code=1,
            values={odd: odd},
            disks={odd: Room(1000, 10, 10)},
            unread=(Unread(odd, Reason.FAILED),),
        )
        self.assertNotIn("\x1b", shown)
        self.assertNotIn("\nb", shown)
        self.assertEqual(shown.count("a\\x1b[31m\\nb\\xff"), 5, shown)
        shown.encode("utf-8")

    def test_long_runs_and_spanish(self):
        shown = one("es", seconds=3720)
        self.assertIn("Medida: 2000-01-01 00:00 UTC, 1 h 2 min, acabó bien", shown)
        self.assertIn(", 7 s, ", one("es", seconds=7.4))

    def test_every_code_has_its_text(self):
        for language in SUPPORTED:
            texts = Texts(language)
            for key, codes in (
                ("obstacle", Obstacle),
                ("problem", Problem),
                ("refusal", Refusal),
                ("none", NoWorkload),
                ("bottleneck", Bottleneck),
                ("lacks", Figure),
                ("warning", Caution),
            ):
                for code in codes:
                    with self.subTest(language=language, key=key, code=code.value):
                        self.assertTrue(texts(f"measure.{key}.{code.value}", folders="", repo="", other=""))
            for figure in Figure:
                self.assertIn("7", texts(f"measure.figure.{figure.value}", value="7", threshold="9"))
            for key in ("over", "free_before"):
                self.assertIn("7", texts(f"measure.figure.{key}", value="7", threshold="9"))


if __name__ == "__main__":
    unittest.main()
