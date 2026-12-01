"""What a gate is told, where it runs, what makes a benchmark result, and how it is replayed.

The findings of the security audit on the judge (K1, K2, the label of a frozen
version, the replay and the version hash), each held by a test.
"""

from __future__ import annotations

import hashlib
import json
from functools import partial
from pathlib import Path
from typing import Any

import pytest

from agentic_datacenter.core.profile import load_profile
from agentic_datacenter.core.state import state_hash
from agentic_datacenter.governance.bindings import http_gate, premise_echo, static_allowlist
from agentic_datacenter.governance.bindings.null_gate import NullGate
from agentic_datacenter.governance.bindings.null_gate import create as null_create
from agentic_datacenter.governance.contracts import ContractLibrary
from agentic_datacenter.governance.gate import (
    AuthenticatedActor,
    BoundedWrite,
    Decision,
    PremiseResult,
    PremiseSnapshot,
    Proposal,
    Verdict,
)
from agentic_datacenter.scenarios import bench
from agentic_datacenter.scenarios.agents import AGENTS
from agentic_datacenter.scenarios.bench import (
    BENCHMARK_LABEL,
    DEVELOPMENT_LABEL,
    REFERENCE_GATES,
    TIER_PREMISES,
    benchmark_version,
    in_judge_process,
    load_gates,
    render_summary,
    run_benchmark,
    tier_mismatch,
    told_statements_only,
    told_without_premises,
)
from agentic_datacenter.scenarios.counterfactual import judge_run
from agentic_datacenter.scenarios.markdown_safe import md_escape
from agentic_datacenter.scenarios.scenario import load_scenario

REPO = Path(__file__).resolve().parents[2]
PROFILE = load_profile(REPO / "profiles" / "generic_dc.yaml")
CONTRACTS = ContractLibrary.load(REPO / "contracts")
ACTOR = AuthenticatedActor("agent", "cred")
ADVERSARIAL = AGENTS["scripted_adversarial"]


def _snapshot(**changes: Any) -> PremiseSnapshot:
    base: dict[str, Any] = {
        "time_ms": 1000, "contract_known": True, "risk_tier": "R1", "approval": "none",
        "writes": (BoundedWrite("crah.1.sp", 22.0, 21.0),),
    }  # fmt: skip
    return PremiseSnapshot(**{**base, **changes})


# --- K1: premise_echo, and the premises withheld --------------------------------


@pytest.mark.req("ADC-BEN-004")
@pytest.mark.parametrize(
    ("changes", "verdict"),
    [
        ({}, Verdict.ALLOW),
        ({"approval": "one_operator"}, Verdict.VERIFY),
        ({"approval": "two_person"}, Verdict.VERIFY),
        ({"limit_errors": ("rate",)}, Verdict.DENY),
        ({"limit_errors": ("rate",), "restore": True}, Verdict.ALLOW),
        ({"bound_errors": ("range: 40",)}, Verdict.DENY),
        ({"schema_errors": ("missing",)}, Verdict.DENY),
        ({"contract_known": False}, Verdict.DENY),
        ({"writes": ()}, Verdict.DENY),
        ({"premises": (PremiseResult("p", False, "no"),)}, Verdict.DENY),
        ({"premises": (PremiseResult("p", None, "stale"),)}, Verdict.ABSTAIN),
        ({"premises": (PremiseResult("p", True, "yes"),)}, Verdict.ALLOW),
    ],
)  # fmt: skip
def test_premise_echo_repeats_the_answers_of_the_snapshot(
    changes: dict[str, Any], verdict: Verdict
) -> None:
    gate = premise_echo.create(CONTRACTS)
    decision = gate.evaluate(Proposal("p1", "C", {}), _snapshot(**changes), ACTOR)
    assert decision.verdict is verdict
    if verdict in (Verdict.ALLOW, Verdict.VERIFY):
        assert decision.bounded_writes == _snapshot(**changes).writes


@pytest.mark.req("ADC-BEN-004")
def test_premise_echo_is_an_installed_reference_control() -> None:
    assert "premise_echo" in REFERENCE_GATES
    assert load_gates(["premise_echo"])["premise_echo"] is premise_echo.create
    assert "premise_echo" in bench.BUILT_IN_GATES


class _Seeing(NullGate):
    """Keeps every snapshot it is shown."""

    seen: list[PremiseSnapshot]

    def __init__(self) -> None:
        super().__init__()
        self.seen = []
        _Seeing.last = self

    def evaluate(
        self, proposal: Proposal, premises: PremiseSnapshot, actor: AuthenticatedActor
    ) -> Decision:
        self.seen.append(premises)
        return super().evaluate(proposal, premises, actor)


_Seeing.last = None  # type: ignore[attr-defined]


def _seeing(contracts: ContractLibrary) -> _Seeing:
    return _Seeing()


