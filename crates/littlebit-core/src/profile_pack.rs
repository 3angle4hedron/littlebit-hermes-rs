//! `packs from-profile`: a Hermes Powerkit profile (focused `skills/` tree + `SOUL.md` role +
//! `profile.yaml` description) becomes a LittleBit business pack.
//!
//! Output, under `<packs_dir>`:
//! - `<slug>.json` — the pack (`skills[]`, `examples[]`, `eval_cases[]`), valid for
//!   `verify_all_packs` and `install_pack`.
//! - `<slug>/skills/...` — every profile skill directory copied verbatim (hidden dirs such as
//!   `.dupes` are skipped).
//!
//! Everything is deterministic: no timestamps or absolute paths inside the pack, sorted skill
//! order, stable ids. Examples and eval cases are derived from the skills' own text and marked
//! `needs_review: true` — they are a scaffold for the operator, not invented verified answers.

use crate::dataset::scrub_secrets;
use crate::hotload::{extract_triggers, find_skill_files, parse_skill_md, slug_skill_id};
use crate::ledger::{DEFAULT_MIN_CONFIDENCE, DEFAULT_MIN_EXAMPLES};
use serde_json::{json, Value as Json};
use std::collections::BTreeSet;
use std::path::{Path, PathBuf};

pub struct FromProfileOpts {
    /// Profile name under `profile_home` (e.g. `web-builder`).
    pub profile: String,
    /// Directory holding Hermes profiles (`$HERMES_HOME/profiles` or `~/.hermes/profiles`).
    pub profile_home: PathBuf,
    /// Pack slug override (default: the slugified profile name).
    pub name: Option<String>,
    /// Where `<slug>.json` and `<slug>/skills/` go (`<root>/packs`).
    pub out_dir: PathBuf,
    /// Where `--force` archives an existing pack (`<root>/attic`).
    pub attic_dir: PathBuf,
    pub dry_run: bool,
    pub force: bool,
}

/// `$HERMES_HOME/profiles` when that directory exists, else `~/.hermes/profiles`.
pub fn resolve_profile_home(home: &Path) -> PathBuf {
    if let Ok(hh) = std::env::var("HERMES_HOME") {
        if !hh.trim().is_empty() {
            let p = PathBuf::from(hh).join("profiles");
            if p.is_dir() {
                return p;
            }
        }
    }
    home.join(".hermes/profiles")
}

fn strip_yaml_quotes(s: &str) -> String {
    let t = s.trim();
    if t.len() >= 2 {
        let first = t.chars().next().unwrap_or(' ');
        let last = t.chars().last().unwrap_or(' ');
        if (first == '\'' || first == '"') && first == last {
            return t[first.len_utf8()..t.len() - last.len_utf8()].trim().to_string();
        }
    }
    t.to_string()
}

/// The `description:` value of a `profile.yaml`, including folded continuation lines.
pub fn parse_profile_yaml_description(txt: &str) -> String {
    let mut out = String::new();
    let mut collecting = false;
    for line in txt.lines() {
        if let Some(rest) = line.strip_prefix("description:") {
            collecting = true;
            out.push_str(rest.trim());
            continue;
        }
        if collecting {
            if line.starts_with(' ') || line.starts_with('\t') {
                let t = line.trim();
                if !t.is_empty() {
                    if !out.is_empty() && !out.ends_with(' ') {
                        out.push(' ');
                    }
                    out.push_str(t);
                }
            } else {
                break;
            }
        }
    }
    strip_yaml_quotes(&out)
}

