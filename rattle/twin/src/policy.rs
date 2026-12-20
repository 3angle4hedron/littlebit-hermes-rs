//! Pure-Rust twin of the Rattle reflex core in `../core/src/main.rt`.
//!
//! Both speak the `LB1` wire (one tab-separated request line, one response
//! line) and must answer every row of `../vectors/policy-v1.tsv` identically.
//! `littlebit-core` wires these functions into `ledger` and `router`; the
//! Rattle binary is the parallel core.
//!
//! The wire is ASCII-only (`ERR non_ascii` otherwise). The public functions
//! keep the full Unicode behaviour of the Python port; on ASCII input they
//! agree exactly with the Rattle core's ASCII folds.

pub const MAX_INPUT: usize = 1 << 20;

pub const DEFAULT_MIN_MATCH_SCORE: f64 = 0.22;
pub const DEFAULT_MIN_EVAL_PASS: f64 = 0.80;

// ---------------------------------------------------------------- tokenize

const STOPWORDS: &[&str] = &[
    "a", "an", "and", "are", "as", "at", "be", "by", "can", "do", "for", "from", "has", "have", "how", "if", "in",
    "into", "is", "it", "its", "of", "on", "or", "our", "that", "the", "their", "them", "then", "there", "these",
    "this", "to", "was", "were", "what", "when", "where", "which", "who", "will", "with", "your", "you",
];

/// `_tokenize`: `re.findall(r"[a-z0-9_]+", text.lower())`, len >= 2, minus stopwords.
pub fn tokenize(text: &str) -> Vec<String> {
    let low = text.to_lowercase();
    let mut out: Vec<String> = Vec::new();
    let mut cur = String::new();
    for ch in low.chars() {
        if ch.is_ascii_lowercase() || ch.is_ascii_digit() || ch == '_' {
            cur.push(ch);
        } else if !cur.is_empty() {
            let tok = std::mem::take(&mut cur);
            if tok.len() >= 2 && !STOPWORDS.contains(&tok.as_str()) {
                out.push(tok);
            }
        }
    }
    if !cur.is_empty() && cur.len() >= 2 && !STOPWORDS.contains(&cur.as_str()) {
        out.push(cur);
    }
    out
}

/// `re.search(rf"(?<![a-z0-9]){re.escape(needle)}(?![a-z0-9])", hay)`.
pub fn has_phrase(hay: &str, needle: &str) -> bool {
    if needle.is_empty() {
        return false;
    }
    let h = hay.as_bytes();
    let n = needle.as_bytes();
    if n.len() > h.len() {
        return false;
    }
    let is_b = |c: u8| c.is_ascii_lowercase() || c.is_ascii_digit();
    let mut i = 0;
    while i + n.len() <= h.len() {
        if &h[i..i + n.len()] == n {
            let before_ok = i == 0 || !is_b(h[i - 1]);
            let after = i + n.len();
            let after_ok = after == h.len() || !is_b(h[after]);
            if before_ok && after_ok {
                return true;
            }
        }
        i += 1;
    }
    false
}

// ---------------------------------------------------------------- status

/// `SkillRecord.status`: mastered / learning / untrained.
pub fn status(
    examples_collected: i64,
    examples_trained: i64,
    min_examples_required: i64,
    eval_pass_rate: f64,
) -> &'static str {
    if examples_trained >= min_examples_required && eval_pass_rate >= DEFAULT_MIN_EVAL_PASS {
        return "mastered";
    }
    if examples_collected > 0 || examples_trained > 0 {
        return "learning";
    }
    "untrained"
}

// ---------------------------------------------------------------- degenerate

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

// ---------------------------------------------------------------- question

