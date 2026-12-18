//! The abstain-first reflex router: `reflex/router.py` (gates, degeneracy, tool-call parsing,
//! confidence, chat gating). Network calls are out of scope — pass a mock completion, or the
//! router answers `server_offline` the way the Python does when the local server is down.
//! The LSP gate (`lsp_bridge.check_code_with_lsp`) is not ported; `lsp_verified` stays true.

use crate::ledger::{round_to, Ledger, SkillRecord};
use serde_json::{json, Value};

#[derive(Clone, Debug, PartialEq)]
pub struct Gates {
    pub skill_matched: bool,
    pub muscle_memory_mastered: bool,
    pub schema_and_safety: bool,
    pub lsp_verified: bool,
    pub confidence_ok: bool,
}

impl Gates {
    fn initial() -> Gates {
        Gates {
            skill_matched: false,
            muscle_memory_mastered: false,
            schema_and_safety: false,
            lsp_verified: true,
            confidence_ok: false,
        }
    }
    pub fn to_json(&self) -> Value {
        json!({
            "skill_matched": self.skill_matched,
            "muscle_memory_mastered": self.muscle_memory_mastered,
            "schema_and_safety": self.schema_and_safety,
            "lsp_verified": self.lsp_verified,
            "confidence_ok": self.confidence_ok,
        })
    }
}

#[derive(Clone, Debug, PartialEq)]
pub struct Decision {
    pub decision: String,
    pub reason: String,
    pub honest_message: String,
    pub matched_skill: Option<String>,
    pub skill_status: String,
    pub match_score: f64,
    pub confidence: f64,
    pub confidence_floor: f64,
    pub response_text: String,
    pub tool_call: Option<Value>,
    pub should_escalate: bool,
    pub suggested_next_step: String,
    pub latency_ms: f64,
    pub model_used: String,
    pub gates: Gates,
}

impl Decision {
    fn new(decision: &str, reason: &str) -> Decision {
        Decision {
            decision: decision.to_string(),
            reason: reason.to_string(),
            honest_message: String::new(),
            matched_skill: None,
            skill_status: "untrained".to_string(),
            match_score: 0.0,
            confidence: 0.0,
            confidence_floor: 0.72,
            response_text: String::new(),
            tool_call: None,
            should_escalate: false,
            suggested_next_step: String::new(),
            latency_ms: 0.0,
            model_used: String::new(),
            gates: Gates::initial(),
        }
    }

    /// The `ReflexDecision.to_dict()` shape. Golden vectors pin every field except
    /// `honest_message`, `latency_ms` and `model_used`, which are timing/server facts.
    pub fn to_json(&self) -> Value {
        json!({
            "decision": self.decision,
            "reason": self.reason,
            "honest_message": self.honest_message,
            "matched_skill": self.matched_skill,
            "skill_status": self.skill_status,
            "match_score": self.match_score,
            "confidence": self.confidence,
            "confidence_floor": self.confidence_floor,
            "response_text": self.response_text,
            "tool_call": self.tool_call,
            "should_escalate": self.should_escalate,
            "suggested_next_step": self.suggested_next_step,
            "latency_ms": self.latency_ms,
            "model_used": self.model_used,
            "gates": self.gates.to_json(),
        })
    }
}

/// Python's `f"{x:.0%}"`.
fn pct(x: f64) -> String {
    format!("{:.0}%", x * 100.0)
}

/// Python's `str(list_of_str)` — `['a', 'b']`.
pub fn py_list(items: &[String]) -> String {
    let inner: Vec<String> =
        items.iter().map(|s| format!("'{}'", s.replace('\\', "\\\\").replace('\'', "\\'"))).collect();
    format!("[{}]", inner.join(", "))
}

// ------------------------------------------------------------------ pure checks

