"""The figures that the sampler takes of a simulated machine while a workload runs."""

import unittest

from gvsh.platforms import (
    GraphicsUse,
    Listing,
    Memory,
    Pressure,
    Quota,
    ReadError,
    Reason,
    Space,
    Temperature,
)
from gvsh.workloads import (
    Bottleneck,
    Figure,
    Heat,
    Room,
    Run,
    Unjudged,
    Unread,
    from_data,
    judge,
    load_thresholds,
    to_data,
)
from gvsh.workloads.sampling import Sampler
from tests.machines import deck_host, each_adapter, gvrun_status, linux_pc, pc_host, steam_deck


class Machine:
    """A Platform that gives, at each call of a reading, the next of its answers, and then the last one for ever.

    An answer that is an exception is raised.
    """

    def __init__(self, **answers):
        defaults = dict(
            memory=Memory(1000, 500, 100, 100, "meminfo"),
            pressure=Listing(()),
            graphics_use=Listing(()),
            disks=Listing(()),
            temporary=space("/tmp", 1000, 500),
            temporary_quota=None,
            temperatures=Listing(()),
            output=gvrun_status(),
        )
        self.answers = {name: list(value) if isinstance(value, list) else [value]
                        for name, value in {**defaults, **answers}.items()}

    def __getattr__(self, name):
        def reading(*_):
            queue = self.answers[name]
            answer = queue.pop(0) if len(queue) > 1 else queue[0]
            if isinstance(answer, Exception):
                raise answer
            return answer

        return reading


def space(target, total, available, read_only=False):
    return Space(target, total, total - available, available, 0, 0, read_only)


def memory(available=500, swap_total=100, swap_free=100, total=1000):
    return Memory(total, available, swap_total, swap_free, "meminfo")


def stalls(**some):
    return Listing(tuple(Pressure(resource, value, None, resource) for resource, value in some.items()))


def gpus(**percents):
    return Listing(tuple(GraphicsUse(card, percent, card) for card, percent in percents.items()))


def disks(*spaces, problems=()):
    return Listing(tuple(spaces), tuple(problems))


def sensors(*given):
    return Listing(tuple(Temperature(*sensor) for sensor in given))


def looked(machine, looks=3, own=("gpu",), app="gen"):
    """The figures of a run of `looks` looks: `start`, those during the run and `finish`."""
    sampler = Sampler(machine, own, app)
    sampler.start()
    for _ in range(looks - 2):
        sampler.look()
        sampler.look_at_turns(lambda: True)
    sampler.finish()
    return sampler.figures()


DENIED = ReadError("x", Reason.DENIED)


def a_run(figures):
    return Run(
        repo="a", start="2000-01-01T00:00:00+00:00", seconds=10.0, exit_code=0, timed_out=False, fresh=True, **figures
    )


class MemoryTest(unittest.TestCase):
    def test_lowest_available_and_swap_peak(self):
        machine = Machine(memory=[memory(500, 100, 90), memory(200, 100, 40), memory(800, 100, 100)])
        found = looked(machine, 3)
        self.assertEqual(
            [found[key] for key in ("memory_total", "memory_least", "swap_total", "swap_start", "swap_peak")],
            [1000, 200, 100, 10, 60],
        )

    def test_without_swap(self):
        found = looked(Machine(memory=memory(swap_total=0, swap_free=0)))
        self.assertEqual([found["swap_total"], found["swap_start"], found["swap_peak"]], [0, 0, 0])

    def test_a_failed_first_look_leaves_no_swap_start(self):
        found = looked(Machine(memory=[DENIED, memory(300, 100, 80)]))
        self.assertEqual(
            [found["memory_least"], found["swap_total"], found["swap_start"], found["swap_peak"]], [300, 100, None, 20]
        )

    def test_never_read_is_none(self):
        found = looked(Machine(memory=DENIED))
        for key in ("memory_total", "memory_least", "swap_total", "swap_start", "swap_peak"):
            self.assertIsNone(found[key], key)


