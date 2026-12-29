"""The areas over simulated machines: whose each directory is, of what class, and what it takes."""

import errno
import json
import os
import re
import unittest
from datetime import datetime, timezone
from importlib import resources
from unittest import mock

from gvsh.areas import KIND, Area, AreaClass, Owner, OwnerKind, document, survey
from gvsh.areas import walk as walk_module
from gvsh.areas.catalog import Pattern, Patterns, load_patterns
from gvsh.platforms import Reason
from gvsh.space import render
from gvsh.texts import SUPPORTED, Texts
from tests.machines import ENVIRON, deck_host, each_adapter, failure, linux_pc, pc_host, podman_usage, steam_deck
from tests.schemas import problems

NOW = datetime(2000, 1, 1, tzinfo=timezone.utc)
CARD = "/run/media/user/card"
SIGNED = "Signature: 8a477f597d28d172789f06886806bc55\n"
REGENERABLE, DOWNLOADABLE, OUTPUT, PERSONAL = AreaClass
SYSTEM = Owner(OwnerKind.SYSTEM)
PERSON = Owner(OwnerKind.PERSON)


def app(name):
    return Owner(OwnerKind.APP, name)


def repo(name):
    return Owner(OwnerKind.REPO, name)


def origin(url):
    return f'[core]\n\tbare = false\n[remote "origin"]\n\turl = {url}\n\tfetch = +refs/heads/*\n[branch "main"]\n'


class PatternsTest(unittest.TestCase):
    def area(self, path, *patterns):
        return Patterns(patterns).locate(path)[1]

    def test_the_most_exact_wins_in_any_order(self):
        wide, glob, exact = Pattern("/a/*", app("wide")), Pattern("/a/b*", app("glob")), Pattern("/a/bc", app("exact"))
        for patterns in ((wide, glob, exact), (exact, glob, wide)):
            self.assertEqual(self.area("/a/bc", *patterns).owner, app("exact"))
            self.assertEqual(self.area("/a/bd", *patterns).owner, app("glob"))
            self.assertEqual(self.area("/a/cd", *patterns).owner, app("wide"))

    def test_what_no_pattern_names_is_in_the_one_around(self):
        self.assertEqual(self.area("/a/b/c/d", Pattern("/a/b", app("x"), OUTPUT)), Area("/a/b", app("x"), OUTPUT))
        self.assertEqual(self.area("/other", Pattern("/a")), Area("/other"))

    def test_the_wildcard_names_the_owner(self):
        self.assertEqual(self.area("/a/one/cache", Pattern("/a/*/cache", app("*"))).owner, app("one"))

    def test_the_first_of_the_catalog_stays(self):
        self.assertEqual(self.area("/a", Pattern("/a", app("first")), Pattern("/a", app("second"))).owner, app("first"))

    def test_roots(self):
        patterns = Patterns([Pattern("/a/b"), Pattern("/a/b/c"), Pattern("/d/*/e"), Pattern("/")])
        self.assertEqual(patterns.roots(), ("/a/b", "/a/b/c", "/d"))


class CatalogTest(unittest.TestCase):
    def test_no_path_twice(self):
        catalog = json.loads((resources.files("gvsh") / "catalogs" / "areas.json").read_text(encoding="utf-8"))
        paths = [path for entry in catalog["areas"] for path in entry["paths"]]
        self.assertEqual(sorted(paths), sorted(set(paths)))
        for entry in catalog["areas"]:
            self.assertLessEqual(set(entry), {"paths", "owner", "class"})
            # A class says what would be lost: without an owner there is nobody to ask.
            self.assertTrue("owner" in entry or "class" not in entry, entry)

    def test_places(self):
        patterns = load_patterns("/home/user", ["/disk"])
        self.assertEqual([p.path for p in patterns if not re.match(r"/(home/user|disk|tmp|var|opt|nix)(/|$)", p.path)], [])
        paths = {pattern.path for pattern in patterns}
        self.assertLessEqual({"/disk/steamapps/common", "/disk/SteamLibrary/steamapps/common"}, paths)
        self.assertFalse([p for p in load_patterns(None, []) if re.search(r"[~{}]", p.path)])

    def test_a_place_with_wildcards_in_its_name(self):
        patterns = Patterns(load_patterns("/home/user", ["/run/[a]*"]))
        self.assertEqual(patterns.locate("/run/[a]*/steamapps")[1].owner, app("steam"))
        self.assertIsNone(patterns.locate("/run/ab/steamapps")[1].owner)

    def test_a_home_that_is_the_root(self):
        self.assertEqual(Patterns(load_patterns("/", [])).locate("/.cache/pip")[1].owner, app("pip"))


