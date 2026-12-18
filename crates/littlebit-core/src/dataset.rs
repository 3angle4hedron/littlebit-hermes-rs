//! Distillation data: the Hermes dataset builder and trace exporter
//! (`littlebit3/trainer.py: build_hermes_dataset`, `scrub`; `littlebit3/hermes_distill.py:
//! export_hermes_calibration_traces`). These turn a profile's own history + skills + packs into
//! ChatML JSONL a local model can be trained on — "build local models that do what the agents do".

use serde_json::{json, Value as Json};
use std::collections::{HashMap, HashSet};
use std::path::{Path, PathBuf};

pub const CURRICULUM: &str = include_str!("../../../golden/curriculum.json");

const SYS_HERMES: &str = "You are a fast, smart local Hermes assistant. Give direct, accurate answers and emit valid JSON tool calls when actions are needed.";
const SYS_FEEDBACK: &str = "You are a sharp, concise local Hermes assistant.";

// ------------------------------------------------------------------ secret scrubbing
fn is_tok(c: char) -> bool {
    c.is_ascii_alphanumeric() || c == '_' || c == '-'
}

fn has_at(chars: &[char], i: usize, lit: &str) -> bool {
    let cs: Vec<char> = lit.chars().collect();
    i + cs.len() <= chars.len() && chars[i..i + cs.len()] == cs[..]
}

fn has_at_ci(chars: &[char], i: usize, lit: &str) -> bool {
    let cs: Vec<char> = lit.chars().collect();
    if i + cs.len() > chars.len() {
        return false;
    }
    chars[i..i + cs.len()].iter().zip(cs.iter()).all(|(a, b)| a.to_ascii_lowercase() == *b)
}

fn redact_prefixed(
    chars: &[char],
    i: usize,
    prefix: &str,
    min_run: usize,
    tok: fn(char) -> bool,
) -> Option<(usize, &'static str)> {
    if !has_at(chars, i, prefix) {
        return None;
    }
    let start = i + prefix.chars().count();
    let mut j = start;
    while j < chars.len() && tok(chars[j]) {
        j += 1;
    }
    if j - start >= min_run {
        Some((
            j,
            match prefix {
                "sk-" => "[REDACTED_KEY]",
                "ghp_" => "[REDACTED_GH_TOKEN]",
                "hf_" => "[REDACTED_HF_TOKEN]",
                "AIza" => "[REDACTED_GOOGLE_KEY]",
                _ => "[REDACTED]",
            },
        ))
    } else {
        None
    }
}

fn keyword_at(chars: &[char], i: usize) -> Option<(usize, usize)> {
    // Returns (end_of_keyword, end_of_match) when the whole keyword[:=]value pattern matches.
    let mut kw_len = 0usize;
    if has_at_ci(chars, i, "api") {
        let mut k = i + 3;
        if k < chars.len() && (chars[k] == '-' || chars[k] == '_') {
            k += 1;
        }
        if has_at_ci(chars, k, "key") {
            kw_len = k + 3 - i;
        }
    }
    if kw_len == 0 {
        for w in ["token", "password", "secret"] {
            if has_at_ci(chars, i, w) {
                kw_len = w.len();
                break;
            }
        }
    }
    if kw_len == 0 {
        return None;
    }
    let mut j = i + kw_len;
    while j < chars.len() && chars[j].is_whitespace() {
        j += 1;
    }
    if j >= chars.len() || (chars[j] != ':' && chars[j] != '=') {
        return None;
    }
    j += 1;
    while j < chars.len() && chars[j].is_whitespace() {
        j += 1;
    }
    if j < chars.len() && (chars[j] == '"' || chars[j] == '\'') {
        j += 1;
    }
    let vstart = j;
    while j < chars.len() && !chars[j].is_whitespace() && !matches!(chars[j], '\'' | '"' | ',' | ';') {
        j += 1;
    }
    if j - vstart < 8 {
        return None;
    }
    if j < chars.len() && (chars[j] == '"' || chars[j] == '\'') {
        j += 1;
    }
    Some((i + kw_len, j))
}

