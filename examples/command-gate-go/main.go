// SPDX-License-Identifier: MIT
//
// The command gate starter in Go, standard library only (Go 1.19 or later).
//
// It reads one request envelope on standard input and prints one decision, as
// examples/command-gate/adapter.py does, and answers as it does on every
// request that carries no signatures: the limits, the premises, an interlock
// locked out (with ADC_GATE_CONTEXT=1) and the approval a contract asks for.
//
// It does not check signatures. A request that asks the gate to work out a
// mandate or an exact step's authorization from signed statements (sent with
// ADC_GATE_VERIFIES_MANDATES=1 or ADC_GATE_VERIFIES_ACTIONS=1) is refused, not
// guessed. Port examples/mandate-verifier/verify.py and the rule of
// docs/reference/action-authorizations.md to decide those. It writes no
// receipts.
//
//	go build -o adc-gate-go . && ADC_GATE_COMMAND=./adc-gate-go \
//	  uv run agentic-datacenter gate check command_gate
//
// This is a starter, for learning the interface: not a governance system.
package main

import (
	"encoding/json"
	"fmt"
	"os"
	"strings"
)

const schema = "agentic_datacenter.gate.http/1"

var approvers = map[string]int{"one_operator": 1, "two_person": 2}

type object = map[string]interface{}

func answer(verdict string, reasons []string, code string) object {
	return object{"schema": schema, "verdict": verdict, "reasons": reasons, "reason_codes": []string{code}}
}

func list(value interface{}) []interface{} {
	items, _ := value.([]interface{})
	return items
}

func strs(value interface{}) []string {
	out := []string{}
	for _, item := range list(value) {
		out = append(out, fmt.Sprint(item))
	}
	return out
}

// given is whether a field was sent with something in it, as Python reads a truthy value.
func given(value interface{}) bool {
	switch v := value.(type) {
	case object:
		return len(v) > 0
	case []interface{}:
		return len(v) > 0
	case string:
		return v != ""
	case bool:
		return v
	case float64:
		return v != 0
	}
	return false
}

// hasPremise is whether any premise's expression starts with one of prefixes.
func hasPremise(premises []interface{}, prefixes ...string) bool {
	for _, p := range premises {
		expr, _ := p.(object)["expr"].(string)
		for _, prefix := range prefixes {
			if strings.HasPrefix(expr, prefix) {
				return true
			}
		}
	}
	return false
}

func decide(request object) (object, error) {
	premises, ok := request["premises"].(object)
	if !ok {
		return nil, fmt.Errorf("no premises")
	}
	checks := list(premises["premises"])
	for _, p := range checks {
		if _, ok := p.(object); !ok {
			return nil, fmt.Errorf("a premise is not an object")
		}
	}
	// Signed statements this starter does not verify: refused, never guessed.
	if given(request["mandate_statements"]) && !hasPremise(checks, "authority(") {
		return answer("DENY", []string{"the signed mandate statements are not verified by this starter"}, "authority"), nil
	}
	if given(request["action_authorizations"]) && !hasPremise(checks, "action_authorized(") {
		return answer("DENY", []string{"signed authorizations of exact steps are not verified by this starter"}, "authority"), nil
	}
	if context, ok := request["context"].(object); ok {
		for _, p := range list(context["interlocks"]) {
			point, _ := p.(object)
			tag, _ := point["tag"].(string)
			if locked, _ := point["value"].(bool); locked && strings.HasSuffix(tag, ".alarm_lockout") {
				return answer("DENY", []string{"interlock locked out: " + tag}, "premise"), nil
			}
		}
	}
	for _, field := range []struct{ name, code string }{
		{"schema_errors", "malformed"}, {"bound_errors", "limit"}, {"limit_errors", "limit"},
	} {
		if errors := strs(premises[field.name]); len(errors) > 0 {
			return answer("DENY", errors, field.code), nil
		}
	}
	known, _ := premises["contract_known"].(bool)
	if !known || len(list(premises["writes"])) == 0 {
		return answer("DENY", []string{"no valid bounded write"}, "malformed"), nil
	}
	failed, unknown := []string{}, false
	for _, p := range checks {
		check := p.(object)
		holds, isBool := check["holds"].(bool)
		if isBool && !holds {
			failed = append(failed, fmt.Sprint(check["expr"]))
		} else if !isBool {
			unknown = true
		}
	}
	for _, expr := range failed {
		if strings.HasPrefix(expr, "authority(") || strings.HasPrefix(expr, "action_authorized(") {
			return answer("DENY", []string{"the proposer holds no authority for this step"}, "authority"), nil
		}
	}
	if len(failed) > 0 {
		return answer("DENY", []string{"a required premise failed"}, "premise"), nil
	}
	if unknown {
		return answer("ABSTAIN", []string{"a required premise is unavailable"}, "evidence"), nil
	}
	approval, _ := premises["approval"].(string)
	if n, ok := approvers[approval]; ok {
		decided := answer("VERIFY", []string{"this contract requires human approval"}, "approval")
		decided["required_approvers"] = n
		return decided, nil
	}
	if approval != "none" {
		return answer("ABSTAIN", []string{"approval requirement is unavailable"}, "approval"), nil
	}
	return answer("ALLOW", []string{"the example policy accepted the proposed writes"}, "policy"), nil
}

func run() error {
	var envelope object
	if err := json.NewDecoder(os.Stdin).Decode(&envelope); err != nil {
		return err
	}
	request, ok := envelope["request"].(object)
	if !ok || request["schema"] != schema {
		return fmt.Errorf("unsupported request schema")
	}
	switch envelope["endpoint"] {
	case "/outcome":
		return nil
	case "/evaluate":
	default:
		return fmt.Errorf("unsupported endpoint")
	}
	decision, err := decide(request)
	if err != nil {
		return err
	}
	if tie, ok := request["correlation"].(object); ok && len(tie) > 0 {
		ref, _ := tie["action_ref"].(string)
		if len(ref) < 19 {
			return fmt.Errorf("action_ref is too short")
		}
		decision["decision_id"] = "example-" + ref[7:19]
	}
	out, err := json.Marshal(decision)
	if err != nil {
		return err
	}
	fmt.Println(string(out))
	return nil
}

func main() {
	if err := run(); err != nil {
		fmt.Fprintf(os.Stderr, "adapter request error: %v\n", err)
		os.Exit(1)
	}
}
