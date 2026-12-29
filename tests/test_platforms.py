"""The platform context over simulated machines, and a smoke test on the real one."""

import os
import unittest
from pathlib import Path

from gvsh.platforms import (
    Answer,
    Battery,
    Capability,
    Layer,
    Mount,
    ReadError,
    Reason,
    System,
    Temperature,
    detect,
)
from tests.machines import ENVIRON, PROGRAM, build, each_adapter, linux_pc, meminfo, steam_deck

YES, NO, UNKNOWN = Answer.YES, Answer.NO, Answer.UNKNOWN
HWMON = "sys/class/hwmon"
SUPPLIES = "sys/class/power_supply"
HOSTS = "sys/class/mmc_host"
NOT_ROOT = unittest.skipIf(os.geteuid() == 0, "root reads files without permission")


def problems(listing):
    return [(problem.source, problem.reason) for problem in listing.problems]


def snapshot(root):
    """Everything about a tree that a write would change."""
    return {
        str(path.relative_to(root)): (
            path.lstat().st_mode,
            path.lstat().st_mtime_ns,
            path.read_bytes() if path.is_file() else None,
        )
        for path in root.rglob("*")
    }


class MachineCase(unittest.TestCase):
    def on(self, files, check, environ=ENVIRON):
        each_adapter(self, files, check, environ)

    def locked(self, root, name):
        """Remove every permission of a path, and give them back before the machine is deleted."""
        path = root / name
        mode = path.stat().st_mode
        path.chmod(0)
        self.addCleanup(path.chmod, mode)

    def assertFails(self, call, source, reason):
        with self.assertRaises(ReadError) as raised:
            call()
        self.assertEqual((raised.exception.source, raised.exception.reason), (source, reason))

    def capability(self, files, capability, expected, environ=ENVIRON):
        self.on(files, lambda platform: self.assertIs(platform.capabilities()[capability], expected), environ)


class DetectTest(MachineCase):
    def test_both_machines(self):
        for files, name in ((steam_deck(), "steamos"), (linux_pc(), "linux")):
            with self.subTest(name):
                self.assertEqual(detect(build(self, files), ENVIRON).name, name)

    def test_unreadable_os_release_is_linux_and_still_reported(self):
        cases = [({}, Reason.MISSING), ({"etc/os-release": "ID='steamos\n"}, Reason.MALFORMED)]
        for files, reason in cases:
            with self.subTest(reason=reason):
                platform = detect(build(self, files), ENVIRON)
                self.assertEqual(platform.name, "linux")
                source = "/etc/os-release" if files else "/usr/lib/os-release"
                self.assertFails(platform.system, source, reason)

    def test_adapters_cache_nothing(self):
        root = build(self, linux_pc())
        platform = detect(root, ENVIRON)
        self.assertEqual(platform.memory().swap_total, 0)
        (root / "proc/meminfo").write_text(meminfo(1, 1, 5, 5))
        self.assertEqual(platform.memory().swap_total, 5 * 1024)


