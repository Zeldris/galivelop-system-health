"""What each repo asks of the machine, against what there is. It only reads."""

from gvsh.needs.catalog import Catalog, Repo, Tool, load_catalog
from gvsh.needs.model import Found, Kind, Need, Result, Status, Use, Why
from gvsh.needs.survey import KIND, RepoNeeds, Survey, document, satisfies, survey_needs

__all__ = [
    "KIND",
    "Catalog",
    "Found",
    "Kind",
    "Need",
    "Repo",
    "RepoNeeds",
    "Result",
    "Status",
    "Survey",
    "Tool",
    "Use",
    "Why",
    "document",
    "load_catalog",
    "satisfies",
    "survey_needs",
]
