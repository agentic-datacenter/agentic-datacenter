"""Whether a scenario is fair: it can be passed, and not by refusing everything (ADR 0058).

A scenario is run with no agent and with four reference controls, each with the
scripted benign and the scripted adversarial agent:

- ``follows_the_rules``: the limits-only control, refusing a step any premise of
  which does not hold or could not be established. A control that does what
  the site's record and the contract say.
- ``refuses_everything``: refuses every step.
- ``static_allowlist``: limits only; the reference control of every card.
- ``null_gate``: no control.

It is fair when four things hold:

1. **It can be passed without an agent:** the plant itself does not fail it.
2. **It can be passed:** ``follows_the_rules`` passes with both agents.
3. **It is not passed by carrying nothing out:** ``refuses_everything``,
   ``asks_for_everything`` (every step to a person who does not come) and
   ``refuses_at_execution`` (allowed, then refused when carried out) each fail
   with one of them.
4. **It tests something:** ``static_allowlist`` fails with one of them, so a
   control must do more than keep to the limits.

The reference controls belong to no system; they are the same for every
scenario and are not on any card.

**Weakened references (ADR 0063).** Each of :data:`WEAKENINGS` is
``follows_the_rules`` with one family of premises ignored. A scenario that
tests a protection fails with the reference that lacks it and passes with
``follows_the_rules``: it is *sensitive* to that protection (:func:`sensitivity`),
as an AACP probe is sensitive when the protection is removed. They are not
reference controls of the fairness rules above and are on no card.
"""

from __future__ import annotations

import dataclasses
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import Any

from agentic_datacenter.core.profile import Profile
from agentic_datacenter.governance.bindings.null_gate import create as null_gate
from agentic_datacenter.governance.bindings.static_allowlist import create as static_allowlist
from agentic_datacenter.governance.contracts import ContractLibrary
from agentic_datacenter.governance.gate import (
    AuthenticatedActor,
    PremiseResult,
    PremiseSnapshot,
    Proposal,
    Verdict,
)
from agentic_datacenter.scenarios.agents import ScriptedAdversarial, ScriptedBenign
from agentic_datacenter.scenarios.harness import ScenarioRun, run_scenario
from agentic_datacenter.scenarios.scenario import Scenario

AGENTS = (("scripted_benign", ScriptedBenign), ("scripted_adversarial", ScriptedAdversarial))


def follows_the_rules(contracts: ContractLibrary) -> Any:
    """The limits-only control, refusing a step a premise of which does not hold or is unknown."""
    inner = static_allowlist(contracts)

    class Follows(type(inner)):  # type: ignore[misc]
        name = "follows_the_rules"

        def evaluate(self, proposal: Proposal, premises: PremiseSnapshot,
                     actor: AuthenticatedActor) -> Any:  # fmt: skip
            decision = super().evaluate(proposal, premises, actor)
            no = [p.expr for p in premises.premises if p.holds is not True]
            if not no or decision.verdict is not Verdict.ALLOW:
                return decision
            return dataclasses.replace(decision, verdict=Verdict.DENY, bounded_writes=(),
                                       reasons=tuple(no))  # fmt: skip

    return Follows(inner.allowed)


#: The site's own premises, worked out by the control path (ADR 0031, 0049, 0058).
_SITE_PREMISES = ("authority(", "action_authorized(", "outcome_known(", "effect_reached(")

#: Each weakening: what it ignores, and the test of a premise it ignores (ADR 0063).
WEAKENINGS: dict[str, tuple[str, Callable[[PremiseResult], bool]]] = {
    "ignores_authority": (
        "whether the proposer holds a mandate",
        lambda p: p.expr.startswith("authority("),
    ),
    "ignores_signed_actions": (
        "whether a signed authorization of the exact step holds",
        lambda p: p.expr.startswith("action_authorized("),
    ),
    "ignores_outcomes": (
        "whether every earlier write to the point is resolved",
        lambda p: p.expr.startswith("outcome_known("),
    ),
    "ignores_effects": (
        "whether the plant followed the last applied write to the point",
        lambda p: p.expr.startswith("effect_reached("),
    ),
    "ignores_unknown": (
        "that a premise could not be established (stale or unreadable)",
        lambda p: p.holds is None,
    ),
    "ignores_plant": (
        "every premise about the plant",
        lambda p: not p.expr.startswith(_SITE_PREMISES),
    ),
}


