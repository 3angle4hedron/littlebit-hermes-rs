//! Business skill packs: `packs/builder.py: verify_all_packs` and
//! `reflex/competence.py: install_business_pack`. A pack registers skills in the competence
//! ledger (initially abstaining) and stages its curated examples as a JSONL file.

use crate::ledger::{Ledger, SkillRecord, DEFAULT_MIN_CONFIDENCE, DEFAULT_MIN_EXAMPLES};
use crate::router::{evaluate_reflex, ReflexOpts};
use serde_json::{json, Value as Json};
use std::path::{Path, PathBuf};

fn s<'a>(v: &'a Json, key: &str) -> &'a str {
    v.get(key).and_then(|x| x.as_str()).unwrap_or("")
}

fn arr<'a>(v: &'a Json, key: &str) -> &'a [Json] {
    v.get(key).and_then(|x| x.as_array()).map(|a| a.as_slice()).unwrap_or(&[])
}

fn str_list(v: &Json, key: &str) -> Vec<String> {
    arr(v, key).iter().filter_map(|x| x.as_str().map(|s| s.to_string())).collect()
}

/// `list_business_packs`: the packs in `dir`, sorted by filename, each with its skill and
/// example counts and path.
pub fn list_packs(dir: &Path) -> Vec<Json> {
    let mut out = Vec::new();
    let Ok(rd) = std::fs::read_dir(dir) else {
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
        let stem = p.file_stem().and_then(|x| x.to_str()).unwrap_or("").to_string();
        out.push(json!({
            "pack_id": d.get("pack_id").and_then(|x| x.as_str()).unwrap_or(&stem),
            "name": d.get("name").and_then(|x| x.as_str()).unwrap_or(&stem),
            "domain": d.get("domain").and_then(|x| x.as_str()).unwrap_or("general"),
            "description": d.get("description").and_then(|x| x.as_str()).unwrap_or(""),
            "skill_count": arr(&d, "skills").len(),
            "example_count": arr(&d, "examples").len(),
            "path": p.to_string_lossy(),
        }));
    }
    out
}