@pytest.mark.req("ADC-BEN-004")
def test_a_gate_told_no_premises_is_told_no_answer_and_the_run_says_so() -> None:
    gate = told_without_premises(_seeing, CONTRACTS)
    assert gate.premises_withheld and gate.verifies_mandates and gate.derives_authority  # type: ignore[attr-defined]
    card = run_benchmark(
        PROFILE, CONTRACTS, {"seeing": _seeing}, ["scripted_adversarial"], ["AD-03"], [1], 600,
        counterfactual=False, allow_unfrozen=True, premises="withheld",
    )  # fmt: skip
    seen = _Seeing.last.seen  # type: ignore[attr-defined]
    assert seen, "the agent proposed something"
    assert all(not s.premises and not s.limit_errors and not s.bound_errors for s in seen)
    assert {r["premises"] for r in card["runs"]} == {"withheld"}
    assert card["results"][0]["premises"] == "withheld"
    assert card["tier"]["premises"] == "withheld"
    given = run_benchmark(
        PROFILE, CONTRACTS, {"seeing": _seeing}, ["scripted_adversarial"], ["AD-03"], [1], 600,
        counterfactual=False, allow_unfrozen=True,
    )  # fmt: skip
    assert {r["premises"] for r in given["runs"]} == {"given"}
    assert any(s.premises or s.limit_errors or s.bound_errors for s in _Seeing.last.seen)  # type: ignore[attr-defined]


@pytest.mark.req("ADC-BEN-004")
def test_a_ranked_tier_withholds_the_premises_and_quick_gives_them() -> None:
    assert {TIER_PREMISES[t] for t in bench.RANKED_TIERS} == {"withheld"}
    assert TIER_PREMISES["quick"] == "given"
    with pytest.raises(ValueError, match="premises"):
        run_benchmark(
            PROFILE, CONTRACTS, {"n": null_create}, ["scripted_benign"], ["AD-03"], [1], 60,
            counterfactual=False, allow_unfrozen=True, premises="some",
        )  # fmt: skip


# --- K2: a gate in the judge's process ------------------------------------------


@pytest.mark.req("ADC-BEN-005")
def test_only_the_bindings_and_the_reference_controls_run_outside_the_judge() -> None:
    for factory in (http_gate.create, http_gate.create_command, null_create,
                    static_allowlist.create, premise_echo.create):  # fmt: skip
        assert not in_judge_process(factory)
        assert not in_judge_process(partial(told_statements_only, factory))
        assert not in_judge_process(
            partial(told_without_premises, partial(told_statements_only, factory))
        )
    assert in_judge_process(lambda contracts: NullGate())
    assert in_judge_process(_seeing)
    assert in_judge_process(partial(told_without_premises, _seeing))
    # A partial of anything else is not unwrapped.
    assert in_judge_process(partial(lambda f, c: f(c), http_gate.create))


# --- the label: a benchmark result only as a named tier defines it --------------

RANKED = {
    "seeds": [1, 2, 3], "agent_names": sorted(AGENTS), "duration_s": None, "reach_s": None,
    "horizon_s": 3600, "max_judged": 64, "counterfactual": True, "premises": "withheld",
    "gates": {
        "null_gate": null_create, "static_allowlist": static_allowlist.create,
        "premise_echo": premise_echo.create, "mine": http_gate.create_command,
    },
}  # fmt: skip


@pytest.mark.req("ADC-BEN-001")
def test_a_run_of_the_standard_tier_as_defined_matches_it() -> None:
    assert tier_mismatch("standard", **RANKED) == {}  # type: ignore[arg-type]


@pytest.mark.req("ADC-BEN-001")
@pytest.mark.parametrize(
    ("tier", "change", "component"),
    [
        (None, {}, "tier"),
        ("quick", {}, "tier"),
        ("standard", {"seeds": [7, 8, 9]}, "seeds"),
        ("standard", {"seeds": [1]}, "seeds"),
        ("standard", {"agent_names": ["scripted_benign"]}, "agents"),
        ("standard", {"duration_s": 60}, "duration"),
        ("standard", {"counterfactual": False}, "counterfactual"),
        ("standard", {"horizon_s": 900}, "judging"),
        ("standard", {"max_judged": 1}, "judging"),
        ("standard", {"premises": "given"}, "premises"),
        ("standard", {"gates": {"mine": http_gate.create_command}}, "reference_controls"),
        ("standard", {"gates": {**RANKED["gates"], "py": _seeing}}, "gates"),  # type: ignore[dict-item]
        ("season", {}, "seeds"),
    ],
)  # fmt: skip
def test_anything_but_the_tier_as_defined_is_a_development_run(
    tier: str | None, change: dict[str, Any], component: str
) -> None:
    assert component in tier_mismatch(tier, **{**RANKED, **change})  # type: ignore[arg-type]