/// `_is_degenerate`: dash loops, punctuation collapse, repeated single word, empty.
pub fn is_degenerate(text: &str) -> bool {
    let s = text.trim();
    if s.chars().count() < 3 {
        return true;
    }
    let alpha = s.chars().filter(|c| c.is_alphanumeric()).count() as f64;
    let len = s.chars().count().max(1) as f64;
    if alpha / len < 0.25 && !s.contains("<tool_call>") {
        return true;
    }
    let words = word_runs(&s.to_lowercase());
    if words.len() >= 8 {
        let uniq: std::collections::BTreeSet<&String> = words.iter().collect();
        if (uniq.len() as f64) / (words.len() as f64) < 0.22 {
            return true;
        }
    }
    false
}

/// `re.findall(r"[A-Za-z0-9_]+", text)`.
fn word_runs(low: &str) -> Vec<String> {
    let mut out = Vec::new();
    let mut cur = String::new();
    for ch in low.chars() {
        if ch.is_ascii_alphanumeric() || ch == '_' {
            cur.push(ch);
        } else if !cur.is_empty() {
            out.push(std::mem::take(&mut cur));
        }
    }
    if !cur.is_empty() {
        out.push(cur);
    }
    out
}

/// `_extract_tool_call` returns (parsed, parse_error).
pub fn extract_tool_call(text: &str) -> (Option<Value>, Option<String>) {
    let open = "<tool_call>";
    let close = "</tool_call>";
    let mut search_from = 0usize;
    while let Some(rel) = text[search_from..].find(open) {
        let after_open = search_from + rel + open.len();
        let rest = &text[after_open..];
        let ws = rest.len() - rest.trim_start().len();
        let body_start = after_open + ws;
        if text[body_start..].starts_with('{') {
            // shortest `{...}` followed by \s*</tool_call>
            let bytes = text.as_bytes();
            let mut j = body_start + 1;
            while j < text.len() {
                if bytes[j] == b'}' {
                    let tail = &text[j + 1..];
                    if tail.trim_start().starts_with(close) {
                        let captured = &text[body_start..=j];
                        return match serde_json::from_str::<Value>(captured) {
                            Err(e) => (None, Some(format!("invalid_tool_json:{}", e))),
                            Ok(v) => {
                                let name_ok = v
                                    .get("name")
                                    .map(|n| match n {
                                        Value::String(s) => !s.is_empty(),
                                        Value::Null => false,
                                        Value::Bool(b) => *b,
                                        Value::Number(x) => x.as_f64().unwrap_or(0.0) != 0.0,
                                        Value::Array(a) => !a.is_empty(),
                                        Value::Object(o) => !o.is_empty(),
                                    })
                                    .unwrap_or(false);
                                if v.is_object() && name_ok {
                                    (Some(v), None)
                                } else {
                                    (None, Some("malformed_tool_call_schema".to_string()))
                                }
                            }
                        };
                    }
                }
                j += 1;
            }
        }
        search_from = after_open;
    }
    (None, None)
}

/// `_mean_confidence_from_logprobs`: geometric mean probability, clamped, rounded to 4 dp.
pub fn mean_confidence_from_logprobs(choice: &Value) -> f64 {
    let lp = match choice.get("logprobs") {
        Some(Value::Object(o)) => o,
        _ => return -1.0,
    };
    let content = match lp.get("content").and_then(|c| c.as_array()) {
        Some(a) if !a.is_empty() => a,
        _ => return -1.0,
    };
    let mut vals: Vec<f64> = Vec::new();
    for item in content {
        if let Some(l) = item.get("logprob").and_then(|v| v.as_f64()) {
            vals.push(l.clamp(-20.0, 0.0));
        }
    }
    if vals.is_empty() {
        return -1.0;
    }
    let mean = vals.iter().sum::<f64>() / vals.len() as f64;
    round_to(mean.exp(), 4)
}

const CHAT_INTERROGATIVES: &[&str] = &[
    "what", "how", "why", "when", "where", "which", "who", "whom", "whose", "can", "could", "should", "would", "will",
    "shall", "is", "are", "was", "were", "do", "does", "did", "am", "have", "has", "had", "tell", "explain", "define",
    "describe", "list",
];

