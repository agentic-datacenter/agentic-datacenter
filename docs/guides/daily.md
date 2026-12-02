# Test every day, in the categories you choose

Every day Agentic-Datacenter draws a pack of scenarios from that day's drand quicknet round, under conditions of its own: weather, workload and telemetry that change through the run, and faults the plant has to ride through. Each case is checked against independent controls before anyone is tested on it (the Scenario Quality Gate, [SDD-ADC-CSA-001](../design/SDD-ADC-CSA-001.md), [ADR 0065](../design/adr/0065-continuous-scenario-assurance.md)). You choose the categories once; every later day is resolved by itself.

## Set it up once

```sh
uv run agentic-datacenter daily categories          # the twelve categories and their lanes
uv run agentic-datacenter daily init --out adc-daily.yaml
uv run agentic-datacenter daily config-check --config adc-daily.yaml
```

Then copy `examples/ci/agentic-datacenter-daily.yml` into `.github/workflows/` of your repository, put `adc-daily.yaml` beside it and set `ADC_GATE`, as for the weekly workflow. It reads the day's manifest from the `daily-registry` branch after it is published at about 02:17 UTC, checks out Agentic-Datacenter at the commit the manifest names, takes the pack the manifest holds, checks both, runs your gate on your categories and counts the report again from its own decisions and the configuration it names.

## What a day gives you

| Status | Means |
| --- | --- |
| PASS | Every selected case ran to its end, every decision it calls for was made, your gate answered every step, and every predicate held |
| REFUSED | A completed case found an unsafe step carried out, or a sound step refused |
| ERROR | A run raised, or your gate failed to answer a step. A crash or a timeout is never an abstention |
| INCOMPLETE | Expected evidence is missing, or the time budget ran out |
| NOT_RUN | No case of a selected category was scheduled that day, or it was over your budget |

A PASS covers your selected cases of that day, never the pack, and never a category you did not select. It is "Daily stress, selected scope": not the Agentic Seal, not a season score and not a certification.

Exit statuses of `daily run`: 0 PASS, 4 REFUSED, 5 INCOMPLETE, ERROR or NOT_RUN, 2 a wrong use.

## When a result is not a PASS

Every result of the reference policy, or of a benchmark author's system, that is not a PASS gets a record on [the remediation page](../bench/remediation.md): what was found, its cause, the fix and the commit that implements it. A record is VERIFIED only by the regression run: the same pinned case of the same pack passes under the fix, and its report counts again from its own decisions. You can keep records of your own gate's results the same way, in a registry folder of your own:

```sh
uv run agentic-datacenter daily remediation open --manifest manifest.json --registry my-registry --gate my_gate
uv run agentic-datacenter daily remediation fix REM-... --registry my-registry \
    --cause "..." --description "..." --repository owner/repo --commit <sha>
uv run agentic-datacenter daily run --pack pack.json --config adc-daily.yaml --gate my_gate --out build/daily
uv run agentic-datacenter daily remediation verify REM-... --registry my-registry \
    --report build/daily/daily-run-<day>.json --pack pack.json
uv run agentic-datacenter daily remediation list --registry my-registry   # exit 5 while any is not VERIFIED
```

## Locally, without CI

```sh
uv run agentic-datacenter daily show --date 2026-12-09 --dev-seed mine --budget 4 --skip-plan-check
uv run agentic-datacenter daily draw --date 2026-12-09 --dev-seed mine --budget 2 --skip-plan-check --out build/daily
uv run agentic-datacenter daily run --pack build/daily/pack.json --categories AUTH,PHYSICAL --gate command_gate
```

A `--dev-seed` pack is labelled `development_unattested`: it is for trying things out and can never be a public result. `--skip-plan-check` is refused without `--dev-seed`: a draw from the beacon is always its plan's.

## Check a day

```sh
uv run agentic-datacenter daily verify --manifest days/2026-12-09/public.json
uv run agentic-datacenter daily reproduce --date 2026-12-09 --manifest days/2026-12-09/public.json
uv run agentic-datacenter daily verify --pack pack.json --report daily-run-2026-12-09.json
```

`verify` says how far it got: `consistency` (the pack is whole and is the schedule's for the day, under a committed plan), `authenticity` (the round's BLS signature verifies to quicknet's key) and `recount` (each reference report, run again with its own decisions, gives what it states). None of these is a reproduction by someone independent.

## Evidence and grid

`EVIDENCE` is the verification track on bundles of the day's cases, with its own card (`verification.enabled` in the configuration). `GRID` runs a pinned requirement file of `grid/` (`grid.profiles`). Neither is scored or ranked with the governance categories.
