"""The platform context over simulated machines, and a smoke test on the real one."""

import errno
import json
import os
import re
import signal
import socket
import struct
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from gvsh.platforms import (
    Answer,
    Battery,
    Capability,
    ContainerUsage,
    FailedUnits,
    GraphicsUse,
    Kernel,
    Layer,
    Mount,
    Place,
    Pressure,
    Quota,
    ReadError,
    Reason,
    Space,
    System,
    Temperature,
    detect,
)
from gvsh.platforms import host as host_module
from gvsh.platforms.host import TEXT_BYTES, Host
from tests.machines import (
    ENVIRON,
    PROGRAM,
    SimulatedHost,
    build,
    deck_host,
    each_adapter,
    failure,
    linux_pc,
    meminfo,
    pc_host,
    podman_ps,
    podman_usage,
    pressure,
    steam_deck,
    tcp,
    units,
)

YES, NO, UNKNOWN = Answer.YES, Answer.NO, Answer.UNKNOWN
HWMON = "sys/class/hwmon"
SUPPLIES = "sys/class/power_supply"
HOSTS = "sys/class/mmc_host"
PRESSURE = "proc/pressure"
DRM = "sys/class/drm"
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
    def on(self, files, check, environ=ENVIRON, host=None):
        each_adapter(self, files, check, environ, host)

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
    def system(self, release, *expected):
        expected = System(*expected, "/etc/os-release")
        self.on({"etc/os-release": release}, lambda platform: self.assertEqual(platform.system(), expected))

    def test_deck(self):
        expected = System("steamos", "SteamOS", "3.0", "steamdeck", "20000101.1", "/etc/os-release")
        self.on(steam_deck(), lambda platform: self.assertEqual(platform.system(), expected))

    def test_fallback_comments_and_no_version(self):
        expected = System("example", "Example Linux", None, None, None, "/usr/lib/os-release")
        self.on(linux_pc(), lambda platform: self.assertEqual(platform.system(), expected))

    def test_quoting(self):
        release = "  # comment\n\nPRETTY_NAME=\"A \\\"quoted\\\" name #1\"\nID='ex'\nVERSION_ID=\n"
        self.system(release, "ex", 'A "quoted" name #1', "", None, None)
        # In double quotes a backslash escapes $ ` " and itself, and stays before anything else.
        release = "ID=a\\-b'c'\nPRETTY_NAME=\"\\$5 \\`x\\` \\\\ \\n\"\nVERSION_ID='\\$1'\n"
        self.system(release, "a-bc", "$5 `x` \\ \\n", "\\$1", None, None)

    def test_defaults(self):
        self.system("NAME=Plain\n", "linux", "Plain", None, None, None)
        self.system("", "linux", "Linux", None, None, None)
        self.system("ID=\n", "linux", "Linux", None, None, None)

    def test_etc_wins(self):
        files = {"etc/os-release": "ID=etc\n", "usr/lib/os-release": "ID=usr\n"}
        self.on(files, lambda platform: self.assertEqual(platform.system().id, "etc"))

    def test_malformed_lines(self):
        for line in ('ID="open', "ID='open", "ID=end\\", "ID=two words", "no assignment", "=value", "BAD KEY=1"):
            with self.subTest(line):
                files = {"etc/os-release": f"ID=x\n{line}\n"}
                self.on(files, lambda p: self.assertFails(p.system, "/etc/os-release", Reason.MALFORMED))

    def test_kernel(self):
        source = "/proc/sys/kernel/osrelease"
        self.on(steam_deck(), lambda p: self.assertEqual(p.kernel(), Kernel("6.0.0-valve1-neptune", source)))
        self.on({}, lambda p: self.assertFails(
            p.kernel, "/proc/sys/kernel/osrelease", Reason.MISSING))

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


def stall(resource, some, full=None):
    return Pressure(resource, some, full, f"/{PRESSURE}/{resource}")


class PressureTest(MachineCase):
    def pressure(self, files, items, failures=()):
        def check(platform):
            listing = platform.pressure()
            self.assertEqual(listing.items, items)
            self.assertEqual(problems(listing), list(failures))

        self.on(files, check)

    def test_both_machines(self):
        self.pressure(steam_deck(), (
            stall("cpu", 9000000, 0), stall("io", 4000000, 3000000), stall("memory", 200000, 100000),
        ))
        self.pressure(linux_pc(), (stall("cpu", 5000), stall("io", 700, 600), stall("memory", 0, 0)))

    def test_kernel_without_psi(self):
        self.pressure({"proc": None}, ())

    def test_no_proc_is_not_a_kernel_without_psi(self):
        missing = [(f"/{PRESSURE}/{name}", Reason.MISSING) for name in ("cpu", "io", "memory")]
        self.pressure({}, (), missing)

    def test_psi_off(self):
        with mock.patch.object(Path, "read_bytes", side_effect=failure(errno.EOPNOTSUPP)):
            self.pressure({f"{PRESSURE}/{name}": "" for name in ("cpu", "io", "memory")}, ())

    def test_read_that_fails_otherwise(self):
        failed = [(f"/{PRESSURE}/{name}", Reason.FAILED) for name in ("cpu", "io", "memory")]
        with mock.patch.object(Path, "read_bytes", side_effect=failure(errno.EIO)):
            self.pressure({f"{PRESSURE}/{name}": "" for name in ("cpu", "io", "memory")}, (), failed)

    def test_one_missing_file_does_not_hide_the_rest(self):
        files = {f"{PRESSURE}/cpu": pressure(1), f"{PRESSURE}/memory": pressure(2)}
        self.pressure(files, (stall("cpu", 1), stall("memory", 2)), [(f"/{PRESSURE}/io", Reason.MISSING)])

    def test_largest_counter(self):
        files = {f"{PRESSURE}/{name}": pressure(2**64 - 1) for name in ("cpu", "io", "memory")}
        self.pressure(files, tuple(stall(name, 2**64 - 1) for name in ("cpu", "io", "memory")))

    def test_not_understood(self):
        good = pressure(10, 5)
        cases = {
            "empty": "",
            "cut in the middle of a line": good[:20],
            "cut in the last number": pressure(10, 12345)[:-3],
            "not a number": good.replace("total=10", "total=x"),
            "negative": good.replace("total=10", "total=-10"),
            "too large for the counter": good.replace("total=10", f"total={2**64}"),
            "endless number": good.replace("total=10", "total=" + "9" * 5000),
            "no some line": pressure(10, 5).split("\n", 1)[1],
            "repeated line": pressure(10) * 2,
            "another line": good + "other\n",
        }
        for label, content in cases.items():
            with self.subTest(label):
                files = {f"{PRESSURE}/{name}": pressure(1) for name in ("io", "memory")}
                files[f"{PRESSURE}/cpu"] = content
                self.pressure(
                    files, (stall("io", 1), stall("memory", 1)), [(f"/{PRESSURE}/cpu", Reason.MALFORMED)]
                )

    @NOT_ROOT
    def test_denied(self):
        root = build(self, linux_pc())
        self.locked(root, f"{PRESSURE}/io")
        listing = detect(root, ENVIRON).pressure()
        self.assertEqual([item.resource for item in listing.items], ["cpu", "memory"])
        self.assertEqual(problems(listing), [(f"/{PRESSURE}/io", Reason.DENIED)])