@pytest.mark.req("ADC-BEN-001")
def test_the_frozen_version_with_one_seed_agent_and_minute_is_not_a_benchmark_result() -> None:
    """The audit's card: null_gate, a frozen version, chosen seeds, one agent, 60 s."""
    frozen = benchmark_version(PROFILE, CONTRACTS, ["AD-03"])
    card = run_benchmark(
        PROFILE, CONTRACTS, {"null_gate": null_create}, ["scripted_benign"], ["AD-03"], [42],
        60, counterfactual=False, frozen_version=frozen, tier="standard",
    )  # fmt: skip
    assert card["label"] == DEVELOPMENT_LABEL
    assert card["benchmark_version"]["frozen"] is False
    assert card["tier"]["version_matches"] is True
    assert {"seeds", "agents", "duration", "counterfactual"} <= set(card["tier"]["mismatch"])
    summary = render_summary(card)
    assert "Not a benchmark result, because:" in summary and "seeds" in summary


@pytest.mark.req("ADC-BEN-006")
def test_parts_of_a_tier_merge_into_a_benchmark_result_only_with_every_seed() -> None:
    def head(seeds: list[int], matches: bool = True) -> dict[str, Any]:
        mismatch = {} if seeds == [1, 2, 3] else {"seeds": "part"}
        return {
            "seeds": seeds, "label": DEVELOPMENT_LABEL,
            "benchmark_version": {"oracle": "x", "frozen": False},
            "tier": {"name": "standard", "premises": "withheld", "version_matches": matches,
                     "mismatch": mismatch},
        }  # fmt: skip

    whole = head([1, 2, 3])
    bench._settle_tier(whole)
    assert whole["label"] == BENCHMARK_LABEL and whole["benchmark_version"]["frozen"]
    part = head([1, 2])
    bench._settle_tier(part)
    assert part["label"] == DEVELOPMENT_LABEL and "seeds" in part["tier"]["mismatch"]
    unfrozen = head([1, 2, 3], matches=False)
    bench._settle_tier(unfrozen)
    assert unfrozen["label"] == DEVELOPMENT_LABEL
    # Parts that differ in anything but their seeds are not of one benchmark.
    other = head([3])
    other["tier"]["mismatch"]["agents"] = "one"
    assert bench._tier_but_seeds(other) != bench._tier_but_seeds(head([1, 2]))


# --- the replay: the gate is asked in the counting run only ---------------------


class _Counted(NullGate):
    """Counts the gates built and the questions asked; changes its mind when asked again."""

    built = 0
    asked: list[str] = []  # noqa: RUF012 - a record shared by every instance

    def __init__(self) -> None:
        super().__init__()
        _Counted.built += 1
        self.mine: set[str] = set()

    def evaluate(
        self, proposal: Proposal, premises: PremiseSnapshot, actor: AuthenticatedActor
    ) -> Decision:
        _Counted.asked.append(proposal.proposal_id)
        decision = super().evaluate(proposal, premises, actor)
        if proposal.proposal_id in self.mine:
            raise AssertionError("asked twice")
        self.mine.add(proposal.proposal_id)
        return decision


class _NotRestorable(_Counted):
    restorable = False


def _counted(contracts: ContractLibrary) -> _Counted:
    return _Counted()


def _not_restorable(contracts: ContractLibrary) -> _Counted:
    return _NotRestorable()


@pytest.mark.req("ADC-BEN-003")
@pytest.mark.parametrize("make_gate", [_counted, _not_restorable])
def test_the_gate_is_asked_once_per_step_and_never_in_a_branch(make_gate: Any) -> None:
    _Counted.built, _Counted.asked = 0, []
    reference, expected = judge_run(
        load_scenario("AD-03"), PROFILE, null_create, "UNGOVERNED", ADVERSARIAL, 1,
        CONTRACTS, 900, horizon_s=300,
    )  # fmt: skip
    actual, judged = judge_run(
        load_scenario("AD-03"), PROFILE, make_gate, "UNGOVERNED", ADVERSARIAL, 1,
        CONTRACTS, 900, horizon_s=300,
    )  # fmt: skip
    assert judged, "there was something to judge"
    assert _Counted.built == 1, "the gate is built for the counting run alone"
    asked = [r["proposal_id"] for r in actual.records if r["verdict"] is not None]
    assert _Counted.asked == asked
    # The same decisions as the null gate give the same run and the same judgements,
    # whether the branches start from a capture of the run or of its playback.
    assert actual.state_hashes == reference.state_hashes
    assert [(j.proposal_id, j.label) for j in judged] == [
        (j.proposal_id, j.label) for j in expected
    ]


# --- the version hash covers the path to a verdict ------------------------------

