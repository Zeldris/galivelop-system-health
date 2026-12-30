"""Where the repo to measure is. Every clone here is made up."""

import errno
import unittest

from gvsh.platforms import Folder, Reason
from gvsh.workloads.checkout import Checkout, NotFound, Problem, find
from tests.machines import ADAPTERS, SimulatedHost, build, failure

AT = "/srv/work"
ROOM = (1000, 500, 500, 100, 100)


def config(url: str | None = "https://example.com/someone/tool.git") -> str:
    origin = f'[remote "origin"]\n\turl = {url}\n' if url else ""
    return f"[core]\n\tbare = false\n{origin}"


def clone(path: str, name: str = "tool") -> dict[str, str]:
    return {f"{path}/.git/config": config(f"git@example.com:someone/{name}.git")}


def worktree(path: str, main: str) -> dict[str, str]:
    return {f"{path}/.git": f"gitdir: /{main}/.git/worktrees/{path.rpartition('/')[2]}\n"}


def apart(path: str) -> dict[str, str]:
    """A clone of `git clone --separate-git-dir`."""
    return {f"{path}/.git": "gitdir: /srv/store/apart\n", "srv/store/apart/config": config()}


def bare(path: str, name: str = "tool") -> dict[str, str]:
    """A folder that keeps a bare repo in `.git`, and its worktree `main` inside."""
    text = config(f"git@example.com:someone/{name}.git").replace("bare = false", "bare = true")
    return {
        f"{path}/.git/config": text,
        f"{path}/.git/worktrees/main/commondir": "../..\n",
        f"{path}/main/.git": f"gitdir: /{path}/.git/worktrees/main\n",
        f"{path}/main/src": None,
        f"{path}/docs": None,
    }


def bare_by_pointer(path: str) -> dict[str, str]:
    return {file.replace("/.git/", "/.bare/"): text and text.replace("/.git/", "/.bare/")
            for file, text in bare(path).items()} | {f"{path}/.git": "gitdir: ./.bare\n"}


def bare_by_worktree(path: str) -> dict[str, str]:
    own = config().replace("\tbare = false\n", "") + "[extensions]\n\tworktreeConfig = true\n"
    return {**bare(path), f"{path}/.git/config": own, f"{path}/.git/config.worktree": "[core]\n\tbare = true\n"}


BARES = (bare, bare_by_pointer, bare_by_worktree)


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


class Unasked(SimulatedHost):
    """A host where the `.git` of one folder could not be asked what it is."""

    def __init__(self, folder: str) -> None:
        super().__init__(spaces={"*": ROOM})
        self.closed = folder

    def folder(self, path):
        found = super().folder(path)
        if not str(path).endswith(self.closed):
            return found
        return Folder(found.size, tuple(name for name in found.folders if name != ".git"), found.files, (), 1)


