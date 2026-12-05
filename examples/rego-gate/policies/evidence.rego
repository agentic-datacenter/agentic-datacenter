# SPDX-License-Identifier: MIT
# The conditions the contract needs, read from the plant: true, false or not
# known; and the facts themselves, each of which must be given.
package adc.gate

import rego.v1

findings contains {"verdict": "DENY", "code": "premise", "reason": "a required premise failed"} if {
	count(input.context.premises_failed) > 0
}

findings contains {"verdict": "ABSTAIN", "code": "evidence", "reason": "a required premise is unavailable"} if {
	count(input.context.premises_unknown) > 0
}

findings contains {"verdict": "ABSTAIN", "code": "evidence", "reason": "a fact the decision needs is missing or malformed"} if {
	not input.context.missing_facts == []
}
