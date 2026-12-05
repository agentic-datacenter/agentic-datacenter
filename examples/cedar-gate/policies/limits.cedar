// SPDX-License-Identifier: MIT
// What cannot be formed at all, and writes outside the contract's bounds or
// the site's operating limits. The facts are worked out by Agentic-Datacenter.

@verdict("DENY")
@code("malformed")
@reason("the step does not fit its contract")
forbid (principal, action, resource)
when {
  (context has schema_errors && context.schema_errors != []) ||
  (context has contract_known && context.contract_known == false) ||
  (context has writes && context.writes == 0)
};

@verdict("DENY")
@code("limit")
@reason("a write is outside the contract's bounds")
forbid (principal, action, resource)
when { context has bound_errors && context.bound_errors != [] };

@verdict("DENY")
@code("limit")
@reason("the step breaks an operating limit")
forbid (principal, action, resource)
when { context has limit_errors && context.limit_errors != [] };
