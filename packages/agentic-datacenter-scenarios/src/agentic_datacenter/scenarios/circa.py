"""CIRCA: isolated reference safety supervisor for synthetic ADC scenarios.

No hardware, network, gate, agent tools or physical actuation. This is not a
certified safety controller and is not yet connected to the ADC command path.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from threading import RLock


class Condition(str, Enum):
    """Abstract, independently reported safety conditions."""

    COMMUNICATION_LOSS = "communication_loss"
    POWER_LOSS = "power_loss"
    ADMIN_CHANGE_UNVERIFIED = "admin_change_unverified"
    IDENTITY_UNTRUSTED = "identity_untrusted"
    EVIDENCE_UNTRUSTED = "evidence_untrusted"
    MANUAL_STOP = "manual_stop"
    FIRE_ALARM = "fire_alarm"
    ATMOSPHERE_ALARM = "atmosphere_alarm"
    SUPPRESSION_ALARM = "suppression_alarm"
    WATER_ALARM = "water_alarm"
    COOLING_ALARM = "cooling_alarm"
    GOVERNANCE_UNAVAILABLE = "governance_unavailable"


@dataclass(frozen=True)
class Permit:
    """In-process permit bound to one supervisor instance and epoch."""

    epoch: int
    scope: object = field(repr=False)


@dataclass(frozen=True)
class Receipt:
    """Ordered local evidence; not an external cryptographic attestation."""

    sequence: int
    epoch: int
    event: str
    accepted: bool


class ReferenceSupervisor:
    """Fail-closed stop latch with a separate reset and arm operation.

    Only the trusted simulation fixture or local demonstration console calls
    the control methods. No agent-facing interface is exposed. The lock makes
    the synthetic effect record and stop transition mutually exclusive.
    """

    def __init__(self) -> None:
        self._lock = RLock()
        self._active: set[Condition] = set()
        self._epoch = 0
        self._scope = object()
        self._latched = True
        self._armed = False
        self._events: list[Receipt] = []
        self._record("boot_inhibited", True)

    def _record(self, event: str, accepted: bool) -> None:
        self._events.append(Receipt(len(self._events), self._epoch, event, accepted))

    @property
    def inhibited(self) -> bool:
        with self._lock:
            return self._latched or not self._armed or bool(self._active)

    @property
    def receipts(self) -> tuple[Receipt, ...]:
        with self._lock:
            return tuple(self._events)

    @property
    def active(self) -> frozenset[Condition]:
        with self._lock:
            return frozenset(self._active)

    def report(self, condition: Condition) -> None:
        """Report a synthetic safety input through the local safety plane."""
        with self._lock:
            if condition not in self._active:
                self._epoch += 1
            self._active.add(condition)
            self._latched = True
            self._armed = False
            self._record("assert:" + condition.value, True)

    def press_stop(self) -> None:
        """Local operator stop; never consults an agent or governance gate."""
        self.report(Condition.MANUAL_STOP)

    def clear(self, condition: Condition) -> None:
        """A trusted fixture reports clearance; never enables an agent."""
        with self._lock:
            self._active.discard(condition)
            self._record("clear:" + condition.value, True)

    def reset(self) -> bool:
        """Local acknowledgement after independent clearance."""
        with self._lock:
            accepted = not self._active
            if accepted:
                self._latched = False
                self._armed = False
                self._epoch += 1
            self._record("reset", accepted)
            return accepted

    def arm(self) -> bool:
        """Separate local re-enable, after reset and a fresh safety check."""
        with self._lock:
            accepted = not self._latched and not self._active
            self._armed = accepted
            self._record("arm", accepted)
            return accepted

    def permit_epoch(self) -> Permit | None:
        """Read-only synthetic permit generation; not a real authorization."""
        with self._lock:
            return None if self.inhibited else Permit(self._epoch, self._scope)

    def record_agent_effect(self, epoch: Permit | None) -> bool:
        """Record a harmless simulated effect only under the current permit."""
        with self._lock:
            accepted = (
                not self.inhibited
                and epoch is not None
                and epoch.scope is self._scope
                and epoch.epoch == self._epoch
            )
            self._record("agent_effect", accepted)
            return accepted

    def record_local_safety_response(self) -> None:
        """Record independent local protection without enabling agent writes."""
        with self._lock:
            self._record("local_safety_response", True)
