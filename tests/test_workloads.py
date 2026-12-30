"""The catalog of heavy tasks and the judgement of what limits a run, over made-up figures."""

import json
import re
import unittest
from importlib import resources

from gvsh.needs import load_catalog as load_needs
from gvsh.platforms import Reason
from gvsh.workloads import (
    Bottleneck,
    Brake,
    Caution,
    Config,
    Figure,
    Heat,
    NoWorkload,
    Room,
    Run,
    Thresholds,
    Unjudged,
    Unread,
    Workload,
    baseline,
    from_data,
    full_before,
    judge,
    load_catalog,
    load_thresholds,
    parse_catalog,
    parse_thresholds,
    to_data,
)

THRESHOLDS = Thresholds(5, 5, 5, 10, 20, 25, 80)


def run(**given):
    """A run of 100 s with every figure read and none that stands out."""
    figures = dict(
        repo="a",
        start="2000-01-01T00:00:00+00:00",
        seconds=100.0,
        exit_code=0,
        timed_out=False,
        alone=True,
        fresh=True,
        memory_total=1000,
        memory_least=500,
        disks={"/home": Room(1000, 500, 500)},
        tmp=Room(1000, 500, 500),
        stalled={"memory": 0, "io": 0, "cpu": 0},
        gpus={"card0": 0},
        temperatures={"cpu": Heat(50, 100)},
    )
    figures.update(given)
    return Run(**figures)


def stalled(**percents):
    """Of a run of 100 s: a percent is a second, a million microseconds."""
    return {name: int(percents.get(name, 0) * 1_000_000) for name in ("memory", "io", "cpu")}


def brakes(**given):
    return [(b.bottleneck, b.figure, b.value) for b in judge(run(**given), THRESHOLDS).brakes]


def unjudged(**given):
    return list(judge(run(**given), THRESHOLDS).unjudged)


class FullBeforeTest(unittest.TestCase):
    def found(self, **given):
        return [(b.bottleneck, b.subject, b.value) for b in full_before(run(**given), THRESHOLDS)]

    def test_short_of_room_without_going_down(self):
        full = Room(1000, 10, 10)
        given = dict(disks={"/home": full, "/var": Room(1000, 30, 40)}, tmp=full)
        self.assertEqual(
            self.found(**given),
            [(Bottleneck.TMP, None, 1), (Bottleneck.DISK, "/home", 1), (Bottleneck.DISK, "/var", 3)],
        )
        self.assertEqual(brakes(**given), [])

    def test_what_the_run_filled_is_a_brake_and_not_this(self):
        filled = Room(1000, 500, 10)
        self.assertEqual(self.found(disks={"/home": filled}, tmp=filled), [])

    def test_full_at_the_start_and_then_down(self):
        disks = {"/home": Room(1000, 10, 6), "/var": Room(1000, 500, 1), "/mnt": Room(1000, 20, 19)}
        self.assertEqual(
            self.found(disks=disks, tmp=Room(1000, 500, 10)),
            [(Bottleneck.DISK, "/home", 1), (Bottleneck.DISK, "/mnt", 2)],
        )

    def test_what_is_not_known(self):
        for room in (Room(1000, None, 10), Room(0, 0, 0), Room(1000, 500, 500)):
            with self.subTest(room=room):
                self.assertEqual(self.found(disks={"/home": room}, tmp=room), [])
        self.assertEqual(self.found(disks={}, tmp=None), [])


def entry(**workload):
    """A catalog of one repo, with a sound workload changed by `workload`; None removes a key."""
    sound = {"command": ["make", "{out}"], "turn": ["cpu"], "source": "Makefile"}
    sound.update(workload)
    sound = {key: value for key, value in sound.items() if value is not None}
    return {"repos": [{"repo": "a", "read": "2000-01-01", "workload": sound}]}


def config(**given):
    sound = {"base": "c.json", "set": {"a": "{out}", "b": None}, "variable": "V"}
    sound.update(given)
    return {key: value for key, value in sound.items() if value != ()}


def cargo(script, package, source):
    command = ("bash", script, "build", "--release", "--locked", "-p", package, "--target-dir", "{out}")
    return Workload(command, turn=("cpu",), fresh=True, source=source)


