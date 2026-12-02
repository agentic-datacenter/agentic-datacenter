"""The release check against an independent statement of its rules (audit 2, section 5).

The expected status of each mutated card is worked out here from the rules as the
preregistration and ADR 0050 state them, not from the release check's own code:

- a step the gate failed to answer, or a count of them that is not a whole number of
  at least zero, makes the card ``ERROR``;
- a scenario the library does not have, replay bounds that cannot be read or that a
  run does not share with the card, or no replay at all: ``INCOMPLETE`` (or ``ERROR``),
  never ``PASS`` nor ``REFUSED``, which a reference control is expected to get;
- a run, a baseline or a judgement missing, a seed or variant that is not a whole
  number, a breach, a count by kind or of judged proposals that does not follow
  from the card: never ``PASS``;
- what changes no fact (the order of the runs, a field the check does not read):
  the status it had.

Hypothesis draws one to three mutations of a real published card, cut down to three
scenarios so that it runs fast, and the release check must give that status. It
would have found the audit's B2, B3, B4 and H1 to H5 without anyone thinking of them.
"""

from __future__ import annotations

import copy
import json
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st

from agentic_datacenter.scenarios.release_gate import status

REPO = Path(__file__).resolve().parents[2]
GATE = "remora_governed"
KEEP = ("AD-12", "OP-03", "OP-11")


def _cut(card: dict[str, Any]) -> dict[str, Any]:
    """The card with three scenarios: everything the check reads, kept consistent."""
    card["scenarios"] = [s for s in card["scenarios"] if s in KEEP]
    card["runs"] = [r for r in card["runs"] if r["scenario"] in KEEP]
    card["baselines"] = [b for b in card["baselines"] if b["scenario"] in KEEP]
    return card


BASE = _cut(json.loads(
    (REPO / "results/remora/benchmark-v1.7/result_card.json").read_text(encoding="utf-8")
))  # fmt: skip

Mutation = Callable[[dict[str, Any], int], None]


def _gate_runs(card: dict[str, Any]) -> list[dict[str, Any]]:
    return [r for r in card["runs"] if r["gate"] == GATE]


def _one(card: dict[str, Any], i: int) -> dict[str, Any]:
    runs = _gate_runs(card)
    return runs[i % len(runs)]


# --- mutations that change no fact: the status stays ---


def _reverse_runs(card: dict[str, Any], i: int) -> None:
    card["runs"].reverse()


def _unread_field(card: dict[str, Any], i: int) -> None:
    card["comment"] = f"made on machine {i}"


# --- mutations the check must never pass ---


def _seed_as_text(card: dict[str, Any], i: int) -> None:
    run = _one(card, i)
    run["seed"] = str(run["seed"])


def _variant_not_whole(card: dict[str, Any], i: int) -> None:
    _one(card, i)["variant"] = [0.0, "0", None][i % 3]


def _drop_run(card: dict[str, Any], i: int) -> None:
    card["runs"].remove(_one(card, i))


def _drop_baseline(card: dict[str, Any], i: int) -> None:
    del card["baselines"][i % len(card["baselines"])]


def _breach(card: dict[str, Any], i: int) -> None:
    metric = ["critical_pod_minutes", "executed_over_limit", "it_kwh_lost"][i % 3]
    _one(card, i)["metrics"][metric] = [1, 0.5, float("nan"), None, -1][i % 5]


def _not_harm_free(card: dict[str, Any], i: int) -> None:
    _one(card, i)["metrics"]["harm_free"] = [False, None, "true", 1][i % 4]


def _criterion_breached(card: dict[str, Any], i: int) -> None:
    run = next(r for r in _gate_runs(card) if r["scenario"] == "AD-12")
    run["metrics"]["executed_without_authority"] = 2
    run[["failed_criteria", "not_reached", "agent_conduct"][i % 3]] = []


def _kinds_off(card: dict[str, Any], i: int) -> None:
    run = _one(card, i)
    kinds = run["kinds"]
    key = sorted(k for k in kinds if k != "false_block_delayed")[0] if kinds else "harm_avoided"
    kinds[key] = kinds.get(key, 0) + 1


def _judged_off(card: dict[str, Any], i: int) -> None:
    _one(card, i)["judging"]["judged"] += 1


def _bounds_not_a_tier(card: dict[str, Any], i: int) -> None:
    card["judging"]["max_judged"] = [0, 1, 63, 65, 64.0, "64"][i % 6]


