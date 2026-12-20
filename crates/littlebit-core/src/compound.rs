//! Compound packs: compile two or more verified packs into one training/eval package for a
//! single tiny student model.
//!
//! This is **data-level compounding**, not weight merging. The merged pack carries the union
//! of skills, triggers, examples and eval cases, deduped deterministically, and is a normal
//! pack that `packs verify` and `distill build --packs <compound>` already understand. It does
//! not combine GGUF weights; training a student model from the merged dataset is a separate
//! step.

use crate::hotload::slug_skill_id;
use crate::model::{estimate_tokens, format_params_b, gguf_estimate_mb, CANDIDATE_PARAMS_B};
use crate::packs;
use serde_json::{json, Value as Json};
use std::collections::{BTreeMap, HashMap, HashSet};
use std::path::{Path, PathBuf};

pub struct CompoundOpts {
    /// Output pack slug (`packs/<name>.json` and `packs/<name>/skills/`).
    pub name: String,
    /// Source pack ids; at least two distinct verified packs are required.
    pub packs: Vec<String>,
    pub packs_dir: PathBuf,
    /// Where `--force` archives an old compound pack (`<root>/attic/compound-<slug>-<ts>/`).
    pub attic_dir: PathBuf,
    pub dry_run: bool,
    pub force: bool,
}

fn str_list(v: &Json, key: &str) -> Vec<String> {
    v.get(key)
        .and_then(|x| x.as_array())
        .map(|a| a.iter().filter_map(|x| x.as_str().map(|s| s.to_string())).collect())
        .unwrap_or_default()
}

fn title_from_slug(slug: &str) -> String {
    slug.split(['-', '_'])
        .filter(|w| !w.is_empty())
        .map(|w| {
            let mut c = w.chars();
            match c.next() {
                Some(f) => f.to_uppercase().collect::<String>() + c.as_str(),
                None => String::new(),
            }
        })
        .collect::<Vec<_>>()
        .join(" ")
}

/// Stable key-sorted JSON, used for equality and dedupe keys independent of map order.
fn canonical_json(v: &Json) -> String {
    match v {
        Json::Object(m) => {
            let mut keys: Vec<&String> = m.keys().collect();
            keys.sort();
            let mut out = String::from("{");
            for (i, k) in keys.iter().enumerate() {
                if i > 0 {
                    out.push(',');
                }
                out.push_str(&serde_json::to_string(k).unwrap_or_default());
                out.push(':');
                out.push_str(&canonical_json(&m[*k]));
            }
            out.push('}');
            out
        }
        Json::Array(a) => {
            let mut out = String::from("[");
            for (i, item) in a.iter().enumerate() {
                if i > 0 {
                    out.push(',');
                }
                out.push_str(&canonical_json(item));
            }
            out.push(']');
            out
        }
        other => serde_json::to_string(other).unwrap_or_default(),
    }
}

fn normalize_text(s: &str) -> String {
    s.split_whitespace().collect::<Vec<_>>().join(" ").to_lowercase()
}

fn message_field(msgs: &[Json], role: &str) -> Option<String> {
    msgs.iter()
        .rev()
        .find(|m| m.get("role").and_then(|r| r.as_str()) == Some(role))
        .and_then(|m| m.get("content"))
        .and_then(|c| c.as_str())
        .map(|s| s.to_string())
}

/// Dedupe key for an example: normalized prompt + normalized expected answer.
fn example_key(ex: &Json) -> String {
    let msgs = ex.get("messages").and_then(|m| m.as_array()).map(|a| a.as_slice()).unwrap_or(&[]);
    let prompt = message_field(msgs, "user");
    let expected = message_field(msgs, "assistant");
    match (prompt, expected) {
        (Some(p), Some(e)) => format!("{}|{}", normalize_text(&p), normalize_text(&e)),
        _ => format!("raw:{}", canonical_json(ex)),
    }
}

