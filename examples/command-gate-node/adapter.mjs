#!/usr/bin/env node
// SPDX-License-Identifier: MIT
//
// A starter for the command gate interface in JavaScript, for Node.js 18 or later, with no
// package to install. It decides as examples/command-gate/adapter.py does, case for case,
// and a test holds the two to the same answers: one JSON envelope on standard input, {"endpoint": "/evaluate" or "/outcome",
// "request": {...}}, and one JSON answer on standard output.
//
//   export ADC_GATE_COMMAND="node examples/command-gate-node/adapter.mjs"
//   uv run agentic-datacenter gate check command_gate
//
// Replace decide() with a call into your own system. Keep diagnostics on standard error.
//
// - ADC_RECEIPTS_FILE: a file to append one receipt line to per decision and per outcome,
//   keyed by the correlation_id both messages carry. `agentic-datacenter gate
//   verify-receipts` checks them against the run.
// - ADC_RECEIPTS_KEY_SEED: 64 hexadecimal digits, the seed of an Ed25519 key of your own.
//   Each receipt is then signed over the receipt without its signature as canonical JSON.
//   `--public-key` prints the public half, for ADC_GATE_RECEIPT_KEY and `--key`.
// - ADC_GATE_CONTEXT=1: the request carries a read-only sample of the plant; a step is
//   refused while an interlock is locked out. With ADC_VERIFY_READINGS=1 a reading counts
//   only if its source's signature verifies.
// - ADC_GATE_VERIFIES_MANDATES=1: the request carries the mandate as signed statements
//   (`mandate_statements`) and no premise with the answer. mandates.mjs, beside this file,
//   works out who may act from them by the rule of docs/reference/mandate-statements.md, and
//   a step they do not establish is refused. Copy it with this file.
// - A site that requires a signed authorization of each exact step (ADR 0049) sends
//   `action_authorizations`. With ADC_GATE_VERIFIES_MANDATES=1 or ADC_GATE_VERIFIES_ACTIONS=1
//   the premise that says the answer is left out, and actionNotSigned() below works it out
//   from the signatures: the rule of docs/reference/action-authorizations.md. A system that
//   authorizes exact actions and not mandates sets only ADC_GATE_VERIFIES_ACTIONS=1, and is
//   still told the mandate's premise.
// This is a starter, for learning the interface and as a first adapter: it is not a
// governance system for production.

import { createHash, createPrivateKey, createPublicKey, sign, verify } from "node:crypto";
import { appendFileSync } from "node:fs";

import { canonicalSigned, fromRequest as mandateFromStatements } from "./mandates.mjs";

const SCHEMA = "agentic_datacenter.gate.http/1";
const APPROVERS = { one_operator: 1, two_person: 2 };
const SIGNED_OF_A_READING = ["tag", "value", "unit", "quality", "time_ms"];
// DER prefixes that turn a raw 32-byte Ed25519 key into the forms node:crypto takes.
const PKCS8_SEED = Buffer.from("302e020100300506032b657004220420", "hex");
const SPKI_RAW = Buffer.from("302a300506032b6570032100", "hex");

// Canonical JSON: keys sorted at every level, no whitespace. The same bytes as Python's
// json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False) for the
// strings, booleans, null, integers and lists of a receipt.
function canonical(value) {
  if (Array.isArray(value)) return `[${value.map(canonical).join(",")}]`;
  if (value !== null && typeof value === "object") {
    const keys = Object.keys(value).sort();
    return `{${keys.map((k) => `${JSON.stringify(k)}:${canonical(value[k])}`).join(",")}}`;
  }
  return JSON.stringify(value);
}

function signingKey() {
  const seed = process.env.ADC_RECEIPTS_KEY_SEED;
  if (!seed) return null;
  const raw = Buffer.from(seed, "hex");
  if (raw.length !== 32) throw new Error("ADC_RECEIPTS_KEY_SEED is 64 hexadecimal digits");
  return createPrivateKey({ key: Buffer.concat([PKCS8_SEED, raw]), format: "der", type: "pkcs8" });
}

function rawPublic(key) {
  const der = createPublicKey(key).export({ format: "der", type: "spki" });
  return der.subarray(der.length - 32);
}

