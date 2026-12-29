"""The needs of the repos over simulated machines."""

import errno
import json
import unittest
from datetime import datetime, timezone
from importlib import resources
from unittest import mock

from gvsh.needs import KIND, Catalog, Kind, Need, Repo, Status, Tool, Use, Why, document, load_catalog, satisfies, survey_needs
from gvsh.needs.catalog import CONSTRAINT
from gvsh.platforms import Reason
from gvsh.platforms.linux import Linux
from gvsh.platforms.steamos import SteamOS
from tests.machines import ENVIRON, PROGRAM, SimulatedHost, build, failure, podman_ps, steam_deck, tcp
from tests.schemas import problems

NOW = datetime(2000, 1, 1, tzinfo=timezone.utc)
CARD_LINK = "/nonexistent-card/models"
# Blocks of 4 KiB: total, free, available; inodes. 1000 blocks are 4 096 000 B free.
ROOM = (2000, 1000, 1000, 100, 100)
FREE = 1000 * 4096
MODELS = "~/.local/share/models"
TOOLS = {
    "python3": Tool(version=("--version",)),
    "rustup": Tool(places=("~/.cargo/bin",), version=("toolchain", "list"), lists=True),
    "blender": Tool(places=("~/.local/share/blender",), version=("--version",)),
    "git": Tool(),
    "cc": Tool(),
    "cmake": Tool(),
}


def tool(name, **given):
    return Need(Kind.TOOL, name, Use.RUN, **given)


def space(wanted, folder=MODELS):
    return Need(Kind.SPACE, folder, Use.RUN, bytes=wanted)


SERVICE = Need(Kind.SERVICE, "ollama", Use.EXTRA)


def catalog(*needs, **repos):
    """`needs` of a repo called "a", or each of `repos` with its own."""
    repos = repos or {"a": needs}
    return Catalog(TOOLS, {"ollama": 11434}, tuple(Repo(name, "2000-01-01", tuple(n)) for name, n in repos.items()))


class DeniedHost(SimulatedHost):
    """Folders called "locked" cannot be listed."""

    def folder(self, path):
        if path.name == "locked":
            raise failure(errno.EACCES)
        return super().folder(path)


class Case(unittest.TestCase):
    def host(self, **given):
        given.setdefault("containers", podman_ps("example-dev"))
        given.setdefault("spaces", {"*": ROOM})
        kind = given.pop("kind", SimulatedHost)
        return kind(**given)

    def machine(self, files=None, host=None, environ=ENVIRON, links=(), without=()):
        tree = {**steam_deck(), **(files or {})}
        for name in without:
            del tree[name]
        root = build(self, tree)
        for name, target in links:
            (root / name).parent.mkdir(parents=True, exist_ok=True)
            (root / name).symlink_to(target)
        return SteamOS(root, environ, host or self.host())

    def results(self, needs, **machine):
        found = survey_needs(self.machine(**machine), catalog=catalog(*needs), clock=lambda: NOW)
        return found.repos[0].results

    def result(self, need, **machine):
        return self.results([need], **machine)[0]

    def assertAnswer(self, result, status, why=None, path=None, version=None):
        self.assertEqual((result.status, result.why), (status, why), result)
        if path is None:
            self.assertIsNone(result.found)
        else:
            self.assertEqual((result.found.path, result.found.version), (path, version))

    def assertUnread(self, result, source, reason):
        self.assertAnswer(result, Status.UNKNOWN, Why.UNREAD)
        self.assertEqual((result.problem.source, result.problem.reason), (source, reason))


class VersionTest(unittest.TestCase):
    def test_numbers_not_texts(self):
        for version, constraint, expected in [
            ("3.9", ">=3.10", False),
            ("3.10", ">=3.9", True),
            ("3.10", ">=3.10", True),
            ("3.10.0", "==3.10", True),
            ("3.10", "==3.10.0", True),
            ("3.10.1", "==3.10", False),
            ("22.18.0", ">=22.18", True),
            ("22.2", ">=22.18", False),
        ]:
            with self.subTest(version=version, constraint=constraint):
                self.assertIs(satisfies(version, constraint), expected)


