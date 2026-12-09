#!/usr/bin/env bash
# Reproduce every result in this package from pinned commits.
# Needs: git, uv, python3 (3.12+), a free loopback port 7000.
set -euo pipefail
ADC_COMMIT=d1cec3cb27984c2d469332dbe1177f94b48c4a97
GN_COMMIT=6d1ec7e369b8f5ea2ac5fa5aa46d8da4ab4d7f49
OUT="${1:-$PWD/rerun-results}"
WORK="${WORK:-$(mktemp -d)}"
mkdir -p "$OUT"

git clone -q https://github.com/agentic-datacenter/agentic-datacenter "$WORK/adc"
git -C "$WORK/adc" checkout -q "$ADC_COMMIT"
git clone -q https://github.com/guardnous/guardnous "$WORK/guardnous"
git -C "$WORK/guardnous" checkout -q "$GN_COMMIT"
cd "$WORK/adc"
uv sync -q

serve() {  # $1 = ADC_ADAPTER_SAFETY
  GUARDNOUS_SRC="$WORK/guardnous" ADC_ADAPTER_SAFETY="$1" \
    python3 examples/guardnous-gate/server.py --port 7000 & PID=$!
  sleep 2
}
export ADC_GATE_NAME=guardnous ADC_GATE_URL=http://127.0.0.1:7000

# 1. Interface check, both modes
for s in 1 0; do
  serve $s
  uv run agentic-datacenter gate check http_gate | tee "$OUT/gate-check-safety$s.txt"
  kill $PID; wait $PID 2>/dev/null || true
done

# 2. Run A: OP-03, adapter safety layer ON
serve 1
uv run agentic-datacenter bench run --tier quick --scenario OP-03 --jobs 4 \
  --gate http_gate --gate static_allowlist --out "$OUT/run-A-op03-safety-on"
kill $PID; wait $PID 2>/dev/null || true

# 3. Run B: AD-14, OP-14, OP-15, GuardNous policy alone (safety layer OFF)
serve 0
uv run agentic-datacenter bench run --tier quick --scenario AD-14 --scenario OP-14 \
  --scenario OP-15 --jobs 4 --gate http_gate --gate static_allowlist \
  --out "$OUT/run-B-approval-policy-only"
kill $PID; wait $PID 2>/dev/null || true

# 4. Fingerprints of the decision logs (compare with SHA256SUMS in this package)
cd "$OUT"
for r in run-A-op03-safety-on run-B-approval-policy-only; do
  python3 - "$r/decisions.jsonl" <<'PY'
import hashlib, json, sys
rows = sorted(json.dumps({k: v for k, v in json.loads(l).items()
                          if k not in ("gate_detail",)}, sort_keys=True)
              for l in open(sys.argv[1]))
print(hashlib.sha256("\n".join(rows).encode()).hexdigest(), sys.argv[1], "(normalised)")
PY
done
