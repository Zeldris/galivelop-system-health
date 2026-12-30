"""Runs the heavy task of one repo, with its turn, sampling the machine meanwhile. It asks nothing: whoever calls it
already has the person's yes.
"""

import json
import os
import re
import shutil
import signal
import subprocess
import tempfile
import threading
import time
from collections.abc import Callable, Iterator, Mapping, Sequence
from contextlib import contextmanager
from enum import Enum
from pathlib import Path
from types import MappingProxyType
from typing import NamedTuple

from gvsh import clock, siblings
from gvsh.platforms import Platform, ReadError
from gvsh.workloads.catalog import OUT, Repo
from gvsh.workloads.model import Run, Workload
from gvsh.workloads.sampling import Sampler

# Seconds between two looks at the machine and at the turns.
LOOK_SECONDS = 1.0
TURNS_SECONDS = 10.0
# Seconds from SIGINT to SIGTERM, as some give 30 to what they launched, and from SIGTERM to SIGKILL.
INTERRUPT_SECONDS = 45.0
GRACE_SECONDS = 10.0
# The name that holds our turn in gvrun.
APP = "gvsh"


class Obstacle(str, Enum):
    """Why a workload was not measured."""

    BUSY = "busy"
    TURNS_UNKNOWN = "turns-unknown"
    CONFIG = "config"
    BEFORE = "before"
    GVRUN = "gvrun"
    NOT_RUNNABLE = "not-runnable"
    NO_FOLDER = "no-folder"
    CODE_UNKNOWN = "code-unknown"


class NotMeasured(Exception):
    """`log` is None if nothing was started; `left` is the `{out}` folder if it could not be deleted."""

    def __init__(self, reason: Obstacle, detail: str | None = None, log: Path | None = None) -> None:
        super().__init__(reason, detail, log)
        self.reason = reason
        self.detail = detail
        self.log = log
        self.left: Path | None = None


class Interrupted(KeyboardInterrupt):
    """An interruption once there was an `{out}` folder; `left` is that folder if it could not be deleted."""

    def __init__(self, *arguments: object, left: Path | None = None) -> None:
        super().__init__(*arguments)
        self.left = left


class _NotLaunched(Exception):
    """Its argument is the OSError: apart, so that one of a look does not pass for it."""


class Outcome(NamedTuple):
    """`log` has what the commands printed; `left` is the `{out}` folder if it could not be deleted."""

    run: Run
    log: Path
    left: Path | None


def fill(workload: Workload, values: Mapping[str, str], out: str | Path) -> Workload:
    """The workload with every `{name}` and `{out}` replaced, in one pass. Raises ValueError, naming it, for a value
    that is missing or not asked for.
    """
    for name in workload.values:
        if name not in values:
            raise ValueError(f"missing value: {name}")
    for name in values:
        if name not in workload.values:
            raise ValueError(f"value not asked for: {name}")
    table = {f"{{{name}}}": value for name, value in {**values, OUT: str(out)}.items()}
    pattern = re.compile("|".join(map(re.escape, table)))

    def text(given: str) -> str:
        return pattern.sub(lambda found: table[found[0]], given)

    def texts(given: tuple[str, ...]) -> tuple[str, ...]:
        return tuple(map(text, given))

    config = workload.config
    if config is not None:
        changed = {key: None if value is None else text(value) for key, value in config.set.items()}
        config = config._replace(base=text(config.base), set=MappingProxyType(changed))
    return workload._replace(
        command=texts(workload.command),
        before=tuple(map(texts, workload.before)),
        environment=MappingProxyType({key: text(value) for key, value in workload.environment.items()}),
        changes=texts(workload.changes),
        config=config,
    )