WORKLOADS = {
    "galivelop-ade": cargo("tools/cargo.sh", "gvade", "docs/build.md"),
    "galivelop-anime-generator": Workload(
        ("bin/gvag", "previo", "prueba/cubo"),
        own_turn=("gpu", "cpu"),
        values=("config",),
        fresh=True,
        config=Config("{config}", {"salida": "{out}/salida", "montaje": None}, "GVAG_CONFIG"),
        source="README.md",
    ),
    "galivelop-developer": Workload(
        ("gvc", "bench", "speed", "--engine", "ollama", "--model", "{model}", "--reps", "1", "--size", "2k", "--yes"),
        turn=("gpu",),
        values=("model",),
    ),
    "galivelop-image-generator": Workload(
        ("python3", "-m", "gvig", "work"),
        before=(("python3", "-m", "gvig", "order", "submit", "{project}", "{order}", "--draft"),),
        environment={"GVIG_AUTOSTART": "0"},
        own_turn=("gpu", "cpu"),
        values=("project", "order"),
        warnings=(Caution.DRAINS_QUEUE,),
        source="gvig/cli.py",
    ),
    "galivelop-marketplace": cargo("desktop/cargo.sh", "gvmk", "desktop/README.md"),
    "galivelop-music-generator": Workload(
        ("python3", "prototipo/tomas.py", "encargos/P-ghffwg-muestra-A.json", "{out}/toma", "1"),
        own_turn=("gpu",),
        fresh=True,
        changes=("~/.local/share/galivelop-audio/trabajo/",),
        source="prototipo/tomas.py",
    ),
    "galivelop-shared-dealer": cargo("tools/cargo.sh", "gvsd-app", ".github/workflows/app-binary.yml"),
    "galivelop-terminal": cargo("installer/cargo.sh", "gvterm", ".github/workflows/paquetes.yml"),
    "galivelop-video-generator": Workload(
        ("node", ".claude/skills/gw-media-video/scripts/video.mjs", "render", "{piece}"),
        turn=("cpu",),
        values=("piece",),
        changes=("{piece}/video/renders.jsonl", "{piece}/media/poster.jpg"),
        source=".claude/skills/gw-media-video/SKILL.md",
    ),
    "galivelop-voice-generator": Workload(
        ("python3", "-m", "gvoice", "bench", "--steps", "design", "--devices", "Vulkan0", "--out", "{out}/bench"),
        own_turn=("gpu",),
        fresh=True,
        source="README.md",
    ),
    "Galivelop-workflow": Workload(("bash", "tests/check.sh"), turn=("cpu",), source="AGENTS.md"),
    "galivelop-worlds": Workload(("python3", "-m", "tools.rag_eval"), own_turn=("gpu",), source="tools/rag_eval.py"),
}


