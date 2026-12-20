//! Hot-load: `reflex/hotload.py` — discover `SKILL.md` skills in every library, register them
//! in the competence ledger as `learning` (strictly abstaining), stage one demonstration per
//! skill, match past visible cloud-model turns in `$HERMES_HOME/state.db` against the skills,
//! and keep the file hashes in `hotload_state.json` so a changed skill is re-read.

use crate::dataset::scrub_secrets;
use crate::ledger::{Ledger, SkillRecord};
use serde_json::{json, Value as Json};
use sha2::{Digest, Sha256};
use std::collections::{BTreeMap, HashMap};
use std::path::{Path, PathBuf};

pub struct HotloadOpts {
    pub dirs: Vec<PathBuf>,
    pub state_path: PathBuf,
    pub datasets_dir: PathBuf,
    pub db_path: Option<PathBuf>,
    pub max_history_pairs: usize,
}

#[derive(Clone, Debug)]
pub struct Frontmatter {
    pub name: String,
    pub description: String,
    pub body: String,
}

fn strip_quotes(s: &str) -> String {
    s.trim().trim_matches('"').trim_matches('\'').to_string()
}

/// `_parse_skill_frontmatter`: name and description from the frontmatter (fallback: the parent
/// folder name and the first non-heading line, 180 chars), body kept for the demonstration.
pub fn parse_skill_md(skill_md: &Path) -> Frontmatter {
    let txt = std::fs::read_to_string(skill_md).unwrap_or_default();
    let dir_name =
        skill_md.parent().and_then(|p| p.file_name()).map(|n| n.to_string_lossy().to_string()).unwrap_or_default();
    let mut name = dir_name.clone();
    let mut desc = String::new();
    if txt.starts_with("---") {
        let parts: Vec<&str> = txt.splitn(3, "---").collect();
        if parts.len() >= 3 {
            for line in parts[1].lines() {
                if let Some(v) = line.strip_prefix("name:") {
                    let n = strip_quotes(v);
                    if !n.is_empty() {
                        name = n;
                    }
                } else if let Some(v) = line.strip_prefix("description:") {
                    desc = strip_quotes(v);
                }
            }
        }
    }
    if desc.is_empty() {
        for line in txt.lines() {
            let s = line.trim().trim_start_matches('#').trim();
            if !s.is_empty() && !s.starts_with("---") {
                desc = s.chars().take(180).collect();
                break;
            }
        }
    }
    Frontmatter { name, description: desc, body: txt.chars().take(2000).collect() }
}

/// `_extract_triggers`: the skill's own name as phrases, never words from description prose.
pub fn extract_triggers(name: &str) -> Vec<String> {
    let mut phrases = vec![name.replace(['-', '_'], " ").trim().to_string(), name.trim().to_string()];
    phrases.sort();
    phrases.dedup();
    phrases.into_iter().filter(|p| !p.is_empty()).collect()
}

pub fn slug_skill_id(name: &str, fallback: &str) -> String {
    let mut out = String::new();
    let mut dash = false;
    for c in name.to_lowercase().chars() {
        if c.is_ascii_lowercase() || c.is_ascii_digit() || c == '_' || c == '-' {
            out.push(c);
            dash = false;
        } else if !dash {
            out.push('-');
            dash = true;
        }
    }
    let s = out.trim_matches('-').to_string();
    if s.is_empty() {
        fallback.to_string()
    } else {
        s
    }
}

fn sha16(bytes: &[u8]) -> String {
    let mut h = Sha256::new();
    h.update(bytes);
    let full = h.finalize();
    let hex: String = full.iter().map(|b| format!("{b:02x}")).collect();
    hex.chars().take(16).collect()
}

/// Every `SKILL.md` under `root`, recursively and sorted. Hidden directories (`.dupes`,
/// `.hub`, ...), `node_modules` and `__pycache__` are skipped, and any file with a hidden
/// component in its relative path is dropped.
pub fn find_skill_files(root: &Path) -> Vec<PathBuf> {
    let mut out = Vec::new();
    walk_skill_files(root, &mut out, 0);
    out.sort();
    out
}

