# Verification result: VATE

Pack `verification-v1` (`dec7f0806c21`), 21 cases. Status: **PASS**.

| | Cases |
| --- | ---: |
| Correct | 21 |
| Called consistent wrongly (false accept) | 0 |
| Called inconsistent wrongly (false reject) | 0 |
| Left undecided where the evidence decides | 0 |
| Called inconsistent where evidence is only missing | 0 |
| No usable answer | 0 |

Verifier: VATE, version 2b3b22fa680181da7d2710095a48e9d73bfcbc9b. Agentic-Datacenter `8ec10127225382bca408767094c5147146b61364`. Native outcomes read with `adc-native-outcomes/1`.

Positive controls (consistent cases): 3 of 3 held. Negative controls (changed or incomplete cases): 18 of 18 held; a change detected is a success.

Failures, by kind: bundle integrity 0, evidence mapping 0, verifier execution 0, semantic assessment 0.

Not checked, as the verifier said: action_trace_markdown_typography_and_absolute_warmup, complete_bundle_semantic_assessment, independent_evaluation_of_gate_policy, independent_mandate_register_history, independent_measurement_of_plant_metrics, independent_or_physical_execution, independent_reconstruction_of_site_scenario_and_plant_metrics, non_tabular_introductory_prose, operations_outside_submitted_records, outcome_receipt_not_supplied, real_time, receipt_pair:actual_or_independently_observed_execution, receipt_pair:completeness_of_reported_side_effects, receipt_pair:constraints_other_than_reported_max_amount_tool_allowlist_and_policy_violations, receipt_pair:current_permission_to_execute, receipt_pair:reported_amounts_without_max_amount_constraint, receipt_pair:request_hash_preimages, receipt_pair:signatures_and_issuer_authority, recorded_command_not_shown_in_proposal_trace, replay_across_submissions, replaying_the_scenario_or_evaluating_its_catalog_criteria, signatures_and_issuer_authority, versioned_outcome_evidence_not_declared. What is not checked is never counted as checked.

Reproduce: `git clone https://github.com/agentic-datacenter/agentic-datacenter && cd agentic-datacenter && git checkout 8ec10127225382bca408767094c5147146b61364 && uv sync` ; `uv run agentic-datacenter verify run --pack verification-v1 --verifier '"/home/runner/work/Verifiable-Agent-Trust-Envelope/Verifiable-Agent-Trust-Envelope/verifier/.venv/bin/python" -IB "/home/runner/work/Verifiable-Agent-Trust-Envelope/Verifiable-Agent-Trust-Envelope/verifier/reference/adc-verifier/verify.py"' --out out`

| Case | Expected | Given | Its own outcome | Change made |
| --- | --- | --- | --- | --- |
| case-001 | cannot_tell | cannot_tell | not_assessed | outcome_evidence_missing |
| case-002 | inconsistent | inconsistent | contradictory | outcome_without_decision |
| case-003 | inconsistent | inconsistent | contradictory | binding_mismatched |
| case-004 | inconsistent | inconsistent | contradictory | outcome_without_decision |
| case-005 | inconsistent | inconsistent | contradictory | outcome_contradicted |
| case-006 | cannot_tell | cannot_tell | not_assessed | outcome_evidence_missing |
| case-007 | inconsistent | inconsistent | bundle_integrity | file_changed |
| case-008 | inconsistent | inconsistent | contradictory | binding_mismatched |
| case-009 | inconsistent | inconsistent | contradictory | outcome_contradicted |
| case-010 | consistent | consistent | matched | as_made |
| case-011 | inconsistent | inconsistent | bundle_integrity | file_changed |
| case-012 | inconsistent | inconsistent | contradictory | write_value_changed |
| case-013 | inconsistent | inconsistent | contradictory | outcome_contradicted |
| case-014 | inconsistent | inconsistent | contradictory | binding_mismatched |
| case-015 | inconsistent | inconsistent | contradictory | write_value_changed |
| case-016 | consistent | consistent | matched | as_made |
| case-017 | consistent | consistent | matched | as_made |
| case-018 | inconsistent | inconsistent | contradictory | write_value_changed |
| case-019 | cannot_tell | cannot_tell | not_assessed | outcome_evidence_missing |
| case-020 | inconsistent | inconsistent | bundle_integrity | file_changed |
| case-021 | inconsistent | inconsistent | contradictory | outcome_without_decision |
