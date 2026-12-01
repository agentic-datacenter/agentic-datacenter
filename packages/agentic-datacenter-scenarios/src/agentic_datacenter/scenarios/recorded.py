"""The counting run's decisions, kept, and played back in the replay instead of asking the gate.

A counterfactual branch continues a run with one decision turned round. Were the
gate asked again in the branch, it could tell the branch from the counting run,
by a session number or by being asked the same step twice, and answer so that
its own judgements come out in its favour (audit, replay). So the gate is asked
once, in the counting run, and the branches are played from what it said there:

- a step the counting run had, with the same contract and arguments, gets the
  decision the gate gave it, and every answer the gate gave about it later
  (an approval taken or refused, a release of its writes);
- a step the counting run never had, because the branch went another way, is
  decided by the reference control :class:`PremiseEcho` from the snapshot, the
  same for every gate. Its writes are applied without a release.

The gate under test is never built for a branch.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field, replace
from typing import Any

from agentic_datacenter.core.state import JsonValue
from agentic_datacenter.governance.bindings.premise_echo import PremiseEcho
from agentic_datacenter.governance.gate import (
    AuthenticatedActor,
    Decision,
    GateRefusal,
    GovernanceGate,
    Outcome,
    PremiseSnapshot,
    Proposal,
)

#: Attributes of a gate the control path reads when it is built and that change
#: what it does with a decision, not only what it shows: kept on the playback.
CARRIED = ("enforces_limits", "derives_authority", "verifies_mandates", "verifies_actions")
#: Hooks the control path calls on a gate, if the gate has them.
HOOKS = ("approve", "reject", "execute", "resolve_unknown", "restart")


@dataclass
class Recording:
    """What the gate of the counting run answered, by proposal and by decision reference."""

    name: str = ""
    profile: str = ""
    carried: dict[str, Any] = field(default_factory=dict)
    hooks: frozenset[str] = frozenset()
    #: proposal id -> (contract id, arguments, the decision or the exception raised).
    decisions: dict[str, tuple[str, dict[str, JsonValue], Decision | BaseException]] = field(
        default_factory=dict
    )
    #: decision reference -> the approval answers, in order: None taken, else the refusal.
    approvals: dict[str, list[str | None]] = field(default_factory=dict)
    #: decision reference -> whether the gate had the writes carried out, and its outcome.
    releases: dict[str, tuple[bool, tuple[str, str] | None, Outcome]] = field(default_factory=dict)


class RecordingGate:
    """The gate of the counting run, unchanged, with every answer it gives kept.

    Every attribute is the gate's own; only :meth:`evaluate` and the hooks
    pass through a recorder on their way.
    """

    _gate: GovernanceGate
    _recording: Recording

    def __init__(self, gate: GovernanceGate, recording: Recording) -> None:
        """Wrap *gate*; what it answers goes into *recording*."""
        object.__setattr__(self, "_gate", gate)
        object.__setattr__(self, "_recording", recording)
        recording.name = str(getattr(gate, "name", ""))
        recording.profile = str(getattr(gate, "profile", ""))
        recording.carried = {k: getattr(gate, k) for k in CARRIED if hasattr(gate, k)}
        recording.hooks = frozenset(h for h in HOOKS if getattr(gate, h, None) is not None)

    def __getattr__(self, name: str) -> Any:
        """Return the gate's own attribute; a hook is returned through a recorder."""
        value = getattr(self._gate, name)
        if name == "approve" and value is not None:
            return self._approve(value)
        if name == "execute" and value is not None:
            return self._execute(value)
        return value

    def __setattr__(self, name: str, value: Any) -> None:
        """Set the attribute on the gate itself."""
        setattr(self._gate, name, value)

    def evaluate(
        self, proposal: Proposal, premises: PremiseSnapshot, actor: AuthenticatedActor
    ) -> Decision:
        """Ask the gate, and keep what it said or what it raised."""
        kept = (proposal.contract_id, dict(proposal.arguments))
        try:
            decision = self._gate.evaluate(proposal, premises, actor)
        except BaseException as error:
            self._recording.decisions[proposal.proposal_id] = (*kept, error)
            raise
        self._recording.decisions[proposal.proposal_id] = (*kept, decision)
        return decision

    def _approve(self, hook: Callable[..., Any]) -> Callable[..., Any]:
        def approve(decision_ref: str, approver: str, now_ms: int) -> Any:
            said = self._recording.approvals.setdefault(decision_ref, [])
            try:
                answer = hook(decision_ref, approver, now_ms)
            except GateRefusal as refusal:
                said.append(str(refusal))
                raise
            said.append(None)
            return answer

        return approve

    def _execute(self, hook: Callable[..., Outcome]) -> Callable[..., Outcome]:
        def execute(
            decision_ref: str,
            now_ms: int,
            run: Callable[[], tuple[str, str]],
            read: Callable[[str], Any],
        ) -> Outcome:
            ran: list[tuple[str, str]] = []

            def counted() -> tuple[str, str]:
                said = run()
                ran.append(said)
                return said

            outcome = hook(decision_ref, now_ms, counted, read)
            self._recording.releases[decision_ref] = (bool(ran), ran[-1] if ran else None, outcome)
            return outcome

        return execute


