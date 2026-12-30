"""What `gvsh measure` prints for a person."""

import json
import posixpath
import shlex
from collections.abc import Iterator, Mapping, Sequence
from datetime import datetime, timezone
from pathlib import Path

from gvsh.amounts import number
from gvsh.names import plain
from gvsh.platforms import ReadError
from gvsh.texts import Texts
from gvsh.workloads import (
    Brake,
    Checkout,
    Figure,
    NotFound,
    NotMeasured,
    Problem,
    Repo,
    Run,
    Stored,
    Thresholds,
    Unjudged,
    Unread,
    baseline,
    fill,
    full_before,
    judge,
)


# Stands in the plan for the folder that is not made until the launch.
_OUT = "{out}"


def show_path(path: str, home: str | None) -> str:
    """With `~` for the home."""
    if home and (path == home or path.startswith(f"{home.rstrip('/')}/")):
        path = f"~{path[len(home.rstrip('/')):]}"
    return plain(path)


def _when(start: str) -> str:
    try:
        moment = datetime.fromisoformat(start)
        if moment.tzinfo is not None:
            moment = moment.astimezone(timezone.utc)
    except (ValueError, OverflowError):
        return plain(start)
    return f"{moment:%Y-%m-%d %H:%M} UTC"


def _duration(seconds: float, texts: Texts) -> str:
    whole = round(seconds)
    if whole < 60:
        return texts("measure.seconds", seconds=whole)
    if whole < 3600:
        return texts("measure.minutes", minutes=whole // 60, seconds=whole % 60)
    return texts("measure.hours", hours=whole // 3600, minutes=whole % 3600 // 60)


def _outcome(run: Run, texts: Texts) -> str:
    if run.timed_out:
        return texts("measure.timed_out")
    return texts("measure.failed", code=run.exit_code) if run.exit_code else texts("measure.ended_well")


def _invalid(run: Run, texts: Texts) -> Iterator[str]:
    """Why it cannot be a baseline."""
    if run.timed_out:
        yield texts("measure.invalid.timed_out")
    elif run.exit_code:
        yield texts("measure.invalid.failed")
    if run.alone is False:
        yield texts("measure.invalid.not_alone")
    elif run.alone is None:
        yield texts("measure.invalid.alone_unknown")


def _named(found: Brake | Unjudged, texts: Texts, home: str | None) -> str:
    name = texts(f"measure.bottleneck.{found.bottleneck.value}")
    return name if found.subject is None else f"{name} {show_path(found.subject, home)}"


def _side(value: float, threshold: float) -> tuple[bool, bool]:
    return value < threshold, value > threshold


def _near(value: float, threshold: float, texts: Texts) -> str:
    """As `number`, with the decimals it takes to stay on the side of `threshold` where `value` is."""
    decimals = 1
    while decimals < 17 and _side(float(f"{value:.{decimals}f}"), threshold) != _side(value, threshold):
        decimals += 1
    if decimals == 1:
        return number(value, texts)
    return f"{value:.{decimals}f}".replace(".", texts("format.decimal_mark"))


def _proof(brake: Brake, texts: Texts, key: str | None = None) -> str:
    """`key` is the text that says it, if not that of its figure."""

    def amount(value: float, threshold: float) -> str:
        if brake.figure is Figure.EXIT:
            return str(int(value))
        if brake.figure is Figure.MARGIN:
            return f"{_near(value, threshold, texts)} °C"
        return texts("format.percent", number=_near(value, threshold, texts))

    threshold = amount(brake.threshold, brake.threshold)
    if brake.figure is Figure.MARGIN and brake.value < 0:
        return texts("measure.figure.over", value=amount(-brake.value, 0))
    key = key or f"measure.figure.{brake.figure.value}"
    return texts(key, value=amount(brake.value, brake.threshold), threshold=threshold)


def _brake(brake: Brake, texts: Texts, home: str | None, key: str | None = None) -> str:
    return f"{_named(brake, texts, home)}: {_proof(brake, texts, key)}"


def _unread(failed: Sequence[ReadError | Unread], texts: Texts, home: str | None) -> str:
    return ", ".join(
        f"{show_path(failure.source, home)} ({texts(f'reason.{failure.reason.value}')})" for failure in failed
    )


def _details(run: Run, thresholds: Thresholds, texts: Texts, home: str | None) -> Iterator[str]:
    invalid = list(_invalid(run, texts))
    if invalid:
        yield texts("measure.invalid", reasons=", ".join(invalid))
    if not run.fresh:
        yield texts("measure.not_fresh")
    judged = judge(run, thresholds)
    if judged.brakes:
        yield texts("measure.brake", brake=_brake(judged.brakes[0], texts, home))
        for brake in judged.brakes[1:]:
            yield texts("measure.also", brake=_brake(brake, texts, home))
    else:
        # With something missing, finding nothing does not say that there is nothing.
        yield texts("measure.no_brake_partial" if judged.unjudged or run.unread else "measure.no_brake")
    if judged.unjudged:
        items = [
            f"{_named(missing, texts, home)} ({texts(f'measure.lacks.{missing.figure.value}')})"
            for missing in judged.unjudged
        ]
        yield texts("measure.unjudged", items=", ".join(items))
    if run.unread:
        yield texts("measure.unread", items=_unread(run.unread, texts, home))
    if run.exit_code or run.timed_out:
        full = [_brake(brake, texts, home, "measure.figure.free_before") for brake in full_before(run, thresholds)]
        if full:
            yield texts("measure.full_before", items="; ".join(full))


def render_run(
    run: Run, thresholds: Thresholds, texts: Texts, home: str | None = None, label: str = "run"
) -> str:
    """One run in full. `label` is "baseline", "latest" or "run"."""
    title = texts(f"measure.label.{label}")
    if run.values:
        given = ", ".join(f"{plain(name)}={show_path(value, home)}" for name, value in run.values.items())
        title = f"{title} ({given})"
    head = f"{title}: {_when(run.start)}, {_duration(run.seconds, texts)}, {_outcome(run, texts)}"
    return "\n".join([head, *(f"  {line}" for line in _details(run, thresholds, texts, home))])


def _repo(name: str, runs: list[Run], thresholds: Thresholds, texts: Texts, home: str | None) -> str:
    """Of each set of values, the baseline and the latest run if it is another one."""
    groups: list[list[Run]] = []
    for run in runs:
        group = next((group for group in groups if group[0].values == run.values), None)
        if group is None:
            groups.append([run])
        else:
            group.append(run)
    shown = []
    for group in groups:
        first = baseline(group, name, group[0].values)
        if first is not None:
            shown.append(render_run(first, thresholds, texts, home, "baseline"))
        if first is None or group[-1] is not first:
            shown.append(render_run(group[-1], thresholds, texts, home, "latest"))
    lines = [f"  {line}" for block in shown for line in block.split("\n")]
    return "\n".join([f"{plain(name)}:", *lines])


def render(
    stored: Stored, repos: Sequence[Repo], thresholds: Thresholds, texts: Texts, home: str | None = None
) -> str:
    """What is already measured of each of `repos`, and which have nothing measured or nothing to measure."""
    blocks, unmeasured, without = [], [], []
    for repo in repos:
        runs = [run for run in stored.runs if run.repo == repo.name]
        if runs:
            blocks.append(_repo(repo.name, runs, thresholds, texts, home))
        elif repo.workload is not None:
            unmeasured.append(plain(repo.name))
        else:
            without.append(f"  {plain(repo.name)}: {texts(f'measure.none.{repo.none.value}')}")
    if unmeasured:
        # A line that could not be read may be a measure of one of them.
        key = "measure.unmeasured_unread" if stored.unreadable else "measure.unmeasured"
        blocks.append(texts(key, repos=", ".join(unmeasured)))
    if without:
        blocks.append("\n".join([texts("measure.without"), *without]))
    listed = {repo.name for repo in repos}
    unlisted = sorted({run.repo for run in stored.runs if run.repo not in listed})
    if unlisted:
        blocks.append(texts("measure.unlisted", repos=", ".join(map(plain, unlisted))))
    if stored.unreadable:
        blocks.append(texts("measure.unreadable", lines=", ".join(map(str, stored.unreadable))))
    return "\n\n".join(blocks)


def _command(command: Sequence[str]) -> str:
    """As it would be typed, but for `{out}`, which needs no quotes."""

    def quoted(part: str) -> str:
        bare = part.replace(_OUT, "out")
        return part if shlex.quote(bare) == bare else shlex.quote(part)

    return plain(" ".join(map(quoted, command)))


def render_plan(
    repo: Repo, checkout: Checkout, values: Mapping[str, str], limit: float, texts: Texts, home: str | None = None
) -> str:
    """All that the person has to know before saying yes; `limit` is in seconds."""
    workload = fill(repo.workload, values, _OUT)
    lines = [texts("measure.plan.before", command=_command(command)) for command in workload.before]
    lines.append(texts("measure.plan.command", command=_command(workload.command)))
    folder = show_path(checkout.folder, home)
    lines.append(texts("measure.plan.folder", folder=folder, origin=plain(checkout.origin)))
    if checkout.unread:
        lines.append(texts("measure.plan.unread", items=_unread(checkout.unread, texts, home)))
    if workload.environment:
        items = ", ".join(plain(f"{name}={value}") for name, value in workload.environment.items())
        lines.append(texts("measure.plan.environment", items=items))
    config = workload.config
    if config is not None:
        base = show_path(posixpath.join(checkout.folder, config.base), home)
        items = ", ".join(
            plain(f"{key} = {json.dumps(value, ensure_ascii=False)}") for key, value in config.set.items()
        )
        lines.append(texts("measure.plan.config", variable=plain(config.variable), base=base, items=items))
    if any(_OUT in line for line in lines):
        lines.append(texts("measure.plan.out"))
    key = "measure.plan.turn" if workload.turn else "measure.plan.own_turn"
    lines.append(texts(key, turn=", ".join(workload.turn or workload.own_turn)))
    minutes = f"{limit / 60:g}".replace(".", texts("format.decimal_mark"))
    lines.append(texts("measure.plan.limit_each" if workload.before else "measure.plan.limit", minutes=minutes))
    if workload.changes:
        items = ", ".join(show_path(path, home) for path in workload.changes)
        lines.append(texts("measure.plan.changes", items=items))
    for warning in workload.warnings:
        lines.append(texts("measure.plan.warning", warning=texts(f"measure.warning.{warning.value}")))
    return "\n".join([texts("measure.plan", repo=plain(repo.name)), *(f"  {line}" for line in lines)])


def render_not_found(
    error: NotFound, repo: str, is_given: bool, texts: Texts, home: str | None = None
) -> str:
    """Why there is no folder to measure; `is_given` is whether the person said which."""
    key = f"measure.problem.{error.reason.value}"
    if error.reason is Problem.UNREADABLE and not error.folders:
        key = "measure.problem.no-current"
    elif error.reason is Problem.OTHER_REPO and error.other is None:
        key = "measure.problem.no-origin"
    folders = ", ".join(show_path(folder, home) for folder in error.folders)
    told = [texts(key, folders=folders, repo=plain(repo), other=plain(error.other or ""))]
    if error.unread:
        told.append(texts("measure.problem.unread", items=_unread(error.unread, texts, home)))
    if not is_given:
        told.append(texts("measure.problem.hint"))
    return ". ".join(told)


def render_obstacle(error: NotMeasured, texts: Texts) -> str:
    told = texts(f"measure.obstacle.{error.reason.value}")
    return f"{told}: {plain(error.detail)}" if error.detail else told


def _leavings(log: Path | None, left: Path | None, texts: Texts, home: str | None) -> Iterator[str]:
    if log is not None:
        yield f"  {texts('measure.log', path=show_path(str(log), home))}"
    if left is not None:
        yield f"  {render_left(left, texts, home)}"


def render_left(left: Path, texts: Texts, home: str | None = None) -> str:
    return texts("measure.left", path=show_path(str(left), home))


def render_unmeasured(
    repo: str, reason: str, log: Path | None, left: Path | None, texts: Texts, home: str | None = None
) -> str:
    """`reason` is already for a person."""
    head = texts("measure.unmeasured_now", repo=plain(repo), reason=reason)
    return "\n".join([head, *_leavings(log, left, texts, home)])


def render_measured(
    run: Run,
    stored: Stored,
    thresholds: Thresholds,
    log: Path,
    left: Path | None,
    texts: Texts,
    home: str | None = None,
) -> str:
    """The run just made, `stored` being what the history has now."""
    label = "baseline" if run == baseline(stored.runs, run.repo, run.values) else "run"
    lines = [render_run(run, thresholds, texts, home, label)]
    if label == "baseline" and stored.unreadable:
        lines.append(f"  {texts('measure.baseline_unread', lines=', '.join(map(str, stored.unreadable)))}")
    return "\n".join([*lines, *_leavings(log, left, texts, home)])