class SystemTest(MachineCase):
    def system(self, release, expected, path="etc/os-release"):
        files = {path: release, "proc/sys/kernel/osrelease": "6.1\n"}
        self.on(files, lambda platform: self.assertEqual(platform.system(), expected))

    def test_deck(self):
        expected = System("steamos", "SteamOS", "3.0", "steamdeck", "20000101.1", "6.0.0-valve1-neptune")
        self.on(steam_deck(), lambda platform: self.assertEqual(platform.system(), expected))

    def test_fallback_comments_and_no_version(self):
        expected = System("example", "Example Linux", None, None, None, "6.1.0-example")
        self.on(linux_pc(), lambda platform: self.assertEqual(platform.system(), expected))

    def test_quoting(self):
        release = "  # comment\n\nPRETTY_NAME=\"A \\\"quoted\\\" name #1\"\nID='ex'\nVERSION_ID=\n"
        self.system(release, System("ex", 'A "quoted" name #1', "", None, None, "6.1"))

    def test_defaults(self):
        self.system("NAME=Plain\n", System("linux", "Plain", None, None, None, "6.1"))
        self.system("", System("linux", "Linux", None, None, None, "6.1"))

    def test_etc_wins(self):
        files = {"etc/os-release": "ID=etc\n", "usr/lib/os-release": "ID=usr\n", "proc/sys/kernel/osrelease": "6\n"}
        self.on(files, lambda platform: self.assertEqual(platform.system().id, "etc"))

    def test_malformed_lines(self):
        for line in ('ID="open', "ID=two words", "no assignment", "=value", "BAD KEY=1"):
            with self.subTest(line):
                files = {"etc/os-release": f"ID=x\n{line}\n", "proc/sys/kernel/osrelease": "6\n"}
                self.on(files, lambda p: self.assertFails(p.system, "/etc/os-release", Reason.MALFORMED))

    def test_no_kernel(self):
        self.on({"etc/os-release": "ID=x\n"}, lambda p: self.assertFails(
            p.system, "/proc/sys/kernel/osrelease", Reason.MISSING))

    @NOT_ROOT
    def test_denied_does_not_fall_back(self):
        root = build(self, {"etc/os-release": "ID=x\n", "usr/lib/os-release": "ID=y\n"})
        self.locked(root, "etc/os-release")
        self.assertFails(detect(root, ENVIRON).system, "/etc/os-release", Reason.DENIED)


class MemoryTest(MachineCase):
    def test_bytes_and_no_swap(self):
        def check(platform):
            memory = platform.memory()
            self.assertEqual(
                (memory.total, memory.available, memory.swap_total, memory.swap_free),
                (32000000 * 1024, 24000000 * 1024, 0, 0),
            )

        self.on(linux_pc(), check)

    def test_failures(self):
        good = meminfo(8, 4, 2, 1)
        cases = [
            ("missing file", {}, Reason.MISSING),
            ("directory", {"proc/meminfo": None}, Reason.FAILED),
            ("missing key", {"proc/meminfo": good.replace("MemAvailable", "Other")}, Reason.MALFORMED),
            ("not a number", {"proc/meminfo": good.replace(" 1 kB", " x kB")}, Reason.MALFORMED),
            ("negative", {"proc/meminfo": good.replace("1 kB", "-1 kB")}, Reason.MALFORMED),
            ("no unit", {"proc/meminfo": good.replace("1 kB", "1")}, Reason.MALFORMED),
        ]
        for label, files, reason in cases:
            with self.subTest(label):
                self.assertNotEqual(files.get("proc/meminfo", ""), good)
                self.on(files, lambda p: self.assertFails(p.memory, "/proc/meminfo", reason))

    @NOT_ROOT
    def test_denied(self):
        root = build(self, linux_pc())
        self.locked(root, "proc/meminfo")
        self.assertFails(detect(root, ENVIRON).memory, "/proc/meminfo", Reason.DENIED)


