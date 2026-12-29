"""What `gvsh check` prints for a person."""

from gvsh.diagnosis import Finding, Measured, Outcome, Reading, Report, Unit, Unjudged
from gvsh.texts import Texts

SIZES = ("B", "kB", "MB", "GB", "TB")
# Groups of a finding that are named; the rest are only counted.
GROUPS_SHOWN = 5


def _plain(text: str) -> str:
    """A name of the machine, with what could break the line or drive the terminal escaped."""
    text = text.encode("utf-8", "surrogateescape").decode("utf-8", "backslashreplace")
    return "".join(char if char.isprintable() else char.encode("unicode_escape").decode("ascii") for char in text)


def _number(value: float, texts: Texts) -> str:
    text = str(value) if isinstance(value, int) else f"{value:.1f}"
    return text.replace(".", texts("format.decimal_mark"))


def _amount(value: float, unit: Unit | None, texts: Texts) -> str:
    if unit is Unit.BYTES:
        step = 0
        while value >= 1000 and step < len(SIZES) - 1:
            value /= 1000
            step += 1
        return f"{_number(value, texts)} {SIZES[step]}"
    number = _number(value, texts)
    if unit is Unit.PERCENT:
        return texts("format.percent", number=number)
    return f"{number} °C" if unit is Unit.CELSIUS else number


def _shown(reading: Reading, texts: Texts) -> str:
    if isinstance(reading.value, str):
        return _plain(reading.value)
    return _amount(reading.value, reading.unit, texts)


def _finding(finding: Finding, texts: Texts) -> str:
    """The text of the rule, which can use the value, the subject, the room left, the groups and any reading."""
    measured = finding.measured
    values = {reading.quantity.replace("-", "_"): _shown(reading, texts) for reading in measured.readings}
    values["value"] = _amount(measured.value, finding.unit, texts)
    values["subject"] = _plain(measured.subject or "")
    if measured.available is not None:
        values["available"] = _amount(measured.available, Unit.BYTES, texts)
    groups = [f"{_plain(group.name)} ({group.count})" for group in measured.groups[:GROUPS_SHOWN]]
    hidden = sum(group.count for group in measured.groups[GROUPS_SHOWN:])
    if hidden:
        groups.append(texts("check.more_groups", count=hidden))
    values["groups"] = ", ".join(groups)
    key = f"finding.{finding.rule}"
    if finding.rule == "failed-units":
        key += f".{measured.subject}"
    return f"{texts(f'severity.{finding.severity.value}')}: {texts(key, **values)}"


def _unjudged(measured: Measured, texts: Texts) -> str:
    """What it is, by its subject or else its probe; without a limit, also what it reads."""
    reading = measured.readings[0]
    name = _plain(measured.subject) if measured.subject else texts(f"probe.{reading.probe}")
    return f"{name} ({_shown(reading, texts)})" if measured.why is Unjudged.NO_LIMIT else name


def render(report: Report, texts: Texts) -> str:
    """The findings, worst first, and then what could not be read or judged: silence would pass for good news."""
    unreadable = [reading for reading in report.readings if reading.outcome is Outcome.UNREADABLE]
    absent = [reading for reading in report.readings if reading.outcome is Outcome.NOT_APPLICABLE]
    lines = [_finding(finding, texts) for finding in report.findings]
    if not lines:
        lines.append(texts("check.nothing_readable" if unreadable else "check.nothing"))
    notes = []
    if unreadable:
        notes.append(texts("check.unreadable"))
        for reading in unreadable:
            probe, reason = texts(f"probe.{reading.probe}"), texts(f"reason.{reading.reason.value}")
            notes.append(f"  {probe}: {_plain(reading.source)} ({reason})")
    for why in Unjudged:
        items = [_unjudged(measured, texts) for measured in report.unjudged if measured.why is why]
        if items:
            notes.append(texts(f"check.unjudged.{why.value}", items=", ".join(items)))
    if absent:
        items = (texts(f"probe.{reading.probe}") for reading in absent)
        notes.append(texts("check.not_applicable", items=", ".join(items)))
    if notes:
        lines += ["", *notes]
    return "\n".join(lines)