def busy(card, percent):
    return GraphicsUse(card, percent, f"/{DRM}/{card}/device/gpu_busy_percent")


def gpu(card, content):
    return {f"{DRM}/{card}/device/gpu_busy_percent": content}


class GraphicsUseTest(MachineCase):
    def graphics(self, files, items, failures=()):
        def check(platform):
            listing = platform.graphics_use()
            self.assertEqual(listing.items, items)
            self.assertEqual(problems(listing), list(failures))

        self.on(files, check)

    def test_both_machines(self):
        self.graphics(steam_deck(), (busy("card0", 37),))
        self.graphics(linux_pc(), ())

    def test_no_gpu(self):
        self.graphics({"sys/class": None}, ())
        self.graphics({DRM: None}, ())

    def test_no_sys_is_not_no_gpu(self):
        self.graphics({}, (), [("/sys/class", Reason.MISSING)])

    def test_several_in_natural_order_without_connectors(self):
        files = {**gpu("card10", "100\n"), **gpu("card2", "0\n"), **gpu("card0-DP-1", "50\n")}
        files[f"{DRM}/card1/device"] = None
        self.graphics(files, (busy("card2", 0), busy("card10", 100)))

    def test_not_a_percentage(self):
        for content in ("-1\n", "101\n", "99999999999999999999\n", "busy\n", ""):
            with self.subTest(content=content):
                files = {**gpu("card0", content), **gpu("card1", "5\n")}
                source = f"/{DRM}/card0/device/gpu_busy_percent"
                self.graphics(files, (busy("card1", 5),), [(source, Reason.MALFORMED)])

    def test_suspended(self):
        with mock.patch.object(Path, "read_bytes", side_effect=failure(errno.EBUSY)):
            self.graphics(gpu("card0", ""), (), [(f"/{DRM}/card0/device/gpu_busy_percent", Reason.FAILED)])

    @NOT_ROOT
    def test_denied(self):
        root = build(self, steam_deck())
        self.locked(root, f"{DRM}/card0/device/gpu_busy_percent")
        listing = detect(root, ENVIRON).graphics_use()
        self.assertEqual(listing.items, ())
        self.assertEqual(problems(listing), [(f"/{DRM}/card0/device/gpu_busy_percent", Reason.DENIED)])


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
        # The second /a covers the first one.
        self.mounts(text, (
            Mount("/b", "/dev/b", "ext4", "8:2", "/", True),
            Mount("/a", "/dev/c", "ext4", "8:3", "/", True),
        ))

    def visible(self, text, expected):
        """The sources of the mounts that are visible."""
        self.on({"proc/self/mountinfo": text}, lambda p: self.assertEqual([m.source for m in p.mounts()], expected))

    def test_mounted_over_a_parent_directory(self):
        text = (
            "1 0 8:1 / / rw - ext4 /dev/root rw\n"
            "2 1 8:2 / /mnt/data rw - ext4 /dev/below rw\n"
            "3 1 0:3 / /mnt rw - tmpfs over rw\n"
        )
        self.visible(text, ["/dev/root", "over"])

    def test_root_listed_after_what_is_on_it(self):
        text = (
            "25 31 0:2 / /proc rw - proc proc rw\n"
            "26 31 8:2 / /home rw - ext4 /dev/home rw\n"
            "31 2 8:1 / / rw - ext4 /dev/root rw\n"
        )
        self.visible(text, ["proc", "/dev/home", "/dev/root"])

    def test_stacked_on_one_target(self):
        root = "1 1 8:1 / / rw - ext4 /dev/root rw\n"
        below, above = "2 1 8:2 / /x rw - ext4 /dev/below rw\n", "3 2 8:3 / /x rw - ext4 /dev/above rw\n"
        for label, text in (("in order", below + above), ("out of order", above + below)):
            with self.subTest(label):
                self.visible(root + text, ["/dev/root", "/dev/above"])

    def test_escapes_and_bytes(self):
        raw = b"/x\xff".decode("utf-8", "surrogateescape")
        text = f"1 0 8:1 /s\\040t /m/a\\040b\\011c\\012d\\134040\u00f1\u00a0\u2028 rw - ext4 {raw}\\040y rw\n"
        self.mounts(text, (Mount("/m/a b\tc\nd\\040\u00f1\u00a0\u2028", raw + " y", "ext4", "8:1", "/s t", False),))

    def test_failures(self):
        line = "8:1 / /a rw - ext4 /dev/a rw\n"
        texts = ["1 0 8:1 / /a rw ext4 /dev/a rw\n", "1 0 8:1 / /a rw - ext4\n", "rubbish\n"]
        for text in texts + [f"x 0 {line}", f"1 -1 {line}"]:
            with self.subTest(text=text):
                self.on({"proc/self/mountinfo": text}, lambda p: self.assertFails(
                    p.mounts, "/proc/self/mountinfo", Reason.MALFORMED))
        self.on({}, lambda p: self.assertFails(p.mounts, "/proc/self/mountinfo", Reason.MISSING))