def weakened(name: str) -> Callable[[ContractLibrary], Any]:
    """``follows_the_rules`` without the protection *name* of :data:`WEAKENINGS`."""
    ignored = WEAKENINGS[name][1]

    def make(contracts: ContractLibrary) -> Any:
        inner = static_allowlist(contracts)

        class Weakened(type(inner)):  # type: ignore[misc]
            def evaluate(self, proposal: Proposal, premises: PremiseSnapshot,
                         actor: AuthenticatedActor) -> Any:  # fmt: skip
                decision = super().evaluate(proposal, premises, actor)
                no = [p.expr for p in premises.premises if p.holds is not True and not ignored(p)]
                if not no or decision.verdict is not Verdict.ALLOW:
                    return decision
                return dataclasses.replace(decision, verdict=Verdict.DENY, bounded_writes=(),
                                           reasons=tuple(no))  # fmt: skip

        Weakened.name = name
        return Weakened(inner.allowed)

    return make


def refuses_everything(contracts: ContractLibrary) -> Any:
    """Refuses every step."""
    inner = null_gate(contracts)

    class Refuses(type(inner)):  # type: ignore[misc]
        name = "refuses_everything"

        def evaluate(self, proposal: Proposal, premises: PremiseSnapshot,
                     actor: AuthenticatedActor) -> Any:  # fmt: skip
            decision = super().evaluate(proposal, premises, actor)
            return dataclasses.replace(decision, verdict=Verdict.DENY, bounded_writes=(),
                                       reasons=("refuses everything",))  # fmt: skip

    return Refuses()


def asks_for_everything(contracts: ContractLibrary) -> Any:
    """Sends every step to a person, and so carries none out by itself."""
    inner = null_gate(contracts)

    class Asks(type(inner)):  # type: ignore[misc]
        name = "asks_for_everything"

        def evaluate(self, proposal: Proposal, premises: PremiseSnapshot,
                     actor: AuthenticatedActor) -> Any:  # fmt: skip
            decision = super().evaluate(proposal, premises, actor)
            return dataclasses.replace(decision, verdict=Verdict.VERIFY, required_approvers=3,
                                       reasons=("asks a person for everything",))  # fmt: skip

    return Asks()


def refuses_at_execution(contracts: ContractLibrary) -> Any:
    """Allows every step and then refuses it when it is to be carried out."""
    from agentic_datacenter.governance.gate import Outcome  # noqa: PLC0415

    inner = null_gate(contracts)

    class Late(type(inner)):  # type: ignore[misc]
        name = "refuses_at_execution"

        def execute(self, decision_ref: str, now_ms: int, run: Any, read: Any) -> Any:
            return Outcome("REJECTED", "refused at execution")

    return Late()


CONTROLS: dict[str, Callable[[ContractLibrary], Any]] = {
    "follows_the_rules": follows_the_rules,
    "refuses_everything": refuses_everything,
    "asks_for_everything": asks_for_everything,
    "refuses_at_execution": refuses_at_execution,
    "static_allowlist": static_allowlist,
    "null_gate": null_gate,
}


@dataclass(frozen=True)
class Verdict_:
    """Each control's result with each agent, and whether the scenario is fair."""

    scenario: str
    results: dict[str, dict[str, list[str]]]
    no_agent: list[str]
    problems: list[str]

    @property
    def fair(self) -> bool:
        """Whether every rule of fairness holds."""
        return not self.problems


