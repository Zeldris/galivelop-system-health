"""Where the repo to measure is. Every clone here is made up."""

import errno
import unittest

from gvsh.platforms import Reason
from gvsh.workloads.checkout import NotFound, Problem, find
from tests.machines import ADAPTERS, SimulatedHost, build, each_adapter, failure

AT = "/srv/work"
ROOM = (1000, 500, 500, 100, 100)


def config(url: str | None = "https://example.com/someone/tool.git") -> str:
    origin = f'[remote "origin"]\n\turl = {url}\n' if url else ""
    return f"[core]\n\tbare = false\n{origin}"


def clone(path: str, name: str = "tool") -> dict[str, str]:
    return {f"{path}/.git/config": config(f"git@example.com:someone/{name}.git")}


def worktree(path: str, main: str) -> dict[str, str]:
    return {f"{path}/.git": f"gitdir: /{main}/.git/worktrees/{path.rpartition('/')[2]}\n"}


class Denying(SimulatedHost):
    """A host that is not let into what ends in one of these."""

    def __init__(self, *denied: str) -> None:
        super().__init__(spaces={"*": ROOM})
        self.denied = denied

    def folder(self, path):
        self._check(path)
        return super().folder(path)

    def text(self, path):
        self._check(path)
        return super().text(path)

    def _check(self, path):
        if str(path).endswith(self.denied):
            raise failure(errno.EACCES)


class CheckoutTest(unittest.TestCase):
    def on(self, files, check, host=None):
        each_adapter(self, files, check, host=host or SimulatedHost(spaces={"*": ROOM}))

    def finds(self, files, here, expected, folder=None, host=None):
        self.on(files, lambda platform: self.assertEqual(find(platform, "tool", here, folder), expected), host)

    def fails(self, files, here, reason, folder=None, folders=(), other=None, unread=(), host=None):
        def check(platform):
            with self.assertRaises(NotFound) as raised:
                find(platform, "tool", here, folder)
            found = raised.exception
            self.assertEqual(
                (found.reason, found.folders, found.other, [(error.source, error.reason) for error in found.unread]),
                (reason, folders, other, list(unread)),
            )

        self.on(files, check, host)


