# SPDX-License-Identifier: MIT
# The one allow: a step of a known contract that writes something, to which no
# finding applies. Each finding says the verdict it stands for; the gate answers
# with the gravest: DENY, then ABSTAIN, then VERIFY.
package adc.gate

import rego.v1

allow if {
	input.context.contract_known == true
	input.context.writes > 0
	count(findings) == 0
}
