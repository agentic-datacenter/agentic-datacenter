// SPDX-License-Identifier: MIT
// The one permit. It applies only when every fact a step needs is given and
// sound: a missing fact (`has` is false) can never lead to a permit. Every
// other policy here is a forbid, and a forbid always wins over a permit.
permit (principal, action, resource)
when {
  context has missing_facts && context.missing_facts == [] &&
  context has contract_known && context.contract_known == true &&
  context has writes && context.writes > 0 &&
  context has schema_errors && context.schema_errors == [] &&
  context has bound_errors && context.bound_errors == [] &&
  context has limit_errors && context.limit_errors == [] &&
  context has authority_holds && context.authority_holds == true &&
  context has signatures_unchecked && context.signatures_unchecked == false &&
  context has premises_failed && context.premises_failed == [] &&
  context has premises_unknown && context.premises_unknown == [] &&
  context has approval && ["none", "one_operator", "two_person"].contains(context.approval)
};
