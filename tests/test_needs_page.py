"""The text of `gvsh needs`."""

import unittest
from datetime import datetime, timezone

from gvsh.needs import Found, Kind, Need, RepoNeeds, Result, Status, Survey, Use, Why
from gvsh.needs_page import render
from gvsh.platforms import ReadError, Reason
from gvsh.texts import SUPPORTED, Texts

MET, MISSING, UNKNOWN = Status


def need(name, use=Use.RUN, kind=Kind.TOOL, **given):
    return Need(kind, name, use, **given)


GIT = Result(need("git"), MET, found=Found("/usr/bin/git"))
NODE = Result(need("node", version=">=22.18"), MISSING, Why.VERSION, Found("/usr/bin/node", "20.1.0"))
ABSENT = Result(need("shellcheck", Use.CHECK), MISSING, Why.ABSENT)
ROOM = Result(need("~/models", kind=Kind.SPACE, bytes=2_000_000), MISSING, Why.ROOM, there=1_500_000)
UNLISTED = Result(need("rustup", version="==1.2"), MISSING, Why.VERSION, Found("/home/user/c/rustup"))
SILENT = Result(need("ollama", Use.EXTRA, Kind.SERVICE), MISSING, Why.SILENT)
BOXED = Result(need("cc", Use.BUILD, box="example-dev"), UNKNOWN, Why.BOXED)
UNREAD = Result(need("cmake"), UNKNOWN, Why.UNREAD, problem=ReadError("/home/user/sdk", Reason.DENIED))
NO_VERSION = Result(need("blender", version="==1.2"), UNKNOWN, Why.NO_VERSION, Found("/home/user/b/blender"))
EXTRA_ABSENT = Result(need("gh", Use.EXTRA), MISSING, Why.ABSENT)
EXTRA_OLD = Result(need("nvidia-smi", Use.EXTRA, version=">=2.0"), MISSING, Why.VERSION, Found("/usr/bin/x", "1.0"))
EXTRA_UNREAD = Result(need("fc-match", Use.EXTRA), UNKNOWN, Why.UNREAD, problem=ReadError("PATH", Reason.MISSING))


def page(language, *repos, repo=None, home="/home/user"):
    found = Survey(
        datetime(2000, 1, 1, tzinfo=timezone.utc),
        home,
        tuple(RepoNeeds(name, "2000-01-01", results) for name, results in repos),
    )
    return render(found, Texts(language), repo)


class AllReposTest(unittest.TestCase):
    def test_order_and_lines(self):
        shown = page(
            "en",
            ("fine", (GIT,)),
            ("unsure", (BOXED,)),
            ("one", (ABSENT, UNREAD, SILENT)),
            ("two", (NODE, ROOM, EXTRA_ABSENT)),
            ("bare", ()),
        )
        blocks = shown.split("\n\n")
        self.assertEqual(
            blocks[:3],
            [
                "two: missing 2\n"
                "  node >=22.18 (to run): another version: there is 20.1.0\n"
                "  2.0 MB of room in ~/models (to run): not enough room: 500.0 kB short",
                "one: missing 1\n"
                "  shellcheck (to check): not installed\n"
                "  cmake (to run): could not be looked at: ~/sdk (permission denied)",
                "unsure: could not be checked\n"
                "  cc (to build): not here; the container example-dev exists and is not looked inside",
            ],
        )
        self.assertEqual(
            blocks[3:],
            [
                "Nothing required is missing of what they are known to ask: fine\nNo known needs: bare",
                "Optional, and not met:\n  one: ollama service\n  two: gh",
            ],
        )

    def test_an_extra_is_not_what_is_missing(self):
        shown = page("en", ("a", (GIT, EXTRA_ABSENT)))
        self.assertIn("Nothing required is missing of what they are known to ask: a", shown)
        self.assertNotIn("missing 1", shown)

    def test_what_could_not_be_read_of_an_extra_is_said(self):
        shown = page("en", ("a", (GIT, EXTRA_UNREAD, EXTRA_OLD)))
        self.assertIn(
            "Optional, could not be checked:\n  a: fc-match (could not be looked at: PATH (does not exist))", shown
        )
        # Not being there is not the only way of not being met.
        self.assertIn("Optional, and not met:\n  a: nvidia-smi >=2.0 (another version: there is 1.0)", shown)

    def test_room_says_what_is_short_not_two_roundings(self):
        near = Result(need("~/m", kind=Kind.SPACE, bytes=7_048_000_000), MISSING, Why.ROOM, there=6_960_000_000)
        self.assertIn(
            "7,0 GB de sitio en ~/m (para funcionar): no hay sitio: faltan 88,0 MB", page("es", ("a", (near,)))
        )

    def test_a_list_without_the_version(self):
        for language, text in (
            ("en", "rustup ==1.2 (to run): another version: ~/c/rustup does not have that one"),
            ("es", "rustup ==1.2 (para funcionar): otra versión: ~/c/rustup no tiene esa"),
        ):
            with self.subTest(language):
                self.assertIn(text, page(language, ("a", (UNLISTED,))))

    def test_what_is_fine_is_so_only_in_what_is_required(self):
        self.assertIn("No falta nada obligatorio de lo que se sabe que piden: a", page("es", ("a", (GIT, EXTRA_OLD))))

    def test_in_spanish(self):
        shown = page("es", ("a", (ABSENT, SILENT)), ("b", (NO_VERSION,)))
        for text in (
            "a: le falta 1",
            "shellcheck (para comprobar): no está instalado",
            "b: sin poder comprobar",
            "blender ==1.2 (para funcionar): está en ~/b/blender, pero no se pudo leer su versión",
            "Opcional, y no se cumple:\n  a: servicio ollama",
        ):
            self.assertIn(text, shown)


class OneRepoTest(unittest.TestCase):
    def test_all_is_shown(self):
        shown = page("en", ("a", (GIT, SILENT, NODE)), repo="a")
        self.assertEqual(
            shown.splitlines(),
            [
                "a:",
                "  git (to run): it is in /usr/bin/git",
                "  ollama service (optional): nothing listens on its port (11434)",
                "  node >=22.18 (to run): another version: there is 20.1.0",
            ],
        )

    def test_no_needs(self):
        self.assertEqual(page("en", ("a", ()), repo="a"), "a: nothing is known to be asked by it.")
        self.assertEqual(page("es", ("a", ()), repo="a"), "a: no se sabe que pida nada.")

    def test_names_of_the_machine_cannot_drive_the_terminal(self):
        hostile = "x\x1b[31m\ny"
        results = (
            Result(need(hostile), MET, found=Found(f"/opt/{hostile}")),
            Result(need("cc", box=hostile), UNKNOWN, Why.BOXED),
            Result(need("git"), UNKNOWN, Why.UNREAD, problem=ReadError(hostile, Reason.FAILED)),
            Result(need("n", version=">=1"), MET, found=Found("/n", hostile)),
        )
        for language in SUPPORTED:
            with self.subTest(language):
                shown = page(language, (hostile, results), repo=hostile)
                self.assertNotIn("\x1b", shown)
                self.assertEqual(len(shown.splitlines()), 5)


if __name__ == "__main__":
    unittest.main()