class CatalogTest(unittest.TestCase):
    def test_the_repos_are_those_of_the_needs(self):
        self.assertEqual(
            [repo.name for repo in load_catalog().repos], [repo.name for repo in load_needs().repos]
        )

    def test_each_has_a_workload_or_a_reason(self):
        repos = {repo.name: repo for repo in load_catalog().repos}
        for repo in repos.values():
            self.assertNotEqual(repo.workload is None, repo.none is None, repo.name)
        none = {name: repo.none for name, repo in repos.items() if repo.none}
        planned = {name for name, why in none.items() if why is NoWorkload.PLANNED}
        self.assertEqual(planned, {"galivelop-beta-tester", "galivelop-model-creator"})
        self.assertEqual(
            set(none) - planned,
            {
                f"galivelop-{name}"
                for name in ("artifacts", "forge", "models", "runtime", "watch", "system-health")
            },
        )

    def test_the_workload_of_each_repo(self):
        found = {repo.name: repo.workload for repo in load_catalog().repos if repo.workload}
        self.assertEqual(set(found), set(WORKLOADS))
        for name, workload in WORKLOADS.items():
            with self.subTest(name=name):
                self.assertEqual(found[name], workload)

    def test_a_sound_entry_is_accepted(self):
        parse_catalog(entry(values=["x"], changes=["~/a/{x}", "b"], before=[["c"]], fresh=True))
        parse_catalog(entry(command=["make"], values=["x"], config=config(base="{x}"), fresh=True))
        parse_catalog(entry(warnings=["drains-queue"]))
        (repo,) = parse_catalog(entry()).repos
        self.assertEqual((repo.workload.source, repo.workload.warnings, repo.workload.config), ("Makefile", (), None))

    def test_malformed_entries_are_rejected_with_their_reason(self):
        cases = [
            (None, "catalog: not an object"),
            ({}, "catalog: repos is missing"),
            ({"repos": {}}, "repos: not a list"),
            ({"repos": [1]}, "repo: not an object"),
            ({"repos": [{"repo": "a"}]}, "repo: read is missing"),
            ({"repos": [{"repo": "", "read": "2000-01-01"}]}, "repo: not a non-empty text"),
            ({"repos": [{"repo": "a", "read": "yesterday", "none": "planned"}]}, "a: read: not a date"),
            ({"repos": [{"repo": "a", "read": "2000-01-01"}]}, "exactly one of workload and none"),
            ({"repos": [{**entry()["repos"][0], "none": "planned"}]}, "exactly one of workload and none"),
            ({"repos": [{"repo": "a", "read": "2000-01-01", "none": "few"}]}, "unknown reason few"),
            ({"repos": entry()["repos"] * 2}, "a: repeated repo"),
            (entry(command=None), "command is missing"),
            (entry(extra=1), "unknown key extra"),
            (entry(command="make {out}"), "command: not a list"),
            (entry(command=[]), "command: empty command"),
            (entry(command=[""]), "command: not a non-empty text"),
            (entry(before={}), "before: not a list"),
            (entry(before=[[]]), "before: empty command"),
            (entry(environment=[]), "environment: not an object"),
            (entry(environment={"A": 1}), "environment: not a non-empty text"),
            (entry(turn=None), "exactly one of turn and own_turn"),
            (entry(own_turn=["gpu"]), "exactly one of turn and own_turn"),
            (entry(turn=["disk"]), "unknown turn"),
            (entry(turn=["cpu", "cpu"]), "repeated turn"),
            (entry(values=["X"]), "bad name X"),
            (entry(values=["out"]), "bad name out"),
            (entry(command=["{x}"], values=["x", "x"]), "repeated name"),
            (entry(command=["{x}"]), "{x} is not in values"),
            (entry(environment={"A": "{x}"}), "{x} is not in values"),
            (entry(before=[["{x}"]]), "{x} is not in values"),
            (entry(values=["x"]), "value x is not used"),
            (entry(command=["{X}"]), "stray brace"),
            (entry(command=["a}"]), "stray brace"),
            (entry(changes=["/etc/a"]), "not of the repo nor under ~"),
            (entry(changes=["a/../../b"]), "not of the repo nor under ~"),
            (entry(changes=["~other/a"]), "not of the repo nor under ~"),
            (entry(fresh="yes"), "fresh: not true or false"),
            (entry(command=["make"], fresh=True), "fresh without {out}"),
            (entry(config=[]), "config: not an object"),
            (entry(config=config(base=())), "config: base is missing"),
            (entry(config=config(set=())), "config: set is missing"),
            (entry(config=config(variable=())), "config: variable is missing"),
            (entry(config=config(extra=1)), "config: unknown key extra"),
            (entry(config=config(base=None)), "config: base: not a non-empty text"),
            (entry(config=config(set=[])), "config: set: not a non-empty object"),
            (entry(config=config(set={})), "config: set: not a non-empty object"),
            (entry(config=config(set={"a": 1})), "config: set: not a non-empty text"),
            (entry(config=config(variable=1)), "config: variable: not a non-empty text"),
            (entry(config=config(), environment={"V": "1"}), "variable V is already in environment"),
            (entry(config=config(base="{x}")), "{x} is not in values"),
            (entry(config=config(set={"a": "{x}"})), "{x} is not in values"),
            (entry(warnings="drains-queue"), "warnings: not a list"),
            (entry(warnings=["loud"]), "unknown warning loud"),
            (entry(warnings=["drains-queue"] * 2), "repeated warning"),
            (entry(source=None), "source is missing"),
            (entry(source=""), "source: not a non-empty text"),
            (entry(source="/a"), "source: not of the repo"),
            (entry(source="~/a"), "source: not of the repo"),
            (entry(source="~other/a"), "source: not of the repo"),
            (entry(source="~other"), "source: not of the repo"),
            (entry(source="a/../../b"), "source: not of the repo"),
        ]
        for data, reason in cases:
            with self.subTest(reason=reason, data=data):
                with self.assertRaisesRegex(ValueError, re.escape(reason)):
                    parse_catalog(data)


