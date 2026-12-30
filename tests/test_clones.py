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
            "/srv/a@b/c::d/tool": "/srv/a@b/c::d/tool",
            "git@[::1]:me/tool": "[::1]:me/tool",
            "[::1]:tool": "[::1]:tool",
            "../tool/": "../tool/",
            "git@example.com:me/a@b/tool": "example.com:me/a@b/tool",
            "git@[::1]:/srv/a@b/tool": "[::1]:/srv/a@b/tool",
            "https://example.com/@me/tool": "https://example.com/@me/tool",
            "/srv/a@b:c/tool": "/srv/a@b:c/tool",
            "../a@b:c/tool": "../a@b:c/tool",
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
            "hg::https://user:password@example.com/me/tool",  # gw-allow-secret
            "https://tok/en@example.com/me/tool",
            "https://user:12/cret@example.com/me/tool",
            "user:se/cret@example.com:me/tool",
            "se/cret@example.com:me/tool",
            "ext::ssh user:password@example.com me/tool",  # gw-allow-secret
            "odd_scheme://user:se/cret@example.com/me/tool",
            "https://tok/en#x@example.com/me/tool",
            "https://tok/@example.com/me/tool",
            "https://user:12/@example.com/me/tool",
            "user:se/@example.com:me/tool",
            "//user:se/cret@example.com:22/me/tool",
        ):
            with self.subTest(url=url):
                self.configs((f'{ORIGIN}\turl = "{url}"\n',), ("", "", Reason.MALFORMED))

    def test_a_name_to_label_it_when_it_is_not_known(self):
        guesses = {
            f"[include]\n\tpath = extra\n{CONFIG}": "tool",
            f"{CONFIG}[url.x]\n\tinsteadOf = y\n": "tool",
            f"nothing that git writes\n{CONFIG}": "tool",
            f'[remote "x" ]\n\turl = me/other\n{CONFIG}': "tool",
            f'{ORIGIN}\tfetch = x\n[remote "x" ]\n\turl = me/other\n': "",
            f"{ORIGIN}\turl = me\\/tool\n": "tool",
            f'{ORIGIN}\turl = "{URL}\n': "tool",
            f"{ORIGIN}\turl =\n\turl = {URL}\n": "tool",
            f"{ORIGIN}\turl = https://user:se/cret@example.com/me/tool\n": "tool",
            f"{ORIGIN}\turl = hg::https://user:password@example.com/me/tool\n": "tool",  # gw-allow-secret
            f"{ORIGIN}\turl = https://user:password@example.com\n": "",  # gw-allow-secret
            f'{ORIGIN}\turl = "user:se#cret@example.com:tool"\n': "",
            f"{ORIGIN}\turl = /srv/repos/.\n": "",
            "[include]\n\tpath = extra\n": "",
        }

        def check(origin):
            for number, (config, guess) in enumerate(guesses.items()):
                with self.subTest(config=config):
                    found = origin(f"/{number}")
                    self.assertEqual(
                        (found.name, found.url, found.error and found.error.reason, found.guess),
                        ("", "", Reason.MALFORMED, guess),
                    )

        self.read({f"{number}/.git/config": config for number, config in enumerate(guesses)}, check)


class BareTest(Reading):
    OWN = "[extensions]\n\tworktreeConfig = true\n"

    def bare(self, files, expected, name="tool", reason=None):
        def check(origin):
            found = origin("/at")
            self.assertEqual((found.is_bare, found.name, found.error and found.error.reason), (expected, name, reason))

        self.read(files, check)

    def test_the_values_of_git(self):
        for value, expected in {
            "bare": True, "bare = true": True, "BARE = Yes": True, 'bare = "on"': True, "bare = 1": True,
            "bare = false": False, "bare = no": False, "bare = off": False, "bare = 0": False, "bare =": False,
            "bare = true\n\tbare = false": False,
            "bare = true\n\tworktree = ../../code": True,
        }.items():
            with self.subTest(value=value):
                self.bare({"at/.git/config": f"[core]\n\t{value}\n{CONFIG}"}, expected)
        with self.subTest("not a value of git"):
            self.bare({"at/.git/config": f"[core]\n\tbare = maybe\n{CONFIG}"}, False, "", Reason.MALFORMED)

    def test_in_the_config_of_the_worktree(self):
        bare = {"at/.git/config.worktree": "[core]\n\tbare = true\n"}
        self.bare({"at/.git/config": f"{self.OWN}{CONFIG}", **bare}, True)
        with self.subTest("that git does not read"):
            self.bare({"at/.git/config": CONFIG, **bare}, False)
        with self.subTest("that is not there"):
            self.bare({"at/.git/config": f"{self.OWN}{CONFIG}"}, False)
        with self.subTest("that is not understood"):
            files = {"at/.git/config": f"{self.OWN}{CONFIG}", "at/.git/config.worktree": "nothing"}
            self.bare(files, False, "", Reason.MALFORMED)
        with self.subTest("that has the origin"):
            self.bare({"at/.git/config": self.OWN, "at/.git/config.worktree": CONFIG}, False)

    def test_through_a_pointer(self):
        self.bare({"at/.git": "gitdir: ./.bare\n", "at/.bare/config": f"[core]\n\tbare = true\n{CONFIG}"}, True)

    def test_not_its_worktrees(self):
        for own in ("", self.OWN):
            with self.subTest(own=own):
                self.bare(
                    {
                        "at/.git": "gitdir: /store/worktrees/at\n",
                        "store/worktrees/at/commondir": "../..\n",
                        "store/config": f"[core]\n\tbare = true\n{own}{CONFIG}",
                        "store/config.worktree": "[core]\n\tbare = true\n",
                    },
                    False,
                )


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

    def test_a_submodule_of_a_clone_with_its_git_folder_apart(self):
        code = "[core]\n\tworktree = ../../../../at\n"
        for name, files, expected in (
            ("in config", {"config": f"{code}{CONFIG}"}, True),
            ("in config.worktree", {"config": f"{BareTest.OWN}{CONFIG}", "config.worktree": code}, True),
            ("not a submodule", {"config": CONFIG}, False),
        ):
            with self.subTest(name):
                def check(origin, expected=expected):
                    found = origin("/at")
                    self.assertEqual((found.name, found.submodule, found.error), ("tool", expected, None))

                self.read({"at/.git": "gitdir: ../store/apart/modules/at\n",
                           **{f"store/apart/modules/at/{file}": text for file, text in files.items()}}, check)
        with self.subTest("a clone in a folder of that name"):
            self.read(
                {"modules/at/.git/config": f"{code}{CONFIG}"},
                lambda origin: self.assertFalse(origin("/modules/at").submodule),
            )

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
