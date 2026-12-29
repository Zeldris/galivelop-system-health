"""The report: the readings and findings of a moment, and their JSON document, `gvsh.report/0`.

The document is described by schemas/gvsh.report.0.schema.json. It is for programs: nothing in it is translated.
"""

from collections.abc import Callable, Iterable
from dataclasses import dataclass
from datetime import datetime

from gvsh.diagnosis.metrics import Measured
from gvsh.diagnosis.probes import PROBES, Probe, now, take
from gvsh.diagnosis.reading import Reading
from gvsh.diagnosis.rules import Finding, Rule, judge, load_rules
from gvsh.platforms import Platform

KIND = "gvsh.report/0"


@dataclass(frozen=True)
class Report:
    """`unjudged` is what was read but no rule can tell whether it is good."""

    at: datetime
    readings: tuple[Reading, ...]
    findings: tuple[Finding, ...]
    unjudged: tuple[Measured, ...]


def examine(
    platform: Platform,
    probes: Iterable[Probe] = PROBES,
    rules: Iterable[Rule] | None = None,
    clock: Callable[[], datetime] = now,
) -> Report:
    """Diagnose the machine, by default with the rules of the catalog. Nothing changes and nothing is sent."""
    at = clock()
    readings = take(platform, probes, clock)
    return Report(at, readings, *judge(readings, load_rules() if rules is None else rules))


def _text(value: object) -> object:
    """Bytes that are not UTF-8 come as lone surrogates, which strict JSON readers reject: they become \\xNN."""
    if isinstance(value, str):
        return value.encode("utf-8", "surrogateescape").decode("utf-8", "backslashreplace")
    return value


def document(report: Report) -> dict[str, object]:
    """The report as `gvsh.report/0`. Its findings name their readings by position in `readings`."""
    positions = {id(reading): position for position, reading in enumerate(report.readings)}

    def proof(measured: Measured) -> list[int]:
        return [positions[id(reading)] for reading in measured.readings]

    return {
        "kind": KIND,
        "at": report.at.isoformat(),
        "findings": [
            {
                "rule": finding.rule,
                "severity": finding.severity.value,
                "subject": _text(finding.measured.subject),
                "value": finding.measured.value,
                "threshold": finding.threshold,
                "unit": finding.unit.value,
                "available": finding.measured.available,
                "groups": [
                    {"name": _text(group.name), "count": group.count} for group in finding.measured.groups
                ],
                "readings": proof(finding.measured),
            }
            for finding in report.findings
        ],
        "unjudged": [position for measured in report.unjudged for position in proof(measured)],
        "readings": [
            {
                "probe": reading.probe,
                "at": reading.at.isoformat(),
                "outcome": reading.outcome.value,
                "source": _text(reading.source),
                "subject": _text(reading.subject),
                "quantity": reading.quantity,
                "value": _text(reading.value),
                "unit": reading.unit and reading.unit.value,
                "reason": reading.reason and reading.reason.value,
            }
            for reading in report.readings
        ],
    }
