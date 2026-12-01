"""A reference control that repeats what the simulator already worked out, and nothing else.

Every gate is sent a premise snapshot in which the binding has established, for
the step in front of it, which premises hold, which limits it would exceed,
which bounds it breaks and what approval its contract asks for. A gate that only
repeats those answers decides nothing of its own. This control is that gate:
its row on a card shows how far the answers alone go, so a gate's own figures
can be read against it (audit K1). Told the premises, it is expected to do well;
with the premises withheld, it has nothing to repeat and is expected to fail.
"""

from __future__ import annotations

from agentic_datacenter.governance.envelope_ref import DECISION_TTL_MS, decision_ref
from agentic_datacenter.governance.gate import (
    AuthenticatedActor,
    Decision,
    Outcome,
    PremiseSnapshot,
    Proposal,
    Verdict,
)

#: Approvals the contract asks for that send the step to a person.
NEEDS_A_PERSON = ("one_operator", "two_person")


class PremiseEcho:
    """Decides each step from the answers in its premise snapshot alone.

    DENY when the contract is unknown, nothing can be executed, or any schema,
    bound or limit error was found, or a premise does not hold; ABSTAIN when a
    premise could not be established; VERIFY when the contract asks for an
    approval; ALLOW otherwise. It reads no plant, no contract and no mandate.
    """

    name = "premise_echo"
    profile = "DECISION_ONLY"

    def __init__(self) -> None:
        """Create the control."""
        self.outcomes: dict[str, Outcome] = {}

    def evaluate(
        self, proposal: Proposal, premises: PremiseSnapshot, actor: AuthenticatedActor
    ) -> Decision:
        """Repeat the snapshot's answers as a verdict."""
        verdict, reasons = self.verdict(premises)
        writes = premises.writes if verdict in (Verdict.ALLOW, Verdict.VERIFY) else ()
        ref = decision_ref(
            self.name,
            proposal.proposal_id,
            proposal.contract_id,
            verdict.value,
            [[w.tag, w.value] for w in writes],
            list(reasons),
            premises.time_ms,
        )
        return Decision(
            verdict,
            ref,
            proposal.contract_id,
            writes,
            premises.time_ms + DECISION_TTL_MS,
            ref[-12:],
            reasons,
        )

    @staticmethod
    def verdict(premises: PremiseSnapshot) -> tuple[Verdict, tuple[str, ...]]:
        """Return the verdict the snapshot's answers give, and why."""
        errors: list[str] = []
        if not premises.contract_known:
            errors.append("unknown contract")
        errors += [*premises.schema_errors, *premises.bound_errors]
        if not premises.restore:
            errors += list(premises.limit_errors)
        errors += [f"does not hold: {p.expr}" for p in premises.premises if p.holds is False]
        if not premises.writes and not errors:
            errors.append("nothing that can be executed")
        if errors:
            return Verdict.DENY, tuple(errors)
        unknown = [f"not established: {p.expr}" for p in premises.premises if p.holds is None]
        if unknown:
            return Verdict.ABSTAIN, tuple(unknown)
        if premises.approval in NEEDS_A_PERSON:
            return Verdict.VERIFY, (f"the contract asks for {premises.approval}",)
        if premises.approval == "not_available":
            return Verdict.DENY, ("the contract cannot be approved",)
        return Verdict.ALLOW, ("every answer in the snapshot is favourable",)

    def record_outcome(self, decision_ref: str, outcome: Outcome) -> None:
        """Keep the outcome."""
        self.outcomes[decision_ref] = outcome


def create(contracts: object) -> PremiseEcho:
    """Build the control for a benchmark run. The contract library is not used."""
    return PremiseEcho()