pub const CHAT_ACTION_HINTS: &[&str] = &[
    "open ",
    "launch ",
    "use my pc",
    "click ",
    "browse ",
    "run ",
    "delete ",
    "install ",
    "send ",
    "deploy ",
    "buy ",
    "execute ",
    "terminal",
    "build ",
    "create ",
    "make ",
    "generate ",
    "draft ",
    "write ",
    "set up ",
    "configure ",
    "schedule ",
    "post ",
    "file ",
    "submit ",
    "refund ",
    "cancel ",
    "order ",
    "book ",
    "reserve ",
    "update ",
    "fix ",
    "convert ",
    "export ",
    "summarise ",
    "summarize ",
    "classify ",
    "triage ",
];

/// `_is_question`.
pub fn is_question(prompt: &str) -> bool {
    let p = prompt.trim();
    if p.is_empty() {
        return true;
    }
    if p.ends_with('?') {
        return true;
    }
    let low = p.to_lowercase();
    let first: String =
        low.chars().take_while(|c| !(c.is_whitespace() || matches!(c, ',' | '.' | ':' | ';' | '!'))).collect();
    CHAT_INTERROGATIVES.contains(&first.as_str())
}

// ------------------------------------------------------------------ dangerous patterns

// ------------------------------------------------------------------ evaluate_reflex

fn is_word_char(c: char) -> bool {
    c.is_alphanumeric() || c == '_'
}

fn has_word(hay: &str, word: &str) -> bool {
    let chars: Vec<char> = hay.to_lowercase().chars().collect();
    let w: Vec<char> = word.to_lowercase().chars().collect();
    let mut i = 0;
    while i + w.len() <= chars.len() {
        if chars[i..i + w.len()] == w[..] {
            let before = i == 0 || !is_word_char(chars[i - 1]);
            let after = i + w.len() == chars.len() || !is_word_char(chars[i + w.len()]);
            if before && after {
                return true;
            }
        }
        i += 1;
    }
    false
}

/// `\b<word>\s+<rest>` — word boundary before, one-or-more whitespace, then the rest.
fn word_ws_phrase(hay: &str, word: &str, rest: &str) -> bool {
    let low: Vec<char> = hay.to_lowercase().chars().collect();
    let w: Vec<char> = word.to_lowercase().chars().collect();
    let r: Vec<char> = rest.to_lowercase().chars().collect();
    let mut i = 0;
    while i + w.len() <= low.len() {
        if low[i..i + w.len()] == w[..] && (i == 0 || !is_word_char(low[i - 1])) {
            let mut k = i + w.len();
            let ws_start = k;
            while k < low.len() && low[k].is_whitespace() {
                k += 1;
            }
            if k > ws_start && k + r.len() <= low.len() && low[k..k + r.len()] == r[..] {
                return true;
            }
        }
        i += 1;
    }
    false
}

/// DANGEROUS_PATTERNS from router.py: rm -rf, mkfs, dd if=, drop/truncate table, shutdown, reboot.
pub fn is_dangerous(raw: &str) -> bool {
    word_ws_phrase(raw, "rm", "-rf")
        || has_word(raw, "mkfs")
        || word_ws_phrase(raw, "dd", "if=")
        || word_ws_phrase(raw, "drop", "table")
        || word_ws_phrase(raw, "truncate", "table")
        || has_word(raw, "shutdown")
        || has_word(raw, "reboot")
}

#[derive(Clone, Debug, Default)]
pub struct ReflexOpts {
    pub dry_run: bool,
    pub mock_completion: Option<Value>,
}

fn model_parts(resp: &Value) -> (String, String) {
    let choice = resp.get("choices").and_then(|c| c.as_array()).and_then(|a| a.first()).cloned().unwrap_or(Value::Null);
    let text =
        choice.get("message").and_then(|m| m.get("content")).and_then(|c| c.as_str()).unwrap_or("").trim().to_string();
    (text, resp.get("model").and_then(|m| m.as_str()).unwrap_or("local").to_string())
}

fn choice_of(resp: &Value) -> Value {
    resp.get("choices").and_then(|c| c.as_array()).and_then(|a| a.first()).cloned().unwrap_or(Value::Null)
}

/// `LITTLEBIT_API_PORT`, else 11435. Read at call time, like the Python.
pub fn local_api_port() -> u16 {
    std::env::var("LITTLEBIT_API_PORT").ok().and_then(|s| s.parse().ok()).unwrap_or(11435)
}