class MountTest(MachineCase):
    def mounts(self, text, expected):
        self.on({"proc/self/mountinfo": text}, lambda p: self.assertEqual(p.mounts(), expected))

    def test_deck(self):
        def check(platform):
            mounts = platform.mounts()
            self.assertEqual([m.target for m in mounts][:2], ["/", "/home"])
            self.assertEqual(len(mounts), 5)
            self.assertEqual(mounts[0], Mount("/", "/dev/nvme0n1p5", "btrfs", "259:5", "/", True))
            self.assertEqual((mounts[2].fstype, mounts[2].source), ("autofs", "systemd-1"))
            self.assertEqual(mounts[3], Mount(
                "/opt", "/dev/nvme0n1p8", "ext4", "259:8", "/.steamos/offload/opt", False))

        self.on(steam_deck(), check)

    def test_optional_fields_and_read_only(self):
        text = (
            "1 0 8:1 / /a rw - ext4 /dev/a rw\n"
            "2 0 8:2 / /b rw shared:1 master:2 propagate_from:3 unbindable - ext4 /dev/b ro,errors=remount-ro\n"
            "3 0 8:3 / /a ro,nosuid - ext4 /dev/c rw\n"
        )
        self.mounts(text, (
            Mount("/a", "/dev/a", "ext4", "8:1", "/", False),
            Mount("/b", "/dev/b", "ext4", "8:2", "/", True),
            Mount("/a", "/dev/c", "ext4", "8:3", "/", True),
        ))

    def test_escapes_and_bytes(self):
        raw = b"/x\xff".decode("utf-8", "surrogateescape")
        text = f"1 0 8:1 /s\\040t /m/a\\040b\\011c\\012d\\134040\u00f1\u00a0\u2028 rw - ext4 {raw}\\040y rw\n"
        self.mounts(text, (Mount("/m/a b\tc\nd\\040\u00f1\u00a0\u2028", raw + " y", "ext4", "8:1", "/s t", False),))

    def test_failures(self):
        for text in ("1 0 8:1 / /a rw ext4 /dev/a rw\n", "1 0 8:1 / /a rw - ext4\n", "rubbish\n"):
            with self.subTest(text=text):
                self.on({"proc/self/mountinfo": text}, lambda p: self.assertFails(
                    p.mounts, "/proc/self/mountinfo", Reason.MALFORMED))
        self.on({}, lambda p: self.assertFails(p.mounts, "/proc/self/mountinfo", Reason.MISSING))


class TemperatureTest(MachineCase):
    def test_deck(self):
        def check(platform):
            listing = platform.temperatures()
            self.assertEqual(listing.problems, ())
            self.assertEqual(listing.items, (
                Temperature("acpitz", "temp1", 45.0, 105.0),
                Temperature("nvme", "Composite", 38.85, 84.85),
                Temperature("amdgpu", "edge", 50.0, None),
            ))

        self.on(steam_deck(), check)

    def test_natural_order(self):
        files = {}
        for chip in (10, 2):
            files[f"{HWMON}/hwmon{chip}/name"] = f"chip{chip}\n"
            for sensor in (10, 2):
                files[f"{HWMON}/hwmon{chip}/temp{sensor}_input"] = "-1000\n"
        self.on(files, lambda p: self.assertEqual(
            [(t.chip, t.label, t.celsius) for t in p.temperatures().items],
            [("chip2", "temp2", -1.0), ("chip2", "temp10", -1.0),
             ("chip10", "temp2", -1.0), ("chip10", "temp10", -1.0)]))

    def test_one_failure_does_not_hide_the_rest(self):
        files = {
            f"{HWMON}/hwmon0/name": "a\n",
            f"{HWMON}/hwmon0/temp1_input": None,
            f"{HWMON}/hwmon0/temp2_input": "hot\n",
            f"{HWMON}/hwmon0/temp3_input": "3000\n",
            f"{HWMON}/hwmon0/temp3_label": None,
            f"{HWMON}/hwmon0/temp3_crit": "x\n",
            f"{HWMON}/hwmon1/temp1_input": "1000\n",
        }

        def check(platform):
            listing = platform.temperatures()
            self.assertEqual(listing.items, (Temperature("a", "temp3", 3.0, None),))
            self.assertEqual(problems(listing), [
                ("/sys/class/hwmon/hwmon0/temp1_input", Reason.FAILED),
                ("/sys/class/hwmon/hwmon0/temp2_input", Reason.MALFORMED),
                ("/sys/class/hwmon/hwmon0/temp3_label", Reason.FAILED),
                ("/sys/class/hwmon/hwmon0/temp3_crit", Reason.MALFORMED),
                ("/sys/class/hwmon/hwmon1/name", Reason.MISSING),
            ])

        self.on(files, check)

    def test_declared_fault(self):
        files = {
            f"{HWMON}/hwmon0/name": "a\n",
            f"{HWMON}/hwmon0/temp1_input": "-128000\n",
            f"{HWMON}/hwmon0/temp1_fault": "1\n",
            f"{HWMON}/hwmon0/temp2_input": "3000\n",
            f"{HWMON}/hwmon0/temp2_fault": "0\n",
            f"{HWMON}/hwmon0/temp3_input": "4000\n",
            f"{HWMON}/hwmon0/temp3_fault": None,
        }

        def check(platform):
            listing = platform.temperatures()
            self.assertEqual(listing.items, (Temperature("a", "temp2", 3.0, None),))
            self.assertEqual(problems(listing), [
                ("/sys/class/hwmon/hwmon0/temp1_fault", Reason.FAILED),
                ("/sys/class/hwmon/hwmon0/temp3_fault", Reason.FAILED),
            ])

        self.on(files, check)

    def test_vanished_chip(self):
        root = build(self, {HWMON: None})
        (root / HWMON / "hwmon0").symlink_to("gone")
        listing = detect(root, ENVIRON).temperatures()
        self.assertEqual(problems(listing), [("/sys/class/hwmon/hwmon0", Reason.MISSING)])

    def test_no_directory_and_unreadable_directory(self):
        def none(platform):
            self.assertEqual((platform.temperatures().items, platform.temperatures().problems), ((), ()))
            self.assertIs(platform.capabilities()[Capability.TEMPERATURE], NO)

        self.on({"sys/class": None}, none)

        def broken(platform):
            self.assertEqual(problems(platform.temperatures()), [("/sys/class/hwmon", Reason.FAILED)])
            self.assertIs(platform.capabilities()[Capability.TEMPERATURE], UNKNOWN)

        self.on({HWMON: "a file\n"}, broken)

    def test_capability(self):
        self.capability(steam_deck(), Capability.TEMPERATURE, YES)
        self.capability({f"{HWMON}/hwmon0/name": "fan\n"}, Capability.TEMPERATURE, NO)
        self.capability({f"{HWMON}/hwmon0/temp1_input": None}, Capability.TEMPERATURE, YES)

    @NOT_ROOT
    def test_denied(self):
        root = build(self, steam_deck())
        self.locked(root, f"{HWMON}/hwmon1/temp1_input")
        listing = detect(root, ENVIRON).temperatures()
        self.assertEqual([t.chip for t in listing.items], ["acpitz", "amdgpu"])
        self.assertEqual(problems(listing), [("/sys/class/hwmon/hwmon1/temp1_input", Reason.DENIED)])


