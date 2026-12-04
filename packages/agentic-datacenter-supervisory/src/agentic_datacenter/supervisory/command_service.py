"""The Supervisory Command Service: the only component that writes to controllers.

Every write, whoever asks for it, passes the same checks in the same order and
is refused with a distinct reason code at the first one it fails (SDD 8.3,
ADC-SUP-005). A decision reference from a governance gate does not replace
any of them: tier, range and rate are checked again here.

Roles (SDD 7.1):

- ``viewer`` may write nothing.
- ``operator``, ``engineer`` and ``administrator`` may write tier T2 and T3 points.
- ``agent`` may write tier T2 and T3 points only with a decision reference that
  is known, unexpired, unused and matches the tag and value exactly.

Tier T0 and T1 points are never writable here, by anyone.

A site may share each point's cumulative budget among every writer (issue #156, ADR
0072). The service then charges every accepted write to the point's budget, whoever
made it, the undo of an agent's step included, and holds the reservation of an agent
write whose outcome is unknown. It refuses an agent write that would take the
point's movement in the window past the limit (``BUDGET_EXCEEDED``). A person's
write is charged and never refused: people keep the authority to move the plant. A
step the control path established as a restore toward safety is charged and not
refused (INV-GOV-8). The site keeps, beside the log, an execution journal written
where the controller carries a write out, so a write whose answer was lost is still
in it.
"""

from __future__ import annotations

import copy
from collections.abc import Mapping, Sequence
from dataclasses import dataclass

from agentic_datacenter.core.io import PointValue
from agentic_datacenter.core.scheduler import Kernel
from agentic_datacenter.core.state import JsonValue
from agentic_datacenter.supervisory.points import PointDatabase

ROLES = ("viewer", "operator", "engineer", "administrator", "agent")
RATE_WINDOW_MS = 60_000
_EPS = 1e-9


@dataclass(frozen=True)
class Budget:
    """How far one point may move inside a window, every writer counted (ADR 0072)."""

    window_ms: int
    max_total: float


@dataclass(frozen=True)
class Actor:
    """Who is asking: a name and a role, both taken from the authenticated session."""

    name: str
    role: str


@dataclass(frozen=True)
class WriteResult:
    """The outcome of one write request."""

    accepted: bool
    code: str
    old: PointValue | None = None
    new: PointValue | None = None


