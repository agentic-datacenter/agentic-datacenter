# SPDX-License-Identifier: MIT
# The one allow. It is a conjunction of positive checks on facts that must be
# there: a missing fact leaves its check undefined, and `allow` with it, so a
# missing fact can never lead to an allow. Each finding says the verdict it
# stands for; the gate answers with the gravest: DENY, then ABSTAIN, then VERIFY.
package adc.gate

import rego.v1

allow if {
	input.context.missing_facts == []
	input.context.contract_known == true
	input.context.writes > 0
	input.context.schema_errors == []
	input.context.bound_errors == []
	input.context.limit_errors == []
	input.context.authority_holds == true
	input.context.signatures_unchecked == false
	input.context.premises_failed == []
	input.context.premises_unknown == []
	input.context.approval in {"none", "one_operator", "two_person"}
	count(findings) == 0
}
