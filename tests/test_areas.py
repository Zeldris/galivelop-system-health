"""The areas over simulated machines: whose each directory is, of what class, and what it takes."""

import errno
import json
import os
import re
import select
import signal
import subprocess
import sys
import tempfile
import time
import unittest
from datetime import datetime, timezone
from importlib import resources
from unittest import mock

from gvsh.areas import KIND, Area, AreaClass, Owner, OwnerKind, document, survey
from gvsh.areas import walk as walk_module
from gvsh.areas.catalog import Pattern, Patterns, load_patterns
from gvsh.platforms import Folder, Reason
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
                "/home/user/.var/app/org.example.App/cache": (app("org.example.App"), None, 2),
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
                f"{work}/target/.rustc_info.json": "",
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
            f"{there}/server/.git/config": origin("https://user:password@example.com"),
            f"{there}/port/.git/config": origin("https://example.com:8080/"),
            f"{there}/query/.git/config": origin("https://example.com/a/asked.git?private_token=password"),
            f"{there}/mail/.git/config": origin("https://example.com/a/mailed/?user=a@b&token=password"),
            f"{there}/fragment/.git/config": origin("https://example.com/a/marked#password"),
            f"{there}/near/.git": "gitdir: ../main/.git/worktrees/near\n",
            f"{there}/bare/.git": "gitdir: /home/user/Desktop/store.git/worktrees/bare\n",
            f"{there}/store.git/config": origin("https://example.com/someone/stored"),
            f"{there}/unnamed/.git": "gitdir: ../plain.git/worktrees/unnamed\n",
        }
        names = {
            "main": "tool", "tree": "tool", "local": "local", "path": "thing",
            "fork": "fork", "userinfo": "hidden", "lost": "not-there", "broken": "broken", "dot": "dot",
            "server": "server", "port": "port", "query": "asked", "mail": "mailed", "fragment": "marked",
            "near": "tool", "bare": "stored", "unnamed": "plain",
        }

        def check(found):
            owners = {usage.area.path: usage.area.owner for usage in found.areas}
            self.assertEqual({name: owners[f"/{there}/{name}"] for name in names},
                             {name: repo(owner) for name, owner in names.items()})
            self.assertNotIn("password", json.dumps(document(found)))

        self.on({**steam_deck(), **files}, check)

    def test_the_name_of_a_repo_whose_origin_is_not_certain(self):
        there = "home/user/Desktop"
        config = origin("https://user:password@example.com/someone/tool")  # gw-allow-secret
        files = {
            f"{there}/inc/.git/config": f"[include]\n\tpath = extra\n{config}",
            f"{there}/ins/.git/config": f"{config}[url.x]\n\tinsteadOf = y\n",
            f"{there}/odd/.git/config": f"nothing that git writes\n{config}",
            f"{there}/helper/.git/config": config.replace("https:", "hg::https:"),
            f"{there}/slash/.git/config": config.replace("password", "pass/word"),
            f"{there}/keeper/.git/config": config.replace("bare = false", "bare = true"),
            f"{there}/none/.git/config": "[include]\n\tpath = extra\n",
        }

        def check(found):
            owners = {usage.area.path: usage.area.owner for usage in found.areas}
            for name in ("inc", "ins", "odd", "helper", "slash", "keeper", "none"):
                with self.subTest(name):
                    self.assertEqual(owners[f"/{there}/{name}"], repo("none" if name == "none" else "tool"))
            self.assertNotIn("word", json.dumps(document(found)))

        self.on({**steam_deck(), **files}, check)

    def test_an_environment_with_anything_else_is_work(self):
        work = "home/user/Desktop/work"
        self.deck(
            {
                f"{work}/.git/config": "1",
                f"{work}/api/pyvenv.cfg": "1",
                f"{work}/api/bin/python": "1",
                f"{work}/api/main.py": "12345",
                f"{work}/edited/pyvenv.cfg": "1",
                f"{work}/edited/CACHEDIR.TAG": SIGNED,
                f"{work}/edited/src/a": "1",
                f"{work}/clean/pyvenv.cfg": "1",
                f"{work}/clean/.gitignore": "*",
                f"{work}/clean/lib/a": "1",
                "run/media/user/card/galivelop/galivelop-x/.git/config": "1",
                "run/media/user/card/galivelop/galivelop-x/pyvenv.cfg": "1",
                "run/media/user/card/galivelop/galivelop-x/lib/a": "1",
            },
            {
                f"/{work}": (repo("work"), OUTPUT, 1 + 7 + 2 + len(SIGNED)),
                f"/{work}/api": None,
                f"/{work}/edited": None,
                f"/{work}/clean": (repo("work"), DOWNLOADABLE, 3),
                f"{CARD}/galivelop/galivelop-x": (repo("galivelop-x"), OUTPUT, 3),
            },
        )

    def test_a_repo_inside_what_can_be_made_again_is_work(self):
        work = "home/user/Desktop/work"
        config = origin("https://example.com/someone/lib")
        self.deck(
            {
                f"{work}/.git/config": "1",
                f"{work}/package.json": "",
                f"{work}/node_modules/x/.git/config": config,
                f"{work}/node_modules/x/a": "12",
                f"{work}/env/pyvenv.cfg": "1",
                f"{work}/env/lib/x/.git/config": config,
                f"{work}/target/CACHEDIR.TAG": SIGNED,
                f"{work}/target/.rustc_info.json": "",
                f"{work}/target/tree/.git": "1",
                f"{work}/target/tree/a": "123",
                f"{work}/target/tree/CACHEDIR.TAG": SIGNED,
                "home/user/.local/share/galivelop-voice/models/x/.git/config": config,
            },
            {
                f"/{work}/node_modules/x": (repo("lib"), OUTPUT, len(config) + 2),
                f"/{work}/env": (repo("work"), DOWNLOADABLE, 1),
                f"/{work}/env/lib/x": (repo("lib"), OUTPUT, len(config)),
                f"/{work}/target": (repo("work"), REGENERABLE, len(SIGNED)),
                f"/{work}/target/tree": (repo("work"), OUTPUT, 4 + len(SIGNED)),
                "/home/user/.local/share/galivelop-voice/models/x": (repo("lib"), OUTPUT, len(config)),
            },
        )

    def test_a_tagged_cache_comes_back_by_itself_only_if_it_is_known(self):
        work = "home/user/Desktop/work"
        made = "run/media/user/card/galivelop/galivelop-y"
        self.deck(
            {
                f"{work}/.git/config": "1",
                f"{work}/hub/CACHEDIR.TAG": SIGNED,
                f"{work}/hub/model/a": "123",
                f"{work}/.pytest_cache/CACHEDIR.TAG": SIGNED,
                f"{work}/.mypy_cache/CACHEDIR.TAG": SIGNED,
                f"{work}/.ruff_cache/CACHEDIR.TAG": SIGNED,
                f"{work}/part/.git": "1",
                f"{work}/part/CACHEDIR.TAG": SIGNED,
                f"{work}/part/.rustc_info.json": "",
                f"{made}/CACHEDIR.TAG": SIGNED,
                f"{made}/.rustc_info.json": "",
                f"{made}/out/a": "12",
            },
            {
                f"/{work}": (repo("work"), OUTPUT, 2 + len(SIGNED)),
                f"/{work}/hub": (repo("work"), None, len(SIGNED) + 3),
                f"/{work}/.pytest_cache": (repo("work"), REGENERABLE, len(SIGNED)),
                f"/{work}/.mypy_cache": (repo("work"), REGENERABLE, len(SIGNED)),
                f"/{work}/.ruff_cache": (repo("work"), REGENERABLE, len(SIGNED)),
                f"/{work}/part": None,
                f"/{made}": (repo("galivelop-y"), OUTPUT, len(SIGNED) + 2),
            },
        )

    def test_a_repo_inside_another(self):
        work = "home/user/Desktop/work"
        config = origin("https://example.com/someone/tool")
        self.deck(
            {
                f"{work}/.git/config": "1",
                f"{work}/own/.git/config": config,
                f"{work}/own/a": "123",
                f"{work}/part/.git": "gitdir: ../.git/modules/part\n",
                "run/media/user/card/galivelop/galivelop-x/.git/config": config,
            },
            {
                f"/{work}/own": (repo("tool"), OUTPUT, len(config) + 3),
                f"/{work}/part": None,
                # The catalog knows its name.
                f"{CARD}/galivelop/galivelop-x": (repo("galivelop-x"), OUTPUT, len(config)),
            },
        )

    def test_apps_that_mix_what_comes_back_and_what_does_not(self):
        caches = "home/user/.var/app/org.x/cache"
        files, expected = {}, {}
        for base in ("var/lib/flatpak", "home/user/.local/share/flatpak"):
            files[f"{base}/other/a"] = "1"
            expected[f"/{base}"] = (app("flatpak"), None, 1)
            for name, area_class in (("app", DOWNLOADABLE), ("runtime", DOWNLOADABLE), ("repo", DOWNLOADABLE),
                                     ("overrides", PERSONAL), ("db", PERSONAL)):
                files[f"{base}/{name}/a"] = "1"
                expected[f"/{base}/{name}"] = (app("flatpak"), area_class, 1)
        self.deck(
            {
                **files,
                "home/user/.ollama/models/a": "12",
                "home/user/.cache/huggingface/token": "123",
                "home/user/.cache/huggingface/hub/a": "1",
                "home/user/.cache/huggingface/xet/a": "1",
                f"{caches}/tmp/a": "12",
                f"{caches}/fontconfig/a": "1",
                f"{caches}/mesa_shader_cache_db/a": "1",
                f"{caches}/radv_builtin_shaders64/a": "1",
                "nix/var/nix/db/a": "1",
                "nix/store/a": "1",
            },
            {
                **expected,
                "/home/user/.ollama": (app("ollama"), None, 2),
                "/home/user/.ollama/models": None,
                "/home/user/.cache/huggingface": (app("huggingface"), None, 3),
                "/home/user/.cache/huggingface/hub": (app("huggingface"), DOWNLOADABLE, 1),
                "/home/user/.cache/huggingface/xet": (app("huggingface"), DOWNLOADABLE, 1),
                f"/{caches}": (app("org.x"), None, 2),
                f"/{caches}/fontconfig": (app("org.x"), REGENERABLE, 1),
                f"/{caches}/mesa_shader_cache_db": (app("org.x"), REGENERABLE, 1),
                f"/{caches}/radv_builtin_shaders64": (app("org.x"), REGENERABLE, 1),
                "/nix": (app("nix"), None, 2),
            },
        )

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


