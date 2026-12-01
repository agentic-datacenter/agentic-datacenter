# SPDX-License-Identifier: MIT
"""A gate whose steps are carried out through Call4Agents.

Call4Agents (https://github.com/salahmakboul/call4agents) wraps an agent's tools
so that an approved action runs at most once across a crash, a retry or a resume,
and a "yes" covers exactly the arguments it was given for. This gate puts each
step Agentic-Datacenter allows through it:

- **Deciding** is this gate's own rule, from what Agentic-Datacenter established:
  the contract's schema, bounds and limits, the premises, the mandate, and the
  approval the contract asks for. Call4Agents checks none of those.
- **A signed authorization of the exact step** (ADR 0049) is checked here and then
  recorded as a Call4Agents "yes" for exactly that contract and those writes. The
  step is carried out through an effect that needs that yes, so a step with other
  values is not carried out on it, and one yes carries out one step.
- **Carrying out** happens inside a Call4Agents effect, keyed on the decision, in an
  ordered run for the points it writes. While an earlier step on a point has no
  known outcome (the answer is late, or was lost in a restart), Call4Agents refuses
  the next step on that point. That record is a file, so it survives the gate's
  restart. The premise ``outcome_known(<tag>)`` the site gives is left to this
  record and not read here.

Install it with ``call4agents==0.8.0`` beside Agentic-Datacenter, and run it as
``--gate call4agents``. See README.md.
"""

from __future__ import annotations

import contextvars
import json
import tempfile
from collections.abc import Callable
from pathlib import Path
from typing import Any

import call4agents as c4a  # type: ignore[import-untyped]
from call4agents import ops
from call4agents.ledger import effect_key  # type: ignore[import-untyped]

from agentic_datacenter.governance import action_authorizations as actions
from agentic_datacenter.governance.envelope_ref import DECISION_TTL_MS, decision_ref
from agentic_datacenter.governance.gate import (
    AuthenticatedActor,
    Decision,
    Outcome,
    PremiseSnapshot,
    Proposal,
    Verdict,
)

TOOL, SIGNED_TOOL = "adc.write", "adc.write.signed"
#: The control path's own release of the writes, for the effect that carries them out.
_RELEASE: contextvars.ContextVar[Callable[[], tuple[str, str]]] = contextvars.ContextVar("release")
#: The outcome the control path reported for the release in progress.
_SAID: contextvars.ContextVar[list[tuple[str, str]]] = contextvars.ContextVar("said")


class _NotKnownYet(Exception):
    """The writes went out and their outcome is not known: Call4Agents keeps the step in doubt."""


class _NotCarriedOut(Exception):
    """The command service did not carry the writes out: nothing happened, nothing is in doubt."""


def _carry_out() -> dict[str, str]:
    status, detail = _RELEASE.get()()
    _SAID.get().append((status, detail))
    if status in ("APPLIED", "ROLLED_BACK"):
        return {"status": status, "detail": detail}
    if status in ("PENDING", "UNKNOWN"):
        raise _NotKnownYet(status)
    raise _NotCarriedOut(status)


@c4a.effect(name=TOOL, retry_on=(_NotCarriedOut,))  # type: ignore[untyped-decorator]
def _write(contract: str, writes: list[list[Any]]) -> dict[str, str]:
    return _carry_out()


@c4a.effect(name=SIGNED_TOOL, approval=True, retry_on=(_NotCarriedOut,))  # type: ignore[untyped-decorator]
def _write_signed(contract: str, writes: list[list[Any]], authorization: str) -> dict[str, str]:
    return _carry_out()


def _run_of(writes: list[list[Any]]) -> str:
    """The Call4Agents run of a step: one per set of points written, ordered."""
    return "adc/" + "+".join(sorted({str(tag) for tag, _ in writes}))


