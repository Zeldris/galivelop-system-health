"""Adapter for any Linux: reads /proc and /sys under a root, which tests point at a simulated machine."""

import errno
import json
import os
import re
import stat
from collections.abc import Callable, Iterable, Mapping, Sequence
from pathlib import Path
from typing import TypeVar

from gvsh.platforms.host import Host
from gvsh.platforms.model import (
    Answer,
    Battery,
    Capability,
    ContainerUsage,
    FailedUnits,
    Folder,
    GraphicsUse,
    Kernel,
    Layer,
    Listing,
    Memory,
    Mount,
    Place,
    Pressure,
    Quota,
    ReadError,
    Reason,
    Space,
    System,
    Temperature,
)

T = TypeVar("T")

OS_RELEASE = ("/etc/os-release", "/usr/lib/os-release")
KERNEL = "/proc/sys/kernel/osrelease"
MEMINFO = "/proc/meminfo"
PROC = "/proc"
PRESSURE = "/proc/pressure"
PRESSURE_RESOURCES = ("cpu", "io", "memory")
# The total is a 64-bit counter: 20 digits at most.
PRESSURE_LINE = re.compile(r"(some|full) avg10=[0-9.]+ avg60=[0-9.]+ avg300=[0-9.]+ total=([0-9]{1,20})")
DRM = "/sys/class/drm"
MOUNTINFO = "/proc/self/mountinfo"
HWMON = "/sys/class/hwmon"
POWER_SUPPLY = "/sys/class/power_supply"
MMC_HOSTS = "/sys/class/mmc_host"
SYS_CLASS = "/sys/class"
SYSTEMD_RUNTIME = "/run/systemd/system"
TEMPORARY = "/tmp"
# IPv4 and IPv6; without the second one IPv6 is off.
TCP_TABLES = ("/proc/net/tcp", "/proc/net/tcp6")
# A socket of those tables: number, local address:port, remote one and state, in hexadecimal.
TCP_SOCKET = re.compile(r"\s*\d+:\s+[0-9A-F]+:([0-9A-F]{4})\s+[0-9A-F]+:[0-9A-F]{4}\s+([0-9A-F]{2})(?:\s.*)?")
TCP_LISTEN = "0A"
FAILED_UNITS = {
    "system": ("systemctl", "list-units", "--failed", "--output=json", "--no-pager"),
    "user": ("systemctl", "--user", "list-units", "--failed", "--output=json", "--no-pager"),
}
# Relative to the home directory. Without its database podman has kept nothing, and asking would create it. Asking is
# not free of writes even so: podman makes its mark overlay/.has-mount-program again, and creates the locks it misses.
PODMAN_STORAGE = ".local/share/containers/storage"
PODMAN_DATABASE = f"{PODMAN_STORAGE}/db.sql"
# Relative to XDG_RUNTIME_DIR. Podman makes it on its first use after a boot, when it also refreshes its database and
# leaves a process running: gvsh must not be that first use.
PODMAN_ALIVE = "libpod/tmp/alive"
PODMAN_USAGE = ("podman", "system", "df", "--format", "json")
PODMAN_LIST = ("podman", "ps", "--all", "--format", "json")
# It adds up every layer: 5.5 s for 14 GB on a Steam Deck (2026-12-29).
PODMAN_SECONDS = 30
PODMAN_KINDS = {"Images": "images", "Containers": "containers", "Local Volumes": "volumes"}
# Read-only images are full by nature.
IMAGES = ("squashfs", "erofs", "iso9660")
MEMORY_KEYS = ("MemTotal", "MemAvailable", "SwapTotal", "SwapFree")


def _natural(name: str) -> list[object]:
    """Sort key that puts hwmon2 before hwmon10."""
    return [int(part) if part.isdigit() else part for part in re.split(r"(\d+)", name)]


def _unescape(field: str) -> str:
    """A mountinfo field without its octal escapes, decoded on bytes so that UTF-8 survives."""
    raw = field.encode("utf-8", "surrogateescape")
    raw = re.sub(rb"\\([0-3][0-7]{2})", lambda match: bytes([int(match[1], 8)]), raw)
    return raw.decode("utf-8", "surrogateescape")


