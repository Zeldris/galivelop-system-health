"""Which places are looked at and by which path, over simulated mounts.

A bind mount cannot be made here: the same files are written at each of the paths that would show them.
"""

import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path

from gvsh.areas import Area, AreaClass, Owner, OwnerKind, survey
from tests.machines import ENVIRON, SimulatedHost, each_adapter, linux_pc

ROOM = (90000, 80000, 75000, 5000, 4000)
PERSON = Owner(OwnerKind.PERSON)
PERSONAL = AreaClass.PERSONAL
HOME = "/home/user"
NOW = datetime(2000, 1, 1, tzinfo=timezone.utc)


class StrictHost(SimulatedHost):
    """A host where touching what is in `forbidden` fails the test: a network share that hangs."""

    def __init__(self, forbidden=(), **answers):
        super().__init__(**answers)
        self.forbidden = forbidden

    def folder(self, path):
        # Without the folder of the simulated machine, whose own path can hold one of `forbidden` (/var/tmp).
        inside = "/" + "/".join(Path(path).relative_to(tempfile.gettempdir()).parts[1:])
        if any(inside == place or inside.startswith(f"{place}/") for place in self.forbidden):
            raise AssertionError(f"{path} was touched")
        return super().folder(path)


def mountinfo(*mounts):
    """The mounts, given as (target, device, subtree) or (target, device, subtree, type, source)."""
    lines = []
    numbers = {}
    for number, (target, device, subtree, *kind) in enumerate(mounts, 20):
        above = [other for other in numbers if other == "/" or target.startswith(f"{other}/")]
        parent = numbers[max(above, key=len)] if above else 1
        numbers[target] = number
        fstype, source = kind or ("ext4", f"/dev/disk{device.replace(':', '-')}")
        lines.append(f"{number} {parent} {device} {subtree} {target} rw - {fstype} {source} rw\n")
    return "".join(lines)


ROOT = ("/", "8:2", "/")


