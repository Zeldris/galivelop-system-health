"""Adapter for any Linux: reads /proc and /sys under a root, which tests point at a simulated machine."""

import os
import re
import shlex
import stat
from collections.abc import Callable, Iterable, Mapping
from pathlib import Path

from gvsh.platforms.model import (
    Answer,
    Battery,
    Capability,
    Layer,
    Listing,
    Memory,
    Mount,
    ReadError,
    Reason,
    System,
    Temperature,
)

OS_RELEASE = ("/etc/os-release", "/usr/lib/os-release")
KERNEL = "/proc/sys/kernel/osrelease"
MEMINFO = "/proc/meminfo"
MOUNTINFO = "/proc/self/mountinfo"
HWMON = "/sys/class/hwmon"
POWER_SUPPLY = "/sys/class/power_supply"
MMC_HOSTS = "/sys/class/mmc_host"
SYS_CLASS = "/sys/class"
SYSTEMD_RUNTIME = "/run/systemd/system"
MEMORY_KEYS = ("MemTotal", "MemAvailable", "SwapTotal", "SwapFree")


def _natural(name: str) -> list[object]:
    """Sort key that puts hwmon2 before hwmon10."""
    return [int(part) if part.isdigit() else part for part in re.split(r"(\d+)", name)]


def _unescape(field: str) -> str:
    """A mountinfo field without its octal escapes, decoded on bytes so that UTF-8 survives."""
    raw = field.encode("utf-8", "surrogateescape")
    raw = re.sub(rb"\\([0-3][0-7]{2})", lambda match: bytes([int(match[1], 8)]), raw)
    return raw.decode("utf-8", "surrogateescape")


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
    """A Linux machine seen from `root`; `environ` gives PATH and HOME."""

    name = "linux"
    rootfs_survives = Answer.UNKNOWN

    def __init__(self, root: Path = Path("/"), environ: Mapping[str, str] | None = None) -> None:
        self._root = Path(root)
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
            Capability.CONTAINERS: self._executable("podman", "distrobox", "docker"),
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
        """The operating system and kernel; raises ReadError."""
        release = self._os_release()
        return System(
            id=self._id(release),
            # NAME's default in the os-release format.
            name=release.get("PRETTY_NAME") or release.get("NAME") or "Linux",
            version=release.get("VERSION_ID"),
            variant=release.get("VARIANT_ID"),
            build=release.get("BUILD_ID"),
            kernel=self._value(KERNEL),
        )

    def system_id(self) -> str:
        """The distribution, from os-release alone; raises ReadError."""
        return self._id(self._os_release())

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
        return Memory(*sizes)

    def mounts(self) -> tuple[Mount, ...]:
        """Mounts in the kernel's order: when a target repeats, the last one is the visible one."""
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
            mounts.append(
                Mount(
                    target=_unescape(fields[4]),
                    source=_unescape(source),
                    fstype=_unescape(fstype),
                    device=fields[2],
                    subtree=_unescape(fields[3]),
                    read_only="ro" in fields[5].split(",") or "ro" in super_options.split(","),
                )
            )
        return tuple(mounts)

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
            items.append(Temperature(names[chip], label or sensor, celsius, critical))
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
            status = self._optional(f"{supply}/status", problems, required=True)
            percent = self._number(f"{supply}/capacity", problems)
            items.append(Battery(name, status or "", percent, self._health(supply, problems)))
        return Listing(tuple(items), tuple(problems))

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

        def runnable(path: Path, info: os.stat_result) -> bool:
            return stat.S_ISREG(info.st_mode) and os.access(path, os.X_OK)

        directories = [entry for entry in self._environ.get("PATH", "").split(os.pathsep) if os.path.isabs(entry)]
        if not directories:
            return Answer.UNKNOWN
        return _any(self._probe(f"{directory}/{name}", runnable) for directory in directories for name in names)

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

    def _access(self, source: str, read: Callable[[Path], object]) -> object:
        """`read` applied to the path of `source`, with OSError turned into ReadError."""
        try:
            return read(self._path(source))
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

    def _os_release(self) -> dict[str, str]:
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
            try:
                words = shlex.split(quoted)
            except ValueError:
                words = None
            # An unquoted space makes two words, which is not an assignment.
            if not equals or not key.isidentifier() or words is None or len(words) > 1:
                raise ReadError(source, Reason.MALFORMED)
            values[key] = words[0] if words else ""
        return values