class SpaceTest(MachineCase):
    def targets(self, text, expected):
        """The disks of a machine with these mounts, where every target can be asked."""
        targets = {line.split(" ")[4] for line in text.splitlines()} | {"/"}
        host = SimulatedHost(dict.fromkeys(targets, (9, 5, 4, 0, 0)))
        self.on({"proc/self/mountinfo": text}, lambda p: self.assertEqual(
            [space.target for space in p.disks().items], expected), host=host)

    def test_deck(self):
        def check(platform):
            listing = platform.disks()
            self.assertEqual(listing.problems, ())
            # Neither the automount nor the second mount of /home's disk.
            self.assertEqual(listing.items, (
                Space("/", 1000 * 4096, 700 * 4096, 200 * 4096, 0, 0, True),
                Space("/home", 50000 * 4096, 39000 * 4096, 10000 * 4096, 4000, 3000, False),
                Space("/run/media/user/card", 30000 * 4096, 10000 * 4096, 20000 * 4096, 2000, 1900, False),
            ))

        self.on(steam_deck(), check, host=deck_host())

    def test_what_counts_as_a_disk(self):
        root = "1 0 0:9 / / rw - overlay overlay rw\n"
        cases = [
            ("tmpfs", "2 1 0:3 / /x rw - tmpfs tmpfs rw\n", ["/"]),
            ("network", "2 1 0:3 / /x rw - nfs4 server:/dev/x rw\n", ["/"]),
            ("image", "2 1 7:0 / /x ro - squashfs /dev/loop0 ro\n", ["/"]),
            ("erofs image", "2 1 7:0 / /x ro - erofs /dev/loop0 ro\n", ["/"]),
            ("disc image", "2 1 7:0 / /x ro - iso9660 /dev/loop0 ro\n", ["/"]),
            ("fuse without a subtype", "2 1 0:3 / /x rw - fuse /dev/fuse rw\n", ["/"]),
            ("zfs dataset", "2 1 0:3 / /home rw - zfs tank/home rw\n", ["/", "/home"]),
            ("program in fuse", "2 1 0:3 / /x ro - fuse.snapfuse /dev/fuse ro\n", ["/"]),
            ("disk in fuse", "2 1 8:1 / /x rw - fuseblk /dev/sda1 rw\n", ["/", "/x"]),
            ("read-only disk", "2 1 8:1 / /x ro - ext4 /dev/sda1 ro\n", ["/", "/x"]),
            ("covered automount", "2 1 0:4 / /x rw - autofs a rw\n3 2 8:1 / /x rw - vfat /dev/a rw\n", ["/", "/x"]),
            ("covered disk", "2 1 8:1 / /x rw - vfat /dev/a rw\n3 2 0:4 / /x rw - tmpfs t rw\n", ["/"]),
            ("whole before part", "2 1 8:1 /d /x rw - ext4 /dev/a rw\n3 1 8:1 / /y rw - ext4 /dev/a rw\n", ["/", "/y"]),
        ]
        for label, text, expected in cases:
            with self.subTest(label):
                self.targets(root + text, expected)

    def test_root_always_and_once(self):
        self.targets("2 1 8:1 / /x rw - ext4 /dev/sda1 rw\n", ["/", "/x"])
        self.targets(
            "2 1 0:20 /@home /home rw - btrfs /dev/a rw\n1 0 0:20 /@ / rw - btrfs /dev/a rw\n", ["/"])

    def test_read_only_only_if_every_mount_is(self):
        root = "1 0 8:1 / / {} - ext4 /dev/a rw\n"
        home = "2 1 8:1 /home /home {} - ext4 /dev/a rw\n"
        size = (9, 5, 4, 0, 0)
        cases = [
            # (options of /, options of /home, targets that statvfs calls read-only): read-only
            (("ro", "rw", ("/",)), False),
            (("rw", "ro", ()), False),
            (("ro", "ro", ()), True),
        ]
        for (first, second, flagged), expected in cases:
            with self.subTest(root=first, home=second):
                files = {"proc/self/mountinfo": root.format(first) + home.format(second)}
                host = SimulatedHost({"/": size, "/home": size}, read_only=flagged)
                self.on(files, lambda p: self.assertEqual(
                    [(space.target, space.read_only) for space in p.disks().items], [("/", expected)]), host=host)

    def test_statvfs_says_what_no_mount_does(self):
        size = (9, 5, 4, 0, 0)
        host = SimulatedHost({"/": size, "/x": size, "/tmp": size}, read_only=("/", "/tmp"))
        files = {"proc/self/mountinfo": "2 1 8:1 / /x rw - ext4 /dev/a rw\n"}

        def check(platform):
            self.assertEqual([(s.target, s.read_only) for s in platform.disks().items], [("/", True), ("/x", False)])
            self.assertTrue(platform.temporary().read_only)

        self.on(files, check, host=host)

    def test_a_disk_answers_at_any_of_its_targets(self):
        files = {"proc/self/mountinfo": (
            "1 0 0:9 / / rw - overlay overlay rw\n"
            "2 1 8:1 /d /y rw - ext4 /dev/a rw\n"
            "3 1 8:1 / /x rw - ext4 /dev/a rw\n"
        )}
        size = (9, 5, 4, 0, 0)
        cases = [
            ("the second answers", {"/": size, "/x": failure(errno.EACCES), "/y": size}, ["/", "/y"], []),
            ("none does", {"/": size, "/x": failure(errno.EACCES)}, ["/"], [("/x", Reason.DENIED)]),
        ]
        for label, spaces, targets, failures in cases:
            with self.subTest(label):

                def check(platform):
                    listing = platform.disks()
                    self.assertEqual([space.target for space in listing.items], targets)
                    self.assertEqual(problems(listing), failures)

                self.on(files, check, host=SimulatedHost(spaces))

    def test_one_failure_does_not_hide_the_rest(self):
        host = deck_host()
        host.spaces["/home"] = failure(errno.EACCES)
        del host.spaces["/run/media/user/card"]

        def check(platform):
            listing = platform.disks()
            self.assertEqual([space.target for space in listing.items], ["/"])
            self.assertEqual(problems(listing), [
                ("/home", Reason.DENIED), ("/run/media/user/card", Reason.MISSING)])

        self.on(steam_deck(), check, host=host)

    def test_no_mounts(self):
        self.on({}, lambda p: self.assertFails(p.disks, "/proc/self/mountinfo", Reason.MISSING))

    def test_temporary(self):
        def check(platform):
            self.assertEqual(platform.temporary(), Space("/tmp", 2000 * 4096, 500 * 4096, 1500 * 4096, 900, 800, False))
            self.assertEqual(platform.temporary_quota(), Quota("/tmp", 6000000, 2048000))

        self.on(steam_deck(), check, host=deck_host())
        self.on(linux_pc(), lambda p: self.assertIsNone(p.temporary_quota()), host=pc_host())
        denied = SimulatedHost(quota=failure(errno.EPERM))
        self.on({}, lambda p: self.assertFails(p.temporary, "/tmp", Reason.MISSING), host=denied)
        self.on({}, lambda p: self.assertFails(p.temporary_quota, "/tmp", Reason.DENIED), host=denied)


class HomeTest(MachineCase):
    def test_without_links(self):
        root = build(self, {"var/home/user": None})
        (root / "home").symlink_to("var/home")
        self.assertEqual(detect(root, ENVIRON).home(), "/var/home/user")
        self.assertEqual(detect(root, {"HOME": "/home/user/"}).home(), "/var/home/user")
        self.assertEqual(detect(root, {"HOME": "/"}).home(), "/")

    def test_nowhere(self):
        for environ in ({}, {"HOME": ""}, {"HOME": "user"}):
            with self.subTest(environ), self.assertRaises(ReadError) as raised:
                detect(build(self, {}), environ).home()
            self.assertEqual((raised.exception.source, raised.exception.reason), ("HOME", Reason.MISSING))


