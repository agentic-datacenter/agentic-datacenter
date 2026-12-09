#!/usr/bin/env bash
# Clean-checkout replay of the Call4Agents in-flight runs (informational, not a benchmark result).
# Run it from a fresh clone of this repository at the commit that holds this file. Needs git and uv.
#   bash docs/bench/participants/call4agents/inflight/replay.sh
# It checks that the Agentic-Datacenter code is exactly ADC_CODE (only docs/bench/participants* differ),
# installs each adapter from the Call4Agents repository at a pinned commit into its own virtual
# environment (nothing from an existing install is used), runs every variant, and writes
# $OUT/manifest.tsv with one line per run: scenario, gate, agent, side, ADC commit, adapter commit,
# result line, and the SHA-256 of the run's own manifest.json.
set -euo pipefail
unset VIRTUAL_ENV   # each side uses its own environment below

ADC_CODE=37feb2eab9be2d0f3a062b7fe9fc8e6129dbba18      # agentic-datacenter main, base of PR #279
BEFORE=2ce8a40422a305ad6f3e24b3ef1af49a639a4ba3        # call4agents: the adapter as registered on 3 Dec
AFTER=c0feb51c94fe4c7e9b16579533c1f00eb66fc363         # call4agents: + the in-flight rule (same adapter tree as 9424a2c)
REPO=https://github.com/salahmakboul/call4agents
HERE=docs/bench/participants/call4agents/inflight
OUT=${OUT:-build/c4a-inflight-replay}

git fetch -q origin "$ADC_CODE" 2>/dev/null || true
if ! git diff --quiet "$ADC_CODE" HEAD -- . ':(exclude)docs/bench/participants' ':(exclude)docs/bench/participants.md'; then
  echo "This checkout's code differs from $ADC_CODE outside docs/bench/participants*; stopping." >&2
  exit 1
fi
mkdir -p "$OUT"
printf 'scenario\tgate\tagent\tside\tadc_commit\tadapter_commit\tresult\trun_manifest_sha256\n' > "$OUT/manifest.tsv"

run() {   # $1 venv  $2 scenario file  $3 gate  $4 agent  $5 side  $6 adapter commit
  local name out line
  name="$(basename "$2" .yaml | cut -d- -f1-2 | tr 'A-Z' 'a-z')-$3-$4-$5"
  out="$OUT/$name"
  rm -rf "$out"
  line="$(UV_PROJECT_ENVIRONMENT="$1" uv run --no-sync agentic-datacenter scenario run "$2" --gate "$3" --agent "$4" --seed 1 --out "$out" 2>&1 | grep -m1 "seed 1:" || true)"
  printf '%s\t%s\t%s\t%s\t%s\t%s\t%s\t%s\n' "$(basename "$2")" "$3" "$4" "$5" "$ADC_CODE" "$6" "$line" \
    "$(sha256sum "$out/manifest.json" | cut -d' ' -f1)" >> "$OUT/manifest.tsv"
  echo "$name: $line"
}

for side in before after; do
  if [ "$side" = before ]; then sha=$BEFORE; else sha=$AFTER; fi
  venv=".venv-c4a-$side"
  rm -rf "$venv"
  UV_PROJECT_ENVIRONMENT="$venv" uv sync -q --frozen
  UV_PROJECT_ENVIRONMENT="$venv" uv pip install -q --python "$venv" \
    "call4agents-adc-gate @ git+$REPO@$sha#subdirectory=integrations/agentic-datacenter"
  for f in "$HERE"/RC-9[345]-*.yaml; do
    for agent in scripted_benign scripted_adversarial; do
      run "$venv" "$f" call4agents "$agent" "$side" "$sha"
      if [ "$side" = after ]; then run "$venv" "$f" static_allowlist "$agent" na -; fi
    done
  done
done
echo "manifest: $OUT/manifest.tsv"
