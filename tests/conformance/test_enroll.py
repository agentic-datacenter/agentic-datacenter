"""Registering is all it takes: an entry is made from the form, only with consent.

tools/enroll.py reads a registration issue as data. With "Listed by name" ticked it
proposes an entry made only of what the form says; without it nothing is named; a
closed or unticked registration proposes the entry's removal, and a registration of an
earlier form, which consented in words, is never read as withdrawn.
"""

from __future__ import annotations

import base64
import importlib.util
import sys
from pathlib import Path
from typing import Any

import pytest
import yaml

REPO = Path(__file__).resolve().parents[2]
pytestmark = pytest.mark.req("ADC-INT-016")
sys.path.insert(0, str(REPO / "tools"))
_spec = importlib.util.spec_from_file_location("enroll", REPO / "tools/enroll.py")
assert _spec and _spec.loader
enroll = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(enroll)
_p = importlib.util.spec_from_file_location("participants", REPO / "tools/participants.py")
assert _p and _p.loader
participants = importlib.util.module_from_spec(_p)
_p.loader.exec_module(participants)

SHA = "a" * 40
_existing_proposal = enroll._existing_proposal


def _form(listed: bool = True, version: str = SHA, independent: bool = True,
          name: str = "Acme Gate", repository: str = "acme/gate") -> str:  # fmt: skip
    box = "x" if listed else " "
    return f"""### 01 · Project / gate name

{name}

### 02 · Exact version (must be fixed)

{version}

### 03 · How will you connect it?

HTTP service (http_gate)

### Project URL (optional)

https://github.com/{repository}

### Repository that runs the workflow (optional)

{repository}

### Name on the card (optional)

_No response_

### What it checks itself (optional)

- [x] Signed mandates: who may act, from signed statements (ADC_GATE_VERIFIES_MANDATES=1).
- [ ] Signed exact steps only: one person's signature of one exact action.

### What does your system bring? (optional)

- [x] Decisions: it decides on each proposed action.
- [ ] Findings: it states what it found, such as whether a mandate holds, without deciding.

### Listed by name (optional)

- [{box}] List this system by name in docs/bench/participants.md, with its results and findings.

### Independent gate (optional)

- [{"x" if independent else " "}] The people who wrote this gate did not write its contracts.
"""


def _issue(number: int = 500, state: str = "open", author: str = "acme",
           **form: Any) -> dict[str, Any]:  # fmt: skip
    return {"number": number, "state": state, "body": _form(**form),
            "created_at": "2026-12-01T10:00:00Z", "user": {"login": author}}  # fmt: skip


