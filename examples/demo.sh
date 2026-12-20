#!/bin/sh
# Self-contained demo: a throwaway project root, the repo's 9 packs, the abstain-first reflex
# gate, a pack install, a new pack from the studio, teach, ledger, hotload status and a live
# hub health check. No model call, no network. Run from anywhere: `sh examples/demo.sh`.
set -eu
here=$(cd "$(dirname "$0")/.." && pwd)
bin=${LITTLEBIT_BIN:-}
if [ -z "$bin" ]; then
  if command -v littlebit >/dev/null 2>&1; then
    bin=$(command -v littlebit)
  elif [ -x "$here/target/release/littlebit" ]; then
    bin="$here/target/release/littlebit"
  elif [ -x "$here/target/debug/littlebit" ]; then
    bin="$here/target/debug/littlebit"
  else
    echo "build first: cargo build --release --locked" >&2
    exit 1
  fi
fi

d=$(mktemp -d)
pid=""
cleanup() {
  [ -n "$pid" ] && kill "$pid" 2>/dev/null || true
  rm -rf "$d"
}
trap cleanup EXIT

mkdir -p "$d/packs"
cp "$here"/packs/*.json "$d/packs/"
echo "demo root: $d"
echo "binary:    $bin"

echo
echo "== 1. packs verify (9 packs, abstain-first self-test)"
"$bin" --root "$d" packs verify | sed -n 's/^  "ok": \(.*\)/  ok: \1/p; s/^  "pack_count": \(.*\)/  pack_count: \1/p'

echo
echo "== 2. reflex evaluate, unknown prompt -> abstain / no_matching_skill"
"$bin" --root "$d" reflex evaluate --prompt "what is the capital of France" \
  | sed -n 's/^  "decision": \(.*\)/  decision: \1/p; s/^  "reason": \(.*\)/  reason: \1/p'

echo
echo "== 3. install support-triage, then evaluate a matching prompt -> abstain / muscle_memory_untrained"
"$bin" --root "$d" packs install support-triage >/dev/null
"$bin" --root "$d" reflex evaluate --prompt "classify this support ticket about my refund" \
  | sed -n 's/^  "decision": \(.*\)/  decision: \1/p; s/^  "reason": \(.*\)/  reason: \1/p; s/^  "matched_skill": \(.*\)/  matched_skill: \1/p; s/^  "match_score": \(.*\)/  match_score: \1/p'

echo
echo "== 4. packs create from the json-extractor template (ABSTAIN boundary + eval cases generated)"
"$bin" --root "$d" packs create weekly-report --template json-extractor --domain reporting \
  | sed -n 's/^  "ok": \(.*\)/  ok: \1/p; s/^  "pack_id": \(.*\)/  pack_id: \1/p; s/^  "examples_count": \(.*\)/  examples_count: \1/p; s/^  "eval_cases_count": \(.*\)/  eval_cases_count: \1/p'

echo
echo "== 5. reflex teach x2 + ledger"
"$bin" --root "$d" reflex teach --skill-id expense-review --prompt "review expense 1" --response "approved" >/dev/null
"$bin" --root "$d" reflex teach --skill-id expense-review --prompt "review expense 2" --response "approved" >/dev/null
"$bin" --root "$d" ledger

echo
echo "== 6. hotload status"
"$bin" --root "$d" hotload status \
  | sed -n 's/^  "tracked_skill_files": \(.*\)/  tracked_skill_files: \1/p; s/^  "cloud_captures_count": \(.*\)/  cloud_captures_count: \1/p; s/^    "total": \(.*\)/  ledger total: \1/p'

echo
echo "== 7. serve the hub on a spare port and hit /api/health + /api/reflex/packs"
if command -v curl >/dev/null 2>&1; then
  port=$(shuf -i 20000-40000 -n 1 2>/dev/null || echo 21437)
  "$bin" --root "$d" serve --port "$port" >"$d/hub.log" 2>&1 &
  pid=$!
  i=0
  while [ $i -lt 50 ]; do
    curl -fsS "http://127.0.0.1:$port/api/health" >/dev/null 2>&1 && break
    i=$((i + 1))
    sleep 0.1
  done
  curl -fsS "http://127.0.0.1:$port/api/health" || true
  echo
  n=$(curl -fsS "http://127.0.0.1:$port/api/reflex/packs" | tr ',' '\n' | grep -c '"pack_id"')
  echo "  packs via API: $n"
  kill "$pid" 2>/dev/null || true
  wait "$pid" 2>/dev/null || true
  pid=""
else
  echo "curl not found: skipped"
fi

echo
echo "demo done"