/// `local_api_base`: `http://127.0.0.1:<port>/v1`.
pub fn local_api_base() -> String {
    format!("http://127.0.0.1:{}/v1", local_api_port())
}

/// The three abstain-first gates (five booleans), evaluated for `prompt` against `ledger`.
pub fn evaluate_reflex(prompt: &str, ledger: &Ledger, opts: &ReflexOpts) -> Decision {
    let t0 = std::time::Instant::now();
    macro_rules! done {
        ($e:expr) => {{
            let mut d: Decision = $e;
            d.latency_ms = crate::ledger::round_to(t0.elapsed().as_secs_f64() * 1000.0, 1);
            return d;
        }};
    }
    let mut gates = Gates::initial();

    // Gate 1A: match a known skill
    let (skill, match_score) = ledger.match_skill(prompt);
    let skill = match skill {
        Some(s) => s,
        None => {
            let mut d = Decision::new("abstain", "no_matching_skill");
            d.honest_message = "I don't know how to handle this locally yet — there is no trained skill muscle memory matching this request. I won't guess or run an unverified action. Escalate to your primary model, and once solved, teach me so I can handle it locally next time.".to_string();
            d.match_score = match_score;
            d.should_escalate = true;
            d.suggested_next_step =
                "Install a matching business skill pack or record an example via littlebit_reflex(action='teach')."
                    .to_string();
            d.gates = gates;
            done!(d);
        }
    };
    gates.skill_matched = true;

    // Gate 1B: mastered?
    if !skill.can_execute() {
        done!(untrained_decision(skill, match_score, gates));
    }
    gates.muscle_memory_mastered = true;

    if opts.dry_run && opts.mock_completion.is_none() {
        let mut d = Decision::new("execute", "dry_run_mastered_skill");
        d.honest_message =
            format!("Skill '{}' is mastered and cleared Gate 1 (dry-run; local model not invoked).", skill.title);
        d.matched_skill = Some(skill.skill_id.clone());
        d.skill_status = skill.status().to_string();
        d.match_score = match_score;
        d.confidence = 1.0;
        d.confidence_floor = skill.confidence_floor;
        gates.schema_and_safety = true;
        gates.confidence_ok = true;
        d.gates = gates;
        done!(d);
    }

    // Model call, or server_offline without a mock
    let resp = match &opts.mock_completion {
        Some(r) => r.clone(),
        None => {
            let base = local_api_base();
            let mut d = Decision::new("abstain", "server_offline");
            d.honest_message = format!(
                "Local model server at {base} is unavailable (connection refused). Refusing to fake an action — escalate to your primary model or run start.sh."
            );
            d.matched_skill = Some(skill.skill_id.clone());
            d.skill_status = skill.status().to_string();
            d.match_score = match_score;
            d.confidence_floor = skill.confidence_floor;
            d.should_escalate = true;
            d.suggested_next_step = "Run `./start.sh` from the repository root or escalate.".to_string();
            d.gates = gates;
            done!(d);
        }
    };
    let (text, model_used) = model_parts(&resp);
    let choice = choice_of(&resp);

    // model self-abstention
    if text.to_uppercase().starts_with("ABSTAIN") {
        let mut d = abstain_base("model_self_abstained", skill, match_score, &gates);
        d.honest_message = text.clone();
        d.model_used = model_used;
        done!(d);
    }
    if is_degenerate(&text) {
        let mut d = abstain_base("degenerate_output", skill, match_score, &gates);
        d.honest_message = format!(
            "Local model output for '{}' failed coherence checks (possible low-bit degeneration). Refusing to act on unreliable output — escalate to your primary model.",
            skill.title
        );
        d.model_used = model_used;
        done!(d);
    }

    // Gate 2: tool schema + allowlist + read-only safety
    let (tc, tc_err) = extract_tool_call(&text);
    if let Some(err) = &tc_err {
        let mut d = abstain_base("invalid_tool_schema", skill, match_score, &gates);
        d.honest_message = format!(
            "Local model emitted malformed tool JSON ({err}) for '{}'. Blocked execution — escalate to your primary model.",
            skill.title
        );
        d.model_used = model_used;
        done!(d);
    }
    if let Some(tc) = &tc {
        let tname = tc.get("name").and_then(|n| n.as_str()).unwrap_or("").to_string();
        if !skill.allowed_tools.is_empty() && !skill.allowed_tools.iter().any(|a| a == &tname) {
            let mut d = abstain_base("disallowed_tool", skill, match_score, &gates);
            d.honest_message = format!(
                "Blocked tool '{tname}' — it is not in the verified tool allowlist ({}) for skill '{}'. Escalate for approval.",
                py_list(&skill.allowed_tools),
                skill.title
            );
            d.model_used = model_used;
            done!(d);
        }
        if skill.read_only {
            let raw_args = tc.get("arguments").cloned().unwrap_or_else(|| json!(""));
            let raw = match &raw_args {
                Value::String(s) => serde_json::to_string(s).unwrap_or_default(),
                other => serde_json::to_string(other).unwrap_or_default(),
            };
            if is_dangerous(&raw) {
                let mut d = abstain_base("blocked_destructive_action", skill, match_score, &gates);
                d.honest_message = format!(
                    "Blocked potentially destructive command inside read-only skill '{}'. Local reflexes never execute destructive mutations without human/primary approval.",
                    skill.title
                );
                d.model_used = model_used;
                done!(d);
            }
        }
    }
    gates.schema_and_safety = true;

    // Gate 3: calibrated token logprob confidence
    let conf = mean_confidence_from_logprobs(&choice);
    if conf >= 0.0 && conf < skill.confidence_floor {
        let mut d = abstain_base("low_confidence", skill, match_score, &gates);
        d.honest_message = format!(
            "Local model confidence ({}) is below the safety floor ({}) for skill '{}'. I won't guess — escalating to your primary model.",
            pct(conf),
            pct(skill.confidence_floor),
            skill.title
        );
        d.confidence = conf;
        d.suggested_next_step =
            "Solve with primary model and record via littlebit_reflex(action='teach') to strengthen confidence."
                .to_string();
        d.model_used = model_used;
        done!(d);
    }
    gates.confidence_ok = true;

    let mut d = Decision::new("execute", "mastered_reflex");
    d.honest_message = format!("Executed verified local reflex '{}'.", skill.title);
    d.matched_skill = Some(skill.skill_id.clone());
    d.skill_status = skill.status().to_string();
    d.match_score = match_score;
    d.confidence = if conf >= 0.0 { conf } else { 1.0 };
    d.confidence_floor = skill.confidence_floor;
    d.response_text = text;
    d.tool_call = tc;
    d.should_escalate = false;
    d.model_used = model_used;
    d.gates = gates;
    done!(d);
}

