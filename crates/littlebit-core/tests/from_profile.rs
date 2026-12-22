//! `packs from-profile`: a fake Hermes Powerkit profile (SOUL role, profile.yaml description,
//! `skills/<category>/<skill>/SKILL.md`, a hidden `.dupes` archive) becomes a pack that
//! `verify_all_packs` accepts, is deterministic and idempotent, and archives on `--force`.

use littlebit_core::packs::verify_all_packs;
use littlebit_core::profile_pack::{from_profile, FromProfileOpts};
use serde_json::json;
use std::path::{Path, PathBuf};

fn tmp(name: &str) -> PathBuf {
    let d = std::env::temp_dir().join(format!(
        "lb-fromprofile-{name}-{}-{}",
        std::process::id(),
        std::time::SystemTime::now().duration_since(std::time::UNIX_EPOCH).unwrap().as_nanos()
    ));
    std::fs::create_dir_all(&d).unwrap();
    d
}

fn write(path: &Path, body: &str) {
    std::fs::create_dir_all(path.parent().unwrap()).unwrap();
    std::fs::write(path, body).unwrap();
}

fn fake_profile_home(base: &Path) -> PathBuf {
    let home = base.join("profiles");
    let p = home.join("demo");
    write(
        &p.join("SOUL.md"),
        "You are Hermes, built by Nous Research.\n\n## Lean voice\n\n- short.\n\n## Role — Demo Builder (demo)\n\nYou are the Demo Builder agent. Ship demo sites and pages.\n\n### Scope — one job\n- Build demo pages only.\n\n## Tail\nnot part of the role\n",
    );
    write(
        &p.join("profile.yaml"),
        "description: 'Demo Builder agent: Ship demo sites and pages that\n  work.'\ndescription_auto: false\n",
    );
    write(
        &p.join("skills/web/alpha/SKILL.md"),
        "---\nname: alpha-site\ndescription: Build a demo landing page with a hero section\n---\n# Alpha site\n\n1. Read the brief.\n2. Write one semantic HTML page.\n",
    );
    write(&p.join("skills/web/alpha/references/checklist.md"), "- semantic html\n- no external requests\n");
    write(
        &p.join("skills/ops/beta/SKILL.md"),
        "---\nname: beta-deploy\ndescription: Deploy a demo page to the preview host\n---\n# Beta deploy\n\nRun the preview deploy and report the URL.\n",
    );
    write(
        &p.join("skills/.dupes/20260101/alpha-site/SKILL.md"),
        "---\nname: alpha-site\ndescription: stale duplicate\n---\nstale\n",
    );
    write(&p.join("skills/web/DESCRIPTION.md"), "Web category\n");
    home
}

#[test]
fn profile_becomes_a_verified_pack_and_copies_its_skills() {
    let root = tmp("verify");
    let home = fake_profile_home(&root);
    let packs_dir = root.join("packs");
    let opts = FromProfileOpts {
        profile: "demo".into(),
        profile_home: home.clone(),
        name: None,
        out_dir: packs_dir.clone(),
        attic_dir: root.join("attic"),
        dry_run: false,
        force: false,
    };
    let rep = from_profile(&opts);
    assert_eq!(rep["ok"], true, "{rep}");
    assert_eq!(rep["status"], "created");
    assert_eq!(rep["pack_id"], "demo");
    assert_eq!(rep["role"], "Demo Builder");
    assert_eq!(rep["skills_copied"], 2);
    assert_eq!(rep["needs_review"], true);
    let examples = rep["examples_count"].as_u64().unwrap();
    assert!((7..=10).contains(&examples), "examples={examples}");
    assert_eq!(rep["eval_cases_count"], 3);

    let pack_file = packs_dir.join("demo.json");
    assert!(pack_file.is_file());
    let doc: serde_json::Value = serde_json::from_str(&std::fs::read_to_string(&pack_file).unwrap()).unwrap();
    assert_eq!(doc["pack_id"], "demo");
    assert_eq!(doc["name"], "Demo Builder Profile Pack");
    assert_eq!(doc["description"], "Demo Builder agent: Ship demo sites and pages that work.");
    assert_eq!(doc["source"]["kind"], "hermes-profile");
    assert_eq!(doc["source"]["profile"], "demo");
    assert_eq!(doc["review"]["status"], "needs_review");
    assert_eq!(doc["skills"].as_array().unwrap().len(), 2);
    let mut sids: Vec<&str> =
        doc["skills"].as_array().unwrap().iter().map(|s| s["skill_id"].as_str().unwrap()).collect();
    sids.sort();
    assert_eq!(sids, vec!["alpha-site", "beta-deploy"]);
    let abstains = doc["examples"]
        .as_array()
        .unwrap()
        .iter()
        .filter(|e| {
            e["messages"].as_array().unwrap().last().unwrap()["content"].as_str().unwrap().starts_with("ABSTAIN")
        })
        .count();
    assert_eq!(abstains, 2);
    for ex in doc["examples"].as_array().unwrap() {
        assert_eq!(ex["needs_review"], true);
    }

    // Skills copied verbatim, hidden .dupes never copied.
    assert_eq!(
        std::fs::read_to_string(packs_dir.join("demo/skills/web/alpha/SKILL.md")).unwrap(),
        std::fs::read_to_string(home.join("demo/skills/web/alpha/SKILL.md")).unwrap()
    );
    assert!(packs_dir.join("demo/skills/web/alpha/references/checklist.md").is_file());
    assert!(packs_dir.join("demo/skills/ops/beta/SKILL.md").is_file());
    assert!(!packs_dir.join("demo/skills/.dupes").exists());
    assert_eq!(rep["skill_files_copied"], 3);

    // The generated pack passes the package verifier (structure + ABSTAIN + untrained self-test).
    let v = verify_all_packs(&packs_dir, &root.join("verify-tmp"));
    assert_eq!(v["ok"], true, "{v}");
    assert_eq!(v["pack_count"], 1);
    assert_eq!(v["reports"][0]["skills"], 2);
    assert_eq!(v["reports"][0]["abstain_examples"], 2);
    assert_eq!(v["reports"][0]["eval_cases"], 3);
    assert_eq!(v["reports"][0]["issues"], json!([]));

    let _ = std::fs::remove_dir_all(&root);
}

