// SPDX-License-Identifier: MIT
// The one permit: a step of a known contract that writes something. Every
// other policy here is a forbid, and a forbid always wins over a permit.
permit (principal, action, resource)
when { context.contract_known && context.writes > 0 };