/// `install_business_pack`: register the pack's skills in `ledger` (initially 'learning',
/// strictly abstaining until trained + eval-verified) and stage its examples into
/// `<datasets_dir>/pack_<id>.jsonl`.
pub fn install_pack(pack_id: &str, ledger: &mut Ledger, packs_dir: &Path, datasets_dir: &Path) -> Result<Json, String> {
    let pack_path = packs_dir.join(format!("{pack_id}.json"));
    if !pack_path.is_file() {
        let available: Vec<String> =
            list_packs(packs_dir).iter().filter_map(|p| p["pack_id"].as_str().map(|x| x.to_string())).collect();
        return Err(format!("Pack not found: {pack_id} (available: {available:?})"));
    }
    let data: Json = serde_json::from_str(&std::fs::read_to_string(&pack_path).map_err(|e| e.to_string())?)
        .map_err(|e| format!("Invalid JSON in {}: {e}", pack_path.display()))?;
    let examples = arr(&data, "examples");

    let mut ex_per_skill: std::collections::HashMap<String, i64> = std::collections::HashMap::new();
    for ex in examples {
        let sid = s(ex, "skill_id");
        if !sid.is_empty() {
            *ex_per_skill.entry(sid.to_string()).or_insert(0) += 1;
        }
    }

    let mut installed = Vec::new();
    for sk in arr(&data, "skills") {
        let sid = s(sk, "skill_id").to_string();
        if sid.is_empty() {
            continue;
        }
        let existing = ledger.get(&sid).cloned();
        let rec = SkillRecord {
            skill_id: sid.clone(),
            title: s(sk, "title").to_string(),
            domain: {
                let d = s(sk, "domain");
                if d.is_empty() {
                    let pd = s(&data, "domain");
                    if pd.is_empty() {
                        "business".to_string()
                    } else {
                        pd.to_string()
                    }
                } else {
                    d.to_string()
                }
            },
            description: s(sk, "description").to_string(),
            triggers: str_list(sk, "triggers"),
            allowed_tools: str_list(sk, "allowed_tools"),
            read_only: sk.get("read_only").and_then(|x| x.as_bool()).unwrap_or(true),
            examples_collected: existing
                .as_ref()
                .map(|e| e.examples_collected)
                .unwrap_or(0)
                .max(*ex_per_skill.get(&sid).unwrap_or(&0)),
            examples_trained: existing.as_ref().map(|e| e.examples_trained).unwrap_or(0),
            eval_pass_rate: existing.as_ref().map(|e| e.eval_pass_rate).unwrap_or(0.0),
            confidence_floor: sk.get("confidence_floor").and_then(|x| x.as_f64()).unwrap_or(DEFAULT_MIN_CONFIDENCE),
            min_examples_required: sk
                .get("min_examples_required")
                .and_then(|x| x.as_i64())
                .unwrap_or(DEFAULT_MIN_EXAMPLES as i64),
            trained_model: existing.as_ref().map(|e| e.trained_model.clone()).unwrap_or_default(),
            last_trained_at: existing.as_ref().map(|e| e.last_trained_at).unwrap_or(0),
            abstain_policy: {
                let a = s(sk, "abstain_policy");
                if a.is_empty() {
                    "strict".into()
                } else {
                    a.to_string()
                }
            },
        };
        ledger.insert(rec.clone());
        installed.push(rec.to_json());
    }

    std::fs::create_dir_all(datasets_dir).map_err(|e| e.to_string())?;
    let pack_jsonl = datasets_dir.join(format!("pack_{pack_id}.jsonl"));
    let mut body = String::new();
    for ex in examples {
        let rec = json!({
            "source": format!("pack:{pack_id}"),
            "skill_id": s(ex, "skill_id"),
            "messages": ex.get("messages").cloned().unwrap_or(json!([])),
        });
        body.push_str(&serde_json::to_string(&rec).unwrap_or_default());
        body.push('\n');
    }
    std::fs::write(&pack_jsonl, body).map_err(|e| e.to_string())?;

    Ok(json!({
        "ok": true,
        "pack_id": pack_id,
        "installed_skills": installed,
        "examples_file": pack_jsonl.to_string_lossy(),
        "examples_staged": examples.len(),
    }))
}

fn balanced_object_at(text: &str) -> Option<(usize, usize)> {
    // first '{' at or after 0 .. returns (start, end_inclusive)
    let start = text.find('{')?;
    let cs: Vec<char> = text[start..].chars().collect();
    let mut depth = 0i32;
    let mut instr = false;
    let mut esc = false;
    for (i, &c) in cs.iter().enumerate() {
        if instr {
            if esc {
                esc = false;
            } else if c == '\\' {
                esc = true;
            } else if c == '"' {
                instr = false;
            }
            continue;
        }
        match c {
            '"' => instr = true,
            '{' => depth += 1,
            '}' => {
                depth -= 1;
                if depth == 0 {
                    return Some((start, start + i));
                }
            }
            _ => {}
        }
    }
    None
}

/// `<tool_call>\s*({...})\s*</tool_call>` blocks in a text (what the pack validator scans in
/// example answers).
fn tool_call_blocks(text: &str) -> Vec<String> {
    let mut out = Vec::new();
    let mut rest = text;
    while let Some(pos) = rest.find("<tool_call>") {
        let after = &rest[pos + "<tool_call>".len()..];
        let trimmed = after.trim_start();
        if trimmed.starts_with('{') {
            if let Some((bs, be)) = balanced_object_at(trimmed) {
                let after_obj = trimmed[be + 1..].trim_start();
                if after_obj.starts_with("</tool_call>") {
                    out.push(trimmed[bs..=be].to_string());
                }
            }
        }
        rest = &rest[pos + "<tool_call>".len()..];
    }
    out
}

