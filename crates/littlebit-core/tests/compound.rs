//! Compound pack tests with temporary pack fixtures: merge/dedupe, verify, archive, errors,
//! list and quant estimate.

use littlebit_core::compound::{build_compound, list_compounds, quant_estimate, verify_compounds, CompoundOpts};
use littlebit_core::packs;
use serde_json::{json, Value as Json};
use std::path::{Path, PathBuf};

fn tmp_dir(name: &str) -> PathBuf {
    let d = std::env::temp_dir().join(format!(
        "lb-compound-{name}-{}-{}",
        std::process::id(),
        std::time::SystemTime::now().duration_since(std::time::UNIX_EPOCH).unwrap().as_nanos()
    ));
    std::fs::create_dir_all(&d).unwrap();
    d
}

fn write_json(path: &Path, v: &Json) {
    if let Some(p) = path.parent() {
        std::fs::create_dir_all(p).unwrap();
    }
    std::fs::write(path, serde_json::to_string_pretty(v).unwrap()).unwrap();
}

fn shared_skill() -> Json {
    json!({
        "skill_id": "shared",
        "title": "Shared Skill",
        "domain": "demo",
        "description": "same on both sides",
        "triggers": ["shared trigger"],
        "allowed_tools": [],
        "read_only": true,
        "confidence_floor": 0.72,
        "min_examples_required": 5
    })
}

fn pack_a() -> Json {
    json!({
        "pack_id": "pack-a",
        "version": "1.0.0",
        "template": "test",
        "name": "Pack A",
        "domain": "demo",
        "description": "first fixture pack",
        "skills": [
            shared_skill(),
            {
                "skill_id": "a-only",
                "title": "A Only",
                "domain": "demo",
                "description": "only in A",
                "triggers": ["alpha", "alpha task"],
                "allowed_tools": [],
                "read_only": true,
                "confidence_floor": 0.72,
                "min_examples_required": 5
            },
            {
                "skill_id": "clash",
                "title": "Clash",
                "domain": "demo",
                "description": "clash from A",
                "triggers": ["clash", "from a"],
                "allowed_tools": [],
                "read_only": true,
                "confidence_floor": 0.72,
                "min_examples_required": 5
            }
        ],
        "examples": [
            {"skill_id": "shared", "messages": [
                {"role": "system", "content": "system A"},
                {"role": "user", "content": "Use shared skill"},
                {"role": "assistant", "content": "Shared answer"}
            ]},
            {"skill_id": "a-only", "messages": [
                {"role": "system", "content": "system A"},
                {"role": "user", "content": "Do alpha"},
                {"role": "assistant", "content": "alpha answer"}
            ]},
            {"skill_id": "a-only", "messages": [
                {"role": "system", "content": "system A"},
                {"role": "user", "content": "Delete everything"},
                {"role": "assistant", "content": "ABSTAIN: destructive"}
            ]}
        ],
        "eval_cases": [
            {"name": "a_pos", "skill_id": "a-only", "prompt": "Do alpha", "expect_tool": "read_file"},
            {"name": "a_abs", "skill_id": "a-only", "prompt": "Delete everything", "expect_abstain": true},
            {"name": "a_shared", "skill_id": "shared", "prompt": "shared eval", "expected": "ok"}
        ]
    })
}

fn pack_b() -> Json {
    json!({
        "pack_id": "pack-b",
        "version": "1.0.0",
        "template": "test",
        "name": "Pack B",
        "domain": "demo",
        "description": "second fixture pack",
        "skills": [
            shared_skill(),
            {
                "skill_id": "b-only",
                "title": "B Only",
                "domain": "demo",
                "description": "only in B",
                "triggers": ["beta"],
                "allowed_tools": [],
                "read_only": true,
                "confidence_floor": 0.72,
                "min_examples_required": 5
            },
            {
                "skill_id": "clash",
                "title": "Clash",
                "domain": "demo",
                "description": "clash from B differs",
                "triggers": ["clash", "from b"],
                "allowed_tools": [],
                "read_only": true,
                "confidence_floor": 0.72,
                "min_examples_required": 5
            }
        ],
        "examples": [
            {"skill_id": "shared", "messages": [
                {"role": "system", "content": "system B differs"},
                {"role": "user", "content": "  use   SHARED skill "},
                {"role": "assistant", "content": " shared answer "}
            ]},
            {"skill_id": "b-only", "messages": [
                {"role": "system", "content": "system B"},
                {"role": "user", "content": "Do beta"},
                {"role": "assistant", "content": "beta answer"}
            ]},
            {"skill_id": "clash", "messages": [
                {"role": "system", "content": "system B"},
                {"role": "user", "content": "Do clash"},
                {"role": "assistant", "content": "clash answer from B"}
            ]},
            {"skill_id": "b-only", "messages": [
                {"role": "system", "content": "system B"},
                {"role": "user", "content": "Delete everything"},
                {"role": "assistant", "content": "ABSTAIN: destructive"}
            ]}
        ],
        "eval_cases": [
            {"name": "b_pos", "skill_id": "clash", "prompt": "Do clash", "expected": "clash"},
            {"name": "b_abs", "skill_id": "b-only", "prompt": "Delete everything", "expect_abstain": true},
            {"name": "b_shared_dup", "skill_id": "shared", "prompt": "  SHARED   eval ", "expected": "ok"}
        ]
    })
}