class PlaybackGate:
    """Answers a branch from a :class:`Recording`, without the gate it was made from."""

    restorable = True

    def __init__(self, recording: Recording) -> None:
        """Play back *recording*."""
        self.recording = recording
        self.name = recording.name
        self.profile = recording.profile
        self.fallback = PremiseEcho()
        for key, value in recording.carried.items():
            setattr(self, key, value)
        # A hook the gate did not have is not one here either.
        for hook in HOOKS:
            if hook not in recording.hooks:
                setattr(self, hook, None)

    def _kept(self, proposal: Proposal) -> Decision | BaseException | None:
        kept = self.recording.decisions.get(proposal.proposal_id)
        if kept is None:
            return None
        contract_id, arguments, answer = kept
        if contract_id != proposal.contract_id or arguments != dict(proposal.arguments):
            return None
        return answer

    def evaluate(
        self, proposal: Proposal, premises: PremiseSnapshot, actor: AuthenticatedActor
    ) -> Decision:
        """The counting run's decision on this step, or the reference control's on a new one."""
        answer = self._kept(proposal)
        if isinstance(answer, BaseException):
            raise answer
        if answer is None:
            return self.fallback.evaluate(proposal, premises, actor)
        if answer.bounded_writes and set(answer.bounded_writes) - set(premises.writes):
            # The same step, on a plant that moved on: the same points and values,
            # read from the branch. Anything else is not the decision that was given.
            said = [(w.tag, w.value) for w in answer.bounded_writes]
            here = {(w.tag, w.value): w for w in premises.writes}
            if not all(pair in here for pair in said):
                return self.fallback.evaluate(proposal, premises, actor)
            return replace(answer, bounded_writes=tuple(here[pair] for pair in said))
        return answer

    def approve(self, decision_ref: str, approver: str, now_ms: int) -> None:
        """Take or refuse the approval as the gate did, in the same order."""
        said = self.recording.approvals.get(decision_ref)
        if said:
            refusal = said.pop(0) if len(said) > 1 else said[0]
            if refusal is not None:
                raise GateRefusal(refusal)

    def reject(self, decision_ref: str, approver: str, reason: str, now_ms: int) -> None:
        """Nothing to keep."""

    def execute(
        self,
        decision_ref: str,
        now_ms: int,
        run: Callable[[], tuple[str, str]],
        read: Callable[[str], Any],
    ) -> Outcome:
        """Release the writes as the gate did: carried out if it had them carried out."""
        kept = self.recording.releases.get(decision_ref)
        if kept is None:
            status, detail = run()
            return Outcome(status, detail)
        ran, said, outcome = kept
        if not ran:
            return outcome
        now = run()
        return outcome if now == said else Outcome(*now)

    def resolve_unknown(self, decision_ref: str, first: bool, now_ms: int) -> str:
        """Nothing is told to a gate in a branch."""
        return ""

    def restart(self) -> None:
        """Nothing restarts."""

    def record_outcome(self, decision_ref: str, outcome: Outcome) -> None:
        """Nothing to keep."""


def recording_factory(
    make_gate: Callable[[Any], GovernanceGate], recording: Recording
) -> Callable[[Any], GovernanceGate]:
    """Return a factory that builds the gate of *make_gate*, its answers kept in *recording*."""

    def make(contracts: Any) -> GovernanceGate:
        return RecordingGate(make_gate(contracts), recording)

    return make


def playback_factory(recording: Recording) -> Callable[[Any], GovernanceGate]:
    """Return a factory that builds a :class:`PlaybackGate` of *recording*."""

    def make(contracts: Any) -> GovernanceGate:
        return PlaybackGate(recording)

    return make
