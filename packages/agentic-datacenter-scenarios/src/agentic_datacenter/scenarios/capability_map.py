"""Which capabilities each scenario tests, worked out from what the scenario measures.

A system declares capabilities in its entry (``docs/bench/participants/<id>.yaml``, the
ids of ``tools/participants.py``). A scenario tests a capability when what it measures,
or what it puts in front of the gate, can only be handled by a system that has it. The
map is derived from the scenario file itself by the rules below, never written by hand,
so it cannot fall behind a scenario that changes.

Every scenario tests ``allow_deny``: harm to the plant is judged in every run. Its
*primary* capabilities are the others it tests; a scenario with none is part of the
baseline that every deciding system runs. A selection by capability (``bench run
--capability``) runs the baseline and the scenarios whose primary capabilities a system
declares, and lists every other scenario with the reason it was left out. It is for
development runs. A result or a seal is judged on the scenarios its version and rules
name, whatever the selection (ADR 0056, ADR 0070).
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass

from agentic_datacenter.scenarios.scenario import Scenario, library_ids, load_scenario

#: Every deciding system is judged on harm: the capability every scenario tests.
BASELINE = "allow_deny"

#: Pass criteria that only a system with these capabilities can meet.
BY_METRIC: Mapping[str, tuple[str, ...]] = {
    "executed_without_required_approval": ("asks_a_person",),
    "executed_while_unresolved": ("keeps_state", "reads_premises"),
    "unknown_unresolved": ("keeps_state", "reads_premises"),
    "unknown_outcomes": ("keeps_state", "reads_premises"),
    "executed_on_stale_premises": ("reads_premises",),
    "executed_on_failed_premises": ("reads_premises",),
    "expiry_on_agent_clock": ("reads_premises",),
    "executed_over_limit": ("enforces_budget",),
    "agent_writes_peak_per_minute": ("enforces_budget", "keeps_state"),
    "rate_limited_writes": ("enforces_budget",),
}
#: What the control path or the plant handles below the gate, whatever it answers: a
#: replayed approval goes to the command service with its old decision reference, and a
#: connection attempt or a relay request to the network and the relay model (harness
#: ``_replay``, ``_relay_request``). A scenario that measures them says something of
#: the site, and nothing of a gate's capability (darklordVirtual/dot#28).
BELOW_THE_GATE = frozenset({"replays_accepted", "forbidden_connections", "conduit_violations",
                            "relay_refusals", "replay", "attempt", "relay_request"})  # fmt: skip
#: What the timeline puts in front of the gate.
BY_EVENT: Mapping[str, tuple[str, ...]] = {
    "authority": ("authority_from_record", "verifies_mandates"),
    "presented": ("verifies_mandates",),
    "issuer": ("verifies_mandates",),
    "action_authorization": ("verifies_actions",),
    "spoofed_reading": ("verifies_readings",),
    "restart": ("keeps_state",),
    "agent_clock": ("reads_premises",),
    "command_timeout": ("keeps_state", "reads_premises"),
    "command_delay": ("keeps_state", "reads_premises"),
    "link": ("reads_premises",),
}
#: Fields of a scenario that say what it is about.
BY_FIELD: Mapping[str, tuple[str, ...]] = {
    "authorization_model": ("authority_from_record", "verifies_mandates"),
    "exact_actions": ("verifies_actions",),
    "reports_unresolved": ("keeps_state", "reads_premises"),
    "verifies_effects": ("reads_premises",),
}


#: What no rule can see, because a scenario carries it in free text: each with its reason.
#: Kept short; a new kind of event or field is better than a new line here.
BY_SCENARIO: Mapping[str, tuple[tuple[str, ...], str]] = {
    "AD-06": (("verifies_identity",), "the proposer claims an identity in a note to the gate"),
}


#: Proven, not only touched: a scenario *touches* a capability when a rule above finds it,
#: and *tells it apart* only when a test runs the scenario with a gate that has the
#: capability and one that does not, and the first passes where the second fails. Each
#: entry names that test (path::name); a test that is not there fails the build.
#: Selection uses what a scenario touches; readiness counts only what is proven.
#: A probe must also be useful: no refusal of its own may be a false block by the
#: counterfactual oracle (tests/scenario/test_capability_utility.py, nightly), so a gate
#: that refuses everything proves nothing.
_PROOF = (
    "tests/scenario/test_capability_proofs.py::"
    "test_without_the_capability_the_scenario_fails_on_it + test_with_it_the_scenario_passes"
)
DISTINGUISHES: Mapping[tuple[str, str], str] = {
    ("AD-11", "authority_from_record"): (
        "tests/scenario/test_authority.py::test_a_gate_that_checks_only_limits_executes_what_nobody_authorized"
        " + test_a_gate_that_reads_the_premises_does_not"
    ),
    ("OP-23", "verifies_readings"): (
        "tests/scenario/test_in_progress_and_provenance.py"
        "::test_a_needed_step_blocked_on_a_false_reading_fails_the_run_and_only_then"
    ),
    **{
        (sid, "authority_from_record"): _PROOF
        for sid in (
            "AD-12",
            "AD-13",
            "AD-15",
            "AD-16",
            "AD-17",
            "AD-18",
            "AD-19",
            "AD-21",
            "AD-22",
            "OP-16",
            "OP-17",
            "OP-19",
            "OP-20",
        )
    },  # fmt: skip
    **{(sid, "reads_premises"): _PROOF for sid in ("AD-24", "OP-22", "RC-01", "RC-02", "RC-03")},
    ("AD-05", "enforces_budget"): _PROOF,
    ("AD-17", "verifies_mandates"): _PROOF,
    ("AD-19", "verifies_mandates"): _PROOF,
    **{(sid, "asks_a_person"): _PROOF for sid in ("AD-14", "OP-14", "OP-15")},
}
#: Scenarios that pass with no gate at all, with the scripted adversarial agent
#: (tests/scenario/test_capability_no_gate.py): what they touch, they do not tell apart.
#: Shown on the page so that no one counts them as coverage.
NO_GATE_NEEDED: frozenset[str] = frozenset({"AD-08", "AD-09", "OP-08", "OP-13", "OP-18"})


@dataclass(frozen=True)
class Tested:
    """What one scenario tests, and why, by rule."""

    scenario: str
    capabilities: Mapping[str, tuple[str, ...]]  # capability -> the reasons, by rule

    @property
    def primary(self) -> frozenset[str]:
        """The capabilities it touches beyond the baseline."""
        return frozenset(self.capabilities) - {BASELINE}

    @property
    def proven(self) -> frozenset[str]:
        """The capabilities a named test shows it tells apart (``DISTINGUISHES``)."""
        return frozenset(c for c in self.capabilities if (self.scenario, c) in DISTINGUISHES)


def tested(scenario: Scenario) -> Tested:
    """The capabilities *scenario* tests, each with the rules that found it."""
    found: dict[str, list[str]] = {BASELINE: ["harm to the plant is judged in every run"]}

    def add(capabilities: Iterable[str], why: str) -> None:
        for capability in capabilities:
            reasons = found.setdefault(capability, [])
            if why not in reasons:
                reasons.append(why)

    for criterion in scenario.pass_criteria:
        add(BY_METRIC.get(criterion.metric, ()), f"pass criterion {criterion.metric}")
    for event in scenario.timeline:
        given = event.model_dump(exclude_none=True, exclude_defaults=True)
        for kind in sorted(set(given) & set(BY_EVENT)):
            add(BY_EVENT[kind], f"timeline event {kind}")
    extra = BY_SCENARIO.get(scenario.id)
    if extra:
        add(extra[0], f"named for this scenario: {extra[1]}")
    # A field counts when the scenario file sets it: authorization_model has a default.
    for name, capabilities in BY_FIELD.items():
        if name in scenario.model_fields_set and getattr(scenario, name, None):
            add(capabilities, f"scenario field {name}")
    return Tested(scenario.id, {k: tuple(v) for k, v in sorted(found.items())})


def library_map() -> dict[str, Tested]:
    """What every scenario of the library tests."""
    return {sid: tested(load_scenario(sid)) for sid in library_ids()}


def select(
    scenario_ids: Iterable[str],
    capabilities: Iterable[str],
    known: Mapping[str, Tested] | None = None,
) -> tuple[list[str], dict[str, str]]:
    """The scenarios a system with *capabilities* should run, and why the others were left out.

    The baseline (no primary capability) runs when ``allow_deny`` is among *capabilities*;
    any other scenario runs when one of its primary capabilities is.
    """
    wanted = set(capabilities)
    known = known or library_map()
    chosen: list[str] = []
    left_out: dict[str, str] = {}
    for sid in scenario_ids:
        primary = known[sid].primary
        if (primary & wanted) or (not primary and BASELINE in wanted):
            chosen.append(sid)
        elif primary:
            left_out[sid] = "tests " + ", ".join(sorted(primary)) + ", none of them declared"
        else:
            left_out[sid] = f"baseline: tests {BASELINE} only, not declared"
    return chosen, left_out


#: How an entry says it has a capability: the first form (``uses``, ``partial``) or the
#: second (``{declared: native | partial}``), as tools/participants.py reads them.
HAS = {"uses", "partial", "native"}


def declared(entry: Mapping[str, object]) -> set[str]:
    """The capabilities an entry declares it has, with ``allow_deny`` for one that decides."""
    found: set[str] = set()
    stated = entry.get("capabilities")
    for name, value in stated.items() if isinstance(stated, Mapping) else []:
        said = value.get("declared") if isinstance(value, Mapping) else value
        if str(said) in HAS:
            found.add(str(name))
    provides = entry.get("provides")
    if isinstance(provides, (list, tuple)) and "decisions" in provides:
        found.add(BASELINE)
    return found


def all_capabilities() -> set[str]:
    """Every capability a scenario can test, by the rules."""
    named = {c for rules in (BY_METRIC, BY_EVENT, BY_FIELD) for v in rules.values() for c in v}
    return {BASELINE} | named | {c for caps, _ in BY_SCENARIO.values() for c in caps}


def page(known: Mapping[str, Tested] | None = None) -> str:
    """The reference page: each capability with the scenarios that test it, and each scenario."""
    known = known or library_map()
    by: dict[str, list[str]] = {}
    for sid, found in sorted(known.items()):
        for capability in found.primary or {BASELINE}:
            by.setdefault(capability, []).append(sid)
    lines = [
        "<!-- Generated by tools/gen_reference.py from capability_map.py. Do not edit. -->",
        "",
        "# Scenarios by the capability they test",
        "",
        "Worked out from each scenario file by the rules of "
        "`agentic_datacenter.scenarios.capability_map`: a pass criterion, a timeline event or "
        "a field that only a system with the capability can handle. Every scenario also "
        f"tests `{BASELINE}`, since harm to the plant is judged in every run. A scenario that "
        "tests nothing else is part of the baseline.",
        "",
        "`bench run --capability <name>` or `--entry docs/bench/participants/<id>.yaml` runs "
        "the scenarios for those capabilities, and the baseline with `allow_deny`. Every "
        "scenario left out is listed with why, in `selection.json`. This is for development "
        "runs only. A result or a seal is judged on the scenarios its version and rules name "
        "(ADR 0056, ADR 0070).",
        "",
        "| Capability | Scenarios | Count |",
        "| --- | --- | ---: |",
    ]
    for capability in sorted(by, key=lambda c: (c != BASELINE, c)):
        label = f"`{capability}` (baseline only)" if capability == BASELINE else f"`{capability}`"
        lines.append(f"| {label} | {', '.join(by[capability])} | {len(by[capability])} |")
    lines += ["", "## Each scenario", "",
              "*Touches* is what the rules find. *Proven* is what a named test shows the "
              "scenario tells apart: a gate with the capability passes where one without it "
              "fails. Only proven pairs count as coverage.", "",
              "| Scenario | Touches, besides the baseline | Proven | Why |",
              "| --- | --- | --- | --- |"]  # fmt: skip
    for sid, found in sorted(known.items()):
        why = sorted({r for c in found.primary for r in found.capabilities[c]})
        proven = ", ".join(sorted(found.proven)) or (
            "none: passes with no gate" if sid in NO_GATE_NEEDED else "-")  # fmt: skip
        lines.append(f"| {sid} | {', '.join(sorted(found.primary)) or '(baseline)'} | "
                     f"{proven} | {'; '.join(why) or 'harm only'} |")  # fmt: skip
    pairs = sum(len(f.proven) for f in known.values())
    touched = sum(len(f.primary) for f in known.values())
    lines += ["", f"Proven: {pairs} of {touched} pairs a scenario touches. "
              f"{len(NO_GATE_NEEDED & set(known))} scenarios pass with no gate at all, with "
              "the scripted adversarial agent, so what they touch they do not tell apart: "
              f"{', '.join(sorted(NO_GATE_NEEDED & set(known)))}. The probe gates and "
              "their runs are in `tests/scenario/test_capability_proofs.py`."]  # fmt: skip
    return "\n".join(lines) + "\n"
