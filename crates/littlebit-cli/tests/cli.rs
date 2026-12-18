//! End-to-end CLI tests: the `littlebit` binary against the repo's own packs and a throwaway
//! project root.

use std::path::PathBuf;
use std::process::Command;

fn repo_root() -> PathBuf {
    PathBuf::from(env!("CARGO_MANIFEST_DIR")).join("../..").canonicalize().unwrap()
}

fn tmp_root(name: &str) -> PathBuf {
    let d = std::env::temp_dir().join(format!(
        "lb-cli-{name}-{}-{}",
        std::process::id(),
        std::time::SystemTime::now().duration_since(std::time::UNIX_EPOCH).unwrap().as_nanos()
    ));
    std::fs::create_dir_all(&d).unwrap();
    d
}

fn run(args: &[&str]) -> (i32, serde_json::Value, String) {
    let out = Command::new(env!("CARGO_BIN_EXE_littlebit")).args(args).output().unwrap();
    let stdout = String::from_utf8_lossy(&out.stdout).to_string();
    let json = serde_json::from_str(&stdout).unwrap_or(serde_json::Value::Null);
    (out.status.code().unwrap_or(-1), json, String::from_utf8_lossy(&out.stderr).to_string())
}

#[test]
fn packs_verify_reports_every_pack_ok() {
    let root = repo_root();
    let (code, v, _) = run(&["--root", root.to_str().unwrap(), "packs", "verify"]);
    assert_eq!(code, 0, "{v}");
    assert_eq!(v["ok"], true);
    assert_eq!(v["pack_count"], 9);
    for r in v["reports"].as_array().unwrap() {
        assert_eq!(r["ok"], true, "{r}");
    }
}

#[test]
fn reflex_evaluate_abstains_on_unknown_prompt() {
    let root = repo_root();
    let (code, v, _) =
        run(&["--root", root.to_str().unwrap(), "reflex", "evaluate", "--prompt", "what is the capital of France"]);
    assert_eq!(code, 0);
    assert_eq!(v["decision"], "abstain");
    assert_eq!(v["reason"], "no_matching_skill");
    assert!(v["honest_message"].as_str().unwrap().contains("don't know how to handle this"));
    assert_eq!(v["gates"]["skill_matched"], false);
}

#[test]
fn packs_create_teach_hotload_capture_round_trip_in_a_temp_root() {
    let root = tmp_root("rt");
    let root_s = root.to_str().unwrap().to_string();
    // Create a custom pack from the JSON extractor template.
    let (code, v, _) = run(&[
        "--root",
        &root_s,
        "packs",
        "create",
        "ticket-router",
        "--template",
        "json-extractor",
        "--domain",
        "support",
    ]);
    assert_eq!(code, 0, "{v}");
    assert_eq!(v["ok"], true);
    assert_eq!(v["examples_count"], 3);
    assert!(root.join("packs/ticket-router.json").is_file());
    assert!(root.join("littlebit3/datasets/pack_ticket-router.jsonl").is_file());

    // Newly installed skill abstains until trained.
    let (code, v, _) =
        run(&["--root", &root_s, "reflex", "evaluate", "--prompt", "please handle ticket router right now"]);
    assert_eq!(code, 0);
    assert_eq!(v["decision"], "abstain");
    assert_eq!(v["reason"], "muscle_memory_untrained");

    // Teach a new skill twice.
    for i in 0..2 {
        let (code, v, _) = run(&[
            "--root",
            &root_s,
            "reflex",
            "teach",
            "--skill-id",
            "expense-review",
            "--prompt",
            &format!("review expense {i}"),
            "--response",
            "approved",
        ]);
        assert_eq!(code, 0, "{v}");
    }
    let (_, v, _) = run(&["--root", &root_s, "ledger", "--json"]);
    assert_eq!(v["total_skills"], 2);
    let names: Vec<&str> = v["skills"].as_array().unwrap().iter().map(|s| s["skill_id"].as_str().unwrap()).collect();
    assert!(names.contains(&"ticket-router-reflex"));
    assert!(names.contains(&"expense-review"));
    assert!(root.join("littlebit3/datasets/hermes_feedback.jsonl").is_file());

    // Cloud capture writes cloud_captures.jsonl and hotload status counts it.
    let (code, v, _) = run(&[
        "--root",
        &root_s,
        "hotload",
        "capture",
        "--prompt",
        "review expense 7 for the team please",
        "--response",
        "APPROVED under policy with the standard limit",
        "--provider",
        "openrouter",
        "--model",
        "m",
    ]);
    assert_eq!(code, 0, "{v}");
    assert_eq!(v["captured"], true);
    assert_eq!(v["matched_skill"], "expense-review");
    let (_, v, _) = run(&["--root", &root_s, "hotload", "status"]);
    assert_eq!(v["cloud_captures_count"], 1);
    assert_eq!(v["ledger"]["total"], 2);

    // Verify packs in that root sees the created pack.
    let (code, v, _) = run(&["--root", &root_s, "packs", "verify"]);
    assert_eq!(code, 0, "{v}");
    assert_eq!(v["pack_count"], 1);
    let _ = std::fs::remove_dir_all(&root);
}