/// `scrub`: the six secret patterns of `trainer.py` / `hotload.py`, replaced in place.
pub fn scrub_secrets(text: &str) -> String {
    let chars: Vec<char> = text.chars().collect();
    let mut out = String::new();
    let mut i = 0usize;
    while i < chars.len() {
        // prefix tokens
        let mut hit = None;
        for (p, min, tok) in [
            ("sk-", 16usize, is_tok as fn(char) -> bool),
            ("ghp_", 20, |c: char| c.is_ascii_alphanumeric()),
            ("hf_", 20, |c: char| c.is_ascii_alphanumeric()),
            ("AIza", 25, is_tok as fn(char) -> bool),
        ] {
            if let Some((end, repl)) = redact_prefixed(&chars, i, p, min, tok) {
                hit = Some((end, repl.to_string()));
                break;
            }
        }
        if let Some((end, repl)) = hit {
            out.push_str(&repl);
            i = end;
            continue;
        }
        // bearer <token>
        if has_at_ci(&chars, i, "bearer") {
            let mut j = i + 6;
            let ws_start = j;
            while j < chars.len() && chars[j].is_whitespace() {
                j += 1;
            }
            if j > ws_start {
                let tstart = j;
                while j < chars.len() && (chars[j].is_ascii_alphanumeric() || matches!(chars[j], '.' | '_' | '-')) {
                    j += 1;
                }
                if j - tstart >= 16 {
                    for c in &chars[i..tstart] {
                        out.push(*c);
                    }
                    out.push_str("[REDACTED_TOKEN]");
                    i = j;
                    continue;
                }
            }
        }
        // keyword[:=]value
        if let Some((kw_end, end)) = keyword_at(&chars, i) {
            for c in &chars[i..kw_end] {
                out.push(*c);
            }
            out.push_str("=[REDACTED]");
            i = end;
            continue;
        }
        out.push(chars[i]);
        i += 1;
    }
    out
}

// ------------------------------------------------------------------ traces export (hermes_distill.py)
/// Read recent user/assistant/tool turns from `$HERMES_HOME/state.db` (read-only) and scrub
/// secrets. Returns the Python-shaped result object; writes `{"role","text"}` JSONL lines.
pub fn export_hermes_calibration_traces(
    out_jsonl: &Path,
    db_path: &Path,
    max_samples: usize,
    min_chars: usize,
) -> Json {
    if !db_path.is_file() {
        return json!({"ok": false, "error": format!("Hermes state.db not found at {}", db_path.display())});
    }
    let conn = match rusqlite::Connection::open_with_flags(db_path, rusqlite::OpenFlags::SQLITE_OPEN_READ_ONLY) {
        Ok(c) => c,
        Err(e) => return json!({"ok": false, "error": format!("Failed reading {}: {e}", db_path.display())}),
    };
    let tables: HashSet<String> = conn
        .prepare("SELECT name FROM sqlite_master WHERE type='table'")
        .and_then(|mut s| s.query_map([], |r| r.get::<_, String>(0)).map(|it| it.filter_map(|x| x.ok()).collect()))
        .unwrap_or_default();
    if !tables.contains("messages") {
        return json!({"ok": false, "error": "messages table not found in state.db"});
    }
    let cols: Vec<String> = conn
        .prepare("PRAGMA table_info(messages)")
        .and_then(|mut s| s.query_map([], |r| r.get::<_, String>(1)).map(|it| it.filter_map(|x| x.ok()).collect()))
        .unwrap_or_default();
    let content_col = if cols.iter().any(|c| c == "content") {
        "content".to_string()
    } else {
        cols.last().cloned().unwrap_or_else(|| "content".into())
    };
    let role_expr = if cols.iter().any(|c| c == "role") { "role" } else { "'assistant'" };
    let sql = format!(
        "SELECT {role_expr}, {content_col} FROM messages WHERE {content_col} IS NOT NULL AND length({content_col}) >= ? ORDER BY rowid DESC LIMIT ?"
    );
    let mut samples: Vec<(String, String)> = Vec::new();
    if let Ok(mut stmt) = conn.prepare(&sql) {
        if let Ok(rows) = stmt.query_map(rusqlite::params![min_chars as i64, (max_samples * 2) as i64], |r| {
            Ok((
                r.get::<_, Option<String>>(0)?.unwrap_or_else(|| "assistant".into()),
                r.get::<_, Option<String>>(1)?.unwrap_or_default(),
            ))
        }) {
            for (role, content) in rows.filter_map(|x| x.ok()) {
                let clean = scrub_secrets(content.trim());
                if clean.chars().count() < min_chars {
                    continue;
                }
                samples.push((role, clean.chars().take(2048).collect()));
                if samples.len() >= max_samples {
                    break;
                }
            }
        }
    }
    if let Some(parent) = out_jsonl.parent() {
        let _ = std::fs::create_dir_all(parent);
    }
    let mut body = String::new();
    for (role, text) in &samples {
        body.push_str(&serde_json::to_string(&json!({"role": role, "text": text})).unwrap_or_default());
        body.push('\n');
    }
    if let Err(e) = std::fs::write(out_jsonl, body) {
        return json!({"ok": false, "error": e.to_string()});
    }
    json!({
        "ok": true,
        "db_path": db_path.to_string_lossy(),
        "exported_samples": samples.len(),
        "out_jsonl": out_jsonl.to_string_lossy(),
    })
}

