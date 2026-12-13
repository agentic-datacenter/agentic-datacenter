# Expectations: VATE `recovery-comparison` at main@1b4778d

Made by `tools/vate_expectations.py derive`. These are Agentic-Datacenter's expectations for
VATE's [`recovery-comparison`](https://github.com/Poke-nushi/Verifiable-Agent-Trust-Envelope/tree/1b4778d3752c56dc0e4ef4e1bc8f1b5877f40c09/reference/runtime-key-recovery/fixtures/recovery-comparison)
corpus: what a reader that verifies both ES256 and ML-DSA-65 must report for each case.

**This package holds no result.** The corpus asks a recipient to choose its expectations before
running a reader, so that a later run means something. Choosing is what this commit does. A
result belongs in a later commit, whose parent chain must contain this one; a result commit that
is not a descendant of its expectations proves nothing, and the check that enforces that is the
point of keeping them apart.

## What was derived, and from what

The tool reads the published fixture bytes and imports nothing from VATE. Per case it recomputes:

| Derived | From |
| --- | --- |
| journal integrity | the SHA-256 of the covered lines, against both retained checkpoints |
| `first_receipt_sha256` | the admission receipt's own bytes, cross-checked against the recorded digest |
| `old_revocation_sha256` | the approved revocation, bound to a status original present in the inputs |
| `old_key_algorithm`, `replacement_algorithm` | the SubjectPublicKeyInfo OIDs of the two keys |
| `operation_generation` | which of the two keys signed the accepted submission |
| `operation_outcome` | whether an effect record immediately follows the acceptance |
| `effect_records`, `acceptance_count` | the covered events |
| the two swapped-input controls | the contradiction each one carries |

`wrong-checkpoint` is contradicted because its checkpoint names a different receiver selection,
and `wrong-migration-export` because the supplied export is not the one the journal opened with.
Both are reached before any signature would be, which is why they stay decidable for a reader
that cannot verify ML-DSA-65 at all.

The derived digests agree with the corpus's own `mapping.json` in all nine comparable fields
(`first_receipt_sha256`, `revocation_sha256` and `operation_sha256` across `cutover`, `refused`
and `accepted-unknown`). `--compare` prints that comparison; it is a reported finding, not an
input to the derivation.

## What this does not establish

No signature was verified here, and no reader has been run against these expectations. The
package says what a conforming reader must find, not that any reader finds it. Nothing in it is
a verdict on VATE or on PR #178.

It is also not a blind derivation: the corpus author's `expected-supported.json` had already
been read in the session that produced this package. The tool does not consult it, and the
agreement above was found after the fact, but the ordering that would make this independent
evidence was not available. `manifest.json` records that in `independence.disclosure`. A fresh
derivation by someone who has not seen that file would carry weight this one does not.

## One thing worth knowing before implementing a reader

Status originals are digested differently on the two surfaces the corpus publishes. In a
recovery journal, `input.status` is digested as the ASCII text it is stored as. In a migration
export, the original in `events[].body.raw` is stored Base64-encoded and its digest is over the
**decoded** bytes. The corpus README says only that the digests come from "the corresponding
original bytes". Deriving `cutover` wrongly on this point looks exactly like a corpus defect —
an approved revocation that names no original anywhere in the inputs — and is not one.