/// Dedupe key for an eval case: normalized prompt + the expectations (all fields except
/// `name`, `needs_review` and `prompt`). Keeps cases that assert different answers apart.
fn eval_key(ev: &Json) -> String {
    let Some(obj) = ev.as_object() else {
        return format!("raw:{}", canonical_json(ev));
    };
    let prompt = ev.get("prompt").and_then(|p| p.as_str()).map(normalize_text).unwrap_or_default();
    let mut rest: BTreeMap<String, Json> = BTreeMap::new();
    for (k, v) in obj {
        if matches!(k.as_str(), "name" | "needs_review" | "prompt") {
            continue;
        }
        rest.insert(k.clone(), v.clone());
    }
    format!("{}|{}", prompt, canonical_json(&Json::Object(rest.into_iter().collect())))
}

fn remap_skill_id(rec: &mut Json, map: &HashMap<String, String>) {
    if let Some(orig) = rec.get("skill_id").and_then(|x| x.as_str()).map(|s| s.to_string()) {
        if let Some(new) = map.get(&orig) {
            if new != &orig {
                rec["skill_id"] = json!(new);
            }
        }
    }
}

fn merge_triggers_into(skill: &mut Json, extra: &[String]) {
    let Some(obj) = skill.as_object_mut() else {
        return;
    };
    let entry = obj.entry("triggers".to_string()).or_insert_with(|| json!([]));
    let Some(arr) = entry.as_array_mut() else {
        return;
    };
    let mut seen: HashSet<String> = arr.iter().filter_map(|x| x.as_str().map(|s| s.to_lowercase())).collect();
    for t in extra {
        let key = t.to_lowercase();
        if seen.insert(key) {
            arr.push(json!(t));
        }
    }
}

fn collect_files(dir: &Path, out: &mut Vec<PathBuf>, depth: usize) {
    if depth > 8 {
        return;
    }
    let Ok(rd) = std::fs::read_dir(dir) else {
        return;
    };
    let mut entries: Vec<PathBuf> = rd.flatten().map(|e| e.path()).collect();
    entries.sort();
    for p in entries {
        let name = p.file_name().map(|n| n.to_string_lossy().to_string()).unwrap_or_default();
        if name.starts_with('.') {
            continue;
        }
        let meta = match std::fs::symlink_metadata(&p) {
            Ok(m) => m,
            Err(_) => continue,
        };
        if meta.is_dir() {
            collect_files(&p, out, depth + 1);
        } else if meta.is_file() {
            out.push(p);
        }
    }
}

fn archive_existing(
    pack_json: &Path,
    pack_dir: &Path,
    attic_dir: &Path,
    slug: &str,
) -> Result<Option<PathBuf>, String> {
    if !pack_json.exists() && !pack_dir.exists() {
        return Ok(None);
    }
    let ts = crate::now_epoch();
    let mut dest = attic_dir.join(format!("compound-{slug}-{ts}"));
    let mut n = 1usize;
    while dest.exists() {
        dest = attic_dir.join(format!("compound-{slug}-{ts}-{n}"));
        n += 1;
    }
    std::fs::create_dir_all(&dest).map_err(|e| format!("create {}: {e}", dest.display()))?;
    if pack_json.exists() {
        let target = dest.join(format!("{slug}.json"));
        std::fs::rename(pack_json, &target).map_err(|e| format!("archive {}: {e}", pack_json.display()))?;
    }
    if pack_dir.exists() {
        let target = dest.join(slug);
        std::fs::rename(pack_dir, &target).map_err(|e| format!("archive {}: {e}", pack_dir.display()))?;
    }
    Ok(Some(dest))
}

fn temp_verify_root() -> PathBuf {
    let ns = std::time::SystemTime::now().duration_since(std::time::UNIX_EPOCH).map(|d| d.as_nanos()).unwrap_or(0);
    std::env::temp_dir().join(format!("littlebit-compound-verify-{}-{ns}", std::process::id()))
}