def launch(
    platform: Platform,
    repo: Repo,
    folder: Path,
    values: Mapping[str, str],
    *,
    limit: float,
    look_seconds: float = LOOK_SECONDS,
    turns_seconds: float = TURNS_SECONDS,
    interrupt_seconds: float = INTERRUPT_SECONDS,
    grace_seconds: float = GRACE_SECONDS,
    save: Callable[[Run], None] = lambda run: None,
    stopping: Callable[[], None] = lambda: None,
) -> Outcome:
    """Runs the workload of `repo` in `folder`; `limit` are the seconds that it, and each `before`, may take. `save`
    gets the run once `{out}` is deleted: a signal waits until both are done. `stopping` is called when a command has
    been told to end, which may take the two graces; it must not block, as they start when it returns.

    Raises NotMeasured, ValueError for what the caller gave wrong, ReadError if the home cannot be told and OSError if
    the cache, the `{out}` folder or the log cannot be made. A KeyboardInterrupt comes as Interrupted. gvrun answers
    75, 125 and 126 with its own reasons: a command with a turn of gvsh that ends with one of them looks the same and
    is not measured either.

    Call it from the main thread, the only one that may set signal handlers: from another, a signal that arrives
    during a launch may leave the command running, and with SIGCHLD ignored no exit code can be read.
    """
    if not 0 < limit <= threading.TIMEOUT_MAX:
        raise ValueError(f"not a limit: {limit}")
    if repo.workload is None:
        raise ValueError(f"{repo.name}: no workload")
    if repo.name in ("", ".", "..") or "/" in repo.name:
        raise ValueError(f"not a repo name: {repo.name}")
    fill(repo.workload, values, "")
    folder = Path(folder)
    if not folder.is_dir():
        raise NotMeasured(Obstacle.NO_FOLDER, str(folder))
    own = repo.workload.turn or repo.workload.own_turn
    graces = (interrupt_seconds, grace_seconds)
    _check_turns(platform, own)

    home = Path(platform.home())
    cache = home / ".cache/gvsh"
    cache.mkdir(mode=0o700, parents=True, exist_ok=True)
    out = Path(tempfile.mkdtemp(prefix=f"{repo.name}-", dir=cache))
    try:
        workload = fill(repo.workload, values, out)
        environment = {**os.environ, **workload.environment}
        if workload.config is not None:
            environment[workload.config.variable] = str(_make_config(workload, folder, out))
        log, output = _open_log(home, repo.name)
        with output:
            _run_before(workload, folder, environment, output, log, limit, graces, stopping)
            app = APP if workload.turn else None
            sampler = Sampler(platform, own, app)
            sampler.start()
            # The last thing before the launch: `start` takes a while.
            _check_turns(platform, own, log)
            start = clock.now().isoformat()
            command = workload.command
            if workload.turn:
                command = ("gvrun", "hold", ",".join(workload.turn), "--timeout", "0", "--app", APP, "--", *command)
            looks = (
                (lambda running: sampler.look(), look_seconds, look_seconds),
                # First together with the machine, then more apart.
                (sampler.look_at_turns, look_seconds, turns_seconds),
            )
            began = time.monotonic()
            try:
                code, ended, timed_out = _run(
                    command, folder, environment, output, began + limit, graces, stopping, bool(workload.turn), looks
                )
            except _NotLaunched as failure:
                error = failure.args[0]
                if not folder.is_dir():
                    raise NotMeasured(Obstacle.NO_FOLDER, str(folder), log) from None
                if not isinstance(error, FileNotFoundError):
                    raise NotMeasured(Obstacle.NOT_RUNNABLE, str(error), log) from None
                if workload.turn:
                    raise NotMeasured(Obstacle.GVRUN, str(error), log) from None
                code, ended, timed_out = 127, time.monotonic(), False
            if code is None:
                raise NotMeasured(Obstacle.CODE_UNKNOWN, None, log)
            if workload.turn and not timed_out:
                reason = {75: Obstacle.BUSY, 125: Obstacle.GVRUN, 126: Obstacle.NOT_RUNNABLE}.get(code)
                if reason is not None:
                    raise NotMeasured(reason, f"exit {code}", log)
            # The measure is done: no signal may lose it.
            with _signals_postponed():
                sampler.finish()
                run = Run(
                    repo=repo.name,
                    start=start,
                    seconds=ended - began,
                    exit_code=code,
                    timed_out=timed_out,
                    fresh=workload.fresh,
                    values=dict(values),
                    **sampler.figures(),
                )
                # First the space: `{out}` may have filled the disk of the history.
                _delete(out)
                save(run)
    except BaseException as error:
        interruption = error if isinstance(error, KeyboardInterrupt) else None
        try:
            with _signals_postponed():
                _delete(out)
        except KeyboardInterrupt as late:
            interruption = interruption or late
        left = _left(out)
        if interruption is not None:
            raise Interrupted(*interruption.args, left=left) from error
        if isinstance(error, NotMeasured):
            error.left = left
        raise
    return Outcome(run, log, _left(out))


def _check_turns(platform: Platform, own: tuple[str, ...], log: Path | None = None) -> None:
    """Raises NotMeasured unless it is known that nobody has a turn nor waits for one."""
    try:
        turns = siblings.turns(platform)
    except ReadError as error:
        raise NotMeasured(Obstacle.TURNS_UNKNOWN, f"{error.source}: {error.reason.value}", log) from None
    if any(resource.busy or resource.holders or resource.waiting for resource in turns.resources):
        raise NotMeasured(Obstacle.BUSY, None, log)
    missing = set(own) - {resource.name for resource in turns.resources}
    if turns.problems or missing or any(resource.unknown for resource in turns.resources):
        raise NotMeasured(Obstacle.TURNS_UNKNOWN, ", ".join(sorted(missing)) or None, log)


