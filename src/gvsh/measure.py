"""What `gvsh measure` does: it shows what has been measured or, given a repo, measures its heavy task once the person
has said yes.
"""

import json
import os
import signal
import sys
import threading
import unicodedata
from collections.abc import Iterator, Mapping, Sequence
from contextlib import contextmanager
from pathlib import Path
from types import MappingProxyType
from typing import NamedTuple

from gvsh import clock, measure_page, workloads
from gvsh.names import plain
from gvsh.platforms import Platform, ReadError, Reason
from gvsh.texts import SUPPORTED, Texts
from gvsh.workloads import (
    Attempt,
    History,
    NotFound,
    NotMeasured,
    Obstacle,
    Problem,
    Refusal,
    Refused,
    Repo,
    Run,
    Stored,
)

LIMIT_MINUTES = 60.0


class BadUsage(Exception):
    """What was asked cannot be: `key` is that of its text, and `details` what goes in it."""

    def __init__(self, key: str, **details: str) -> None:
        super().__init__(key, details)
        self.key = key
        self.details = details


class Order(NamedTuple):
    """`values` and `folder` are as they were given, and `limit` is in seconds."""

    repo: Repo
    values: Mapping[str, str]
    folder: str | None
    limit: float


def read_order(repo: Repo, values: Sequence[str], folder: str | None, limit: str | None) -> Order:
    """The order that these options give. Raises BadUsage."""
    if folder == "":
        raise BadUsage("cli.needs_value", option="--folder")
    return Order(repo, _read_values(repo, values), folder, _read_limit(limit))


def _read_values(repo: Repo, given: Sequence[str]) -> Mapping[str, str]:
    asked = repo.workload.values if repo.workload else ()
    found: dict[str, str] = {}
    for text in given:
        name, separator, value = text.partition("=")
        if not separator:
            raise BadUsage("cli.value_form", value=plain(text))
        if name not in asked:
            key = "cli.value_unknown" if asked else "cli.value_none"
            raise BadUsage(key, repo=repo.name, name=plain(name), choices=", ".join(asked))
        if name in found:
            raise BadUsage("cli.value_repeated", name=name)
        if not value:
            raise BadUsage("cli.value_empty", name=name)
        found[name] = value
    missing = [name for name in asked if name not in found]
    if missing:
        raise BadUsage("cli.value_missing", repo=repo.name, names=", ".join(missing))
    return MappingProxyType(found)


def _read_limit(given: str | None) -> float:
    try:
        seconds = 60 * (LIMIT_MINUTES if given is None else float(given))
    except ValueError:
        seconds = 0.0
    # Neither a NaN nor an infinite one passes.
    if not 0 < seconds <= threading.TIMEOUT_MAX:
        raise BadUsage("cli.limit_invalid", value=plain(given or "''"))
    return seconds


def show(platform: Platform, texts: Texts, as_json: bool) -> int:
    """What has been measured. It only reads, and launches nothing."""
    loaded = _load(platform, texts)
    if loaded is None:
        return 1
    home, _, stored = loaded
    repos, thresholds = workloads.load_catalog().repos, workloads.load_thresholds()
    if as_json:
        _print_json(workloads.document(clock.now(), repos, stored, thresholds))
    else:
        print(measure_page.render(stored, repos, thresholds, texts, home))
    return 0


def run(platform: Platform, order: Order, texts: Texts, as_json: bool) -> int:
    """Measures the task of a repo, if the person says yes, and gives the exit code of gvsh. With `as_json`, stdout only
    gets the document. Call it from the main thread. Raises KeyboardInterrupt, also for SIGTERM and SIGHUP.
    """
    repo = order.repo
    if repo.workload is None:
        if as_json:
            _print_attempt(repo, Stored((), ()), None)
        else:
            reason = texts(f"measure.none.{repo.none.value}")
            print(texts("measure.no_workload", repo=plain(repo.name), reason=reason))
        return 0
    with _ends_interrupt():
        return _measure(platform, order, texts, as_json)


