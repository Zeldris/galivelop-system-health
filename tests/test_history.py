"""The file of measured runs, in a temporary folder and with made-up figures."""

import json
import os
import stat
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from gvsh.workloads import Run, to_data
from gvsh.workloads.history import History, Stored, default_path


def run(repo, **given):
    return Run(repo, "2000-01-01T00:00:00+00:00", 1.0, 0, False, True, False, **given)


def line(repo, **changed):
    return json.dumps({**to_data(run(repo)), **changed}).encode()


def mode(path):
    return stat.S_IMODE(path.stat().st_mode)


class HistoryTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.home = Path(folder.name)
        self.path = default_path(self.home)
        self.history = History(self.path)

    def write(self, content):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_bytes(content)

    def test_the_default_place(self):
        self.assertEqual(self.path, self.home / ".local/state/gvsh/measures.jsonl")

    def test_no_file_is_nothing_stored(self):
        self.assertEqual(self.history.load(), Stored((), ()))
        self.assertFalse(self.path.parent.exists())

    def test_what_is_appended_is_loaded_oldest_first(self):
        first, second = run("b", values={"model": "x\udcff\u00f1\u2028"}), run("a")
        self.history.append(first)
        History(self.path).append(second)
        self.assertEqual(self.history.load(), Stored((first, second), ()))
        self.assertEqual(self.path.read_bytes().count(b"\n"), 2)

    def test_the_lines_that_cannot_be_read_are_told_and_the_rest_read(self):
        bad = [
            b'{"repo": "\xff"}',
            b"not json",
            line("x", seconds=float("nan")),
            line("x", newer=float("inf")),
            line("x", newer=float("-inf")),
            b"[]",
            line("x", seconds="1"),
            b"[" * 100_000,
        ]
        self.write(b"\n".join([line("a"), *bad, line("b")]) + b"\n")
        self.assertEqual(self.history.load(), Stored((run("a"), run("b")), tuple(range(2, 2 + len(bad)))))

    def test_blank_lines_are_neither_but_are_counted(self):
        self.write(b"\n \t\n" + line("a") + b"\r\n\r\nbad\n\n")
        self.assertEqual(self.history.load(), Stored((run("a"),), (5,)))

    def test_a_line_cut_short_does_not_take_the_next_run(self):
        cut = line("a") + b"\nbad\n" + line("b")[:20]
        self.write(cut)
        self.history.append(run("c"))
        self.assertTrue(self.path.read_bytes().startswith(cut + b"\n{"))
        self.assertEqual(self.history.load(), Stored((run("a"), run("c")), (2, 3)))

    def test_a_whole_line_without_newline_is_kept(self):
        self.write(line("a"))
        self.history.append(run("b"))
        self.assertEqual(self.history.load(), Stored((run("a"), run("b")), ()))

    def test_no_empty_line_is_added_to_an_empty_file(self):
        self.write(b"")
        self.history.append(run("a"))
        self.assertTrue(self.path.read_bytes().startswith(b"{"))

    def test_what_is_created_is_private(self):
        self.addCleanup(os.umask, os.umask(0))
        self.history.append(run("a"))
        self.assertEqual((mode(self.path.parent), mode(self.path)), (0o700, 0o600))

    def test_the_permissions_of_what_exists_are_left(self):
        self.write(b"")
        self.path.parent.chmod(0o755)
        self.path.chmod(0o644)
        self.history.append(run("a"))
        self.assertEqual((mode(self.path.parent), mode(self.path)), (0o755, 0o644))

    def test_a_symbolic_link_is_followed(self):
        moved = self.home / "moved.jsonl"
        self.path.parent.mkdir(parents=True)
        self.path.symlink_to(moved)
        self.history.append(run("a"))
        self.assertTrue(self.path.is_symlink())
        self.assertEqual(History(moved).load(), Stored((run("a"),), ()))
        self.assertEqual(self.history.load(), Stored((run("a"),), ()))

    def test_another_error_of_the_system_is_not_hidden(self):
        self.path.mkdir(parents=True)
        with self.assertRaises(IsADirectoryError):
            self.history.load()
        with self.assertRaises(IsADirectoryError):
            self.history.append(run("a"))

    def test_a_run_that_is_not_json_leaves_no_trace(self):
        with self.assertRaisesRegex(ValueError, "not JSON compliant"):
            self.history.append(run("a", gpus={"card0": float("nan")}))
        self.assertFalse(self.path.parent.exists())

    def test_a_line_is_written_at_once_and_synced(self):
        with mock.patch("os.write", wraps=os.write) as write, mock.patch("os.fsync", wraps=os.fsync) as fsync:
            self.history.append(run("a"))
        self.assertEqual((write.call_count, fsync.call_count), (1, 1))

    def test_a_short_write_is_finished(self):
        whole = os.write
        with mock.patch("os.write", lambda descriptor, data: whole(descriptor, data[:7])):
            self.history.append(run("a"))
        self.assertEqual(self.history.load(), Stored((run("a"),), ()))


if __name__ == "__main__":
    unittest.main()
