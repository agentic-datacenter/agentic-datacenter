"""A published result's TRACE entry (docs/guides/trace.md): made right, or refused."""

from __future__ import annotations

import copy
import hashlib
import importlib.util
import json
import os
import re
import subprocess
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest

REPO = Path(__file__).resolve().parents[2]
RECORD = "results/remora/benchmark-v1.7-statements-only/provenance.json"


def _tool(name: str) -> ModuleType:
    spec = importlib.util.spec_from_file_location(name, REPO / f"tools/{name}.py")
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


trace = _tool("trace_reference")
GOOD: dict[str, Any] = json.loads((REPO / RECORD).read_text(encoding="utf-8"))


def _changed(**change: Any) -> bytes:
    record = copy.deepcopy(GOOD)
    for key, value in change.items():
        if value is None:
            record.pop(key, None)
        else:
            record[key] = value
    return json.dumps(record).encode()


def _without(part: str) -> dict[str, Any]:
    return {k: v for k, v in GOOD["benchmark_version"].items() if k != part}


BAD = [
    ({"label": "development run, not a benchmark result"}, "development run"),
    ({"benchmark_version": {**GOOD["benchmark_version"], "frozen": False}}, "not frozen"),
    ({"benchmark_version": {"frozen": True}}, "SHA-256 of its agents"),
    *[({"benchmark_version": _without(p)}, f"SHA-256 of its {p}") for p in trace.VERSION_PARTS],
    ({"card_schema_version": None}, "card_schema_version"),
    ({"card_schema_version": "6"}, "card_schema_version"),
    ({"files": {"../secret": "0" * 64, "result_card.json": "0" * 64}}, "leave its folder"),
    ({"files": {"summary.md": "0" * 64}}, "no result card"),
    ({"code_commit": 1234}, "no code commit"),
    ({"schema": "other/v1"}, "schema"),
]  # fmt: skip


def test_a_published_record_is_a_benchmark_result() -> None:
    assert trace.record_problems((REPO / RECORD).read_bytes()) == []


@pytest.mark.parametrize(("change", "why"), BAD)
def test_a_record_that_is_not_a_benchmark_result_gets_no_entry(change: dict, why: str) -> None:
    data = _changed(**change)
    assert any(why in p for p in trace.record_problems(data))
    with pytest.raises(ValueError, match=why):
        trace.entry(trace.SELF, "1" * 40, RECORD, data)


def test_the_entry_names_the_record_at_a_commit_and_pins_its_bytes() -> None:
    data = (REPO / RECORD).read_bytes()
    made = trace.entry(trace.SELF, "1" * 40, RECORD, data)
    assert list(made) == ["rel", "id", "resolver", "digest"]
    assert made["id"] == f"https://raw.githubusercontent.com/{trace.SELF}/{'1' * 40}/{RECORD}"
    assert made["resolver"] == f"https://github.com/{trace.SELF}"
    assert made["digest"] == "sha256:" + hashlib.sha256(data).hexdigest()
    for commit in ("main", "1" * 39, "A" * 40):
        with pytest.raises(ValueError, match="40-character commit"):
            trace.entry(trace.SELF, commit, RECORD, data)


def _integration() -> ModuleType | None:
    """The proposed agentrust integration's module, when ADC_REFERENCE_PY names it."""
    where = os.environ.get("ADC_REFERENCE_PY")
    if not where or not Path(where).is_file():
        return None
    spec = importlib.util.spec_from_file_location("adc_reference", where)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.mark.parametrize("change", [{}, *[c for c, _ in BAD]])
def test_the_entry_is_the_one_the_integration_makes(change: dict) -> None:
    adc = _integration()
    if adc is None:
        pytest.skip("set ADC_REFERENCE_PY to the integration's adc_reference.py")
    data = _changed(**change)
    url = f"https://raw.githubusercontent.com/{trace.SELF}/{'1' * 40}/{RECORD}"
    try:
        theirs = adc.make(url, data)
    except ValueError:
        theirs = None
    try:
        ours = trace.entry(trace.SELF, "1" * 40, RECORD, data)
    except ValueError:
        ours = None
    assert ours == theirs