class SurveyMountsTest(unittest.TestCase):
    def look(self, mounts, files, home=HOME, forbidden=()):
        """The areas of a desktop with these mounts, by path, the same with each adapter."""
        found = []
        host = StrictHost(forbidden, spaces={target: ROOM for target in ("/", "/tmp", *(mount[0] for mount in mounts))})
        machine = {**linux_pc(), home.strip("/"): None, "tmp": None, **{name.strip("/"): files[name] for name in files}}
        machine["proc/self/mountinfo"] = mountinfo(*mounts)
        each_adapter(self, machine, lambda platform: found.append(survey(platform, lambda: NOW)),
                     {**ENVIRON, "HOME": home}, host)
        self.assertEqual(found[0], found[1])
        self.assertEqual(found[0].problems, ())
        paths = [usage.area.path for usage in found[0].areas]
        self.assertEqual(len(paths), len(set(paths)), paths)
        self.assertFalse([path for path in host.asked if path in forbidden])
        return {usage.area.path: usage for usage in found[0].areas}

    def sizes(self, areas):
        """What takes something or could not be looked at, as {path: bytes}, None for the latter."""
        return {path: None if usage.unread else usage.size
                for path, usage in areas.items() if usage.size or usage.unread}

    # What is not looked at.

    def test_what_is_in_no_disk_is_said_and_not_touched(self):
        nas = ("nfs4", "server:/share")
        places = (f"{HOME}/Documents", f"{HOME}/waiting", f"{HOME}/Music/deep/nas", "/var/log")
        areas = self.look(
            (ROOT, (places[0], "0:50", "/", *nas), (places[1], "0:51", "/", "autofs", "systemd-1"),
             (places[2], "0:52", "/", *nas), (places[3], "0:53", "/", *nas), ("/srv/nas", "0:54", "/", *nas)),
            {**{f"{place}/a": "123" for place in places}, f"{HOME}/Music/a": "1"},
            forbidden=(*places, "/srv/nas"),
        )
        self.assertEqual(self.sizes(areas), {**dict.fromkeys(places), f"{HOME}/Music": 1})
        self.assertEqual(areas[places[0]].area, Area(places[0], PERSON, PERSONAL))
        self.assertEqual(areas[places[1]].area, Area(places[1]))
        self.assertEqual(areas[places[2]].area, Area(places[2], PERSON, PERSONAL))
        self.assertEqual(areas[places[3]].area.owner, Owner(OwnerKind.SYSTEM))
        said = {(areas[place].disk, areas[place].size, areas[place].unread) for place in places}
        self.assertEqual(said, {(None, 0, 1)})

    def test_places_of_the_catalog_under_a_network_share(self):
        areas = self.look(
            (ROOT, ("/var", "0:50", "/", "nfs4", "server:/var"), ("/home", "0:51", "/", "nfs4", "server:/home")),
            {"var/log/a": "1", f"{HOME}/a": "1"}, forbidden=("/var", "/home"))
        self.assertEqual(self.sizes(areas), {"/var": None, HOME: None})

    # The same disk in several mounts.

    def test_subvolumes_of_the_same_disk(self):
        areas = self.look(
            (("/", "0:30", "/@"), (f"{HOME}/Games", "0:30", "/@games"), (f"{HOME}/.var", "0:30", "/@var"),
             ("/mnt/data", "0:30", "/@data")),
            {f"{HOME}/Games/a": "123", f"{HOME}/.var/app/x/a": "1", "mnt/data/films/a": "12",
             "mnt/data/steamapps/common/a": "1234", "srv/a": "1"},
        )
        self.assertEqual(self.sizes(areas), {
            f"{HOME}/Games": 3, f"{HOME}/.var/app/x": 1, "/mnt/data/films": 2, "/mnt/data/steamapps/common": 4})
        self.assertEqual(areas["/mnt/data/steamapps/common"].area.owner, Owner(OwnerKind.APP, "steam"))
        self.assertEqual(areas["/mnt/data/films"].disk, "/")

    def test_the_whole_disk_of_the_system_mounted_elsewhere(self):
        """Already so before: what is there is of the system."""
        areas = self.look(
            (("/", "0:30", "/@"), ("/home", "0:30", "/@home"), ("/mnt/all", "0:30", "/")),
            {f"{HOME}/a": "1", "mnt/all/@/usr/a": "123", "mnt/all/@home/user/a": "1"},
        )
        self.assertEqual(self.sizes(areas), {HOME: 1})

    def test_a_bind_counts_where_the_catalog_gives_it_an_owner(self):
        areas = self.look(
            (ROOT, ("/mnt/d", "8:17", "/"), (f"{HOME}/Documents", "8:17", "/docs"),
             (f"{HOME}/films", "8:17", "/films")),
            {"mnt/d/docs/a": "123", f"{HOME}/Documents/a": "123", "mnt/d/films/a": "12", f"{HOME}/films/a": "12"},
        )
        self.assertEqual(self.sizes(areas), {f"{HOME}/Documents": 3, "/mnt/d/films": 2})
        self.assertEqual(areas[f"{HOME}/Documents"].area, Area(f"{HOME}/Documents", PERSON, PERSONAL))

    def test_what_a_mount_hides_in_a_bind_counts_where_it_is_seen(self):
        areas = self.look(
            (ROOT, ("/mnt/d", "8:17", "/"), (f"{HOME}/Documents", "8:17", "/docs"),
             (f"{HOME}/Documents/sub", "8:33", "/")),
            {"mnt/d/docs/a": "1", f"{HOME}/Documents/a": "1", f"{HOME}/Documents/sub/a": "12",
             "mnt/d/docs/sub/b": "123"},
        )
        self.assertEqual(sum(usage.size for usage in areas.values()), 1 + 2 + 3)
        self.assertEqual(areas["/mnt/d/docs"].size, 3)

    def test_a_bind_in_a_cache_does_not_make_a_cache_of_what_it_shows(self):
        """Already so before."""
        areas = self.look(
            (ROOT, ("/mnt/d", "8:17", "/"), (f"{HOME}/.cache/pip/x", "8:17", "/work")),
            {"mnt/d/work/a": "123", f"{HOME}/.cache/pip/x/a": "123"})
        self.assertEqual(self.sizes(areas), {"/mnt/d/work": 3})
        self.assertEqual(areas["/mnt/d/work"].area, Area("/mnt/d/work"))

    def test_a_mount_in_a_cache_does_not_come_back_as_the_cache_does(self):
        """Nobody else walks what it shows."""
        for cache, owner in ((".cache/ccache", "ccache"), (".cache/pip", "pip")):
            path = f"{HOME}/{cache}/x"
            areas = self.look((ROOT, (path, "8:2", "/srv/work")), {f"{HOME}/{cache}/a": "12", f"{path}/a": "123"})
            self.assertEqual(self.sizes(areas), {f"{HOME}/{cache}": 2, path: 3})
            self.assertEqual(areas[path].area, Area(path, Owner(OwnerKind.APP, owner)))

    def test_a_mount_inside_an_area_counts_in_its_own_disk(self):
        """Two subvolumes of a disk whose name is that of the other one."""
        path = f"{HOME}/Music/flac"
        areas = self.look(
            (ROOT, ("/mnt/data", "8:17", "/@data"), (path, "8:17", "/@music")),
            {"mnt/data/films/a": "1", f"{HOME}/Music/a": "12", f"{path}/a": "123"})
        self.assertEqual(self.sizes(areas), {"/mnt/data/films": 1, f"{HOME}/Music": 2, path: 3})
        self.assertEqual((areas[path].disk, areas[f"{HOME}/Music"].disk), ("/mnt/data", "/"))
        self.assertEqual(areas[path].area, Area(path, PERSON, PERSONAL))

    def test_a_bind_inside_another(self):
        """Already so before."""
        files = {"mnt/d/a/b/x": "12", "mnt/d/a/x": "1", "mnt/a/x": "1", "mnt/a/b/x": "12", "mnt/a/c/x": "12"}
        areas = self.look(
            (ROOT, ("/mnt/d", "8:17", "/"), ("/mnt/a", "8:17", "/a"), ("/mnt/a/c", "8:17", "/a/b")), files)
        self.assertEqual(self.sizes(areas), {"/mnt/d/a": 3})

    def test_a_bind_of_a_directory_above(self):
        """No loop, and the home directory keeps what the catalog says of it."""
        files = {f"{HOME}/.cache/pip/a": "123", f"{HOME}/all/user/.cache/pip/a": "123", f"{HOME}/all/other/a": "1",
                 f"{HOME}/Documents/me/.cache/pip/a": "123", f"{HOME}/Documents/a": "12",
                 f"{HOME}/Documents/me/Documents/a": "12"}
        areas = self.look(
            (ROOT, ("/home", "8:3", "/"), (f"{HOME}/all", "8:3", "/"), (f"{HOME}/Documents/me", "8:3", "/user")), files)
        self.assertEqual(self.sizes(areas), {f"{HOME}/.cache/pip": 3, f"{HOME}/all": 1, f"{HOME}/Documents": 2})

    def test_a_disk_mounted_whole_in_two_places(self):
        """Already so before."""
        areas = self.look(
            (ROOT, ("/mnt/one", "8:17", "/"), ("/mnt/second", "8:17", "/")),
            {"mnt/one/films/a": "12", "mnt/second/films/a": "12"})
        self.assertEqual(self.sizes(areas), {"/mnt/one/films": 2})

    def test_a_disk_mounted_whole_in_a_place_with_an_owner(self):
        files = {"docs/a": "12", "steamapps/common/a": "123"}
        areas = self.look(
            (ROOT, ("/mnt/d", "8:17", "/"), (f"{HOME}/Documents", "8:17", "/")),
            {f"{place}/{name}": text for place in ("mnt/d", f"{HOME}/Documents") for name, text in files.items()})
        self.assertEqual(self.sizes(areas), {f"{HOME}/Documents": 2, "/mnt/d/steamapps/common": 3})

    # The shape of each machine.

    def test_a_disk_of_home_mounted_in_parts(self):
        """As in a Steam Deck. Already so before: only the home directory and the places of the catalog."""
        parts = ("nix", "opt", "root", "srv", "usr/local", "var/tmp", "var/log", "var/lib/flatpak")
        files = {f"{part}/x/a": "12" for part in parts}
        files |= {f"home/.steamos/offload/{part}/x/a": "12" for part in parts}
        areas = self.look(
            (ROOT, ("/var", "8:4", "/"), ("/home", "8:3", "/"),
             *((f"/{part}", "8:3", f"/.steamos/offload/{part}") for part in parts)),
            {**files, f"{HOME}/a": "1", "home/other/a": "1234"})
        self.assertEqual(self.sizes(areas), {
            HOME: 1, "/nix": 2, "/opt/x": 2, "/var/tmp/x": 2, "/var/log": 2, "/var/lib/flatpak": 2})
        self.assertEqual({usage.disk for usage in areas.values() if usage.size}, {"/home"})

    def test_data_disks_under_var(self):
        places = ("/var/mnt/d", "/var/media/d", "/var/run/media/user/d")
        areas = self.look(
            (ROOT, *((place, f"8:{number}", "/") for number, place in enumerate(places, 17)),
             ("/var/lib/d", "8:33", "/")),
            {**{f"{place}/films/a": "123" for place in places}, "var/lib/d/a": "1"})
        self.assertEqual(self.sizes(areas), {f"{place}/films": 3 for place in places})

    def test_home_under_var(self):
        """Already so before."""
        areas = self.look((ROOT, ("/var/home", "8:17", "/")),
                          {"var/home/user/Documents/a": "123", "var/home/other/a": "1"}, home="/var/home/user")
        self.assertEqual(self.sizes(areas), {"/var/home/user/Documents": 3})

    def test_home_is_a_mount(self):
        """Already so before."""
        areas = self.look((ROOT, (HOME, "8:17", "/")), {f"{HOME}/Documents/a": "123", "home/other/a": "1"})
        self.assertEqual(self.sizes(areas), {f"{HOME}/Documents": 3})

    def test_a_container_without_a_mount_for_the_root(self):
        areas = self.look((("/mnt/d", "8:17", "/"), (f"{HOME}/Documents", "8:17", "/docs")),
                          {f"{HOME}/a": "1", f"{HOME}/Documents/a": "123", "mnt/d/docs/a": "123", "var/log/a": "12"})
        self.assertEqual(self.sizes(areas), {HOME: 1, f"{HOME}/Documents": 3, "/var/log": 2})
        self.assertEqual(areas[HOME].disk, "/")


if __name__ == "__main__":
    unittest.main()