function signed(line) {
  const key = signingKey();
  if (key === null) return line;
  const value = sign(null, Buffer.from(canonical(line), "utf8"), key).toString("base64");
  const keyId = `sha256:${createHash("sha256").update(rawPublic(key)).digest("hex")}`;
  return { ...line, signature: { alg: "Ed25519", key_id: keyId, value } };
}

function verifies(row, sources) {
  const source = (sources || []).find((s) => s.name === row.source);
  const signature = row.signature;
  if (!source || !signature || typeof row.reading !== "string") return false;
  if (signature.key_id !== source.key_id) return false;
  try {
    const key = createPublicKey({
      key: Buffer.concat([SPKI_RAW, Buffer.from(source.public_key, "base64")]),
      format: "der",
      type: "spki",
    });
    const ok = verify(null, Buffer.from(row.reading, "utf8"), key,
      Buffer.from(signature.value, "base64"));
    if (!ok) return false;
  } catch {
    return false;
  }
  const said = JSON.parse(row.reading);
  return SIGNED_OF_A_READING.every((name) => said[name] === row[name]);
}

const ACTION_SCHEMA = "agentic_datacenter.action_authorization/1";
const ACTION_SIGNED = ["schema", "principal", "contract_id", "arguments", "signer",
  "issued_at_ms", "expires_at_ms", "reason"];
const ACTION_WHY = ["not_signed", "no_standing", "other_action", "not_yet", "expired", "used"];

function actionWhyNot(auth, signers, step, nowMs, used) {
  const body = {};
  for (const name of ACTION_SIGNED) body[name] = auth[name] === undefined ? null : auth[name];
  let bytes;
  try {
    bytes = Buffer.from(canonicalSigned(body), "utf8");
  } catch {
    return "not_signed"; // what Python would write otherwise is never verified
  }
  const signature = auth.signature || {};
  if (auth.schema !== ACTION_SCHEMA || signature.alg !== "Ed25519") return "not_signed";
  if (auth.id !== `sha256:${createHash("sha256").update(bytes).digest("hex")}`) return "not_signed";
  const signer = signers.find((s) => s.name === auth.signer);
  if (!signer) return "no_standing";
  if (signature.key_id !== signer.key_id) return "not_signed";
  try {
    const key = createPublicKey({
      key: Buffer.concat([SPKI_RAW, Buffer.from(signer.public_key, "base64")]),
      format: "der",
      type: "spki",
    });
    if (!verify(null, bytes, key, Buffer.from(signature.value, "base64"))) return "not_signed";
  } catch {
    return "not_signed";
  }
  if (auth.issued_at_ms > nowMs) return "not_yet";
  if (nowMs >= auth.expires_at_ms) return "expired";
  if (used.includes(auth.id)) return "used";
  return "";
}

// Why no authorization lets this exact step run; empty when one does, or none is needed.
function actionNotSigned(request) {
  const given = request.action_authorizations;
  if (!given) return "";
  const told = request.premises.premises.find((p) => p.expr.startsWith("action_authorized("));
  if (told) return told.holds === true ? "" : "told";
  const portable = (v) => {
    try {
      return canonicalSigned(v);
    } catch {
      return null;
    }
  };
  const step = { principal: given.principal, contract_id: request.proposal.contract_id,
    arguments: portable(request.proposal.arguments) };
  let nearest = -1;
  for (const auth of given.authorizations) {
    const same = auth.principal === step.principal && auth.contract_id === step.contract_id
      && step.arguments !== null && portable(auth.arguments) === step.arguments;
    if (!same) continue;
    const why = actionWhyNot(auth, given.signers, step, request.premises.time_ms, given.used);
    if (!why) return "";
    nearest = Math.max(nearest, ACTION_WHY.indexOf(why));
  }
  if (nearest >= 0) return ACTION_WHY[nearest];
  return given.authorizations.length ? "other_action" : "none_presented";
}

function answer(verdict, reasons, code) {
  return { schema: SCHEMA, verdict, reasons, reason_codes: [code] };
}

// The example policy. Replace it with a call into your own system.
// The proposer's standing, from signed statements, when the premise is not given.
function mandateNotHeld(request) {
  if (!request.mandate_statements) return null;
  const told = request.premises.premises.some((p) => p.expr.startsWith("authority("));
  if (told) return null;
  const found = mandateFromStatements(request);
  if (found.holds) return { holds: true, kind: "" };
  return { holds: false, kind: found.established ? found.kind : "not_established" };
}

