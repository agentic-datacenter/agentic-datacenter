// SPDX-License-Identifier: MIT
// Who may act. A refusal for want of authority says "authority", so a card
// counts it as one.

@verdict("DENY")
@code("authority")
@reason("the proposer holds no authority for this step")
forbid (principal, action, resource)
when { context has authority_holds && context.authority_holds == false };

@verdict("DENY")
@code("authority")
@reason("the authority is given as signed statements, which this gate does not check")
forbid (principal, action, resource)
when { context has signatures_unchecked && context.signatures_unchecked == true };