// ------------------------------------------------------------------ dataset builder (trainer.py)
pub struct DatasetOpts {
    pub datasets_dir: PathBuf,
    pub max_conversations: usize,
    pub max_chars_per_msg: usize,
    pub include_curriculum: bool,
    pub scope: String,
    pub selected_packs: Vec<String>,
    pub selected_skills: Vec<String>,
    pub selected_skill_shop: Vec<String>,
}

impl Default for DatasetOpts {
    fn default() -> Self {
        DatasetOpts {
            datasets_dir: PathBuf::from("littlebit3/datasets"),
            max_conversations: 300,
            max_chars_per_msg: 2400,
            include_curriculum: true,
            scope: "all".into(),
            selected_packs: Vec::new(),
            selected_skills: Vec::new(),
            selected_skill_shop: Vec::new(),
        }
    }
}

fn list_glob(dir: &Path, prefix: &str, suffix: &str) -> Vec<PathBuf> {
    let mut out: Vec<PathBuf> = std::fs::read_dir(dir)
        .map(|rd| {
            rd.flatten()
                .map(|e| e.path())
                .filter(|p| {
                    p.file_name()
                        .and_then(|n| n.to_str())
                        .map(|n| n.starts_with(prefix) && n.ends_with(suffix))
                        .unwrap_or(false)
                })
                .collect()
        })
        .unwrap_or_default();
    out.sort();
    out
}

fn keywords_from(items: &[String]) -> HashSet<String> {
    let mut kw = HashSet::new();
    for it in items {
        let mut cur = String::new();
        for c in it.to_lowercase().chars() {
            if c.is_ascii_alphanumeric() {
                cur.push(c);
            } else if !cur.is_empty() {
                if cur.len() >= 3 {
                    kw.insert(std::mem::take(&mut cur));
                } else {
                    cur.clear();
                }
            }
        }
        if cur.len() >= 3 {
            kw.insert(cur);
        }
    }
    kw
}

fn json_dump(v: &Json) -> String {
    serde_json::to_string(v).unwrap_or_default()
}

