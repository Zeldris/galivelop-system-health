"""What an area is."""

from enum import Enum
from typing import NamedTuple


class AreaClass(str, Enum):
    """What would be lost with an area, least first."""

    REGENERABLE = "regenerable"
    DOWNLOADABLE = "downloadable"
    OUTPUT = "output"
    PERSONAL = "personal"


class OwnerKind(str, Enum):
    """Who can decide about an area."""

    REPO = "repo"
    APP = "app"
    SYSTEM = "system"
    PERSON = "person"


class Owner(NamedTuple):
    """`name` tells repos and apps apart; the system and the person have none."""

    kind: OwnerKind
    name: str | None = None


class Area(NamedTuple):
    """The directory `path` and what is under it, except for the areas inside. What is not recognised is None."""

    path: str
    owner: Owner | None = None
    area_class: AreaClass | None = None
