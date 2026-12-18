//! Parity tests for the `reflex/competence.py`, `reflex/router.py`, `reflex/hotload.py` and
//! `packs/builder.py` behaviours that are not covered by the golden vectors: the ledger
//! mutations, teach, cloud capture, pack studio and pack listing.

use littlebit_core::hotload::{capture_cloud_turn, default_hermes_profile_home, hotload_status, CaptureOpts};
use littlebit_core::ledger::Ledger;
use littlebit_core::packs::{self, CreatePackOpts};
use littlebit_core::router::{record_mastery_example, TeachOpts};
use serde_json::json;
use std::path::PathBuf;

fn tmp(name: &str) -> PathBuf {
    let d = std::env::temp_dir().join(format!(
        "lb-parity-{name}-{}-{}",
        std::process::id(),
        std::time::SystemTime::now().duration_since(std::time::UNIX_EPOCH).unwrap().as_nanos()
    ));
    std::fs::create_dir_all(&d).unwrap();
    d
}

#[test]
fn ledger_training_result_promotes_to_mastered() {
    let mut led = Ledger::new();
    led.insert(littlebit_core::SkillRecord::from_json(&json!({
        "skill_id": "s1", "title": "S1", "domain": "d", "description": "x"
    })));
    let rec = led.register_training_result("s1", 5, 0.9, "littlebit-v1").unwrap();
    assert_eq!(rec.examples_trained, 5);
    assert_eq!(rec.status(), "mastered");
    assert!(rec.can_execute());
    assert_eq!(rec.trained_model, "littlebit-v1");
    assert!(rec.last_trained_at > 0);
    // max() keeps the higher trained count
    let rec = led.register_training_result("s1", 3, 0.5, "").unwrap();
    assert_eq!(rec.examples_trained, 5);
    assert_eq!(rec.status(), "learning");
    assert!(led.register_training_result("nope", 1, 1.0, "").is_err());

    led.increment_collected("s1", 2);
    let summary = led.summary("/tmp/x.json");
    assert_eq!(summary["total_skills"], 1);
    assert_eq!(summary["learning_count"], 1);
    assert_eq!(summary["mastered_count"], 0);
    assert_eq!(summary["untrained_count"], 0);
    // Saved ledger is keyed by skill id and carries updated_at, like Python.
    let saved = led.to_json();
    assert_eq!(saved["schema_version"], 1);
    assert!(saved["updated_at"].as_i64().unwrap() > 0);
    assert_eq!(saved["skills"]["s1"]["examples_collected"], 2);
}

#[test]
fn teach_creates_skill_and_appends_feedback() {
    let d = tmp("teach");
    let mut led = Ledger::new();
    for i in 0..2 {
        let rep = record_mastery_example(
            &mut led,
            &TeachOpts {
                skill_id: "invoice-check".into(),
                prompt: format!("check invoice {i}"),
                verified_response: "looks fine".into(),
                datasets_dir: d.clone(),
                title: String::new(),
                domain: String::new(),
                triggers: Vec::new(),
                allowed_tools: Vec::new(),
            },
        );
        assert_eq!(rep["ok"], true);
        assert_eq!(rep["ready_to_train"], false);
        if i == 1 {
            assert_eq!(rep["skill"]["examples_collected"], 2);
            assert_eq!(rep["skill"]["status"], "learning");
        }
    }
    let rec = led.get("invoice-check").unwrap();
    assert_eq!(rec.title, "Invoice Check");
    assert_eq!(rec.triggers, vec!["invoice check".to_string()]);
    assert_eq!(rec.domain, "custom");
    let fb = std::fs::read_to_string(d.join("hermes_feedback.jsonl")).unwrap();
    let lines: Vec<&str> = fb.lines().collect();
    assert_eq!(lines.len(), 2);
    let first: serde_json::Value = serde_json::from_str(lines[0]).unwrap();
    assert_eq!(first["tag"], "invoice-check");
    assert_eq!(first["bad_local_response"], "[ABSTAINED_NO_MUSCLE_MEMORY]");
    let _ = std::fs::remove_dir_all(&d);
}