#[test]
fn rerun_is_idempotent_and_force_archives_to_attic() {
    let root = tmp("idem");
    let home = fake_profile_home(&root);
    let packs_dir = root.join("packs");
    let attic = root.join("attic");
    let opts = FromProfileOpts {
        profile: "demo".into(),
        profile_home: home.clone(),
        name: Some("custom-demo".into()),
        out_dir: packs_dir.clone(),
        attic_dir: attic.clone(),
        dry_run: false,
        force: false,
    };
    let first = from_profile(&opts);
    assert_eq!(first["status"], "created", "{first}");
    assert_eq!(first["pack_id"], "custom-demo");
    let bytes_before = std::fs::read(packs_dir.join("custom-demo.json")).unwrap();

    // Same args again: reported as existing, nothing rewritten, no duplicates.
    let second = from_profile(&opts);
    assert_eq!(second["ok"], true, "{second}");
    assert_eq!(second["status"], "exists");
    assert!(second["message"].as_str().unwrap().contains("--force"));
    assert_eq!(std::fs::read(packs_dir.join("custom-demo.json")).unwrap(), bytes_before);
    assert!(!attic.exists());
    assert_eq!(std::fs::read_dir(packs_dir).unwrap().flatten().count(), 2);

    // --force archives and regenerates the identical pack (deterministic).
    let forced = from_profile(&FromProfileOpts { force: true, ..opts });
    assert_eq!(forced["ok"], true, "{forced}");
    assert_eq!(forced["status"], "created");
    let archived = forced["archived_to"].as_str().unwrap().to_string();
    assert!(PathBuf::from(&archived).is_dir());
    assert!(PathBuf::from(&archived).join("custom-demo.json").is_file());
    assert!(PathBuf::from(&archived).join("custom-demo/skills/ops/beta/SKILL.md").is_file());
    assert_eq!(std::fs::read(root.join("packs/custom-demo.json")).unwrap(), bytes_before);

    let _ = std::fs::remove_dir_all(&root);
}

#[test]
fn dry_run_reports_writes_and_touches_nothing() {
    let root = tmp("dry");
    let home = fake_profile_home(&root);
    let packs_dir = root.join("packs");
    let rep = from_profile(&FromProfileOpts {
        profile: "demo".into(),
        profile_home: home,
        name: None,
        out_dir: packs_dir.clone(),
        attic_dir: root.join("attic"),
        dry_run: true,
        force: false,
    });
    assert_eq!(rep["ok"], true, "{rep}");
    assert_eq!(rep["status"], "would_create");
    assert_eq!(rep["dry_run"], true);
    let writes: Vec<String> = rep["writes"]
        .as_array()
        .unwrap()
        .iter()
        .map(|w| w.as_str().unwrap().replace('\\', "/"))
        .collect();
    assert_eq!(writes[0], "demo.json");
    assert!(writes.contains(&"demo/skills/web/alpha/SKILL.md".to_string()));
    assert!(writes.contains(&"demo/skills/web/alpha/references/checklist.md".to_string()));
    assert!(!packs_dir.exists());
    assert!(!root.join("attic").exists());

    // Missing profile and empty skills dir are clean errors, not panics.
    let missing = from_profile(&FromProfileOpts {
        profile: "nope".into(),
        profile_home: root.join("profiles"),
        name: None,
        out_dir: packs_dir.clone(),
        attic_dir: root.join("attic"),
        dry_run: true,
        force: false,
    });
    assert_eq!(missing["ok"], false);
    assert!(missing["error"].as_str().unwrap().contains("demo"));

    let _ = std::fs::remove_dir_all(&root);
}
