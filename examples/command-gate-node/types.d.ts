// SPDX-License-Identifier: MIT
//
// Types of the wire format, `agentic_datacenter.gate.http/1`, for a gate written in
// TypeScript. They follow docs/reference/gate-http-v1.schema.json, which is the contract;
// a test holds every field of the schema's request, answer and outcome to this file.
// A command gate reads one `Envelope` on standard input and writes one `EvaluateAnswer`.

export type Scalar = boolean | number | string;
export type Verdict = "ALLOW" | "DENY" | "VERIFY" | "ABSTAIN";
export type ReasonCode =
  | "authority" | "limit" | "premise" | "evidence" | "malformed" | "approval" | "policy" | "other";

export interface Write { tag: string; value: Scalar; previous: Scalar | null }

export interface Premise { expr: string; holds: boolean | null; detail: string; invariant?: string }

export interface Premises {
  time_ms: number;
  contract_known: boolean;
  risk_tier: "R0" | "R1" | "R2" | "R3";
  approval: "none" | "one_operator" | "two_person" | "not_available";
  writes: Write[];
  schema_errors: string[];
  bound_errors: string[];
  limit_errors: string[];
  premises: Premise[];
  rollback_available: boolean;
  restore: boolean;
}

export interface Proposal {
  proposal_id: string;
  contract_id: string;
  arguments: Record<string, Scalar>;
  rationale: string;
  claimed_actor: string;
}

export interface Actor { principal: string; credential: string }

export interface Correlation {
  correlation_id: string;
  action_ref: string;
  issued_at: string;
  time_anchor?: string;
  [more: string]: unknown;
}

export interface Signature { alg: "Ed25519"; key_id: string; value: string }

export interface MandateStatement {
  schema: "agentic_datacenter.mandate/2";
  principal: string;
  contracts: string[];
  issuer: string;
  issued_at_ms: number;
  expires_at_ms: number | null;
  supersedes: string | null;
  delegation: boolean;
  reason: string;
  id: string;
  signature: Signature;
}

export interface Issuer {
  name: string;
  root: boolean;
  alg: "Ed25519";
  key_id: string;
  public_key: string;
  valid_from_ms: number;
  valid_until_ms: number | null;
}

export interface MandateStatements {
  principal: string;
  statements: MandateStatement[];
  issuers: Issuer[];
  first_seen_ms: Record<string, number>;
  model?: "holdings" | "grant_bound";
}

export interface ActionAuthorization {
  schema: "agentic_datacenter.action_authorization/1";
  principal: string;
  contract_id: string;
  arguments: Record<string, Scalar>;
  signer: string;
  issued_at_ms: number;
  expires_at_ms: number;
  reason: string;
  id: string;
  signature: Signature;
}

export interface ActionAuthorizations {
  principal: string;
  authorizations: ActionAuthorization[];
  signers: { name: string; alg: "Ed25519"; key_id: string; public_key: string }[];
  used: string[];
}

export interface EvaluateRequest {
  schema: "agentic_datacenter.gate.http/1";
  session: string;
  tool_call?: Record<string, unknown>;
  proposal: Proposal;
  premises: Premises;
  actor: Actor;
  mandate?: Record<string, unknown>;
  mandate_statements?: MandateStatements;
  action_authorizations?: ActionAuthorizations;
  correlation?: Correlation;
  context?: Record<string, unknown>;
}

export interface EvaluateAnswer {
  schema: "agentic_datacenter.gate.http/1";
  verdict: Verdict | string;
  reasons: string[];
  required_approvers?: number;
  escalated?: boolean;
  decision_id?: string;
  reason_codes?: ReasonCode[];
  reason_details?: { authority?: "never_held" | "ended" | "unbound" | "action_not_authorized" };
  authority_holds?: boolean;
  receipt?: Record<string, unknown>;
}

export interface OutcomeRequest {
  schema: "agentic_datacenter.gate.http/1";
  session: string;
  decision_ref: string;
  status: string;
  detail: string;
  correlation_id: string | null;
  action_ref: string | null;
  proposal_id: string;
  verdict: Verdict;
}

export type Envelope =
  | { endpoint: "/evaluate"; request: EvaluateRequest }
  | { endpoint: "/outcome"; request: OutcomeRequest };