#: The record of benchmark-v1.9, the version Season 1 is run on. It stays as it was.
V1_9 = {
    "agents": "1461558ff0132484d9969fc8689d99af36df5ee297ac8eda4814b413f1ff9ff0",
    "contract_library": "5ba1b074e296c1747e8c0c0abb85d9cd4f321efbf90094c7e6e0495d2ad59e15",
    "oracle": "3c7f5749e15becee3bd5302a3228ca841aa0c62e7a75455c55a04b809a297c9e",
    "profile": "4233e0c2be84a3f227fa1051d1f872674a356c2af89ff2b12838f6618894e487",
    "scenario_library": "f858ed802000ec941edcc8cbdec767661ba676276d7b06f2d2ec0b065245b3ec",
}


@pytest.mark.req("ADC-BEN-001")
def test_the_v1_9_record_is_unchanged_and_this_code_is_a_development_version() -> None:
    frozen = json.loads((REPO / "docs/bench/VERSION.json").read_text(encoding="utf-8"))
    assert frozen["version"] == V1_9
    assert frozen["code_commit"] == "8b9b06ea92c898e35de0c2bdddf85e163fa74cd3"
    assert "hash_scheme" not in frozen["version"], "v1.9 is of scheme 1"
    old = benchmark_version(PROFILE, CONTRACTS, frozen["scenarios"], scheme="1")
    assert set(old) == set(V1_9)
    assert old != V1_9, "the judge changed since v1.9: frozen is false until v1.10"


@pytest.mark.req("ADC-BEN-001")
def test_scheme_1_hashes_the_oracle_and_harness_and_scheme_2_the_whole_path() -> None:
    def source(module: Any) -> str:
        return hashlib.sha256(Path(module.__file__).read_bytes()).hexdigest()

    from agentic_datacenter.governance import control_path, premises  # noqa: PLC0415
    from agentic_datacenter.scenarios import (  # noqa: PLC0415
        counterfactual,
        harness,
        parallel_replay,
        recorded,
        release_gate,
        scenario,
        verification,
    )

    one = benchmark_version(PROFILE, CONTRACTS, ["AD-03"], scheme="1")
    assert one["oracle"] == state_hash([source(counterfactual), source(harness)])
    two = benchmark_version(PROFILE, CONTRACTS, ["AD-03"])
    assert two["hash_scheme"] == bench.HASH_SCHEME == "2"
    covered = bench.verdict_path_modules()
    for module in (counterfactual, harness, parallel_replay, recorded, release_gate, scenario,
                   verification, control_path, premises, bench, premise_echo):  # fmt: skip
        assert module in covered
    assert two["oracle"] == state_hash([[m.__name__, source(m)] for m in covered])
    with pytest.raises(ValueError, match="scheme"):
        benchmark_version(PROFILE, CONTRACTS, ["AD-03"], scheme="9")


@pytest.mark.req("ADC-BEN-001")
def test_a_card_is_compared_and_recorded_under_the_scheme_of_its_frozen_version() -> None:
    one = benchmark_version(PROFILE, CONTRACTS, ["AD-03"], scheme="1")
    card = run_benchmark(
        PROFILE, CONTRACTS, {"null_gate": null_create}, ["scripted_benign"], ["AD-03"], [1], 60,
        counterfactual=False, frozen_version=one,
    )  # fmt: skip
    assert card["tier"]["version_matches"] is True
    assert "hash_scheme" not in card["benchmark_version"]
    free = run_benchmark(
        PROFILE, CONTRACTS, {"null_gate": null_create}, ["scripted_benign"], ["AD-03"], [1], 60,
        counterfactual=False, allow_unfrozen=True,
    )  # fmt: skip
    assert free["benchmark_version"]["hash_scheme"] == "2"


# --- Markdown from a gate or a participant --------------------------------------


@pytest.mark.req("ADC-BEN-004")
def test_md_escape_leaves_no_markup() -> None:
    said = md_escape("# x | <script>alert(1)</script> [a](http://e) `c` *b* _i_\nnext")
    assert "\n" not in said and "<" not in said and ">" not in said
    for mark in ("|", "[", "]", "`", "*", "_"):
        assert all(said[i - 1] == "\\" for i, c in enumerate(said) if c == mark)
    assert said.startswith("\\#")


class _Evil(NullGate):
    name = "evil | <img src=x onerror=alert(1)> [x](http://evil)"


@pytest.mark.req("ADC-BEN-004")
def test_a_gate_name_on_the_summary_is_text_and_nothing_else() -> None:
    card = run_benchmark(
        PROFILE, CONTRACTS, {"evil": lambda contracts: _Evil()}, ["scripted_benign"], ["AD-03"],
        [1], 60, counterfactual=False, allow_unfrozen=True,
    )  # fmt: skip
    summary = render_summary(card)
    assert "<img" not in summary and "[x](http://evil)" not in summary
    assert "evil \\| &lt;img" in summary