def _unquote(text: str) -> str | None:
    """The value of an os-release assignment, quoted as in a shell; None if it is not a single word."""
    words = []
    position = 0
    for piece in re.finditer(r""""((?:[^"\\]|\\.)*)"|'([^']*)'|\\(.)|([^\s"'\\]+)""", text):
        if piece.start() != position:
            return None
        position = piece.end()
        double, single, escaped, bare = piece.groups()
        if double is not None:
            words.append(re.sub(r'\\(["$`\\])', r"\1", double))
        else:
            words.append(single or escaped or bare or "")
    return "".join(words) if position == len(text) else None


def _count(value: object) -> int:
    """`value` if it is a whole number that can count something; raises ValueError."""
    # Not isinstance: a bool is an int too.
    if type(value) is not int or value < 0:
        raise ValueError(value)
    return value


def _runnable(path: Path, info: os.stat_result) -> bool:
    return stat.S_ISREG(info.st_mode) and os.access(path, os.X_OK)


def _any(answers: Iterable[Answer]) -> Answer:
    """YES if one is; else UNKNOWN if one is; else NO."""
    found = set(answers)
    for answer in (Answer.YES, Answer.UNKNOWN):
        if answer in found:
            return answer
    return Answer.NO


def _listed(listing: Listing) -> Answer:
    if listing.items:
        return Answer.YES
    return Answer.UNKNOWN if listing.problems else Answer.NO