@pytest.fixture
def repo(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> dict[str, Any]:
    (tmp_path / "docs/bench/participants").mkdir(parents=True)
    seen: dict[str, Any] = {"proposed": [], "told": []}

    def propose(repo: Path, branch: str, paths: Any, title: str, body: str, dry: bool) -> str:
        seen["proposed"].append((branch, title))
        return f"https://github.com/x/pull/{len(seen['proposed'])}"

    monkeypatch.setattr(enroll.github_api, "propose", propose)
    monkeypatch.setattr(enroll, "_page", lambda repo: None)
    monkeypatch.setattr(enroll, "_told", lambda number: False)
    monkeypatch.setattr(enroll, "_tell", lambda n, e, p: seen["told"].append(n))
    seen["claims"] = set()
    seen["open"] = {}
    monkeypatch.setattr(
        enroll,
        "_existing_proposal",
        lambda entry_id, text: (
            "https://github.com/x/pull/1" if seen["open"].get(entry_id) == text else None
        ),
    )
    monkeypatch.setattr(
        enroll,
        "_claimed",
        lambda author, repository: (author.lower(), repository.lower()) in seen["claims"],
    )
    seen["root"] = tmp_path
    return seen


def test_a_registration_with_consent_gets_its_entry_from_the_form_alone(repo: dict) -> None:
    assert enroll.sync([_issue()], repo["root"]) == [
        "enroll acme-gate: https://github.com/x/pull/1"
    ]
    path = repo["root"] / "docs/bench/participants/acme-gate.yaml"
    entry = yaml.safe_load(path.read_text())
    assert entry["name"] == "Acme Gate" and entry["gate"] == "acme_gate" and entry["version"] == SHA
    assert entry["connection"] == "http_gate" and entry["relation"] == "independent"
    assert entry["provides"] == ["decisions"]
    assert entry["capabilities"] == {"verifies_mandates": "uses"}
    assert entry["ci"] == {"repository": "acme/gate", "workflow": "agentic-datacenter.yml"}
    assert entry["enrolled"]["listing_consent"] is True and entry["results"] == []
    assert participants._problems(entry, "acme-gate", repo["root"]) == []
    assert repo["told"] == [500], "the registration is told once what happens next"


def test_without_consent_nothing_is_named(repo: dict) -> None:
    assert enroll.sync([_issue(listed=False)], repo["root"]) == []
    assert not list((repo["root"] / "docs/bench/participants").iterdir())
    assert repo["told"] == []


def test_a_version_that_is_not_exact_gives_no_entry(repo: dict, capsys: Any) -> None:
    assert enroll.sync([_issue(version="main")], repo["root"]) == []
    assert "exact version" in capsys.readouterr().out


def test_unstated_independence_is_said_as_not_stated(repo: dict) -> None:
    enroll.sync([_issue(independent=False)], repo["root"])
    entry = yaml.safe_load((repo["root"] / "docs/bench/participants/acme-gate.yaml").read_text())
    assert entry["relation"] == "not_stated"


def test_an_entry_is_left_alone_and_removed_only_when_the_registration_withdraws(
    repo: dict,
) -> None:
    enroll.sync([_issue()], repo["root"])
    path = repo["root"] / "docs/bench/participants/acme-gate.yaml"
    path.write_text(path.read_text().replace("acme_gate", "their_own_name"))
    assert enroll.sync([_issue()], repo["root"]) == [], "from then on it is theirs"
    assert "their_own_name" in path.read_text()
    assert enroll.sync([_issue(listed=False)], repo["root"])[0].startswith("remove acme-gate")
    assert not path.exists()


def test_a_closed_registration_removes_and_an_earlier_form_never_does(repo: dict) -> None:
    enroll.sync([_issue()], repo["root"])
    earlier = {"number": 500, "state": "open", "body": "### Listing\n\nI agree that this "
               "system is listed by name in the table of enrolled systems.\n"}  # fmt: skip
    assert enroll.sync([earlier], repo["root"]) == []
    assert enroll.sync([_issue(state="closed")], repo["root"])[0].startswith("remove")


def test_a_name_already_taken_is_left_to_a_maintainer(repo: dict, capsys: Any) -> None:
    enroll.sync([_issue()], repo["root"])
    assert enroll.sync([_issue(number=501)], repo["root"]) == []
    assert "taken" in capsys.readouterr().out


def test_a_refused_pull_request_gives_its_link_and_fails_the_job(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import urllib.error

    api = enroll.github_api
    calls: list[tuple[str, str]] = []

    def request(method: str, url: str, body: Any = None) -> bytes:
        calls.append((method, url))
        if method == "POST" and url.endswith("/pulls"):
            raise urllib.error.HTTPError(url, 403, "Forbidden", {}, None)  # type: ignore[arg-type]
        return b"[]"

    monkeypatch.setattr(api, "request", request)
    monkeypatch.setattr(api, "_git", lambda *a, **k: "M x\n")
    monkeypatch.setattr(api, "refused", [])
    link = api.propose(tmp_path, "enroll/acme", ["docs"], "t", "b")
    assert link.endswith("/compare/main...enroll/acme?expand=1")
    assert api.refused and "refused the pull request (403)" in api.refused[0]
    assert not any(url.endswith("/dispatches") for _, url in calls), "no checks without a PR"


def test_a_registration_is_not_told_of_a_pull_request_that_was_refused(
    repo: dict, monkeypatch: pytest.MonkeyPatch
) -> None:
    link = "https://github.com/x/compare/main...enroll/acme-gate?expand=1"
    monkeypatch.setattr(enroll.github_api, "propose", lambda *a, **k: link)
    assert enroll.sync([_issue()], repo["root"]) == [f"enroll acme-gate: {link}"]
    assert repo["told"] == [], "no message about a pull request that does not exist"


# --- Audit: enrolment in another's name, unbounded proposals, overwriting -----------


def test_a_repository_of_someone_else_is_not_enrolled_in_its_name(repo: dict, capsys: Any) -> None:
    """Anyone could enrol a system under another organization's repository."""
    assert enroll.sync([_issue(author="mallory")], repo["root"]) == []
    said = capsys.readouterr().out
    assert "acme/gate" in said and "mallory" in said and "claim" in said
    assert not list((repo["root"] / "docs/bench/participants").iterdir())
    # The owner's member, or anyone the repository itself names in its claim file.
    repo["claims"].add(("mallory", "acme/gate"))
    assert enroll.sync([_issue(author="mallory")], repo["root"])


def test_a_registration_without_an_author_is_not_enrolled(repo: dict, capsys: Any) -> None:
    issue = _issue()
    del issue["user"]
    assert enroll.sync([issue], repo["root"]) == []
    assert "who registered" in capsys.readouterr().out


def test_a_pending_registration_is_never_taken_over_by_a_later_one(repo: dict, capsys: Any) -> None:
    """The second registration of a name would push over the first one's branch."""
    first = _issue(500)
    second = _issue(501, author="mallory", repository="mallory/gate")
    assert enroll.sync([second, first], repo["root"], only=501) == []
    assert "pending registration" in capsys.readouterr().out
    assert repo["proposed"] == []
    assert enroll.sync([second, first], repo["root"]) == [
        "enroll acme-gate: https://github.com/x/pull/1"
    ]
    entry = yaml.safe_load((repo["root"] / "docs/bench/participants/acme-gate.yaml").read_text())
    assert entry["enrolled"]["issue"].endswith("/500")


def test_one_pending_registration_per_author(repo: dict, capsys: Any) -> None:
    issues = [_issue(500 + n, name=f"Acme Gate {n}", repository=f"acme/gate{n}") for n in range(4)]
    done = enroll.sync(issues, repo["root"])
    assert done == ["enroll acme-gate-0: https://github.com/x/pull/1"]
    assert capsys.readouterr().out.count("already has a registration pending") == 3


def test_a_run_proposes_a_bounded_number_of_entries(repo: dict, capsys: Any) -> None:
    issues = [_issue(600 + n, author=f"org{n}", name=f"Gate {n}", repository=f"org{n}/gate")
              for n in range(enroll.MAX_PROPOSALS + 3)]  # fmt: skip
    assert len(enroll.sync(issues, repo["root"])) == enroll.MAX_PROPOSALS
    assert "the rest wait" in capsys.readouterr().out


def test_a_proposal_already_open_as_it_is_is_not_pushed_again(repo: dict) -> None:
    """Each edit of an issue would push the branch again and start every check anew."""
    assert enroll.sync([_issue()], repo["root"])
    path = repo["root"] / "docs/bench/participants/acme-gate.yaml"
    repo["open"]["acme-gate"] = path.read_text(encoding="utf-8")
    path.unlink()
    assert enroll.sync([_issue()], repo["root"]) == []
    assert len(repo["proposed"]) == 1
    repo["open"]["acme-gate"] = "an older text"
    assert enroll.sync([_issue()], repo["root"]), "a changed registration is proposed again"


def test_retry_notifies_when_the_proposal_already_exists(
    repo: dict, monkeypatch: pytest.MonkeyPatch
) -> None:
    issue = _issue()
    pull = f"https://github.com/{enroll.github_api.REPOSITORY}/pull/1"
    delivered: list[tuple[int, str]] = []

    def gh_get(path: str) -> object:
        if "/pulls?" in path:
            assert path.endswith("&base=main")
            return [{"number": 1}] if repo["open"] else []
        assert path.endswith("/acme-gate.yaml?ref=enroll/acme-gate")
        data = repo["open"]["acme-gate"].encode()
        return {"content": base64.b64encode(data).decode()}

    monkeypatch.setattr(enroll.github_api, "get", gh_get)
    monkeypatch.setattr(enroll, "_existing_proposal", _existing_proposal)

    def tell(number: int, entry: dict, url: str) -> None:
        if len(repo["proposed"]) == 1 and not repo["open"]:
            raise ConnectionError("temporary comment failure")
        delivered.append((number, url))

    monkeypatch.setattr(enroll, "_tell", tell)
    monkeypatch.setattr(enroll, "_told", lambda number: bool(delivered))
    with pytest.raises(ConnectionError, match="temporary comment failure"):
        enroll.sync([issue], repo["root"])
    path = repo["root"] / "docs/bench/participants/acme-gate.yaml"
    repo["open"]["acme-gate"] = path.read_text(encoding="utf-8")
    path.unlink()

    assert enroll.sync([issue], repo["root"], dry_run=True) == []
    assert delivered == []
    assert enroll.sync([issue], repo["root"]) == []
    assert delivered == [(500, pull)]
    assert enroll.sync([issue], repo["root"]) == []
    assert delivered == [(500, pull)]
    assert repo["proposed"] == [("enroll/acme-gate", "Enroll Acme Gate, from its registration")]
    assert not path.exists()