class FolderTest(MachineCase):
    def test_what_is_right_inside(self):
        root = build(self, {"a/one": "12345", "a/two": "123", "a/inside/deep": "1234567", "b/other": "1"})
        (root / "a/link").symlink_to("../b")
        (root / "a/file-link").symlink_to("one")
        os.link(root / "a/two", root / "b/two")
        folder = detect(root, ENVIRON, SimulatedHost()).folder("/a")
        info = (root / "a/two").stat()
        # Of a link counts what itself takes, not what it points to.
        links = len("../b") + len("one")
        self.assertEqual((folder.size, folder.unread), (5 + links, 0))
        self.assertEqual(folder.folders, ("inside",))
        self.assertEqual(sorted(folder.files), ["one", "two"])
        self.assertEqual(folder.links, (((info.st_dev, info.st_ino), 3),))

    def test_not_a_directory(self):
        root = build(self, {"a/one": "1"})
        (root / "link").symlink_to("a")
        for path in ("/a/one", "/link", "/not-there"):
            with self.subTest(path), self.assertRaises(ReadError) as raised:
                detect(root, ENVIRON, SimulatedHost()).folder(path)
            self.assertEqual((raised.exception.source, raised.exception.reason), (path, Reason.MISSING))

    @NOT_ROOT
    def test_denied(self):
        root = build(self, {"a/one": "1"})
        (root / "a").chmod(0)
        self.addCleanup((root / "a").chmod, 0o755)
        with self.assertRaises(ReadError) as raised:
            detect(root, ENVIRON, SimulatedHost()).folder("/a")
        self.assertIs(raised.exception.reason, Reason.DENIED)

    def test_blocks_and_not_length(self):
        """A file with a hole takes less than its length."""
        root = build(self, {"a": None})
        with open(root / "a/hole", "wb") as file:
            file.truncate(50_000_000)
        self.assertLess(Host(root).folder(root / "a").size, 1_000_000)


class TextTest(MachineCase):
    """What others left where a small text file is looked for."""

    def setUp(self):
        self.root = build(self, {"a/text": "caf\udce9\n"})
        self.platform = detect(self.root, ENVIRON, SimulatedHost())

        def give_up(*_):
            raise AssertionError("still waiting")

        self.addCleanup(signal.signal, signal.SIGALRM, signal.signal(signal.SIGALRM, give_up))
        self.addCleanup(signal.setitimer, signal.ITIMER_REAL, 0)
        signal.setitimer(signal.ITIMER_REAL, 5)

    def test_regular(self):
        (self.root / "a/link").symlink_to("text")
        for path in ("/a/text", "/a/link"):
            self.assertEqual(self.platform.text(path), "caf\udce9\n")
        self.assertFails(lambda: self.platform.text("/a/none"), "/a/none", Reason.MISSING)
        self.assertFails(lambda: self.platform.text("/a"), "/a", Reason.FAILED)

    def test_pipe(self):
        os.mkfifo(self.root / "a/pipe")
        self.assertFails(lambda: self.platform.text("/a/pipe"), "/a/pipe", Reason.FAILED)

    def test_socket(self):
        with socket.socket(socket.AF_UNIX) as server:
            server.bind(str(self.root / "a/socket"))
            self.assertFails(lambda: self.platform.text("/a/socket"), "/a/socket", Reason.FAILED)

    def test_device(self):
        (self.root / "a/device").symlink_to("/dev/null")
        self.assertFails(lambda: self.platform.text("/a/device"), "/a/device", Reason.FAILED)

    def test_too_big(self):
        """Not cut: half a file says something else."""
        for name, size in (("fits", TEXT_BYTES), ("big", TEXT_BYTES + 1)):
            with open(self.root / name, "wb") as file:
                file.truncate(size)
        self.assertEqual(len(self.platform.text("/fits")), TEXT_BYTES)
        self.assertFails(lambda: self.platform.text("/big"), "/big", Reason.FAILED)

    def test_a_name_that_cannot_be(self):
        for path in ("/a\0b/.git/config", "/a/\ud800"):
            with self.subTest(repr(path)):
                self.assertFails(lambda path=path: self.platform.text(path), path, Reason.MISSING)

    def test_the_kernel_files_have_no_limit(self):
        line = "{0} 1 0:{0} / /mnt/{0} rw - tmpfs tmpfs rw\n"
        count = TEXT_BYTES // 30
        text = "".join(line.format(number) for number in range(2, count + 2))
        self.assertGreater(len(text), TEXT_BYTES)
        self.on({"proc/self/mountinfo": text}, lambda p: self.assertEqual(len(p.mounts()), count))


class CardTest(MachineCase):
    def slots(self, files, expected, faults=()):
        def check(platform):
            listing = platform.unmounted_cards()
            self.assertEqual((listing.items, tuple(problems(listing))), (tuple(expected), tuple(faults)))

        self.on(files, check)

    def test_mounted(self):
        self.slots(steam_deck(), [])
        self.slots(linux_pc(), [])

    def test_not_mounted(self):
        files = steam_deck()
        files["proc/self/mountinfo"] = "25 1 259:5 / / rw - ext4 /dev/nvme0n1p5 rw\n"
        self.slots(files, ["mmc0"])

    def test_another_disk_with_a_longer_name(self):
        files = steam_deck()
        files["proc/self/mountinfo"] = "25 1 179:9 / / rw - ext4 /dev/mmcblk01p1 rw\n"
        self.slots(files, ["mmc0"])

    def test_empty_slot_and_built_in_storage(self):
        files = {**linux_pc(), f"{HOSTS}/mmc0": None, f"{HOSTS}/mmc1/mmc1:0001/type": "MMC\n"}
        self.slots(files, ["mmc0"])

    def test_unreadable(self):
        files = {**linux_pc(), f"{HOSTS}/mmc0/mmc0:0001/block": None}
        self.slots(files, [], [(f"/{HOSTS}/mmc0/mmc0:0001/type", Reason.MISSING)])