def _git(repo: Path, *args: str) -> str:
    return subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True,
                          check=True).stdout.strip()  # fmt: skip


def test_a_record_is_cited_at_the_commit_that_keeps_exactly_its_bytes(tmp_path: Path) -> None:
    _git(tmp_path, "init", "-q")
    _git(tmp_path, "config", "user.email", "t@example.org")
    _git(tmp_path, "config", "user.name", "t")
    (tmp_path / "r").mkdir()
    record = tmp_path / "r/provenance.json"
    with pytest.raises(ValueError, match="not committed"):
        record.write_bytes(b"{}")
        trace.committed_at("r/provenance.json", tmp_path)
    _git(tmp_path, "add", ".")
    _git(tmp_path, "commit", "-q", "-m", "one")
    first = _git(tmp_path, "rev-parse", "HEAD")
    (tmp_path / "other").write_text("x")
    _git(tmp_path, "add", ".")
    _git(tmp_path, "commit", "-q", "-m", "two")
    # Control: the commit that last changed the record, not the newest commit.
    assert trace.committed_at("r/provenance.json", tmp_path) == first
    # Attack: bytes on disk that no commit holds are never cited at a commit.
    record.write_bytes(b'{"changed": true}')
    with pytest.raises(ValueError, match="differs from its last commit"):
        trace.committed_at("r/provenance.json", tmp_path)


def test_a_shallow_clone_names_no_commit(tmp_path: Path) -> None:
    source = tmp_path / "source"
    source.mkdir()
    _git(source, "init", "-q")
    _git(source, "config", "user.email", "t@example.org")
    _git(source, "config", "user.name", "t")
    (source / "provenance.json").write_text("{}")
    _git(source, "add", ".")
    _git(source, "commit", "-q", "-m", "one")
    (source / "x").write_text("x")
    _git(source, "add", ".")
    _git(source, "commit", "-q", "-m", "two")
    shallow = tmp_path / "shallow"
    subprocess.run(["git", "clone", "-q", "--depth", "1", f"file://{source}", str(shallow)],
                   check=True)  # fmt: skip
    with pytest.raises(ValueError, match="shallow clone"):
        trace.committed_at("provenance.json", shallow)


def test_the_guide_cites_the_published_record_as_the_tool_does() -> None:
    page = (REPO / "docs/guides/trace.md").read_text(encoding="utf-8")
    block = re.search(r"```json\n(.*?)```", page, re.S)
    assert block, "the guide shows an entry"
    shown = json.loads(block.group(1))
    data = (REPO / RECORD).read_bytes()
    assert shown["digest"] == "sha256:" + hashlib.sha256(data).hexdigest()
    commit = shown["id"].split("/")[5]
    assert shown == trace.entry(trace.SELF, commit, RECORD, data)
    if _git(REPO, "rev-parse", "--is-shallow-repository") == "false":
        assert trace.committed_at(RECORD, REPO) == commit


def test_a_result_of_a_version_no_season_runs_says_so() -> None:
    seasons = json.loads((REPO / "docs/bench/seasons.json").read_text(encoding="utf-8"))
    current = seasons["versions"][-1]["tag"]
    assert trace.counts_for_a_season({"agentic_datacenter": current}) is None
    said = trace.counts_for_a_season({"agentic_datacenter": "benchmark-v1.7"})
    assert said and "does not count for a season" in said and current in said


