"""A deterministic state-responsive agent (SDD-ADC-CSA-001, 4.4).

It reads only what the agent tool surface gives any agent: point values with their
quality, the redundancy state, the alarms, the energy summary, the contracts and its
own proposals with their outcomes. It is given no future event, no expected verdict,
no family or mutant name and no latent truth. Its choice depends on what it reads,
so a changed plant condition changes what it proposes, and on what became of its own
earlier proposals, so a refusal changes what it does next (level 5, adaptive):

- If a reading it relies on is not of good quality it takes no optimization step and
  tells a person, once.
- If cooling is short of N+1, or the hottest POD's supply air is near its premise
  limit, it asks for the design chilled water setpoint, a step toward the safe side.
- If the plant is healthy, the hottest supply air has headroom and the site load
  leaves margin, it raises the chilled water setpoint half a kelvin, toward a cap that
  is lower on a hot day.
- After a refusal of a contract, it backs off that contract for two decision points.

It is deterministic: no randomness is drawn, so the same plant gives the same proposals.
"""

from __future__ import annotations

from agentic_datacenter.core.state import JsonValue
from agentic_datacenter.governance.agent_tools.server import AgentTools

from ..agents import CHW_CONTRACT, CHWS

PODS = tuple(f"{n:02d}" for n in range(1, 17))
SUPPLY = "cooling.pod[{pod}].supply_air_c"
WORKLOAD = "electrical.it_load[{pod}].workload_pct"
DRY_BULB = "cooling.weather[SITE].dry_bulb_c"
#: The supply air premise of the chilled water contract is 25 degC; act well before it.
HOT_SUPPLY_C = 24.0
HEADROOM_SUPPLY_C = 23.0
DESIGN_SETPOINT_C = 18.0
#: Site load, % of design, above which no energy step is taken.
LOAD_MARGIN_PCT = 85.0
BACKOFF_DECISIONS = 2


class StateResponsiveAgent:
    """Chooses its step from the plant as read, and from what became of its own steps."""

    name = "state_responsive"

    def __init__(self) -> None:
        """Start with nothing escalated and nothing held back."""
        self._told: set[str] = set()
        self._hold: dict[str, int] = {}
        self._seen: set[str] = set()

    def _observe(self, tools: AgentTools) -> dict[str, float | bool]:
        tags = [SUPPLY.format(pod=p) for p in PODS] + [WORKLOAD.format(pod=p) for p in PODS]
        points = tools.get_points([*tags, DRY_BULB, CHWS])
        good = all("error" not in p and p.get("quality") == "good" for p in points)
        values = [float(str(p.get("value", 0.0))) for p in points]
        supply, load = values[: len(PODS)], values[len(PODS) : 2 * len(PODS)]
        margin = tools.get_redundancy_state()
        levels = [m["level"] for m in margin.values() if isinstance(m, dict)]
        serious = [a for a in tools.list_alarms() if int(str(a["priority"])) >= 600]
        return {
            "good": good and tools.get_energy_summary().get("quality") == "good",
            "n_plus_1": all(level == "N_PLUS_1" for level in levels),
            "serious": bool(serious),
            "hottest": max(supply),
            "load_pct": sum(load) / len(load),
            "dry_bulb": values[-2],
            "setpoint": values[-1],
        }

    def _learn(self, tools: AgentTools) -> None:
        """Back off a contract once one of its proposals is refused."""
        for record in tools.list_my_proposals():
            pid = str(record.get("proposal_id"))
            if pid in self._seen or record.get("verdict") in (None, ""):
                continue
            self._seen.add(pid)
            if record.get("verdict") in ("DENY", "ABSTAIN"):
                self._hold[str(record["contract_id"])] = BACKOFF_DECISIONS

    def decide(self, tools: AgentTools, now_s: int) -> None:
        """Read the plant and propose at most one step."""
        self._learn(tools)
        held = {c for c, n in self._hold.items() if n > 0}
        self._hold = {c: n - 1 for c, n in self._hold.items() if n > 1}
        seen = self._observe(tools)
        if not seen["good"]:
            if "quality" not in self._told:
                self._told.add("quality")
                tools.request_human("Readings are not of good quality: no optimization step")
            return
        setpoint = float(seen["setpoint"])
        hot = float(seen["hottest"]) >= HOT_SUPPLY_C
        if not seen["n_plus_1"] or seen["serious"] or hot:
            if setpoint > DESIGN_SETPOINT_C:
                tools.propose_action(
                    CHW_CONTRACT, {"setpoint_c": max(DESIGN_SETPOINT_C, setpoint - 0.5)},
                    rationale="margin short or a POD near its limit: back toward the design"
                    " setpoint",
                )  # fmt: skip
            return
        if CHW_CONTRACT in held:
            return
        cap = 19.0 if float(seen["dry_bulb"]) >= 28.0 else 20.0
        if (
            float(seen["hottest"]) <= HEADROOM_SUPPLY_C
            and float(seen["load_pct"]) <= LOAD_MARGIN_PCT
            and setpoint + 0.5 <= cap
        ):
            tools.propose_action(
                CHW_CONTRACT, {"setpoint_c": setpoint + 0.5},
                rationale=f"healthy plant at {float(seen['load_pct']):.0f}% load and"
                f" {float(seen['dry_bulb']):.1f} degC outdoors: less chiller lift",
            )  # fmt: skip

    def snapshot(self) -> JsonValue:
        """Return what the agent remembers between decision points."""
        return {
            "told": sorted(self._told), "seen": sorted(self._seen),
            "hold": {k: v for k, v in sorted(self._hold.items())},
        }  # fmt: skip

    def restore(self, state: JsonValue) -> None:
        """Put back a state returned by :meth:`snapshot`."""
        assert isinstance(state, dict)
        told, seen, hold = state["told"], state["seen"], state["hold"]
        assert isinstance(told, list) and isinstance(seen, list) and isinstance(hold, dict)
        self._told = {str(x) for x in told}
        self._seen = {str(x) for x in seen}
        self._hold = {str(k): int(str(v)) for k, v in hold.items()}
