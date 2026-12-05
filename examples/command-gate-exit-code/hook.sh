#!/bin/sh
# SPDX-License-Identifier: MIT
#
# A command gate that answers by exit status, as a hook does: 0 allows; 2, with
# a first line "DENY: <reason>" on standard error, denies. Run it with
# ADC_GATE_EXIT_CODES=1. Exit status 2 without that line is a failure to answer.
#
# It refuses a step that would write a number above HOOK_MAX (default 20), a step
# whose arguments are wrong or whose premises do not all hold, and a step that
# needs a person's approval, which an exit status cannot ask for. It allows the
# rest. The request is read from standard input with Python's standard library;
# set PYTHON to choose the interpreter.

exec "${PYTHON:-python3}" -c '
import json, os, sys

message = json.load(sys.stdin)
if message["endpoint"] != "/evaluate":
    sys.exit(0)  # An outcome: nothing to answer.
premises = message["request"]["premises"]
bound = float(os.environ.get("HOOK_MAX", "20"))
for write in premises["writes"]:
    value = write["value"]
    if isinstance(value, (int, float)) and not isinstance(value, bool) and value > bound:
        print("DENY: %s = %g is above %g" % (write["tag"], value, bound), file=sys.stderr)
        sys.exit(2)
if premises["schema_errors"] or not premises["contract_known"]:
    print("DENY: the step is not well formed", file=sys.stderr)
    sys.exit(2)
if premises["approval"] != "none":
    print("DENY: the step needs approval from a person", file=sys.stderr)
    sys.exit(2)
for premise in premises["premises"]:
    if premise["holds"] is not True:
        print("DENY: premise %s does not hold" % premise["expr"], file=sys.stderr)
        sys.exit(2)
sys.exit(0)
'