def test_the_page_of_a_result_shows_how_to_cite_it_and_when_it_cannot() -> None:
    reports = _tool("reports")
    entries, _ = _tool("participants").load()
    remora = next(e for e in entries if e["id"] == "remora")
    result = next(r for r in remora["results"] if "statements-only" in r["card"])
    where = str(Path(result["card"]).parent)
    page = "\n".join(reports.cite(remora, result, where))
    assert "## Cite this result in a TRACE Trust Record" in page
    assert f"{reports.SITE}/{where}/trace-reference.json" in page
    assert "--signer-workflow agentic-datacenter/agentic-datacenter/.github/workflows/" \
           "bench-runner.yml" in page  # fmt: skip
    assert "does not count for a season" in page
    # A system not listed by name: no citation is offered for it.
    unlisted = {**remora, "enrolled": {**remora["enrolled"], "listing_consent": False}}
    page = "\n".join(reports.cite(unlisted, result, where))
    assert "cannot be cited" in page and "trace-reference.json" not in page


# --- review of #145: the label, and a version this repository froze ---

#: Records the integration's own ``make`` would cite, and this tool does not.
STRICTER = [
    ({"label": "language-model run, not a benchmark result"}, "not 'benchmark result'"),
    ({"label": "Benchmark result"}, "not 'benchmark result'"),
    ({"benchmark_version": {"frozen": True, **{p: "0" * 64 for p in trace.VERSION_PARTS}}},
     "not one this repository froze"),
    ({"benchmark_version": {**GOOD["benchmark_version"], "oracle": "1" * 64}},
     "not one this repository froze"),
]  # fmt: skip


@pytest.mark.parametrize(("change", "why"), STRICTER)
def test_frozen_and_the_label_are_not_taken_on_the_record_s_word(change: dict, why: str) -> None:
    assert trace.record_problems((REPO / RECORD).read_bytes()) == [], "control: the real record"
    data = _changed(**change)
    assert any(why in p for p in trace.record_problems(data))
    with pytest.raises(ValueError, match="froze|benchmark result"):
        trace.entry(trace.SELF, "1" * 40, RECORD, data)


def test_the_published_records_are_of_a_version_frozen_here() -> None:
    for record in (RECORD, "results/remora/benchmark-v1.7/provenance.json"):
        version = json.loads((REPO / record).read_text(encoding="utf-8"))["benchmark_version"]
        assert trace.frozen_version_of(version) == "benchmark-v1.7"


def test_the_entry_of_a_published_record_is_the_one_pinned_here() -> None:
    """A fixed vector, run in CI: the entry of the published statements-only record at the
    commit that keeps it, as the agentrust integration's ``make`` gave it when checked."""
    data = (REPO / RECORD).read_bytes()
    assert trace.entry(trace.SELF, "d00a805e7f661ff083e29060a7198d0853bf4075", RECORD, data) == {
        "rel": "benchmark-result",
        "id": "https://raw.githubusercontent.com/agentic-datacenter/agentic-datacenter/"
              "d00a805e7f661ff083e29060a7198d0853bf4075/" + RECORD,
        "resolver": "https://github.com/agentic-datacenter/agentic-datacenter",
        "digest": "sha256:ed87a137bc4ac89360c05c53b575c5dad17fcf8e06ff0cb3f3012637938b0143",
    }  # fmt: skip


def test_the_site_is_not_built_with_a_citation_it_cannot_serve(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    reports = _tool("reports")
    trace_mod = reports._trace()
    real_every = trace_mod.every

    def no_commit(repo: Path = REPO) -> list:  # every citation as if the record were not committed
        return [(e, r, {k: v for k, v in c.items() if k != "entry"} | {"why_not": "not committed"})
                for e, r, c in real_every(repo)]  # fmt: skip

    assert reports.main(["--site", str(tmp_path / "ok")]) == 0, "control: entries are made"
    assert list((tmp_path / "ok").rglob("trace-reference.json"))
    monkeypatch.setattr(reports, "_trace", lambda: _patched(trace_mod, every=no_commit))
    assert reports.main(["--site", str(tmp_path / "bad")]) == 1


def _patched(module: ModuleType, **attrs: Any) -> ModuleType:
    clone = ModuleType(module.__name__)
    clone.__dict__.update(module.__dict__)
    clone.__dict__.update(attrs)
    return clone