class DisksTest(unittest.TestCase):
    def test_least_free_and_no_read_only_ones(self):
        machine = Machine(disks=[
            disks(space("/", 900, 100, True), space("/home", 1000, 600)),
            disks(space("/", 900, 100, True), space("/home", 1000, 300)),
            disks(space("/home", 1000, 700)),
        ])
        self.assertEqual(looked(machine, 3)["disks"], {"/home": Room(1000, 600, 300)})

    def test_a_disk_first_seen_midway_starts_then(self):
        machine = Machine(disks=[disks(), disks(space("/card", 1000, 400)), disks(space("/card", 1000, 500))])
        self.assertEqual(looked(machine, 3)["disks"], {"/card": Room(1000, 400, 400)})

    def test_a_first_reading_that_failed_leaves_the_start_unknown(self):
        for first in (DENIED, disks(problems=[ReadError("/card", Reason.FAILED)])):
            with self.subTest(first=first):
                found = looked(Machine(disks=[first, disks(space("/card", 1000, 10))]))
                self.assertEqual(found["disks"], {"/card": Room(1000, None, 10)})
                judged = judge(a_run(found), load_thresholds())
                self.assertIn(Unjudged(Bottleneck.DISK, Figure.FREE, "/card"), judged.unjudged)
                self.assertNotIn(Bottleneck.DISK, [brake.bottleneck for brake in judged.brakes])
                run = a_run(found)
                self.assertEqual(from_data(to_data(run)), run)

    def test_an_unknown_start_with_room_left_is_fine(self):
        found = looked(Machine(disks=[DENIED, disks(space("/card", 1000, 900))]))
        unjudged = judge(a_run(found), load_thresholds()).unjudged
        self.assertNotIn(Unjudged(Bottleneck.DISK, Figure.FREE, "/card"), unjudged)

    def test_problems_and_raised_errors_are_unread_once(self):
        problem = ReadError("/card", Reason.FAILED)
        machine = Machine(disks=[disks(space("/home", 1000, 600), problems=[problem]), DENIED, DENIED])
        found = looked(machine, 3)
        self.assertEqual(found["disks"], {"/home": Room(1000, 600, 600)})
        self.assertEqual(found["unread"], (Unread("/card", Reason.FAILED), Unread("x", Reason.DENIED)))
        self.assertEqual(found["memory_least"], 500)


class TmpTest(unittest.TestCase):
    def test_without_quota(self):
        machine = Machine(temporary=[space("/tmp", 1000, 500), space("/tmp", 1000, 100)])
        self.assertEqual(looked(machine)["tmp"], Room(1000, 500, 100))

    def test_the_quota_limits_it(self):
        machine = Machine(temporary_quota=[Quota("/tmp", 600, 200), Quota("/tmp", 600, 450)])
        self.assertEqual(looked(machine)["tmp"], Room(600, 400, 150))

    def test_a_quota_larger_than_the_space(self):
        machine = Machine(temporary_quota=Quota("/tmp", 5000, 100))
        self.assertEqual(looked(machine)["tmp"], Room(1000, 500, 500))

    def test_a_quota_exceeded_leaves_nothing_free(self):
        machine = Machine(temporary_quota=Quota("/tmp", 600, 700))
        self.assertEqual(looked(machine)["tmp"], Room(600, 0, 0))

    def test_a_quota_that_never_can_be_read_gives_no_room(self):
        found = looked(Machine(temporary=space("/tmp", 10000, 9000), temporary_quota=DENIED))
        self.assertIsNone(found["tmp"])
        self.assertEqual(found["unread"], (Unread("x", Reason.DENIED),))

    def test_a_quota_read_late_leaves_the_start_unknown(self):
        machine = Machine(temporary=space("/tmp", 10000, 9000), temporary_quota=[DENIED, Quota("/tmp", 600, 590)])
        self.assertEqual(looked(machine)["tmp"], Room(600, None, 10))

    def test_a_look_without_the_quota_gives_nothing_of_it(self):
        machine = Machine(temporary_quota=[Quota("/tmp", 600, 200), DENIED])
        self.assertEqual(looked(machine)["tmp"], Room(600, 400, 400))

    def test_a_first_reading_that_failed_leaves_the_start_unknown(self):
        machine = Machine(temporary=[DENIED, space("/tmp", 1000, 10)])
        found = looked(machine)
        self.assertEqual(found["tmp"], Room(1000, None, 10))
        self.assertIn(
            Unjudged(Bottleneck.TMP, Figure.FREE), judge(a_run(found), load_thresholds()).unjudged
        )

    def test_never_read_is_none(self):
        found = looked(Machine(temporary=DENIED))
        self.assertIsNone(found["tmp"])
        self.assertEqual(found["unread"], (Unread("x", Reason.DENIED),))