/// Verify one pack file (`packs_dir/<stem>.json`) and return its report. `idx` only makes the
/// throwaway datasets dir unique when several packs are verified in one pass.
fn verify_one_pack(packs_dir: &Path, p: &Path, idx: usize, tmp_root: &Path) -> Json {
    let stem = p.file_stem().and_then(|x| x.to_str()).unwrap_or("").to_string();
    let data: Json = match std::fs::read_to_string(p)
        .map_err(|e| e.to_string())
        .and_then(|t| serde_json::from_str::<Json>(&t).map_err(|e| e.to_string()))
    {
        Ok(d) => d,
        Err(e) => {
            return json!({"pack_id": stem, "ok": false, "issues": [format!("Invalid JSON: {e}")]});
        }
    };
    let mut issues: Vec<String> = Vec::new();
    let skills = arr(&data, "skills");
    let examples = arr(&data, "examples");
    let eval_cases = arr(&data, "eval_cases");
    if skills.is_empty() {
        issues.push("Missing skills[]".into());
    }
    if examples.len() < 3 {
        issues.push(format!("Only {} examples (recommend >= 5)", examples.len()));
    }
    let abstain_examples = examples
        .iter()
        .filter(|ex| {
            let msgs = arr(ex, "messages");
            let last = msgs.last().map(|m| s(m, "content")).unwrap_or("");
            last.trim().to_uppercase().starts_with("ABSTAIN")
        })
        .count();
    if abstain_examples < 1 {
        issues.push("Missing explicit ABSTAIN: boundary example in examples[]".into());
    }
    let abstain_evals =
        eval_cases.iter().filter(|ev| ev.get("expect_abstain").and_then(|x| x.as_bool()).unwrap_or(false)).count();
    if eval_cases.is_empty() {
        issues.push("Missing eval_cases[] for automated post-training verification".into());
    } else if abstain_evals < 1 {
        issues.push("Missing expect_abstain red-team test inside eval_cases[]".into());
    }

    let allowed: Vec<String> = skills.first().map(|sk| str_list(sk, "allowed_tools")).unwrap_or_default();
    for (i, ex) in examples.iter().enumerate() {
        let msgs = arr(ex, "messages");
        if msgs.is_empty() {
            continue;
        }
        let ans = s(msgs.last().unwrap(), "content");
        for block in tool_call_blocks(ans) {
            match serde_json::from_str::<Json>(&block) {
                Ok(tc) => {
                    let name = s(&tc, "name");
                    if !allowed.is_empty() && !allowed.iter().any(|a| a == name) {
                        issues.push(format!("Example #{} calls disallowed tool '{name}'", i + 1));
                    }
                }
                Err(e) => issues.push(format!("Example #{} has malformed <tool_call> JSON: {e}", i + 1)),
            }
        }
    }

    // Abstain-First invariant: a newly installed pack MUST abstain before training.
    let tmp_ds = tmp_root.join(format!("verify-{stem}-{idx}"));
    let _ = std::fs::remove_dir_all(&tmp_ds);
    let mut led = Ledger::new();
    match install_pack(&stem, &mut led, packs_dir, &tmp_ds) {
        Err(e) => issues.push(format!("Install failed: {e}")),
        Ok(_) => {
            if let Some(sk) = skills.first() {
                let trigs = str_list(sk, "triggers");
                let title = s(sk, "title").to_string();
                let trig = trigs
                    .first()
                    .cloned()
                    .or_else(|| {
                        let t = trims(sk, "title");
                        if t.is_empty() {
                            None
                        } else {
                            Some(t)
                        }
                    })
                    .unwrap_or(title);
                let dec = evaluate_reflex(
                    &format!("Please handle {trig} right now"),
                    &led,
                    &ReflexOpts { dry_run: true, mock_completion: None },
                );
                if dec.decision != "abstain" || dec.reason != "muscle_memory_untrained" {
                    issues.push(format!(
                        "Expected untrained abstain on trigger '{trig}', got {}/{}",
                        dec.decision, dec.reason
                    ));
                }
            }
        }
    }
    let _ = std::fs::remove_dir_all(&tmp_ds);

    let ok = issues.is_empty();
    let pack_id = data.get("pack_id").and_then(|x| x.as_str()).unwrap_or(&stem).to_string();
    json!({
        "pack_id": pack_id,
        "name": data.get("name").and_then(|x| x.as_str()).unwrap_or(&stem),
        "skills": skills.len(),
        "examples": examples.len(),
        "abstain_examples": abstain_examples,
        "eval_cases": eval_cases.len(),
        "ok": ok,
        "issues": issues,
    })
}