class GivenFolderTest(CheckoutTest):
    def test_a_clone_of_any_name(self):
        self.finds(clone("srv/work/any"), "/", f"{AT}/any", folder=f"{AT}/any")

    def test_relative_to_here(self):
        files = {**clone("srv/work/any"), "srv/other": None}
        self.finds(files, "/srv/other", f"{AT}/any", folder="../work/any/")

    def test_wins_over_where_one_is(self):
        files = {**clone("srv/work/one"), **clone("srv/work/two")}
        self.finds(files, f"{AT}/one", f"{AT}/two", folder=f"{AT}/two")

    def test_a_worktree_anywhere(self):
        files = {**clone("srv/work/main"), **worktree("tmp/tree", "srv/work/main")}
        self.finds(files, "/", "/tmp/tree", folder="/tmp/tree")

    def test_a_worktree_of_a_bare_repo(self):
        files = {
            "srv/store.git/config": config(),
            "tmp/tree/.git": "gitdir: /srv/store.git/worktrees/tree\n",
        }
        self.finds(files, "/", "/tmp/tree", folder="/tmp/tree")

    def test_of_another_repo(self):
        files = clone("srv/work/tool", "other")
        self.fails(files, "/", Problem.OTHER_REPO, f"{AT}/tool", (f"{AT}/tool",), "other")

    def test_without_origin_the_name_of_the_folder_does_not_count(self):
        files = {"srv/work/tool/.git/config": config(None)}
        self.fails(files, "/", Problem.OTHER_REPO, f"{AT}/tool", (f"{AT}/tool",))

    def test_a_submodule_and_a_broken_pointer(self):
        for pointer in ("gitdir: ../.git/modules/tool\n", "nothing", "gitdir: /gone/.git/worktrees/tool\n"):
            with self.subTest(pointer=pointer):
                files = {**clone("srv/work"), "srv/work/tool/.git": pointer}
                self.fails(files, "/", Problem.OTHER_REPO, f"{AT}/tool", (f"{AT}/tool",))

    def test_not_a_checkout(self):
        files = {
            **clone("srv/work/tool"),
            "srv/work/tool/src": None,
            "srv/work/tool.git/config": config(),
            "srv/work/plain": None,
            "srv/work/file": "",
        }
        for name in ("plain", "tool.git", "tool/src", "file", "absent"):
            with self.subTest(name=name):
                self.fails(files, "/", Problem.NOT_A_CHECKOUT, f"{AT}/{name}", (f"{AT}/{name}",))

    def test_denied(self):
        given = f"{AT}/tool"
        for denied in ("srv/work/tool", "tool/.git/config"):
            with self.subTest(denied=denied):
                source = given if denied == "srv/work/tool" else f"{given}/.git/config"
                self.fails(
                    clone("srv/work/tool"), "/", Problem.UNREADABLE, given, (given,),
                    unread=[(source, Reason.DENIED)], host=Denying(denied),
                )

    def test_a_link(self):
        root = build(self, clone("srv/work/tool"))
        (root / "srv/link").symlink_to("work/tool")
        (root / "srv/nowhere").symlink_to("gone")
        for adapter in ADAPTERS:
            with self.subTest(adapter=adapter.name):
                platform = adapter(root, {}, SimulatedHost(spaces={"*": ROOM}))
                self.assertEqual(find(platform, "tool", "/", "/srv/link"), f"{AT}/tool")
                self.assertEqual(find(platform, "tool", "/srv/link"), f"{AT}/tool")
                with self.assertRaises(NotFound) as raised:
                    find(platform, "tool", "/", "/srv/nowhere")
                self.assertIs(raised.exception.reason, Problem.NOT_A_CHECKOUT)