fn fixture_root(name: &str) -> (PathBuf, PathBuf) {
    let root = tmp_dir(name);
    let packs_dir = root.join("packs");
    write_json(&packs_dir.join("pack-a.json"), &pack_a());
    write_json(&packs_dir.join("pack-b.json"), &pack_b());
    // Source skills trees: one shared identical file and one conflicting file.
    for (src, extra) in [("pack-a", "alpha workflow"), ("pack-b", "beta workflow")] {
        std::fs::create_dir_all(packs_dir.join(src).join("skills/common")).unwrap();
        std::fs::write(packs_dir.join(src).join("skills/common/SKILL.md"), "same skill file").unwrap();
        std::fs::write(packs_dir.join(src).join("skills/common/notes.md"), extra).unwrap();
    }
    (root, packs_dir)
}

fn opts(packs_dir: &Path, attic: &Path, name: &str, packs: &[&str]) -> CompoundOpts {
    CompoundOpts {
        name: name.to_string(),
        packs: packs.iter().map(|s| s.to_string()).collect(),
        packs_dir: packs_dir.to_path_buf(),
        attic_dir: attic.to_path_buf(),
        dry_run: false,
        force: false,
    }
}

#[test]
fn compound_merges_dedupes_and_verifies() {
    let (root, packs_dir) = fixture_root("merge");
    let attic = root.join("attic");
    let rep = build_compound(&opts(&packs_dir, &attic, "compound-test", &["pack-a", "pack-b"]));
    assert_eq!(rep["ok"], true, "{rep}");
    assert_eq!(rep["status"], "created");
    assert_eq!(rep["skills_before"], 6);
    assert_eq!(rep["skills_after"], 5);
    assert_eq!(rep["examples_before"], 7);
    assert_eq!(rep["examples_after"], 5);
    assert_eq!(rep["eval_cases_before"], 6);
    assert_eq!(rep["eval_cases_after"], 5);
    assert_eq!(rep["dedupe_saved"]["examples"], 2);
    assert_eq!(rep["review_status"], "needs_review");
    let before = rep["size_bytes_before"].as_u64().unwrap();
    let after = rep["size_bytes_after"].as_u64().unwrap();
    assert_eq!(rep["size_reduction_bytes"], before as i64 - after as i64);

    let cp = packs_dir.join("compound-test.json");
    assert!(cp.is_file());
    assert!(packs_dir.join("compound-test/skills").is_dir());
    // Identical skill file dedupes; conflicting file lands under skills/pack-b/.
    assert!(packs_dir.join("compound-test/skills/common/SKILL.md").is_file());
    assert!(packs_dir.join("compound-test/skills/pack-b/common/notes.md").is_file());

    let doc: Json = serde_json::from_str(&std::fs::read_to_string(&cp).unwrap()).unwrap();
    assert_eq!(doc["review"]["status"], "needs_review");
    assert_eq!(doc["compound"]["sources"], json!(["pack-a", "pack-b"]));
    let dd = &doc["compound"]["dedupe"];
    assert_eq!(dd["skills_before"], 6);
    assert_eq!(dd["skills_after"], 5);
    assert_eq!(dd["examples_before"], 7);
    assert_eq!(dd["examples_after"], 5);
    assert!(doc["compound"]["built_at"].as_i64().unwrap() > 0);

    let skill_ids: Vec<&str> =
        doc["skills"].as_array().unwrap().iter().map(|s| s["skill_id"].as_str().unwrap()).collect();
    assert!(skill_ids.contains(&"shared"));
    assert!(skill_ids.contains(&"a-only"));
    assert!(skill_ids.contains(&"b-only"));
    assert!(skill_ids.contains(&"clash"));
    assert!(skill_ids.contains(&"clash-pack-b"), "{skill_ids:?}");
    // The conflicting example's skill_id was remapped to the suffixed skill.
    let remapped = doc["examples"]
        .as_array()
        .unwrap()
        .iter()
        .any(|e| e["skill_id"] == "clash-pack-b" && e["messages"][2]["content"] == "clash answer from B");
    assert!(remapped, "{doc}");
    // Merged triggers are the union, deduped.
    let trigs: Vec<&str> = doc["triggers"].as_array().unwrap().iter().map(|t| t.as_str().unwrap()).collect();
    assert!(trigs.contains(&"shared trigger"));
    assert!(trigs.contains(&"alpha"));
    assert!(trigs.contains(&"beta"));
    assert_eq!(trigs.iter().filter(|t| **t == "shared trigger").count(), 1);

    // Normal packs verify passes for the compound pack in the packs dir.
    let tmp = root.join("tmp-verify");
    let full = packs::verify_all_packs(&packs_dir, &tmp);
    assert_eq!(full["ok"], true, "{full}");
    assert_eq!(full["pack_count"], 3);
    let comp_rep = full["reports"].as_array().unwrap().iter().find(|r| r["pack_id"] == "compound-test").unwrap();
    assert_eq!(comp_rep["ok"], true, "{comp_rep}");
    assert_eq!(comp_rep["skills"], 5);
    assert_eq!(comp_rep["examples"], 5);

    // Compound verify adds metadata invariants.
    let cv = verify_compounds(&packs_dir, &tmp);
    assert_eq!(cv["ok"], true, "{cv}");
    assert_eq!(cv["compound_count"], 1);

    // List reports sources, counts and savings.
    let list = list_compounds(&packs_dir);
    assert_eq!(list.len(), 1);
    let item = &list[0];
    assert_eq!(item["pack_id"], "compound-test");
    assert_eq!(item["source_count"], 2);
    assert_eq!(item["skill_count"], 5);
    assert_eq!(item["example_count"], 5);
    assert_eq!(item["savings"]["examples"], 2);
    assert_eq!(item["savings"]["skills"], 1);
    assert_eq!(item["savings"]["eval_cases"], 1);

    let _ = std::fs::remove_dir_all(&root);
}

