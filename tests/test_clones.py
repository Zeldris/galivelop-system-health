"""What the files of git say of a clone. Every one here is made up."""

import unittest

from gvsh.clones import read_origin
from gvsh.platforms import Reason
from tests.machines import each_adapter

URL = "git@example.com:me/tool.git"
SHOWN = "example.com:me/tool.git"
ORIGIN = '[remote "origin"]\n'
CONFIG = f"{ORIGIN}\turl = {URL}\n"


class Reading(unittest.TestCase):
    def read(self, files, check):
        """`check` gets a function that gives the origin of a folder."""
        each_adapter(self, files, lambda platform: check(
            lambda path: read_origin(platform, path, platform.folder(path))
        ))


class OriginTest(Reading):
    def configs(self, configs, expected):
        """Each config gives `expected`: (name, url, why it is not known)."""
        def check(origin):
            for number, config in enumerate(configs):
                with self.subTest(config=config):
                    found = origin(f"/{number}")
                    source = f"/{number}/.git/config" if expected[2] else None
                    self.assertEqual(
                        (found.name, found.url, found.error and found.error.reason), expected,
                    )
                    self.assertEqual(found.error and found.error.source, source)

        self.read({f"{number}/.git/config": config for number, config in enumerate(configs)}, check)

    def test_the_syntax_of_git(self):
        self.configs(
            (
                CONFIG,
                CONFIG.rstrip("\n"),
                f"\ufeff{CONFIG}",
                CONFIG.replace("\n", "\r\n"),
                CONFIG.replace("url", "URL"),
                CONFIG.replace("remote", "Remote"),
                CONFIG.replace(" = ", "="),
                CONFIG.replace("]", "] # main"),
                CONFIG.replace("]", "] "),
                CONFIG.replace("[", "\t["),
                CONFIG.replace("]\n", "]"),
                CONFIG.replace("remote ", "remote \t "),
                CONFIG.replace("origin", "or\\igin"),
                f"[remote.origin]\nurl = {URL}\n",
                f"{ORIGIN}\tfetch = x\n[core]\n\tbare = false\n{CONFIG}",
                f'{ORIGIN}\turl = "{URL}"\n',
                f'{ORIGIN}\turl = git@example.com:"me/tool".git\n',
                f"{ORIGIN}\turl = {URL}  # main\n",
                f"{ORIGIN}\turl = {URL} ; before me/other\n",
                f"{ORIGIN}\turl = git@example.com:me/\\\ntool.git\n",
                f"{ORIGIN}\t# url = me/other\n\t; [x\n\turl = {URL}\n",
                f"{CONFIG}\turl = git@example.com:me/other.git\n",
                f"{CONFIG}\tprune\n\tpushurl = me/other\n",
                f'[remote "fork"]\n\turl = me/other\n{CONFIG}',
                f'[url "me/other"]\n\tpushInsteadOf = {URL}\n{CONFIG}',
            ),
            ("tool", SHOWN, None),
        )

    def test_the_name_is_not_that_of_a_comment(self):
        self.configs(
            (f"{ORIGIN}\turl = git@example.com:me/other.git ; before me/tool\n",),
            ("other", "example.com:me/other.git", None),
        )

    def test_without_an_origin(self):
        self.configs(
            (
                "",
                "[core]\n\tbare = false\n",
                f"{ORIGIN}\tfetch = x\n",
                f"{ORIGIN}\tpushurl = {URL}\n",
                f'{ORIGIN}\tfetch = x\n\t[remote "fork"]\n\turl = {URL}\n',
                f'[remote "Origin"]\n\turl = {URL}\n',
            ),
            ("", "", None),
        )

    def test_what_is_not_known(self):
        self.configs(
            (
                f"{ORIGIN}\turl =\n\tpushurl = {URL}\n",
                f"{ORIGIN}\turl\n",
                f"{CONFIG}\turl =\n",
                f"{CONFIG}[include]\n\tpath = extra\n",
                f'{CONFIG}[includeIf "gitdir:/srv/"]\n\tpath = extra\n',
                f'{CONFIG}[url "git@example.com:me/other"]\n\tinsteadOf = {URL}\n',
                f"{CONFIG}[url.x]\n\tINSTEADOF = y\n",
                f"{CONFIG}nothing that git writes\n",
                f"{CONFIG}[core\n",
                f'{CONFIG}[remote "x" ]\n',
                f'{ORIGIN}\turl = "{URL}\n',
                f"{ORIGIN}\turl = me\\/tool\n",
                f"url = x\n{CONFIG}",
                f"{CONFIG}\0",
            ),
            ("", "", Reason.MALFORMED),
        )

    def test_the_address_carries_no_secret(self):
        shown = {
            "https://user:password@example.com/me/tool.git": "https://example.com/me/tool.git",  # gw-allow-secret
            "https://example.com/me/tool#password": "https://example.com/me/tool",  # gw-allow-secret
            "https://password@example.com:8443/me/tool": "https://example.com:8443/me/tool",
            "https://example.com/me/tool?mail=a@b&token=password": "https://example.com/me/tool",  # gw-allow-secret
            "ssh://git@[::1]:22/me/tool": "ssh://[::1]:22/me/tool",
            "user:password@example.com/me/tool": "example.com/me/tool",
            "example.com:tool": "example.com:tool",
            "file:///srv/a@b/tool.git": "file:///srv/a@b/tool.git",
            "../tool/": "../tool/",
            "tool": "tool",
        }
        for url, expected in shown.items():
            with self.subTest(url=url):
                self.configs((f'{ORIGIN}\turl = "{url}"\n',), ("tool", expected, None))
        # git would not get anywhere with these: what is before the first `/`, `?` or `#` is not a host.
        for url in (
            "https://user:se/cret@example.com/me/tool",
            "https://user:se#cret@example.com/me/tool",
            "example.com/me/tool?token=password",
            "https://example.com",
            "/srv/repos/.",
        ):
            with self.subTest(url=url):
                self.configs((f'{ORIGIN}\turl = "{url}"\n',), ("", "", Reason.MALFORMED))