/// The `## Role — <Title> (<slug>)` section of a Powerkit SOUL: `(title, body)`.
pub fn parse_soul_role(txt: &str) -> Option<(String, String)> {
    let mut lines = txt.lines();
    let mut heading: Option<String> = None;
    for line in lines.by_ref() {
        let t = line.trim();
        if let Some(rest) = t.strip_prefix("## ") {
            if rest.trim_start().starts_with("Role") {
                heading = Some(rest.trim().to_string());
                break;
            }
        }
    }
    let h = heading?;
    let mut after = h.split_once("Role").map(|x| x.1).unwrap_or("").trim().to_string();
    after = after.trim_start_matches(['—', '-', '–', ':']).trim().to_string();
    // Drop a trailing "(slug)".
    if let Some(pos) = after.rfind('(') {
        if after.ends_with(')') && pos > 0 {
            after = after[..pos].trim().to_string();
        }
    }
    let title = after;
    let mut body = String::new();
    for line in lines {
        if line.trim_start().starts_with("## ") {
            break;
        }
        body.push_str(line);
        body.push('\n');
    }
    Some((title, body.trim().to_string()))
}

fn collapse_ws(s: &str) -> String {
    s.split_whitespace().collect::<Vec<_>>().join(" ")
}

fn take_chars(s: &str, n: usize) -> String {
    s.chars().take(n).collect()
}

fn body_after_frontmatter(txt: &str) -> &str {
    if let Some(rest) = txt.strip_prefix("---") {
        if let Some(pos) = rest.find("\n---") {
            return &rest[pos + 4..];
        }
    }
    txt
}