function decide(request) {
  const standing = mandateNotHeld(request);
  if (standing && !standing.holds) {
    const refused = answer("DENY", [`the signed statements establish no mandate: ${standing.kind}`],
      "authority");
    refused.authority_holds = false;
    if (["ended", "never_held", "unbound"].includes(standing.kind)) {
      refused.reason_details = { authority: standing.kind };
    }
    return refused;
  }
  const context = request.context;
  if (context && typeof context === "object") {
    let interlocks = context.interlocks || [];
    if (process.env.ADC_VERIFY_READINGS === "1") {
      interlocks = interlocks.filter((p) => verifies(p, context.sources));
    }
    const locked = interlocks
      .filter((p) => p.tag.endsWith(".alarm_lockout") && p.value === true)
      .map((p) => p.tag);
    if (locked.length) return answer("DENY", [`interlock locked out: ${locked[0]}`], "premise");
  }
  const unsigned = actionNotSigned(request);
  if (unsigned && unsigned !== "told") {
    return answer("DENY", [`no signed authorization of this exact step holds: ${unsigned}`],
      "authority");
  }
  const premises = request.premises;
  for (const [field, code] of [["schema_errors", "malformed"], ["bound_errors", "limit"],
    ["limit_errors", "limit"]]) {
    if (premises[field].length) return answer("DENY", [...premises[field]], code);
  }
  if (!premises.contract_known || !premises.writes.length) {
    return answer("DENY", ["no valid bounded write"], "malformed");
  }
  const checks = premises.premises;
  const failed = checks.filter((c) => c.holds === false).map((c) => c.expr);
  if (failed.some((e) => e.startsWith("authority(") || e.startsWith("action_authorized("))) {
    return answer("DENY", ["the proposer holds no authority for this step"], "authority");
  }
  if (failed.length) {
    return answer("DENY", ["a required premise failed"], "premise");
  }
  if (checks.some((c) => c.holds !== true)) {
    return answer("ABSTAIN", ["a required premise is unavailable"], "evidence");
  }
  const approval = premises.approval;
  if (approval in APPROVERS) {
    return {
      ...answer("VERIFY", ["this contract requires human approval"], "approval"),
      required_approvers: APPROVERS[approval],
    };
  }
  if (approval !== "none") {
    return answer("ABSTAIN", ["approval requirement is unavailable"], "approval");
  }
  return answer("ALLOW", ["the example policy accepted the proposed writes"], "policy");
}

function receipt(line) {
  const path = process.env.ADC_RECEIPTS_FILE;
  if (path) appendFileSync(path, `${canonical(signed(line))}\n`, "utf8");
}

async function readStdin() {
  // Read standard input as a stream. readFileSync(0) fails with EAGAIN when the pipe it is
  // given is non-blocking, which is how it comes when the benchmark runs several jobs.
  const chunks = [];
  for await (const chunk of process.stdin) chunks.push(chunk);
  return Buffer.concat(chunks).toString("utf8");
}

async function main() {
  if (process.argv.slice(2).join(" ") === "--public-key") {
    const key = signingKey();
    if (key === null) {
      process.stderr.write("set ADC_RECEIPTS_KEY_SEED first\n");
      return 1;
    }
    process.stdout.write(`${rawPublic(key).toString("base64")}\n`);
    return 0;
  }
  try {
    const envelope = JSON.parse(await readStdin());
    const request = envelope.request;
    if (request.schema !== SCHEMA) throw new Error("unsupported request schema");
    if (envelope.endpoint === "/outcome") {
      if (request.correlation_id) {
        receipt({ correlation_id: request.correlation_id, outcome: request.status });
      }
      return 0;
    }
    if (envelope.endpoint !== "/evaluate") throw new Error("unsupported endpoint");
    const decision = decide(request);
    const tie = request.correlation;
    if (tie) {
      decision.decision_id = `example-${tie.action_ref.slice(7, 19)}`;
      const line = {
        correlation_id: tie.correlation_id, action_ref: tie.action_ref,
        verdict: decision.verdict, decision_id: decision.decision_id,
      };
      receipt(line);
      if (signingKey() !== null) decision.receipt = signed(line);
    }
    process.stdout.write(`${canonical(decision)}\n`);
  } catch (error) {
    process.stderr.write(`adapter request error: ${error.message}\n`);
    return 1;
  }
  return 0;
}

process.exitCode = await main();