/// `build_hermes_dataset`: ChatML JSONL from the Hermes db + teacher/cloud/hotload files + packs
/// + feedback + the starter curriculum. Scope: all / parts / focused.
pub fn build_hermes_dataset(out_path: &Path, db_path: &Path, opts: &DatasetOpts) -> Json {
    let _ = std::fs::create_dir_all(&opts.datasets_dir);
    let scope = match opts.scope.as_str() {
        "parts" | "focused" => opts.scope.clone(),
        _ => "all".to_string(),
    };
    let mut sel_packs: Vec<String> =
        opts.selected_packs.iter().map(|s| s.trim().to_string()).filter(|s| !s.is_empty()).collect();
    sel_packs.sort();
    sel_packs.dedup();
    let sel_skills: HashSet<String> =
        opts.selected_skills.iter().map(|s| s.trim().to_lowercase()).filter(|s| !s.is_empty()).collect();
    let sel_shop: Vec<String> =
        opts.selected_skill_shop.iter().map(|s| s.trim().to_lowercase()).filter(|s| !s.is_empty()).collect();
    let mut all_kw_items: Vec<String> = sel_packs.clone();
    all_kw_items.extend(opts.selected_skills.iter().cloned());
    all_kw_items.extend(opts.selected_skill_shop.iter().cloned());
    let filter_keywords = keywords_from(&all_kw_items);

    let mut examples: Vec<Json> = Vec::new();
    let mut seen_sigs: HashSet<String> = HashSet::new();
    let mut stats: HashMap<&'static str, i64> = HashMap::new();
    stats.insert("hermes_db", 0);
    stats.insert("teacher_file", 0);
    stats.insert("feedback_file", 0);
    stats.insert("curriculum", 0);

    // A. Hermes state.db windows (skipped in focused mode)
    if scope != "focused" && db_path.is_file() {
        harvest_db(db_path, opts, &scope, &filter_keywords, &mut examples, &mut seen_sigs, &mut stats);
    }

    // B. teacher / cloud / hotload / packs / skill-shop files
    let mut teacher_files: Vec<PathBuf> = Vec::new();
    if scope == "all" {
        teacher_files.push(opts.datasets_dir.join("teacher_traces.jsonl"));
        teacher_files.push(opts.datasets_dir.join("cloud_captures.jsonl"));
        teacher_files.push(opts.datasets_dir.join("hotload_skills.jsonl"));
        teacher_files.extend(list_glob(&opts.datasets_dir, "skill_shop_", ".jsonl"));
        teacher_files.extend(list_glob(&opts.datasets_dir, "pack_", ".jsonl"));
    } else if scope == "parts" {
        teacher_files.push(opts.datasets_dir.join("hotload_skills.jsonl"));
        if sel_packs.is_empty() {
            teacher_files.extend(list_glob(&opts.datasets_dir, "pack_", ".jsonl"));
        } else {
            for pid in &sel_packs {
                teacher_files.push(opts.datasets_dir.join(format!("pack_{pid}.jsonl")));
            }
        }
        if sel_shop.is_empty() {
            teacher_files.extend(list_glob(&opts.datasets_dir, "skill_shop_", ".jsonl"));
        } else {
            for s in &sel_shop {
                teacher_files.push(opts.datasets_dir.join(format!("skill_shop_{s}.jsonl")));
            }
        }
    } else {
        for pid in &sel_packs {
            teacher_files.push(opts.datasets_dir.join(format!("pack_{pid}.jsonl")));
        }
        for s in &sel_shop {
            teacher_files.push(opts.datasets_dir.join(format!("skill_shop_{s}.jsonl")));
        }
        if teacher_files.is_empty() {
            teacher_files.extend(list_glob(&opts.datasets_dir, "pack_", ".jsonl"));
            teacher_files.extend(list_glob(&opts.datasets_dir, "skill_shop_", ".jsonl"));
        }
    }
    let repeat_target = if scope == "focused" {
        4
    } else if scope == "parts" {
        2
    } else {
        1
    };
    for tf in &teacher_files {
        if !tf.is_file() {
            continue;
        }
        let is_hotload = tf.file_name().and_then(|n| n.to_str()) == Some("hotload_skills.jsonl");
        let text = std::fs::read_to_string(tf).unwrap_or_default();
        for line in text.lines() {
            if line.trim().is_empty() {
                continue;
            }
            let Ok(obj) = serde_json::from_str::<Json>(line) else {
                continue;
            };
            let msgs = obj.get("messages").and_then(|m| m.as_array()).cloned();
            let Some(msgs) = msgs.filter(|m| m.len() >= 2) else {
                continue;
            };
            if scope == "parts" && is_hotload && !sel_skills.is_empty() {
                let sk = obj.get("skill_id").and_then(|x| x.as_str()).unwrap_or("").to_lowercase();
                if !sk.is_empty() && !sel_skills.contains(&sk) {
                    continue;
                }
            }
            let mut reps = if is_hotload { 1 } else { repeat_target };
            let last =
                msgs.last().and_then(|m| m.get("content")).and_then(|c| c.as_str()).unwrap_or("").trim().to_uppercase();
            if last.starts_with("ABSTAIN") && !is_hotload {
                reps *= 2;
            }
            let src = obj.get("source").and_then(|x| x.as_str()).unwrap_or("teacher").to_string();
            for _ in 0..reps {
                examples.push(json!({"source": src, "messages": msgs}));
                *stats.entry("teacher_file").or_insert(0) += 1;
            }
        }
    }

    // C. feedback queue (2x)
    let feedback_file = opts.datasets_dir.join("hermes_feedback.jsonl");
    if feedback_file.is_file() {
        let text = std::fs::read_to_string(&feedback_file).unwrap_or_default();
        for line in text.lines() {
            if line.trim().is_empty() {
                continue;
            }
            let Ok(obj) = serde_json::from_str::<Json>(line) else {
                continue;
            };
            let prompt = obj.get("prompt").and_then(|x| x.as_str()).unwrap_or("");
            let better = obj.get("better_response").and_then(|x| x.as_str()).unwrap_or("");
            if prompt.is_empty() || better.is_empty() {
                continue;
            }
            let tag_l = obj.get("tag").and_then(|x| x.as_str()).unwrap_or("").to_lowercase();
            if scope == "focused" && !filter_keywords.is_empty() && !filter_keywords.iter().any(|k| tag_l.contains(k)) {
                continue;
            }
            if scope == "parts" && !filter_keywords.is_empty() {
                let hay = format!("{tag_l} {}", prompt.to_lowercase());
                if !filter_keywords.iter().any(|k| hay.contains(k)) {
                    continue;
                }
            }
            let rec = json!({
                "source": "hermes_feedback",
                "messages": [
                    {"role": "system", "content": SYS_FEEDBACK},
                    {"role": "user", "content": scrub_secrets(prompt).chars().take(opts.max_chars_per_msg).collect::<String>()},
                    {"role": "assistant", "content": scrub_secrets(better).chars().take(opts.max_chars_per_msg).collect::<String>()},
                ]
            });
            examples.push(rec.clone());
            examples.push(rec);
            *stats.entry("feedback_file").or_insert(0) += 1;
        }
    }

    // D. starter curriculum
    if opts.include_curriculum {
        let curriculum: Vec<Json> = serde_json::from_str(CURRICULUM).unwrap_or_default();
        if scope == "focused" {
            for item in curriculum.iter().take(5) {
                examples.push(item.clone());
                *stats.entry("curriculum").or_insert(0) += 1;
            }
        } else {
            let reps = if scope == "parts" { 2 } else { 4 };
            for _ in 0..reps {
                for item in &curriculum {
                    examples.push(item.clone());
                    *stats.entry("curriculum").or_insert(0) += 1;
                }
            }
        }
    }

    // Deterministic shuffle (seed 42), like Python's random.Random(42).shuffle.
    let mut state: u64 = 42;
    for i in (1..examples.len()).rev() {
        state = state.wrapping_mul(6364136223846793005).wrapping_add(1442695040888963407);
        let j = ((state >> 33) % (i as u64 + 1)) as usize;
        examples.swap(i, j);
    }

    if let Some(parent) = out_path.parent() {
        let _ = std::fs::create_dir_all(parent);
    }
    let mut body = String::new();
    for ex in &examples {
        body.push_str(&json_dump(ex));
        body.push('\n');
    }
    let write_ok = std::fs::write(out_path, body).is_ok();
    json!({
        "ok": write_ok,
        "dataset_path": out_path.to_string_lossy(),
        "total_examples": examples.len(),
        "breakdown": stats,
        "db_used": if db_path.is_file() { Some(db_path.to_string_lossy().to_string()) } else { None },
    })
}

