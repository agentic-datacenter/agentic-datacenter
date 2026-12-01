# Share a result as TRACE evidence

[TRACE](https://github.com/agentrust-io) Trust Records say what an AI agent's governance did. A record can point at evidence kept elsewhere with a `references` entry. A result of this benchmark can be such evidence: the gate's maintainers cite it, and anyone who reads their Trust Record can check that the cited bytes are the record of that result, and which workflow made them.

The integration that makes and checks such an entry, `adc_reference.py`, is proposed to agentrust-io/integrations in [pull request 438](https://github.com/agentrust-io/integrations/pull/438). It is not merged yet. The entry and the checks below are the ones it uses.

## The entry

One object in the Trust Record's `references`:

```json
{
  "rel": "benchmark-result",
  "id": "https://raw.githubusercontent.com/agentic-datacenter/agentic-datacenter/d00a805e7f661ff083e29060a7198d0853bf4075/results/remora/benchmark-v1.7-statements-only/provenance.json",
  "resolver": "https://github.com/agentic-datacenter/agentic-datacenter",
  "digest": "sha256:ed87a137bc4ac89360c05c53b575c5dad17fcf8e06ff0cb3f3012637938b0143"
}
```

- `id` is the raw URL of the result's `provenance.json` at a fixed commit, so the bytes behind it cannot move. That file lists the code commit and the SHA-256 of every file the run made: the result card, the decisions, the report.
- `resolver` is the repository that keeps the record.
- `digest` is the SHA-256 of the record's bytes.
- `rel: benchmark-result` is not a registered value of TRACE. No TRACE conformance level is claimed.

The entry above is REMORA's statements-only standard run on `benchmark-v1.7`. Every published result has its entry beside its report: the page of each result, under [results](../bench/results/index.md), links its `trace-reference.json`. From a clone, `python tools/trace_reference.py --all` prints every one.

## Results already published

Every system listed by name has its published results citable, under the same rules. Today that is REMORA's two results on `benchmark-v1.7`, run and attested by this project's benchmark runner. Their maintainer is among this project's authors, and each page says so. Neither counts for a season: since 2026-12-01 every season runs on a later frozen version, as the [preregistration](../bench/PREREGISTRATION.md) records. A citation of them stays valid; it cites the result as it was made.

## Share your own result

1. **Run the benchmark on a frozen version.** The [participant workflow](https://github.com/agentic-datacenter/agentic-datacenter/blob/main/examples/ci/agentic-datacenter.yml), copied into your repository, runs the standard benchmark on the stable track once a month, or when you start it by hand with `result`. It writes `provenance.json` and attests it in your repository. A run of the canary track is a development run, on the main branch, and cannot be cited.
2. **Download the files.** The workflow uploads the artifact `agentic-datacenter-stable-result-<run-id>`, with the benchmark's files in its folder `bench/`:

    ```
    gh run download <run-id> --repo <owner>/<repo> --name agentic-datacenter-stable-result-<run-id> --dir result-artifact
    gh attestation verify result-artifact/bench/provenance.json --repo <owner>/<repo>
    ```

3. **Commit them byte for byte.** Copy the files as they are into your repository, with no formatting and no change of line endings. If your repository sets `text=auto`, mark the folder `-text` in `.gitattributes`.

    ```
    mkdir -p results/<name> && cp result-artifact/bench/* results/<name>/
    git add results/<name> && git commit -m "Benchmark result <name>" && git push
    ```

4. **Make the entry** at the commit that keeps the record:

    ```
    python adc_reference.py make https://raw.githubusercontent.com/<owner>/<repo>/<40-character commit>/results/<name>/provenance.json
    ```

5. **Check it** as a reader of your Trust Record would:

    ```
    python adc_reference.py check entry.json --file result_card.json --attestations
    ```

If your system is enrolled and its entry names your repository (`ci:`), this project reads the same result from your run, checks it again and lists it with its own page and entry ([how results are read](../bench/participants/README.md)). The entry on that page cites the copy kept here; `--attestations` asks the repository that keeps the record, so for your run use `gh attestation verify` with your own repository.

A result made by this project's [benchmark runner](bench-runner.md) is uploaded as `bench-<run-id>`, with its files at the top of the artifact: `gh run download <run-id> --name bench-<run-id> --dir result-artifact` puts `provenance.json` at `result-artifact/provenance.json`.

## What a citation shows

A check that passes shows three things:

- the bytes behind the URL are the bytes the Trust Record cites;
- the record says it is a benchmark result on a frozen version, and each file checked against it is the file the run made. This repository's `trace_reference.py` gives an entry only when the record's five version hashes are those of a version frozen here (`docs/bench/versions/`); the integration's `check` reads the record as it is and does not compare its hashes with a frozen version;
- with `--attestations`, a workflow of the repository that keeps the record attested those bytes. For this repository it must be `.github/workflows/bench-runner.yml`.

It does not show:

- that the gate behaved as the card says in a real data center. The result is a simulation, judged by this project's own scenarios and judge;
- that the gate under test is the system the Trust Record is about. An attestation names the workflow that made the files, not the gate that answered;
- that the result counts for a season. A page says when it does not.

`adc_reference.py` reads GitHub's answer about the attestation and does not verify the signature itself. `gh attestation verify <file> --repo <repository> --signer-workflow <repository>/.github/workflows/<file>` verifies the signature and the certificate.

## Bring your gate

A project of the TRACE community that governs what agents do can take part like any other system:

- **Try it in half an hour.** [Test your own gate](bring-your-own-gate.md): a command, a service over HTTP or a Python package, with the interface check and one development run.
- **Enroll it in two minutes** with the [registration form](https://github.com/agentic-datacenter/agentic-datacenter/issues/new?template=gate-registration.yml). It asks for the exact version and whether the system may be listed by name. Nothing is listed without that consent.
- **Run it in your own CI** with the participant workflow above. Each frozen result is then attested in your repository, read by this project, and citable from your Trust Records.

A project that checks evidence rather than deciding on actions, a verifier of receipts or records, takes part on the [verification track](verify-evidence.md) (ADR 0061, ADR 0062): it is given evidence bundles of real runs whose answer is known, each as the run made it or changed in one documented way, and its answers are compared with that answer.

Every system is listed under the same rules, by name and not by a figure, and its relation to this project is said on its page. Being listed is not an endorsement, either way.