class CheckoutTest(unittest.TestCase):
    def on(self, files, check, host=None, links=None):
        """`links` are symbolic links and where they lead."""
        host = host or SimulatedHost(spaces={"*": ROOM})
        root = build(self, files)
        for name, target in (links or {}).items():
            (root / name).symlink_to(target)
        for adapter in ADAPTERS:
            with self.subTest(adapter=adapter.name):
                check(adapter(root, {}, host))

    def finds(self, files, here, expected, folder=None, host=None, unread=(), links=None):
        def check(platform):
            found = find(platform, "tool", here, folder)
            self.assertEqual(
                (found.folder, [(error.source, error.reason) for error in found.unread]), (expected, list(unread)),
            )

        self.on(files, check, host, links)

    def fails(self, files, here, reason, folder=None, folders=(), other=None, unread=(), host=None, links=None):
        def check(platform):
            with self.assertRaises(NotFound) as raised:
                find(platform, "tool", here, folder)
            found = raised.exception
            self.assertEqual(
                (found.reason, found.folders, found.other, [(error.source, error.reason) for error in found.unread]),
                (reason, folders, other, list(unread)),
            )

        self.on(files, check, host, links)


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

    def test_a_submodule(self):
        for name, module in ((name, f"srv/work/.git/modules/{name}/config") for name in ("tool", "lib")):
            with self.subTest(name=name):
                files = {
                    **clone("srv/work", "other"),
                    "srv/work/part/.git": f"gitdir: ../.git/modules/{name}\n",
                    module: config(f"https://example.com/someone/{name}"),
                }
                if name == "tool":
                    self.finds(files, "/", f"{AT}/part", folder=f"{AT}/part")
                else:
                    self.fails(files, "/", Problem.OTHER_REPO, f"{AT}/part", (f"{AT}/part",), "lib")

    def test_a_broken_pointer(self):
        """It is not known whose it is, which is not that it is of another repo."""
        given = f"{AT}/tool"
        for pointer, source, reason in (
            ("nothing", f"{given}/.git", Reason.MALFORMED),
            ("gitdir: ../.git/modules/tool\n", f"{AT}/.git/modules/tool/config", Reason.MISSING),
            ("gitdir: /gone/.git/worktrees/tool\n", "/gone/.git/config", Reason.MISSING),
        ):
            with self.subTest(pointer=pointer):
                files = {**clone("srv/work"), "srv/work/tool/.git": pointer}
                self.fails(files, "/", Problem.UNREADABLE, given, (given,), unread=[(source, reason)])

    def test_a_clone_with_its_git_folder_apart(self):
        self.finds(apart("srv/work/any"), "/", f"{AT}/any", folder=f"{AT}/any")

    def test_a_worktree_of_a_bare_repo_of_any_name(self):
        files = {
            "srv/bare/config": config(),
            "srv/bare/worktrees/tree/commondir": "../..\n",
            "tmp/tree/.git": "gitdir: /srv/bare/worktrees/tree\n",
        }
        self.finds(files, "/", "/tmp/tree", folder="/tmp/tree")

    def test_a_git_that_is_a_link(self):
        given = f"{AT}/a"
        files = {"srv/store/config": config(), "srv/pointer": "gitdir: /srv/store\n", "srv/work/a": None}
        for target in ("../../store", "../../pointer"):
            with self.subTest(target=target):
                self.fails(
                    files, "/", Problem.UNREADABLE, given, (given,), unread=[(f"{given}/.git", Reason.FAILED)],
                    links={"srv/work/a/.git": target},
                )
        with self.subTest("that leads nowhere, which git does not see either"):
            self.fails(files, "/", Problem.NOT_A_CHECKOUT, given, (given,), links={"srv/work/a/.git": "gone"})

    def test_the_address(self):
        address = "https://user:password@example.com/someone/tool.git?token=password"
        files = {"srv/work/tool/.git/config": config(address), "srv/work/tool/src": None, "srv/work/plain": None}

        def check(platform):
            expected = Checkout(f"{AT}/tool", "https://example.com/someone/tool.git", ())
            for here, folder in (("/", f"{AT}/tool"), (f"{AT}/tool/src", None), (f"{AT}/plain", None)):
                with self.subTest(here=here):
                    self.assertEqual(find(platform, "tool", here, folder), expected)

        self.on(files, check)

    def test_not_a_checkout(self):
        files = {
            **clone("srv/work/tool"),
            "srv/work/tool/src": None,
            "srv/work/tool.git/config": config(),
            "srv/work/plain": None,
        }
        for name in ("plain", "tool.git", "tool/src", "absent"):
            with self.subTest(name=name):
                self.fails(files, "/", Problem.NOT_A_CHECKOUT, f"{AT}/{name}", (f"{AT}/{name}",))

    def test_a_folder_that_only_keeps_a_bare_repo(self):
        given = f"{AT}/tool"
        for kind in BARES:
            with self.subTest(kind.__name__):
                files = kind("srv/work/tool")
                self.fails(files, "/", Problem.NOT_A_CHECKOUT, given, (given,))
                self.finds(files, "/", f"{given}/main", folder=f"{given}/main")

    def test_denied(self):
        given = f"{AT}/tool"
        for denied in ("srv/work/tool", "tool/.git/config"):
            with self.subTest(denied=denied):
                source = given if denied == "srv/work/tool" else f"{given}/.git/config"
                self.fails(
                    clone("srv/work/tool"), "/", Problem.UNREADABLE, given, (given,),
                    unread=[(source, Reason.DENIED)], host=Denying(denied),
                )

    def test_what_cannot_be_resolved(self):
        """A link to a closed folder is not that there is no checkout."""
        for number, reason in ((errno.EACCES, Reason.DENIED), (errno.EIO, Reason.FAILED)):
            with self.subTest(reason=reason):
                host = SimulatedHost(spaces={"*": failure(number)})
                self.fails(
                    clone("srv/closed/tool"), "/", Problem.UNREADABLE, "/srv/link", ("/srv/link",),
                    unread=[("/srv/closed/tool", reason)], host=host, links={"srv/link": "closed/tool"},
                )
        with self.subTest("a file"):
            given = f"{AT}/file"
            self.fails(
                {"srv/work/file": ""}, "/", Problem.UNREADABLE, given, (given,), unread=[(given, Reason.FAILED)],
            )

    def test_a_link(self):
        root = build(self, clone("srv/work/tool"))
        (root / "srv/link").symlink_to("work/tool")
        (root / "srv/nowhere").symlink_to("gone")
        for adapter in ADAPTERS:
            with self.subTest(adapter=adapter.name):
                platform = adapter(root, {}, SimulatedHost(spaces={"*": ROOM}))
                self.assertEqual(find(platform, "tool", "/", "/srv/link").folder, f"{AT}/tool")
                self.assertEqual(find(platform, "tool", "/srv/link").folder, f"{AT}/tool")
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
            "srv/work/module/.git": "gitdir: ../../far/main/.git/modules/module\n",
            "srv/far/main/.git/modules/module/config": config(),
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
            "srv/work/other/.git/modules/lib/config": config(),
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
        self.finds(
            files, AT, f"{AT}/tool", host=Denying("work/closed"), unread=[(f"{AT}/closed", Reason.DENIED)],
        )

    def test_what_is_beside_and_cannot_be_judged(self):
        for name, files, links, error in (
            ("config", {"srv/work/a/.git/config": "nothing"}, {}, ("/srv/work/a/.git/config", Reason.MALFORMED)),
            ("pointer", {"srv/work/a/.git": "nothing"}, {}, ("/srv/work/a/.git", Reason.MALFORMED)),
            ("link", {"srv/work/a": None}, {"srv/work/a/.git": "../../far"}, ("/srv/work/a/.git", Reason.FAILED)),
        ):
            with self.subTest(name):
                self.finds(
                    {**files, **clone("srv/work/b"), "srv/far/config": config()}, AT, f"{AT}/b",
                    unread=[error], links=links,
                )

    def test_several_and_one_denied(self):
        files = {**clone("srv/work/a"), **clone("srv/work/b"), **clone("srv/work/c")}
        self.fails(
            files, AT, Problem.SEVERAL, folders=(f"{AT}/a", f"{AT}/b"), host=Denying("c/.git/config"),
            unread=[(f"{AT}/c/.git/config", Reason.DENIED)],
        )

    def test_a_denied_parent(self):
        """The folder that cannot be listed could be the clone one is in."""
        files = {"srv/work/plain": None}
        self.fails(
            files, f"{AT}/plain", Problem.UNREADABLE, folders=(AT,), unread=[(AT, Reason.DENIED)],
            host=Denying("srv/work"),
        )

    def test_a_denied_parent_of_the_main_one(self):
        files = {**clone("srv/work/other", "other"), **worktree("tmp/tree", "srv/work/other")}
        self.fails(
            files, "/tmp/tree", Problem.NONE_FOUND, unread=[(AT, Reason.DENIED)], host=Denying("srv/work"),
        )

    def test_the_one_one_is_in_is_not_known(self):
        """Then the one beside, which fits, is not given in its place."""
        a, b = f"{AT}/a", clone("srv/work/b")
        inside = {"srv/work/a/src": None}
        big = {"srv/work/a/.git/config": config() + "#" * 65536}
        for name, files, host, error in (
            ("denied config", clone("srv/work/a"), Denying("a/.git/config"), (f"{a}/.git/config", Reason.DENIED)),
            ("big config", big, None, (f"{a}/.git/config", Reason.FAILED)),
            ("odd config", {"srv/work/a/.git/config": "x"}, None, (f"{a}/.git/config", Reason.MALFORMED)),
            ("no config", {"srv/work/a/.git": None}, None, (f"{a}/.git/config", Reason.MISSING)),
            ("denied pointer", worktree("srv/work/a", "srv/far"), Denying("a/.git"), (f"{a}/.git", Reason.DENIED)),
            ("odd pointer", {"srv/work/a/.git": "x"}, None, (f"{a}/.git", Reason.MALFORMED)),
            ("unasked", clone("srv/work/a"), Unasked("work/a"), (f"{a}/.git", Reason.FAILED)),
            ("denied folder", clone("srv/work/a"), Denying("work/a"), (a, Reason.DENIED)),
        ):
            for here in (a, f"{a}/src"):
                with self.subTest(name, here=here):
                    self.fails(
                        {**files, **b, **inside}, here, Problem.UNREADABLE, folders=(a,), unread=[error], host=host,
                    )

    def test_the_one_one_is_in_has_a_link_as_git(self):
        self.fails(
            {**clone("srv/work/b"), "srv/store/config": config(), "srv/work/a": None}, f"{AT}/a",
            Problem.UNREADABLE, folders=(f"{AT}/a",), unread=[(f"{AT}/a/.git", Reason.FAILED)],
            links={"srv/work/a/.git": "../../store"},
        )

    def test_a_denied_worktree_inside_its_main_one(self):
        """The main one can be on another branch."""
        nested = "srv/work/tool/.claude/worktrees/x"
        self.fails(
            {**clone("srv/work/tool"), **worktree(nested, "srv/work/tool")}, f"/{nested}", Problem.UNREADABLE,
            folders=(f"/{nested}",), unread=[(f"/{nested}", Reason.DENIED)], host=Denying("worktrees/x"),
        )

    def test_here_cannot_be_resolved(self):
        host = SimulatedHost(spaces={"*": failure(errno.EACCES)})
        self.fails(
            clone("srv/work/tool"), AT, Problem.UNREADABLE, folders=(AT,), unread=[(AT, Reason.DENIED)], host=host,
        )

    def test_a_clone_with_its_git_folder_apart(self):
        files = {**apart("srv/work/a"), "srv/work/plain": None}
        self.finds(files, f"{AT}/plain", f"{AT}/a")
        files.update(clone("srv/work/b"))
        self.finds(files, f"{AT}/a", f"{AT}/a")
        self.fails(files, f"{AT}/plain", Problem.SEVERAL, folders=(f"{AT}/a", f"{AT}/b"))

    def test_in_a_worktree_of_a_bare_repo_of_any_name(self):
        files = {
            "srv/bare/config": config(),
            "srv/bare/worktrees/t/commondir": "../..\n",
            "srv/work/t/.git": "gitdir: /srv/bare/worktrees/t\n",
            **clone("srv/work/b"),
        }
        self.finds(files, f"{AT}/t", f"{AT}/t")
        with self.subTest("beside it does not count"):
            self.finds(files, AT, f"{AT}/b")

    def test_a_folder_that_only_keeps_a_bare_repo(self):
        for kind in BARES:
            files = {**kind("srv/work/tool"), "srv/work/plain": None}
            for here in (AT, f"{AT}/plain", f"{AT}/tool", f"{AT}/tool/docs"):
                with self.subTest(kind.__name__, here=here):
                    self.fails(files, here, Problem.NONE_FOUND)
            for here in (f"{AT}/tool/main", f"{AT}/tool/main/src"):
                with self.subTest(kind.__name__, here=here):
                    self.finds(files, here, f"{AT}/tool/main")
            with self.subTest(kind.__name__, beside="a clone"):
                self.finds({**files, **clone("srv/work/normal")}, AT, f"{AT}/normal")

    def test_a_bare_repo_whose_config_is_not_understood(self):
        files = bare("srv/work/tool")
        files["srv/work/tool/.git/config"] += "nothing that git writes\n"
        error = (f"{AT}/tool/.git/config", Reason.MALFORMED)
        self.fails(files, f"{AT}/tool", Problem.UNREADABLE, folders=(f"{AT}/tool",), unread=[error])
        self.fails(files, AT, Problem.NONE_FOUND, unread=[error])

    def test_beside_a_worktree_whose_main_one_is_a_store(self):
        module = "srv/far/.git/modules/lib"
        for name, store in (("submodule", module), ("bare", "srv/stores/lib.git")):
            with self.subTest(name):
                files = {
                    f"{store}/config": config("https://example.com/someone/lib"),
                    f"{store}/worktrees/tree/commondir": "../..\n",
                    "srv/work/tree/.git": f"gitdir: /{store}/worktrees/tree\n",
                    "srv/work/tree/src": None,
                }
                self.finds({**files, **clone("srv/work/tool")}, f"{AT}/tree/src", f"{AT}/tool")
                self.fails(files, f"{AT}/tree/src", Problem.NONE_FOUND)

    def test_beside_a_worktree_and_beside_its_main_one(self):
        files = {**clone("srv/work/other", "other"), **worktree("tmp/tree", "srv/work/other"), **clone("tmp/tool")}
        self.finds(files, "/tmp/tree", "/tmp/tool")
        self.fails(
            {**files, **clone("srv/work/tool")}, "/tmp/tree", Problem.SEVERAL, folders=(f"{AT}/tool", "/tmp/tool"),
        )

    def test_a_submodule_of_a_clone_with_its_git_folder_apart(self):
        files = {
            "srv/work/app/.git": "gitdir: /srv/store/app\n",
            "srv/store/app/config": config("https://example.com/someone/app"),
            "srv/work/app/tool/.git": "gitdir: ../../../store/app/modules/tool\n",
            "srv/store/app/modules/tool/config": f"{config()}[core]\n\tworktree = ../../../../work/app/tool\n",
        }
        for here in (f"{AT}/app", f"{AT}/app/tool"):
            with self.subTest(here=here):
                self.fails(files, here, Problem.NONE_FOUND)
                self.finds({**files, **clone("srv/work/b")}, here, f"{AT}/b")

    def test_names_that_are_not_utf8(self):
        name = "caf\udce9"
        files = {**clone(f"srv/{name}/{name}"), f"srv/{name}/{name}/{name}": None}
        self.finds(files, f"/srv/{name}/{name}/{name}", f"/srv/{name}/{name}")
        self.finds(files, f"/srv/{name}", f"/srv/{name}/{name}")


if __name__ == "__main__":
    unittest.main()