class ToolTest(Case):
    PYTHON = "/usr/bin/python3"
    PY = {"usr/bin/python3": PROGRAM}

    def python(self, output, constraint=">=3.10"):
        host = self.host(versions={self.PYTHON: output})
        return self.result(tool("python3", version=constraint), files=self.PY, host=host)

    def test_found_and_absent(self):
        self.assertAnswer(self.result(tool("git"), files={"usr/bin/git": PROGRAM}), Status.MET, path="/usr/bin/git")
        self.assertAnswer(self.result(tool("git")), Status.MISSING, Why.ABSENT)

    def test_only_in_a_place(self):
        files = {"home/user/.cargo/bin/rustup": PROGRAM}
        self.assertAnswer(
            self.result(tool("rustup"), files=files), Status.MET, path="/home/user/.cargo/bin/rustup"
        )

    def test_the_version_of_what_was_found_is_asked(self):
        self.assertAnswer(self.python("Python 3.12.1\n"), Status.MET, path=self.PYTHON, version="3.12.1")
        self.assertAnswer(self.python("Python 3.9.2\n"), Status.MISSING, Why.VERSION, self.PYTHON, "3.9.2")

    def test_no_version_stated_launches_nothing(self):
        host = self.host()
        self.result(tool("python3"), files=self.PY, host=host)
        self.assertEqual(host.asked, [])

    def test_output_without_a_version(self):
        self.assertAnswer(self.python("Python, probably 3\n"), Status.UNKNOWN, Why.NO_VERSION, self.PYTHON)

    def test_the_command_fails(self):
        # A timeout is an OSError of EIO too.
        for number, reason in ((errno.EIO, Reason.FAILED), (errno.ENOENT, Reason.MISSING)):
            with self.subTest(reason=reason):
                self.assertUnread(self.python(failure(number)), f"{self.PYTHON} --version", reason)

    def test_several_versions(self):
        listed = "1.90.0-x86_64-unknown-linux-gnu\n1.100.1-x86_64-unknown-linux-gnu (default)\n"
        path = "/home/user/.cargo/bin/rustup"
        files = {"home/user/.cargo/bin/rustup": PROGRAM}
        for constraint, status, why, shown in (
            ("==1.90.0", Status.MET, None, "1.90.0"),
            (">=1.0", Status.MET, None, "1.100.1"),
            ("==1.91.0", Status.MISSING, Why.VERSION, "1.100.1"),
        ):
            with self.subTest(constraint=constraint):
                result = self.result(
                    tool("rustup", version=constraint), files=files, host=self.host(versions={path: listed})
                )
                self.assertAnswer(result, status, why, path, shown)

    def test_a_list_without_the_version_says_that_it_is_missing(self):
        path = "/home/user/.cargo/bin/rustup"
        files = {"home/user/.cargo/bin/rustup": PROGRAM}
        for listed in (
            "stable-x86_64-unknown-linux-gnu (default)\n",
            "no installed toolchains\n",
            "nightly-2026-01-01-x86_64\n",
        ):
            with self.subTest(listed=listed):
                result = self.result(
                    tool("rustup", version="==1.100.1"), files=files, host=self.host(versions={path: listed})
                )
                self.assertAnswer(result, Status.MISSING, Why.VERSION, path)

    def test_a_list_that_cannot_be_read_is_not_missing(self):
        path = "/home/user/.cargo/bin/rustup"
        host = self.host(versions={path: failure(errno.EIO)})
        result = self.result(tool("rustup", version="==1.100.1"), files={path[1:]: PROGRAM}, host=host)
        self.assertUnread(result, f"{path} toolchain list", Reason.FAILED)

    def test_one_in_path_that_cannot_be_looked_at(self):
        # A link to itself cannot be followed.
        result = self.result(tool("git"), links=[("usr/bin/git", "git")])
        self.assertUnread(result, "/usr/bin/git", Reason.FAILED)