class SurveyCase(unittest.TestCase):
    def on(self, files, check, host=None, environ=ENVIRON, prepare=lambda root: None):
        """Run `check` with the survey of a machine, by each adapter."""

        def look(platform):
            prepare(platform._root)
            check(survey(platform, clock=lambda: NOW))

        each_adapter(self, files, look, environ, host or deck_host())

    def deck(self, files, expected, **options):
        """The Deck with `files` more has the areas `expected`, as {path: (owner, class, bytes)}, among others."""

        def check(found):
            areas = {u.area.path: (u.area.owner, u.area.area_class, u.size) for u in found.areas}
            self.assertEqual({path: areas.get(path) for path in expected}, expected)
            self.assertEqual(found.problems, ())

        self.on({**steam_deck(), **files}, check, **options)


class SurveyTest(SurveyCase):
    def test_owners_and_classes(self):
        self.deck(
            {
                "home/user/.cache/pip/a/b": "12345",
                "home/user/.cache/strange/a": "123",
                "home/user/.var/app/org.example.App/config/a": "1",
                "home/user/.var/app/org.example.App/cache/a": "12",
                "home/user/Documents/a": "1234",
                "home/user/.local/share/Steam/steamapps/common/Game/a": "123456",
                "home/user/.local/share/Steam/a": "1",
                "run/media/user/card/steamapps/compatdata/1/a": "123",
                "run/media/user/card/films/a": "12",
                "var/log/a": "1234567",
            },
            {
                "/home/user/.cache/pip": (app("pip"), DOWNLOADABLE, 5),
                "/home/user/.cache/strange": (None, None, 3),
                "/home/user/.var/app/org.example.App": (app("org.example.App"), PERSONAL, 1),
                "/home/user/.var/app/org.example.App/cache": (app("org.example.App"), REGENERABLE, 2),
                "/home/user/Documents": (PERSON, PERSONAL, 4),
                "/home/user/.local/share/Steam/steamapps/common": (app("steam"), DOWNLOADABLE, 6),
                "/home/user/.local/share/Steam": (app("steam"), None, 1),
                f"{CARD}/steamapps/compatdata": (app("steam"), PERSONAL, 3),
                f"{CARD}/films": (None, None, 2),
                "/var/log": (SYSTEM, None, 7),
            },
        )

    def test_what_a_repo_has(self):
        work = "home/user/Desktop/work"
        config = origin("https://example.com/someone/tool.git")
        self.deck(
            {
                f"{work}/.git/config": config,
                f"{work}/src/a": "123",
                f"{work}/package.json": "{}",
                f"{work}/node_modules/x/package.json": "1234",
                f"{work}/node_modules/x/node_modules/y/a": "1",
                f"{work}/other/node_modules/a": "1",
                f"{work}/target/CACHEDIR.TAG": SIGNED,
                f"{work}/target/debug/a": "12",
                f"{work}/unsigned/CACHEDIR.TAG": "no",
                f"{work}/env/pyvenv.cfg": "1",
                f"{work}/env/CACHEDIR.TAG": SIGNED,
            },
            {
                f"/{work}": (repo("tool"), OUTPUT, len(config) + 3 + 2 + 1 + 2),
                f"/{work}/node_modules": (repo("tool"), DOWNLOADABLE, 5),
                f"/{work}/other/node_modules": None,
                f"/{work}/target": (repo("tool"), REGENERABLE, len(SIGNED) + 2),
                f"/{work}/unsigned": None,
                f"/{work}/env": (repo("tool"), DOWNLOADABLE, len(SIGNED) + 1),
            },
        )

    def test_the_name_of_a_repo(self):
        there = "home/user/Desktop"
        pointer = "gitdir: /home/user/Desktop/main/.git/worktrees/tree\n"
        files = {
            f"{there}/main/.git/config": origin("git@example.com:someone/tool.git"),
            f"{there}/tree/.git": pointer,
            f"{there}/local/.git/config": "[core]\n\tbare = false\n",
            f"{there}/path/.git/config": origin("/srv/repos/thing/"),
            f"{there}/fork/.git/config": '[remote "upstream"]\n\turl = https://example.com/a/b\n',
            f"{there}/userinfo/.git/config": origin("https://user:password@example.com/someone/hidden"),
            f"{there}/lost/.git": "gitdir: /not-there/.git/worktrees/lost\n",
            f"{there}/broken/.git": "nothing",
            f"{there}/dot/.git/config": origin("/srv/repos/."),
        }
        names = {
            "main": "tool", "tree": "tool", "local": "local", "path": "thing",
            "fork": "fork", "userinfo": "hidden", "lost": "not-there", "broken": "broken", "dot": "dot",
        }

        def check(found):
            owners = {usage.area.path: usage.area.owner for usage in found.areas}
            self.assertEqual({name: owners[f"/{there}/{name}"] for name in names},
                             {name: repo(owner) for name, owner in names.items()})
            self.assertNotIn("password", json.dumps(document(found)))

        self.on({**steam_deck(), **files}, check)

    def test_an_app_that_keeps_clones_is_still_the_owner(self):
        self.deck(
            {"home/user/.cargo/git/checkouts/x/.git/config": "1", "home/user/.nvm/.git/config": "12"},
            {
                "/home/user/.cargo/git": (app("cargo"), DOWNLOADABLE, 1),
                "/home/user/.cargo/git/checkouts/x": None,
                "/home/user/.nvm": (app("nvm"), None, 2),
            },
        )

    def test_hard_links_count_once(self):
        def link(root):
            os.makedirs(root / "home/user/Documents", exist_ok=True)
            for name in ("b", "c"):
                if not (root / f"home/user/Documents/{name}").exists():
                    os.link(root / "home/user/.cache/pip/a", root / f"home/user/Documents/{name}")

        self.deck(
            {"home/user/.cache/pip/a": "12345"},
            {
                "/home/user/.cache/pip": (app("pip"), DOWNLOADABLE, 5),
                "/home/user/Documents": (PERSON, PERSONAL, 0),
            },
            prepare=link,
        )

    def test_symbolic_links_are_not_followed(self):
        def link(root):
            if not (root / "home/user/Documents/loop").is_symlink():
                (root / "home/user/Documents/loop").symlink_to("..")
                (root / "home/user/Documents/card").symlink_to(CARD)

        self.deck(
            {"home/user/Documents/a": "1", "run/media/user/card/films/a": "123"},
            {
                "/home/user/Documents": (PERSON, PERSONAL, 1 + len("..") + len(CARD)),
                f"{CARD}/films": (None, None, 3),
            },
            prepare=link,
        )

    def test_shared_among_processes_it_adds_up_the_same(self):
        files = {f"home/user/.cache/pip/{a}/{b}/x": "1" for a in range(10) for b in range(10)}
        with mock.patch.object(walk_module, "BATCH", 3), mock.patch.object(walk_module, "SHARE", 2):
            self.deck(files, {"/home/user/.cache/pip": (app("pip"), DOWNLOADABLE, 100)})

    @unittest.skipIf(os.geteuid() == 0, "root reads directories without permission")
    def test_what_cannot_be_entered(self):
        def close(root):
            (root / "home/user/.ollama/closed").chmod(0)
            self.addCleanup((root / "home/user/.ollama/closed").chmod, 0o755)

        def check(found):
            usage = next(usage for usage in found.areas if usage.area.path == "/home/user/.ollama")
            self.assertEqual((usage.size, usage.unread), (3, 1))
            self.assertIn("  ~/.ollama: ocupa más, porque no se pudo entrar en todo (1)",
                          render(found, Texts("es")).splitlines())

        files = {"home/user/.ollama/a": "123", "home/user/.ollama/closed/a": "1"}
        self.on({**steam_deck(), **files}, check, prepare=close)