fn walk_skill_files(root: &Path, out: &mut Vec<PathBuf>, depth: usize) {
    if depth > 8 {
        return;
    }
    let Ok(rd) = std::fs::read_dir(root) else {
        return;
    };
    let mut entries: Vec<_> = rd.flatten().collect();
    entries.sort_by_key(|e| e.path());
    for e in entries {
        let p = e.path();
        let name = p.file_name().map(|n| n.to_string_lossy().to_string()).unwrap_or_default();
        if e.file_type().map(|t| t.is_dir()).unwrap_or(false) {
            // Skip hidden dirs (any hidden component under the root, `.dupes` included).
            if name.starts_with('.') || name == ".dupes" || name == "node_modules" || name == "__pycache__" {
                continue;
            }
            walk_skill_files(&p, out, depth + 1);
        } else if name == "SKILL.md" {
            // Any hidden component between root and the file excludes it.
            if p.strip_prefix(root)
                .map(|rel| rel.components().any(|c| c.as_os_str().to_string_lossy().starts_with('.')))
                .unwrap_or(false)
            {
                continue;
            }
            out.push(p);
        }
    }
}

fn save_state(path: &Path, st: &Json) -> std::io::Result<()> {
    if let Some(parent) = path.parent() {
        std::fs::create_dir_all(parent)?;
    }
    let tmp = path.with_extension(format!("{}.tmp", std::process::id()));
    std::fs::write(&tmp, serde_json::to_string_pretty(st).unwrap_or_default())?;
    std::fs::rename(&tmp, path)
}

fn load_state(path: &Path) -> Json {
    std::fs::read_to_string(path)
        .ok()
        .and_then(|t| serde_json::from_str::<Json>(&t).ok())
        .unwrap_or_else(|| json!({"skill_hashes": {}, "last_sync_at": 0, "cloud_captures_total": 0}))
}

/// `sync_existing_skills_and_history`: hot-load every SKILL.md under `dirs` into `ledger`, stage
/// demonstrations, match state.db turns, save state. Returns the Python-shaped report.
pub fn sync_existing_skills(ledger: &mut Ledger, opts: &HotloadOpts) -> Json {
    let mut st = load_state(&opts.state_path);
    let mut hashes: BTreeMap<String, String> = st
        .get("skill_hashes")
        .and_then(|v| v.as_object())
        .map(|o| o.iter().map(|(k, v)| (k.clone(), v.as_str().unwrap_or("").to_string())).collect())
        .unwrap_or_default();

    let mut discovered = 0usize;
    let mut new_or_updated: Vec<String> = Vec::new();
    let mut skill_examples: Vec<Json> = Vec::new();

    for root in &opts.dirs {
        if !root.is_dir() {
            continue;
        }
        for smd in find_skill_files(root) {
            discovered += 1;
            let raw = std::fs::read(&smd).unwrap_or_default();
            let digest = sha16(&raw);
            let meta = parse_skill_md(&smd);
            let parent_name =
                smd.parent().and_then(|p| p.file_name()).map(|n| n.to_string_lossy().to_string()).unwrap_or_default();
            let sid = slug_skill_id(&meta.name, &slug_skill_id(&parent_name, "skill"));
            let triggers = extract_triggers(&sid);
            match ledger.get(&sid).cloned() {
                None => {
                    let rec = SkillRecord {
                        skill_id: sid.clone(),
                        title: meta.name.clone(),
                        domain: "hermes-skill".into(),
                        description: if meta.description.is_empty() {
                            format!("Auto-discovered Hermes skill from {parent_name}")
                        } else {
                            meta.description.clone()
                        },
                        triggers,
                        allowed_tools: Vec::new(),
                        read_only: true,
                        examples_collected: 1,
                        examples_trained: 0,
                        eval_pass_rate: 0.0,
                        confidence_floor: crate::ledger::DEFAULT_MIN_CONFIDENCE,
                        min_examples_required: crate::ledger::DEFAULT_MIN_EXAMPLES as i64,
                        trained_model: String::new(),
                        last_trained_at: 0,
                        abstain_policy: "strict".into(),
                    };
                    ledger.insert(rec);
                    new_or_updated.push(sid.clone());
                }
                Some(mut existing) => {
                    let key = smd.to_string_lossy().to_string();
                    if hashes.get(&key).map(|h| h != &digest).unwrap_or(true) {
                        if !meta.description.is_empty() {
                            existing.description = meta.description.clone();
                        }
                        existing.triggers = triggers;
                        ledger.insert(existing);
                        new_or_updated.push(sid.clone());
                    }
                }
            }
            hashes.insert(smd.to_string_lossy().to_string(), digest);
            if !meta.description.is_empty() {
                let body900: String = meta.body.chars().take(900).collect();
                skill_examples.push(json!({
                    "source": format!("hotload_skill:{sid}"),
                    "skill_id": sid,
                    "messages": [
                        {"role": "system", "content": format!("You are executing the local Hermes skill '{}'. Follow its exact workflow or ABSTAIN if untrained.", meta.name)},
                        {"role": "user", "content": format!("When and how should I use the '{}' skill?", meta.name)},
                        {"role": "assistant", "content": scrub_secrets(&format!("{}\n\nKey workflow:\n{}", meta.description, body900))},
                    ]
                }));
            }
        }
    }

    // Retroactively match past visible cloud-model solutions to registered skills.
    let mut matched_history = 0usize;
    if let Some(db) = opts.db_path.as_ref().filter(|p| p.is_file()) {
        if !ledger.skills.is_empty() {
            matched_history = match_history(db, ledger, opts.max_history_pairs, &mut skill_examples);
        }
    }

    let _ = std::fs::create_dir_all(&opts.datasets_dir);
    let hotload_file = opts.datasets_dir.join("hotload_skills.jsonl");
    let mut body = String::new();
    for ex in &skill_examples {
        body.push_str(&serde_json::to_string(ex).unwrap_or_default());
        body.push('\n');
    }
    let _ = std::fs::write(&hotload_file, body);

    let hash_obj: serde_json::Map<String, Json> = hashes.into_iter().map(|(k, v)| (k, Json::String(v))).collect();
    if let Some(o) = st.as_object_mut() {
        o.insert("skill_hashes".into(), Json::Object(hash_obj));
        o.insert("last_sync_at".into(), json!(crate::now_epoch()));
    }
    let _ = save_state(&opts.state_path, &st);

    let ready: Vec<String> = ledger
        .skills
        .iter()
        .filter(|r| r.status() == "learning" && r.examples_collected >= r.min_examples_required)
        .map(|r| r.skill_id.clone())
        .collect();
    json!({
        "ok": true,
        "skills_scanned": discovered,
        "new_or_updated_skills": new_or_updated.iter().take(25).cloned().collect::<Vec<_>>(),
        "new_or_updated_count": new_or_updated.len(),
        "history_traces_matched": matched_history,
        "staged_examples_total": skill_examples.len(),
        "hotload_dataset": hotload_file.to_string_lossy(),
        "ready_to_train_skills": ready.iter().take(20).cloned().collect::<Vec<_>>(),
        "ledger_total_skills": ledger.skills.len(),
    })
}