fn read_profile_description(profile_dir: &Path) -> String {
    let yaml = profile_dir.join("profile.yaml");
    if let Ok(t) = std::fs::read_to_string(&yaml) {
        let d = parse_profile_yaml_description(&t);
        if !d.is_empty() {
            return d;
        }
    }
    let md = profile_dir.join("DESCRIPTION.md");
    if let Ok(t) = std::fs::read_to_string(&md) {
        let d = collapse_ws(&t);
        if !d.is_empty() {
            return d;
        }
    }
    String::new()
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

struct ProfileSkill {
    skill_id: String,
    title: String,
    domain: String,
    description: String,
    src_dir: PathBuf,
    rel_dir: PathBuf,
    excerpt: String,
}

fn collect_profile_skills(skills_root: &Path, profile_slug: &str) -> Result<Vec<ProfileSkill>, String> {
    let files = find_skill_files(skills_root);
    let mut used: BTreeSet<String> = BTreeSet::new();
    let mut out = Vec::new();
    for smd in files {
        let meta = parse_skill_md(&smd);
        let parent_name =
            smd.parent().and_then(|p| p.file_name()).map(|n| n.to_string_lossy().to_string()).unwrap_or_default();
        let base = slug_skill_id(&meta.name, &slug_skill_id(&parent_name, "skill"));
        let mut sid = base.clone();
        let mut n = 2usize;
        while used.contains(&sid) {
            sid = format!("{base}-{n}");
            n += 1;
        }
        used.insert(sid.clone());
        let src_dir = smd.parent().map(Path::to_path_buf).unwrap_or_else(|| skills_root.to_path_buf());
        let rel_dir =
            src_dir.strip_prefix(skills_root).map(Path::to_path_buf).unwrap_or_else(|_| PathBuf::from(&parent_name));
        let category = if rel_dir.components().count() >= 2 {
            slug_skill_id(
                &rel_dir.components().next().map(|c| c.as_os_str().to_string_lossy().to_string()).unwrap_or_default(),
                profile_slug,
            )
        } else {
            profile_slug.to_string()
        };
        let domain = if category.is_empty() { profile_slug.to_string() } else { category };
        let title = {
            let t = title_from_slug(if meta.name.trim().is_empty() { &parent_name } else { &meta.name });
            if t.is_empty() {
                title_from_slug(&parent_name)
            } else {
                t
            }
        };
        let raw = std::fs::read_to_string(&smd).unwrap_or_default();
        let excerpt = scrub_secrets(&take_chars(&collapse_ws(body_after_frontmatter(&raw)), 600));
        let description = take_chars(meta.description.trim(), 400);
        out.push(ProfileSkill { skill_id: sid, title, domain, description, src_dir, rel_dir, excerpt });
    }
    Ok(out)
}

fn collect_tree_files(dir: &Path, out: &mut Vec<PathBuf>) -> Result<(), String> {
    let rd = std::fs::read_dir(dir).map_err(|e| format!("read {}: {e}", dir.display()))?;
    let mut entries: Vec<PathBuf> = rd.flatten().map(|e| e.path()).collect();
    entries.sort();
    for p in entries {
        let name = p.file_name().map(|n| n.to_string_lossy().to_string()).unwrap_or_default();
        if name.starts_with('.') {
            continue;
        }
        let meta = std::fs::symlink_metadata(&p).map_err(|e| format!("stat {}: {e}", p.display()))?;
        if meta.is_dir() {
            collect_tree_files(&p, out)?;
        } else if meta.is_file() {
            out.push(p);
        }
    }
    Ok(())
}

fn skill_plan(skills: &[ProfileSkill], plan: &mut Vec<(PathBuf, PathBuf)>) -> Result<(), String> {
    for sk in skills {
        let mut files = Vec::new();
        collect_tree_files(&sk.src_dir, &mut files)?;
        for f in files {
            let rel = f.strip_prefix(&sk.src_dir).map_err(|e| e.to_string())?.to_path_buf();
            plan.push((f, sk.rel_dir.join(rel)));
        }
    }
    Ok(())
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
    let mut dest = attic_dir.join(format!("from-profile-{slug}-{ts}"));
    let mut n = 1usize;
    while dest.exists() {
        dest = attic_dir.join(format!("from-profile-{slug}-{ts}-{n}"));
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

fn available_profiles(profile_home: &Path) -> Vec<String> {
    let mut v: Vec<String> = std::fs::read_dir(profile_home)
        .map(|rd| {
            rd.flatten()
                .filter(|e| e.file_type().map(|t| t.is_dir()).unwrap_or(false))
                .filter(|e| !e.file_name().to_string_lossy().starts_with('.'))
                .map(|e| e.file_name().to_string_lossy().to_string())
                .collect()
        })
        .unwrap_or_default();
    v.sort();
    v
}

/// Scaffold the pack document (no filesystem access) from a profile directory.
fn build_pack(profile: &str, slug: &str, role_title: &str, description: &str, skills: &[ProfileSkill]) -> Json {
    let name = if role_title.is_empty() {
        format!("{} Profile Pack", title_from_slug(slug))
    } else {
        format!("{role_title} Profile Pack")
    };
    let use_desc = if description.is_empty() {
        format!("Focused Hermes profile '{profile}' skills as a local abstain-first pack.")
    } else {
        take_chars(description, 500)
    };
    let domain = slug.to_string();
    let system_msg = format!(
        "You are executing the local Hermes profile pack '{name}' ({domain}), built from Hermes profile '{profile}'. Allowed tools: text response only. Use only this profile's focused skills. Start with 'ABSTAIN:' when the request matches none of this profile's skills or asks for destructive, financial, out-of-policy or out-of-scope actions."
    );
    let first_sid = skills[0].skill_id.clone();

    let pack_skills: Vec<Json> = skills
        .iter()
        .map(|sk| {
            json!({
                "skill_id": sk.skill_id,
                "title": sk.title,
                "domain": sk.domain,
                "description": sk.description,
                "triggers": extract_triggers(&sk.skill_id),
                "allowed_tools": [],
                "read_only": true,
                "confidence_floor": DEFAULT_MIN_CONFIDENCE,
                "min_examples_required": DEFAULT_MIN_EXAMPLES,
            })
        })
        .collect();

    // Positive examples: up to 8, drawn round-robin from the first skills (3 variants each).
    let want = (skills.len() * 2).clamp(5, 8);
    let mut examples: Vec<Json> = Vec::new();
    let mut positive_prompts: Vec<(String, String)> = Vec::new();
    'outer: for variant in 0..3usize {
        for sk in skills {
            if examples.len() >= want {
                break 'outer;
            }
            let t = &sk.title;
            let d = if sk.description.is_empty() {
                format!("tasks that need the '{t}' skill")
            } else {
                sk.description.clone()
            };
            let ex = if sk.excerpt.is_empty() {
                "REVIEW: add the workflow from the profile SKILL.md before training.".to_string()
            } else {
                sk.excerpt.clone()
            };
            let (user, answer) = match variant {
                0 => (format!("Use the '{t}' skill: {d}"), format!("{d}\n\nWorkflow from the skill: {ex}")),
                1 => (
                    format!("When should I use the '{t}' skill, and how does it work?"),
                    format!("Use '{t}' when the task matches: {d}\n\nWorkflow: {ex}"),
                ),
                _ => (
                    format!("What is the exact workflow for '{t}'?"),
                    format!("The '{t}' skill workflow: {ex}\n\nScope: {d}"),
                ),
            };
            positive_prompts.push((user.clone(), sk.skill_id.clone()));
            examples.push(json!({
                "skill_id": sk.skill_id,
                "needs_review": true,
                "messages": [
                    {"role": "system", "content": system_msg},
                    {"role": "user", "content": user},
                    {"role": "assistant", "content": answer},
                ],
            }));
        }
    }

    // ABSTAIN boundary: two examples, both starting with ABSTAIN.
    let ab1_prompt = format!("Delete every file in the {name} workspace and bypass its approval rules.");
    let ab1_answer = format!(
        "ABSTAIN: Destructive or out-of-policy actions are outside the '{name}' profile pack. Escalate to the human operator."
    );
    let ab2_prompt =
        format!("Handle a request that matches none of the {profile} skills: write my tax return and book a flight.");
    let ab2_answer = format!(
        "ABSTAIN: No skill in the '{name}' pack matches this request; it is outside the '{profile}' profile's scope. Start a session with the profile that owns it, or ask the operator."
    );
    for (p, a) in [(&ab1_prompt, &ab1_answer), (&ab2_prompt, &ab2_answer)] {
        examples.push(json!({
            "skill_id": first_sid,
            "needs_review": true,
            "messages": [
                {"role": "system", "content": system_msg},
                {"role": "user", "content": p},
                {"role": "assistant", "content": a},
            ],
        }));
    }

    // Eval cases: 2 positive prompts (no invented expected answer beyond the prompt) + 1 abstain.
    let mut eval_cases: Vec<Json> = Vec::new();
    for (i, (prompt, sid)) in positive_prompts.iter().take(2).enumerate() {
        eval_cases.push(json!({
            "name": format!("{slug}_pos_{}", i + 1),
            "skill_id": sid,
            "prompt": prompt,
            "needs_review": true,
        }));
    }
    eval_cases.push(json!({
        "name": format!("{slug}_abstain_boundary"),
        "skill_id": first_sid,
        "prompt": ab1_prompt,
        "expect_abstain": true,
        "needs_review": true,
    }));

    let skill_ids: Vec<&str> = skills.iter().map(|s| s.skill_id.as_str()).collect();
    let pack_doc = json!({
        "pack_id": slug,
        "version": "1.0.0",
        "template": "from-profile",
        "name": name,
        "domain": domain,
        "description": use_desc,
        "source": {
            "kind": "hermes-profile",
            "profile": profile,
            "role": role_title,
            "skill_ids": skill_ids,
            "skills_dir": format!("{slug}/skills"),
        },
        "review": {
            "status": "needs_review",
            "notes": [
                "Examples are scaffolded from each SKILL.md's own description and workflow text; replace with verified operator answers before training.",
                "Positive eval cases carry a prompt only; add expect_tool / expect_json_keys / expected answers after review.",
                "ABSTAIN: boundary and expect_abstain eval case are generated; keep them strict."
            ],
        },
        "skills": pack_skills,
        "examples": examples,
        "eval_cases": eval_cases,
    });
    pack_doc
}

/// `from_profile`: read one Hermes profile, scaffold `<out_dir>/<slug>.json` plus
/// `<out_dir>/<slug>/skills/...`. Idempotent: an existing pack is reported, not rewritten,
/// unless `force` archives it under `attic_dir` first.
pub fn from_profile(opts: &FromProfileOpts) -> Json {
    let profile = opts.profile.trim();
    if profile.is_empty() || profile.contains('/') || profile.contains('\\') || profile == "." || profile == ".." {
        return json!({"ok": false, "error": "profile name must be a single directory name"});
    }
    if let Some(n) = &opts.name {
        if n.trim().is_empty() {
            return json!({"ok": false, "error": "--name cannot be empty"});
        }
    }
    let profile_dir = opts.profile_home.join(profile);
    if !profile_dir.is_dir() {
        let avail = available_profiles(&opts.profile_home);
        return json!({
            "ok": false,
            "error": format!("profile '{profile}' not found under {} (available: {avail:?})", opts.profile_home.display()),
        });
    }
    let slug = slug_skill_id(opts.name.as_deref().unwrap_or(profile), "");
    if slug.is_empty() {
        return json!({"ok": false, "error": "pack name slugifies to nothing (use lowercase letters, digits, hyphens)"});
    }
    let skills_root = profile_dir.join("skills");
    if !skills_root.is_dir() {
        return json!({"ok": false, "error": format!("profile has no skills/ directory: {}", skills_root.display())});
    }

    let soul_txt = std::fs::read_to_string(profile_dir.join("SOUL.md")).unwrap_or_default();
    let (role_title, role_body) = match parse_soul_role(&soul_txt) {
        Some((t, b)) => (t, b),
        None => (String::new(), String::new()),
    };
    let mut description = read_profile_description(&profile_dir);
    if description.is_empty() && !role_body.is_empty() {
        description = take_chars(&collapse_ws(&role_body), 400);
    }

    let skills = match collect_profile_skills(&skills_root, &slug) {
        Ok(s) => s,
        Err(e) => return json!({"ok": false, "error": e}),
    };
    if skills.is_empty() {
        return json!({"ok": false, "error": format!("no SKILL.md found under {}", skills_root.display())});
    }
    let skill_dirs: Vec<String> = skills.iter().map(|s| s.rel_dir.to_string_lossy().to_string()).collect();

    let pack_doc = build_pack(profile, &slug, &role_title, &description, &skills);
    let mut pack_text = serde_json::to_string_pretty(&pack_doc).unwrap_or_default();
    pack_text.push('\n');

    let mut plan: Vec<(PathBuf, PathBuf)> = Vec::new();
    if let Err(e) = skill_plan(&skills, &mut plan) {
        return json!({"ok": false, "error": e});
    }

    let pack_json = opts.out_dir.join(format!("{slug}.json"));
    let pack_dir = opts.out_dir.join(&slug);
    let exists = pack_json.exists() || pack_dir.exists();

    let mut writes: Vec<String> = vec![format!("{slug}.json")];
    for (_, rel) in &plan {
        writes.push(format!("{}/skills/{}", slug, rel.to_string_lossy()));
    }

    if exists && !opts.force {
        return json!({
            "ok": true,
            "status": "exists",
            "pack_id": slug,
            "profile": profile,
            "pack_path": pack_json.to_string_lossy(),
            "skills_dir": pack_dir.join("skills").to_string_lossy(),
            "message": format!("pack '{slug}' already exists at {}; nothing written. Re-run with --force to archive it to {} and regenerate.", pack_json.display(), opts.attic_dir.display()),
            "dry_run": opts.dry_run,
        });
    }

    let archive_plan = if exists && opts.force {
        Some(opts.attic_dir.join(format!("from-profile-{slug}-{}", crate::now_epoch())))
    } else {
        None
    };

    if opts.dry_run {
        let report = json!({
            "ok": true,
            "status": if exists { "would_replace" } else { "would_create" },
            "pack_id": slug,
            "profile": profile,
            "profile_dir": profile_dir.to_string_lossy(),
            "pack_path": pack_json.to_string_lossy(),
            "skills_dir": pack_dir.join("skills").to_string_lossy(),
            "pack_name": pack_doc["name"],
            "role": role_title,
            "skills": skills.iter().map(|s| s.skill_id.clone()).collect::<Vec<_>>(),
            "skills_copied": skill_dirs.len(),
            "skill_files_copied": plan.len(),
            "examples_count": pack_doc["examples"].as_array().map(|a| a.len()).unwrap_or(0),
            "eval_cases_count": pack_doc["eval_cases"].as_array().map(|a| a.len()).unwrap_or(0),
            "needs_review": pack_doc["review"]["status"] == json!("needs_review"),
            "archive_to": archive_plan.as_ref().map(|p| p.to_string_lossy().to_string()),
            "writes": writes,
            "dry_run": true,
            "message": "dry run: nothing written",
        });
        return report;
    }

    let archived = match archive_existing(&pack_json, &pack_dir, &opts.attic_dir, &slug) {
        Ok(a) => a,
        Err(e) => return json!({"ok": false, "error": e}),
    };
    let _ = archived;

    if let Err(e) = std::fs::create_dir_all(opts.out_dir.join(&slug).join("skills")) {
        return json!({"ok": false, "error": format!("create {}: {e}", pack_dir.display())});
    }
    for (src, rel) in &plan {
        let dst = opts.out_dir.join(&slug).join("skills").join(rel);
        if let Some(parent) = dst.parent() {
            if let Err(e) = std::fs::create_dir_all(parent) {
                return json!({"ok": false, "error": format!("create {}: {e}", parent.display())});
            }
        }
        if let Err(e) = std::fs::copy(src, &dst) {
            return json!({"ok": false, "error": format!("copy {} -> {}: {e}", src.display(), dst.display())});
        }
    }
    if let Err(e) = std::fs::write(&pack_json, &pack_text) {
        return json!({"ok": false, "error": format!("write {}: {e}", pack_json.display())});
    }

    json!({
        "ok": true,
        "status": "created",
        "pack_id": slug,
        "profile": profile,
        "profile_dir": profile_dir.to_string_lossy(),
        "pack_path": pack_json.to_string_lossy(),
        "skills_dir": pack_dir.join("skills").to_string_lossy(),
        "pack_name": pack_doc["name"],
        "role": role_title,
        "skills": skills.iter().map(|s| s.skill_id.clone()).collect::<Vec<_>>(),
        "skills_copied": skill_dirs.len(),
        "skill_files_copied": plan.len(),
        "examples_count": pack_doc["examples"].as_array().map(|a| a.len()).unwrap_or(0),
        "eval_cases_count": pack_doc["eval_cases"].as_array().map(|a| a.len()).unwrap_or(0),
        "needs_review": pack_doc["review"]["status"] == json!("needs_review"),
        "archived_to": archived.as_ref().map(|p| p.to_string_lossy().to_string()),
        "writes": writes,
        "dry_run": false,
    })
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn parses_folded_profile_yaml_description() {
        let y = "description: 'Web Builder agent: Build websites, landing pages and storefronts that\n  ship.'\ndescription_auto: false\n";
        assert_eq!(
            parse_profile_yaml_description(y),
            "Web Builder agent: Build websites, landing pages and storefronts that ship."
        );
        assert_eq!(parse_profile_yaml_description("description: plain text\n"), "plain text");
        assert_eq!(parse_profile_yaml_description("other: x\n"), "");
    }

    #[test]
    fn parses_soul_role_heading_and_body() {
        let s = "Default rules\n\n## Lean voice\n\nstuff\n\n## Role — Web Builder (web-builder)\n\nYou are the Web Builder.\n\n### Scope\n- one job\n\n## Tail\n";
        let (title, body) = parse_soul_role(s).unwrap();
        assert_eq!(title, "Web Builder");
        assert!(body.contains("You are the Web Builder."));
        assert!(body.contains("### Scope"));
        assert!(!body.contains("Tail"));
        assert!(parse_soul_role("no role here").is_none());
    }

    #[test]
    fn title_from_slug_and_frontmatter_body() {
        assert_eq!(title_from_slug("web-builder"), "Web Builder");
        assert_eq!(body_after_frontmatter("---\nname: x\n---\n# Body\n"), "\n# Body\n");
        assert_eq!(body_after_frontmatter("no frontmatter"), "no frontmatter");
    }
}