class MountTest(SurveyCase):
    """Which places are looked at."""

    def paths(self, mountinfo, files, environ=ENVIRON, host=None):
        found = []
        machine = {**linux_pc(), "home/user": None, **files, "proc/self/mountinfo": mountinfo}
        self.on(machine, found.append, host or pc_host(), environ)
        for survey_ in found:
            self.assertEqual(survey_.areas, found[0].areas)
        return {usage.area.path: usage for usage in found[0].areas}, found[0]

    ROOT = "20 1 8:2 / / rw - ext4 /dev/sda2 rw\n"

    def test_a_network_share_is_not_entered(self):
        share = "21 20 0:50 / /home/user/Documents rw - nfs4 server:/share rw\n"
        areas, _ = self.paths(self.ROOT + share, {"home/user/Documents/a": "123", "home/user/Music/a": "1"})
        documents = areas["/home/user/Documents"]
        self.assertEqual((documents.disk, documents.size, documents.unread), (None, 0, 1))
        self.assertEqual(areas["/home/user/Music"].size, 1)

    def test_a_home_in_a_network_share_was_not_looked_at(self):
        areas, found = self.paths(self.ROOT + "21 20 0:50 / /home rw - nfs4 server:/share rw\n", {"home/user/a": "1"})
        home = areas["/home/user"]
        self.assertEqual((home.disk, home.size, home.unread), (None, 0, 1))
        self.assertIn("  ~: it takes more, because not all of it could be entered (1)",
                      render(found, Texts("en")).splitlines())

    def test_a_disk_inside_home(self):
        host = pc_host()
        host.spaces["/home/user/games"] = (1000, 500, 500, 0, 0)
        disk = "21 20 8:17 / /home/user/games rw - ext4 /dev/sdb1 rw\n"
        areas, _ = self.paths(self.ROOT + disk, {"home/user/games/steamapps/common/a": "123"}, host=host)
        usage = areas["/home/user/games/steamapps/common"]
        self.assertEqual((usage.disk, usage.size, usage.area.owner), ("/home/user/games", 3, app("steam")))

    def test_temporary_files_are_in_their_disk(self):
        areas, found = self.paths(self.ROOT, {"tmp/a/b": "12"})
        self.assertEqual((areas["/tmp/a"].disk, areas["/tmp/a"].size), ("/", 2))
        self.assertEqual([disk.target for disk in found.disks], ["/"])

    def test_temporary_files_with_a_filesystem_of_their_own(self):
        host = pc_host()
        host.spaces["/tmp"] = (1000, 500, 500, 0, 0)
        areas, found = self.paths(self.ROOT + "21 20 0:36 / /tmp rw - tmpfs tmpfs rw\n", {"tmp/a/b": "12"}, host=host)
        self.assertEqual((areas["/tmp/a"].disk, areas["/tmp/a"].size), ("/tmp", 2))
        self.assertEqual([disk.target for disk in found.disks], ["/", "/tmp"])

    def test_without_home(self):
        areas, found = self.paths(self.ROOT, {"var/log/a": "1", "home/user/a": "1"}, environ={})
        self.assertEqual([(error.source, error.reason) for error in found.problems], [("HOME", Reason.MISSING)])
        self.assertIn("/var/log", areas)
        self.assertNotIn("/home/user", areas)

    def test_without_mounts_nothing_is_entered(self):
        files = {**linux_pc(), "home/user/a": "1"}
        del files["proc/self/mountinfo"]

        def check(found):
            self.assertEqual((found.disks, found.areas), ((), ()))
            self.assertEqual(render(found, Texts("es")).splitlines(), [
                "No se pudo mirar:", "  /proc/self/mountinfo (no existe)"])

        self.on(files, check, pc_host())