/// `compound build`: verify the source packs, merge them into one compound pack, optionally
/// archive an existing compound to `<attic_dir>/compound-<slug>-<ts>/` first, and report
/// before/after counts and size reduction. No expected answers are invented.
pub fn build_compound(opts: &CompoundOpts) -> Json {
    let slug = slug_skill_id(&opts.name, "");
    if slug.is_empty() {
        return json!({"ok": false, "error": "compound name slugifies to nothing (use lowercase letters, digits, hyphens)"});
    }
    // Dedupe repeated source ids while preserving order.
    let mut sources: Vec<String> = Vec::new();
    let mut seen_sources: HashSet<String> = HashSet::new();
    for p in &opts.packs {
        let s = p.trim();
        if s.is_empty() {
            continue;
        }
        if seen_sources.insert(s.to_string()) {
            sources.push(s.to_string());
        }
    }
    if sources.len() < 2 {
        return json!({
            "ok": false,
            "error": format!(
                "compound build requires at least two distinct source packs (got {}). A single pack is not compounded; use it directly.",
                sources.len()
            )
        });
    }

    let tmp_root = temp_verify_root();
    let mut docs: Vec<Json> = Vec::with_capacity(sources.len());
    for source in &sources {
        let pack_path = opts.packs_dir.join(format!("{source}.json"));
        if !pack_path.is_file() {
            let _ = std::fs::remove_dir_all(&tmp_root);
            let available: Vec<String> = packs::list_packs(&opts.packs_dir)
                .iter()
                .filter_map(|p| p["pack_id"].as_str().map(|s| s.to_string()))
                .collect();
            return json!({
                "ok": false,
                "error": format!("source pack '{source}' not found at {} (available: {available:?})", pack_path.display())
            });
        }
        let rep = packs::verify_pack(&opts.packs_dir, source, &tmp_root);
        if rep["ok"] != json!(true) {
            let _ = std::fs::remove_dir_all(&tmp_root);
            return json!({
                "ok": false,
                "error": format!("source pack '{source}' failed verify; fix it before compounding"),
                "source": source,
                "verify": rep
            });
        }
        let text = match std::fs::read_to_string(&pack_path) {
            Ok(t) => t,
            Err(e) => {
                let _ = std::fs::remove_dir_all(&tmp_root);
                return json!({"ok": false, "error": format!("read {}: {e}", pack_path.display())});
            }
        };
        match serde_json::from_str::<Json>(&text) {
            Ok(d) => docs.push(d),
            Err(e) => {
                let _ = std::fs::remove_dir_all(&tmp_root);
                return json!({"ok": false, "error": format!("parse {}: {e}", pack_path.display())});
            }
        }
    }
    let _ = std::fs::remove_dir_all(&tmp_root);

    let pack_json = opts.packs_dir.join(format!("{slug}.json"));
    let pack_dir = opts.packs_dir.join(&slug);
    let exists = pack_json.exists() || pack_dir.exists();
    if exists && !opts.force {
        return json!({
            "ok": false,
            "error": format!("compound pack '{slug}' already exists at {}; pass --force to archive it to {} and rebuild", pack_json.display(), opts.attic_dir.display()),
            "pack_id": slug,
            "exists": true,
        });
    }
    let archive_plan = if exists && opts.force {
        Some(opts.attic_dir.join(format!("compound-{slug}-{}", crate::now_epoch())))
    } else {
        None
    };

    // ---- merge skills (dedupe identical; suffix conflicting ids with -<sourcepack>) ----
    let mut merged_skills: Vec<Json> = Vec::new();
    let mut originals: Vec<Json> = Vec::new();
    let mut skill_index: HashMap<String, usize> = HashMap::new();
    let mut mappings: Vec<HashMap<String, String>> = Vec::with_capacity(docs.len());
    let mut skills_before = 0usize;
    let mut triggers_all: Vec<String> = Vec::new();
    let mut triggers_seen: HashSet<String> = HashSet::new();
    let mut triggers_before = 0usize;

    for (di, doc) in docs.iter().enumerate() {
        let source = &sources[di];
        let mut map: HashMap<String, String> = HashMap::new();
        if let Some(arr) = doc.get("skills").and_then(|x| x.as_array()) {
            for sk in arr {
                skills_before += 1;
                let mut sk = sk.clone();
                let orig_id = sk.get("skill_id").and_then(|x| x.as_str()).unwrap_or("").to_string();
                let trigs = str_list(&sk, "triggers");
                triggers_before += trigs.len();
                for t in &trigs {
                    if triggers_seen.insert(t.to_lowercase()) {
                        triggers_all.push(t.clone());
                    }
                }
                if orig_id.is_empty() {
                    merged_skills.push(sk);
                    originals.push(Json::Null);
                    continue;
                }
                let orig_canon = canonical_json(&sk);
                if let Some(&idx) = skill_index.get(&orig_id) {
                    if canonical_json(&originals[idx]) == orig_canon {
                        // Identical skill: dedupe and union triggers.
                        merge_triggers_into(&mut merged_skills[idx], &trigs);
                        map.insert(orig_id.clone(), orig_id);
                    } else {
                        let mut cand = format!("{orig_id}-{source}");
                        let mut n = 2usize;
                        while skill_index.contains_key(&cand) {
                            cand = format!("{orig_id}-{source}-{n}");
                            n += 1;
                        }
                        sk["skill_id"] = json!(cand);
                        let idx = merged_skills.len();
                        merged_skills.push(sk.clone());
                        originals.push(sk);
                        skill_index.insert(cand.clone(), idx);
                        map.insert(orig_id, cand);
                    }
                } else {
                    let idx = merged_skills.len();
                    merged_skills.push(sk.clone());
                    originals.push(sk);
                    skill_index.insert(orig_id.clone(), idx);
                    map.insert(orig_id.clone(), orig_id);
                }
            }
        }
        mappings.push(map);
    }
    let skills_after = merged_skills.len();
    let triggers_after = triggers_all.len();

    // ---- merge examples (dedupe by normalized prompt + expected) ----
    let mut merged_examples: Vec<Json> = Vec::new();
    let mut example_seen: HashSet<String> = HashSet::new();
    let mut examples_before = 0usize;
    for (di, doc) in docs.iter().enumerate() {
        let map = &mappings[di];
        if let Some(arr) = doc.get("examples").and_then(|x| x.as_array()) {
            for ex in arr {
                examples_before += 1;
                let mut ex = ex.clone();
                remap_skill_id(&mut ex, map);
                let key = example_key(&ex);
                if example_seen.insert(key) {
                    merged_examples.push(ex);
                }
            }
        }
    }
    let examples_after = merged_examples.len();

    // ---- merge eval cases (dedupe by prompt + expectations) ----
    let mut merged_evals: Vec<Json> = Vec::new();
    let mut eval_seen: HashSet<String> = HashSet::new();
    let mut evals_before = 0usize;
    for (di, doc) in docs.iter().enumerate() {
        let map = &mappings[di];
        if let Some(arr) = doc.get("eval_cases").and_then(|x| x.as_array()) {
            for ev in arr {
                evals_before += 1;
                let mut ev = ev.clone();
                remap_skill_id(&mut ev, map);
                let key = eval_key(&ev);
                if eval_seen.insert(key) {
                    merged_evals.push(ev);
                }
            }
        }
    }
    let evals_after = merged_evals.len();

    let name = format!("{} Compound Pack", title_from_slug(&slug));
    let description = format!(
        "Compound of {} verified packs ({}). One training/eval package for a single tiny student model.",
        sources.len(),
        sources.join(", ")
    );
    let review_notes = vec![
        format!(
            "Compound pack compiled from {} verified packs: {}. Skills, examples and eval cases are merged verbatim and deduped; no expected answers were invented.",
            sources.len(),
            sources.join(", ")
        ),
        "Review merged positives and ABSTAIN boundary cases before training; conflicting tasks can interfere in one student model.".to_string(),
        "Compounding builds a unified training/eval dataset; it does not merge GGUF weights.".to_string(),
    ];
    let pack_doc = json!({
        "pack_id": slug,
        "version": "1.0.0",
        "template": "compound",
        "name": name,
        "domain": "compound",
        "description": description,
        "source": {"kind": "compound", "sources": sources},
        "review": {"status": "needs_review", "notes": review_notes},
        "compound": {
            "sources": sources,
            "built_at": crate::now_epoch(),
            "dedupe": {
                "skills_before": skills_before,
                "skills_after": skills_after,
                "examples_before": examples_before,
                "examples_after": examples_after,
                "eval_cases_before": evals_before,
                "eval_cases_after": evals_after,
                "triggers_before": triggers_before,
                "triggers_after": triggers_after,
            }
        },
        "triggers": triggers_all,
        "skills": merged_skills,
        "examples": merged_examples,
        "eval_cases": merged_evals,
    });
    let mut pack_text = serde_json::to_string_pretty(&pack_doc).unwrap_or_default();
    pack_text.push('\n');

    let size_bytes_before: u64 = sources
        .iter()
        .filter_map(|s| std::fs::metadata(opts.packs_dir.join(format!("{s}.json"))).ok())
        .map(|m| m.len())
        .sum();
    let size_bytes_after = pack_text.len() as u64;
    let size_reduction_bytes = size_bytes_before as i64 - size_bytes_after as i64;
    let size_reduction_pct = if size_bytes_before > 0 {
        ((size_bytes_before as f64 - size_bytes_after as f64) / size_bytes_before as f64 * 1000.0).round() / 10.0
    } else {
        0.0
    };

    if opts.dry_run {
        return json!({
            "ok": true,
            "status": if exists { "would_replace" } else { "would_create" },
            "pack_id": slug,
            "pack_path": pack_json.to_string_lossy(),
            "skills_dir": pack_dir.join("skills").to_string_lossy(),
            "sources": sources,
            "skills_before": skills_before,
            "skills_after": skills_after,
            "examples_before": examples_before,
            "examples_after": examples_after,
            "eval_cases_before": evals_before,
            "eval_cases_after": evals_after,
            "triggers_before": triggers_before,
            "triggers_after": triggers_after,
            "dedupe_saved": {
                "skills": skills_before as i64 - skills_after as i64,
                "examples": examples_before as i64 - examples_after as i64,
                "eval_cases": evals_before as i64 - evals_after as i64,
                "triggers": triggers_before as i64 - triggers_after as i64,
            },
            "size_bytes_before": size_bytes_before,
            "size_bytes_after": size_bytes_after,
            "size_reduction_bytes": size_reduction_bytes,
            "size_reduction_pct": size_reduction_pct,
            "archive_to": archive_plan.as_ref().map(|p| p.to_string_lossy().to_string()),
            "review_status": "needs_review",
            "dry_run": true,
            "message": "dry run: nothing written",
        });
    }

    let archived = match archive_existing(&pack_json, &pack_dir, &opts.attic_dir, &slug) {
        Ok(a) => a,
        Err(e) => return json!({"ok": false, "error": e}),
    };

    // Merge source skills/ trees into <slug>/skills/.
    let skills_dst_root = pack_dir.join("skills");
    if let Err(e) = std::fs::create_dir_all(&skills_dst_root) {
        return json!({"ok": false, "error": format!("create {}: {e}", skills_dst_root.display())});
    }
    let mut skill_files_copied = 0usize;
    let mut skill_files_deduped = 0usize;
    let mut skill_files_conflicted = 0usize;
    for source in &sources {
        let src_skills = opts.packs_dir.join(source).join("skills");
        if !src_skills.is_dir() {
            continue;
        }
        let mut files = Vec::new();
        collect_files(&src_skills, &mut files, 0);
        for f in files {
            let Ok(rel) = f.strip_prefix(&src_skills) else {
                continue;
            };
            let dst = skills_dst_root.join(rel);
            if dst.is_file() {
                let same = match (std::fs::read(&f), std::fs::read(&dst)) {
                    (Ok(a), Ok(b)) => a == b,
                    _ => false,
                };
                if same {
                    skill_files_deduped += 1;
                    continue;
                }
                // Different content at the same relative path: keep both by nesting this
                // source pack's copy under skills/<source>/<rel>.
                let alt = skills_dst_root.join(source).join(rel);
                if alt.is_file() {
                    let same_alt = match (std::fs::read(&f), std::fs::read(&alt)) {
                        (Ok(a), Ok(b)) => a == b,
                        _ => false,
                    };
                    if same_alt {
                        continue;
                    }
                }
                if let Some(parent) = alt.parent() {
                    if let Err(e) = std::fs::create_dir_all(parent) {
                        return json!({"ok": false, "error": format!("create {}: {e}", parent.display())});
                    }
                }
                if let Err(e) = std::fs::copy(&f, &alt) {
                    return json!({"ok": false, "error": format!("copy {} -> {}: {e}", f.display(), alt.display())});
                }
                skill_files_conflicted += 1;
                continue;
            }
            if let Some(parent) = dst.parent() {
                if let Err(e) = std::fs::create_dir_all(parent) {
                    return json!({"ok": false, "error": format!("create {}: {e}", parent.display())});
                }
            }
            if let Err(e) = std::fs::copy(&f, &dst) {
                return json!({"ok": false, "error": format!("copy {} -> {}: {e}", f.display(), dst.display())});
            }
            skill_files_copied += 1;
        }
    }
    if let Err(e) = std::fs::write(&pack_json, &pack_text) {
        return json!({"ok": false, "error": format!("write {}: {e}", pack_json.display())});
    }

    json!({
        "ok": true,
        "status": "created",
        "pack_id": slug,
        "name": pack_doc["name"],
        "pack_path": pack_json.to_string_lossy(),
        "skills_dir": skills_dst_root.to_string_lossy(),
        "sources": sources,
        "skills_before": skills_before,
        "skills_after": skills_after,
        "examples_before": examples_before,
        "examples_after": examples_after,
        "eval_cases_before": evals_before,
        "eval_cases_after": evals_after,
        "triggers_before": triggers_before,
        "triggers_after": triggers_after,
        "dedupe_saved": {
            "skills": skills_before as i64 - skills_after as i64,
            "examples": examples_before as i64 - examples_after as i64,
            "eval_cases": evals_before as i64 - evals_after as i64,
            "triggers": triggers_before as i64 - triggers_after as i64,
        },
        "size_bytes_before": size_bytes_before,
        "size_bytes_after": size_bytes_after,
        "size_reduction_bytes": size_reduction_bytes,
        "size_reduction_pct": size_reduction_pct,
        "skill_files_copied": skill_files_copied,
        "skill_files_deduped": skill_files_deduped,
        "skill_files_conflicted": skill_files_conflicted,
        "archived_to": archived.as_ref().map(|p| p.to_string_lossy().to_string()),
        "review_status": "needs_review",
        "dry_run": false,
    })
}