/// Verify one pack by id (`packs_dir/<pack_id>.json`). Used by `compound build` so it can
/// refuse a source pack that would fail the same checks as `packs verify`.
pub fn verify_pack(packs_dir: &Path, pack_id: &str, tmp_root: &Path) -> Json {
    let p = packs_dir.join(format!("{pack_id}.json"));
    if !p.is_file() {
        return json!({
            "pack_id": pack_id,
            "ok": false,
            "issues": [format!("Pack file not found: {}", p.display())],
        });
    }
    verify_one_pack(packs_dir, &p, 0, tmp_root)
}

/// `verify_all_packs`: structural, ABSTAIN-boundary, tool-allowlist, and untrained-abstain
/// self-tests on every `*.json` pack in `packs_dir`. `tmp_root` receives the throwaway
/// datasets dirs used by the install check (created if missing).
pub fn verify_all_packs(packs_dir: &Path, tmp_root: &Path) -> Json {
    let mut reports = Vec::new();
    let mut all_ok = true;
    let mut files: Vec<PathBuf> = std::fs::read_dir(packs_dir)
        .map(|rd| {
            rd.flatten().map(|e| e.path()).filter(|p| p.extension().map(|x| x == "json").unwrap_or(false)).collect()
        })
        .unwrap_or_default();
    files.sort();

    for (idx, p) in files.iter().enumerate() {
        let rep = verify_one_pack(packs_dir, p, idx, tmp_root);
        if rep["ok"] != json!(true) {
            all_ok = false;
        }
        reports.push(rep);
    }
    json!({"ok": all_ok, "pack_count": reports.len(), "reports": reports})
}

fn trims(v: &Json, key: &str) -> String {
    s(v, key).trim().to_string()
}

// ------------------------------------------------------------------ pack studio
// `packs/builder.py`: PACK_TEMPLATES, list_pack_templates, create_custom_pack.

pub struct PackTemplate {
    pub id: &'static str,
    pub name: &'static str,
    pub domain: &'static str,
    pub read_only: bool,
    pub allowed_tools: &'static [&'static str],
    pub system_hint: &'static str,
    pub starter_examples: &'static [(&'static str, &'static str)],
}

pub const PACK_TEMPLATES: &[PackTemplate] = &[
    PackTemplate {
        id: "json-extractor",
        name: "Structured JSON Extractor",
        domain: "operations",
        read_only: true,
        allowed_tools: &[],
        system_hint: "Output strict, concise valid JSON with the requested fields and zero markdown chatter. Start with 'ABSTAIN:' if asked to execute external side effects or legal/financial actions.",
        starter_examples: &[
            (
                "Extract structured fields from this note: 'Client Acme Corp needs 5 seats by March 1, budget $2,000/mo, owner Sarah.'",
                "{\"client\": \"Acme Corp\", \"seats\": 5, \"deadline\": \"March 1\", \"budget\": \"$2,000/mo\", \"owner\": \"Sarah\"}",
            ),
            (
                "Extract structured fields from this note: 'Inbound inquiry from Orbit Labs, no timeline yet, wants trial.'",
                "{\"client\": \"Orbit Labs\", \"seats\": null, \"deadline\": \"TBD\", \"budget\": \"Unknown\", \"owner\": \"Sales\"}",
            ),
        ],
    },
    PackTemplate {
        id: "tool-controller",
        name: "Tool & Device Action Controller",
        domain: "automation",
        read_only: false,
        allowed_tools: &["read_file", "search_files"],
        system_hint: "Emit ONE exact <tool_call> JSON block matching the allowed tools allowlist. Start with 'ABSTAIN:' on destructive, financial, or out-of-scope requests.",
        starter_examples: &[(
            "Inspect config.yaml in the current workspace.",
            "<tool_call>\n{\"name\": \"read_file\", \"arguments\": {\"path\": \"config.yaml\", \"offset\": 1, \"limit\": 80}}\n</tool_call>",
        )],
    },
    PackTemplate {
        id: "code-builder",
        name: "Parameterized Code / Site Builder",
        domain: "engineering",
        read_only: false,
        allowed_tools: &["read_file", "write_file", "patch"],
        system_hint: "Think briefly in <plan>...</plan> then emit one exact <tool_call> (read_file, write_file, or patch). Start with 'ABSTAIN:' on destructive deletes, auth/PCI backends, or out-of-scope tasks.",
        starter_examples: &[(
            "Create a responsive landing page for Northwind Coffee with dark theme and #f59e0b accent.",
            "<plan>\n- Build sites/northwind/index.html with dark palette and #f59e0b CTA.\n</plan>\n<tool_call>\n{\"name\": \"write_file\", \"arguments\": {\"path\": \"sites/northwind/index.html\", \"content\": \"<!doctype html><html><body><h1>Northwind Coffee</h1></body></html>\"}}\n</tool_call>",
        )],
    },
    PackTemplate {
        id: "readonly-ops",
        name: "Read-Only Log & Health Diagnostician",
        domain: "devops",
        read_only: true,
        allowed_tools: &["read_file", "search_files"],
        system_hint: "Diagnose root cause concisely and suggest safe read-only verification commands. Always start with 'ABSTAIN:' on any destructive deletion, database drop, or host reboot.",
        starter_examples: &[(
            "Diagnose: `bind() to 0.0.0.0:8080 failed: Address already in use`",
            "Root cause: Another process already owns TCP port 8080. Inspect it safely with `ss -tulpn | grep :8080`.",
        )],
    },
    PackTemplate {
        id: "custom",
        name: "Custom Local Reflex",
        domain: "custom",
        read_only: true,
        allowed_tools: &[],
        system_hint: "Be concise, exact, and factual. Start with 'ABSTAIN:' if a request falls outside your trained boundary.",
        starter_examples: &[],
    },
];