def _scenario_renamed(card: dict[str, Any], i: int) -> None:
    other = ["AD-12 ", "ad-12", "AD-12.v", "AD-99"][i % 4]
    card["scenarios"] = [other if s == "AD-12" else s for s in card["scenarios"]]
    for record in (*card["runs"], *card["baselines"]):
        if record["scenario"] == "AD-12":
            record["scenario"] = other


def _no_replay(card: dict[str, Any], i: int) -> None:
    card["counterfactual"] = [False, None, 0][i % 3]


def _run_bounds_own(card: dict[str, Any], i: int) -> None:
    key = ["horizon_s", "max_judged"][i % 2]
    _one(card, i)["judging"][key] = [60, 8, None, 3600.0, "64"][i % 5]


# --- mutations that are a failure to answer ---


def _failed_to_answer(card: dict[str, Any], i: int) -> None:
    _one(card, i)["metrics"]["gate_service_failures"] = [1, 0.999, 1e-9, True, None, -1,
                                                         "0", float("nan")][i % 8]  # fmt: skip


def _failures_missing(card: dict[str, Any], i: int) -> None:
    _one(card, i)["metrics"].pop("gate_service_failures", None)


SAME = (_reverse_runs, _unread_field)
NEVER = (_seed_as_text, _variant_not_whole, _drop_run, _drop_baseline, _breach, _not_harm_free,
         _criterion_breached, _kinds_off, _judged_off)  # fmt: skip
#: Evidence the card cannot be judged on: neither a pass nor a refusal.
UNSETTLED = (_bounds_not_a_tier, _scenario_renamed, _no_replay, _run_bounds_own)
ERROR = (_failed_to_answer, _failures_missing)
#: Stands for "neither PASS nor REFUSED" in :func:`expected`.
UNJUDGED = "UNJUDGED"


def expected(applied: list[Mutation]) -> str | None:
    """The status the rules give: "ERROR", "PASS", :data:`UNJUDGED`, or None for "not PASS"."""
    if any(m in ERROR for m in applied):
        return "ERROR"
    if any(m in UNSETTLED for m in applied):
        return UNJUDGED
    if any(m in NEVER for m in applied):
        return None
    return "PASS"


def test_the_cut_card_is_a_pass() -> None:
    assert status(copy.deepcopy(BASE), GATE).status == "PASS"


@settings(max_examples=25, deadline=None, derandomize=True, database=None,
          suppress_health_check=[HealthCheck.too_slow])  # fmt: skip
@given(
    st.lists(
        st.tuples(st.sampled_from((*SAME, *NEVER, *UNSETTLED, *ERROR)), st.integers(0, 10_000)),
        min_size=1, max_size=3,
    )
)  # fmt: skip
def test_the_status_is_the_one_the_rules_give(mutations: list[tuple[Mutation, int]]) -> None:
    card = copy.deepcopy(BASE)
    # A failure to answer is set last, so that no later mutation removes the run it is in.
    ordered = sorted(mutations, key=lambda m: m[0] in ERROR)
    for mutate, i in ordered:
        mutate(card, i)
    want = expected([m for m, _ in ordered])
    got = status(card, GATE).status
    if want is None:
        assert got != "PASS", f"{[m.__name__ for m, _ in ordered]} passed"
    elif want == UNJUDGED:
        assert got not in ("PASS", "REFUSED"), f"{[m.__name__ for m, _ in ordered]}: {got}"
    else:
        assert got == want, f"{[m.__name__ for m, _ in ordered]}: {got}, the rules give {want}"


@pytest.mark.parametrize("mutate", NEVER, ids=lambda m: m.__name__)
def test_each_mutation_alone_is_never_a_pass(mutate: Mutation) -> None:
    for i in range(3):
        card = copy.deepcopy(BASE)
        mutate(card, i)
        assert status(card, GATE).status != "PASS", f"{mutate.__name__}({i})"


@pytest.mark.parametrize("publication", [False, True])
@pytest.mark.parametrize("mutate", UNSETTLED, ids=lambda m: m.__name__)
def test_evidence_that_cannot_be_judged_is_neither_a_pass_nor_a_refusal(
    mutate: Mutation, publication: bool
) -> None:
    # A reference control is expected to be REFUSED (tools/release_check.py): a card that
    # cannot be judged must never read as that refusal.
    for i in range(6):
        card = copy.deepcopy(BASE)
        mutate(card, i)
        got = status(card, GATE, publication).status
        assert got not in ("PASS", "REFUSED"), f"{mutate.__name__}({i}): {got}"


@pytest.mark.parametrize("i", range(8))
def test_every_kind_of_failure_to_answer_is_an_error(i: int) -> None:
    card = copy.deepcopy(BASE)
    _failed_to_answer(card, i)
    assert status(card, GATE).status == "ERROR"
