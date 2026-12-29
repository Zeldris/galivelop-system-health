"""The measured runs, one JSON line each, in a file that is only ever appended to."""

import json
import os
from pathlib import Path
from typing import NamedTuple

from gvsh.workloads.model import Run
from gvsh.workloads.record import from_data, to_data


def default_path(home: Path) -> Path:
    return home / ".local/state/gvsh/measures.jsonl"


class Stored(NamedTuple):
    """`runs` are in the order of the file, oldest first; `unreadable`, the numbers of the lines, from 1, that could
    not be read.
    """

    runs: tuple[Run, ...]
    unreadable: tuple[int, ...]


def _not_json(constant: str) -> None:
    raise ValueError(f"not JSON: {constant}")


class History:
    def __init__(self, path: Path):
        self._path = path

    def load(self) -> Stored:
        try:
            content = self._path.read_bytes()
        except FileNotFoundError:
            return Stored((), ())
        runs, unreadable = [], []
        for number, line in enumerate(content.split(b"\n"), 1):
            if not line.strip():
                continue
            try:
                runs.append(from_data(json.loads(line.decode("utf-8"), parse_constant=_not_json)))
            except (ValueError, RecursionError):
                unreadable.append(number)
        return Stored(tuple(runs), tuple(unreadable))

    def append(self, run: Run) -> None:
        line = (json.dumps(to_data(run), allow_nan=False) + "\n").encode("ascii")
        # Private: the values of a run may hold paths.
        self._path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        descriptor = os.open(self._path, os.O_RDWR | os.O_APPEND | os.O_CREAT, 0o600)
        try:
            size = os.fstat(descriptor).st_size
            # A write that was cut short left no newline.
            if size and os.pread(descriptor, 1, size - 1) != b"\n":
                line = b"\n" + line
            while line:
                line = line[os.write(descriptor, line) :]
            os.fsync(descriptor)
        finally:
            os.close(descriptor)