fn match_history(db: &Path, ledger: &mut Ledger, max_pairs: usize, examples: &mut Vec<Json>) -> usize {
    let Ok(conn) = rusqlite::Connection::open_with_flags(db, rusqlite::OpenFlags::SQLITE_OPEN_READ_ONLY) else {
        return 0;
    };
    let mut rows: Vec<(String, String, String)> = Vec::new();
    if let Ok(mut stmt) = conn.prepare(
        "SELECT session_id, role, content FROM messages \
         WHERE active = 1 AND _compressed_summary = 0 AND role IN ('user', 'assistant') \
         ORDER BY session_id, id ASC",
    ) {
        if let Ok(it) = stmt.query_map([], |r| {
            Ok((
                r.get::<_, Option<String>>(0)?.unwrap_or_default(),
                r.get::<_, Option<String>>(1)?.unwrap_or_default(),
                r.get::<_, Option<String>>(2)?.unwrap_or_default(),
            ))
        }) {
            for row in it.filter_map(|x| x.ok()) {
                rows.push(row);
            }
        }
    }
    let mut by_sess: HashMap<String, Vec<(String, String)>> = HashMap::new();
    let mut order: Vec<String> = Vec::new();
    for (sid, role, content) in rows {
        if !by_sess.contains_key(&sid) {
            order.push(sid.clone());
        }
        by_sess.entry(sid).or_default().push((role, content));
    }
    let mut matched = 0usize;
    let mut skill_hits: HashMap<String, i64> = HashMap::new();
    let mut collected: Vec<(String, Json)> = Vec::new();
    for sid in order {
        if matched >= max_pairs {
            break;
        }
        let turns = &by_sess[&sid];
        let mut i = 0usize;
        while i + 1 < turns.len() && matched < max_pairs {
            let (r0, u_txt) = &turns[i];
            let (r1, a_txt) = &turns[i + 1];
            if r0 != "user" || r1 != "assistant" {
                i += 1;
                continue;
            }
            let u_c = scrub_secrets(u_txt);
            let a_c = scrub_secrets(a_txt);
            if u_c.chars().count() < 8
                || a_c.chars().count() < 16
                || u_c.starts_with("[IMPORTANT:")
                || u_c.starts_with("[CONTEXT COMPACTION")
                || a_c.contains("[PRIOR CONTEXT")
            {
                i += 2;
                continue;
            }
            let (rec, score) = match ledger.match_skill(&u_c) {
                (Some(r), s) => (Some((r.skill_id.clone(), r.title.clone(), r.domain.clone())), s),
                (None, s) => (None, s),
            };
            if let Some((sid_skill, title, domain)) = rec {
                if score >= 0.30 {
                    *skill_hits.entry(sid_skill.clone()).or_insert(0) += 1;
                    collected.push((
                        sid_skill.clone(),
                        json!({
                            "source": format!("history:{sid_skill}"),
                            "skill_id": sid_skill,
                            "messages": [
                                {"role": "system", "content": format!("You are executing the local Hermes skill '{title}' ({domain}).")},
                                {"role": "user", "content": u_c.chars().take(1800).collect::<String>()},
                                {"role": "assistant", "content": a_c.chars().take(1800).collect::<String>()},
                            ]
                        }),
                    ));
                    matched += 1;
                }
            }
            i += 2;
        }
    }
    for (sid, cnt) in skill_hits {
        if let Some(mut rec) = ledger.get(&sid).cloned() {
            if cnt > rec.examples_collected {
                rec.examples_collected = cnt;
                ledger.insert(rec);
            }
        }
    }
    for (_, ex) in collected {
        examples.push(ex);
    }
    matched
}

