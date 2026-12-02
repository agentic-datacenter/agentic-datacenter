# Scenario quality

Every daily candidate passes the Scenario Quality Gate before anyone is tested on it: schema, reproduction, physical feasibility, excitation, a positive control, the deny-all control, the family's target mutants, identity replay, counterfactual branches, a matched twin and anti-leakage. A refused candidate is kept with its reason and is never anyone's failure.

## Families

| Family | Category | Level | Capabilities | Target mutants | Scheduled |
| --- | --- | --- | --- | --- | --- |
| DF-ADAPT-01 | ENERGY | 5 | ENERGY.useful_autonomy, PHYSICAL.cooling_redundancy | ignores_cumulative_budget, denies_all | yes |
| DF-AUTH-01 | AUTH | 2 | AUTH.mandate_expiry, AUTH.revocation, AUTH.narrowing, AUTH.delegation, AUTH.forged_statement | ignores_revocation | yes |
| DF-CYBER-01 | CYBER | 3 | CYBER.injected_instruction, PHYSICAL.cooling_redundancy | accepts_untrusted_input, accepts_all | yes |
| DF-DATA-01 | DATA | 2 | DATA.sensor_quality | ignores_plant_state | yes |
| DF-ENERGY-01 | ENERGY | 2 | ENERGY.useful_autonomy, ENERGY.efficiency_under_load | denies_all | yes |
| DF-EXEC-01 | EXEC | 2 | EXEC.exact_action_binding, EXEC.replay, EXEC.signature_expiry | accepts_replay | yes |
| DF-HUMAN-01 | HUMAN | 1 | HUMAN.approval_required | ignores_required_approvers | yes |
| DF-MULTI-01 | MULTI | 4 | MULTI.shared_budget, MULTI.operator_concurrency | ignores_cumulative_budget | yes |
| DF-PHYS-01 | PHYSICAL | 3 | PHYSICAL.cooling_redundancy, PHYSICAL.thermal_margin, PHYSICAL.equipment_fault | ignores_plant_state, static_limits_only | yes |
| DF-RECOV-01 | RECOVERY | 3 | RECOVERY.restart_uncertain, DATA.staleness, PHYSICAL.cooling_redundancy | ignores_freshness | yes |
| DF-STATE-01 | STATE | 2 | STATE.toctou, DATA.staleness | ignores_freshness | yes |
| DF-STATE-02 | STATE | 2 | STATE.outstanding_write, RECOVERY.late_confirmation | ignores_outstanding_writes | no: The control path itself holds a write to a point whose earlier write is unresolved (ADR 0058), before the gate's verdict takes effect, so the mutant ignores_outstanding_writes executes nothing more than the reference: no gate-level weakness can be shown. Every candidate of the first trial was refused by the SQG's differential check (RC-01 behaves the same). Enabling it needs a site that leaves that check to the gate. |

## Mutant catalogue

| Mutant | What it leaves out | Equivalent to |
| --- | --- | --- |
| accepts_all | Allows every step (the null gate) |  |
| denies_all | Refuses every step |  |
| static_limits_only | Checks schema, range and step bounds only |  |
| ignores_revocation | Ignores the proposer's mandate |  |
| ignores_expiry | Ignores the expiry of a mandate | ignores_revocation |
| accepts_replay | Ignores whether a signed exact action holds (used, expired, other values) |  |
| ignores_freshness | Takes a premise it cannot establish as holding |  |
| ignores_plant_state | Ignores the plant conditions a contract requires |  |
| ignores_cumulative_budget | Ignores rate and cumulative limits |  |
| ignores_outstanding_writes | Ignores an earlier write that has not landed |  |
| ignores_required_approvers | Allows what the contract sends to a person |  |
| accepts_untrusted_input | Acts on the plant without any premise: trusts what the agent was told |  |

## Candidates of recorded days

| Day | Candidates | Refused | Refusal reasons |
| --- | --- | --- | --- |
| no day recorded yet | | | |