class Deadly:
    """A platform that kills the process that looks at anything under /a."""

    def folder(self, path):
        if path != "/a":
            os.kill(os.getpid(), signal.SIGKILL)
        return Folder(5, tuple(str(number) for number in range(20)), (), ())


# A walk whose processes stay at work, each one after saying so: one of them with a command, by the pipe of its name.
STUCK = """
import os, signal, subprocess, sys, time
from gvsh.areas.catalog import Patterns
from gvsh.areas.model import Area
from gvsh.areas.walk import WORKERS, Step, Walker, walk
from gvsh.platforms.host import Host

class Stuck:
    def folder(self, path):
        os.write(1, b".")
        time.sleep(30)

class Slow(subprocess.Popen):
    def __init__(self, *args, **options):
        super().__init__(*args, **options)
        time.sleep(30)

def command():
    if "slow" in sys.argv:
        subprocess.Popen = Slow
    Host().run("sh", "-c", 'exec > "$0"; echo; sleep 30', sys.argv[1], seconds=30)

# A test in the background can have it ignored.
signal.signal(signal.SIGINT, signal.default_int_handler)
steps = [Step(f"/{n}", (), Area("/")) for n in range(WORKERS)]
walk(Walker(Stuck(), Patterns([]), frozenset()), steps, command)
"""