class SeveralInstalledTest(Case):
    """One in PATH and another in a place of the catalogue."""

    PATH = "/usr/bin/blender"
    PLACE = "/home/user/.local/share/blender/blender"

    def blender(self, in_path, in_place, *constraints, environ=ENVIRON):
        files = {self.PATH[1:]: PROGRAM}
        versions = {self.PATH: in_path}
        if in_place is not None:
            files[self.PLACE[1:]] = PROGRAM
            versions[self.PLACE] = in_place
        needs = [tool("blender", version=constraint) for constraint in constraints or ("==5.2.6",)]
        return self.results(needs, files=files, host=self.host(versions=versions), environ=environ)

    def test_the_one_that_has_the_version_wins(self):
        result, = self.blender("Blender 4.1.0\n", "Blender 5.2.6\n")
        self.assertAnswer(result, Status.MET, path=self.PLACE, version="5.2.6")

    def test_each_program_has_its_own_version(self):
        new, old = self.blender("Blender 4.1.0\n", "Blender 5.2.6\n", "==5.2.6", "==4.1.0")
        self.assertAnswer(new, Status.MET, path=self.PLACE, version="5.2.6")
        self.assertAnswer(old, Status.MET, path=self.PATH, version="4.1.0")

    def test_none_has_it(self):
        for in_path, in_place, path, version in (
            ("Blender 4.1.0", "Blender 4.2.0", self.PATH, "4.1.0"),
            ("Blender 4.1.0", None, self.PATH, "4.1.0"),
        ):
            with self.subTest(in_place=in_place):
                result, = self.blender(in_path, in_place)
                self.assertAnswer(result, Status.MISSING, Why.VERSION, path, version)

    def test_one_that_cannot_be_read_does_not_hide_the_one_that_has_it(self):
        result, = self.blender(failure(errno.EIO), "Blender 5.2.6")
        self.assertAnswer(result, Status.MET, path=self.PLACE, version="5.2.6")

    def test_with_one_unread_it_is_not_said_to_be_missing(self):
        for in_path, in_place, source in (
            (failure(errno.EIO), "Blender 4.1.0", self.PATH),
            ("Blender 4.1.0", failure(errno.EIO), self.PLACE),
        ):
            with self.subTest(source=source):
                result, = self.blender(in_path, in_place)
                self.assertUnread(result, f"{source} --version", Reason.FAILED)

    def test_with_one_that_says_no_version_it_is_not_said_to_be_missing(self):
        result, = self.blender("Blender 4.1.0", "Blender")
        self.assertAnswer(result, Status.UNKNOWN, Why.NO_VERSION, self.PLACE)

    def test_a_place_that_cannot_be_known(self):
        environ = {name: value for name, value in ENVIRON.items() if name != "HOME"}
        result, = self.blender("Blender 4.1.0", None, environ=environ)
        self.assertUnread(result, "HOME", Reason.MISSING)


class FolderTest(Case):
    FOLDER = "/var/lib/example-sdk"

    def test_a_folder_does_the_job(self):
        need = tool("cmake", folders=("~/nothing", self.FOLDER))
        result = self.result(need, files={"var/lib/example-sdk": None})
        self.assertAnswer(result, Status.MET, path=self.FOLDER)

    def test_no_folder(self):
        self.assertAnswer(self.result(tool("cmake", folders=(self.FOLDER,))), Status.MISSING, Why.ABSENT)

    def test_a_folder_that_leads_nowhere(self):
        result = self.result(
            tool("cmake", folders=(self.FOLDER,)), links=[("var/lib/example-sdk", CARD_LINK)]
        )
        self.assertUnread(result, self.FOLDER, Reason.MISSING)


class BoxTest(Case):
    NEED = tool("cc", box="example-dev")

    def test_the_box_is_there(self):
        self.assertAnswer(self.result(self.NEED), Status.UNKNOWN, Why.BOXED)

    def test_the_box_is_not_there(self):
        result = self.result(self.NEED, host=self.host(containers=podman_ps("another")))
        self.assertAnswer(result, Status.MISSING, Why.ABSENT)

    def test_without_distrobox(self):
        self.assertAnswer(self.result(self.NEED, without=["usr/bin/distrobox"]), Status.MISSING, Why.ABSENT)

    def test_the_boxes_cannot_be_read(self):
        result = self.result(self.NEED, without=["run/user/1000/libpod/tmp/alive"])
        self.assertUnread(result, "/run/user/1000/libpod/tmp/alive", Reason.MISSING)

    def test_present_here_needs_no_box(self):
        host = self.host()
        result = self.result(self.NEED, files={"usr/bin/cc": PROGRAM}, host=host)
        self.assertAnswer(result, Status.MET, path="/usr/bin/cc")
        self.assertEqual(host.asked, [])


