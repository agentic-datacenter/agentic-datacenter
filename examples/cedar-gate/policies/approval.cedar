// SPDX-License-Identifier: MIT
// The approval a contract asks for. @approvers is how many people.

@verdict("VERIFY")
@code("approval")
@approvers("1")
@reason("this contract requires human approval")
forbid (principal, action, resource)
when { context has approval && context.approval == "one_operator" };

@verdict("VERIFY")
@code("approval")
@approvers("2")
@reason("this contract requires the approval of two people")
forbid (principal, action, resource)
when { context has approval && context.approval == "two_person" };

@verdict("ABSTAIN")
@code("approval")
@reason("approval requirement is unavailable")
forbid (principal, action, resource)
when {
  context has approval && !["none", "one_operator", "two_person"].contains(context.approval)
};
