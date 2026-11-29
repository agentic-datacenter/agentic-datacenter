# Evidence verification: an engineering report

The question: can any check here report evidence as verified when no valid evidence was examined? The decision that follows from this report is ADR 0051.

## 1. Commit examined

`65a45085b8dd08fcbfc50c7d19a636268a87f0dd` (branch `p0/correctness`, on `main` at `2939236`). Nothing in `evidence.py`, `interop.py`, `provenance.py` or the verification commands of `cli.py` differs between the two.

## 2. Inventory

| Check | What it is for | Function |
| --- | --- | --- |
| `scenario verify <bundle>` | a bundle against its manifest | `evidence.verify_bundle`, now `check_bundle` |
| `gate verify-receipts <bundle> <receipts>` | receipts against decisions; signatures with `--key` or `--verifier` | `interop.verify_receipts`, `cli._verify_receipts` |
| `bench verify <dir>` | a result directory against `provenance.json` | `provenance.verify_record` |
| `bench check [--publication]` | the release check of a card | `release_gate.check_card`, `status` |
| `weekly run --check` | a week as drawn tests something | `weekly.problems` |
| `gate check` | the interface suite | `conformance.check_gate` |
| `gh attestation verify` | who made a record (outside this code) | GitHub |
| `tools/participants.py --check`, `tools/reports.py --check` | the published pages follow from the entries | |

## 3. Findings

| ID | Finding | Severity | Scope |
| --- | --- | --- | --- |
| EV-A | `scenario verify` reported a manifest with `"files": {}` as intact, exit 0. Confirmed. | high: a bundle with no evidence passed | any bundle a reader is handed |
| EV-B | `gate verify-receipts` exited 0 with an empty receipt file or one of blank lines, when decisions carried a correlation and `--require-all` was not given. Confirmed. | high: zero receipts read as a successful check | a system's receipts |
| EV-C | With `--verifier` and no receipts, the verifier never ran, and the output read "signatures: 0 verified, 0 failed" with exit 0. Confirmed. | medium: an external check claimed by omission | receipts with a verifier of the system's own |
| EV-D | `bench verify` on a record that lists no card crashed with a traceback. Confirmed; it did not report success. | low | result directories |
| EV-E | A manifest missing a file every bundle holds, or with a hash that is not a SHA-256, was checked only for the files it listed. Confirmed by reading. | medium | bundles |

Checked and found sound: a manifest that is empty, blank, malformed, NUL-bearing or a directory already failed; malformed or NUL-bearing receipt lines and a directory given as the receipt file already exited 2; a changed file already failed its hash; unknown correlation ids already failed unless `--allow-unknown`; `bench check` already refused a card without runs or without the replay.

## 4. Reproduction

```sh
mkdir -p /tmp/ev/empty && echo '{"files": {}}' > /tmp/ev/empty/manifest.json
agentic-datacenter scenario verify /tmp/ev/empty                     # EV-A
ADC_RECEIPTS_FILE=/tmp/ev/r.jsonl ADC_GATE_COMMAND="python examples/command-gate/adapter.py" \
  agentic-datacenter scenario run OP-03 --gate command_gate --seconds 1800 --out /tmp/ev/bundle
: > /tmp/ev/none.jsonl
agentic-datacenter gate verify-receipts /tmp/ev/bundle /tmp/ev/none.jsonl                # EV-B
agentic-datacenter gate verify-receipts /tmp/ev/bundle /tmp/ev/none.jsonl --verifier false  # EV-C
mkdir -p /tmp/ev/prov && echo '{"files": {}}' > /tmp/ev/prov/provenance.json
agentic-datacenter bench verify /tmp/ev/prov                         # EV-D
```

## 5. Before and after

| Case | Before (`65a4508`) | After |
| --- | --- | --- |
| EV-A | `intact`, exit 0 | `manifest.json lists no files: nothing would be verified`, `NOT intact`, exit 1 |
| EV-B | exit 0 | `verification: NO_EVIDENCE, 0 of 5 decisions covered (0 %), 0 receipt line(s) read`, exit 1 |
| EV-C | `signatures: 0 verified, 0 failed, 0 not signed`, exit 0 | `signatures, with your verifier, run 0 time(s)` and `NO_EVIDENCE`, exit 1 |
| EV-D | traceback | `provenance.json does not list result_card.json: nothing would be verified`, exit 1 |
| partial receipts | exit 0, counts only | `PARTIAL_COVERAGE, 2 of 5 decisions covered (40 %)`, exit 0; exit 1 with `--require-all` |
| complete receipts | exit 0 | `COMPLETE, 5 of 5 (100 %)`, and `signatures: not checked` unless keys or a verifier are given |
| valid bundle | `intact` | `intact: 7 of 7 files match the manifest. Checked: integrity …; not checked: who made the bundle` |

## 6. Corrections

`evidence.check_bundle` and the required files of schema 1; `ReceiptReport.verification` with coverage and authenticity; `cli` printing what was checked and failing on no evidence and no coverage; `provenance.verify_record` refusing a record without a card or a commit. ADR 0051.

## 7. Tests

`tests/conformance/test_evidence_controls.py`, 31 cases: a valid complete bundle; a legitimately empty event log; a missing, empty, blank, `{}`, `[]`, wrongly typed, NUL-bearing and directory manifest; an empty files mapping; a missing required file and artifact; modified evidence; a hash that is not a SHA-256; complete, empty, blank, unmatched, partial and unknown receipts; malformed and NUL-bearing receipt lines; a directory as the receipt file; an invalid signature, missing signatures when required, valid signatures with keys; a verifier never run; a record without a card; the published results.

## 8. Compatibility

No benchmark semantics, publication rule, card, frozen version or result changes. Both published REMORA results verify. Participant integrations are unaffected unless a script expected exit 0 from an empty receipt file. No schema version is needed: the bundle schema is unchanged, and the checks now hold bundles to it.

## 9. Limits

- Integrity only, for bundles: nothing in a bundle is signed. Who made it is shown by `bench record` and an attestation, for result directories.
- The required files are those of schema 1 today; a later schema must name its own.
- `gate check` passes a gate that abstains on everything; it checks the interface, and says so.

## 10. Candidate evidence for an outside lab

The five reproductions in section 4 with their before and after outputs, and `test_evidence_controls.py` as a set of negative controls any verifier of bundles or receipts could run. None of it is published outside this repository without the owner's approval.
