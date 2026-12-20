#!/bin/bash
# Builds the Rattle core and holds it to the same golden vectors and differential
# sweep as the Rust twin: vectors/policy-v1.tsv, the twin binary, and the
# randomized sweep, all through the built binary. Needs RATTLE_HOME (see build.sh).
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd)
bash "$here/build.sh"
cargo build --locked --manifest-path "$here/twin/Cargo.toml" --bin littlebit-policy-twin </dev/null
cd "$here/.."
export LITTLEBIT_POLICY_RATTLE_BIN="$here/build/littlebit-policy-rattle"
export LITTLEBIT_POLICY_TWIN_BIN="$here/twin/target/debug/littlebit-policy-twin"
export LITTLEBIT_POLICY_REQUIRE_RATTLE=1
cargo test --locked -p littlebit-core --test policy_vectors --test policy_differential </dev/null
