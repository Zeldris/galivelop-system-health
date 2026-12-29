"""Simulated machines: trees of /etc, /proc, /sys and the rest under a temporary root.

Every value is made up. A machine is a dict of relative path -> text; None is a directory and Executable a program.
What a machine answers and is not in a file comes from a SimulatedHost.
"""

import errno
import json
import os
import stat
import tempfile
import unittest
from collections.abc import Callable, Mapping
from pathlib import Path
from types import SimpleNamespace

from gvsh.platforms import Platform
from gvsh.platforms.host import Host
from gvsh.platforms.linux import Linux
from gvsh.platforms.steamos import SteamOS

ADAPTERS = (Linux, SteamOS)
ENVIRON = {"PATH": "/usr/bin", "HOME": "/home/user", "XDG_RUNTIME_DIR": "/run/user/1000"}


class Executable(str):
    """The content of a file that can be run."""


PROGRAM = Executable("#!/bin/sh\n")


def failure(number: int) -> OSError:
    return OSError(number, os.strerror(number))


class SimulatedHost(Host):
    """A host that never asks the real machine: any answer may be an OSError, which is raised.

    `spaces` maps a target to its blocks of 4 KiB (total, free, available) and its inodes (total, available); a
    target that is not there does not exist, and one in `read_only` cannot be written. `failed` maps "system" and
    "user" to the output of systemctl, `podman` is that of its `system df` and `containers` that of its `ps`. `tools` maps the first two words of a
    command of another Galivelop tool, such as "gmod detect", to its output; one that is not there is not installed.
    `versions` maps the path of a program to what it prints when asked its version. The space of "*", if given, is that
    of any target that is not named.
    """

    def __init__(
        self, spaces=None, quota=None, failed=None, read_only=(), podman=None, tools=None, containers=None,
        versions=None,
    ) -> None:
        self.spaces = spaces or {}
        self.answer = quota
        self.failed = failed or {}
        self.read_only = read_only
        self.podman = podman or failure(errno.ENOENT)
        self.tools = tools or {}
        self.containers = containers or failure(errno.ENOENT)
        self.versions = versions or {}
        self.asked: list[str] = []

    def space(self, target):
        self.asked.append(target)
        blocks, free, available, inodes, inodes_available = self._given(
            self.spaces.get(target, self.spaces.get("*", failure(errno.ENOENT)))
        )
        return SimpleNamespace(
            f_frsize=4096,
            f_blocks=blocks,
            f_bfree=free,
            f_bavail=available,
            f_files=inodes,
            f_favail=inodes_available,
            f_flag=os.ST_RDONLY if target in self.read_only else 0,
        )

    def quota(self, target):
        return self._given(self.answer)

    @staticmethod
    def allocated(info):
        """The length of a file, and nothing for a directory: real blocks depend on the filesystem of the tests."""
        return 0 if stat.S_ISDIR(info.st_mode) else info.st_size

    def run(self, *command, seconds=None):
        self.asked.append(" ".join(command))
        if command[0].startswith("/"):
            return self._given(self.versions.get(command[0], failure(errno.ENOENT)))
        if command[0] == "podman":
            return self._given(self.containers if command[1] == "ps" else self.podman)
        if command[0] in ("gvrun", "gmod"):
            return self._given(self.tools.get(" ".join(command[:2]), failure(errno.ENOENT)))
        manager = "user" if "--user" in command else "system"
        return self._given(self.failed.get(manager, failure(errno.ENOENT)))

    @staticmethod
    def _given(answer):
        if isinstance(answer, OSError):
            raise answer
        return answer


def units(*names: str) -> str:
    """The output of systemctl for these failed units."""
    return json.dumps([{"unit": name, "load": "loaded", "active": "failed", "sub": "failed"} for name in names])


def tcp(*sockets: tuple[int, str], width: int = 8) -> str:
    """/proc/net/tcp, or tcp6 with `width` 32, with these (port, state)."""
    none = "0" * width
    lines = [
        f"  {number}: {none}:{port:04X} {none}:0000 {state} 00000000:00000000 00:00000000 00000000  1000 0 {number}"
        for number, (port, state) in enumerate(sockets)
    ]
    return "\n".join(["  sl  local_address rem_address   st tx_queue rx_queue tr tm->when retrnsmt", *lines, ""])