const CHAT_INTERROGATIVES: &[&str] = &[
    "what", "how", "why", "when", "where", "which", "who", "whom", "whose", "can", "could", "should", "would", "will",
    "shall", "is", "are", "was", "were", "do", "does", "did", "am", "have", "has", "had", "tell", "explain", "define",
    "describe", "list",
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

// ---------------------------------------------------------------- dangerous

fn is_word_char(c: char) -> bool {
    c.is_alphanumeric() || c == '_'
}

fn has_word(hay: &str, word: &str) -> bool {
    let chars: Vec<char> = hay.to_lowercase().chars().collect();
    let w: Vec<char> = word.to_lowercase().chars().collect();
    if w.is_empty() || w.len() > chars.len() {
        return false;
    }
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

fn word_ws_phrase(hay: &str, word: &str, rest: &str) -> bool {
    let low: Vec<char> = hay.to_lowercase().chars().collect();
    let w: Vec<char> = word.to_lowercase().chars().collect();
    let r: Vec<char> = rest.to_lowercase().chars().collect();
    if w.is_empty() || w.len() > low.len() {
        return false;
    }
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

// ---------------------------------------------------------------- match

/// One skill record's match result against a prompt. `score` is the raw
/// weighted score; `matched` is true when it clears the 0.22 floor.
pub struct MatchOut {
    pub score: f64,
    pub matched: bool,
}

/// `CompetenceLedger.match_skill` for one skill: trigger phrase hits + token
/// overlap, weighted 0.45 / 0.65 over `max(prompt tokens, 3)`.
pub fn match_skill(prompt: &str, triggers: &[String], title: &str, domain: &str, description: &str) -> MatchOut {
    let p_low = prompt.to_lowercase();
    let p_toks = tokenize(&p_low);
    let p_set: std::collections::BTreeSet<&String> = p_toks.iter().collect();
    let p_len = p_set.len();
    if p_len == 0 {
        return MatchOut { score: 0.0, matched: false };
    }
    let phrase_hits =
        triggers.iter().filter(|tr| !tr.is_empty() && has_phrase(&p_low, &tr.to_lowercase())).count() as f64;
    let mut joined = String::new();
    for tr in triggers {
        joined.push_str(tr);
        joined.push(' ');
    }
    joined.push_str(title);
    joined.push(' ');
    joined.push_str(domain);
    joined.push(' ');
    joined.push_str(description);
    let trig_toks = tokenize(&joined);
    let trig_set: std::collections::BTreeSet<&String> = trig_toks.iter().collect();
    let overlap = p_set.intersection(&trig_set).count() as f64;
    let denom = if p_len > 3 { p_len as f64 } else { 3.0 };
    let score = (phrase_hits * 0.45) + (overlap / denom) * 0.65;
    MatchOut { score, matched: score >= DEFAULT_MIN_MATCH_SCORE }
}

// ---------------------------------------------------------------- gate

/// The branch order of `evaluate_reflex` in `crates/littlebit-core/src/router.rs`.
/// `dry_run` means dry-run with no mock completion; `confidence` is negative
/// when the model reported no logprobs.
#[allow(clippy::too_many_arguments)]
pub fn gate(
    matched: bool,
    mastered: bool,
    dry_run: bool,
    offline: bool,
    self_abstain: bool,
    degenerate: bool,
    tool_err: bool,
    has_tool: bool,
    tool_allowed: bool,
    read_only: bool,
    dangerous: bool,
    confidence: f64,
    floor: f64,
) -> (&'static str, &'static str) {
    if !matched {
        return ("abstain", "no_matching_skill");
    }
    if !mastered {
        return ("abstain", "muscle_memory_untrained");
    }
    if dry_run {
        return ("execute", "dry_run_mastered_skill");
    }
    if offline {
        return ("abstain", "server_offline");
    }
    if self_abstain {
        return ("abstain", "model_self_abstained");
    }
    if degenerate {
        return ("abstain", "degenerate_output");
    }
    if tool_err {
        return ("abstain", "invalid_tool_schema");
    }
    if has_tool && !tool_allowed {
        return ("abstain", "disallowed_tool");
    }
    if has_tool && read_only && dangerous {
        return ("abstain", "blocked_destructive_action");
    }
    if confidence >= 0.0 && confidence < floor {
        return ("abstain", "low_confidence");
    }
    ("execute", "mastered_reflex")
}

// ---------------------------------------------------------------- wire

fn parse_flag(s: &str) -> Result<bool, &'static str> {
    match s {
        "0" => Ok(false),
        "1" => Ok(true),
        _ => Err("bad_flag"),
    }
}

fn parse_i64(s: &str) -> Result<i64, &'static str> {
    let b = s.as_bytes();
    if b.is_empty() {
        return Err("bad_int");
    }
    let mut i = 0usize;
    let mut neg = false;
    if b[0] == b'-' {
        neg = true;
        i = 1;
        if b.len() == 1 {
            return Err("bad_int");
        }
    }
    let mut v = 0i64;
    while i < b.len() {
        let c = b[i];
        if !c.is_ascii_digit() {
            return Err("bad_int");
        }
        v = v * 10 + (c - b'0') as i64;
        i += 1;
    }
    Ok(if neg { -v } else { v })
}

fn handle(line: &str) -> String {
    let fields: Vec<&str> = line.split('\t').collect();
    if fields.first().copied() != Some("LB1") {
        return "ERR bad_header\n".to_string();
    }
    let Some(cmd) = fields.get(1).copied() else {
        return "ERR bad_command\n".to_string();
    };
    match cmd {
        "tokenize" => {
            if fields.len() != 3 {
                return "ERR bad_arity\n".to_string();
            }
            format!("{}\n", tokenize(fields[2]).join(","))
        }
        "has_phrase" => {
            if fields.len() != 4 {
                return "ERR bad_arity\n".to_string();
            }
            format!("{}\n", u8::from(has_phrase(fields[2], fields[3])))
        }
        "degenerate" => {
            if fields.len() != 3 {
                return "ERR bad_arity\n".to_string();
            }
            format!("{}\n", u8::from(is_degenerate(fields[2])))
        }
        "question" => {
            if fields.len() != 3 {
                return "ERR bad_arity\n".to_string();
            }
            format!("{}\n", u8::from(is_question(fields[2])))
        }
        "dangerous" => {
            if fields.len() != 3 {
                return "ERR bad_arity\n".to_string();
            }
            format!("{}\n", u8::from(is_dangerous(fields[2])))
        }
        "status" => {
            if fields.len() != 6 {
                return "ERR bad_arity\n".to_string();
            }
            let mut vals = [0i64; 4];
            for (k, f) in fields[2..6].iter().enumerate() {
                vals[k] = match parse_i64(f) {
                    Ok(v) => v,
                    Err(e) => return format!("ERR {e}\n"),
                };
            }
            format!("{}\n", status(vals[0], vals[1], vals[2], vals[3] as f64 / 1000.0))
        }
        "match" => {
            if fields.len() != 7 {
                return "ERR bad_arity\n".to_string();
            }
            let triggers: Vec<String> = fields[3].split(',').map(str::to_string).collect();
            let out = match_skill(fields[2], &triggers, fields[4], fields[5], fields[6]);
            let s = if out.matched { out.score.min(1.0) } else { out.score };
            let milli = (s * 1000.0 + 0.5) as u32;
            format!("{}\t{}\n", milli, u8::from(out.matched))
        }
        "gate" => {
            if fields.len() != 15 {
                return "ERR bad_arity\n".to_string();
            }
            let mut flags = [false; 11];
            for (k, f) in fields[2..13].iter().enumerate() {
                flags[k] = match parse_flag(f) {
                    Ok(v) => v,
                    Err(e) => return format!("ERR {e}\n"),
                };
            }
            let conf = match parse_i64(fields[13]) {
                Ok(v) => v,
                Err(e) => return format!("ERR {e}\n"),
            };
            let floor = match parse_i64(fields[14]) {
                Ok(v) => v,
                Err(e) => return format!("ERR {e}\n"),
            };
            let out = gate(
                flags[0],
                flags[1],
                flags[2],
                flags[3],
                flags[4],
                flags[5],
                flags[6],
                flags[7],
                flags[8],
                flags[9],
                flags[10],
                conf as f64 / 1000.0,
                floor as f64 / 1000.0,
            );
            format!("{}\t{}\n", out.0, out.1)
        }
        _ => "ERR bad_command\n".to_string(),
    }
}

/// Answer a whole stdin buffer as the Rattle core does, including framing errors.
pub fn respond_bytes(buf: &[u8]) -> String {
    if buf.len() > MAX_INPUT {
        return "ERR too_large\n".to_string();
    }
    if buf.iter().any(|b| *b >= 128) {
        return "ERR non_ascii\n".to_string();
    }
    let s: String = buf.iter().map(|b| *b as char).collect();
    let Some(body) = s.strip_suffix('\n') else {
        return "ERR bad_line\n".to_string();
    };
    if body.bytes().any(|c| c == 10) {
        return "ERR trailing_data\n".to_string();
    }
    handle(body)
}