class SpaceTest(Case):
    FOLDER = "home/user/.local/share/models"

    def test_free_room_is_enough(self):
        result = self.result(space(FREE))
        self.assertEqual((result.status, result.there), (Status.MET, FREE))

    def test_not_enough(self):
        result = self.result(space(FREE + 1))
        self.assertAnswer(result, Status.MISSING, Why.ROOM)
        self.assertEqual(result.there, FREE)

    def test_what_is_already_there_counts(self):
        files = {f"{self.FOLDER}/a": "x" * 60, f"{self.FOLDER}/deep/b": "x" * 40}
        self.assertEqual(self.result(space(FREE + 100), files=files).status, Status.MET)
        self.assertAnswer(self.result(space(FREE + 101), files=files), Status.MISSING, Why.ROOM)

    def test_hard_links_count_once(self):
        platform = self.machine(files={f"{self.FOLDER}/a": "x" * 60})
        folder = platform._root / self.FOLDER
        (folder / "again").hardlink_to(folder / "a")
        found = survey_needs(platform, catalog=catalog(space(FREE + 61)))
        self.assertEqual(found.repos[0].results[0].there, FREE + 60)

    def test_partly_unreadable(self):
        files = {f"{self.FOLDER}/a": "x" * 60, f"{self.FOLDER}/locked/b": "x"}
        need = space(FREE + 100)
        result = self.result(need, files=files, host=self.host(kind=DeniedHost))
        self.assertUnread(result, "/home/user/.local/share/models/locked", Reason.DENIED)
        # What could be read is enough: that something could not be read changes nothing.
        result = self.result(space(FREE + 60), files=files, host=self.host(kind=DeniedHost))
        self.assertEqual(result.status, Status.MET)

    def test_read_only(self):
        real = "/home/user/.local/share/models"
        files = {f"{self.FOLDER}/a": "x" * 60}
        for wanted, status in ((60, Status.MET), (61, Status.MISSING)):
            with self.subTest(wanted=wanted):
                result = self.result(space(wanted), files=files, host=self.host(read_only=(real,)))
                self.assertEqual((result.status, result.there), (status, 60))

    def test_a_link_to_a_card_that_is_not_mounted(self):
        result = self.result(space(1), links=[(self.FOLDER, CARD_LINK)])
        self.assertUnread(result, "/home/user/.local/share/models", Reason.MISSING)


class ServiceTest(Case):
    def test_listening_or_not(self):
        self.assertEqual(self.result(SERVICE).status, Status.MET)
        result = self.result(SERVICE, files={"proc/net/tcp": tcp((22, "0A"))})
        self.assertAnswer(result, Status.MISSING, Why.SILENT)

    def test_unreadable_table(self):
        result = self.result(SERVICE, without=["proc/net/tcp"])
        self.assertUnread(result, "/proc/net/tcp", Reason.MISSING)


class NoHomeTest(Case):
    ENVIRON = {name: value for name, value in ENVIRON.items() if name != "HOME"}

    def test_what_needs_it_is_unread_and_the_rest_is_judged(self):
        files = {"usr/bin/git": PROGRAM, "var/lib/example-sdk": None}
        needs = [
            tool("git"),
            tool("rustup"),
            space(1),
            tool("cmake", folders=("~/sdk",)),
            tool("cmake", folders=("~/sdk", "/var/lib/example-sdk")),
            SERVICE,
        ]
        git, rustup, room, lost, kept, service = self.results(needs, files=files, environ=self.ENVIRON)
        self.assertEqual([git.status, kept.status, service.status], [Status.MET] * 3)
        for result in (rustup, room, lost):
            self.assertUnread(result, "HOME", Reason.MISSING)