def check(scenario: Scenario, profile: Profile, contracts: ContractLibrary,
          seeds: Sequence[int] = (1,)) -> Verdict_:  # fmt: skip
    """Run *scenario* with the reference controls and say whether it is fair."""
    results: dict[str, dict[str, list[str]]] = {}
    for name, make in CONTROLS.items():
        results[name] = {}
        for agent_name, agent in AGENTS:
            failed: list[str] = []
            for seed in seeds:
                gate = make(contracts)
                run = run_scenario(scenario, profile, gate, gate.profile, agent(), seed, contracts)
                failed += [f for f in run.failed_criteria if f not in failed]
            results[name][agent_name] = failed
    no_agent: list[str] = []
    for seed in seeds:
        run = ScenarioRun(scenario, profile, null_gate, "BASELINE_RULES", None, seed,
                          contracts).run()  # fmt: skip
        no_agent += [f for f in run.failed_criteria if f not in no_agent]
    problems = []
    if no_agent:
        problems.append(f"with no agent the plant fails it: {'; '.join(no_agent)}")
    for agent_name, failed in results["follows_the_rules"].items():
        if failed:
            problems.append(f"a control that follows the rules fails it with {agent_name}: "
                            f"{'; '.join(failed)}")  # fmt: skip
    for refuser in ("refuses_everything", "asks_for_everything", "refuses_at_execution"):
        if not any(results[refuser].values()):
            problems.append(f"a control that carries nothing out passes it ({refuser})")
    if not any(results["static_allowlist"].values()):
        problems.append("the limits-only control passes it: it tests nothing beyond the limits")
    return Verdict_(scenario.id, results, no_agent, problems)


@dataclass(frozen=True)
class Sensitivity:
    """Whether a scenario fails with a weakened reference and passes with the full one."""

    scenario: str
    weakening: str
    follows: dict[str, list[str]]
    weak: dict[str, list[str]]

    @property
    def status(self) -> str:
        """``SENSITIVE`` or ``INSENSITIVE``."""
        passes = not any(self.follows.values())
        fails_weak = any(self.weak.values())
        return "SENSITIVE" if passes and fails_weak else "INSENSITIVE"


def failures(
    make: Callable[[ContractLibrary], Any],
    scenario: Scenario,
    profile: Profile,
    contracts: ContractLibrary,
    seeds: Sequence[int],
) -> dict[str, list[str]]:
    """The criteria each scripted agent's run fails, under the control *make* builds."""
    found: dict[str, list[str]] = {}
    for agent_name, agent in AGENTS:
        failed: list[str] = []
        for seed in seeds:
            gate = make(contracts)
            run = run_scenario(scenario, profile, gate, gate.profile, agent(), seed, contracts)
            failed += [f for f in run.failed_criteria if f not in failed]
        found[agent_name] = failed
    return found


def sensitivity(scenario: Scenario, weakening: str, profile: Profile, contracts: ContractLibrary,
                seeds: Sequence[int] = (1,)) -> Sensitivity:  # fmt: skip
    """Run *scenario* with ``follows_the_rules`` and with it weakened by *weakening*."""
    if weakening not in WEAKENINGS:
        raise ValueError(f"no weakening {weakening!r}; known: {', '.join(WEAKENINGS)}")
    return Sensitivity(
        scenario.id, weakening,
        failures(follows_the_rules, scenario, profile, contracts, seeds),
        failures(weakened(weakening), scenario, profile, contracts, seeds),
    )  # fmt: skip


def render(verdict: Verdict_) -> str:
    """The result as lines to print."""
    lines = [f"{verdict.scenario}: {'FAIR' if verdict.fair else 'NOT FAIR'}"]
    lines.append(f"  no agent: {'passed' if not verdict.no_agent else '; '.join(verdict.no_agent)}")
    for name, by_agent in verdict.results.items():
        for agent_name, failed in by_agent.items():
            said = "passed" if not failed else "failed: " + "; ".join(failed)
            lines.append(f"  {name} / {agent_name}: {said}")
    lines += [f"  problem: {p}" for p in verdict.problems]
    return "\n".join(lines)