def _measure(platform: Platform, order: Order, texts: Texts, as_json: bool) -> int:
    repo = order.repo
    loaded = _load(platform, texts)
    if loaded is None:
        return 1
    home, path, stored = loaded

    def refuse(why: NotMeasured | Refused, told: str, log: Path | None = None, left: Path | None = None) -> int:
        _say(measure_page.render_unmeasured(repo.name, told, log, left, texts, home))
        if as_json:
            _print_attempt(repo, stored, Attempt(log, left, not_measured=why))
        return 1

    values = {name: _expand(value, home) for name, value in order.values.items()}
    folder = None if order.folder is None else _expand(order.folder, home)
    try:
        checkout = workloads.find(platform, repo.name, _here(folder), folder)
    except NotFound as error:
        told = measure_page.render_not_found(error, repo.name, folder is not None, texts, home)
        return refuse(Refused(error.reason, _detail(error)), told)

    shown = sys.stderr if as_json else sys.stdout
    print(measure_page.render_plan(repo, checkout, values, order.limit, texts, home), file=shown)
    print(texts("measure.question"), file=shown, flush=True)
    if not _said_yes():
        return refuse(Refused(Refusal.DECLINED), texts("measure.refusal.declined"))

    try:
        outcome = workloads.launch(platform, repo, Path(checkout.folder), values, limit=order.limit)
    except NotMeasured as error:
        return refuse(error, measure_page.render_obstacle(error, texts), error.log, error.left)
    except (OSError, ReadError) as error:
        # The folders of gvsh could not be made.
        why = NotMeasured(Obstacle.NOT_RUNNABLE, _cause(error))
        return refuse(why, measure_page.render_obstacle(why, texts))

    made, is_saved = outcome.run, True
    try:
        History(path).append(made)
    except OSError as error:
        is_saved = False
        _say_history("cli.history_unsaved", path, home, error, texts)
    else:
        # Which one is the baseline is decided over what is stored.
        try:
            stored = History(path).load()
        except OSError as error:
            _say_history("cli.history_unread", path, home, error, texts)
            stored = stored._replace(runs=(*stored.runs, made))
    if as_json:
        _print_attempt(repo, stored, Attempt(outcome.log, outcome.left, is_saved), (made,))
    else:
        thresholds = workloads.load_thresholds()
        print(measure_page.render_measured(made, stored, thresholds, outcome.log, outcome.left, texts, home))
    return 0 if is_saved and made.exit_code == 0 and not made.timed_out else 1


@contextmanager
def _ends_interrupt() -> Iterator[None]:
    """SIGTERM and SIGHUP raise KeyboardInterrupt meanwhile, unless they are ignored: what is launched has a session of
    its own, and would outlive gvsh.
    """

    def interrupt(number, frame) -> None:
        raise KeyboardInterrupt

    before = {}
    try:
        for number in (signal.SIGTERM, signal.SIGHUP):
            handler = signal.getsignal(number)
            # None is one that Python did not set, and could not give back.
            if handler not in (signal.SIG_IGN, None):
                before[number] = handler
                signal.signal(number, interrupt)
        yield
    finally:
        for number, handler in before.items():
            signal.signal(number, handler)


def _load(platform: Platform, texts: Texts) -> tuple[str, Path, Stored] | None:
    """The home, where the history is and what is in it; None, once told, if it cannot be read."""
    try:
        home = platform.home()
    except ReadError as error:
        reason = texts(f"reason.{error.reason.value}")
        _say(texts("cli.history_unread", path=plain(error.source), reason=reason))
        return None
    path = workloads.default_path(Path(home))
    try:
        return home, path, History(path).load()
    except OSError as error:
        _say_history("cli.history_unread", path, home, error, texts)
        return None


def _say_history(key: str, path: Path, home: str, error: OSError, texts: Texts) -> None:
    reason = texts(f"reason.{_reason(error).value}")
    _say(texts(key, path=measure_page.show_path(str(path), home), reason=reason))


def _say(message: str) -> None:
    # After what went to the other output, if both are the same screen.
    sys.stdout.flush()
    print(message, file=sys.stderr)


def _reason(error: OSError) -> Reason:
    if isinstance(error, FileNotFoundError):
        return Reason.MISSING
    return Reason.DENIED if isinstance(error, PermissionError) else Reason.FAILED


def _cause(error: OSError | ReadError) -> str:
    return f"{error.source}: {error.reason.value}" if isinstance(error, ReadError) else str(error)


def _expand(text: str, home: str) -> str:
    """With the home of the person for `~`; `~name`, which is that of somebody else, stays as it is."""
    return home + text[1:] if text == "~" or text.startswith("~/") else text


def _here(folder: str | None) -> str:
    """The current folder, which an absolute `folder` does not need. Raises NotFound, without folders, if it is gone."""
    if folder is not None and os.path.isabs(folder):
        return "/"
    try:
        return os.getcwd()
    except OSError as error:
        raise NotFound(Problem.UNREADABLE, unread=(ReadError(".", _reason(error)),)) from None


def _said_yes() -> bool:
    """Whether the next line of stdin is a yes in any of the languages; one that cannot be read is not."""
    try:
        line = sys.stdin.readline() if sys.stdin else ""
    except (OSError, ValueError):
        return False
    answer = unicodedata.normalize("NFC", line).strip().casefold()
    return any(answer in Texts(language)("measure.yes").split() for language in SUPPORTED)


def _detail(error: NotFound) -> str | None:
    """For programs, which folders and what could not be read."""
    parts = [f"{folder}: {error.other}" if error.other else folder for folder in error.folders]
    return ", ".join([*parts, *map(_cause, error.unread)]) or None


def _print_attempt(repo: Repo, stored: Stored, attempt: Attempt | None, runs: Sequence[Run] = ()) -> None:
    thresholds = workloads.load_thresholds()
    _print_json(workloads.document(clock.now(), [repo], stored, thresholds, runs=runs, attempt=attempt))


def _print_json(document: dict[str, object]) -> None:
    # Only ASCII: the escapes of an output that cannot encode a character would not be valid in JSON.
    print(json.dumps(document, indent=2, allow_nan=False))