def supply(name="BAT0", **values):
    return {f"{SUPPLIES}/{name}/{key}": value for key, value in values.items()}


class BatteryTest(MachineCase):
    def batteries(self, files, items, failures=()):
        def check(platform):
            listing = platform.batteries()
            self.assertEqual(listing.items, items)
            self.assertEqual(problems(listing), list(failures))

        self.on(files, check)

    def test_deck_leaves_out_the_controller(self):
        self.batteries(steam_deck(), (Battery("BAT1", "Discharging", 80, 90.0),))

    def test_energy_and_system_scope(self):
        files = supply(type="Battery", scope="System", status="Full", energy_full="30", energy_full_design="40")
        self.batteries(files, (Battery("BAT0", "Full", None, 75.0),))

    def test_no_health(self):
        base = dict(type="Battery", status="Full", capacity="1")
        for extra in ({}, {"charge_full": "5", "charge_full_design": "0"}, {"charge_full": "5"}):
            with self.subTest(extra=extra):
                self.batteries(supply(**base, **extra), (Battery("BAT0", "Full", 1, None),))

    def test_failures(self):
        files = {
            **supply("BAT0", type="Battery", capacity="many", charge_full=None, charge_full_design="5"),
            **supply("BAT1", type="Battery", scope=None, status="Full"),
            **supply("BAT2", type=None),
        }
        base = "/sys/class/power_supply/"
        self.batteries(files, (Battery("BAT0", "", None, None),), [
            (base + "BAT0/status", Reason.MISSING),
            (base + "BAT0/capacity", Reason.MALFORMED),
            (base + "BAT0/charge_full", Reason.FAILED),
            (base + "BAT1/scope", Reason.FAILED),
            (base + "BAT2/type", Reason.FAILED),
        ])

    def test_capability(self):
        self.capability(steam_deck(), Capability.BATTERY, YES)
        self.capability(linux_pc(), Capability.BATTERY, NO)
        self.capability({"sys/class": None}, Capability.BATTERY, NO)
        self.capability(supply(type="Battery", scope="Device"), Capability.BATTERY, NO)
        self.capability(supply(type=None), Capability.BATTERY, UNKNOWN)
        self.capability({SUPPLIES: "a file\n"}, Capability.BATTERY, UNKNOWN)