def full_deck():
    """The Deck with something in every block of the text, and its host."""
    host = deck_host()
    host.podman = podman_usage(images=(12, 3, 6000, 5000), volumes=(1, 1, 30, 0))
    files = {
        **steam_deck(),
        "home/user/.local/share/containers/storage/a": "1" * 6000,
        "home/user/.cache/ccache/a": "1" * 2000,
        "home/user/.ollama/models/a": "1" * 3000,
        "home/user/.ollama/a": "1" * 10,
        "home/user/Documents/a": "1" * 1500,
        "home/user/.cache/\udcff\n\x1b[31m/a": "1" * 700,
        "run/media/user/card/films/a": "1" * 20,
    }
    return files, host


class DocumentTest(SurveyCase):
    schema = json.loads((resources.files("gvsh") / "schemas" / "gvsh.space.0.schema.json").read_text(encoding="utf-8"))

    def test_follows_the_schema(self):
        def check(found):
            result = json.loads(json.dumps(document(found), allow_nan=False))
            self.assertEqual(list(problems(result, self.schema, self.schema)), [])
            self.assertEqual((result["kind"], result["at"]), (KIND, "2000-01-01T00:00:00+00:00"))
            self.assertIn("/home/user/.cache/\\xff\n\x1b[31m", [area["path"] for area in result["areas"]])
            self.assertEqual(result["containers"][0], {
                "engine": "podman", "kind": "images", "count": 12, "active": 3, "bytes": 6000, "unused": 5000})
            for change in ({"kind": "gvsh.space/1"}, {"extra": 1}, {"areas": [{}]}, {"unmounted_cards": [1]}):
                self.assertNotEqual(list(problems({**result, **change}, self.schema, self.schema)), [])

        files, host = full_deck()
        self.on(files, check, host)

    def test_the_schema_knows_every_kind(self):
        area = self.schema["properties"]["areas"]["items"]["properties"]
        self.assertEqual(area["class"]["enum"], [*(c.value for c in AreaClass), None])
        self.assertEqual(area["owner"]["properties"]["kind"]["enum"], [kind.value for kind in OwnerKind])
        reasons = self.schema["properties"]["problems"]["items"]["properties"]["reason"]["enum"]
        self.assertEqual(sorted(reasons), sorted(reason.value for reason in Reason))


