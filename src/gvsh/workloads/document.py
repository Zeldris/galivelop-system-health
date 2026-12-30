"""The measured runs as `gvsh.measure/0`."""

from collections.abc import Sequence
from datetime import datetime
from enum import Enum
from pathlib import Path
from typing import NamedTuple

from gvsh.names import utf8
from gvsh.workloads.brakes import Brake, Thresholds, Unjudged, full_before, judge
from gvsh.workloads.catalog import Repo
from gvsh.workloads.checkout import Problem
from gvsh.workloads.history import Stored
from gvsh.workloads.launch import NotMeasured
from gvsh.workloads.model import Run, baseline
from gvsh.workloads.record import to_data

KIND = "gvsh.measure/0"


class Refusal(str, Enum):
    """Why the person's side stopped a measure."""

    DECLINED = "declined"
    # There was nowhere to show what would be run.
    NOT_SHOWN = "not-shown"


class Refused(NamedTuple):
    """Why nothing was launched, when it is not `launch` that says it."""

    reason: Problem | Refusal
    detail: str | None = None


class Attempt(NamedTuple):
    """What asking for a measure left besides its run: `log` has what was printed, `left` is the `{out}` folder that
    could not be deleted, `saved` says whether the run is in the history.
    """

    log: Path | None = None
    left: Path | None = None
    saved: bool = False
    not_measured: NotMeasured | Refused | None = None


def _name(value: object) -> str | None:
    return None if value is None else utf8(str(value))


def _found(found: Brake | Unjudged) -> dict[str, object]:
    data = {**found._asdict(), "bottleneck": found.bottleneck.value, "figure": found.figure.value}
    data["subject"] = _name(found.subject)
    return data


def _run(run: Run, stored: Stored, thresholds: Thresholds) -> dict[str, object]:
    data = to_data(run)
    for key in ("repo", "start"):
        data[key] = utf8(data[key])
    for key in ("disks", "stalled", "gpus", "temperatures"):
        data[key] = {utf8(name): value for name, value in data[key].items()}
    data["unread"] = [{**unread, "source": utf8(unread["source"])} for unread in data["unread"]]
    data["values"] = {utf8(name): utf8(value) for name, value in data["values"].items()}
    judged = judge(run, thresholds)
    return {
        **data,
        "baseline": run == baseline(stored.runs, run.repo, run.values),
        "valid": run.valid,
        "brakes": [_found(brake) for brake in judged.brakes],
        "unjudged": [_found(missing) for missing in judged.unjudged],
        "full_before": [_found(brake) for brake in full_before(run, thresholds)],
    }


def _attempt(attempt: Attempt) -> dict[str, object]:
    refused = attempt.not_measured
    return {
        "log": _name(attempt.log),
        "left": _name(attempt.left),
        "saved": attempt.saved,
        "not_measured": refused and {"reason": refused.reason.value, "detail": _name(refused.detail)},
    }


def document(
    at: datetime,
    repos: Sequence[Repo],
    stored: Stored,
    thresholds: Thresholds,
    *,
    runs: Sequence[Run] | None = None,
    attempt: Attempt | None = None,
) -> dict[str, object]:
    """Of each of `repos`, its runs among `runs`, which are all those `stored` if not given. Which one is the baseline
    is always decided over what is stored.
    """
    shown = stored.runs if runs is None else runs
    listed = {repo.name for repo in repos}
    return {
        "kind": KIND,
        "at": at.isoformat(),
        "repos": [
            {
                "repo": repo.name,
                "read": repo.read,
                "none": repo.none and repo.none.value,
                "runs": [_run(run, stored, thresholds) for run in shown if run.repo == repo.name],
            }
            for repo in repos
        ],
        "unreadable": list(stored.unreadable),
        "unlisted": sorted({utf8(run.repo) for run in shown if run.repo not in listed}),
        "attempt": None if attempt is None else _attempt(attempt),
    }
