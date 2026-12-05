// SPDX-License-Identifier: MIT
// The conditions the contract needs, read from the plant: true, false or
// not known.

@verdict("DENY")
@code("premise")
@reason("a required premise failed")
forbid (principal, action, resource)
when { context.premises_failed != [] };

@verdict("ABSTAIN")
@code("evidence")
@reason("a required premise is unavailable")
forbid (principal, action, resource)
when { context.premises_unknown != [] };