def _make_config(workload: Workload, folder: Path, out: Path) -> Path:
    base = folder / workload.config.base
    try:
        document = json.loads(base.read_text(encoding="utf-8"))
        if not isinstance(document, dict):
            raise ValueError("not a JSON object")
        path = out / "config.json"
        path.write_text(json.dumps({**document, **workload.config.set}), encoding="utf-8")
    except (OSError, ValueError, RecursionError) as error:
        raise NotMeasured(Obstacle.CONFIG, f"{base}: {error}") from None
    return path


def _open_log(home: Path, repo: str):
    """The log of the repo, empty and private, and its path."""
    state = home / ".local/state/gvsh"
    state.mkdir(mode=0o700, parents=True, exist_ok=True)
    folder = state / "output"
    folder.mkdir(mode=0o700, exist_ok=True)
    folder.chmod(0o700)
    path = folder / f"{repo}.log"
    flags = os.O_WRONLY | os.O_APPEND | os.O_CREAT | os.O_TRUNC | os.O_NOFOLLOW
    descriptor = os.open(path, flags, 0o600)
    os.fchmod(descriptor, 0o600)
    return path, open(descriptor, "wb")


def _run_before(workload, folder, environment, output, log, limit, graces, stopping) -> None:
    for command in workload.before:
        try:
            deadline = time.monotonic() + limit
            code, _, timed_out = _run(command, folder, environment, output, deadline, graces, stopping)
        except _NotLaunched as failure:
            raise NotMeasured(Obstacle.BEFORE, str(failure), log) from None
        if code is None:
            raise NotMeasured(Obstacle.CODE_UNKNOWN, " ".join(command), log)
        if timed_out or code:
            detail = "over the limit" if timed_out else f"exit {code}"
            raise NotMeasured(Obstacle.BEFORE, f"{' '.join(command)}: {detail}", log)


def _run(
    command: Sequence[str],
    folder: Path,
    environment: Mapping[str, str],
    output,
    deadline: float,
    graces: tuple[float, float],
    stopping: Callable[[], None],
    held: bool = False,
    looks: Sequence[tuple[Callable, float, float]] = (),
) -> tuple[int | None, float, bool]:
    """Runs the command, looking meanwhile: its exit code, None if it could not be read, when it ended and whether it
    was stopped at the `deadline`. Raises _NotLaunched. `held` is whether it goes behind `gvrun hold`. `looks`
    are (look, seconds to the first, seconds between); each look gets `running`.
    """
    ended = threading.Event()
    end: list[float] = []

    def wait() -> None:
        try:
            # Without reaping it: its number, which is that of the group, stays ours.
            os.waitid(os.P_PID, process.pid, os.WEXITED | os.WNOWAIT)
        except ChildProcessError:
            pass
        end.append(time.monotonic())
        ended.set()

    def running() -> bool:
        return not ended.is_set()

    timed_out = False
    stop = True
    with _children_reported(), _signals_postponed() as release:
        # In a session of its own, so that its own children can be told by its group.
        try:
            process = subprocess.Popen(
                command,
                cwd=folder,
                env=environment,
                stdin=subprocess.DEVNULL,
                stdout=output,
                stderr=output,
                start_new_session=True,
            )
        except OSError as error:
            raise _NotLaunched(error) from None
        try:
            release()
            threading.Thread(target=wait, daemon=True).start()
            now = time.monotonic()
            due = [now + first for _, first, _ in looks]
            while not ended.wait(max(0.0, min([deadline, *due]) - time.monotonic())):
                if time.monotonic() >= deadline:
                    timed_out = True
                    break
                for number, (look, _, every) in enumerate(looks):
                    if running() and time.monotonic() >= due[number]:
                        look(running)
                        due[number] = time.monotonic() + every
            else:
                stop = False
        finally:
            try:
                if stop:
                    _stop(process.pid, held, graces, stopping)
            finally:
                code = _reap(process)
        ended.wait()
    return code, end[0], timed_out


@contextmanager
def _children_reported() -> Iterator[None]:
    """With SIGCHLD ignored, which is inherited, the kernel reaps the children and their exit codes are lost."""
    ignored = _in_main_thread() and signal.getsignal(signal.SIGCHLD) == signal.SIG_IGN
    try:
        if ignored:
            signal.signal(signal.SIGCHLD, signal.SIG_DFL)
        yield
    finally:
        if ignored:
            signal.signal(signal.SIGCHLD, signal.SIG_IGN)