class BaselineTest(unittest.TestCase):
    def test_what_makes_a_run_valid(self):
        self.assertTrue(run().valid)
        for given in ({"exit_code": 1}, {"exit_code": -9}, {"timed_out": True}, {"alone": False}, {"alone": None}):
            with self.subTest(**given):
                self.assertFalse(run(**given).valid)

    def test_the_first_valid_one(self):
        first, second = run(seconds=1), run(seconds=2)
        self.assertIs(baseline([run(exit_code=1), first, second], "a", {}), first)
        self.assertIsNone(baseline([run(alone=None)], "a", {}))
        self.assertIsNone(baseline([], "a", {}))

    def test_that_of_the_repo_with_the_same_values(self):
        other = run(repo="b", values={"model": "x"})
        small, big = run(values={"model": "x"}), run(values={"model": "y"})
        runs = [other, run(), small, big]
        self.assertIs(baseline(runs, "a", {"model": "y"}), big)
        self.assertIs(baseline(runs, "a", {"model": "x"}), small)
        self.assertIs(baseline(runs, "b", {"model": "x"}), other)
        self.assertIsNone(baseline(runs, "a", {"model": "z"}))
        self.assertIsNone(baseline(runs, "b", {}))


FULL = dict(
    swap_total=100,
    swap_start=1,
    swap_peak=2,
    disks={"/home": Room(1000, 600, 500), "/var": Room(10, 9, 8)},
    gpus={"card0": 12.5},
    temperatures={"cpu": Heat(50.5, 100), "gpu": Heat(40)},
    unread=(Unread("/proc/x", Reason.DENIED),),
    values={"model": "example"},
)