fn abstain_base(reason: &str, skill: &SkillRecord, match_score: f64, gates: &Gates) -> Decision {
    let mut d = Decision::new("abstain", reason);
    d.matched_skill = Some(skill.skill_id.clone());
    d.skill_status = skill.status().to_string();
    d.match_score = match_score;
    d.confidence_floor = skill.confidence_floor;
    d.should_escalate = true;
    d.gates = gates.clone();
    d
}

fn untrained_decision(skill: &SkillRecord, match_score: f64, gates: Gates) -> Decision {
    let mut d = Decision::new("abstain", "muscle_memory_untrained");
    d.honest_message = format!(
        "I recognize this belongs to skill '{}' ({}), but my local muscle memory for it is still '{}' ({}/{} trained examples, eval pass rate {}). I won't guess or take action until this skill is trained and verified. Escalate to your primary model.",
        skill.title,
        skill.skill_id,
        skill.status(),
        skill.examples_trained,
        skill.min_examples_required,
        pct(skill.eval_pass_rate)
    );
    d.matched_skill = Some(skill.skill_id.clone());
    d.skill_status = skill.status().to_string();
    d.match_score = match_score;
    d.confidence_floor = skill.confidence_floor;
    d.should_escalate = true;
    if skill.examples_collected < skill.min_examples_required {
        d.suggested_next_step = format!(
            "Collect {} more example(s) and run littlebit_train for '{}'.",
            std::cmp::max(0, skill.min_examples_required - skill.examples_collected),
            skill.skill_id
        );
    } else {
        d.suggested_next_step =
            format!("Run the eval suite and littlebit_train for '{}' to clear Gate 1.", skill.skill_id);
    }
    d.gates = gates;
    d
}