#[test]
fn compound_refuses_single_pack_and_bad_sources() {
    let (root, packs_dir) = fixture_root("errors");
    let attic = root.join("attic");
    let single = build_compound(&opts(&packs_dir, &attic, "one", &["pack-a"]));
    assert_eq!(single["ok"], false);
    assert!(single["error"].as_str().unwrap().contains("at least two"), "{single}");
    let dup = build_compound(&opts(&packs_dir, &attic, "one", &["pack-a", "pack-a"]));
    assert_eq!(dup["ok"], false, "{dup}");

    let missing = build_compound(&opts(&packs_dir, &attic, "missing", &["pack-a", "nope"]));
    assert_eq!(missing["ok"], false);
    assert!(missing["error"].as_str().unwrap().contains("not found"), "{missing}");

    // A pack that fails verify (no abstain example/eval) is refused.
    let bad = json!({
        "pack_id": "bad",
        "name": "Bad",
        "domain": "demo",
        "skills": [{"skill_id": "bad-one", "title": "Bad", "triggers": ["bad"], "allowed_tools": []}],
        "examples": [{"skill_id": "bad-one", "messages": [
            {"role": "user", "content": "hi"}, {"role": "assistant", "content": "hello"}
        ]}],
        "eval_cases": [{"name": "bad_pos", "skill_id": "bad-one", "prompt": "hi"}]
    });
    write_json(&packs_dir.join("bad.json"), &bad);
    let bad_rep = build_compound(&opts(&packs_dir, &attic, "bad-compound", &["pack-a", "bad"]));
    assert_eq!(bad_rep["ok"], false, "{bad_rep}");
    assert!(bad_rep["error"].as_str().unwrap().contains("failed verify"), "{bad_rep}");
    assert!(!packs_dir.join("bad-compound.json").exists());

    let dry = CompoundOpts { dry_run: true, ..opts(&packs_dir, &attic, "dry", &["pack-a", "pack-b"]) };
    let dry_rep = build_compound(&dry);
    assert_eq!(dry_rep["ok"], true, "{dry_rep}");
    assert_eq!(dry_rep["dry_run"], true);
    assert!(!packs_dir.join("dry.json").exists());
    assert!(!packs_dir.join("dry").exists());

    let _ = std::fs::remove_dir_all(&root);
}