def podman_ps(*names: str) -> str:
    """The output of `podman ps` for containers with these names."""
    return json.dumps([{"Names": [name], "State": "exited"} for name in names])


def build(case: unittest.TestCase, files: Mapping[str, str | None]) -> Path:
    """The root of a machine made of `files`, removed when `case` ends."""
    directory = tempfile.TemporaryDirectory()
    case.addCleanup(directory.cleanup)
    root = Path(directory.name)
    for name, content in files.items():
        path = root / name
        if content is None:
            path.mkdir(parents=True, exist_ok=True)
            continue
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(content.encode("utf-8", "surrogateescape"))
        path.chmod(0o755 if isinstance(content, Executable) else 0o644)
    return root


def each_adapter(
    case: unittest.TestCase,
    files: Mapping[str, str | None],
    check: Callable[[Platform], None],
    environ: Mapping[str, str] = ENVIRON,
    host: Host | None = None,
) -> None:
    """Run `check` with every adapter over the same machine, each as a subtest of `case`."""
    root = build(case, files)
    for adapter in ADAPTERS:
        with case.subTest(adapter=adapter.name):
            check(adapter(root, environ, host or SimulatedHost()))


def meminfo(total: int, available: int, swap_total: int, swap_free: int) -> str:
    """/proc/meminfo, sizes in kB."""
    values = {
        "MemTotal": total,
        "MemFree": available // 2,
        "MemAvailable": available,
        "SwapTotal": swap_total,
        "SwapFree": swap_free,
    }
    return "".join(f"{key + ':':<16}{value:>8} kB\n" for key, value in values.items()) + "HugePages_Total:       0\n"


def pressure(some: int, full: int | None = None) -> str:
    """A file of /proc/pressure with these totals."""
    totals = [("some", some), ("full", full)]
    return "".join(
        f"{kind} avg10=1.50 avg60=0.70 avg300=0.20 total={total}\n" for kind, total in totals if total is not None
    )