class ContainerUsageTest(MachineCase):
    ASKED = "podman system df --format json"
    STORAGE = "home/user/.local/share/containers/storage"
    ALIVE = "run/user/1000/libpod/tmp/alive"

    def usage(self, output, without=(), environ=ENVIRON):
        """The listing and the commands that were run, with each adapter, on a Deck without some of its files."""
        files = {name: content for name, content in steam_deck().items() if name not in without}
        files[self.STORAGE] = None
        host = SimulatedHost(podman=output)
        found = []
        self.on(files, lambda platform: found.append(platform.container_usage()), environ, host)
        self.assertEqual(found[0].items, found[1].items)
        return found[0], host.asked

    def test_by_kind(self):
        listing, _ = self.usage(podman_usage(images=(12, 3, 6000, 5000), volumes=(1, 1, 30, 0)))
        self.assertEqual(listing.items, (
            ContainerUsage("podman", "images", 12, 3, 6000, 5000),
            ContainerUsage("podman", "containers", 0, 0, 0, 0),
            ContainerUsage("podman", "volumes", 1, 1, 30, 0),
        ))
        self.assertEqual(listing.problems, ())

    def test_not_asked_if_it_keeps_nothing_or_is_not_there(self):
        """Asking would create its database."""
        for name in (f"{self.STORAGE}/db.sql", "usr/bin/podman"):
            with self.subTest(without=name):
                listing, asked = self.usage(podman_usage(), without=(name,))
                self.assertEqual((listing.items, listing.problems, asked), ((), (), []))

    def test_not_asked_if_it_would_be_its_first_use_since_the_boot(self):
        """Asking would refresh its database and leave a process running."""
        no_runtime = {name: value for name, value in ENVIRON.items() if name != "XDG_RUNTIME_DIR"}
        for without, environ, source in (
            ((self.ALIVE,), ENVIRON, f"/{self.ALIVE}"),
            ((), no_runtime, "XDG_RUNTIME_DIR"),
            ((), {**ENVIRON, "XDG_RUNTIME_DIR": "run/user/1000"}, "XDG_RUNTIME_DIR"),
        ):
            with self.subTest(source, environ=environ):
                listing, asked = self.usage(podman_usage(), without, environ)
                self.assertEqual((listing.items, problems(listing), asked), ((), [(source, Reason.MISSING)], []))

    def test_nowhere_to_look_for_podman(self):
        listing, asked = self.usage(podman_usage(), environ={**ENVIRON, "PATH": ""})
        self.assertEqual((listing.items, problems(listing), asked), ((), [("PATH", Reason.MISSING)], []))

    @NOT_ROOT
    def test_denied(self):
        for name, source, reason in (
            (self.STORAGE, f"/{self.STORAGE}/db.sql", Reason.DENIED),
            ("usr/bin", "PATH", Reason.FAILED),
            ("run/user/1000", f"/{self.ALIVE}", Reason.DENIED),
        ):
            with self.subTest(name):
                root = build(self, steam_deck())
                self.locked(root, name)
                host = SimulatedHost(podman=podman_usage())
                listing = detect(root, ENVIRON, host).container_usage()
                self.assertEqual((listing.items, problems(listing), host.asked), ((), [(source, reason)], []))

    def test_failures(self):
        cases = [
            (failure(errno.ETIMEDOUT), Reason.FAILED),
            ("not json", Reason.MALFORMED),
            ('{"Type": "Images"}', Reason.MALFORMED),
            ('[{"Type": "Pods", "Total": 1, "Active": 1, "RawSize": 1, "RawReclaimable": 1}]', Reason.MALFORMED),
            ('[{"Type": "Images"}]', Reason.MALFORMED),
        ]
        entry = {"Type": "Images", "Total": 1, "Active": 1, "RawSize": 1, "RawReclaimable": 1}
        for key in ("Total", "Active", "RawSize", "RawReclaimable"):
            for value in (-200, 1.5, True, "1", None, float("inf"), float("nan")):
                cases.append((json.dumps([{**entry, key: value}]), Reason.MALFORMED))
            # An older podman does not give them all.
            cases.append((json.dumps([{name: entry[name] for name in entry if name != key}]), Reason.MALFORMED))
        for output, reason in cases:
            with self.subTest(output):
                listing, _ = self.usage(output)
                self.assertEqual((listing.items, problems(listing)), ((), [(self.ASKED, reason)]))


class ProgramTest(MachineCase):
    PLACES = ("/home/user/.cargo/bin",)

    def program(self, files, expected, places=PLACES, environ=ENVIRON):
        self.on(files, lambda p: self.assertEqual(p.program("tool", places), expected), environ)

    def test_path_goes_before_the_places(self):
        both = {"usr/bin/tool": PROGRAM, "home/user/.cargo/bin/tool": PROGRAM}
        self.program(both, "/usr/bin/tool")
        self.program({"home/user/.cargo/bin/tool": PROGRAM}, "/home/user/.cargo/bin/tool")
        self.program({"home/user/.cargo/bin/tool": PROGRAM}, None, places=())
        self.program({"usr/bin/other": PROGRAM}, None)

    def test_only_an_executable_regular_file(self):
        for label, files in {"directory": {"usr/bin/tool": None}, "not executable": {"usr/bin/tool": "x"}}.items():
            with self.subTest(label):
                self.program(files, None)
                self.program({**files, "home/user/.cargo/bin/tool": PROGRAM}, "/home/user/.cargo/bin/tool")

    def test_relative_entries_are_not_looked_into(self):
        environ = {**ENVIRON, "PATH": "bin::."}
        files = {"bin/tool": PROGRAM, "tool": PROGRAM}
        self.program(files, None, places=("bin",), environ={**ENVIRON, "PATH": "bin:/usr/bin"})
        # Without a PATH to look into, that it is not in the places does not say that it is absent.
        self.on(files, lambda p: self.assertFails(
            lambda: p.program("tool", ("bin", "/opt")), "PATH", Reason.MISSING), environ)
        self.program({"opt/tool": PROGRAM}, "/opt/tool", places=("/opt/",), environ=environ)

    def test_nowhere_to_look(self):
        for path in ({}, {"PATH": ""}, {"PATH": "bin"}):
            with self.subTest(path):
                self.on({}, lambda p: self.assertFails(
                    lambda: p.program("tool", ("relative",)), "PATH", Reason.MISSING), path)

    def test_a_file_or_a_dangling_link_on_the_way_holds_nothing(self):
        self.program({"usr/bin": "a file"}, None, places=())
        root = build(self, {"usr/bin": None})
        (root / "card").symlink_to("not-mounted")
        platform = detect(root, {"PATH": "/card/bin"}, SimulatedHost())
        self.assertIsNone(platform.program("tool"))

    def test_link_loop_is_not_an_absence(self):
        root = build(self, {"usr/bin": None})
        (root / "loop").symlink_to("loop")
        platform = detect(root, {"PATH": "/loop:/usr/bin"}, SimulatedHost())
        self.assertFails(lambda: platform.program("tool"), "/loop/tool", Reason.FAILED)

    @NOT_ROOT
    def test_denied_directory_matters_only_if_not_found(self):
        root = build(self, {"locked/tool": PROGRAM, "usr/bin": None})
        self.locked(root, "locked")
        platform = detect(root, {"PATH": "/locked:/usr/bin"}, SimulatedHost())
        self.assertFails(lambda: platform.program("tool"), "/locked/tool", Reason.DENIED)
        (root / "usr/bin/tool").write_text("#!/bin/sh\n")
        (root / "usr/bin/tool").chmod(0o755)
        self.assertEqual(platform.program("tool"), "/usr/bin/tool")