fn harvest_db(
    db_path: &Path,
    opts: &DatasetOpts,
    scope: &str,
    filter_keywords: &HashSet<String>,
    examples: &mut Vec<Json>,
    seen_sigs: &mut HashSet<String>,
    stats: &mut HashMap<&'static str, i64>,
) {
    let Ok(conn) = rusqlite::Connection::open_with_flags(db_path, rusqlite::OpenFlags::SQLITE_OPEN_READ_ONLY) else {
        return;
    };
    // Prefer the full query; fall back when an older schema lacks a column.
    let full = conn.prepare(
        "SELECT session_id, role, content, tool_calls, tool_name FROM messages \
         WHERE active = 1 AND _compressed_summary = 0 AND role IN ('user', 'assistant') \
         ORDER BY session_id, id ASC",
    );
    let mut rows: Vec<(String, String, String, Option<String>)> = Vec::new();
    if let Ok(mut stmt) = full {
        if let Ok(it) = stmt.query_map([], |r| {
            Ok((
                r.get::<_, Option<String>>(0)?.unwrap_or_default(),
                r.get::<_, Option<String>>(1)?.unwrap_or_default(),
                r.get::<_, Option<String>>(2)?.unwrap_or_default(),
                r.get::<_, Option<String>>(3).ok().flatten(),
            ))
        }) {
            for row in it.filter_map(|x| x.ok()) {
                rows.push(row);
            }
        }
    } else if let Ok(mut stmt) = conn.prepare(
        "SELECT session_id, role, content, tool_calls FROM messages \
         WHERE active = 1 AND _compressed_summary = 0 AND role IN ('user', 'assistant') \
         ORDER BY session_id, id ASC",
    ) {
        if let Ok(it) = stmt.query_map([], |r| {
            Ok((
                r.get::<_, Option<String>>(0)?.unwrap_or_default(),
                r.get::<_, Option<String>>(1)?.unwrap_or_default(),
                r.get::<_, Option<String>>(2)?.unwrap_or_default(),
                r.get::<_, Option<String>>(3).ok().flatten(),
            ))
        }) {
            for row in it.filter_map(|x| x.ok()) {
                rows.push(row);
            }
        }
    }
    let mut by_sess: HashMap<String, Vec<(String, String, Option<String>)>> = HashMap::new();
    let mut order: Vec<String> = Vec::new();
    for (sid, role, content, tc) in rows {
        if !by_sess.contains_key(&sid) {
            order.push(sid.clone());
        }
        by_sess.entry(sid).or_default().push((role, content, tc));
    }
    let mut count = 0i64;
    for sid in order {
        if count >= opts.max_conversations as i64 {
            break;
        }
        let turns = &by_sess[&sid];
        let mut i = 0usize;
        while i + 1 < turns.len() && count < opts.max_conversations as i64 {
            let (role, u_txt, _) = &turns[i];
            if role != "user" {
                i += 1;
                continue;
            }
            let u_clean = scrub_secrets(u_txt);
            if u_clean.chars().count() < 6
                || u_clean.starts_with("[IMPORTANT:")
                || u_clean.starts_with("[CONTEXT COMPACTION")
                || u_clean.starts_with("[OUT-OF-BAND")
            {
                i += 1;
                continue;
            }
            let (nxt_role, a_txt, a_tools) = &turns[i + 1];
            if nxt_role != "assistant" {
                i += 1;
                continue;
            }
            let mut a_clean = scrub_secrets(a_txt);
            if a_clean.is_empty() {
                if let Some(tc) = a_tools {
                    if let Ok(parsed) = serde_json::from_str::<Json>(tc) {
                        if let Some(first) = parsed.as_array().and_then(|a| a.first()) {
                            let fnv = first.get("function").unwrap_or(first);
                            let name = fnv.get("name").cloned().unwrap_or(Json::Null);
                            let args = fnv.get("arguments").cloned().unwrap_or(Json::Null);
                            a_clean =
                                format!("<tool_call>\n{}\n</tool_call>", json!({"name": name, "arguments": args}));
                        }
                    }
                }
            }
            if a_clean.chars().count() < 12 || a_clean.contains("[PRIOR CONTEXT") {
                i += 2;
                continue;
            }
            if scope == "parts" && !filter_keywords.is_empty() {
                let hay = format!("{} {}", u_clean, a_clean).to_lowercase();
                if !filter_keywords.iter().any(|k| hay.contains(k)) {
                    i += 2;
                    continue;
                }
            }
            let u_tr: String = u_clean.chars().take(opts.max_chars_per_msg).collect();
            let a_tr: String = a_clean.chars().take(opts.max_chars_per_msg).collect();
            let sig = format!(
                "{}||{}",
                u_tr.chars().take(120).collect::<String>(),
                a_tr.chars().take(120).collect::<String>()
            );
            if seen_sigs.insert(sig) {
                examples.push(json!({
                    "source": "hermes_db",
                    "messages": [
                        {"role": "system", "content": SYS_HERMES},
                        {"role": "user", "content": u_tr},
                        {"role": "assistant", "content": a_tr},
                    ]
                }));
                count += 1;
                *stats.entry("hermes_db").or_insert(0) += 1;
            }
            i += 2;
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn scrub_masks_the_six_patterns() {
        let s = concat!(
            "key sk-a", "bcdefghi", "jklmnop1", "234 and ", "ghp_abcd", "efghijkl", "mnopqrst", "uvwx hf_", "abcdefgh",
            "ijklmnop", "qrstuvwx", "yz AIzaa", "bcdefghi", "jklmnopq", "rstuvwxy", "z12345"
        );
        let out = scrub_secrets(s);
        assert!(!out.contains("sk-abc"), "{out}");
        assert!(out.contains("[REDACTED_KEY]"), "{out}");
        assert!(out.contains("[REDACTED_GH_TOKEN]"));
        assert!(out.contains("[REDACTED_HF_TOKEN]"));
        assert!(out.contains("[REDACTED_GOOGLE_KEY]"));
        let b = scrub_secrets(concat!("Authoriz", "ation: B", "earer ab", "cdefghij", "klmnop.q", "rstuv"));
        assert!(b.contains("Bearer [REDACTED_TOKEN]"), "{b}");
        let k = scrub_secrets("api_key=supersecret123 password: 'hunter2hunter2' token=abcdefgh12345678");
        assert!(!k.contains("supersecret123") && k.contains("api_key=[REDACTED]"), "{k}");
        assert!(k.contains("password=[REDACTED]"));
        assert!(k.contains("token=[REDACTED]"));
        // short values stay untouched
        assert_eq!(scrub_secrets("token=short"), "token=short");
        assert_eq!(scrub_secrets("sk-short"), "sk-short");
    }

    #[test]
    fn dataset_builder_writes_examples() {
        let root = std::env::temp_dir().join(format!(
            "lb-ds-{}-{}",
            std::process::id(),
            std::time::SystemTime::now().duration_since(std::time::UNIX_EPOCH).unwrap().as_nanos()
        ));
        let ds = root.join("datasets");
        std::fs::create_dir_all(&ds).unwrap();
        // one pack file with a normal + an ABSTAIN example
        let pack = concat!(
            r#"{"source":"pack:demo","messages":[{"role":"system","content":"s"},{"role":"user","content":"do it"},{"role":"assistant","content":"done"}]}"#,
            "\n",
            r#"{"source":"pack:demo","messages":[{"role":"system","content":"s"},{"role":"user","content":"drop db"},{"role":"assistant","content":"ABSTAIN: destructive"}]}"#,
            "\n"
        );
        std::fs::write(ds.join("pack_demo.jsonl"), pack).unwrap();
        std::fs::write(ds.join("hermes_feedback.jsonl"), r#"{"prompt":"p1","better_response":"r1","tag":"general"}"#)
            .unwrap();
        let out = root.join("out.jsonl");
        let opts = DatasetOpts {
            datasets_dir: ds.clone(),
            include_curriculum: false,
            scope: "focused".into(),
            selected_packs: vec!["demo".into()],
            ..Default::default()
        };
        let res = build_hermes_dataset(&out, &root.join("nostate.db"), &opts);
        assert_eq!(res["ok"], true, "{res}");
        // focused: repeat_target 4; abstain doubles to 8 → 12 pack + 0 feedback (tag general not in kw demo? 'demo' in? tag 'general' no; prompt 'p1' no) => 12
        assert_eq!(res["total_examples"], 12, "{res}");
        let count = std::fs::read_to_string(&out).unwrap().lines().count();
        assert_eq!(count, 12);
        let _ = std::fs::remove_dir_all(&root);
    }
}
