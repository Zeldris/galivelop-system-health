"""The rules: they compare what the probes read with the thresholds of a catalog, catalogs/rules.json."""

import json
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from enum import Enum
from importlib import resources

from gvsh.diagnosis.metrics import METRICS, Measured
from gvsh.diagnosis.reading import Outcome, Reading, Unit


class Severity(str, Enum):
    """How much a finding matters, worst first."""

    CRITICAL = "critical"
    WARNING = "warning"
    INFO = "info"


@dataclass(frozen=True)
class Rule:
    """`thresholds` has the severities the rule can give, worst first; reaching one is enough."""

    id: str
    probe: str
    metric: str
    thresholds: Mapping[Severity, float]


@dataclass(frozen=True)
class Finding:
    """Something worth knowing or fixing. `threshold` is the one that was reached; `unit` is also that of the value."""

    rule: str
    severity: Severity
    threshold: float
    unit: Unit
    measured: Measured


def load_rules() -> tuple[Rule, ...]:
    """The rules of the catalog, in its order."""
    path = resources.files("gvsh") / "catalogs" / "rules.json"
    return tuple(
        Rule(
            entry["id"],
            entry["probe"],
            entry["metric"],
            {severity: entry[severity.value] for severity in Severity if severity.value in entry},
        )
        for entry in json.loads(path.read_text(encoding="utf-8"))["rules"]
    )


def judge(readings: Iterable[Reading], rules: Iterable[Rule]) -> tuple[tuple[Finding, ...], tuple[Measured, ...]]:
    """The findings, worst first and then in the order of the rules, and what could not be judged."""
    read = [reading for reading in readings if reading.outcome is Outcome.READ]
    findings: list[Finding] = []
    unjudged: list[Measured] = []
    for rule in rules:
        metric = METRICS[rule.metric]
        for measured in metric.measure(reading for reading in read if reading.probe == rule.probe):
            if measured.value is None:
                # Two rules of one metric find the same thing.
                if measured not in unjudged:
                    unjudged.append(measured)
                continue
            for severity, threshold in rule.thresholds.items():
                if measured.value >= threshold if metric.high_is_bad else measured.value <= threshold:
                    findings.append(Finding(rule.id, severity, threshold, metric.unit, measured))
                    break
    order = list(Severity)
    findings.sort(key=lambda finding: order.index(finding.severity))
    return tuple(findings), tuple(unjudged)
