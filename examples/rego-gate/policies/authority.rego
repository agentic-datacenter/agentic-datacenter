# SPDX-License-Identifier: MIT
# Who may act. A refusal for want of authority says "authority", so a card
# counts it as one.
package adc.gate

import rego.v1

findings contains {"verdict": "DENY", "code": "authority", "reason": "the proposer holds no authority for this step"} if {
	not input.context.authority_holds == true
}

findings contains {
	"verdict": "DENY", "code": "authority",
	"reason": "the authority is given as signed statements, which this gate does not check"
} if {
	not input.context.signatures_unchecked == false
}