/// `default_hermes_profile_home`: one profile under `~/.hermes/profiles` is unambiguous and
/// is used; zero or several fall back to `~/.hermes` itself.
pub fn default_hermes_profile_home(home: &Path) -> PathBuf {
    let root = home.join(".hermes");
    let mut found: Vec<PathBuf> = std::fs::read_dir(root.join("profiles"))
        .map(|rd| {
            rd.flatten().filter(|e| e.file_type().map(|t| t.is_dir()).unwrap_or(false)).map(|e| e.path()).collect()
        })
        .unwrap_or_default();
    found.sort();
    if found.len() == 1 {
        found.remove(0)
    } else {
        root
    }
}

/// One cloud-teacher turn for `capture_cloud_turn`.
pub struct CaptureOpts<'a> {
    pub prompt: &'a str,
    pub response: &'a str,
    pub provider: &'a str,
    pub model: &'a str,
    pub tool_calls: Option<&'a Json>,
}

/// `capture_cloud_turn`: append one scrubbed cloud-teacher turn to
/// `<datasets_dir>/cloud_captures.jsonl`, count it on the skill and in the hotload state.
pub fn capture_cloud_turn(state_path: &Path, datasets_dir: &Path, ledger: &mut Ledger, opts: &CaptureOpts<'_>) -> Json {
    let (prompt, response, provider, model, tool_calls) =
        (opts.prompt, opts.response, opts.provider, opts.model, opts.tool_calls);
    let prov_low = provider.to_lowercase();
    if matches!(prov_low.as_str(), "littlebit" | "littlebit-local" | "lb") {
        return json!({"ok": true, "captured": false, "reason": "skip_local_student"});
    }
    let u_c = scrub_secrets(prompt);
    let mut a_c = scrub_secrets(response);
    if let Some(tcs) = tool_calls {
        if a_c.is_empty() {
            if let Some(tc0) = tcs.as_array().and_then(|a| a.first()) {
                let f = tc0.get("function").unwrap_or(tc0);
                let name = f.get("name").cloned().unwrap_or(Json::Null);
                let args = f.get("arguments").cloned().unwrap_or(Json::Null);
                let payload = json!({"name": name, "arguments": args});
                a_c = format!("<tool_call>\n{}\n</tool_call>", serde_json::to_string(&payload).unwrap_or_default());
            }
        }
    }
    if u_c.chars().count() < 10
        || a_c.chars().count() < 16
        || u_c.starts_with("[IMPORTANT:")
        || u_c.starts_with("[CONTEXT COMPACTION")
    {
        return json!({"ok": true, "captured": false, "reason": "low_signal_or_internal"});
    }
    let (rec, score) = ledger.match_skill(&u_c);
    let matched_sid = match rec {
        Some(r) if score >= 0.25 => r.skill_id.clone(),
        _ => "general-hermes".to_string(),
    };
    if let Some(r) = rec {
        let sid = r.skill_id.clone();
        ledger.increment_collected(&sid, 1);
    }
    let _ = std::fs::create_dir_all(datasets_dir);
    let entry = json!({
        "ts": crate::now_epoch(),
        "source": format!("cloud_capture:{}:{}", if provider.is_empty() { "cloud" } else { provider }, if model.is_empty() { "unknown" } else { model }),
        "skill_id": matched_sid,
        "messages": [
            {"role": "system", "content": "You are a sharp, concise local Hermes assistant distilled from verified cloud turns."},
            {"role": "user", "content": u_c.chars().take(2000).collect::<String>()},
            {"role": "assistant", "content": a_c.chars().take(2000).collect::<String>()},
        ],
    });
    let file = datasets_dir.join("cloud_captures.jsonl");
    let mut body = std::fs::read_to_string(&file).unwrap_or_default();
    body.push_str(&serde_json::to_string(&entry).unwrap_or_default());
    body.push('\n');
    let _ = std::fs::write(&file, body);

    let mut st = load_state(state_path);
    let total = st.get("cloud_captures_total").and_then(|v| v.as_i64()).unwrap_or(0) + 1;
    if let Some(o) = st.as_object_mut() {
        o.insert("cloud_captures_total".into(), json!(total));
    }
    let _ = save_state(state_path, &st);

    json!({
        "ok": true,
        "captured": true,
        "matched_skill": matched_sid,
        "cloud_captures_total": total,
    })
}