class StalledTest(unittest.TestCase):
    def test_last_total_minus_first(self):
        machine = Machine(pressure=[stalls(cpu=100, io=50), stalls(cpu=150, io=50), stalls(cpu=400, io=50)])
        self.assertEqual(looked(machine, 3)["stalled"], {"cpu": 300, "io": 0})

    def test_only_what_was_read_before_and_after(self):
        machine = Machine(pressure=[stalls(io=0), stalls(io=100000), DENIED])
        self.assertEqual(looked(machine, 10)["stalled"], {})

    def test_a_single_look_and_a_total_that_went_down_are_absent(self):
        machine = Machine(pressure=[stalls(cpu=100, io=50), stalls(cpu=10), stalls(cpu=500, memory=1)])
        self.assertEqual(looked(machine, 3)["stalled"], {})

    def test_problems_are_unread(self):
        machine = Machine(pressure=Listing((), (DENIED,)))
        found = looked(machine)
        self.assertEqual(found["stalled"], {})
        self.assertEqual(found["unread"], (Unread("x", Reason.DENIED),))


class GraphicsAndTemperatureTest(unittest.TestCase):
    def test_mean_by_card_over_the_looks_that_gave_it(self):
        machine = Machine(graphics_use=[gpus(card0=10, card1=90), DENIED, gpus(card0=40)])
        self.assertEqual(looked(machine, 5)["gpus"], {"card0": 25, "card1": 90})

    def test_the_mean_leaves_out_before_and_after(self):
        sampler = Sampler(Machine(graphics_use=gpus(card0=99)), ("gpu",), "gen")
        sampler.start()
        sampler.finish()
        self.assertEqual(sampler.figures()["gpus"], {})
        self.assertEqual(sampler.figures()["unread"], ())

    def test_the_hottest_by_sensor_with_its_limit(self):
        machine = Machine(temperatures=[
            sensors(("chip", "edge", 50.0, None, "a")),
            sensors(("chip", "edge", 70.0, 100.0, "a")),
            sensors(("chip", "edge", 60.0, None, "a")),
        ])
        self.assertEqual(looked(machine, 3)["temperatures"], {"chip edge": Heat(70.0, 100.0)})

    def test_shared_names_take_the_source(self):
        machine = Machine(temperatures=sensors(
            ("nvme", "Composite", 30.0, None, "a"),
            ("nvme", "Composite", 40.0, None, "b"),
            ("acpitz", "temp1", 20.0, None, "c"),
        ))
        self.assertEqual(
            looked(machine)["temperatures"],
            {
                "nvme Composite (a)": Heat(30.0),
                "nvme Composite (b)": Heat(40.0),
                "acpitz temp1": Heat(20.0),
            },
        )