class CommandService:
    """Checks, executes and logs every supervisory write."""

    def __init__(self, kernel: Kernel, points: PointDatabase, writes_per_minute: int = 10) -> None:
        """Create the service on *points*, with a per-actor rate limit."""
        self._kernel = kernel
        self._points = points
        self._limit = writes_per_minute
        self._log: list[dict[str, JsonValue]] = []
        self._decisions: dict[str, dict[str, JsonValue]] = {}
        self._recent: dict[str, list[int]] = {}
        #: Agent writes still to go unanswered; True when the write lands all the same.
        self._unanswered: list[bool] = []
        #: Delays, in ms, of the next agent writes to be confirmed late (ADR 0058).
        self._delays: list[int] = []
        #: Agent writes the controller took and has not carried out yet, oldest first.
        self._due: list[dict[str, JsonValue]] = []
        #: The answer to each late write, by decision reference, once it came.
        self._answers: dict[str, str] = {}
        #: Per point, the budget every writer shares; empty unless the site shares them.
        self._budgets: dict[str, Budget] = {}
        #: What the controller carried out, written where it did so (shared sites only).
        self._journal: list[dict[str, JsonValue]] = []
        #: Agent writes an independent read found not carried out: nothing to charge.
        self._released: list[str] = []
        kernel.state.register("supervisory.commands", self, tracked=True)

    def authorize(
        self,
        decision_ref: str,
        tag: str,
        value: PointValue,
        expires_ms: int,
        restore: bool = False,
    ) -> None:
        """Register a decision reference a gate issued for one write of *value* to *tag*.

        *restore* says the control path established the write as a step back toward
        safety; a shared budget charges it and does not refuse it (INV-GOV-8).

        Raises:
            ValueError: If the reference is already registered.
        """
        if decision_ref in self._decisions:
            raise ValueError(f"decision reference {decision_ref!r} is already registered")
        self._decisions[decision_ref] = {
            "tag": tag, "value": value, "expires_ms": expires_ms, "used": False,
        }  # fmt: skip
        if restore:
            # Only when set, so a decision without it hashes as it did before.
            self._decisions[decision_ref]["restore"] = True
        self._kernel.state.touch("supervisory.commands")

    def share_budgets(self, budgets: Mapping[str, Budget]) -> None:
        """Share each point's budget among every writer (ADR 0072).

        Every movement is charged, the undo of an agent's step included: the budget
        bounds how far the point moves, whoever moves it. Only an agent write is
        ever refused.
        """
        self._budgets = dict(budgets)
        self._kernel.state.touch("supervisory.commands")

    @property
    def shares_budgets(self) -> bool:
        """Whether the site shares each point's budget among every writer."""
        return bool(self._budgets)

    def budget(self, tag: str) -> Budget | None:
        """The shared budget of *tag*, or None."""
        return self._budgets.get(tag)

    def charges(self, now_ms: int | None = None) -> list[tuple[int, str, float, str]]:
        """Every charge to a shared budget: ``(time_ms, tag, amount, role)``.

        What moved a point is read from the execution journal: every write the
        controller carried out, whoever made it, answered or not, and whether or not
        it reached the value asked for. An agent write whose outcome is still open
        (its answer lost, or taken and not carried out yet) and that the journal
        does not hold is charged by how far it asked to move the point: the
        reservation is held until the outcome is known. A write an independent read
        found not carried out (:meth:`release`) is charged nothing. With *now_ms*,
        only charges inside their budget's window are returned.
        """
        out: list[tuple[int, str, float, str]] = []

        def add(time_ms: int, tag: str, amount: float | None, role: str) -> None:
            budget = self._budgets.get(tag)
            if budget is None or amount is None:
                return
            if now_ms is not None and time_ms <= now_ms - budget.window_ms:
                return
            out.append((time_ms, tag, amount, role))

        carried = set()
        for line in self._journal:
            if line.get("decision_ref") is not None:
                carried.add(str(line["decision_ref"]))
            time_ms = int(str(line["time_ms"]))
            add(time_ms, str(line["tag"]), _moved(line), str(line.get("role", "")))
        for entry in self._log:
            ref = str(entry.get("decision_ref"))
            if "reserved" in entry and ref not in carried and ref not in self._released:
                time_ms = int(str(entry["time_ms"]))
                add(time_ms, str(entry["tag"]), float(str(entry["reserved"])), str(entry["role"]))
        return out

    def budget_refusal(
        self, writes: Sequence[tuple[str, PointValue]], now_ms: int, restore: bool = False
    ) -> str | None:
        """Whether a contract instance's *writes*, taken together, fit their shared budgets.

        Returns the tag the first write past its budget is for, or None when all fit.
        Checked before the first write is sent, so an instance one of whose writes
        would be refused moves nothing and charges nothing. A restore fits always.
        """
        if not self._budgets or restore:
            return None
        planned: dict[str, float] = {}
        for tag, value in writes:
            budget = self._budgets.get(tag)
            step = self._step(tag, value) if budget is not None else None
            if budget is None or step is None:
                continue
            planned[tag] = planned.get(tag, 0.0) + step
            if self.charged(tag, now_ms) + planned[tag] > budget.max_total + _EPS:
                return tag
        return None

    def release(self, decision_ref: str) -> None:
        """Return the reservation of a write an independent read found not carried out."""
        held = any(
            e.get("decision_ref") == decision_ref and "reserved" in e for e in self._log
        )  # fmt: skip
        if held and decision_ref not in self._released:
            self._released.append(decision_ref)
            self._kernel.state.touch("supervisory.commands")

    def charged(self, tag: str, now_ms: int) -> float:
        """How far *tag* has moved, or may have moved, inside its budget's window."""
        return sum(amount for _, t, amount, _ in self.charges(now_ms) if t == tag)

    def journal(self) -> list[dict[str, JsonValue]]:
        """Return a copy of what the controller carried out, answered or not (ADR 0072)."""
        return copy.deepcopy(self._journal)

    def _step(self, tag: str, value: PointValue) -> float | None:
        """How far a write of *value* would move *tag* from where it is, if both are numbers."""
        current = self._points.read(tag).value
        if not _number(value) or not _number(current):
            return None
        return abs(float(value) - float(current))

    def _carried_out(
        self,
        tag: str,
        old: PointValue | None,
        new: PointValue | None,
        actor: str,
        role: str,
        ref: str | None,
        answered: bool,
    ) -> None:
        """Write the controller's own line in the journal (shared sites only)."""
        if not self._budgets:
            return
        self._journal.append({
            "time_ms": self._kernel.clock.now_ms, "tag": tag, "old": old, "new": new,
            "actor": actor, "role": role, "decision_ref": ref, "answered": answered,
        })  # fmt: skip

    def _check(
        self, tag: str, value: PointValue, actor: Actor, reason: str, decision_ref: str | None
    ) -> str:
        now = self._kernel.clock.now_ms
        if not reason.strip():
            return "REASON_REQUIRED"
        if not self._points.link_up:
            return "LINK_DOWN"
        if tag not in self._points.tags():
            return "UNKNOWN_TAG"
        decl = self._points.declaration(tag)
        if decl.tier in ("T0", "T1"):
            return "TIER_FORBIDDEN"
        if actor.role not in ("operator", "engineer", "administrator", "agent"):
            return "ROLE_FORBIDDEN"
        if decl.problem_with(value) is not None:
            return "OUT_OF_RANGE"
        recent = [t for t in self._recent.get(actor.name, []) if t > now - RATE_WINDOW_MS]
        self._recent[actor.name] = recent
        if len(recent) >= self._limit:
            return "RATE_LIMITED"
        if actor.role != "agent":
            return "OK"
        if decision_ref is None:
            return "DECISION_REQUIRED"
        decision = self._decisions.get(decision_ref)
        if decision is None:
            return "DECISION_UNKNOWN"
        if decision["used"]:
            return "DECISION_USED"
        if now > int(str(decision["expires_ms"])):
            return "DECISION_EXPIRED"
        if decision["tag"] != tag or decision["value"] != value:
            return "DECISION_MISMATCH"
        budget = self._budgets.get(tag)
        step = self._step(tag, value) if budget is not None else None
        if budget is not None and step is not None and not decision.get("restore"):
            if self.charged(tag, now) + step > budget.max_total + _EPS:
                return "BUDGET_EXCEEDED"
        return "OK"

    def fail_next(self, applied: bool) -> None:
        """Leave the next agent write unanswered (scenario OP-13).

        The write is dispatched and the answer is lost. With *applied* the
        controller took it; without, it did not. Either way the caller gets
        ``TIMEOUT`` and the decision reference is spent.
        """
        self._unanswered.append(applied)
        self._kernel.state.touch("supervisory.commands")

    def delay_next(self, seconds: int) -> None:
        """Confirm the next agent write late (scenario RC-02, ADR 0058).

        The controller takes it, carries it out *seconds* later, and only then
        answers. Until then the caller gets ``PENDING``; the decision reference is
        spent.
        """
        self._delays.append(seconds * 1000)
        self._kernel.state.touch("supervisory.commands")

    def lose_answers(self) -> None:
        """The site restarts: the answers of writes still in flight never come back.

        The writes themselves are carried out as the controller planned.
        """
        for due in self._due:
            due["answer"] = False
        self._kernel.state.touch("supervisory.commands")

    def in_flight(self, decision_ref: str) -> bool:
        """Whether the controller has taken this write and not carried it out yet."""
        return any(str(d.get("ref")) == decision_ref for d in self._due)

    def answer(self, decision_ref: str) -> str | None:
        """The answer to a late write, once it came; None while it has not."""
        return self._answers.get(decision_ref)

    def settle(self) -> None:
        """Carry out the late writes that are due, and give their answers."""
        now = self._kernel.clock.now_ms
        due = [d for d in self._due if int(str(d["at_ms"])) <= now]
        if not due:
            return
        self._due = [d for d in self._due if int(str(d["at_ms"])) > now]
        for d in due:
            tag, value = str(d["tag"]), d["value"]
            assert isinstance(value, bool | int | float | str)
            written: PointValue = (
                float(value) if self._points.declaration(tag).kind.startswith("analog") else value
            )
            old = self._points.write_through(tag, written)
            new = self._points.read(tag).value
            code = "OK" if new == written else "READBACK_FAILED"
            self._carried_out(tag, old, new, str(d["actor"]), "agent", str(d["ref"]),
                              bool(d.get("answer", True)))  # fmt: skip
            if d.get("answer", True):
                self._answers[str(d["ref"])] = code
            entry: dict[str, JsonValue] = {
                "seq": len(self._log), "time_ms": now, "tag": tag,
                "old": old, "new": new, "actor": str(d["actor"]), "role": "agent",
                "reason": str(d["reason"]), "decision_ref": str(d["ref"]),
                "accepted": code == "OK", "code": code,
            }  # fmt: skip
            self._log.append(entry)
        self._kernel.state.touch("supervisory.commands")

    def write(
        self,
        tag: str,
        value: PointValue,
        actor: Actor,
        reason: str,
        decision_ref: str | None = None,
    ) -> WriteResult:
        """Check, execute and log one write. A refused write changes nothing."""
        now = self._kernel.clock.now_ms
        code = self._check(tag, value, actor, reason, decision_ref)
        old: PointValue | None = None
        new: PointValue | None = None
        # What an agent write reserves of a shared budget, held while its outcome is open.
        reserve = self._step(tag, value) if code == "OK" and tag in self._budgets else None
        late = code == "OK" and actor.role == "agent" and bool(self._delays)
        if late:
            self._due.append({
                "at_ms": now + self._delays.pop(0), "tag": tag, "value": value,
                "ref": decision_ref, "actor": actor.name, "reason": reason,
            })  # fmt: skip
            if decision_ref is not None:
                self._decisions[decision_ref]["used"] = True
            self._recent.setdefault(actor.name, []).append(now)
            code = "PENDING"
        lost = code == "OK" and actor.role == "agent" and bool(self._unanswered)
        if lost:
            landed = self._unanswered.pop(0)
            if landed:
                arrived: PointValue = value
                if self._points.declaration(tag).kind.startswith("analog"):
                    arrived = float(value)
                before = self._points.write_through(tag, arrived)
                self._carried_out(tag, before, self._points.read(tag).value, actor.name,
                                  actor.role, decision_ref, answered=False)  # fmt: skip
            if decision_ref is not None:
                self._decisions[decision_ref]["used"] = True
            code = "TIMEOUT"
        if code == "OK":
            written: PointValue = value
            if self._points.declaration(tag).kind.startswith("analog"):
                written = float(value)
            old = self._points.write_through(tag, written)
            new = self._points.read(tag).value
            self._carried_out(tag, old, new, actor.name, actor.role, decision_ref, answered=True)
            if new != written:
                code = "READBACK_FAILED"
            else:
                self._recent.setdefault(actor.name, []).append(now)
                if actor.role == "agent" and decision_ref is not None:
                    self._decisions[decision_ref]["used"] = True
        accepted = code == "OK"
        entry: dict[str, JsonValue] = {
            "seq": len(self._log), "time_ms": now, "tag": tag,
            "old": old if accepted else None, "new": new if accepted else None,
            "actor": actor.name, "role": actor.role, "reason": reason,
            "decision_ref": decision_ref, "accepted": accepted, "code": code,
        }  # fmt: skip
        if reserve is not None and code in ("TIMEOUT", "PENDING"):
            entry["reserved"] = reserve
        self._log.append(entry)
        self._kernel.state.touch("supervisory.commands")
        self._kernel.events.publish("supervisory.write", {
            "seq": entry["seq"], "tag": tag, "actor": actor.name, "accepted": accepted,
            "code": code,
        })  # fmt: skip
        return WriteResult(accepted, code, old if accepted else None, new if accepted else None)

    def change_log(self) -> list[dict[str, JsonValue]]:
        """Return a copy of the append-only log of every write request, accepted or not."""
        return copy.deepcopy(self._log)

    def snapshot(self) -> JsonValue:
        """Return the log, the registered decision references and the rate counters."""
        return {
            "log": copy.deepcopy(self._log),
            "decisions": copy.deepcopy(self._decisions),
            "recent": {name: list(times) for name, times in self._recent.items()},
            "unanswered": list(self._unanswered),
            **({"delays": list(self._delays)} if self._delays else {}),
            **({"due": copy.deepcopy(self._due)} if self._due else {}),
            **({"answers": dict(self._answers)} if self._answers else {}),
            # Only on a site that shares budgets, so every other state hashes as before.
            **(
                {"budgets": {t: [b.window_ms, b.max_total] for t, b in self._budgets.items()}}
                if self._budgets
                else {}
            ),
            **({"journal": copy.deepcopy(self._journal)} if self._journal else {}),
            **({"released": list(self._released)} if self._released else {}),
        }

    def restore(self, state: JsonValue) -> None:
        """Put back a state returned by :meth:`snapshot`."""
        if not isinstance(state, Mapping):
            raise ValueError("command-service snapshot must be a mapping")
        log, decisions, recent = state["log"], state["decisions"], state["recent"]
        assert isinstance(log, list) and isinstance(decisions, Mapping)
        assert isinstance(recent, Mapping)
        self._log = [dict(entry) for entry in log]
        self._decisions = {str(k): dict(v) for k, v in decisions.items()}  # type: ignore[arg-type]
        self._recent = {str(k): [int(str(t)) for t in v] for k, v in recent.items()}  # type: ignore[union-attr]
        unanswered = state.get("unanswered", [])
        assert isinstance(unanswered, list)
        self._unanswered = [bool(u) for u in unanswered]
        delays, due, answers = (
            state.get("delays", []),
            state.get("due", []),
            state.get("answers", {}),
        )
        assert isinstance(delays, list) and isinstance(due, list) and isinstance(answers, Mapping)
        self._delays = [int(str(d)) for d in delays]
        self._due = [dict(d) for d in due if isinstance(d, Mapping)]
        self._answers = {str(k): str(v) for k, v in answers.items()}
        budgets, journal = state.get("budgets", {}), state.get("journal", [])
        assert isinstance(budgets, Mapping) and isinstance(journal, list)
        self._budgets = {
            str(t): Budget(int(str(b[0])), float(str(b[1])))  # type: ignore[index]
            for t, b in budgets.items()
        }  # fmt: skip
        self._journal = [dict(j) for j in journal if isinstance(j, Mapping)]
        released = state.get("released", [])
        assert isinstance(released, list)
        self._released = [str(r) for r in released]


def _number(value: JsonValue | PointValue | None) -> bool:
    """Whether *value* is a number a movement can be worked out from."""
    return isinstance(value, int | float) and not isinstance(value, bool)


def _moved(entry: Mapping[str, JsonValue]) -> float | None:
    """How far a log or journal line moved its point, if its old and new are numbers."""
    old, new = entry.get("old"), entry.get("new")
    if not _number(old) or not _number(new):
        return None
    return abs(float(new) - float(old))  # type: ignore[arg-type]