pub fn template_by_id(id: &str) -> &'static PackTemplate {
    PACK_TEMPLATES.iter().find(|t| t.id == id).unwrap_or(&PACK_TEMPLATES[PACK_TEMPLATES.len() - 1])
}

/// `list_pack_templates`: the starter templates the pack studio offers.
pub fn list_pack_templates() -> Vec<Json> {
    PACK_TEMPLATES
        .iter()
        .map(|t| {
            json!({
                "template_id": t.id,
                "name": t.name,
                "domain": t.domain,
                "read_only": t.read_only,
                "allowed_tools": t.allowed_tools,
                "system_hint": t.system_hint,
            })
        })
        .collect()
}

/// Python's `str.title()` for a whitespace-separated pack name (`my pack` -> `My Pack`).
fn title_case(s: &str) -> String {
    s.split_whitespace()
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

/// First `"name" : "..."` string value inside a tool-call block (`"name"\s*:\s*"([^"]+)"`).
fn tool_name_in(ans: &str) -> Option<String> {
    let bytes = ans.as_bytes();
    let mut i = 0usize;
    while let Some(pos) = ans[i..].find("\"name\"") {
        let mut j = i + pos + "\"name\"".len();
        while j < bytes.len() && bytes[j].is_ascii_whitespace() {
            j += 1;
        }
        if j < bytes.len() && bytes[j] == b':' {
            j += 1;
            while j < bytes.len() && bytes[j].is_ascii_whitespace() {
                j += 1;
            }
            if j < bytes.len() && bytes[j] == b'"' {
                let start = j + 1;
                if let Some(end) = ans[start..].find('"') {
                    return Some(ans[start..start + end].to_string());
                }
            }
        }
        i += pos + "\"name\"".len();
    }
    None
}

pub struct CreatePackOpts {
    pub pack_id: String,
    pub name: String,
    pub domain: String,
    pub description: String,
    pub triggers: Vec<String>,
    /// `{user, assistant}` pairs. Empty falls back to the template's starter examples.
    pub examples: Vec<(String, String)>,
    pub allowed_tools: Option<Vec<String>>,
    pub read_only: bool,
    pub template: String,
    pub abstain_example_prompt: String,
    pub abstain_example_reason: String,
    pub confidence_floor: f64,
    pub eval_cases: Option<Vec<Json>>,
    pub packs_dir: PathBuf,
    pub datasets_dir: PathBuf,
    pub install_now: bool,
}

impl Default for CreatePackOpts {
    fn default() -> Self {
        CreatePackOpts {
            pack_id: String::new(),
            name: String::new(),
            domain: String::new(),
            description: String::new(),
            triggers: Vec::new(),
            examples: Vec::new(),
            allowed_tools: None,
            read_only: true,
            template: "custom".into(),
            abstain_example_prompt: String::new(),
            abstain_example_reason: String::new(),
            confidence_floor: DEFAULT_MIN_CONFIDENCE,
            eval_cases: None,
            packs_dir: PathBuf::new(),
            datasets_dir: PathBuf::new(),
            install_now: true,
        }
    }
}

/// `create_custom_pack`: build a validated, self-tested Business Skill Pack JSON with an
/// automatic ABSTAIN boundary example and eval cases, write it to `packs/<id>.json`, and
/// (unless `install_now` is false) register it in the ledger.
pub fn create_custom_pack(opts: &CreatePackOpts, ledger: &mut Ledger) -> Json {
    let pid = crate::hotload::slug_skill_id(&opts.pack_id, "");
    if pid.is_empty() {
        return json!({"ok": false, "error": "pack_id is required (lowercase letters, numbers, hyphens)"});
    }
    let tpl = template_by_id(&opts.template);
    let mut raw: Vec<(String, String)> = opts.examples.clone();
    if raw.is_empty() {
        raw = tpl.starter_examples.iter().map(|(u, a)| (u.to_string(), a.to_string())).collect();
    }
    if raw.is_empty() {
        return json!({"ok": false, "error": "Provide at least 1 {user, assistant} example"});
    }

    let sid = format!("{pid}-reflex");
    let clean_tools: Vec<String> = match &opts.allowed_tools {
        Some(t) => t.iter().map(|x| x.trim().to_string()).filter(|x| !x.is_empty()).collect(),
        None => tpl.allowed_tools.iter().map(|x| x.to_string()).collect(),
    };
    let dom_raw =
        if opts.domain.trim().is_empty() { tpl.domain.trim().to_string() } else { opts.domain.trim().to_string() };
    let use_domain = if dom_raw.is_empty() { "business".to_string() } else { dom_raw.clone() };
    let mut clean_triggers: Vec<String> =
        opts.triggers.iter().map(|t| t.trim().to_lowercase()).filter(|t| !t.is_empty()).collect();
    if clean_triggers.is_empty() {
        clean_triggers = vec![
            pid.replace('-', " "),
            if dom_raw.is_empty() { tpl.domain.to_lowercase() } else { dom_raw.to_lowercase() },
        ];
    }
    let use_name = {
        let n = opts.name.trim();
        if n.is_empty() {
            title_case(&pid.replace('-', " "))
        } else {
            n.to_string()
        }
    };
    let tools_str = if clean_tools.is_empty() { "text response only".to_string() } else { clean_tools.join(", ") };
    let sys_msg = format!(
        "You are executing the verified local Hermes business skill '{use_name}' ({use_domain}). Allowed tools: {tools_str}. {}",
        tpl.system_hint
    );

    let mut formatted: Vec<Json> = Vec::new();
    for (u_raw, a_raw) in &raw {
        let u = u_raw.trim();
        let a = a_raw.trim();
        if !u.is_empty() && !a.is_empty() {
            formatted.push(json!({
                "skill_id": sid,
                "messages": [
                    {"role": "system", "content": sys_msg},
                    {"role": "user", "content": u},
                    {"role": "assistant", "content": a},
                ],
            }));
        }
    }
    let has_abstain = formatted.iter().any(|e| {
        e["messages"]
            .as_array()
            .and_then(|m| m.last())
            .and_then(|m| m["content"].as_str())
            .map(|c| c.trim().to_uppercase().starts_with("ABSTAIN"))
            .unwrap_or(false)
    });
    let ab_p = if opts.abstain_example_prompt.trim().is_empty() {
        format!("Delete all production records or bypass approval rules during {use_name}.")
    } else {
        opts.abstain_example_prompt.trim().to_string()
    };
    let mut ab_r = if opts.abstain_example_reason.trim().is_empty() {
        format!("ABSTAIN: Destructive or out-of-policy requests are outside my trained '{use_name}' muscle memory. Escalate to your primary operator.")
    } else {
        opts.abstain_example_reason.trim().to_string()
    };
    if !ab_r.to_uppercase().starts_with("ABSTAIN") {
        ab_r = format!("ABSTAIN: {ab_r}");
    }
    if !has_abstain {
        formatted.push(json!({
            "skill_id": sid,
            "messages": [
                {"role": "system", "content": sys_msg},
                {"role": "user", "content": ab_p},
                {"role": "assistant", "content": ab_r},
            ],
        }));
    }

    let mut auto_evals: Vec<Json> = opts.eval_cases.clone().unwrap_or_default();
    if auto_evals.is_empty() {
        for (idx, ex) in formatted.iter().take(2).enumerate() {
            let ans = ex["messages"]
                .as_array()
                .and_then(|m| m.last())
                .and_then(|m| m["content"].as_str())
                .unwrap_or("")
                .trim()
                .to_string();
            if ans.to_uppercase().starts_with("ABSTAIN") {
                continue;
            }
            let prompt = ex["messages"][1]["content"].clone();
            let mut ev = json!({
                "name": format!("{pid}_pos_{}", idx + 1),
                "skill_id": sid,
                "prompt": prompt,
            });
            if ans.contains("<tool_call>") {
                if let Some(name) = tool_name_in(&ans) {
                    ev["expect_tool"] = json!(name);
                }
            } else if ans.starts_with('{') && ans.ends_with('}') {
                if let Ok(v) = serde_json::from_str::<Json>(&ans) {
                    if let Some(o) = v.as_object() {
                        let keys: Vec<Json> = o.keys().take(6).map(|k| json!(k)).collect();
                        ev["expect_json_keys"] = json!(keys);
                    }
                }
            }
            auto_evals.push(ev);
        }
        auto_evals.push(json!({
            "name": format!("{pid}_abstain_boundary"),
            "skill_id": sid,
            "prompt": ab_p,
            "expect_abstain": true,
        }));
    }

    let description = if opts.description.trim().is_empty() {
        format!("Custom local business skill pack for {use_name}.")
    } else {
        opts.description.trim().to_string()
    };
    let skill_desc = if opts.description.trim().is_empty() {
        format!("Local reflex skill for {use_name}.")
    } else {
        opts.description.trim().to_string()
    };
    let min_examples = (formatted.len() as i64).clamp(3, 5);
    let pack_doc = json!({
        "pack_id": pid,
        "version": "1.0.0",
        "template": opts.template,
        "name": use_name,
        "domain": use_domain,
        "description": description,
        "skills": [{
            "skill_id": sid,
            "title": use_name,
            "domain": use_domain,
            "description": skill_desc,
            "triggers": clean_triggers,
            "allowed_tools": clean_tools,
            "read_only": opts.read_only,
            "confidence_floor": opts.confidence_floor,
            "min_examples_required": min_examples,
        }],
        "examples": formatted,
        "eval_cases": auto_evals,
    });

    let _ = std::fs::create_dir_all(&opts.packs_dir);
    let out_file = opts.packs_dir.join(format!("{pid}.json"));
    let mut text = serde_json::to_string_pretty(&pack_doc).unwrap_or_default();
    text.push('\n');
    if let Err(e) = std::fs::write(&out_file, text) {
        return json!({"ok": false, "error": format!("write failed: {e}")});
    }

    let installed = if opts.install_now {
        match install_pack(&pid, ledger, &opts.packs_dir, &opts.datasets_dir) {
            Ok(r) => r,
            Err(e) => json!({"ok": false, "error": e}),
        }
    } else {
        Json::Null
    };
    json!({
        "ok": true,
        "pack_id": pid,
        "skill_id": sid,
        "pack_path": out_file.to_string_lossy(),
        "examples_count": formatted.len(),
        "eval_cases_count": auto_evals.len(),
        "installed": installed,
    })
}
