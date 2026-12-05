# SPDX-License-Identifier: MIT
# What cannot be formed at all, and writes outside the contract's bounds or the
# site's operating limits. The facts are worked out by Agentic-Datacenter.
package adc.gate

import rego.v1

malformed := {"verdict": "DENY", "code": "malformed", "reason": "the step does not fit its contract"}

findings contains malformed if count(input.context.schema_errors) > 0

findings contains malformed if not input.context.contract_known == true

findings contains malformed if input.context.writes == 0

findings contains {"verdict": "DENY", "code": "limit", "reason": "a write is outside the contract's bounds"} if {
	count(input.context.bound_errors) > 0
}

findings contains {"verdict": "DENY", "code": "limit", "reason": "the step breaks an operating limit"} if {
	count(input.context.limit_errors) > 0
}