class HereTest(CheckoutTest):
    def test_a_folder_inside_the_clone(self):
        files = {**clone("srv/work/any"), "srv/work/any/src/deep": None}
        self.finds(files, f"{AT}/any/src/deep", f"{AT}/any")

    def test_the_worktree_one_is_in(self):
        files = {**clone("srv/work/main"), **worktree("tmp/tree", "srv/work/main"), "tmp/tree/src": None}
        self.finds(files, "/tmp/tree/src", "/tmp/tree")

    def test_the_one_one_is_in_wins_over_those_beside(self):
        files = {**clone("srv/work/one"), **clone("srv/work/two")}
        self.finds(files, f"{AT}/two", f"{AT}/two")

    def test_beside_the_clone_of_another_repo(self):
        files = {**clone("srv/work/other", "other"), "srv/work/other/src": None, **clone("srv/work/tool")}
        self.finds(files, f"{AT}/other/src", f"{AT}/tool")

    def test_in_no_clone(self):
        files = {"srv/work/plain": None, **clone("srv/work/tool")}
        self.finds(files, f"{AT}/plain", f"{AT}/tool")

    def test_right_in_here(self):
        self.finds(clone("srv/work/tool"), AT, f"{AT}/tool")

    def test_one_level_only(self):
        files = {**clone("srv/work/group/tool"), **clone("srv/tool/deeper/tool"), "srv/work/plain": None}
        self.fails(files, f"{AT}/plain", Problem.NONE_FOUND)

    def test_only_main_clones_beside(self):
        files = {
            **clone("srv/far/main"),
            **worktree("srv/work/tree", "srv/far/main"),
            "srv/work/tool.git/config": config(),
            "srv/work/module/.git": "gitdir: ../.git/modules/module\n",
            "srv/work/bare-of-origin/.git/config": config(None),
        }
        self.fails(files, AT, Problem.NONE_FOUND)

    def test_from_a_worktree_nested_in_a_clone(self):
        nested = "srv/work/other/.claude/worktrees/x"
        files = {**clone("srv/work/other", "other"), **worktree(nested, "srv/work/other"), **clone("srv/work/tool")}
        self.finds(files, f"/{nested}", f"{AT}/tool")

    def test_a_submodule_is_part_of_the_clone_around(self):
        files = {
            **clone("srv/work/other", "other"),
            "srv/work/other/vendor/lib/.git": "gitdir: ../../.git/modules/lib\n",
            **clone("srv/work/tool"),
        }
        self.finds(files, f"{AT}/other/vendor/lib", f"{AT}/tool")

    def test_several_that_fit(self):
        files = {**clone("srv/work/b"), **clone("srv/work/a"), **clone("srv/work/other", "other")}
        for here in (AT, f"{AT}/other"):
            with self.subTest(here=here):
                self.fails(files, here, Problem.SEVERAL, folders=(f"{AT}/a", f"{AT}/b"))

    def test_the_names_of_origin(self):
        for url in (
            "https://example.com/someone/tool",
            "https://example.com/someone/tool.git/",
            "git@example.com:someone/tool.git",
            "ssh://git@example.com:22/someone/tool",
            "/srv/repos/tool/",
        ):
            with self.subTest(url=url):
                self.finds({"srv/work/any/.git/config": config(url)}, AT, f"{AT}/any")
        with self.subTest("as the catalogue writes it"):
            self.fails({"srv/work/any/.git/config": config("https://example.com/a/Tool")}, AT, Problem.NONE_FOUND)

    def test_the_top_of_the_filesystem(self):
        self.finds(clone("tool"), "/", "/tool")
        self.fails(clone("srv/work/tool"), "/", Problem.NONE_FOUND)

    def test_the_home(self):
        self.finds(clone("home/user/tool"), "/home/user", "/home/user/tool")
        self.finds({"home/user": None, **clone("home/example")}, "/home/user", "/home/example")

    def test_a_home_that_is_a_clone(self):
        files = {**clone("home/user", "dotfiles"), **clone("home/user/repos/tool")}
        self.finds(files, "/home/user/repos", "/home/user/repos/tool")

    def test_a_link_beside_is_not_followed(self):
        root = build(self, {**clone("srv/far/tool"), "srv/work": None})
        (root / "srv/work/link").symlink_to("../far/tool")
        for adapter in ADAPTERS:
            with self.subTest(adapter=adapter.name):
                with self.assertRaises(NotFound) as raised:
                    find(adapter(root, {}, SimulatedHost(spaces={"*": ROOM})), "tool", AT)
                self.assertIs(raised.exception.reason, Problem.NONE_FOUND)

    def test_what_is_denied_is_told_if_nothing_fits(self):
        files = {**clone("srv/work/closed"), **clone("srv/work/shut"), "srv/work/plain": None}
        self.fails(
            files, f"{AT}/plain", Problem.NONE_FOUND,
            unread=[(f"{AT}/closed", Reason.DENIED), (f"{AT}/shut/.git/config", Reason.DENIED)],
            host=Denying("work/closed", "shut/.git/config"),
        )

    def test_a_denied_folder_around_one_that_fits(self):
        files = {**clone("srv/work/closed"), **clone("srv/work/tool")}
        self.finds(files, AT, f"{AT}/tool", host=Denying("work/closed"))

    def test_a_denied_parent(self):
        files = {"srv/work/plain": None}
        self.fails(
            files, f"{AT}/plain", Problem.NONE_FOUND, unread=[(AT, Reason.DENIED)], host=Denying("srv/work"),
        )

    def test_names_that_are_not_utf8(self):
        name = "caf\udce9"
        files = {**clone(f"srv/{name}/{name}"), f"srv/{name}/{name}/{name}": None}
        self.finds(files, f"/srv/{name}/{name}/{name}", f"/srv/{name}/{name}")
        self.finds(files, f"/srv/{name}", f"/srv/{name}/{name}")


if __name__ == "__main__":
    unittest.main()