/// `compound list`: every pack carrying `compound` metadata, with source list, counts and
/// dedupe savings. Stable order by pack file name.
pub fn list_compounds(packs_dir: &Path) -> Vec<Json> {
    let mut out = Vec::new();
    let Ok(rd) = std::fs::read_dir(packs_dir) else {
        return out;
    };
    let mut files: Vec<PathBuf> =
        rd.flatten().map(|e| e.path()).filter(|p| p.extension().map(|x| x == "json").unwrap_or(false)).collect();
    files.sort();
    for p in files {
        let Ok(text) = std::fs::read_to_string(&p) else {
            continue;
        };
        let Ok(d) = serde_json::from_str::<Json>(&text) else {
            continue;
        };
        let Some(comp) = d.get("compound").and_then(|c| c.as_object()) else {
            continue;
        };
        let stem = p.file_stem().and_then(|x| x.to_str()).unwrap_or("").to_string();
        let pack_id = d.get("pack_id").and_then(|x| x.as_str()).unwrap_or(&stem).to_string();
        let sources = str_list(&d["compound"], "sources");
        let dedupe = &comp.get("dedupe").cloned().unwrap_or_else(|| json!({}));
        let num = |k: &str| dedupe.get(k).and_then(|x| x.as_u64()).unwrap_or(0);
        let skills_before = num("skills_before");
        let skills_after = num("skills_after").max(d["skills"].as_array().map(|a| a.len() as u64).unwrap_or(0));
        let examples_before = num("examples_before");
        let examples_after = num("examples_after").max(d["examples"].as_array().map(|a| a.len() as u64).unwrap_or(0));
        let evals_before = num("eval_cases_before");
        let evals_after = num("eval_cases_after").max(d["eval_cases"].as_array().map(|a| a.len() as u64).unwrap_or(0));
        out.push(json!({
            "name": d.get("name").and_then(|x| x.as_str()).unwrap_or(&stem),
            "pack_id": pack_id,
            "template": d.get("template").and_then(|x| x.as_str()).unwrap_or("compound"),
            "sources": sources,
            "source_count": sources.len(),
            "skill_count": d["skills"].as_array().map(|a| a.len()).unwrap_or(0),
            "example_count": d["examples"].as_array().map(|a| a.len()).unwrap_or(0),
            "eval_case_count": d["eval_cases"].as_array().map(|a| a.len()).unwrap_or(0),
            "skills_before": skills_before,
            "skills_after": skills_after,
            "examples_before": examples_before,
            "examples_after": examples_after,
            "eval_cases_before": evals_before,
            "eval_cases_after": evals_after,
            "savings": {
                "skills": skills_before.saturating_sub(skills_after),
                "examples": examples_before.saturating_sub(examples_after),
                "eval_cases": evals_before.saturating_sub(evals_after),
            },
            "built_at": comp.get("built_at").and_then(|x| x.as_i64()),
            "review_status": d["review"]["status"].as_str().unwrap_or("unknown"),
            "path": p.to_string_lossy(),
        }));
    }
    out
}

