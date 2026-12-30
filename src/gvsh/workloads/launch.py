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
from collections.abc import Callable, Mapping, Sequence
from enum import Enum
from pathlib import Path
from types import MappingProxyType
from typing import NamedTuple

from gvsh import clock, siblings
from gvsh.platforms import Platform, ReadError
from gvsh.workloads.catalog import OUT, Repo
from gvsh.workloads.model import Run, Workload
from gvsh.workloads.sampling import Sampler

# Seconds between two looks at the machine and at the turns, and from SIGTERM to SIGKILL.
LOOK_SECONDS = 1.0
TURNS_SECONDS = 10.0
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


class NotMeasured(Exception):
    """`log` is None if nothing was started; `left` is the `{out}` folder if it could not be deleted."""

    def __init__(self, reason: Obstacle, detail: str | None = None, log: Path | None = None) -> None:
        super().__init__(reason, detail, log)
        self.reason = reason
        self.detail = detail
        self.log = log
        self.left: Path | None = None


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
    grace_seconds: float = GRACE_SECONDS,
) -> Outcome:
    """Runs the workload of `repo` in `folder`; `limit` are the seconds that it, and each `before`, may take.

    Raises NotMeasured, ValueError for what the caller gave wrong and ReadError if the home cannot be told. gvrun
    answers 75, 125 and 126 with its own reasons: a command with a turn of gvsh that ends with one of them looks the
    same and is not measured either.
    """
    if repo.workload is None:
        raise ValueError(f"{repo.name}: no workload")
    if repo.name in ("", ".", "..") or "/" in repo.name:
        raise ValueError(f"not a repo name: {repo.name}")
    fill(repo.workload, values, "")
    folder = Path(folder)
    if not folder.is_dir():
        raise NotMeasured(Obstacle.NO_FOLDER, str(folder))
    own = repo.workload.turn or repo.workload.own_turn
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
            _run_before(workload, folder, environment, output, log, limit, grace_seconds)
            _check_turns(platform, own, log)
            app = APP if workload.turn else None
            sampler = Sampler(platform, own, app)
            sampler.start()
            start = clock.now().isoformat()
            command = workload.command
            if workload.turn:
                command = ("gvrun", "hold", ",".join(workload.turn), "--timeout", "0", "--app", APP, "--", *command)
            began = time.monotonic()
            try:
                process = _start(command, folder, environment, output)
            except OSError as error:
                if not folder.is_dir():
                    raise NotMeasured(Obstacle.NO_FOLDER, str(folder), log) from None
                if not isinstance(error, FileNotFoundError):
                    raise NotMeasured(Obstacle.NOT_RUNNABLE, str(error), log) from None
                if workload.turn:
                    raise NotMeasured(Obstacle.GVRUN, str(error), log) from None
                code, seconds, timed_out = 127, time.monotonic() - began, False
            else:
                looks = (
                    (lambda running: sampler.look(), look_seconds, look_seconds),
                    # First together with the machine, then more apart.
                    (sampler.look_at_turns, look_seconds, turns_seconds),
                )
                code, ended, timed_out = _follow(process, began + limit, grace_seconds, looks)
                seconds = ended - began
            if workload.turn and not timed_out:
                reason = {75: Obstacle.BUSY, 125: Obstacle.GVRUN, 126: Obstacle.NOT_RUNNABLE}.get(code)
                if reason is not None:
                    raise NotMeasured(reason, f"exit {code}", log)
            sampler.finish()
        run = Run(
            repo=repo.name,
            start=start,
            seconds=seconds,
            exit_code=code,
            timed_out=timed_out,
            fresh=workload.fresh,
            values=dict(values),
            **sampler.figures(),
        )
    except NotMeasured as error:
        error.left = _delete(out)
        raise
    except BaseException:
        _delete(out)
        raise
    return Outcome(run, log, _delete(out))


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


def _run_before(workload, folder, environment, output, log, limit, grace) -> None:
    for command in workload.before:
        try:
            process = _start(command, folder, environment, output)
        except OSError as error:
            raise NotMeasured(Obstacle.BEFORE, str(error), log) from None
        code, _, timed_out = _follow(process, time.monotonic() + limit, grace)
        if timed_out or code:
            detail = "over the limit" if timed_out else f"exit {code}"
            raise NotMeasured(Obstacle.BEFORE, f"{' '.join(command)}: {detail}", log)


def _start(command: Sequence[str], folder: Path, environment: Mapping[str, str], output) -> subprocess.Popen:
    # In a session of its own, so that its own children can be signalled with it.
    return subprocess.Popen(
        command,
        cwd=folder,
        env=environment,
        stdin=subprocess.DEVNULL,
        stdout=output,
        stderr=output,
        start_new_session=True,
    )


def _follow(
    process: subprocess.Popen, deadline: float, grace: float, looks: Sequence[tuple[Callable, float, float]] = ()
) -> tuple[int, float, bool]:
    """Waits for the process, looking meanwhile: its exit code, when it ended and whether it was stopped at the
    `deadline`. `looks` are (look, seconds to the first, seconds between); each look gets `running`.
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
    try:
        threading.Thread(target=wait, daemon=True).start()
        now = time.monotonic()
        due = [now + first for _, first, _ in looks]
        while not ended.wait(max(0.0, min([deadline, *due]) - time.monotonic())):
            if time.monotonic() >= deadline:
                timed_out = True
                _stop(process, grace)
                break
            for number, (look, _, every) in enumerate(looks):
                if running() and time.monotonic() >= due[number]:
                    look(running)
                    due[number] = time.monotonic() + every
        ended.wait()
    except BaseException:
        _stop(process, grace)
        raise
    code = process.wait()
    return (128 - code if code < 0 else code), end[0], timed_out


def _stop(process: subprocess.Popen, grace: float) -> None:
    """SIGTERM to the group of the process, SIGKILL to what is left of it after `grace` seconds, and reap it."""
    # Once reaped, the number of the group may be somebody else's.
    if process.returncode is not None:
        return
    try:
        _signal(process.pid, signal.SIGTERM)
        deadline = time.monotonic() + grace
        while _alive(process.pid) and time.monotonic() < deadline:
            time.sleep(0.05)
    finally:
        _signal(process.pid, signal.SIGKILL)
        process.wait()


def _signal(group: int, number: int) -> None:
    try:
        os.killpg(group, number)
    except ProcessLookupError:
        pass


def _alive(group: int) -> bool:
    """Whether a process of the group has not ended."""
    for name in os.listdir("/proc"):
        if not name.isdigit():
            continue
        try:
            with open(f"/proc/{name}/stat", "rb") as file:
                # After the name, which may hold anything: state, parent and group.
                state, _, found = file.read().rsplit(b")", 1)[1].split()[:3]
        except OSError:
            continue
        if int(found) == group and state not in (b"Z", b"X"):
            return True
    return False


def _delete(out: Path) -> Path | None:
    """Deletes the `{out}` folder; gives it if something of it is left."""
    shutil.rmtree(out, ignore_errors=True)
    return out if os.path.lexists(out) else None
