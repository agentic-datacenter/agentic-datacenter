"""The citation metadata names one author by one ORCID iD, in both files Zenodo and
GitHub read, so an archived release is listed on the author's ORCID record."""

from __future__ import annotations

import json
from pathlib import Path

import yaml

REPO = Path(__file__).resolve().parents[2]


def test_citation_and_zenodo_name_the_same_author_and_orcid() -> None:
    cff = yaml.safe_load((REPO / "CITATION.cff").read_text(encoding="utf-8"))
    zenodo = json.loads((REPO / ".zenodo.json").read_text(encoding="utf-8"))
    orcid = cff["authors"][0]["orcid"]
    assert orcid.startswith("https://orcid.org/")
    assert zenodo["creators"] == [
        {"name": "Skogbrott, Stian", "orcid": orcid.removeprefix("https://orcid.org/")}
    ]
    assert cff["title"] == zenodo["title"]
    assert cff["license"] == zenodo["license"] == "BUSL-1.1"