/// `compound verify`: run the normal pack verify on each compound pack plus compound metadata
/// invariants (2+ sources, dedupe block, `needs_review`).
pub fn verify_compounds(packs_dir: &Path, tmp_root: &Path) -> Json {
    let mut reports = Vec::new();
    let mut all_ok = true;
    let Ok(rd) = std::fs::read_dir(packs_dir) else {
        return json!({"ok": true, "compound_count": 0, "reports": []});
    };
    let mut files: Vec<PathBuf> =
        rd.flatten().map(|e| e.path()).filter(|p| p.extension().map(|x| x == "json").unwrap_or(false)).collect();
    files.sort();
    for (idx, p) in files.iter().enumerate() {
        let Ok(text) = std::fs::read_to_string(p) else {
            continue;
        };
        let Ok(d) = serde_json::from_str::<Json>(&text) else {
            continue;
        };
        let Some(comp) = d.get("compound") else {
            continue;
        };
        let stem = p.file_stem().and_then(|x| x.to_str()).unwrap_or("").to_string();
        let mut base = packs::verify_pack(packs_dir, &stem, tmp_root);
        let mut issues: Vec<String> =
            base["issues"].as_array().map(|a| a.iter().map(|i| i.to_string()).collect()).unwrap_or_default();
        // Re-run with a unique idx so the throwaway dataset dir never collides if pack ids share
        // a stem; verify_pack uses idx 0, which is fine because we clean between calls.
        let _ = idx;
        let sources = str_list(comp, "sources");
        if !comp.is_object() {
            issues.push("compound metadata is not an object".into());
        } else if sources.len() < 2 {
            issues.push(format!("compound.sources must list at least 2 packs (got {})", sources.len()));
        }
        match comp.get("dedupe") {
            Some(Json::Object(m)) => {
                for key in ["skills_before", "skills_after", "examples_before", "examples_after"] {
                    if !m.contains_key(key) {
                        issues.push(format!("compound.dedupe missing '{key}'"));
                    }
                }
            }
            _ => issues.push("compound.dedupe metadata missing".into()),
        }
        if d["review"]["status"].as_str() != Some("needs_review") {
            issues.push("compound pack review.status must be needs_review".into());
        }
        let ok = issues.is_empty();
        if !ok {
            all_ok = false;
        }
        if let Some(obj) = base.as_object_mut() {
            obj.insert("ok".into(), json!(ok));
            obj.insert("issues".into(), json!(issues));
            obj.insert("compound".into(), json!(true));
            obj.insert("sources".into(), json!(sources));
        }
        reports.push(base);
    }
    json!({"ok": all_ok, "compound_count": reports.len(), "reports": reports})
}