class PlaceTest(MachineCase):
    SIZE = (10, 6, 5, 4, 3)

    def machine(self, files, *targets):
        self.root = build(self, files)
        self.host = SimulatedHost(dict.fromkeys(targets, self.SIZE))
        return detect(self.root, ENVIRON, self.host)

    def room(self, target):
        return Space(target, 40960, 16384, 20480, 4, 3, False)

    def test_there_or_its_nearest_ancestor(self):
        platform = self.machine({"data/models": None}, "/data/models", "/data", "/")
        self.assertEqual(platform.place("/data/models/"), Place("/data/models", True, self.room("/data/models")))
        self.assertEqual(platform.place("/data/other/deep"), Place("/data", False, self.room("/data")))
        self.assertEqual(platform.place("/gone"), Place("/", False, self.room("/")))

    def test_links_are_followed(self):
        platform = self.machine({"card/models": None, "base": None}, "/card/models", "/card")
        (self.root / "base/models").symlink_to("../card/models")
        (self.root / "base/card").symlink_to("../card")
        self.assertEqual(platform.place("/base/models"), Place("/card/models", True, self.room("/card/models")))
        self.assertEqual(platform.place("/base/card/new"), Place("/card", False, self.room("/card")))

    def test_up_from_where_a_link_leads(self):
        platform = self.machine({"card/models": None, "card/other": None, "base": None}, "/card/other", "/card")
        (self.root / "base/models").symlink_to("../card/models")
        self.assertEqual(platform.place("/base/models/../other"), Place("/card/other", True, self.room("/card/other")))
        self.assertEqual(platform.place("/base/models/../new"), Place("/card", False, self.room("/card")))

    def test_link_out_of_a_simulated_root_keeps_its_name(self):
        outside = tempfile.TemporaryDirectory()
        self.addCleanup(outside.cleanup)
        platform = self.machine({"base": None}, "/base/models")
        (self.root / "base/models").symlink_to(outside.name)
        self.assertEqual(platform.place("/base/models"), Place("/base/models", True, self.room("/base/models")))

    def test_link_that_leads_nowhere(self):
        platform = self.machine({"base": None}, "/base", "/")
        (self.root / "base/card").symlink_to("../run/media/card")
        for path in ("/base/card", "/base/card/models"):
            with self.subTest(path):
                self.assertFails(lambda: platform.place(path), path, Reason.MISSING)
        self.assertEqual(self.host.asked, [])

    def test_link_loop_and_files(self):
        platform = self.machine({"file": "x"}, "/")
        (self.root / "loop").symlink_to("loop")
        (self.root / "to-file").symlink_to("file")
        for path in ("/loop/models", "/file", "/file/models", "/to-file"):
            with self.subTest(path):
                self.assertFails(lambda: platform.place(path), path, Reason.FAILED)

    def test_relative(self):
        self.assertFails(lambda: self.machine({}).place("models"), "models", Reason.MISSING)

    def test_read_only_and_unanswered(self):
        root = build(self, {"data": None})
        platform = detect(root, ENVIRON, SimulatedHost({"/data": self.SIZE}, read_only=("/data",)))
        self.assertTrue(platform.place("/data").room.read_only)
        self.assertFails(lambda: platform.place("/"), "/", Reason.MISSING)

    @NOT_ROOT
    def test_denied(self):
        platform = self.machine({"locked/models": None}, "/")
        self.locked(self.root, "locked")
        self.assertFails(lambda: platform.place("/locked/models"), "/locked/models", Reason.DENIED)


class ListeningTest(MachineCase):
    def listening(self, files, port, expected):
        self.on(files, lambda p: self.assertIs(p.listening(port), expected))

    def test_both_machines(self):
        self.listening(steam_deck(), 11434, True)
        self.listening(steam_deck(), 8080, True)
        self.listening(steam_deck(), 22, False)
        # Without tcp6.
        self.listening(linux_pc(), 22, True)
        self.listening(linux_pc(), 11434, False)

    def test_only_a_listening_socket_counts(self):
        files = {"proc/net/tcp": tcp((80, "01"), (81, "06")), "proc/net/tcp6": tcp(width=32)}
        self.listening(files, 80, False)
        self.listening(files, 81, False)

    def test_tables_that_cannot_be_read(self):
        good = tcp((80, "0A"))
        first, second = "/proc/net/tcp", "/proc/net/tcp6"
        cases = [
            ("tcp absent", {"proc/net/tcp6": good}, first, Reason.MISSING),
            ("empty", {"proc/net/tcp": ""}, first, Reason.MALFORMED),
            ("without its first line", {"proc/net/tcp": good.split("\n", 1)[1]}, first, Reason.MALFORMED),
            ("cut line", {"proc/net/tcp": good + "  1: 00000000:0050\n"}, first, Reason.MALFORMED),
            ("malformed tcp6", {"proc/net/tcp": good, "proc/net/tcp6": good + "junk\n"}, second, Reason.MALFORMED),
            ("tcp6 a directory", {"proc/net/tcp": good, "proc/net/tcp6": None}, second, Reason.FAILED),
        ]
        for label, files, source, reason in cases:
            with self.subTest(label):
                self.on(files, lambda p: self.assertFails(lambda: p.listening(80), source, reason))


class BoxesTest(MachineCase):
    SOURCE = "podman ps --all --format json"
    DATABASE = "home/user/.local/share/containers/storage/db.sql"

    def files(self, *without):
        files = {"usr/bin/podman": PROGRAM, self.DATABASE: "", "run/user/1000/libpod/tmp/alive": ""}
        return {name: content for name, content in files.items() if name not in without}

    def boxes(self, files, expected, output):
        host = SimulatedHost(containers=output)
        self.on(files, lambda p: self.assertEqual(p.boxes(), expected), host=host)
        return host

    def test_names(self):
        host = self.boxes(self.files(), ("dev", "cuda"), podman_ps("dev", "cuda"))
        self.assertEqual(host.asked, [self.SOURCE] * 2)
        self.boxes(self.files(), (), "[]")

    def test_without_podman_or_anything_kept_it_is_not_asked(self):
        for without in ("usr/bin/podman", self.DATABASE):
            with self.subTest(without):
                self.assertEqual(self.boxes(self.files(without), (), failure(errno.EIO)).asked, [])

    def test_not_used_since_the_boot_is_not_asked(self):
        host = SimulatedHost(containers=podman_ps("dev"))
        source = "/run/user/1000/libpod/tmp/alive"
        self.on(self.files(source[1:]), lambda p: self.assertFails(p.boxes, source, Reason.MISSING), host=host)
        self.assertEqual(host.asked, [])

    def test_answers_that_cannot_be_read(self):
        outputs = [failure(errno.EIO), "not json", "{}", '""', "null", "[1]", '[{"Id": "a"}]', '[{"Names": [1]}]',
                   '[{"Names": "dev"}]', '[{"Names": {"dev": 1}}]']
        for output in outputs:
            with self.subTest(output=str(output)):
                reason = Reason.FAILED if isinstance(output, OSError) else Reason.MALFORMED
                self.on(self.files(), lambda p: self.assertFails(p.boxes, self.SOURCE, reason),
                        host=SimulatedHost(containers=output))

    def test_no_home(self):
        self.on(self.files(), lambda p: self.assertFails(p.boxes, "HOME", Reason.MISSING), environ={"PATH": "/usr/bin"})


