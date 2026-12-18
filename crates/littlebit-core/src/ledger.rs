//! Competence ledger: `reflex/competence.py` (SkillRecord, status, match_skill, tokenize).

use serde_json::Value;

pub const DEFAULT_MIN_EXAMPLES: u32 = 5;
pub const DEFAULT_MIN_EVAL_PASS: f64 = 0.80;
pub const DEFAULT_MIN_CONFIDENCE: f64 = 0.72;
pub const DEFAULT_MIN_MATCH_SCORE: f64 = 0.22;

/// Python's `round(x, n)`: nearest decimal, ties to even, parsed back to f64.
pub fn round_to(x: f64, n: usize) -> f64 {
    format!("{:.*}", n, x).parse::<f64>().unwrap_or(x)
}

#[derive(Clone, Debug, PartialEq)]
pub struct SkillRecord {
    pub skill_id: String,
    pub title: String,
    pub domain: String,
    pub description: String,
    pub triggers: Vec<String>,
    pub allowed_tools: Vec<String>,
    pub read_only: bool,
    pub examples_collected: i64,
    pub examples_trained: i64,
    pub eval_pass_rate: f64,
    pub confidence_floor: f64,
    pub min_examples_required: i64,
    pub trained_model: String,
    pub last_trained_at: i64,
    pub abstain_policy: String,
}

impl SkillRecord {
    pub fn from_json(v: &Value) -> SkillRecord {
        let s = |k: &str| v.get(k).and_then(|x| x.as_str()).unwrap_or("").to_string();
        let f = |k: &str, d: f64| v.get(k).and_then(|x| x.as_f64()).unwrap_or(d);
        let i = |k: &str, d: i64| v.get(k).and_then(|x| x.as_i64()).unwrap_or(d);
        let b = |k: &str, d: bool| v.get(k).and_then(|x| x.as_bool()).unwrap_or(d);
        let list = |k: &str| {
            v.get(k)
                .and_then(|x| x.as_array())
                .map(|a| a.iter().filter_map(|e| e.as_str().map(str::to_string)).collect())
                .unwrap_or_default()
        };
        SkillRecord {
            skill_id: s("skill_id"),
            title: s("title"),
            domain: s("domain"),
            description: s("description"),
            triggers: list("triggers"),
            allowed_tools: list("allowed_tools"),
            read_only: b("read_only", true),
            examples_collected: i("examples_collected", 0),
            examples_trained: i("examples_trained", 0),
            eval_pass_rate: f("eval_pass_rate", 0.0),
            confidence_floor: f("confidence_floor", DEFAULT_MIN_CONFIDENCE),
            min_examples_required: i("min_examples_required", DEFAULT_MIN_EXAMPLES as i64),
            trained_model: s("trained_model"),
            last_trained_at: i("last_trained_at", 0),
            abstain_policy: {
                let a = s("abstain_policy");
                if a.is_empty() {
                    "strict".to_string()
                } else {
                    a
                }
            },
        }
    }

    /// `SkillRecord.status`: mastered / learning / untrained.
    pub fn status(&self) -> &'static str {
        if self.examples_trained >= self.min_examples_required && self.eval_pass_rate >= DEFAULT_MIN_EVAL_PASS {
            return "mastered";
        }
        if self.examples_collected > 0 || self.examples_trained > 0 {
            return "learning";
        }
        "untrained"
    }

    pub fn can_execute(&self) -> bool {
        self.status() == "mastered"
    }
}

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
/// The boundaries are ASCII alnum only — Python's character class is `[a-z0-9]`, not `\w`.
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

#[derive(Clone, Debug, Default, PartialEq)]
pub struct Ledger {
    /// insertion order preserved: Python iterates `self.skills.values()` in dict order
    pub skills: Vec<SkillRecord>,
}

impl Ledger {
    pub fn new() -> Ledger {
        Ledger { skills: Vec::new() }
    }

    pub fn get(&self, skill_id: &str) -> Option<&SkillRecord> {
        self.skills.iter().find(|r| r.skill_id == skill_id)
    }

    pub fn insert(&mut self, rec: SkillRecord) {
        if let Some(existing) = self.skills.iter_mut().find(|r| r.skill_id == rec.skill_id) {
            *existing = rec;
        } else {
            self.skills.push(rec);
        }
    }

    /// `CompetenceLedger.upsert_skill`: store the record (replacing a prior one with the same id)
    /// and return the stored copy.
    pub fn upsert_skill(&mut self, rec: SkillRecord) -> SkillRecord {
        let id = rec.skill_id.clone();
        self.insert(rec);
        self.get(&id).cloned().unwrap_or_else(|| SkillRecord::from_json(&Value::Null))
    }

    /// `CompetenceLedger.register_training_result`: raise trained count to `max(old, n)`, set the
    /// eval pass rate, keep the last non-empty model name, stamp the time.
    pub fn register_training_result(
        &mut self,
        skill_id: &str,
        examples_trained: i64,
        eval_pass_rate: f64,
        trained_model: &str,
    ) -> Result<SkillRecord, String> {
        let Some(rec) = self.skills.iter_mut().find(|r| r.skill_id == skill_id) else {
            return Err(format!("Unknown skill_id: {skill_id}"));
        };
        rec.examples_trained = rec.examples_trained.max(examples_trained);
        rec.eval_pass_rate = eval_pass_rate;
        if !trained_model.is_empty() {
            rec.trained_model = trained_model.to_string();
        }
        rec.last_trained_at = crate::now_epoch();
        Ok(rec.clone())
    }

