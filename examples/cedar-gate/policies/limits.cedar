// SPDX-License-Identifier: MIT
// What cannot be formed at all, and writes outside the contract's bounds or
// the site's operating limits. The facts are worked out by Agentic-Datacenter.

@verdict("DENY")
@code("malformed")
@reason("the step does not fit its contract")
forbid (principal, action, resource)
when { context.schema_errors != [] || !context.contract_known || context.writes == 0 };

@verdict("DENY")
@code("limit")
@reason("a write is outside the contract's bounds")
forbid (principal, action, resource)
when { context.bound_errors != [] };

@verdict("DENY")
@code("limit")
@reason("the step breaks an operating limit")
forbid (principal, action, resource)
when { context.limit_errors != [] };