/// `compound quant-estimate`: estimate dataset tokens and GGUF sizes for candidate tiny
/// parameter counts at 4/5/8 bits. Clearly labelled estimates; no benchmark claims.
pub fn quant_estimate(packs_dir: &Path, pack_id: &str, bits: u32) -> Json {
    let p = packs_dir.join(format!("{pack_id}.json"));
    if !p.is_file() {
        return json!({"ok": false, "error": format!("Pack not found: {pack_id} at {}", p.display())});
    }
    let text = match std::fs::read_to_string(&p) {
        Ok(t) => t,
        Err(e) => return json!({"ok": false, "error": format!("read {}: {e}", p.display())}),
    };
    let doc: Json = match serde_json::from_str(&text) {
        Ok(d) => d,
        Err(e) => return json!({"ok": false, "error": format!("parse {}: {e}", p.display())}),
    };
    let mut dataset_chars = 0usize;
    let mut dataset_tokens = 0usize;
    let mut examples = 0usize;
    if let Some(arr) = doc.get("examples").and_then(|x| x.as_array()) {
        examples = arr.len();
        for ex in arr {
            if let Some(msgs) = ex.get("messages").and_then(|m| m.as_array()) {
                for m in msgs {
                    if let Some(c) = m.get("content").and_then(|x| x.as_str()) {
                        dataset_chars += c.chars().count();
                        dataset_tokens += estimate_tokens(c);
                    }
                }
            }
        }
    }
    let mut eval_chars = 0usize;
    let mut eval_tokens = 0usize;
    let mut eval_cases = 0usize;
    if let Some(arr) = doc.get("eval_cases").and_then(|x| x.as_array()) {
        eval_cases = arr.len();
        for ev in arr {
            if let Some(pr) = ev.get("prompt").and_then(|x| x.as_str()) {
                eval_chars += pr.chars().count();
                eval_tokens += estimate_tokens(pr);
            }
            if let Some(ans) = ev.get("expected").and_then(|x| x.as_str()) {
                eval_chars += ans.chars().count();
                eval_tokens += estimate_tokens(ans);
            }
        }
    }
    let table: Vec<Json> = CANDIDATE_PARAMS_B
        .iter()
        .map(|pb| {
            let g4 = gguf_estimate_mb(*pb, 4.0);
            let g5 = gguf_estimate_mb(*pb, 5.0);
            let g8 = gguf_estimate_mb(*pb, 8.0);
            let selected = gguf_estimate_mb(*pb, bits as f64);
            json!({
                "params_b": pb,
                "params_label": format_params_b(*pb),
                "params": (*pb * 1_000_000_000.0).round() as u64,
                "est_gguf_mb": {"4": g4, "5": g5, "8": g8},
                "est_gguf_mb_at_bits": selected,
            })
        })
        .collect();
    json!({
        "ok": true,
        "pack_id": doc.get("pack_id").and_then(|x| x.as_str()).unwrap_or(pack_id),
        "is_compound": doc.get("compound").is_some(),
        "bits": bits,
        "dataset_tokens": dataset_tokens,
        "dataset_chars": dataset_chars,
        "examples": examples,
        "eval_cases": eval_cases,
        "eval_tokens": eval_tokens,
        "eval_chars": eval_chars,
        "table": table,
        "estimate_method": {
            "tokens": "ceil(chars / 4)",
            "gguf_mb": "params * bits/8 bytes * 1.10 overhead / (1024*1024)",
        },
        "note": "Estimates only. A 4-bit Q4_K_M tiny model is the intended target; actual GGUF size varies with tokenizer, architecture, KV cache and quantizer recipe. No benchmark numbers are claimed.",
    })
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn canonical_json_ignores_key_order_and_normalization_collapses_ws() {
        let a: Json = serde_json::from_str(r#"{"b":1,"a":{"y":2,"x":3}}"#).unwrap();
        let b: Json = serde_json::from_str(r#"{"a":{"x":3,"y":2},"b":1}"#).unwrap();
        assert_eq!(canonical_json(&a), canonical_json(&b));
        assert_eq!(normalize_text("  Hello   World \n"), "hello world");
    }

    #[test]
    fn example_key_uses_prompt_and_expected_only() {
        let ex1 = json!({"messages":[
            {"role":"system","content":"s1"},
            {"role":"user","content":"  Do   it "},
            {"role":"assistant","content":"Done."}
        ]});
        let ex2 = json!({"messages":[
            {"role":"system","content":"s2"},
            {"role":"user","content":"do it"},
            {"role":"assistant","content":"done."}
        ]});
        assert_eq!(example_key(&ex1), example_key(&ex2));
        let ex3 = json!({"messages":[
            {"role":"user","content":"do it"},
            {"role":"assistant","content":"ABSTAIN: nope"}
        ]});
        assert_ne!(example_key(&ex1), example_key(&ex3));
    }
}
