"""What a probe gives back."""

from dataclasses import dataclass
from datetime import datetime
from enum import Enum

from gvsh.platforms import Reason


class Outcome(str, Enum):
    """READ has a value; UNREADABLE is never good news; NOT_APPLICABLE is something this machine does not have."""

    READ = "read"
    UNREADABLE = "unreadable"
    NOT_APPLICABLE = "not-applicable"


class Unit(str, Enum):
    """The unit of a number."""

    BYTES = "bytes"
    CELSIUS = "celsius"
    PERCENT = "percent"
    COUNT = "count"


@dataclass(frozen=True)
class Reading:
    """One value of the machine at a moment, or why there is none.

    `at` has a time zone. `subject` tells apart what a probe reads several of, such as disks; two subjects can be
    equal (two NVMe drives) and then `source` differs. READ has quantity, value and source, and a unit if the
    value is a number. UNREADABLE has the source that failed and the reason, and it is about the probe: its other
    readings may be there. NOT_APPLICABLE has the probe alone.
    """

    probe: str
    at: datetime
    outcome: Outcome
    source: str | None = None
    subject: str | None = None
    quantity: str | None = None
    value: int | float | str | None = None
    unit: Unit | None = None
    reason: Reason | None = None