def steam_deck() -> dict[str, str | None]:
    """A Steam Deck: own battery and a controller's, several chips, zram swap, autofs, a bind mount and an SD card."""
    supplies = "sys/class/power_supply"
    hwmon = "sys/class/hwmon"
    return {
        "etc/os-release": (
            'NAME="SteamOS"\nPRETTY_NAME="SteamOS"\nVERSION_CODENAME=holo\nID=steamos\nID_LIKE=arch\n'
            "VARIANT_ID=steamdeck\nVERSION_ID=3.0\nBUILD_ID=20000101.1\n"
        ),
        "proc/sys/kernel/osrelease": "6.0.0-valve1-neptune\n",
        "proc/meminfo": meminfo(15000000, 9000000, 7500000, 7000000),
        "proc/pressure/cpu": pressure(9000000, 0),
        "proc/pressure/io": pressure(4000000, 3000000),
        "proc/pressure/memory": pressure(200000, 100000),
        "sys/class/drm/card0/device/gpu_busy_percent": "37\n",
        "sys/class/drm/card0-eDP-1/status": "connected\n",
        "sys/class/drm/renderD128": None,
        "proc/self/mountinfo": (
            "25 1 259:5 / / ro,relatime shared:1 - btrfs /dev/nvme0n1p5 rw,subvol=/\n"
            "40 25 259:8 / /home rw,relatime shared:2 - ext4 /dev/nvme0n1p8 rw\n"
            "41 25 0:40 / /proc/sys/fs/binfmt_misc rw,relatime shared:3 - autofs systemd-1 rw,fd=30\n"
            "42 25 259:8 /.steamos/offload/opt /opt rw,relatime shared:2 - ext4 /dev/nvme0n1p8 rw\n"
            "43 25 179:1 / /run/media/user/card rw,nosuid,nodev shared:4 - ext4 /dev/mmcblk0p1 rw\n"
        ),
        f"{hwmon}/hwmon0/name": "acpitz\n",
        f"{hwmon}/hwmon0/temp1_input": "45000\n",
        f"{hwmon}/hwmon0/temp1_crit": "105000\n",
        f"{hwmon}/hwmon1/name": "nvme\n",
        f"{hwmon}/hwmon1/temp1_input": "38850\n",
        f"{hwmon}/hwmon1/temp1_label": "Composite\n",
        f"{hwmon}/hwmon1/temp1_crit": "84850\n",
        f"{hwmon}/hwmon2/name": "amdgpu\n",
        f"{hwmon}/hwmon2/temp1_input": "50000\n",
        f"{hwmon}/hwmon2/temp1_label": "edge\n",
        f"{supplies}/ACAD/type": "Mains\n",
        f"{supplies}/ACAD/online": "1\n",
        f"{supplies}/BAT1/type": "Battery\n",
        f"{supplies}/BAT1/status": "Discharging\n",
        f"{supplies}/BAT1/capacity": "80\n",
        f"{supplies}/BAT1/charge_full": "4500000\n",
        f"{supplies}/BAT1/charge_full_design": "5000000\n",
        f"{supplies}/controller_battery/type": "Battery\n",
        f"{supplies}/controller_battery/scope": "Device\n",
        f"{supplies}/controller_battery/status": "Full\n",
        f"{supplies}/controller_battery/capacity": "100\n",
        "sys/class/mmc_host/mmc0/mmc0:0001/type": "SD\n",
        "sys/class/mmc_host/mmc0/mmc0:0001/block/mmcblk0": None,
        "run/systemd/system": None,
        "usr/bin/steamosctl": PROGRAM,
        "usr/bin/steam": PROGRAM,
        "usr/bin/flatpak": PROGRAM,
        "usr/bin/podman": PROGRAM,
        "usr/bin/distrobox": PROGRAM,
        "proc/net/tcp": tcp((11434, "0A"), (50000, "01")),
        "proc/net/tcp6": tcp((8080, "0A"), width=32),
        "home/user/.local/share/Steam": None,
        "home/user/.local/share/containers/storage/db.sql": "",
        "run/user/1000/libpod/tmp/alive": "",
    }


def gvrun_status(gpu=None, waits=(), cpu=(None, None), loaded=(), warnings=()) -> str:
    """The output of `gvrun status`: the application that has the gpu, those that wait for it, the one in each slot
    of the cpu, the models in Ollama and the codes of the warnings."""

    def wait(app):
        return {"app": app, "pid": 9, "resource": "gpu", "entry": None, "since": None}

    def slot(number, app):
        return {"slot": number, "busy": app is not None, "holder": app and {"app": app, "pid": 8}}

    return json.dumps({
        "schema": "gvrun.status/0",
        "resources": {
            "gpu": {
                "busy": gpu is not None,
                "holder": {"app": gpu, "pid": 7} if gpu else {},
                "capacity": 1,
                "waits": [wait(app) for app in waits],
            },
            "cpu": {"capacity": len(cpu), "slots": [slot(*pair) for pair in enumerate(cpu)], "waits": []},
        },
        "quotas": {},
        "apps": [],
        "ollama": {"url": "http://localhost:11434", "reachable": bool(loaded), "loaded": list(loaded)},
        "warnings": [{"code": code, "params": {"path": "/state/resources.json"}} for code in warnings],
    })


def gmod_detect(**changes) -> str:
    """The output of `gmod detect` for a machine with a GPU inside the processor."""
    return json.dumps({
        "schema": "gmod.machine/0",
        "cpu": {"model": "Example APU", "cores": 4, "threads": 8},
        "ramMiB": 14000,
        "gpus": [
            {"name": "Example GPU", "vendor": "AMD", "integrated": True, "vramMiB": None, "sharedMemory": True}
        ],
        "computeApis": ["vulkan", "cpu"],
        "os": "linux",
        **changes,
    })


