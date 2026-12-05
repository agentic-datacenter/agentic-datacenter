// SPDX-License-Identifier: MIT
// The conditions the contract needs, read from the plant: true, false or
// not known; and the facts themselves, each of which must be given.

@verdict("DENY")
@code("premise")
@reason("a required premise failed")
forbid (principal, action, resource)
when { context has premises_failed && context.premises_failed != [] };

@verdict("ABSTAIN")
@code("evidence")
@reason("a required premise is unavailable")
forbid (principal, action, resource)
when { context has premises_unknown && context.premises_unknown != [] };

@verdict("ABSTAIN")
@code("evidence")
@reason("a fact the decision needs is missing or malformed")
forbid (principal, action, resource)
unless { context has missing_facts && context.missing_facts == [] };