@contextmanager
def _signals_postponed() -> Iterator[Callable[[], None]]:
    """The signals with a handler of Python are only noted until the end, or until what it gives is called, and then
    repeated. Out of the main thread it does nothing.
    """
    handlers: dict[int, Callable] = {}
    noted: list[int] = []
    postponing = True

    def note(number, frame) -> None:
        if postponing:
            noted.append(number)
        else:
            # Another signal cut `release` before it gave this handler back.
            handlers[number](number, frame)

    def release() -> None:
        nonlocal postponing
        postponing = False
        for number, handler in handlers.items():
            signal.signal(number, handler)
        while noted:
            signal.raise_signal(noted.pop(0))

    try:
        if _in_main_thread():
            for number in (signal.SIGINT, signal.SIGTERM, signal.SIGHUP):
                handler = signal.getsignal(number)
                if callable(handler):
                    handlers[number] = handler
                    signal.signal(number, note)
        yield release
    finally:
        release()


def _in_main_thread() -> bool:
    return threading.current_thread() is threading.main_thread()


def _reap(process: subprocess.Popen) -> int | None:
    """Waits for the end of the process and gives its exit code; None if somebody reaped it, which Popen gives as 0."""
    try:
        os.waitid(os.P_PID, process.pid, os.WEXITED | os.WNOWAIT)
    except ChildProcessError:
        process.wait()
        return None
    code = process.wait()
    return 128 - code if code < 0 else code


# A process: its number and when it started, as the number alone may pass to another one.
_Who = tuple[int, int]


def _stop(leader: int, held: bool, graces: tuple[float, float], stopping: Callable[[], None]) -> None:
    """Ends the group of `leader`, not reaped yet, and what descends from it: SIGINT to the group, for which some only
    clean up, and then `stopping` is called; SIGTERM to all; and SIGKILL to what is left, at once if the wait is
    interrupted.

    What no longer descends from it, such as a container, is not touched.
    """
    noted: set[_Who] = set()
    try:
        for number, grace in zip((signal.SIGINT, signal.SIGTERM), graces):
            group, others = _family(leader, noted)
            # Before the signal: the child of one that ends changes parent.
            noted |= group | others
            targets = group if number == signal.SIGINT else group | others
            if held and len(group) > 1:
                # `gvrun hold` forwards what it gets, and a second signal cuts the cleaning of its command.
                targets = {who for who in targets if who[0] != leader}
            for who in targets:
                _signal(who, number)
            if number == signal.SIGINT:
                stopping()
            deadline = time.monotonic() + grace
            while time.monotonic() < deadline:
                group, others = _family(leader, noted)
                if not group and (number == signal.SIGINT or not others):
                    break
                time.sleep(0.05)
    finally:
        with _signals_postponed():
            _, others = _family(leader, noted)
            try:
                os.killpg(leader, signal.SIGKILL)
            except (ProcessLookupError, PermissionError):
                pass
            for who in others:
                _signal(who, signal.SIGKILL)


def _family(leader: int, noted: set[_Who]) -> tuple[set[_Who], set[_Who]]:
    """The live processes of the group of `leader`, and those out of it that are `noted` or descend from any."""
    alive = {}
    for name in os.listdir("/proc"):
        if name.isdigit() and (found := _look_up(int(name))):
            who, parent, its_group = found
            alive[who] = (parent, its_group)
    group = {who for who, (_, its_group) in alive.items() if its_group == leader}
    family = group | (noted & alive.keys())
    while True:
        numbers = {number for number, _ in family}
        children = {who for who, (parent, _) in alive.items() if parent in numbers} - family
        if not children:
            return group, family - group
        family |= children


def _look_up(number: int) -> tuple[_Who, int, int] | None:
    """The process with that number, its parent and its group; None if it has ended."""
    try:
        with open(f"/proc/{number}/stat", "rb") as file:
            # After the name, which may hold anything, from the state on.
            fields = file.read().rsplit(b")", 1)[1].split()
    except OSError:
        return None
    if fields[0] in (b"Z", b"X"):
        return None
    return (number, int(fields[19])), int(fields[1]), int(fields[2])


def _signal(who: _Who, number: int) -> None:
    """Signals that process and no other; one that has ended, or is not ours to signal, does not stop the rest."""
    try:
        descriptor = os.pidfd_open(who[0])
    except OSError:
        return
    try:
        # With the descriptor open, what is looked up now is what gets the signal.
        found = _look_up(who[0])
        if found and found[0] == who:
            signal.pidfd_send_signal(descriptor, number)
    except OSError:
        pass
    finally:
        os.close(descriptor)


def _delete(out: Path) -> None:
    shutil.rmtree(out, ignore_errors=True)


def _left(out: Path) -> Path | None:
    """The `{out}` folder, if something of it is left."""
    return out if os.path.lexists(out) else None
