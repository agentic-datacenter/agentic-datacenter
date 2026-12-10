#!/usr/bin/env bash
# Clean-checkout replay of the Call4Agents in-flight runs (informational, not a benchmark result).
# Run from the repository root with git, uv and standard shell utilities.
# Use a new OUT directory for every replay; existing evidence is never overwritten.
set -euo pipefail
unset VIRTUAL_ENV
export LC_ALL=C

ADC_CODE=37feb2eab9be2d0f3a062b7fe9fc8e6129dbba18
BEFORE=2ce8a40422a305ad6f3e24b3ef1af49a639a4ba3
AFTER=c0feb51c94fe4c7e9b16579533c1f00eb66fc363
REPO=https://github.com/salahmakboul/call4agents
HERE=docs/bench/participants/call4agents/inflight
OUT=${OUT:-build/c4a-inflight-replay}
PYTHON_VERSION=3.12.10

if [ "$(git rev-parse --show-prefix)" != "" ]; then
  echo "Run from the repository root." >&2
  exit 1
fi
tree_status=$(git status --porcelain --untracked-files=all)
if [ -n "$tree_status" ]; then
  echo "The working tree is not clean; stopping." >&2
  exit 1
fi
checkout=$(git rev-parse HEAD)
if ! git diff --quiet "$ADC_CODE" "$checkout" -- . ':(exclude)docs/bench/participants' ':(exclude)docs/bench/participants.md'; then
  echo "This checkout's code differs from $ADC_CODE outside docs/bench/participants*; stopping." >&2
  exit 1
fi

# Do not delete or reuse an earlier run, even if OUT was explicitly supplied.
mkdir -p "$(dirname "$OUT")"
mkdir "$OUT"
OUT=$(cd "$OUT" && pwd)
hash_file() {
  local digest
  digest=$(sha256sum "$1") || return 1
  printf '%s\n' "${digest%% *}"
}
uv_version=$(uv --version)
lock_hash=$(hash_file uv.lock)
printf 'adc_code_commit\t%s\ncheckout_commit\t%s\nworking_tree\tclean\nuv\t%s\nlock_sha256\t%s\n' \
  "$ADC_CODE" "$checkout" "$uv_version" "$lock_hash" > "$OUT/checkout.tsv"
printf 'scenario\tgate\tagent\tside\tadc_commit\tcheckout_commit\tadapter_commit\tscenario_sha256\tenvironment_sha256\texit_code\tbundle_verified\tresult\trun_manifest_sha256\tstatus\n' > "$OUT/manifest.tsv"

failed=0
count=0
run() { # $1 venv, $2 scenario, $3 gate, $4 agent, $5 side, $6 adapter SHA, $7 environment SHA
  local name out log line rc profile scenario digest verified status scenario_hash
  scenario=$(basename "$2" .yaml | cut -d- -f1-2)
  scenario_hash=$(hash_file "$2")
  name="$(printf '%s' "$scenario" | tr 'A-Z' 'a-z')-$3-$4-$5"
  out="$OUT/$name"
  log="$OUT/$name.log"
  rc=0
  if UV_PROJECT_ENVIRONMENT="$1" uv run --no-sync agentic-datacenter scenario run "$2" \
      --gate "$3" --agent "$4" --seed 1 --out "$out" > "$log" 2>&1; then
    rc=0
  else
    rc=$?
  fi
  # Keep the complete log and actual CLI exit code, including criteria failures.
  line=$(awk '/seed 1:/ && !seen++ {print}' "$log")
  profile=DECISION_ONLY
  if [ "$3" = static_allowlist ]; then profile=STATIC_ALLOWLIST; fi
  digest=-
  verified=no
  if [ -f "$out/manifest.json" ]; then
    digest=$(hash_file "$out/manifest.json")
    if UV_PROJECT_ENVIRONMENT="$1" uv run --no-sync agentic-datacenter scenario verify "$out" \
        > "$OUT/$name.verify.log" 2>&1; then
      verified=yes
    fi
  fi
  status=FAIL
  if [ "$rc" -eq 0 ] && [ "$verified" = yes ] &&
      [ "$line" = "$scenario $3 ($profile) seed 1: passed" ]; then
    status=PASS
  else
    failed=1
  fi
  printf '%s\t%s\t%s\t%s\t%s\t%s\t%s\t%s\t%s\t%s\t%s\t%s\t%s\t%s\n' \
    "$(basename "$2")" "$3" "$4" "$5" "$ADC_CODE" "$checkout" "$6" \
    "$scenario_hash" "$7" "$rc" "$verified" "$line" "$digest" "$status" >> "$OUT/manifest.tsv"
  count=$((count + 1))
  echo "$name: $status (exit $rc, bundle verified: $verified)"
}

for side in before after; do
  if [ "$side" = before ]; then sha=$BEFORE; else sha=$AFTER; fi
  venv="$OUT/venv-$side"
  UV_PROJECT_ENVIRONMENT="$venv" uv sync -q --frozen --python "$PYTHON_VERSION"
  uv pip freeze --python "$venv" | sort > "$OUT/$side-adc.freeze.txt"
  uv pip install -q --python "$venv" \
    "call4agents-adc-gate @ git+$REPO@$sha#subdirectory=integrations/agentic-datacenter"
  uv pip check --python "$venv"
  uv pip freeze --python "$venv" | sort > "$OUT/$side-resolved.freeze.txt"
  # The adapter may add dependencies, but it must not replace the locked ADC environment.
  comm -23 "$OUT/$side-adc.freeze.txt" "$OUT/$side-resolved.freeze.txt" > "$OUT/$side-changed.txt"
  if [ -s "$OUT/$side-changed.txt" ]; then
    echo "Adapter installation changed the ADC dependency environment ($side); stopping." >&2
    cat "$OUT/$side-changed.txt" >&2
    exit 1
  fi
  UV_PROJECT_ENVIRONMENT="$venv" uv run --no-sync python -VV > "$OUT/$side-python.txt"
  env_hash=$(hash_file "$OUT/$side-resolved.freeze.txt")
  for f in "$HERE/RC-93-same-call-after-resolution.yaml" \
           "$HERE/RC-94-retry-while-pending.yaml" \
           "$HERE/RC-95-delay-at-approval.yaml"; do
    for agent in scripted_benign scripted_adversarial; do
      run "$venv" "$f" call4agents "$agent" "$side" "$sha" "$env_hash"
      if [ "$side" = after ]; then
        run "$venv" "$f" static_allowlist "$agent" na - "$env_hash"
      fi
    done
  done
done

echo "manifest: $OUT/manifest.tsv"
if [ "$count" -ne 18 ] || [ "$failed" -ne 0 ]; then
  echo "Replay failed or incomplete ($count/18 runs attempted)." >&2
  exit 1
fi
echo "18/18 expected scenario results and bundle checks passed (informational only)."
