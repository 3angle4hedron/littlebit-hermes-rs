//! Golden vectors for the Rattle reflex core (`rattle/core/src/main.rt`):
//! every row of `rattle/vectors/policy-v1.tsv` must be answered identically by
//! the in-process Rust twin, the twin binary and the Rattle binary.

use littlebit_core::policy;
use std::io::Write;
use std::path::Path;
use std::process::{Command, Stdio};

fn unescape(s: &str) -> String {
    let mut out = String::new();
    let mut it = s.chars();
    while let Some(c) = it.next() {
        if c != '\\' {
            out.push(c);
            continue;
        }
        match it.next() {
            Some('t') => out.push('\t'),
            Some('n') => out.push('\n'),
            Some('\\') => out.push('\\'),
            Some(other) => {
                out.push('\\');
                out.push(other);
            }
            None => out.push('\\'),
        }
    }
    out
}

fn rattle_bin() -> Option<String> {
    if let Ok(p) = std::env::var("LITTLEBIT_POLICY_RATTLE_BIN") {
        if !p.is_empty() {
            return Some(p);
        }
    }
    let default = concat!(env!("CARGO_MANIFEST_DIR"), "/../../rattle/build/littlebit-policy-rattle");
    if Path::new(default).exists() {
        Some(default.to_string())
    } else {
        None
    }
}

fn run_bin(path: &str, input: &[u8]) -> String {
    let mut child = Command::new(path)
        .stdin(Stdio::piped())
        .stdout(Stdio::piped())
        .spawn()
        .unwrap_or_else(|e| panic!("spawn {path}: {e}"));
    child.stdin.as_mut().expect("stdin").write_all(input).expect("write stdin");
    let out = child.wait_with_output().expect("wait");
    assert_eq!(out.status.code(), Some(0), "{path} exit status");
    String::from_utf8_lossy(&out.stdout).into_owned()
}

#[test]
fn golden_vectors_match_twin_and_rattle() {
    let required = std::env::var("LITTLEBIT_POLICY_REQUIRE_RATTLE").is_ok();
    let rattle = rattle_bin();
    if required {
        assert!(rattle.is_some(), "LITTLEBIT_POLICY_REQUIRE_RATTLE set but no Rattle binary found");
    }
    let twin_bin = std::env::var("LITTLEBIT_POLICY_TWIN_BIN").ok().filter(|p| !p.is_empty());
    let text = std::fs::read_to_string(concat!(env!("CARGO_MANIFEST_DIR"), "/../../rattle/vectors/policy-v1.tsv"))
        .expect("read vectors");
    let mut n = 0usize;
    for line in text.lines() {
        if line.is_empty() || line.starts_with('#') {
            continue;
        }
        let cols: Vec<&str> = line.split('\t').collect();
        assert_eq!(cols.len(), 3, "vector row needs 3 columns: {line}");
        let req = unescape(cols[0]);
        let exit: i32 = cols[1].parse().expect("exit code");
        let want = unescape(cols[2]);
        assert_eq!(exit, 0);
        let got = policy::respond_bytes(req.as_bytes());
        assert_eq!(got, want, "twin mismatch on {req:?}");
        if let Some(bin) = &twin_bin {
            let b = run_bin(bin, req.as_bytes());
            assert_eq!(b, want, "twin binary mismatch on {req:?}");
        }
        if let Some(bin) = &rattle {
            let b = run_bin(bin, req.as_bytes());
            assert_eq!(b, want, "rattle mismatch on {req:?}");
        }
        n += 1;
    }
    assert!(n >= 90, "expected the pinned vector set, saw {n} rows");
}

#[test]
fn oversize_input_is_rejected() {
    let mut big = vec![b'a'; policy::MAX_INPUT + 1];
    big.push(b'\n');
    assert_eq!(policy::respond_bytes(&big), "ERR too_large\n");
    if let Some(bin) = rattle_bin() {
        assert_eq!(run_bin(&bin, &big), "ERR too_large\n");
    }
}

#[test]
fn gate_order_matches_the_router_reasons() {
    // The ten terminal branches of evaluate_reflex, in the order router.rs checks them.
    let base = [true, true, false, false, false, false, false, false, false, false, false];
    let mut f = base;
    f[0] = false;
    assert_eq!(
        policy::gate(f[0], f[1], f[2], f[3], f[4], f[5], f[6], f[7], f[8], f[9], f[10], -1.0, 0.72).1,
        "no_matching_skill"
    );
    let mut f = base;
    f[1] = false;
    assert_eq!(
        policy::gate(f[0], f[1], f[2], f[3], f[4], f[5], f[6], f[7], f[8], f[9], f[10], -1.0, 0.72).1,
        "muscle_memory_untrained"
    );
    let mut f = base;
    f[2] = true;
    assert_eq!(
        policy::gate(f[0], f[1], f[2], f[3], f[4], f[5], f[6], f[7], f[8], f[9], f[10], -1.0, 0.72),
        ("execute", "dry_run_mastered_skill")
    );
    let mut f = base;
    f[3] = true;
    assert_eq!(
        policy::gate(f[0], f[1], f[2], f[3], f[4], f[5], f[6], f[7], f[8], f[9], f[10], -1.0, 0.72).1,
        "server_offline"
    );
    let mut f = base;
    f[4] = true;
    assert_eq!(
        policy::gate(f[0], f[1], f[2], f[3], f[4], f[5], f[6], f[7], f[8], f[9], f[10], -1.0, 0.72).1,
        "model_self_abstained"
    );
    let mut f = base;
    f[5] = true;
    assert_eq!(
        policy::gate(f[0], f[1], f[2], f[3], f[4], f[5], f[6], f[7], f[8], f[9], f[10], -1.0, 0.72).1,
        "degenerate_output"
    );
    let mut f = base;
    f[6] = true;
    assert_eq!(
        policy::gate(f[0], f[1], f[2], f[3], f[4], f[5], f[6], f[7], f[8], f[9], f[10], -1.0, 0.72).1,
        "invalid_tool_schema"
    );
    let mut f = base;
    f[7] = true;
    assert_eq!(
        policy::gate(f[0], f[1], f[2], f[3], f[4], f[5], f[6], f[7], f[8], f[9], f[10], -1.0, 0.72).1,
        "disallowed_tool"
    );
    let mut f = base;
    f[7] = true;
    f[8] = true;
    f[9] = true;
    f[10] = true;
    assert_eq!(
        policy::gate(f[0], f[1], f[2], f[3], f[4], f[5], f[6], f[7], f[8], f[9], f[10], -1.0, 0.72).1,
        "blocked_destructive_action"
    );
    assert_eq!(
        policy::gate(true, true, false, false, false, false, false, false, false, false, false, 0.5, 0.72).1,
        "low_confidence"
    );
    assert_eq!(
        policy::gate(true, true, false, false, false, false, false, false, false, false, false, 0.72, 0.72),
        ("execute", "mastered_reflex")
    );
}
