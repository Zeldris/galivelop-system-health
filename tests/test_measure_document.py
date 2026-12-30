"""`gvsh.measure/0`, over made-up runs."""

import json
import unittest
from datetime import datetime, timezone
from importlib import resources
from pathlib import Path

from gvsh.platforms import Reason
from gvsh.workloads import (
    Attempt,
    Heat,
    NotMeasured,
    Obstacle,
    Problem,
    Refusal,
    Refused,
    Room,
    Stored,
    Unread,
    document,
    load_catalog,
)
from tests.schemas import problems
from tests.test_workloads import THRESHOLDS, run

AT = datetime(2000, 1, 2, tzinfo=timezone.utc)
REPOS = load_catalog().repos
ADE = next(repo for repo in REPOS if repo.name == "galivelop-ade")
SCHEMA = json.loads((resources.files("gvsh") / "schemas" / "gvsh.measure.0.schema.json").read_text(encoding="utf-8"))


def made(**given):
    return run(**{"repo": "galivelop-ade", **given})


class DocumentTest(unittest.TestCase):
    def build(self, *runs, unreadable=(), repos=REPOS, **given):
        found = document(AT, repos, Stored(tuple(runs), tuple(unreadable)), THRESHOLDS, **given)
        found = json.loads(json.dumps(found, allow_nan=False))
        self.assertEqual(list(problems(found, SCHEMA, SCHEMA)), [])
        for repo in found["repos"]:
            for entry in repo["runs"]:
                # The helper does not look inside what has any key.
                for key, definition in (("disks", "room"), ("temperatures", "heat")):
                    for value in entry[key].values():
                        self.assertEqual(list(problems(value, SCHEMA["$defs"][definition], SCHEMA)), [])
        return found

    def runs(self, found, name="galivelop-ade"):
        return next(repo["runs"] for repo in found["repos"] if repo["repo"] == name)

    def test_empty_history(self):
        found = self.build()
        self.assertEqual((found["kind"], found["unreadable"], found["attempt"]), ("gvsh.measure/0", [], None))
        self.assertEqual([repo["repo"] for repo in found["repos"]], [repo.name for repo in REPOS])
        self.assertTrue(all(repo["runs"] == [] for repo in found["repos"]))
        none = {repo["repo"]: repo["none"] for repo in found["repos"]}
        self.assertEqual((none["galivelop-ade"], none["galivelop-watch"]), (None, "tests-only"))

    def test_each_run(self):
        full = Room(1000, 10, 10)
        entry = self.runs(self.build(made(exit_code=127, tmp=full, memory_total=None)))[0]
        self.assertEqual((entry["valid"], entry["baseline"], entry["exit_code"]), (False, False, 127))
        self.assertEqual(entry["brakes"][0]["bottleneck"], "tool")
        self.assertIn({"bottleneck": "memory", "figure": "free", "subject": None}, entry["unjudged"])
        self.assertEqual([brake["bottleneck"] for brake in entry["full_before"]], ["tmp"])

    def test_runs_of_a_repo_no_longer_in_the_catalogue(self):
        found = self.build(made(repo="z"), made(repo="gone\udcff"), made(repo="z"), made())
        self.assertEqual(sum(len(repo["runs"]) for repo in found["repos"]), 1)
        self.assertEqual(found["unlisted"], ["gone\\xff", "z"])
        self.assertEqual(self.build(made())["unlisted"], [])
        self.assertEqual(self.build(made(repo="z"), repos=[ADE], runs=[made()])["unlisted"], [])

    def test_one_baseline_for_each_set_of_values(self):
        runs = [
            made(exit_code=1, values={"a": "1"}),
            made(start="2", values={"a": "1"}),
            made(start="3", values={"a": "2"}),
            made(start="4", values={"a": "1"}),
        ]
        self.assertEqual([entry["baseline"] for entry in self.runs(self.build(*runs))], [False, True, True, False])

    def test_one_repo_with_the_run_just_made(self):
        first, last = made(start="1"), made(start="2")
        attempt = Attempt(Path("/x/a.log"), Path("/x/out"), True)
        found = self.build(first, last, repos=[ADE], runs=[last], attempt=attempt)
        self.assertEqual([repo["repo"] for repo in found["repos"]], ["galivelop-ade"])
        self.assertEqual([(entry["start"], entry["baseline"]) for entry in self.runs(found)], [("2", False)])
        self.assertEqual(found["attempt"], {"log": "/x/a.log", "left": "/x/out", "saved": True, "not_measured": None})

    def test_a_run_that_was_not_saved_is_not_the_baseline(self):
        found = self.build(repos=[ADE], runs=[made()], attempt=Attempt())
        self.assertFalse(self.runs(found)[0]["baseline"])

    def test_not_measured(self):
        refused = Attempt(not_measured=NotMeasured(Obstacle.BEFORE, "cmd \udcff: exit 1"))
        found = self.build(repos=[ADE], runs=[], attempt=refused)
        self.assertEqual(found["attempt"]["not_measured"], {"reason": "before", "detail": "cmd \\xff: exit 1"})
        self.assertEqual(
            SCHEMA["properties"]["attempt"]["properties"]["not_measured"]["properties"]["reason"]["enum"],
            [code.value for codes in (Obstacle, Problem, Refusal) for code in codes],
        )

    def test_no_folder_or_no_yes(self):
        for reason, detail in ((Problem.SEVERAL, "/a\udcff, /b"), (Refusal.DECLINED, None)):
            with self.subTest(reason=reason.value):
                found = self.build(repos=[ADE], runs=[], attempt=Attempt(not_measured=Refused(reason, detail)))
                shown = detail and "/a\\xff, /b"
                self.assertEqual(found["attempt"]["not_measured"], {"reason": reason.value, "detail": shown})

    def test_unreadable_lines(self):
        self.assertEqual(self.build(unreadable=(2, 5))["unreadable"], [2, 5])

    def test_names_that_are_not_utf8(self):
        odd = "a\udcff\ud800"
        entry = self.runs(
            self.build(
                made(
                    start=odd,
                    disks={odd: Room(1000, 500, 10)},
                    gpus={odd: 90},
                    temperatures={odd: Heat(99, 100)},
                    stalled={odd: 1},
                    unread=(Unread(odd, Reason.DENIED),),
                    values={odd: odd},
                )
            )
        )[0]
        shown = "a\\xff\ufffd"
        self.assertEqual(entry["values"], {shown: shown})
        self.assertEqual(entry["unread"], [{"source": shown, "reason": "denied"}])
        self.assertEqual([entry["start"], *entry["disks"], *entry["gpus"]], [shown] * 3)
        self.assertIn(shown, [brake["subject"] for brake in entry["brakes"]])
        json.dumps(entry, ensure_ascii=False).encode("utf-8")


if __name__ == "__main__":
    unittest.main()