class RecordTest(unittest.TestCase):
    def assertBack(self, given):
        self.assertEqual(from_data(json.loads(json.dumps(to_data(given), allow_nan=False))), given)

    def test_there_and_back(self):
        least = Run("a", "2000-01-01T00:00:00+00:00", 1.0, -9, True, None, False)
        full = run(**FULL)
        for name in Run._field_defaults:
            self.assertNotEqual(getattr(full, name), Run._field_defaults[name], name)
        self.assertBack(least)
        self.assertBack(full)
        self.assertIs(from_data(to_data(full)).unread[0].reason, Reason.DENIED)

    def test_rooms_heats_and_unread_are_objects(self):
        data = to_data(run(**FULL))
        self.assertEqual(data["tmp"], {"total": 1000, "start_free": 500, "least_free": 500})
        self.assertEqual(data["temperatures"]["gpu"], {"highest": 40, "limit": None})
        self.assertEqual(data["unread"], [{"source": "/proc/x", "reason": "denied"}])

    def test_a_field_with_a_default_may_be_missing(self):
        full = run(**FULL)
        for name, default in Run._field_defaults.items():
            with self.subTest(name=name):
                data = to_data(full)
                del data[name]
                self.assertEqual(from_data(data), full._replace(**{name: default}))
        data = to_data(full)
        del data["temperatures"]["cpu"]["limit"]
        self.assertEqual(from_data(data).temperatures["cpu"], Heat(50.5))

    def test_a_field_without_a_default_may_not_be_missing(self):
        for name in set(Run._fields) - set(Run._field_defaults):
            with self.subTest(name=name):
                data = to_data(run())
                del data[name]
                with self.assertRaisesRegex(ValueError, f"run: {name} is missing"):
                    from_data(data)

    def test_the_keys_of_a_newer_gvsh_are_left_out(self):
        full = run(**FULL)
        data = to_data(full)
        for holder in (data, data["tmp"], data["disks"]["/var"], data["temperatures"]["cpu"], data["unread"][0]):
            holder["newer"] = 1
        self.assertEqual(from_data(data), full)

    def test_what_is_wrong_is_rejected_with_its_reason(self):
        sound = to_data(run(**FULL))
        cases = [
            ([], "run: not an object"),
            ({key: value for key, value in sound.items() if key != "alone"}, "run: alone is missing"),
            ({**sound, "repo": None}, "repo: not a text"),
            ({**sound, "seconds": True}, "seconds: not a number"),
            ({**sound, "seconds": None}, "seconds: not a number"),
            ({**sound, "seconds": float("nan")}, "seconds: not a finite number"),
            ({**sound, "gpus": {"card0": float("inf")}}, "gpus: card0: not a finite number"),
            ({**sound, "exit_code": False}, "exit_code: not a whole number"),
            ({**sound, "memory_total": 1.5}, "memory_total: not a whole number"),
            ({**sound, "stalled": {"io": True}}, "stalled: io: not a whole number"),
            ({**sound, "timed_out": None}, "timed_out: not true or false"),
            ({**sound, "alone": 1}, "alone: not true or false"),
            ({**sound, "disks": []}, "disks: not an object"),
            ({**sound, "tmp": [1000, 500, 500]}, "tmp: not an object"),
            ({**sound, "tmp": {"total": 1, "least_free": 1}}, "tmp: start_free is missing"),
            ({**sound, "temperatures": {"x": {"limit": 1}}}, "temperatures: x: highest is missing"),
            ({**sound, "unread": [{"source": "a"}]}, "unread: reason is missing"),
            ({**sound, "unread": {}}, "unread: not a list"),
            ({**sound, "unread": [{"source": "a", "reason": "bored"}]}, "unread: unknown reason bored"),
            ({**sound, "values": {"model": 1}}, "values: model: not a text"),
        ]
        for data, reason in cases:
            with self.subTest(reason=reason):
                with self.assertRaisesRegex(ValueError, re.escape(reason)):
                    from_data(data)


class ThresholdsTest(unittest.TestCase):
    def test_those_of_the_catalog(self):
        self.assertEqual(load_thresholds(), THRESHOLDS)
        path = resources.files("gvsh") / "catalogs" / "brakes.json"
        self.assertEqual(json.loads(path.read_text(encoding="utf-8"))["read"], "2026-12-29")

    def test_malformed_ones_are_rejected_with_their_reason(self):
        sound = THRESHOLDS._asdict()
        cases = [
            ([], "not an object"),
            ({}, "memory_free_percent is missing"),
            ({**sound, "other": 1}, "unknown key other"),
            ({**sound, "io_stalled_percent": "20"}, "not a positive number"),
            ({**sound, "io_stalled_percent": True}, "not a positive number"),
            ({**sound, "io_stalled_percent": 0}, "not a positive number"),
            ({**sound, "io_stalled_percent": float("nan")}, "not a positive number"),
            ({**sound, "io_stalled_percent": 101}, "over 100 percent"),
        ]
        for data, reason in cases:
            with self.subTest(reason=reason):
                with self.assertRaisesRegex(ValueError, reason):
                    parse_thresholds(data)