class PointerTest(Reading):
    def test_where_git_would_read_it(self):
        """What is worktree or submodule, and which the main one is."""
        files = {
            "store/apart/config": CONFIG,
            "store/worktrees/tool/config": CONFIG,
            "store/bare/config": CONFIG,
            "store/bare/worktrees/t/commondir": "../..\n",
            "store/bare/worktrees/t/modules/lib/config": CONFIG,
            "store/named.git/config": CONFIG,
            "store/named.git/worktrees/t/commondir": "/store/named.git\n",
            "work/main/.git/config": CONFIG,
            "work/main/.git/modules/lib/config": CONFIG,
            "work/main/.git/modules/lib/worktrees/t/commondir": "../..\n",
        }
        targets = {
            "/store/apart": ("", False, False),
            "../store/apart\r\n": ("", False, False),
            "/store/worktrees/tool": ("", False, False),
            "/store/bare/worktrees/t": ("/store/bare", True, False),
            "/store/bare/worktrees/pruned": ("/store/bare", True, False),
            "/store/bare/worktrees/t/modules/lib": ("", False, True),
            "/store/named.git/worktrees/t": ("/store/named", True, False),
            "../work/main/.git/worktrees/pruned": ("/work/main", True, False),
            "/work/main/.git/modules/lib": ("", False, True),
            "/work/main/.git/modules/lib/worktrees/t": ("/work/main/.git/modules/lib", True, False),
        }
        files.update({f"at-{number}/.git": f"gitdir: {target}\n" for number, target in enumerate(targets)})

        def check(origin):
            for number, (target, (main, worktree, submodule)) in enumerate(targets.items()):
                with self.subTest(target=target):
                    path = f"/at-{number}"
                    found = origin(path)
                    self.assertEqual(
                        (found.name, found.url, found.main, found.worktree, found.submodule, found.error),
                        ("tool", SHOWN, main or path, worktree, submodule, None),
                    )

        self.read(files, check)

    def test_a_pointer_that_leads_nowhere(self):
        pointers = {
            "nothing": ("/at/.git", Reason.MALFORMED),
            "gitdir: \n": ("/at/.git", Reason.MALFORMED),
            "gitdir: /gone/tool.git\n": ("/gone/tool.git/config", Reason.MISSING),
            "gitdir: /gone/worktrees/t\n": ("/gone/config", Reason.MISSING),
        }
        for pointer, expected in pointers.items():
            with self.subTest(pointer=pointer):
                def check(origin, expected=expected):
                    found = origin("/at")
                    self.assertEqual((found.name, found.error.source, found.error.reason), ("", *expected))

                self.read({"at/.git": pointer}, check)


if __name__ == "__main__":
    unittest.main()