    /// `CompetenceLedger.increment_collected`: add `delta` to `examples_collected`.
    pub fn increment_collected(&mut self, skill_id: &str, delta: i64) -> Option<&SkillRecord> {
        let rec = self.skills.iter_mut().find(|r| r.skill_id == skill_id)?;
        rec.examples_collected += delta;
        Some(rec)
    }

    /// `CompetenceLedger.summary`: totals per status plus every record's dict.
    pub fn summary(&self, ledger_path: &str) -> Value {
        let all: Vec<Value> = self.skills.iter().map(|r| r.to_json()).collect();
        let count = |s: &str| self.skills.iter().filter(|r| r.status() == s).count();
        serde_json::json!({
            "ledger_path": ledger_path,
            "total_skills": all.len(),
            "mastered_count": count("mastered"),
            "learning_count": count("learning"),
            "untrained_count": count("untrained"),
            "skills": all,
        })
    }

    /// Load the `CompetenceLedger.save()` shape: `{"schema_version":1,"skills":{id: {...}}}`.
    pub fn from_json(v: &Value) -> Ledger {
        let mut led = Ledger::new();
        if let Some(map) = v.get("skills").and_then(|s| s.as_object()) {
            for (sid, rec) in map {
                let mut r = SkillRecord::from_json(rec);
                if r.skill_id.is_empty() {
                    r.skill_id = sid.clone();
                }
                led.skills.push(r);
            }
        } else {
            led.skills = Vec::new();
        }
        led
    }

    pub fn from_json_str(s: &str) -> Ledger {
        match serde_json::from_str::<Value>(s) {
            Ok(v) => Ledger::from_json(&v),
            Err(_) => Ledger::new(),
        }
    }

    /// `match_skill`: trigger phrase hits + token overlap; below the floor -> None.
    pub fn match_skill(&self, prompt: &str) -> (Option<&SkillRecord>, f64) {
        let p_low = prompt.to_lowercase();
        let p_toks = tokenize(&p_low);
        let p_set: std::collections::BTreeSet<&String> = p_toks.iter().collect();
        let p_len = p_set.len();
        if p_len == 0 || self.skills.is_empty() {
            return (None, 0.0);
        }
        let mut best: Option<&SkillRecord> = None;
        let mut best_score = 0.0_f64;
        for rec in &self.skills {
            let phrase_hits =
                rec.triggers.iter().filter(|tr| !tr.is_empty() && has_phrase(&p_low, &tr.to_lowercase())).count()
                    as f64;
            let mut joined = String::new();
            for tr in &rec.triggers {
                joined.push_str(tr);
                joined.push(' ');
            }
            joined.push_str(&rec.title);
            joined.push(' ');
            joined.push_str(&rec.domain);
            joined.push(' ');
            joined.push_str(&rec.description);
            let trig_toks = tokenize(&joined);
            let trig_set: std::collections::BTreeSet<&String> = trig_toks.iter().collect();
            let overlap = p_set.intersection(&trig_set).count() as f64;
            let denom = if p_len > 3 { p_len as f64 } else { 3.0 };
            let score = (phrase_hits * 0.45) + (overlap / denom) * 0.65;
            if score > best_score {
                best_score = score;
                best = Some(rec);
            }
        }
        if best_score < DEFAULT_MIN_MATCH_SCORE {
            return (None, round_to(best_score, 3));
        }
        (best, round_to(best_score.min(1.0), 3))
    }

    /// `CompetenceLedger.save()` shape: `{"schema_version":1,"updated_at":N,"skills":{id: {...}}}`.
    /// Skills are keyed by id in sorted order, as Python's `sorted(self.skills.items())` does.
    pub fn to_json(&self) -> Value {
        let mut map = serde_json::Map::new();
        let mut sorted: Vec<&SkillRecord> = self.skills.iter().collect();
        sorted.sort_by(|a, b| a.skill_id.cmp(&b.skill_id));
        for r in sorted {
            map.insert(r.skill_id.clone(), r.to_json());
        }
        serde_json::json!({
            "schema_version": 1,
            "updated_at": crate::now_epoch(),
            "skills": Value::Object(map),
        })
    }

    pub fn load(path: &std::path::Path) -> Ledger {
        match std::fs::read_to_string(path) {
            Ok(s) => Ledger::from_json_str(&s),
            Err(_) => Ledger::new(),
        }
    }

    /// Atomic save (tmp + rename), like the Python `_write_json_atomic`.
    pub fn save(&self, path: &std::path::Path) -> std::io::Result<()> {
        if let Some(parent) = path.parent() {
            std::fs::create_dir_all(parent)?;
        }
        let tmp = path.with_extension(format!("{}.tmp", std::process::id()));
        std::fs::write(&tmp, serde_json::to_string_pretty(&self.to_json()).unwrap_or_default())?;
        std::fs::rename(&tmp, path)
    }
}

impl SkillRecord {
    /// `SkillRecord.to_dict()`: every field plus the derived `status` / `can_execute`.
    pub fn to_json(&self) -> Value {
        serde_json::json!({
            "skill_id": self.skill_id,
            "title": self.title,
            "domain": self.domain,
            "description": self.description,
            "triggers": self.triggers,
            "allowed_tools": self.allowed_tools,
            "read_only": self.read_only,
            "examples_collected": self.examples_collected,
            "examples_trained": self.examples_trained,
            "eval_pass_rate": self.eval_pass_rate,
            "confidence_floor": self.confidence_floor,
            "min_examples_required": self.min_examples_required,
            "trained_model": self.trained_model,
            "last_trained_at": self.last_trained_at,
            "abstain_policy": self.abstain_policy,
            "status": self.status(),
            "can_execute": self.can_execute(),
        })
    }
}
