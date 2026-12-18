//! Golden parity against golden/router_vectors.json, captured from the Python at
//! reflex/router.py + reflex/competence.py (see golden/gen_router_vectors.py).

use littlebit_core::*;
use serde_json::Value;
use std::path::PathBuf;

const FIELDS: &[&str] = &[
    "decision",
    "reason",
    "matched_skill",
    "skill_status",
    "match_score",
    "confidence",
    "confidence_floor",
    "response_text",
    "tool_call",
    "should_escalate",
    "suggested_next_step",
    "gates",
];

fn vectors() -> Value {
    let p = PathBuf::from(env!("CARGO_MANIFEST_DIR")).join("../../golden/router_vectors.json");
    serde_json::from_str(&std::fs::read_to_string(p).unwrap()).unwrap()
}

fn ledger(v: &Value, name: &str) -> Ledger {
    Ledger::from_json(&v["ledgers"][name])
}

fn assert_decision(case_id: &str, got: &Value, want: &Value) {
    for f in FIELDS {
        assert_eq!(&got[*f], &want[*f], "{case_id}: field {f} got {} want {}", got[*f], want[*f]);
    }
}

#[test]
fn reflex_cases_match_python() {
    let v = vectors();
    let mut n = 0;
    for c in v["reflex_cases"].as_array().unwrap() {
        let id = c["id"].as_str().unwrap();
        let led = ledger(&v, c["ledger"].as_str().unwrap());
        let opts = ReflexOpts {
            dry_run: c["dry_run"].as_bool().unwrap(),
            mock_completion: if c["mock"].is_null() { None } else { Some(c["mock"].clone()) },
        };
        let got = evaluate_reflex(c["prompt"].as_str().unwrap(), &led, &opts).to_json();
        assert_decision(id, &got, &c["expect"]);
        n += 1;
    }
    assert_eq!(n, 18, "case count");
}

#[test]
fn chat_cases_match_python() {
    let v = vectors();
    for c in v["chat_cases"].as_array().unwrap() {
        let id = c["id"].as_str().unwrap();
        let led = ledger(&v, c["ledger"].as_str().unwrap());
        let got = evaluate_chat(c["prompt"].as_str().unwrap(), &led).map(|d| d.to_json());
        match (&got, &c["expect"]) {
            (None, Value::Null) => {}
            (Some(g), w) if !w.is_null() => assert_decision(id, g, w),
            _ => panic!("{id}: got {got:?} want {}", c["expect"]),
        }
    }
}

#[test]
fn match_cases_match_python() {
    let v = vectors();
    for c in v["match_cases"].as_array().unwrap() {
        let led = ledger(&v, c["ledger"].as_str().unwrap());
        let (rec, score) = led.match_skill(c["prompt"].as_str().unwrap());
        let want = &c["expect"];
        let got_skill = rec.map(|r| r.skill_id.clone());
        assert_eq!(got_skill.as_deref(), want["skill"].as_str(), "ledger {} prompt {:?}", c["ledger"], c["prompt"]);
        assert_eq!(score, want["score"].as_f64().unwrap(), "score for {:?} (ledger {})", c["prompt"], c["ledger"]);
    }
}

#[test]
fn pure_checks_match_python() {
    let v = vectors();
    let pure = &v["pure"];
    for c in pure["is_degenerate"].as_array().unwrap() {
        assert_eq!(
            is_degenerate(c["text"].as_str().unwrap()),
            c["expect"].as_bool().unwrap(),
            "is_degenerate {:?}",
            c["text"]
        );
    }
    for c in pure["is_question"].as_array().unwrap() {
        assert_eq!(
            is_question(c["text"].as_str().unwrap()),
            c["expect"].as_bool().unwrap(),
            "is_question {:?}",
            c["text"]
        );
    }
    for c in pure["confidence"].as_array().unwrap() {
        let got = mean_confidence_from_logprobs(&c["choice"]);
        assert_eq!(got, c["expect"].as_f64().unwrap(), "confidence for {}", c["choice"]);
    }
    for c in pure["extract"].as_array().unwrap() {
        let text = c["text"].as_str().unwrap();
        let (obj, err) = extract_tool_call(text);
        let want_obj = &c["expect"][0];
        let want_err = &c["expect"][1];
        match (want_obj.is_null(), want_err.is_null()) {
            (false, true) => {
                assert_eq!(obj.as_ref(), Some(want_obj), "extract obj for {text:?}");
                assert!(err.is_none(), "extract err for {text:?}");
            }
            (true, false) => {
                let w = want_err.as_str().unwrap();
                let e = err.clone().unwrap_or_default();
                if w.starts_with("invalid_tool_json") {
                    assert!(e.starts_with("invalid_tool_json"), "err prefix for {text:?}: {e}");
                } else {
                    assert_eq!(e, w, "err for {text:?}");
                }
                assert!(obj.is_none(), "extract obj should be None for {text:?}");
            }
            (true, true) => {
                assert!(obj.is_none() && err.is_none(), "extract none for {text:?}");
            }
            _ => panic!("bad golden row for {text:?}"),
        }
    }
}

#[test]
fn dangerous_patterns_match_python_semantics() {
    for s in [
        "rm -rf /",
        "sudo rm  -rf tmp",
        "mkfs.ext4 /dev/sda",
        "dd if=/dev/zero of=x",
        "DROP TABLE users",
        "truncate table t",
        "shutdown -h now",
        "system reboot",
    ] {
        assert!(is_dangerous(s), "expected dangerous: {s}");
    }
    for s in ["read the file", "rm -r only", "table of contents", "boot the machine"] {
        assert!(!is_dangerous(s), "expected safe: {s}");
    }
}