#[test]
fn cloud_capture_scrubs_and_counts() {
    let d = tmp("capture");
    let state = d.join("reflex/hotload_state.json");
    let datasets = d.join("littlebit3/datasets");
    let mut led = Ledger::new();
    // Local student turns are skipped.
    let skipped = capture_cloud_turn(
        &state,
        &datasets,
        &mut led,
        &CaptureOpts {
            prompt: "a long enough prompt to capture",
            response: "a long enough answer from the model",
            provider: "littlebit",
            model: "x",
            tool_calls: None,
        },
    );
    assert_eq!(skipped["captured"], false);
    assert_eq!(skipped["reason"], "skip_local_student");

    let rep = capture_cloud_turn(
        &state,
        &datasets,
        &mut led,
        &CaptureOpts {
            prompt: concat!(
                "please e", "xplain t", "he deplo", "yment pi", "peline s", "k-abcdef", "ghijklmn", "opqrstuv",
                "wxyz1234", "56"
            ),
            response: "the pipeline builds then ships the binary to production",
            provider: "openrouter",
            model: "some/cloud-model",
            tool_calls: None,
        },
    );
    assert_eq!(rep["captured"], true);
    assert_eq!(rep["matched_skill"], "general-hermes");
    assert_eq!(rep["cloud_captures_total"], 1);
    let text = std::fs::read_to_string(datasets.join("cloud_captures.jsonl")).unwrap();
    assert!(!text.contains(concat!("sk-abcde", "fghijklm", "nopqrstu", "vwxyz123", "456")));
    assert!(text.contains("[REDACTED_KEY]"));
    let entry: serde_json::Value = serde_json::from_str(text.lines().next().unwrap()).unwrap();
    assert_eq!(entry["source"], "cloud_capture:openrouter:some/cloud-model");

    let st = hotload_status(&state, &led, &datasets);
    assert_eq!(st["cloud_captures_count"], 1);
    assert_eq!(st["tracked_skill_files"], 0);
    assert_eq!(st["ledger"]["total"], 0);
    let _ = std::fs::remove_dir_all(&d);
}

#[test]
fn one_profile_under_hermes_profiles_is_the_default_home() {
    let home = tmp("home");
    std::fs::create_dir_all(home.join(".hermes/profiles/only")).unwrap();
    assert_eq!(default_hermes_profile_home(&home), home.join(".hermes/profiles/only"));
    std::fs::create_dir_all(home.join(".hermes/profiles/second")).unwrap();
    assert_eq!(default_hermes_profile_home(&home), home.join(".hermes"));
    let _ = std::fs::remove_dir_all(&home);
}

#[test]
fn pack_studio_builds_a_verifiable_pack() {
    let d = tmp("packs");
    let packs_dir = d.join("packs");
    let ds = d.join("ds");
    let mut led = Ledger::new();
    let rep = packs::create_custom_pack(
        &CreatePackOpts {
            pack_id: "receipt-checker".into(),
            name: String::new(),
            domain: "finance".into(),
            description: String::new(),
            triggers: Vec::new(),
            examples: Vec::new(),
            allowed_tools: None,
            read_only: true,
            template: "json-extractor".into(),
            eval_cases: None,
            packs_dir: packs_dir.clone(),
            datasets_dir: ds.clone(),
            ..Default::default()
        },
        &mut led,
    );
    assert_eq!(rep["ok"], true, "{rep}");
    assert_eq!(rep["pack_id"], "receipt-checker");
    assert_eq!(rep["skill_id"], "receipt-checker-reflex");
    assert_eq!(rep["examples_count"], 3, "2 starter + 1 ABSTAIN boundary");
    assert_eq!(rep["eval_cases_count"], 3, "2 positive + 1 abstain");
    let rec = led.get("receipt-checker-reflex").unwrap();
    assert_eq!(rec.status(), "learning");
    assert!(!rec.can_execute());

    let p: serde_json::Value =
        serde_json::from_str(&std::fs::read_to_string(packs_dir.join("receipt-checker.json")).unwrap()).unwrap();
    assert_eq!(p["name"], "Receipt Checker");
    assert_eq!(p["skills"][0]["triggers"], json!(["receipt checker", "finance"]));
    assert_eq!(p["eval_cases"][2]["expect_abstain"], true);
    assert_eq!(p["eval_cases"][0]["expect_json_keys"][0], "client");

    let v = packs::verify_all_packs(&packs_dir, &d.join("verify-tmp"));
    assert_eq!(v["ok"], true, "{v}");
    assert_eq!(v["pack_count"], 1);
    let _ = std::fs::remove_dir_all(&d);
}

#[test]
fn pack_templates_and_list_match_python_shape() {
    let ts = packs::list_pack_templates();
    assert_eq!(ts.len(), 5);
    assert_eq!(ts[0]["template_id"], "json-extractor");
    assert_eq!(ts[1]["allowed_tools"], json!(["read_file", "search_files"]));

    let root = PathBuf::from(env!("CARGO_MANIFEST_DIR")).join("../../packs");
    let listed = packs::list_packs(&root);
    assert_eq!(listed.len(), 9);
    let first = &listed[0];
    assert!(first["skill_count"].as_u64().unwrap() >= 1);
    assert!(first["example_count"].as_u64().unwrap() >= 3);
    assert_eq!(first["domain"], "devops");
    assert!(first["description"].as_str().unwrap().len() > 10);
    assert!(first["path"].as_str().unwrap().ends_with("devops-ops.json"));
}