class CapabilityTest(MachineCase):
    def test_no_sys_class(self):
        def check(platform):
            for listing in (platform.batteries(), platform.temperatures()):
                self.assertEqual((listing.items, problems(listing)), ((), [("/sys/class", Reason.MISSING)]))
            capabilities = platform.capabilities()
            for capability in (Capability.BATTERY, Capability.TEMPERATURE, Capability.MICROSD):
                self.assertIs(capabilities[capability], UNKNOWN, capability)

        self.on({}, check)

    def test_vanished_mmc_host_is_not_a_slot(self):
        root = build(self, {HOSTS: None})
        (root / HOSTS / "mmc0").symlink_to("gone")
        self.assertIs(detect(root, ENVIRON).capabilities()[Capability.MICROSD], UNKNOWN)

    def test_microsd(self):
        cases = [
            ("no hosts", {"sys/class": None}, NO),
            ("empty slot", {f"{HOSTS}/mmc0": None}, YES),
            ("SD card", {f"{HOSTS}/mmc0/mmc0:0001/type": "SD\n"}, YES),
            ("eMMC only", {f"{HOSTS}/mmc0/mmc0:0001/type": "MMC\n"}, NO),
            ("SDIO", {f"{HOSTS}/mmc0/mmc0:0001/type": "SDIO\n"}, NO),
            ("eMMC and empty slot", {f"{HOSTS}/mmc0/mmc0:0001/type": "MMC\n", f"{HOSTS}/mmc1": None}, YES),
            ("unreadable type", {f"{HOSTS}/mmc0/mmc0:0001/type": None}, UNKNOWN),
            ("card without type", {f"{HOSTS}/mmc0/mmc0:0001": None}, UNKNOWN),
            ("unreadable host", {f"{HOSTS}/mmc0": "a file\n"}, UNKNOWN),
            ("unreadable listing", {HOSTS: "a file\n"}, UNKNOWN),
        ]
        for label, files, expected in cases:
            with self.subTest(label):
                self.capability(files, Capability.MICROSD, expected)

    def test_executables(self):
        cases = [
            (Capability.FLATPAK, "flatpak"),
            (Capability.STEAM, "steam"),
            (Capability.CONTAINERS, "podman"),
            (Capability.CONTAINERS, "distrobox"),
            (Capability.CONTAINERS, "docker"),
        ]
        for capability, program in cases:
            with self.subTest(program):
                self.capability({f"usr/bin/{program}": PROGRAM}, capability, YES)
                self.capability({f"usr/bin/{program}": "not executable"}, capability, NO)
                self.capability({f"usr/bin/{program}": None}, capability, NO)

    def test_path(self):
        files = {"opt/bin/flatpak": PROGRAM, "bin/flatpak": PROGRAM}
        self.capability(files, Capability.FLATPAK, YES, {"PATH": "/usr/bin:/opt/bin"})
        # Relative and empty entries would be looked up under the root if they were not skipped.
        self.capability(files, Capability.FLATPAK, UNKNOWN, {"PATH": "bin::opt/bin"})
        self.capability({"flatpak": PROGRAM}, Capability.FLATPAK, UNKNOWN, {"PATH": ""})
        self.capability(files, Capability.FLATPAK, UNKNOWN, {})

    def test_nowhere_to_look(self):
        root = build(self, steam_deck())
        capabilities = detect(root, {}).capabilities()
        for capability in (Capability.FLATPAK, Capability.CONTAINERS, Capability.POWER_CONTROL, Capability.STEAM):
            self.assertIs(capabilities[capability], UNKNOWN, capability)

    def test_steam_data(self):
        for data in (".local/share/Steam", ".var/app/com.valvesoftware.Steam"):
            with self.subTest(data):
                files = {f"home/user/{data}": None}
                self.capability(files, Capability.STEAM, YES)
                self.capability(files, Capability.STEAM, UNKNOWN, {"PATH": "/usr/bin"})
                self.capability(files, Capability.STEAM, UNKNOWN, {"PATH": "/usr/bin", "HOME": "home/user"})
        self.capability({"usr/bin/steam": PROGRAM}, Capability.STEAM, YES, {"PATH": "/usr/bin"})

    def test_systemd(self):
        self.capability({"run/systemd/system": None}, Capability.SYSTEMD, YES)
        self.capability({"run/systemd/system": "a file\n"}, Capability.SYSTEMD, NO)
        self.capability({}, Capability.SYSTEMD, NO)

    @NOT_ROOT
    def test_unreachable_is_unknown(self):
        root = build(self, {"usr/bin/flatpak": PROGRAM, "run/systemd/system": None})
        self.locked(root, "usr/bin")
        self.locked(root, "run/systemd")
        capabilities = detect(root, ENVIRON).capabilities()
        self.assertIs(capabilities[Capability.FLATPAK], UNKNOWN)
        self.assertIs(capabilities[Capability.SYSTEMD], UNKNOWN)

    def test_power_control(self):
        root = build(self, steam_deck())
        self.assertIs(detect(root, ENVIRON).capabilities()[Capability.POWER_CONTROL], YES)
        (root / "usr/bin/steamosctl").unlink()
        self.assertIs(detect(root, ENVIRON).capabilities()[Capability.POWER_CONTROL], NO)
        files = {"etc/os-release": "ID=other\n", "usr/bin/steamosctl": PROGRAM}
        self.assertIs(detect(build(self, files), ENVIRON).capabilities()[Capability.POWER_CONTROL], NO)

    def test_power_control_of_an_unrecognised_system(self):
        for release in (None, "ID=steamos\nEXTRA=two words\n"):
            with self.subTest(release=release):
                files = steam_deck()
                del files["etc/os-release"]
                if release:
                    files["etc/os-release"] = release
                platform = detect(build(self, files), ENVIRON)
                self.assertIs(platform.capabilities()[Capability.POWER_CONTROL], UNKNOWN)

    def test_answer_has_no_truth_value(self):
        for answer in Answer:
            with self.subTest(answer), self.assertRaisesRegex(TypeError, "no truth value"):
                bool(answer)