def gmod_inventory(stored=(), repeated=(), problems=()) -> str:
    """The output of `gmod inventory` for these (id, state, bytes, folder), (name, copies, reclaimable bytes) and
    folders that it could not read."""
    return json.dumps({
        "schema": "gmod.inventory/0",
        "variants": [
            {
                "id": name,
                "locations": [{"store": "example", "path": folder, "state": state, "bytes": size, "missing": []}],
                "fit": {"verdict": "fits"},
            }
            for name, state, size, folder in stored
        ],
        "unknown": [],
        "problems": [
            {"store": "example", "code": "inventory.unreadable", "path": path, "reason": "x"} for path in problems
        ],
        "duplicates": [
            {
                "name": name,
                "bytes": size,
                "sha256": None,
                "copies": [{"store": "example", "path": f"/{number}/{name}"} for number in range(copies)],
                "reclaimableBytes": size,
            }
            for name, copies, size in repeated
        ],
        "disks": [],
        "want": [],
    })


def quiet_tools() -> dict[str, str]:
    """gvrun and gmod installed, with every turn free and no models."""
    return {"gvrun status": gvrun_status(), "gmod detect": gmod_detect(), "gmod inventory": gmod_inventory()}


def deck_host() -> SimulatedHost:
    """The Deck's answers: `/` read-only on btrfs, without inodes; a quota in /tmp smaller than its size; one failed
    unit; a podman in use that keeps nothing and has a container "dev"."""
    return SimulatedHost(
        spaces={
            "/": (1000, 300, 200, 0, 0),
            "/home": (50000, 11000, 10000, 4000, 3000),
            "/home/user": (50000, 11000, 10000, 4000, 3000),
            "/run/media/user/card": (30000, 20000, 20000, 2000, 1900),
            "/tmp": (2000, 1500, 1500, 900, 800),
        },
        quota=(6000000, 2048000),
        failed={"system": units("example.service"), "user": units()},
        read_only=("/",),
        podman="[]",
        containers=podman_ps("dev"),
        tools=quiet_tools(),
    )


def podman_usage(images=(0, 0, 0, 0), containers=(0, 0, 0, 0), volumes=(0, 0, 0, 0)) -> str:
    """The output of `podman system df` for these (total, active, bytes, unused bytes)."""
    keys = ("Total", "Active", "RawSize", "RawReclaimable")
    kinds = {"Images": images, "Containers": containers, "Local Volumes": volumes}
    return json.dumps([{"Type": kind, **dict(zip(keys, numbers))} for kind, numbers in kinds.items()])


def linux_pc() -> dict[str, str | None]:
    """A desktop: no battery, microSD, Steam, Flatpak or swap; a board chip without labels or limits."""
    hwmon = "sys/class/hwmon"
    return {
        "usr/lib/os-release": '# A rolling distribution\n\nNAME="Example Linux"\nID=example\n',
        "proc/sys/kernel/osrelease": "6.1.0-example\n",
        "proc/meminfo": meminfo(32000000, 24000000, 0, 0),
        "proc/pressure/cpu": pressure(5000),
        "proc/pressure/io": pressure(700, 600),
        "proc/pressure/memory": pressure(0, 0),
        # A GPU whose driver does not say how busy it is.
        "sys/class/drm/card0/device/vendor": "0x0000\n",
        "proc/self/mountinfo": "20 1 8:2 / / rw,relatime - ext4 /dev/sda2 rw\n",
        f"{hwmon}/hwmon0/name": "nct6775\n",
        f"{hwmon}/hwmon0/temp1_input": "33000\n",
        "sys/class/power_supply": None,
        "run/systemd/system": None,
        "usr/bin/docker": PROGRAM,
        "proc/net/tcp": tcp((22, "0A")),
    }


def pc_host() -> SimulatedHost:
    """The desktop's answers: /tmp is a directory of `/`, without quota, and nothing failed."""
    root = (90000, 80000, 75000, 5000, 4000)
    failed = {"system": units(), "user": units()}
    return SimulatedHost({"/": root, "/tmp": root}, None, failed, tools=quiet_tools(), containers="[]")