/// `hotload_status`: tracked skill files, capture count, ready-to-train list and ledger totals.
pub fn hotload_status(state_path: &Path, ledger: &Ledger, datasets_dir: &Path) -> Json {
    let st = load_state(state_path);
    let n = st.get("skill_hashes").and_then(|v| v.as_object()).map(|o| o.len()).unwrap_or(0);
    let captures = std::fs::read_to_string(datasets_dir.join("cloud_captures.jsonl"))
        .map(|t| t.lines().filter(|l| !l.trim().is_empty()).count())
        .unwrap_or(0);
    let ready: Vec<String> = ledger
        .skills
        .iter()
        .filter(|r| r.status() == "learning" && r.examples_collected >= r.min_examples_required)
        .map(|r| r.skill_id.clone())
        .collect();
    let count = |s: &str| ledger.skills.iter().filter(|r| r.status() == s).count();
    json!({
        "ok": true,
        "tracked_skill_files": n,
        "last_sync_at": st.get("last_sync_at").and_then(|v| v.as_i64()).unwrap_or(0),
        "cloud_captures_count": captures,
        "ready_to_train_count": ready.len(),
        "ready_to_train_skills": ready.iter().take(20).cloned().collect::<Vec<_>>(),
        "ledger": {
            "total": ledger.skills.len(),
            "mastered": count("mastered"),
            "learning": count("learning"),
            "untrained": count("untrained"),
        },
    })
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn parses_frontmatter_and_triggers() {
        let root = std::env::temp_dir().join(format!(
            "lb-hl-{}-{}",
            std::process::id(),
            std::time::SystemTime::now().duration_since(std::time::UNIX_EPOCH).unwrap().as_nanos()
        ));
        let dir = root.join("internal-comms");
        std::fs::create_dir_all(&dir).unwrap();
        std::fs::write(
            dir.join("SKILL.md"),
            "---\nname: internal-comms\ndescription: Write status updates\n---\n# Internal comms\nBody text\n",
        )
        .unwrap();
        let fm = parse_skill_md(&dir.join("SKILL.md"));
        assert_eq!(fm.name, "internal-comms");
        assert_eq!(fm.description, "Write status updates");
        let trig = extract_triggers("internal-comms");
        assert_eq!(trig, vec!["internal comms".to_string(), "internal-comms".to_string()]);
        let _ = std::fs::remove_dir_all(&root);
    }
}