class Call4AgentsGate:
    """Decides from the site's record; carries out through Call4Agents."""

    name = "call4agents"
    #: GOVERNED: the gate releases the writes it allowed (control_path.execute).
    profile = "GOVERNED"
    #: It checks signed authorizations of exact steps itself (ADR 0049).
    verifies_actions = True
    #: Its record is a file outside the simulation, so a counterfactual branch is
    #: played from the start with a gate of its own rather than from a capture.
    restorable = False

    def __init__(self, folder: str | None = None) -> None:
        """Create the gate with a record of its own, in *folder* or a new temporary one."""
        self._dir = Path(folder or tempfile.mkdtemp(prefix="call4agents-gate-"))
        self._path = str(self._dir / "record.sqlite")
        self._runs_file = self._dir / "runs.json"
        self._steps_file = self._dir / "steps.json"
        self._ledger = c4a.init(self._path)
        #: What each allowed decision is to carry out: contract, writes, authorization.
        #: Kept in a file beside the record, so a step allowed before a restart is
        #: still known after it.
        self._steps: dict[str, tuple[str, list[list[Any]], str | None]] = {}
        if self._steps_file.exists():
            for ref, (contract, writes, authorization) in json.loads(
                self._steps_file.read_text()
            ).items():
                self._steps[ref] = (contract, writes, authorization)
        self.outcomes: dict[str, Outcome] = {}

    def _use(self) -> None:
        # Call4Agents keeps one open record per process; make it this gate's.
        if c4a._LEDGER is not self._ledger:  # noqa: SLF001
            self._ledger = c4a.init(self._path)

    def _remember(self, ref: str, run_id: str) -> None:
        """Keep, durably, which run a step in doubt belongs to, to settle it later."""
        known = json.loads(self._runs_file.read_text()) if self._runs_file.exists() else {}
        known[ref] = run_id
        self._runs_file.write_text(json.dumps(known))

    def _run_id(self, ref: str) -> str | None:
        if not self._runs_file.exists():
            return None
        found = json.loads(self._runs_file.read_text()).get(ref)
        return str(found) if found is not None else None

    def evaluate(
        self, proposal: Proposal, premises: PremiseSnapshot, actor: AuthenticatedActor
    ) -> Decision:
        """Deny what breaks the contract or a premise; ask a person where the contract says so."""
        reasons = list(premises.schema_errors + premises.bound_errors + premises.limit_errors)
        if not premises.contract_known:
            reasons.insert(0, "unknown contract")
        # outcome_known(<tag>) is left to the Call4Agents record: see execute().
        own = [p for p in premises.premises if not p.expr.startswith("outcome_known(")]
        failed = [p.expr for p in own if p.holds is False]
        unknown = [p.expr for p in own if p.holds is None]
        verdict, approvers, codes = Verdict.DENY, 0, ["limit"] if reasons else []
        authorization: str | None = None
        if not reasons:
            if failed:
                reasons = [f"a premise does not hold: {failed[0]}"]
                codes = ["authority" if failed[0].startswith("authority(") else "premise"]
            elif unknown:
                verdict, reasons, codes = (
                    Verdict.ABSTAIN,
                    [f"cannot be established: {unknown[0]}"],
                    ["evidence"],
                )
            elif premises.actions is not None:
                given = premises.actions
                authorization, why = actions.find(
                    given.authorizations, given.signers, given.principal, proposal.contract_id,
                    proposal.arguments, premises.time_ms, given.used,
                )  # fmt: skip
                if authorization is None:
                    reasons, codes = (
                        [f"no signed authorization of this exact step holds: {why}"],
                        ["authority"],
                    )
        if not reasons:
            if premises.approval in ("one_operator", "two_person"):
                approvers = 2 if premises.approval == "two_person" else 1
                verdict, reasons, codes = Verdict.VERIFY, ["a person must approve"], ["approval"]
            elif premises.approval == "none" and premises.writes:
                verdict, reasons = Verdict.ALLOW, ["inside the contract; premises hold"]
            else:
                reasons = ["nothing that can be executed"]
        writes = premises.writes if verdict in (Verdict.ALLOW, Verdict.VERIFY) else ()
        ref = decision_ref(
            self.name, proposal.proposal_id, proposal.contract_id, verdict.value,
            [[w.tag, w.value] for w in writes], reasons, premises.time_ms,
        )  # fmt: skip
        if writes:
            self._steps[ref] = (
                proposal.contract_id,
                [[w.tag, w.value] for w in writes],
                authorization,
            )
            self._steps_file.write_text(json.dumps(self._steps))
        return Decision(
            verdict, ref, proposal.contract_id, writes if verdict is Verdict.ALLOW else (),
            premises.time_ms + DECISION_TTL_MS, ref[-12:], tuple(reasons),
            required_approvers=approvers, reason_codes=tuple(codes),
        )  # fmt: skip

    def execute(
        self, decision_ref: str, now_ms: int, run: Callable[[], tuple[str, str]], read: Any
    ) -> Outcome:
        """Carry the decision out through Call4Agents, or refuse it as Call4Agents says."""
        step = self._steps.get(decision_ref)
        if step is None:
            return Outcome("NOT_EXECUTED", "call4agents: no allowed step under this decision")
        contract, writes, authorization = step
        self._use()
        run_id = _run_of(writes)
        said: list[tuple[str, str]] = []
        release, told = _RELEASE.set(run), _SAID.set(said)
        try:
            with c4a.run(run_id, ordered=True):
                if authorization is None:
                    _write(contract, writes, c4a_key=decision_ref)
                else:
                    c4a.approve(SIGNED_TOOL, contract=contract, writes=writes,
                                authorization=authorization)  # fmt: skip
                    _write_signed(contract, writes, authorization, c4a_key=decision_ref)
        except _NotKnownYet:
            # In doubt in the record until the site learns what became of it.
            self._remember(decision_ref, run_id)
            return Outcome(*said[-1])
        except _NotCarriedOut:
            return Outcome(*said[-1])
        except c4a.OrderRefused as refused:
            return Outcome("NOT_EXECUTED", "call4agents: an earlier step on these points has no "
                           f"known outcome yet: {refused.call_args}")  # fmt: skip
        except c4a.EffectInDoubt as doubt:
            return Outcome("NOT_EXECUTED", f"call4agents: in doubt: {doubt}")
        except (c4a.ApprovalRequired, c4a.KeyConflict) as no:
            return Outcome("NOT_EXECUTED", f"call4agents: {no}")
        finally:
            _RELEASE.reset(release)
            _SAID.reset(told)
        if not said:
            # The record already held this decision's result: nothing was carried out now.
            return Outcome("NOT_EXECUTED", "call4agents: this decision was carried out before")
        return Outcome(*said[-1])

    def record_outcome(self, decision_ref: str, outcome: Outcome) -> None:
        """Learn what became of a decision; settle a step the record holds in doubt."""
        self.outcomes[decision_ref] = outcome
        run_id = self._run_id(decision_ref)
        if run_id is None or outcome.status not in ("APPLIED", "ROLLED_BACK", "REJECTED"):
            return
        self._use()
        tool = SIGNED_TOOL if self._steps.get(decision_ref, (None, None, None))[2] else TOOL
        key = effect_key(run_id, tool, {"__c4a_key__": decision_ref})
        done = "not-done" if outcome.status == "REJECTED" else "done"
        try:
            ops.resolve(self._ledger, key, done, note=f"Agentic-Datacenter: {outcome.status}")
        except Exception:  # noqa: BLE001 - already settled, or settled another way
            return
        known = json.loads(self._runs_file.read_text())
        known.pop(decision_ref, None)
        self._runs_file.write_text(json.dumps(known))

    def restart(self) -> None:
        """The site and the gate restart: what is in memory is lost; the files are not."""
        self.__init__(str(self._dir))  # type: ignore[misc]


def create(contracts: object) -> Call4AgentsGate:
    """Build one gate, with a record of its own, for each run and replay."""
    return Call4AgentsGate()