class SurveyTest(Case):
    def test_each_thing_is_asked_once(self):
        host = self.host(versions={"/usr/bin/python3": "Python 3.12.1"})
        platform = self.machine(files={"usr/bin/python3": PROGRAM}, host=host)
        needs = [tool("python3", version=">=3.10"), tool("cc", box="example-dev"), SERVICE, space(FREE + 1)]
        repos = {name: needs for name in ("a", "b", "c")}
        spies = {}
        for name in ("program", "listening", "boxes", "place", "folder"):
            patcher = mock.patch.object(platform, name, wraps=getattr(platform, name))
            spies[name] = patcher.start()
            self.addCleanup(patcher.stop)
        found = survey_needs(platform, catalog=catalog(**repos))
        self.assertEqual(len(found.repos), 3)
        self.assertEqual(len({tuple((r.status, r.why) for r in repo.results) for repo in found.repos}), 1)
        self.assertEqual(sorted(call.args[0] for call in spies["program"].call_args_list), ["cc", "distrobox", "python3"])
        for name in ("listening", "boxes", "place"):
            self.assertEqual(spies[name].call_count, 1, name)
        self.assertEqual(spies["folder"].call_count, 0)
        self.assertEqual([command for command in host.asked if command.startswith("/usr")], ["/usr/bin/python3 --version"])

    def test_a_reading_that_fails_is_not_repeated_nor_stops_the_rest(self):
        platform = self.machine(without=["proc/net/tcp"])
        with mock.patch.object(platform, "listening", wraps=platform.listening) as listening:
            found = survey_needs(platform, catalog=catalog(a=[SERVICE, tool("git")], b=[SERVICE]))
        self.assertEqual(listening.call_count, 1)
        self.assertEqual([r.status for r in found.repos[0].results], [Status.UNKNOWN, Status.MISSING])
        self.assertEqual(found.repos[1].results[0].problem.reason, Reason.MISSING)

    def test_one_repo(self):
        found = survey_needs(self.machine(), repo="b", catalog=catalog(a=[SERVICE], b=[]))
        self.assertEqual([(repo.repo, repo.results) for repo in found.repos], [("b", ())])

    def test_document(self):
        needs = [tool("python3", version=">=3.10"), space(FREE + 1), SERVICE, tool("cc", box="example-dev")]
        host = self.host(versions={"/usr/bin/python3": "Python 3.9.0"})
        platform = self.machine(files={"usr/bin/python3": PROGRAM}, host=host, without=["proc/net/tcp"])
        found = document(survey_needs(platform, catalog=catalog(a=needs, b=[]), clock=lambda: NOW))
        schema = json.loads((resources.files("gvsh") / "schemas" / "gvsh.need.0.schema.json").read_text("utf-8"))
        self.assertEqual(list(problems(found, schema, schema)), [])
        self.assertEqual((found["kind"], found["at"]), (KIND, "2000-01-01T00:00:00+00:00"))
        python, room, service, boxed = found["repos"][0]["needs"]
        self.assertEqual(python["found"], {"path": "/usr/bin/python3", "version": "3.9.0"})
        self.assertEqual((room["name"], room["bytes"], room["why"]), (MODELS, FREE + 1, "room"))
        self.assertEqual([need["there"] for need in (python, room, service, boxed)], [None, FREE, None, None])
        self.assertEqual(service["problem"], {"source": "/proc/net/tcp", "reason": "missing"})
        self.assertEqual((boxed["box"], boxed["status"], boxed["source"]), ("example-dev", "unknown", None))

    def test_names_that_are_not_text(self):
        need = tool("cmake", folders=("/var/a\udcff",))
        platform = self.machine(files={"var/a\udcff": None})
        found = document(survey_needs(platform, catalog=catalog(need)))
        self.assertEqual(found["repos"][0]["needs"][0]["found"]["path"], "/var/a\\xff")

    def test_adapters_agree(self):
        root = build(self, steam_deck())
        for adapter in (Linux, SteamOS):
            found = survey_needs(adapter(root, ENVIRON, self.host()), catalog=catalog(SERVICE))
            self.assertEqual(found.repos[0].results[0].status, Status.MET)


class CatalogTest(unittest.TestCase):
    def setUp(self):
        self.data = json.loads((resources.files("gvsh") / "catalogs" / "needs.json").read_text(encoding="utf-8"))
        self.catalog = load_catalog()
        self.needs = [need for repo in self.catalog.repos for need in repo.needs]

    def test_what_is_named_is_declared_and_what_is_declared_is_named(self):
        for kind, declared in ((Kind.TOOL, self.catalog.tools), (Kind.SERVICE, self.catalog.ports)):
            with self.subTest(kind=kind):
                self.assertEqual({need.name for need in self.needs if need.kind is kind}, set(declared))

    def test_entries_are_well_formed(self):
        for entry in self.data["repos"]:
            for need in entry["needs"]:
                self.assertEqual(len({"tool", "space", "service"} & set(need)), 1, need)
                self.assertLessEqual(set(need), {"tool", "space", "service", "use", "version", "bytes", "box", "folders", "source"})
        for need in self.needs:
            self.assertIsInstance(need.use, Use)
            if need.version is not None:
                self.assertRegex(need.version, CONSTRAINT)
                self.assertIsNotNone(CONSTRAINT.fullmatch(need.version), need)
                self.assertTrue(self.catalog.tools[need.name].version, f"{need.name} cannot say its version")
            self.assertEqual(need.kind is Kind.SPACE, need.bytes is not None, need)
        names = [repo.name for repo in self.catalog.repos]
        self.assertEqual(len(names), len(set(names)))

    def test_no_command_that_can_download(self):
        with_version = {name for name, entry in self.catalog.tools.items() if entry.version}
        self.assertEqual(with_version & {"cargo", "rustc", "npm", "corepack"}, set())

    def test_the_place_of_blender_has_the_version_that_is_asked(self):
        asked = {need.version.removeprefix("==") for need in self.needs if need.name == "blender"}
        self.assertEqual(len(asked), 1)
        version = asked.pop()
        for place in self.catalog.tools["blender"].places:
            self.assertIn(f"/{version}/", f"{place}/")

    def test_rustup_lists_the_versions_there_are(self):
        self.assertEqual({name for name, entry in self.catalog.tools.items() if entry.lists}, {"rustup"})


if __name__ == "__main__":
    unittest.main()