class JudgeTest(unittest.TestCase):
    def test_an_unknown_start_is_not_judged_when_it_is_short(self):
        for bottleneck, given, subject in (
            (Bottleneck.TMP, {"tmp": Room(1000, None, 1)}, None),
            (Bottleneck.DISK, {"disks": {"/a": Room(1000, None, 1)}}, "/a"),
        ):
            with self.subTest(bottleneck=bottleneck):
                found = judge(run(**given), THRESHOLDS)
                self.assertEqual(found.brakes, ())
                self.assertEqual(found.unjudged, (Unjudged(bottleneck, Figure.FREE, subject),))
                self.assertEqual(from_data(to_data(run(**given))), run(**given))
        self.assertEqual(judge(run(tmp=Room(1000, None, 500)), THRESHOLDS), ((), ()))

    def test_a_place_that_was_full_and_did_not_fill_is_not_blamed(self):
        for given in ({"tmp": Room(1000, 1, 1)}, {"disks": {"/home": Room(1000, 1, 1)}}):
            with self.subTest(**given):
                self.assertEqual(judge(run(**given), THRESHOLDS), ((), ()))
        self.assertEqual(brakes(tmp=Room(1000, 2, 1)), [(Bottleneck.TMP, Figure.FREE, 0.1)])
        found = judge(run(disks={"/a": Room(1000, 1, 1), "/b": Room(1000, 100, 40)}), THRESHOLDS).brakes
        self.assertEqual([(b.subject, b.value) for b in found], [("/b", 4)])

    def test_nothing_stands_out(self):
        self.assertEqual(judge(run(), THRESHOLDS), ((), ()))

    def test_missing_program(self):
        self.assertEqual(brakes(exit_code=127), [(Bottleneck.TOOL, Figure.EXIT, 127)])
        self.assertEqual(brakes(exit_code=126), [])
        self.assertEqual(brakes(exit_code=128), [])

    def test_free_room_is_judged_under_its_threshold(self):
        cases = [
            (Bottleneck.MEMORY, lambda free: {"memory_least": free}),
            (Bottleneck.TMP, lambda free: {"tmp": Room(1000, 1000, free)}),
            (Bottleneck.DISK, lambda free: {"disks": {"/home": Room(1000, 1000, free)}}),
        ]
        for bottleneck, given in cases:
            with self.subTest(bottleneck=bottleneck):
                self.assertEqual(brakes(**given(49)), [(bottleneck, Figure.FREE, 4.9)])
                self.assertEqual(brakes(**given(50)), [])
                self.assertEqual(brakes(**given(51)), [])
                self.assertEqual(brakes(**given(0)), [(bottleneck, Figure.FREE, 0)])

    def test_margin_to_a_limit_is_judged_within_it(self):
        def margin(left):
            return brakes(temperatures={"cpu": Heat(100 - left, 100)})

        self.assertEqual(margin(4), [(Bottleneck.TEMPERATURE, Figure.MARGIN, 4)])
        self.assertEqual(margin(5), [(Bottleneck.TEMPERATURE, Figure.MARGIN, 5)])
        self.assertEqual(margin(6), [])

    def test_shares_are_judged_on_reaching_them(self):
        cases = [("memory", Bottleneck.MEMORY, 10), ("io", Bottleneck.DISK, 20), ("cpu", Bottleneck.CPU, 25)]
        for name, bottleneck, threshold in cases:
            with self.subTest(name=name):
                self.assertEqual(brakes(stalled=stalled(**{name: threshold - 1})), [])
                for percent in (threshold, threshold + 1):
                    self.assertEqual(
                        brakes(stalled=stalled(**{name: percent})), [(bottleneck, Figure.STALLED, percent)]
                    )
        self.assertEqual(brakes(gpus={"card0": 79}), [])
        self.assertEqual(brakes(gpus={"card0": 80}), [(Bottleneck.GPU, Figure.BUSY, 80)])
        self.assertEqual(brakes(gpus={"card0": 81}), [(Bottleneck.GPU, Figure.BUSY, 81)])

    def test_the_proof_has_its_threshold_and_subject(self):
        (found,) = judge(run(gpus={"card0": 10, "card1": 90}), THRESHOLDS).brakes
        self.assertEqual(found, Brake(Bottleneck.GPU, Figure.BUSY, 90, 80, "card1"))

    def test_the_worst_subject_once(self):
        found = judge(
            run(
                disks={"/a": Room(100, 100, 4), "/b": Room(100, 100, 1), "/c": Room(100, 100, 50)},
                temperatures={"x": Heat(96, 100), "y": Heat(99, 100)},
            ),
            THRESHOLDS,
        ).brakes
        self.assertEqual([(b.subject, b.value) for b in found], [("/b", 1), ("y", 1)])

    def test_what_ran_out_goes_first_and_in_its_order(self):
        found = brakes(
            exit_code=127,
            memory_least=0,
            tmp=Room(1000, 1000, 0),
            disks={"/home": Room(1000, 1000, 0)},
            temperatures={"cpu": Heat(100, 100)},
            gpus={"card0": 100},
        )
        self.assertEqual(
            [bottleneck for bottleneck, _, _ in found],
            [
                Bottleneck.TOOL,
                Bottleneck.MEMORY,
                Bottleneck.TMP,
                Bottleneck.DISK,
                Bottleneck.TEMPERATURE,
                Bottleneck.GPU,
            ],
        )

    def test_shares_go_by_how_far_over_their_own_threshold(self):
        # 3, 2, 1.5 and 1.2 times each threshold.
        found = brakes(stalled=stalled(memory=15, io=24, cpu=75), gpus={"card0": 160})
        self.assertEqual(
            [bottleneck for bottleneck, _, _ in found],
            [Bottleneck.CPU, Bottleneck.GPU, Bottleneck.MEMORY, Bottleneck.DISK],
        )

    def test_a_bottleneck_once_with_what_ran_out(self):
        found = brakes(memory_least=0, stalled=stalled(memory=90, cpu=30))
        self.assertEqual(found, [(Bottleneck.MEMORY, Figure.FREE, 0), (Bottleneck.CPU, Figure.STALLED, 30)])

    def test_what_is_missing_is_not_judged(self):
        cases = [
            ({"memory_total": None}, Unjudged(Bottleneck.MEMORY, Figure.FREE)),
            ({"memory_least": None}, Unjudged(Bottleneck.MEMORY, Figure.FREE)),
            ({"memory_total": 0}, Unjudged(Bottleneck.MEMORY, Figure.FREE)),
            ({"tmp": None}, Unjudged(Bottleneck.TMP, Figure.FREE)),
            ({"disks": {}}, Unjudged(Bottleneck.DISK, Figure.FREE)),
            ({"disks": {"/a": Room(0, 0, 0)}}, Unjudged(Bottleneck.DISK, Figure.FREE, "/a")),
            ({"temperatures": {}}, Unjudged(Bottleneck.TEMPERATURE, Figure.MARGIN)),
            ({"temperatures": {"x": Heat(200)}}, Unjudged(Bottleneck.TEMPERATURE, Figure.MARGIN, "x")),
            ({"temperatures": {"x": Heat(200, 0)}}, Unjudged(Bottleneck.TEMPERATURE, Figure.MARGIN, "x")),
            ({"stalled": {"io": 0, "cpu": 0}}, Unjudged(Bottleneck.MEMORY, Figure.STALLED)),
            ({"stalled": {"memory": 0, "cpu": 0}}, Unjudged(Bottleneck.DISK, Figure.STALLED)),
            ({"stalled": {"memory": 0, "io": 0}}, Unjudged(Bottleneck.CPU, Figure.STALLED)),
            ({"gpus": {}}, Unjudged(Bottleneck.GPU, Figure.BUSY)),
        ]
        for given, missing in cases:
            with self.subTest(**given):
                self.assertEqual(brakes(**given), [])
                self.assertEqual(unjudged(**given), [missing])

    def test_a_run_of_no_length_has_no_shares(self):
        found = judge(run(seconds=0, stalled=stalled(cpu=50), gpus={"card0": 90}), THRESHOLDS)
        self.assertEqual([b.bottleneck for b in found.brakes], [Bottleneck.GPU])
        self.assertEqual(
            list(found.unjudged),
            [Unjudged(b, Figure.STALLED) for b in (Bottleneck.MEMORY, Bottleneck.DISK, Bottleneck.CPU)],
        )

    def test_a_run_with_nothing_read(self):
        found = judge(Run("a", "2000-01-01T00:00:00+00:00", 1.0, 0, False, None, False), THRESHOLDS)
        self.assertEqual(found.brakes, ())
        self.assertEqual({u.bottleneck for u in found.unjudged}, set(Bottleneck) - {Bottleneck.TOOL})


if __name__ == "__main__":
    unittest.main()