class TextTest(SurveyCase):
    def test_spanish(self):
        def check(found):
            text = render(found, Texts("es"))
            home = next(block for block in text.split("\n\n") if block.startswith("/home:"))
            self.assertEqual(home.splitlines(), [
                "/home: 159,7 MB usados de 204,8 MB, quedan 41,0 MB",
                "     6,0 kB  podman: sin clasificar",
                "     3,0 kB  ollama: se puede volver a bajar 3,0 kB, sin clasificar 10 B",
                "     2,0 kB  ccache: se rehace solo",
                "     1,5 kB  tú: datos personales",
                "      700 B  sin dueño conocido: ~/.cache/\\xff\\n\\x1b[31m (700 B)",
                "   159,7 MB  en sitios que gvsh no mira",
            ])
            self.assertIn("\n\n".join((
                "Por clase:\n"
                "     2,0 kB  se rehace solo\n"
                "     3,0 kB  se puede volver a bajar\n"
                "     1,5 kB  datos personales\n"
                "     6,7 kB  sin clasificar",
                "Lo que más ocupa de lo que se rehace solo, sin mirar si se está usando:\n"
                "     2,0 kB  ~/.cache/ccache (ccache)",
                "Lo que guarda podman, según su propia cuenta:\n"
                "     6,0 kB  imágenes: 12, en uso 3; sin uso, 5,0 kB\n"
                "        0 B  contenedores: 0, en marcha 0; sin uso, 0 B\n"
                "       30 B  volúmenes: 1, en uso 1; sin uso, 0 B",
            )), text)
            self.assertNotIn("No se pudo mirar", text)

        files, host = full_deck()
        self.on(files, check, host)

    def test_a_card_that_is_not_mounted_is_not_an_empty_one(self):
        files, host = full_deck()
        files["proc/self/mountinfo"] = "".join(
            line for line in files["proc/self/mountinfo"].splitlines(keepends=True) if "mmcblk0" not in line)

        def check(found):
            self.assertEqual(found.unmounted_cards, ("mmc0",))
            self.assertNotIn(CARD, json.dumps(document(found)["areas"]))
            text = render(found, Texts("es"))
            self.assertTrue(text.endswith("No se pudo mirar:\n  microSD (mmc0): no está puesta o no está montada"), text)

        self.on(files, check, host)

    def test_a_podman_that_does_not_answer(self):
        files, host = full_deck()
        host.podman = failure(errno.ETIMEDOUT)

        def check(found):
            text = render(found, Texts("en"))
            self.assertIn("Could not be looked at:\n  podman system df --format json (", text)
            self.assertNotIn("What podman keeps", text)

        self.on(files, check, host)

    def test_the_rest_are_added_up(self):
        files = steam_deck()
        for number in range(12):
            files[f"home/user/.var/app/app{number}/cache/a"] = "1" * (100 + number)
            files[f"home/user/.cache/thing{number}/a"] = "1" * (100 + number)

        def check(found):
            for language, owners, more in (("es", "otros dueños: 2", "y 7 más"), ("en", "other owners: 2", "and 7 more")):
                lines = render(found, Texts(language)).splitlines()
                # The two smallest apps and the seven smallest caches.
                self.assertIn(f"      201 B  {owners}", lines)
                self.assertIn(f"      721 B  {more}", lines)

        self.on(files, check)

    def test_every_text(self):
        """Each owner, class and kind of container has its text in every language."""
        for language in SUPPORTED:
            texts = Texts(language)
            for area_class in (*(c.value for c in AreaClass), "unknown"):
                self.assertTrue(texts(f"class.{area_class}"))
            for kind in OwnerKind:
                if kind is not OwnerKind.APP:
                    self.assertTrue(texts(f"owner.{kind.value}", name="x"))


class ReadOnlyTest(unittest.TestCase):
    def test_looking_changes_nothing(self):
        """Invariant 1. The one command that is run lists, and test_platforms says which."""

        def snapshot(root):
            return {path: (path.lstat().st_mode, path.lstat().st_mtime_ns) for path in root.rglob("*")}

        def check(platform):
            before = snapshot(platform._root)
            survey(platform)
            self.assertEqual(snapshot(platform._root), before)

        files, host = full_deck()
        each_adapter(self, files, check, host=host)


if __name__ == "__main__":
    unittest.main()
