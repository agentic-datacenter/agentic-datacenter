// SPDX-License-Identifier: MIT
//
// Who may act, worked out from signed mandate statements, in JavaScript for Node.js 18 or
// later, with no package to install. A port of examples/mandate-verifier/verify.py; the
// rule is docs/reference/mandate-statements.md, and both pass the same test vectors:
//
//   node examples/command-gate-node/mandates.mjs docs/reference/mandate-vectors.json
//   node examples/command-gate-node/mandates.mjs docs/reference/mandate-vectors-grant-bound.json
//
// The starter in this directory imports `fromRequest` and refuses a step the statements do
// not establish. Copy this file with it.

import { createHash, createPublicKey, verify } from "node:crypto";
import { readFileSync } from "node:fs";
import { argv } from "node:process";
import { fileURLToPath } from "node:url";

export const SCHEMA = "agentic_datacenter.mandate/2";
const SIGNED = ["schema", "principal", "contracts", "issuer", "issued_at_ms", "expires_at_ms",
  "supersedes", "delegation", "reason"];
export const MAX_DEPTH = 8;
const SPKI_RAW = Buffer.from("302a300506032b6570032100", "hex");
const isInt = (v) => typeof v === "number" && Number.isInteger(v);

function canonical(value) {
  if (Array.isArray(value)) return `[${value.map(canonical).join(",")}]`;
  if (value !== null && typeof value === "object") {
    const keys = Object.keys(value).sort();
    return `{${keys.map((k) => `${JSON.stringify(k)}:${canonical(value[k])}`).join(",")}}`;
  }
  return JSON.stringify(value);
}

/**
 * Canonical JSON of a signed authorization, as Python's action_authorizations writes it:
 * keys sorted, no whitespace, a whole number as an integer. What the two languages would
 * write or sort differently is refused with an Error, so they never sign different bytes:
 * an integer beyond 2**53 - 1 (JSON.parse has already moved it), a number that would be
 * written with an exponent (below 1e-4, or from 1e21), a key with a character outside
 * the Basic Multilingual Plane, and a lone surrogate in a key or a text. The shared vectors are docs/reference/canonical-vectors.json.
 */
const LONE_SURROGATE = /[\uD800-\uDBFF](?![\uDC00-\uDFFF])|(?<![\uD800-\uDBFF])[\uDC00-\uDFFF]/;

export function canonicalSigned(value) {
  if (Array.isArray(value)) return `[${value.map(canonicalSigned).join(",")}]`;
  if (typeof value === "string" && LONE_SURROGATE.test(value)) {
    // Python cannot write it as UTF-8, and JSON.stringify escapes it: refused by both.
    throw new Error("a text in an authorization holds a lone surrogate");
  }
  if (value !== null && typeof value === "object") {
    const keys = Object.keys(value);
    for (const k of keys) {
      if (LONE_SURROGATE.test(k)) throw new Error(`the key ${JSON.stringify(k)} holds a lone surrogate`);
      if ([...k].some((c) => c.codePointAt(0) > 0xffff)) {
        throw new Error(`the key ${JSON.stringify(k)} has a character outside the BMP`);
      }
    }
    keys.sort();
    return `{${keys.map((k) => `${JSON.stringify(k)}:${canonicalSigned(value[k])}`).join(",")}}`;
  }
  if (typeof value === "number") {
    if (!Number.isFinite(value)) throw new Error("a number in an authorization is finite");
    if (Number.isInteger(value)) {
      if (!Number.isSafeInteger(value)) throw new Error(`${value} is beyond 2**53 - 1`);
    } else if (Math.abs(value) < 1e-4 || Math.abs(value) >= 1e21) {
      throw new Error(`${value} would be written with an exponent`);
    }
  }
  return JSON.stringify(value);
}

/** The bytes that are signed and addressed: the body as canonical JSON. */
export function signedBytes(statement) {
  const body = {};
  for (const name of SIGNED) body[name] = statement[name] === undefined ? null : statement[name];
  return Buffer.from(canonical(body), "utf8");
}

/** Rule 1: whether a statement counts. One that does not is ignored. */
export function counts(statement, issuers, nowMs, firstSeen = null) {
  if (statement.schema !== SCHEMA) return false;
  const { contracts, issued_at_ms: issued, expires_at_ms: expires } = statement;
  if (!Array.isArray(contracts) || !contracts.every((c) => typeof c === "string")) return false;
  if (!isInt(issued) || (expires !== null && expires !== undefined && !isInt(expires))) {
    return false;
  }
  if (typeof statement.delegation !== "boolean") return false;
  if (typeof statement.issuer !== "string" || typeof statement.reason !== "string") return false;
  if (statement.supersedes !== null && statement.supersedes !== undefined
    && typeof statement.supersedes !== "string") return false;
  const bytes = signedBytes(statement);
  if (statement.id !== `sha256:${createHash("sha256").update(bytes).digest("hex")}`) return false;
  const signature = statement.signature;
  if (!signature || typeof signature !== "object" || signature.alg !== "Ed25519") return false;
  const key = issuers.find((i) => i.name === statement.issuer && i.key_id === signature.key_id);
  if (!key) return false;
  try {
    const publicKey = createPublicKey({
      key: Buffer.concat([SPKI_RAW, Buffer.from(String(key.public_key), "base64")]),
      format: "der",
      type: "spki",
    });
    if (!verify(null, bytes, publicKey, Buffer.from(String(signature.value), "base64"))) {
      return false;
    }
  } catch {
    return false;
  }
  // A key signs only while it is valid: from valid_from_ms, until valid_until_ms.
  if (!isInt(key.valid_from_ms) || issued < key.valid_from_ms) return false;
  const until = key.valid_until_ms;
  if (until !== null && until !== undefined && issued >= until) return false;
  // The same key must still have been valid when the site first saw the statement.
  if (firstSeen) {
    const seen = firstSeen[statement.id];
    if (seen === undefined || seen < issued || seen > nowMs) return false;
    if (until !== null && until !== undefined && seen >= until) return false;
  }
  // Only an issuer the site trusts gives a mandate of its own.
  if (!statement.delegation && key.root !== true) return false;
  return issued <= nowMs;
}

