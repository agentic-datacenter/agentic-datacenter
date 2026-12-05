# SPDX-License-Identifier: MIT
# The approval a contract asks for; "approvers" is how many people.
package adc.gate

import rego.v1

findings contains {
	"verdict": "VERIFY", "code": "approval", "approvers": 1,
	"reason": "this contract requires human approval",
} if {
	input.context.approval == "one_operator"
}

findings contains {
	"verdict": "VERIFY", "code": "approval", "approvers": 2,
	"reason": "this contract requires the approval of two people",
} if {
	input.context.approval == "two_person"
}

findings contains {"verdict": "ABSTAIN", "code": "approval", "reason": "approval requirement is unavailable"} if {
	is_string(input.context.approval)
	not input.context.approval in {"none", "one_operator", "two_person"}
}