class LayerTest(MachineCase):
    def test_both_machines(self):
        common = {Layer.HOME: YES, Layer.ETC_KEPT: YES, Layer.FIRMWARE: YES}
        deck = {**common, Layer.FLATPAK: YES, Layer.BOX: YES, Layer.ROOTFS: NO}
        self.assertEqual(detect(build(self, steam_deck()), ENVIRON).layers(), deck)
        pc = {**common, Layer.BOX: YES, Layer.ROOTFS: UNKNOWN}
        self.assertEqual(detect(build(self, linux_pc()), ENVIRON).layers(), pc)


    def test_unknown_layers_stay(self):
        layers = detect(build(self, steam_deck()), {}).layers()
        self.assertEqual((layers.get(Layer.FLATPAK), layers.get(Layer.BOX)), (UNKNOWN, UNKNOWN))


class InterfaceTest(MachineCase):
    def test_reading_changes_nothing(self):
        for files in (steam_deck(), linux_pc()):
            root = build(self, files)
            before = snapshot(root)
            platform = detect(root, ENVIRON)
            self.assertEqual(set(platform.capabilities()), set(Capability))
            platform.layers()
            platform.system()
            platform.memory()
            platform.mounts()
            platform.temperatures()
            platform.batteries()
            self.assertEqual(snapshot(root), before)

    def test_real_machine(self):
        self.assertTrue(Path("/proc").is_dir(), "gvsh runs on Linux")
        self.assertEqual(set(detect().capabilities()), set(Capability))


if __name__ == "__main__":
    unittest.main()