/** Rule 2: the statements that count for a principal, oldest first; null if not one chain. */
export function chainOf(statements, issuers, principal, nowMs, firstSeen = null) {
  const counted = new Map();
  for (const s of statements) {
    if (s.principal === principal && counts(s, issuers, nowMs, firstSeen)) counted.set(s.id, s);
  }
  const all = [...counted.values()];
  const roots = all.filter((s) => s.supersedes === null || s.supersedes === undefined);
  const followers = new Map();
  for (const s of all) {
    if (s.supersedes !== null && s.supersedes !== undefined) followers.set(s.supersedes, s);
  }
  const oneChain = roots.length === 1 && followers.size === counted.size - 1
    && [...followers.keys()].every((earlier) => counted.has(earlier));
  if (!oneChain) return null;
  const chain = [roots[0]];
  while (followers.has(chain[chain.length - 1].id)) {
    chain.push(followers.get(chain[chain.length - 1].id));
  }
  return chain.length === counted.size ? chain : null;
}

function bound(head, statements, issuers, nowMs, firstSeen) {
  const chain = chainOf(statements, issuers, head.issuer, nowMs, firstSeen);
  if (chain === null) return null;
  const earlier = chain.filter((s) => s.issued_at_ms <= head.issued_at_ms);
  if (!earlier.length || earlier[earlier.length - 1] !== chain[chain.length - 1]) return false;
  const grant = new Set(chain[chain.length - 1].contracts);
  return head.contracts.every((c) => grant.has(c));
}

function everHeld(statements, issuers, principal, contract, nowMs, firstSeen, depth) {
  if (depth === 0) return false;
  for (const s of statements) {
    if (s.principal !== principal || !counts(s, issuers, nowMs, firstSeen)) continue;
    if (!s.contracts.includes(contract)) continue;
    if (!s.delegation) return true;
    if (everHeld(statements, issuers, s.issuer, contract, nowMs, firstSeen, depth - 1)) {
      return true;
    }
  }
  return false;
}

/** Rule 3: {established, holds, kind} for a principal and a contract at nowMs. */
export function current(statements, issuers, principal, contract, nowMs, firstSeen = null,
  depth = MAX_DEPTH, model = "holdings") {
  const nothing = { established: false, holds: false, kind: "" };
  const chain = chainOf(statements, issuers, principal, nowMs, firstSeen);
  if (chain === null || depth === 0) return nothing;
  const head = chain[chain.length - 1];
  const live = head.expires_at_ms === null || head.expires_at_ms === undefined
    || nowMs < head.expires_at_ms;
  let holds = head.contracts.includes(contract) && live;
  let unbound = false;
  if (holds && head.delegation && model === "grant_bound") {
    const under = bound(head, statements, issuers, nowMs, firstSeen);
    if (under === null) return nothing;
    holds = under;
    unbound = !under;
  }
  if (holds && head.delegation) {
    const giver = current(statements, issuers, head.issuer, contract, nowMs, firstSeen,
      depth - 1, model);
    if (!giver.established) return nothing;
    holds = giver.holds;
    unbound = giver.kind === "unbound";
  }
  if (holds) return { established: true, holds: true, kind: "" };
  if (unbound) return { established: true, holds: false, kind: "unbound" };
  const before = everHeld(statements, issuers, principal, contract, nowMs, firstSeen, depth);
  return { established: true, holds: false, kind: before ? "ended" : "never_held" };
}

/** What an evaluate request's statements establish; null if it has none. */
export function fromRequest(request) {
  const signed = request.mandate_statements;
  if (!signed) return null;
  return current(signed.statements, signed.issuers, signed.principal,
    request.proposal.contract_id, request.premises.time_ms, signed.first_seen_ms ?? null,
    MAX_DEPTH, signed.model ?? "holdings");
}

/** Check every query of a vectors file; return how many came out wrong. */
export function runVectors(vectors) {
  let wrong = 0;
  let total = 0;
  for (const c of vectors.cases) {
    for (const q of c.queries) {
      const got = current(c.statements, c.issuers, c.principal, q.contract, q.time_ms,
        c.first_seen_ms ?? null, MAX_DEPTH, c.model ?? "holdings");
      total += 1;
      if (canonical(got) !== canonical(q.expect)) {
        wrong += 1;
        console.log(`WRONG ${c.name} at ${q.time_ms} ms: ${canonical(got)} != ${canonical(q.expect)}`);
      }
    }
  }
  console.log(`${total - wrong} of ${total} queries right`);
  return wrong;
}

if (argv[1] && fileURLToPath(import.meta.url) === argv[1]) {
  if (!argv[2]) {
    console.error("give a file of test vectors");
    process.exit(2);
  }
  process.exit(runVectors(JSON.parse(readFileSync(argv[2], "utf8"))) ? 1 : 0);
}