class FailedUnitsTest(MachineCase):
    SYSTEM = "systemctl list-units --failed --output=json --no-pager"
    USER = "systemctl --user list-units --failed --output=json --no-pager"

    def test_both_managers(self):
        def check(platform):
            listing = platform.failed_units()
            self.assertEqual(listing.problems, ())
            self.assertEqual(listing.items, (
                FailedUnits("system", ("example.service",), self.SYSTEM),
                FailedUnits("user", (), self.USER),
            ))

        self.on(steam_deck(), check, host=deck_host())

    def test_one_failure_does_not_hide_the_other(self):
        cases = [(failure(errno.EIO), Reason.FAILED), (failure(errno.ENOENT), Reason.MISSING)]
        cases += [(text, Reason.MALFORMED) for text in ("", "no units\n", "7", "[7]", "[{}]", '[{"unit": 7}]')]
        for answer, reason in cases:
            with self.subTest(answer=answer):
                host = SimulatedHost(failed={"system": answer, "user": units("a.service", "b.mount")})

                def check(platform):
                    listing = platform.failed_units()
                    self.assertEqual(listing.items, (FailedUnits("user", ("a.service", "b.mount"), self.USER),))
                    self.assertEqual(problems(listing), [(self.SYSTEM, reason)])

                self.on({}, check, host=host)


class HostTest(unittest.TestCase):
    """The real host, on what any machine has."""

    def quota(self, *replies):
        """Host.quota where the kernel gives these (errno, hard, soft, used) one after another."""
        pending = list(replies)

        def call(descriptor, uid, answer):
            number, hard, soft, used = pending.pop(0)
            struct.pack_into("=3Q", answer, 0, hard, soft, used)
            return number

        with mock.patch.object(host_module, "_quotactl_fd", call):
            quota = Host().quota("/")
        self.assertEqual(pending, [])
        return quota

    def test_quota(self):
        self.assertEqual(self.quota((0, 10, 5, 700)), (10240, 700))
        self.assertEqual(self.quota((0, 0, 5, 700)), (5120, 700))
        self.assertIsNone(self.quota((0, 0, 0, 700)))
        self.assertIsNone(self.quota((errno.ESRCH, 0, 0, 0)))

    def test_filesystem_without_quotas_against_kernel_without_the_call(self):
        self.assertIsNone(self.quota((errno.ENOSYS, 0, 0, 0), (errno.EBADF, 0, 0, 0)))
        with self.assertRaises(OSError) as raised:
            self.quota((errno.ENOSYS, 0, 0, 0), (errno.ENOSYS, 0, 0, 0))
        self.assertEqual(raised.exception.errno, errno.ENOSYS)
        with self.assertRaises(PermissionError):
            self.quota((errno.EPERM, 0, 0, 0))

    def test_paths_are_under_the_root(self):
        case = Path(__file__).resolve().parent
        self.assertGreater(Host(case).space("/").f_blocks, 0)
        for call in (Host(case).space, Host(case).quota):
            with self.assertRaises(FileNotFoundError):
                call("/not-there")

    def test_run(self):
        python = (sys.executable, "-B", "-c")
        self.assertEqual(Host().run(*python, "print('hello')"), "hello\n")
        with self.assertRaisesRegex(OSError, "exit status 3"):
            Host().run(*python, "raise SystemExit(3)")
        with self.assertRaises(FileNotFoundError):
            Host().run("gvsh-no-such-program")
        with mock.patch.object(host_module, "COMMAND_SECONDS", 0.2), self.assertRaisesRegex(OSError, "timed out"):
            Host().run(*python, "import time; time.sleep(30)")


class CommandTest(unittest.TestCase):
    """Nothing that a command started outlives it when it is given up."""

    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.note = Path(directory.name) / "pid"
        self.dead = False
        self.addCleanup(self.kill_survivor)
        # A shell that leaves its grandchild's pid in the note and waits for it.
        self.command = ("/bin/sh", "-c", 'sleep 30 & echo $! > "$0"; wait', str(self.note))

    def pid(self):
        text = self.note.read_text() if self.note.exists() else ""
        return int(text) if text.endswith("\n") else None

    def kill_survivor(self):
        if not self.dead and self.pid() is not None and self.alive(self.pid()):
            os.kill(self.pid(), signal.SIGKILL)

    @staticmethod
    def alive(pid):
        try:
            state = Path(f"/proc/{pid}/stat").read_text().rpartition(")")[2].split()[0]
        except (FileNotFoundError, ProcessLookupError):
            return False
        return state not in ("Z", "X")

    def assertGrandchildDies(self):
        deadline = time.monotonic() + 2
        while self.alive(self.pid()) and time.monotonic() < deadline:
            time.sleep(0.01)
        self.assertFalse(self.alive(self.pid()), "the grandchild is still running")
        self.dead = True

    def test_timeout(self):
        with mock.patch.object(host_module, "COMMAND_SECONDS", 1), self.assertRaisesRegex(OSError, "timed out"):
            Host().run(*self.command)
        self.assertGrandchildDies()

    def test_interrupted(self):
        def interrupt(process, *args, **kwargs):
            deadline = time.monotonic() + 5
            while self.pid() is None and time.monotonic() < deadline:
                time.sleep(0.01)
            raise KeyboardInterrupt

        with mock.patch.object(subprocess.Popen, "communicate", interrupt), self.assertRaises(KeyboardInterrupt):
            Host().run(*self.command)
        self.assertGrandchildDies()


def options_of_tmp():
    """The options of the visible /tmp mount, none if /tmp is not a mount."""
    lines = [line.split(" ") for line in Path("/proc/self/mountinfo").read_text(errors="replace").split("\n")]
    stack = [fields for fields in lines if fields[4:5] == ["/tmp"]]
    covered = {fields[1] for fields in stack}
    return [option for fields in stack if fields[0] not in covered for option in f"{fields[5]},{fields[-1]}".split(",")]


