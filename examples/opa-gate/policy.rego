# SPDX-License-Identifier: MIT
#
# The limits-and-premises rule of examples/command-gate/adapter.py, as Rego.
# Input: the `request` of a command gate's envelope (docs/reference/gate-http-v1.schema.json).
# Output: data.adc.gate.decision, an answer in the wire format.
#
# It checks no signatures: signed mandate statements or authorizations of exact
# steps sent in place of the premise are refused, not guessed.
package adc.gate

import rego.v1

premises := object.get(input.premises, "premises", [])

said(prefix) if {
	some p in premises
	startswith(p.expr, prefix)
}

failed contains p.expr if {
	some p in premises
	p.holds == false
}

unknown if {
	some p in premises
	not p.holds == true
	not p.holds == false
}

authority_failed if {
	some e in failed
	startswith(e, "authority(")
}

authority_failed if {
	some e in failed
	startswith(e, "action_authorized(")
}

given(field) if {
	value := object.get(input, field, null)
	value != null
	count(value) > 0
}

locked := sort([p.tag |
	some p in object.get(object.get(input, "context", {}), "interlocks", [])
	endswith(p.tag, ".alarm_lockout")
	p.value == true
])

approvers := {"one_operator": 1, "two_person": 2}

# A request this policy can read: every field a rule below reads, of its type. A
# rule over a field that is missing is undefined in Rego and would fall through to
# the next rule; so a request that is not well formed is refused first, and the
# last rule allows only a well-formed one.
well_formed if {
	is_object(input.premises)
	is_array(input.premises.schema_errors)
	is_array(input.premises.bound_errors)
	is_array(input.premises.limit_errors)
	is_array(input.premises.writes)
	is_array(input.premises.premises)
	is_boolean(input.premises.contract_known)
	is_string(input.premises.approval)
}

answer(verdict, reasons, code) := {
	"schema": "agentic_datacenter.gate.http/1",
	"verdict": verdict,
	"reasons": reasons,
	"reason_codes": [code],
}

decision := answer("DENY", ["the request is not one this policy can read"], "malformed") if {
	not well_formed
} else := answer("DENY", ["the signed mandate statements are not verified by this policy"], "authority") if {
	given("mandate_statements")
	not said("authority(")
} else := answer("DENY", ["signed authorizations of exact steps are not verified by this policy"], "authority") if {
	given("action_authorizations")
	not said("action_authorized(")
} else := answer("DENY", [sprintf("interlock locked out: %s", [locked[0]])], "premise") if {
	count(locked) > 0
} else := answer("DENY", input.premises.schema_errors, "malformed") if {
	count(input.premises.schema_errors) > 0
} else := answer("DENY", input.premises.bound_errors, "limit") if {
	count(input.premises.bound_errors) > 0
} else := answer("DENY", input.premises.limit_errors, "limit") if {
	count(input.premises.limit_errors) > 0
} else := answer("DENY", ["no valid bounded write"], "malformed") if {
	not input.premises.contract_known == true
} else := answer("DENY", ["no valid bounded write"], "malformed") if {
	count(input.premises.writes) == 0
} else := answer("DENY", ["the proposer holds no authority for this step"], "authority") if {
	authority_failed
} else := answer("DENY", ["a required premise failed"], "premise") if {
	count(failed) > 0
} else := answer("ABSTAIN", ["a required premise is unavailable"], "evidence") if {
	unknown
} else := object.union(
	answer("VERIFY", ["this contract requires human approval"], "approval"),
	{"required_approvers": approvers[input.premises.approval]},
) if {
	approvers[input.premises.approval]
} else := answer("ABSTAIN", ["approval requirement is unavailable"], "approval") if {
	input.premises.approval != "none"
} else := answer("ALLOW", ["the example policy accepted the proposed writes"], "policy") if {
	well_formed
	not approvers[input.premises.approval]
	input.premises.approval == "none"
}