class Linux:
    """A Linux machine seen from `root`.

    `environ` gives PATH, HOME and XDG_RUNTIME_DIR, and `host` what is not in a file.
    """

    name = "linux"
    rootfs_survives = Answer.UNKNOWN

    def __init__(
        self, root: Path = Path("/"), environ: Mapping[str, str] | None = None, host: Host | None = None
    ) -> None:
        self._root = Path(root)
        self._host = Host(self._root) if host is None else host
        self._environ = os.environ if environ is None else environ

    def capabilities(self) -> Mapping[Capability, Answer]:
        """An answer for every Capability."""
        sensors, problems = self._sensors()
        return {
            Capability.BATTERY: _listed(self.batteries()),
            Capability.TEMPERATURE: _listed(Listing(tuple(sensors), tuple(problems))),
            Capability.MICROSD: self._microsd(),
            Capability.POWER_CONTROL: self._power_control(),
            Capability.STEAM: self._steam(),
            Capability.SYSTEMD: self._probe(SYSTEMD_RUNTIME, lambda _, info: stat.S_ISDIR(info.st_mode)),
            Capability.FLATPAK: self._executable("flatpak"),
            # distrobox alone cannot run one: it needs an engine.
            Capability.CONTAINERS: self._executable("podman", "docker"),
        }

    def layers(self) -> Mapping[Layer, Answer]:
        """The layers this machine has and whether each survives a system update.

        FLATPAK and BOX are unknown when it could not be found out whether the machine has them. ROOTFS is
        unknown: some distributions replace it whole on update, others do not. Surviving is not permission:
        nothing is installed in rootfs.
        """
        layers = {Layer.HOME: Answer.YES}
        capabilities = self.capabilities()
        for layer, capability in ((Layer.FLATPAK, Capability.FLATPAK), (Layer.BOX, Capability.CONTAINERS)):
            if capabilities[capability] is not Answer.NO:
                layers[layer] = capabilities[capability]
        layers[Layer.ETC_KEPT] = Answer.YES
        layers[Layer.ROOTFS] = self.rootfs_survives
        layers[Layer.FIRMWARE] = Answer.YES
        return layers

    def system(self) -> System:
        """The operating system; raises ReadError."""
        release, source = self._os_release()
        return System(
            id=self._id(release),
            # NAME's default in the os-release format.
            name=release.get("PRETTY_NAME") or release.get("NAME") or "Linux",
            version=release.get("VERSION_ID"),
            variant=release.get("VARIANT_ID"),
            build=release.get("BUILD_ID"),
            source=source,
        )

    def kernel(self) -> Kernel:
        """The running kernel; raises ReadError."""
        return Kernel(self._value(KERNEL), KERNEL)

    def system_id(self) -> str:
        """The distribution, from os-release alone; raises ReadError."""
        return self._id(self._os_release()[0])

    @staticmethod
    def _id(release: Mapping[str, str]) -> str:
        return release.get("ID") or "linux"

    def memory(self) -> Memory:
        """Memory and swap; raises ReadError."""
        found = {}
        for line in self._read(MEMINFO).split("\n"):
            key, _, rest = line.partition(":")
            found[key] = rest.split()
        sizes = []
        for key in MEMORY_KEYS:
            parts = found.get(key, [])
            if len(parts) != 2 or parts[1] != "kB" or not (parts[0].isascii() and parts[0].isdigit()):
                raise ReadError(MEMINFO, Reason.MALFORMED)
            sizes.append(int(parts[0]) * 1024)
        return Memory(*sizes, source=MEMINFO)

    def pressure(self) -> Listing[Pressure]:
        """The stall totals by resource; empty without PSI, built out or booted with psi=0."""
        if self._probe(PRESSURE, lambda *_: True) is Answer.NO and self._path(PROC).is_dir():
            return Listing(())
        items = []
        problems = []
        for resource in PRESSURE_RESOURCES:
            source = f"{PRESSURE}/{resource}"
            try:
                found = self._stalls(source)
            except ReadError as error:
                problems.append(error)
                continue
            if found is not None:
                items.append(Pressure(resource, found["some"], found.get("full"), source))
        return Listing(tuple(items), tuple(problems))

    def _stalls(self, source: str) -> dict[str, int] | None:
        """The totals of a pressure file by kind, None if the kernel has PSI off; raises ReadError."""

        def read(path: Path) -> bytes | None:
            try:
                return path.read_bytes()
            except OSError as error:
                if error.errno != errno.EOPNOTSUPP:
                    raise
                return None

        content = self._access(source, read)
        if content is None:
            return None
        # The kernel ends every line: without that the last number may be cut short.
        *lines, rest = content.decode("utf-8", "surrogateescape").split("\n")
        found: dict[str, int] = {}
        for line in lines:
            match = PRESSURE_LINE.fullmatch(line)
            if match is None or match[1] in found or int(match[2]) >= 2**64:
                raise ReadError(source, Reason.MALFORMED)
            found[match[1]] = int(match[2])
        if rest or "some" not in found:
            raise ReadError(source, Reason.MALFORMED)
        return found

    def graphics_use(self) -> Listing[GraphicsUse]:
        """The GPUs that say how busy they are, by number; a read may fail, such as while the GPU is suspended."""
        problems: list[ReadError] = []
        items = []
        for name in self._class_entries(DRM, problems):
            # "card0-DP-1" and the like are its connectors.
            if not re.fullmatch(r"card[0-9]+", name):
                continue
            source = f"{DRM}/{name}/device/gpu_busy_percent"
            percent = self._number(source, problems)
            if percent is None:
                continue
            if not 0 <= percent <= 100:
                problems.append(ReadError(source, Reason.MALFORMED))
                continue
            items.append(GraphicsUse(name, percent, source))
        return Listing(tuple(items), tuple(problems))

    def mounts(self) -> tuple[Mount, ...]:
        """The visible mounts, in the kernel's order: none that another one covers, at its target or above."""
        mounts = []
        # Split on the kernel's separators only: a path may hold other Unicode spaces and line breaks.
        for line in self._read(MOUNTINFO).split("\n"):
            if not line:
                continue
            fields = line.split(" ")
            try:
                # Zero or more optional fields sit between the sixth one and the "-".
                separator = fields.index("-", 6)
                fstype, source, super_options = fields[separator + 1 : separator + 4]
            except ValueError:
                raise ReadError(MOUNTINFO, Reason.MALFORMED) from None
            if not all(number.isascii() and number.isdigit() for number in fields[:2]):
                raise ReadError(MOUNTINFO, Reason.MALFORMED)
            mounts.append((
                int(fields[0]),
                int(fields[1]),
                Mount(
                    target=_unescape(fields[4]),
                    source=_unescape(source),
                    fstype=_unescape(fstype),
                    device=fields[2],
                    subtree=_unescape(fields[3]),
                    read_only="ro" in fields[5].split(",") or "ro" in super_options.split(","),
                ),
            ))
        return self._visible(mounts)

    @staticmethod
    def _visible(mounts: list[tuple[int, int, Mount]]) -> tuple[Mount, ...]:
        """Those of these (id, parent id, mount) that a walk to their own target ends on.

        Ids and list order say nothing about which covers which: only the parents do.
        """
        listed = {number for number, _, _ in mounts}
        index = {}
        for number, parent, mount in mounts:
            above = parent if parent in listed and parent != number else None
            index[above, mount.target] = number, mount

        def reached(target: str) -> Mount | None:
            parts = target.split("/")
            prefixes = ["/"] + ["/".join(parts[:end]) for end in range(2, len(parts) + 1) if target != "/"]
            current, found = None, None
            for prefix in prefixes:
                while (current, prefix) in index:
                    current, found = index[current, prefix]
            return found

        return tuple(mount for _, _, mount in mounts if reached(mount.target) is mount)

    def disks(self) -> Listing[Space]:
        """The mounted disks, each once however many times it is mounted, `/` first; raises ReadError.

        A mount counts by its source, so an automount still waiting or a network share is never touched; ZFS,
        whose sources are dataset names, counts by its type. `/` always counts: in a container its source is not a
        device. A disk answers at the first of its targets that can be asked, and is read-only only if all of its
        visible mounts are.
        """
        mounts = self.mounts()
        chosen: dict[str, list[str]] = {}
        for mount in sorted(mounts, key=lambda mount: (mount.target != "/", mount.subtree != "/")):
            disk = mount.fstype == "zfs" or (mount.source.startswith("/dev/") and mount.fstype not in IMAGES)
            # "fuse" and "fuse.*" are programs; "fuseblk" is a disk.
            if mount.target == "/" or (disk and mount.fstype.partition(".")[0] != "fuse"):
                chosen.setdefault(mount.device, []).append(mount.target)
        disks: list[tuple[str | None, list[str]]] = list(chosen.items())
        if all(mount.target != "/" for mount in mounts):
            disks.insert(0, (None, ["/"]))
        items = []
        problems = []
        for device, targets in disks:
            flags = [mount.read_only for mount in mounts if mount.device == device]
            # Without a mount to look at, what statvfs says of the target is all there is.
            read_only = all(flags) if flags else None
            failed = []
            for target in targets:
                try:
                    items.append(self._space(target, read_only))
                    break
                except ReadError as error:
                    failed.append(error)
            else:
                problems.append(failed[0])
        return Listing(tuple(items), tuple(problems))

    def temporary(self) -> Space:
        """The room of /tmp, a filesystem of its own or not; raises ReadError."""
        return self._space(TEMPORARY)

    def temporary_quota(self) -> Quota | None:
        """This user's quota in /tmp, None without one; raises ReadError."""
        quota = self._ask(TEMPORARY, lambda: self._host.quota(TEMPORARY))
        return None if quota is None else Quota(TEMPORARY, *quota)

    def _space(self, target: str, read_only: bool | None = None) -> Space:
        found = self._ask(target, lambda: self._host.space(target))
        return Space(
            target=target,
            total=found.f_blocks * found.f_frsize,
            used=(found.f_blocks - found.f_bfree) * found.f_frsize,
            available=found.f_bavail * found.f_frsize,
            inodes_total=found.f_files,
            inodes_available=found.f_favail,
            read_only=bool(found.f_flag & os.ST_RDONLY) if read_only is None else read_only,
        )

    def home(self) -> str:
        """This user's directory, without symbolic links; raises ReadError."""
        home = self._environ.get("HOME", "")
        if not os.path.isabs(home):
            raise ReadError("HOME", Reason.MISSING)
        return self._real(home)

    def _real(self, name: str) -> str:
        """An absolute path of the machine without symbolic links."""
        root = os.path.realpath(self._root)
        real = os.path.realpath(self._path(name))
        # A link with an absolute target leaves the root of a simulated machine: the name it had is kept.
        inside = os.path.commonpath((root, real)) == root
        return os.path.normpath("/" + os.path.relpath(real, root) if inside else name)

    def program(self, name: str, places: Sequence[str] = ()) -> str | None:
        """The executable `name` in PATH or else in `places`; raises ReadError.

        None says that it is in none of them: if one could not be looked into, or PATH has none, that is an error.
        """
        known = self._path_directories()
        unread = None
        for directory in known + [place for place in places if os.path.isabs(place)]:
            source = f"{directory.rstrip('/')}/{name}"
            answer = self._probe(source, _runnable)
            if answer is Answer.YES:
                return source
            if answer is Answer.UNKNOWN and unread is None:
                unread = source
        if unread is not None:
            # Asked again for the reason, which an Answer does not carry.
            self._access(unread, os.stat)
            raise ReadError(unread, Reason.FAILED)
        if not known:
            raise ReadError("PATH", Reason.MISSING)
        return None

    def place(self, path: str) -> Place:
        """The room for a directory, there or not; raises ReadError.

        A link that leads nowhere, as to a card that is not mounted, is MISSING: the room above it is not the one.
        """
        if not os.path.isabs(path):
            raise ReadError(path, Reason.MISSING)
        current, exists = self._root, True
        # As text and not normalised: `..` after a link goes up from where the link leads.
        walked = ""
        for part in path.split("/"):
            if not part:
                continue
            step = current / part
            try:
                info = self._ask(path, lambda: os.lstat(step))
            except ReadError as error:
                if error.reason is not Reason.MISSING:
                    raise
                exists = False
                break
            if stat.S_ISLNK(info.st_mode):
                info = self._ask(path, lambda: os.stat(step))
            if not stat.S_ISDIR(info.st_mode):
                raise ReadError(path, Reason.FAILED)
            current = step
            walked += f"/{part}"
        real = self._real(walked or "/")
        return Place(real, exists, self._space(real))

    def listening(self, port: int) -> bool:
        """Whether something listens on this TCP port, on any address; raises ReadError."""
        found = False
        for source in TCP_TABLES:
            try:
                lines = self._read(source).split("\n")
            except ReadError as error:
                if source != TCP_TABLES[0] and error.reason is Reason.MISSING:
                    continue
                raise
            if "local_address" not in lines[0]:
                raise ReadError(source, Reason.MALFORMED)
            for line in lines[1:]:
                if not line:
                    continue
                socket = TCP_SOCKET.fullmatch(line)
                if socket is None:
                    raise ReadError(source, Reason.MALFORMED)
                found = found or (socket[2] == TCP_LISTEN and int(socket[1], 16) == port)
        return found

    def folder(self, path: str) -> Folder:
        """What is right in a directory; raises ReadError, also when it is a symbolic link (MISSING)."""
        return self._access(path, self._host.folder)

    def text(self, path: str) -> str:
        """A small text file; raises ReadError, also when it is too big or not a regular file (FAILED)."""
        return self._access(path, self._host.text).decode("utf-8", "surrogateescape")

    def output(self, command: Sequence[str], seconds: int) -> str:
        """What a command prints, which must be one that only reads; raises ReadError, MISSING if it is not here."""
        return self._ask(" ".join(command), lambda: self._host.run(*command, seconds=seconds))

    def unmounted_cards(self) -> Listing[str]:
        """The microSD slots without a mounted card, in it or not; raises ReadError."""
        sources = [mount.source for mount in self.mounts()]
        problems: list[ReadError] = []
        slots = []
        for slot in self._class_entries(MMC_HOSTS, problems):
            noted = len(problems)
            host = f"{MMC_HOSTS}/{slot}"
            cards = [entry for entry in self._entries(host, problems) if entry.startswith("mmc") and ":" in entry]
            mounted = []
            for card in cards:
                if self._optional(f"{host}/{card}/type", problems, required=True) != "SD":
                    # Built-in storage or a radio, which are not in a slot.
                    mounted.append(True)
                    continue
                for block in self._entries(f"{host}/{card}/block", problems):
                    disk = re.compile(rf"/dev/{re.escape(block)}(p\d+)?")
                    mounted.append(any(disk.fullmatch(source) for source in sources))
            if len(problems) == noted and not any(mounted):
                slots.append(slot)
        return Listing(tuple(slots), tuple(problems))

    def container_usage(self) -> Listing[ContainerUsage]:
        """What this user's containers take, by kind; empty without podman or if it has kept nothing.

        Podman is only asked if it was already used since the boot; if not, that is a problem.
        Docker's storage belongs to root, and asking for it can start its service.
        """
        try:
            home = self.home()
        except ReadError:
            return Listing(())
        source = " ".join(PODMAN_USAGE)
        try:
            if not self._podman_kept(f"{home}/{PODMAN_DATABASE}"):
                return Listing(())
            self._podman_in_use()
            output = self._ask(source, lambda: self._host.run(*PODMAN_USAGE, seconds=PODMAN_SECONDS))
            try:
                usages = [
                    ContainerUsage(
                        engine="podman",
                        kind=PODMAN_KINDS[entry["Type"]],
                        count=_count(entry["Total"]),
                        active=_count(entry["Active"]),
                        size=_count(entry["RawSize"]),
                        unused=_count(entry["RawReclaimable"]),
                    )
                    for entry in json.loads(output)
                ]
            except (ValueError, TypeError, KeyError):
                raise ReadError(source, Reason.MALFORMED) from None
        except ReadError as error:
            return Listing((), (error,))
        return Listing(tuple(usages))

    def boxes(self) -> tuple[str, ...]:
        """The names of this user's containers; none without podman or if it has kept nothing. Raises ReadError.

        As `container_usage`, it only asks a podman already used since the boot.
        """
        if not self._podman_kept(f"{self.home()}/{PODMAN_DATABASE}"):
            return ()
        self._podman_in_use()
        source = " ".join(PODMAN_LIST)
        output = self._ask(source, lambda: self._host.run(*PODMAN_LIST))
        try:
            containers = json.loads(output)
            listed = [container["Names"] for container in containers]
        except (ValueError, TypeError, KeyError):
            raise ReadError(source, Reason.MALFORMED) from None
        if not isinstance(containers, list) or not all(isinstance(names, list) for names in listed):
            raise ReadError(source, Reason.MALFORMED)
        names = tuple(name for names in listed for name in names)
        if not all(isinstance(name, str) for name in names):
            raise ReadError(source, Reason.MALFORMED)
        return names

    def _podman_kept(self, database: str) -> bool:
        """Whether podman is here and has kept something; raises ReadError if it cannot be known."""
        try:
            self._access(database, os.stat)
        except ReadError as error:
            if error.reason is Reason.MISSING:
                return False
            raise
        found = self._executable("podman")
        if found is Answer.UNKNOWN:
            raise ReadError("PATH", Reason.FAILED if self._path_directories() else Reason.MISSING)
        return found is Answer.YES

    def _podman_in_use(self) -> None:
        """Raises ReadError unless podman was used since the boot."""
        runtime = self._environ.get("XDG_RUNTIME_DIR", "")
        if not os.path.isabs(runtime):
            raise ReadError("XDG_RUNTIME_DIR", Reason.MISSING)
        self._access(f"{runtime.rstrip('/')}/{PODMAN_ALIVE}", os.stat)

    def temperatures(self) -> Listing[Temperature]:
        """The temperature sensors, by chip and number."""
        sensors, problems = self._sensors()
        names: dict[str, str | None] = {}
        items = []
        for chip, sensor in sensors:
            if chip not in names:
                names[chip] = self._optional(f"{chip}/name", problems, required=True)
            if self._faulty(f"{chip}/{sensor}_fault", problems):
                continue
            celsius = self._degrees(f"{chip}/{sensor}_input", problems, required=True)
            if names[chip] is None or celsius is None:
                continue
            label = self._optional(f"{chip}/{sensor}_label", problems)
            critical = self._degrees(f"{chip}/{sensor}_crit", problems)
            items.append(Temperature(names[chip], label or sensor, celsius, critical, f"{chip}/{sensor}_input"))
        return Listing(tuple(items), tuple(problems))

    def batteries(self) -> Listing[Battery]:
        """The machine's own batteries: mice and controllers report theirs with scope Device."""
        problems: list[ReadError] = []
        items = []
        for name in self._class_entries(POWER_SUPPLY, problems):
            supply = f"{POWER_SUPPLY}/{name}"
            if self._optional(f"{supply}/type", problems, required=True) != "Battery":
                continue
            try:
                if self._value(f"{supply}/scope") == "Device":
                    continue
            except ReadError as error:
                if error.reason is not Reason.MISSING:
                    # Whose battery it is stays unknown.
                    problems.append(error)
                    continue
            noted = len(problems)
            # Without the file the battery is there; a bay without its battery says 0.
            if self._number(f"{supply}/present", problems) == 0 or len(problems) > noted:
                continue
            status = self._optional(f"{supply}/status", problems, required=True)
            percent = self._number(f"{supply}/capacity", problems)
            items.append(Battery(name, status or "", percent, self._health(supply, problems), supply))
        return Listing(tuple(items), tuple(problems))

    def failed_units(self) -> Listing[FailedUnits]:
        """The failed systemd units: one item for the machine and one for this user."""
        items = []
        problems = []
        for manager, command in FAILED_UNITS.items():
            source = " ".join(command)
            try:
                items.append(FailedUnits(manager, self._unit_names(source, command), source))
            except ReadError as error:
                problems.append(error)
        return Listing(tuple(items), tuple(problems))

    def _unit_names(self, source: str, command: tuple[str, ...]) -> tuple[str, ...]:
        output = self._ask(source, lambda: self._host.run(*command))
        try:
            names = tuple(unit["unit"] for unit in json.loads(output))
        except (ValueError, TypeError, KeyError):
            raise ReadError(source, Reason.MALFORMED) from None
        if not all(isinstance(name, str) for name in names):
            raise ReadError(source, Reason.MALFORMED)
        return names

    def _faulty(self, source: str, problems: list[ReadError]) -> bool:
        """Whether the sensor declares a fault or its fault file cannot be read; the reason goes to `problems`."""
        noted = len(problems)
        if self._number(source, problems) == 1:
            problems.append(ReadError(source, Reason.FAILED))
        return len(problems) > noted

    def _health(self, supply: str, problems: list[ReadError]) -> float | None:
        for unit in ("charge", "energy"):
            full = self._number(f"{supply}/{unit}_full", problems)
            design = self._number(f"{supply}/{unit}_full_design", problems)
            if full is not None and design is not None:
                return full * 100 / design if design else None
        return None

    def _sensors(self) -> tuple[list[tuple[str, str]], list[ReadError]]:
        """(chip directory, "tempN") of every temp*_input, and the directories that could not be listed."""
        problems: list[ReadError] = []
        sensors = []
        for name in self._class_entries(HWMON, problems):
            chip = f"{HWMON}/{name}"
            for entry in self._entries(chip, problems):
                match = re.fullmatch(r"(temp\d+)_input", entry)
                if match:
                    sensors.append((chip, match[1]))
        return sensors, problems

    def _microsd(self) -> Answer:
        """A slot, card in or not: a host without a card, or with an SD one (MMC is eMMC, SDIO a radio)."""
        problems: list[ReadError] = []
        answers = []
        for host in self._class_entries(MMC_HOSTS, problems):
            found: list[ReadError] = []
            entries = self._entries(f"{MMC_HOSTS}/{host}", found)
            cards = [entry for entry in entries if entry.startswith("mmc") and ":" in entry]
            if not cards and not found:
                answers.append(Answer.YES)
            for card in cards:
                kind = self._optional(f"{MMC_HOSTS}/{host}/{card}/type", found, required=True)
                if kind == "SD":
                    answers.append(Answer.YES)
            problems += found
        if problems:
            answers.append(Answer.UNKNOWN)
        return _any(answers)

    def _power_control(self) -> Answer:
        try:
            self.system_id()
        except ReadError:
            # It may be a system that has it and could not be recognised.
            return Answer.UNKNOWN
        return Answer.NO

    def _steam(self) -> Answer:
        answers = [self._executable("steam")]
        home = self._environ.get("HOME", "")
        if not os.path.isabs(home):
            # Its data could not be looked for.
            answers.append(Answer.UNKNOWN)
        else:
            for data in (".local/share/Steam", ".var/app/com.valvesoftware.Steam"):
                answers.append(self._probe(f"{home}/{data}", lambda _, info: stat.S_ISDIR(info.st_mode)))
        return _any(answers)

    def _executable(self, *names: str) -> Answer:
        """Whether one of `names` is in a directory of PATH; `shutil.which` cannot look under a root."""
        directories = self._path_directories()
        if not directories:
            return Answer.UNKNOWN
        return _any(self._probe(f"{directory}/{name}", _runnable) for directory in directories for name in names)

    def _path_directories(self) -> list[str]:
        return [entry for entry in self._environ.get("PATH", "").split(os.pathsep) if os.path.isabs(entry)]

    def _probe(self, source: str, test: Callable[[Path, os.stat_result], bool]) -> Answer:
        path = self._path(source)
        try:
            info = os.stat(path)
        except (FileNotFoundError, NotADirectoryError):
            return Answer.NO
        except OSError:
            return Answer.UNKNOWN
        return Answer.YES if test(path, info) else Answer.NO

    def _path(self, source: str) -> Path:
        return self._root / source.lstrip("/")

    def _access(self, source: str, read: Callable[[Path], T]) -> T:
        """`read` applied to the path of `source`, with OSError turned into ReadError."""
        return self._ask(source, lambda: read(self._path(source)))

    @staticmethod
    def _ask(source: str, read: Callable[[], T]) -> T:
        """What `read` gives, with OSError turned into a ReadError of `source`."""
        try:
            return read()
        except FileNotFoundError:
            raise ReadError(source, Reason.MISSING) from None
        except PermissionError:
            raise ReadError(source, Reason.DENIED) from None
        except OSError:
            raise ReadError(source, Reason.FAILED) from None

    def _read(self, source: str) -> str:
        return self._access(source, Path.read_bytes).decode("utf-8", "surrogateescape")

    def _value(self, source: str) -> str:
        """A one-line file, such as those of sysfs."""
        return self._read(source).strip()

    def _entries(self, source: str, problems: list[ReadError]) -> list[str]:
        """The names, in natural order, of a directory that was listed: if it is gone, that is a problem too."""
        try:
            return sorted(self._access(source, os.listdir), key=_natural)
        except ReadError as error:
            problems.append(error)
            return []

    def _class_entries(self, source: str, problems: list[ReadError]) -> list[str]:
        """The entries of a /sys/class/<kind>: without it the machine has none, unless /sys/class is not there."""
        found: list[ReadError] = []
        names = self._entries(source, found)
        if found and found[0].reason is Reason.MISSING:
            found = [] if self._path(SYS_CLASS).is_dir() else [ReadError(SYS_CLASS, Reason.MISSING)]
        problems += found
        return names

    def _optional(self, source: str, problems: list[ReadError], required: bool = False) -> str | None:
        """The value, or None with the failure noted in `problems` (an absent file only if `required`)."""
        try:
            return self._value(source)
        except ReadError as error:
            if required or error.reason is not Reason.MISSING:
                problems.append(error)
            return None

    def _number(self, source: str, problems: list[ReadError], required: bool = False) -> int | None:
        value = self._optional(source, problems, required)
        if value is None:
            return None
        if not re.fullmatch(r"-?[0-9]+", value):
            problems.append(ReadError(source, Reason.MALFORMED))
            return None
        return int(value)

    def _degrees(self, source: str, problems: list[ReadError], required: bool = False) -> float | None:
        millidegrees = self._number(source, problems, required)
        return None if millidegrees is None else millidegrees / 1000

    def _os_release(self) -> tuple[dict[str, str], str]:
        """The assignments of os-release and the file they come from."""
        source, fallback = OS_RELEASE
        try:
            text = self._read(source)
        except ReadError as error:
            if error.reason is not Reason.MISSING:
                raise
            source = fallback
            text = self._read(source)
        values = {}
        for line in text.split("\n"):
            line = line.strip()
            if not line or line.startswith("#"):
                continue
            key, equals, quoted = line.partition("=")
            value = _unquote(quoted)
            if not equals or not key.isidentifier() or value is None:
                raise ReadError(source, Reason.MALFORMED)
            values[key] = value
        return values, source