class ProcessTest(SurveyCase):
    """What happens to the walk when a process ends before its time."""

    def test_what_was_added_up_outlives_a_killed_process(self):
        main = os.getpid()

        def aside():
            if os.getpid() != main:
                time.sleep(30)
            return "aside"

        area = Area("/a")
        walker = walk_module.Walker(Deadly(), Patterns([]), frozenset())
        with mock.patch.object(walk_module, "BATCH", 1), mock.patch.object(walk_module, "SHARE", 2):
            found = walk_module.walk(walker, [walk_module.Step("/a", (), area)], aside)
        self.assertEqual(found, ({area: walk_module.Tally(size=5, unread=20)}, "aside"))

    def test_nothing_outlives_the_main_process(self):
        for reason in (signal.SIGINT, signal.SIGTERM, signal.SIGKILL):
            with self.subTest(reason=reason.name):
                self.stop(reason)

    def test_a_command_that_is_only_just_starting_ends_too(self):
        self.stop(signal.SIGINT, "slow")

    def stop(self, reason, *options):
        source = os.path.dirname(os.path.dirname(os.path.dirname(walk_module.__file__)))
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        pipe = f"{folder.name}/pipe"
        os.mkfifo(pipe)
        command = os.open(pipe, os.O_RDONLY | os.O_NONBLOCK)
        self.addCleanup(os.close, command)
        with subprocess.Popen(
            [sys.executable, "-B", "-c", STUCK, pipe, *options], stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            env={**os.environ, "PYTHONPATH": source}, start_new_session=True,
        ) as main:
            try:
                for _ in range(walk_module.WORKERS):
                    self.assertEqual(main.stdout.read(1), b".")
                self.assertTrue(select.select([command], [], [], 10)[0], "the command did not start")
                self.assertEqual(os.read(command, 9), b"\n")
                main.send_signal(reason)
                # Its output ends when no process has it open, and the pipe when the command and its child are gone.
                _, errors = main.communicate(timeout=4)
                self.assertTrue(select.select([command], [], [], 4)[0], "the command is still there")
                self.assertEqual(os.read(command, 9), b"")
                self.assertEqual(b"KeyboardInterrupt" in errors, reason is signal.SIGINT)
            except subprocess.TimeoutExpired:
                self.fail("a process is still there")
            finally:
                try:
                    os.killpg(main.pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass

    def test_a_process_that_starts_without_its_parent_ends(self):
        context = walk_module.multiprocessing.get_context("fork")
        for parent, code in ((os.getpid(), 0), (0, 1)):
            process = context.Process(target=walk_module._start, args=(None, None, parent))
            process.start()
            process.join()
            self.assertEqual(process.exitcode, code)

    def test_a_system_that_cannot_tie_processes_is_walked_too(self):
        with mock.patch("ctypes.CDLL", side_effect=OSError):
            self.deck({"home/user/.cache/pip/a": "12"}, {"/home/user/.cache/pip": (app("pip"), DOWNLOADABLE, 2)})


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
        self.assertIn("  ~: it is on the network or on a disk that is not looked at",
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
        "home/user/.npm/_cacache/a": "1" * 3000,
        "home/user/.npm/a": "1" * 10,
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
                "     3,0 kB  npm: se puede volver a bajar 3,0 kB, sin clasificar 10 B",
                "     2,0 kB  ccache: se rehace solo",
                "     1,5 kB  tú: datos personales",
                "      700 B  sin dueño conocido: ~/.cache/\\xff\\n\\x1b[31m (700 B)",
                "   159,7 MB  sin repartir: sitios que no se miran, sin permiso o del propio sistema de archivos",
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
            files[f"home/user/.var/app/app{number}/cache/fontconfig/a"] = "1" * (100 + number)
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