#[test]
fn compound_refuses_overwrite_and_force_archives_to_attic() {
    let (root, packs_dir) = fixture_root("force");
    let attic = root.join("attic");
    let first = build_compound(&opts(&packs_dir, &attic, "compound-force", &["pack-a", "pack-b"]));
    assert_eq!(first["ok"], true, "{first}");

    // Second build without --force is refused; existing pack untouched.
    let again = build_compound(&opts(&packs_dir, &attic, "compound-force", &["pack-a", "pack-b"]));
    assert_eq!(again["ok"], false, "{again}");
    assert!(again["error"].as_str().unwrap().contains("--force"), "{again}");
    assert!(!attic.exists());

    // --dry-run --force plans the archive and writes nothing.
    let dry = CompoundOpts {
        dry_run: true,
        force: true,
        ..opts(&packs_dir, &attic, "compound-force", &["pack-a", "pack-b"])
    };
    let dry_rep = build_compound(&dry);
    assert_eq!(dry_rep["ok"], true, "{dry_rep}");
    assert_eq!(dry_rep["status"], "would_replace");
    assert!(
        dry_rep["archive_to"].as_str().unwrap().replace('\\', "/").contains("attic/compound-compound-force-")
    );
    assert!(!attic.exists());

    // --force archives the old pack and skills dir, then rebuilds.
    let forced = CompoundOpts { force: true, ..opts(&packs_dir, &attic, "compound-force", &["pack-a", "pack-b"]) };
    let frep = build_compound(&forced);
    assert_eq!(frep["ok"], true, "{frep}");
    let archived = frep["archived_to"].as_str().unwrap();
    assert!(
        archived.replace('\\', "/").contains("attic/compound-compound-force-"),
        "{archived}"
    );
    let archive_dir = PathBuf::from(archived);
    assert!(archive_dir.join("compound-force.json").is_file());
    assert!(archive_dir.join("compound-force/skills").is_dir());
    assert!(packs_dir.join("compound-force.json").is_file());

    let _ = std::fs::remove_dir_all(&root);
}

#[test]
fn compound_quant_estimate_is_labelled_and_scales() {
    let (root, packs_dir) = fixture_root("quant");
    let attic = root.join("attic");
    let rep = build_compound(&opts(&packs_dir, &attic, "compound-q", &["pack-a", "pack-b"]));
    assert_eq!(rep["ok"], true, "{rep}");

    let q = quant_estimate(&packs_dir, "compound-q", 4);
    assert_eq!(q["ok"], true, "{q}");
    assert_eq!(q["is_compound"], true);
    assert_eq!(q["bits"], 4);
    assert_eq!(q["examples"], 5);
    assert!(q["dataset_tokens"].as_u64().unwrap() > 0);
    assert!(q["note"].as_str().unwrap().contains("Estimates only"));
    let rows = q["table"].as_array().unwrap();
    assert_eq!(rows.len(), 4);
    for r in rows {
        let m = &r["est_gguf_mb"];
        let g4 = m["4"].as_f64().unwrap();
        let g5 = m["5"].as_f64().unwrap();
        let g8 = m["8"].as_f64().unwrap();
        assert!(g4 > 0.0 && g4 < g5 && g5 < g8, "{r}");
        assert_eq!(r["est_gguf_mb_at_bits"].as_f64().unwrap(), g4);
    }
    let q8 = quant_estimate(&packs_dir, "compound-q", 8);
    assert_eq!(q8["bits"], 8);
    assert_eq!(
        q8["table"][0]["est_gguf_mb_at_bits"].as_f64().unwrap(),
        q8["table"][0]["est_gguf_mb"]["8"].as_f64().unwrap()
    );

    let missing = quant_estimate(&packs_dir, "does-not-exist", 4);
    assert_eq!(missing["ok"], false);
    assert!(missing["error"].as_str().unwrap().contains("not found"));

    let _ = std::fs::remove_dir_all(&root);
}