class AloneTest(unittest.TestCase):
    def alone(self, *during, start=gvrun_status(), own=("gpu",), app="gen"):
        return looked(Machine(output=[start, *during]), len(during) + 2, own, app)["alone"]

    def test_nobody(self):
        self.assertIs(self.alone(gvrun_status(), gvrun_status(gpu="gen")), True)

    def test_waiting_is_not_having_a_turn(self):
        self.assertIs(self.alone(gvrun_status(gpu="gen", waits=("other",))), True)

    def test_any_turn_taken_before_the_launch_is_of_somebody_else(self):
        for app in ("gen", None):
            with self.subTest(app=app):
                self.assertIs(self.alone(gvrun_status(), start=gvrun_status(gpu="gen"), app=app), False)
        nameless = gvrun_status(gpu="gen").replace('"holder": {"app": "gen", "pid": 7}', '"holder": {}')
        self.assertIs(self.alone(gvrun_status(), start=nameless, app=None), False)

    def test_a_resource_outside_own_is_busy(self):
        self.assertIs(self.alone(gvrun_status(cpu=("gen", None))), False)

    def test_two_slots_of_an_own_resource(self):
        self.assertIs(self.alone(gvrun_status(cpu=("gen", "gen")), own=("cpu",)), False)

    def test_another_name_holds_it_and_it_is_never_undone(self):
        self.assertIs(self.alone(gvrun_status(gpu="other"), gvrun_status()), False)

    def test_without_app_one_name_is_alone_and_two_are_not(self):
        self.assertIs(self.alone(gvrun_status(gpu="x"), gvrun_status(gpu="x"), app=None), True)
        self.assertIs(self.alone(gvrun_status(gpu="x"), gvrun_status(gpu="y"), app=None), False)

    def test_a_nameless_slot_is_a_doubt_only_with_app(self):
        nameless = gvrun_status(gpu="gen").replace('"holder": {"app": "gen", "pid": 7}', '"holder": {}')
        self.assertIsNone(self.alone(nameless))
        self.assertIs(self.alone(nameless, gvrun_status(gpu="x"), app=None), True)
        two = gvrun_status(cpu=("a", "b")).replace('{"app": "a", "pid": 8}', "{}").replace(
            '{"app": "b", "pid": 8}', "{}"
        )
        self.assertIs(self.alone(two, own=("cpu",), app=None), False)

    def test_a_failed_look_cannot_tell_but_a_proof_stays(self):
        self.assertIsNone(self.alone(gvrun_status(), DENIED))
        self.assertIsNone(self.alone(gvrun_status(), start=DENIED))
        self.assertIs(self.alone(gvrun_status(gpu="other"), start=DENIED), False)

    def test_the_look_before_the_launch_is_not_enough(self):
        self.assertIsNone(self.alone())

    def test_a_look_that_ends_after_the_command_is_thrown_away(self):
        for after in (gvrun_status(gpu="other"), gvrun_status(warnings=("status.bad_resources",)), DENIED):
            with self.subTest(after=after):
                sampler = Sampler(Machine(output=[gvrun_status(), gvrun_status(gpu="gen"), after]), ("gpu",), "gen")
                sampler.start()
                sampler.look_at_turns(lambda: True)
                sampler.look_at_turns(lambda: False)
                sampler.finish()
                self.assertIs(sampler.figures()["alone"], True)
                self.assertEqual(sampler.figures()["unread"], ())

    def test_it_asks_whether_it_runs_after_reading(self):
        asked = []
        machine = Machine(output=[gvrun_status()])
        sampler = Sampler(machine, ("gpu",), "gen")
        real = machine.output
        machine.output = lambda *given: asked.append("read") or real(*given)
        sampler.look_at_turns(lambda: asked.append("running") or True)
        self.assertEqual(asked, ["read", "running"])

    def test_an_unknown_slot_cannot_tell(self):
        unknown = gvrun_status().replace('"busy": false', '"busy": null', 1)
        self.assertIsNone(self.alone(unknown))
        self.assertIsNone(self.alone(gvrun_status(), start=unknown))

    def test_a_missing_own_resource_cannot_tell(self):
        missing = gvrun_status().replace('"gpu"', '"gpuX"')
        self.assertIsNone(self.alone(missing))
        self.assertIsNone(self.alone(gvrun_status(), start=missing))

    def test_a_warning_that_hides_a_resource_cannot_tell(self):
        found = looked(Machine(output=gvrun_status(warnings=("status.bad_resources",))))
        self.assertIsNone(found["alone"])
        self.assertEqual(found["unread"], (Unread("/state/resources.json", Reason.MALFORMED),))

    def test_a_holder_beyond_a_lowered_capacity_has_a_turn(self):
        lowered = gvrun_status(cpu=(None, "other")).replace('"capacity": 2', '"capacity": 1')
        self.assertIs(self.alone(lowered), False)
        self.assertIs(self.alone(lowered, own=("cpu",)), False)
        self.assertIs(self.alone(gvrun_status(), start=lowered), False)
        both = gvrun_status(cpu=("gen", "gen")).replace('"capacity": 2', '"capacity": 1')
        self.assertIs(self.alone(both, own=("cpu",)), False)


class ContractTest(unittest.TestCase):
    def check(self, platform):
        sampler = Sampler(platform, ("gpu",), "gen")
        sampler.start()
        sampler.look()
        sampler.look_at_turns(lambda: True)
        sampler.finish()
        run = a_run(sampler.figures())
        self.assertEqual(from_data(to_data(run)), run)
        judge(run, load_thresholds())
        self.assertIs(run.alone, True)
        self.assertGreater(run.memory_total, 0)
        self.assertIsNotNone(run.tmp)

    def test_over_a_steam_deck(self):
        each_adapter(self, steam_deck(), self.check, host=deck_host())

    def test_over_a_desktop(self):
        each_adapter(self, linux_pc(), self.check, host=pc_host())

    def test_the_figures_of_a_steam_deck(self):
        def check(platform):
            sampler = Sampler(platform, ("gpu",), None)
            sampler.start()
            sampler.look()
            sampler.finish()
            found = sampler.figures()
            self.assertEqual(found["tmp"], Room(6000000, 3952000, 3952000))
            self.assertEqual(found["gpus"], {"card0": 37})
            self.assertEqual(found["stalled"], {"cpu": 0, "io": 0, "memory": 0})
            self.assertEqual(found["temperatures"]["amdgpu edge"], Heat(50.0))
            self.assertNotIn("/", found["disks"])
            self.assertEqual(found["unread"], ())

        each_adapter(self, steam_deck(), check, host=deck_host())


if __name__ == "__main__":
    unittest.main()