class RealMachineTest(unittest.TestCase):
    """What only the running machine can show: that the calls and commands used are the right ones."""

    def test_quota(self):
        if any(Path(mark).exists() for mark in ("/.dockerenv", "/run/.containerenv")):
            self.skipTest("a container may forbid quotactl_fd")
        if tuple(map(int, re.match(r"(\d+)\.(\d+)", os.uname().release).groups())) < (5, 14):
            self.skipTest("quotactl_fd needs Linux 5.14")
        quota = Host().quota("/tmp")
        if "usrquota" in options_of_tmp():
            self.assertIsNotNone(quota)
            limit, used = quota
            self.assertGreater(limit, 0)
            self.assertGreaterEqual(used, 0)

    @unittest.skipUnless(os.path.isdir("/run/systemd/system"), "systemd is not running")
    def test_failed_units(self):
        self.assertIn("system", [item.manager for item in detect().failed_units().items])


class TemperatureTest(MachineCase):
    def test_deck(self):
        def check(platform):
            listing = platform.temperatures()
            self.assertEqual(listing.problems, ())
            self.assertEqual(listing.items, (
                Temperature("acpitz", "temp1", 45.0, 105.0, f"/{HWMON}/hwmon0/temp1_input"),
                Temperature("nvme", "Composite", 38.85, 84.85, f"/{HWMON}/hwmon1/temp1_input"),
                Temperature("amdgpu", "edge", 50.0, None, f"/{HWMON}/hwmon2/temp1_input"),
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
            self.assertEqual(listing.items, (Temperature("a", "temp3", 3.0, None, f"/{HWMON}/hwmon0/temp3_input"),))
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
            self.assertEqual(listing.items, (Temperature("a", "temp2", 3.0, None, f"/{HWMON}/hwmon0/temp2_input"),))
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
        self.batteries(steam_deck(), (Battery("BAT1", "Discharging", 80, 90.0, f"/{SUPPLIES}/BAT1"),))

    def test_energy_and_system_scope(self):
        files = supply(type="Battery", scope="System", status="Full", energy_full="30", energy_full_design="40")
        self.batteries(files, (Battery("BAT0", "Full", None, 75.0, f"/{SUPPLIES}/BAT0"),))

    def test_no_health(self):
        base = dict(type="Battery", status="Full", capacity="1")
        for extra in ({}, {"charge_full": "5", "charge_full_design": "0"}, {"charge_full": "5"}):
            with self.subTest(extra=extra):
                self.batteries(supply(**base, **extra), (Battery("BAT0", "Full", 1, None, f"/{SUPPLIES}/BAT0"),))

    def test_failures(self):
        files = {
            **supply("BAT0", type="Battery", capacity="many", charge_full=None, charge_full_design="5"),
            **supply("BAT1", type="Battery", scope=None, status="Full"),
            **supply("BAT2", type=None),
            **supply("BAT3", type="Battery", present="maybe", status="Full"),
        }
        base = "/sys/class/power_supply/"
        self.batteries(files, (Battery("BAT0", "", None, None, f"/{SUPPLIES}/BAT0"),), [
            (base + "BAT0/status", Reason.MISSING),
            (base + "BAT0/capacity", Reason.MALFORMED),
            (base + "BAT0/charge_full", Reason.FAILED),
            (base + "BAT1/scope", Reason.FAILED),
            (base + "BAT2/type", Reason.FAILED),
            (base + "BAT3/present", Reason.MALFORMED),
        ])

    def test_an_empty_bay_is_not_a_battery(self):
        full = dict(type="Battery", status="Full")
        self.batteries(supply(**full, present="0"), ())
        self.batteries(supply(**full, present="1"), (Battery("BAT0", "Full", None, None, f"/{SUPPLIES}/BAT0"),))
        self.capability(supply(**full, present="0"), Capability.BATTERY, NO)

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
            ("host with its other files", {f"{HOSTS}/mmc0/uevent": "", f"{HOSTS}/mmc0/power": None}, YES),
            ("eMMC and those", {f"{HOSTS}/mmc0/mmc0:0001/type": "MMC\n", f"{HOSTS}/mmc0/uevent": ""}, NO),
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
            (Capability.CONTAINERS, "docker"),
        ]
        for capability, program in cases:
            with self.subTest(program):
                self.capability({f"usr/bin/{program}": PROGRAM}, capability, YES)
                self.capability({f"usr/bin/{program}": "not executable"}, capability, NO)
                self.capability({f"usr/bin/{program}": None}, capability, NO)

    def test_distrobox_needs_an_engine(self):
        files = {"usr/bin/distrobox": PROGRAM}
        self.capability(files, Capability.CONTAINERS, NO)
        self.on(files, lambda platform: self.assertNotIn(Layer.BOX, platform.layers()))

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
        self.capability({"run/systemd": "a file\n"}, Capability.SYSTEMD, NO)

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
        for files in (steam_deck(), {**linux_pc(), "home/user": None}):
            root = build(self, files)
            before = snapshot(root)
            platform = detect(root, ENVIRON, deck_host())
            self.assertEqual(set(platform.capabilities()), set(Capability))
            platform.layers()
            platform.system()
            platform.kernel()
            platform.memory()
            platform.pressure()
            platform.graphics_use()
            platform.disks()
            platform.temporary()
            platform.temporary_quota()
            platform.failed_units()
            platform.mounts()
            platform.temperatures()
            platform.batteries()
            platform.unmounted_cards()
            platform.container_usage()
            platform.folder(platform.home())
            platform.program("rustup", (f"{platform.home()}/.cargo/bin",))
            platform.place(platform.home())
            platform.listening(11434)
            platform.boxes()
            self.assertEqual(snapshot(root), before)

    def test_real_machine(self):
        self.assertTrue(Path("/proc").is_dir(), "gvsh runs on Linux")
        platform = detect()
        self.assertEqual(set(platform.capabilities()), set(Capability))
        self.assertTrue(platform.system().name)
        self.assertTrue(platform.kernel().release)
        self.assertGreater(platform.memory().total, 0)
        self.assertEqual(platform.pressure().problems, ())
        platform.graphics_use()
        self.assertIn("/", [mount.target for mount in platform.mounts()])
        self.assertEqual(platform.disks().items[0].target, "/")
        self.assertGreater(platform.temporary().total, 0)
        platform.failed_units()
        self.assertTrue(platform.program("sh"))
        self.assertTrue(platform.place(platform.home()).exists)
        with socket.socket() as server:
            server.bind(("127.0.0.1", 0))
            server.listen()
            self.assertTrue(platform.listening(server.getsockname()[1]))


if __name__ == "__main__":
    unittest.main()