/// Options for `record_mastery_example`.
pub struct TeachOpts {
    pub skill_id: String,
    pub prompt: String,
    pub verified_response: String,
    pub datasets_dir: std::path::PathBuf,
    pub title: String,
    pub domain: String,
    pub triggers: Vec<String>,
    pub allowed_tools: Vec<String>,
}

/// `record_mastery_example`: record a verified primary-model solution into a skill's
/// muscle-memory corpus (`hermes_feedback.jsonl`) and count it toward training.
pub fn record_mastery_example(ledger: &mut Ledger, opts: &TeachOpts) -> Value {
    let _ = std::fs::create_dir_all(&opts.datasets_dir);
    if ledger.get(&opts.skill_id).is_none() {
        let title = if opts.title.is_empty() {
            opts.skill_id
                .replace('-', " ")
                .split_whitespace()
                .map(|w| {
                    let mut c = w.chars();
                    match c.next() {
                        Some(f) => f.to_uppercase().collect::<String>() + c.as_str(),
                        None => String::new(),
                    }
                })
                .collect::<Vec<_>>()
                .join(" ")
        } else {
            opts.title.clone()
        };
        let triggers =
            if opts.triggers.is_empty() { vec![opts.skill_id.replace('-', " ")] } else { opts.triggers.clone() };
        let domain = if opts.domain.is_empty() { "custom".to_string() } else { opts.domain.clone() };
        ledger.insert(SkillRecord {
            skill_id: opts.skill_id.clone(),
            title,
            domain,
            description: format!("User-taught Hermes reflex skill for {}.", opts.skill_id),
            triggers,
            allowed_tools: opts.allowed_tools.clone(),
            read_only: true,
            examples_collected: 0,
            examples_trained: 0,
            eval_pass_rate: 0.0,
            confidence_floor: crate::ledger::DEFAULT_MIN_CONFIDENCE,
            min_examples_required: crate::ledger::DEFAULT_MIN_EXAMPLES as i64,
            trained_model: String::new(),
            last_trained_at: 0,
            abstain_policy: "strict".into(),
        });
    }
    let rec =
        ledger.increment_collected(&opts.skill_id, 1).cloned().unwrap_or_else(|| SkillRecord::from_json(&Value::Null));

    let fb_file = opts.datasets_dir.join("hermes_feedback.jsonl");
    let entry = json!({
        "ts": crate::now_epoch(),
        "tag": opts.skill_id,
        "prompt": opts.prompt.trim(),
        "bad_local_response": "[ABSTAINED_NO_MUSCLE_MEMORY]",
        "better_response": opts.verified_response.trim(),
    });
    let mut body = String::new();
    if let Ok(existing) = std::fs::read_to_string(&fb_file) {
        body.push_str(&existing);
    }
    body.push_str(&serde_json::to_string(&entry).unwrap_or_default());
    body.push('\n');
    let _ = std::fs::write(&fb_file, body);

    json!({
        "ok": true,
        "skill": rec.to_json(),
        "feedback_file": fb_file.to_string_lossy(),
        "ready_to_train": rec.examples_collected >= rec.min_examples_required,
    })
}

/// `evaluate_chat`: None when the local model may answer; Some(abstain) for untaught work.
pub fn evaluate_chat(prompt: &str, ledger: &Ledger) -> Option<Decision> {
    if is_question(prompt) {
        return None;
    }
    let (skill, _score) = ledger.match_skill(prompt);
    let low = prompt.to_lowercase();
    let hint = CHAT_ACTION_HINTS.iter().any(|k| low.contains(k));
    if skill.is_some() || hint {
        let dec = evaluate_reflex(prompt, ledger, &ReflexOpts { dry_run: true, mock_completion: None });
        if dec.decision == "abstain" {
            return Some(dec);
        }
    }
    None
}
