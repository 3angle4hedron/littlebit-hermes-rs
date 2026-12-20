//! littlebit-core — the Rust port of the abstain-first kernel of A LittleBit Of Hermes.
//!
//! - `ledger`: the competence ledger (`reflex/competence.py`) — SkillRecord, status, tokenize,
//!   trigger/token skill matching, JSON load/save.
//! - `router`: the three-gate reflex router (`reflex/router.py`) — degeneracy check, tool-call
//!   extraction, logprob confidence, dangerous-action patterns, `evaluate_reflex`, `evaluate_chat`.
//! - `packs`: business skill packs (`packs/builder.py` verify_all_packs, `install_business_pack`).
//! - `profile_pack`: a Hermes Powerkit profile's focused skills -> a verified LittleBit pack.
//! - `hotload`: `reflex/hotload.py` — scan SKILL.md skills into the ledger, stage demos, match
//!   past cloud-model turns in state.db.
//! - `dataset`: distillation data (`littlebit3/trainer.py` build_hermes_dataset + scrub,
//!   `littlebit3/hermes_distill.py` export_hermes_calibration_traces) — ChatML JSONL a local
//!   model can be trained on to do what a Hermes agent does.
//!
//! Parity rule: golden/router_vectors.json holds the Python decision for every case; the tests
//! assert field-for-field equality.

pub mod compound;
pub mod dataset;
pub mod hotload;
pub mod ledger;
pub mod model;
pub mod packs;
pub mod profile_pack;
pub mod router;

/// Pure-Rust twin of the Rattle reflex core (`rattle/core/src/main.rt`).
#[path = "../../../rattle/twin/src/policy.rs"]
pub mod policy;

pub use compound::{build_compound, list_compounds, quant_estimate, verify_compounds, CompoundOpts};
pub use hotload::{
    capture_cloud_turn, default_hermes_profile_home, extract_triggers, hotload_status, sync_existing_skills,
    CaptureOpts, HotloadOpts,
};
pub use ledger::{has_phrase, round_to, tokenize, Ledger, SkillRecord};
pub use model::{estimate_tokens, gguf_estimate_mb};
pub use packs::{
    create_custom_pack, install_pack, list_pack_templates, list_packs, verify_all_packs, verify_pack, CreatePackOpts,
};
pub use profile_pack::{from_profile, resolve_profile_home, FromProfileOpts};
pub use router::{
    evaluate_chat, evaluate_reflex, extract_tool_call, is_dangerous, is_degenerate, is_question, local_api_base,
    local_api_port, mean_confidence_from_logprobs, record_mastery_example, Decision, Gates, ReflexOpts, TeachOpts,
};

pub fn now_epoch() -> i64 {
    std::time::SystemTime::now().duration_since(std::time::UNIX_EPOCH).map(|d| d.as_secs() as i64).unwrap_or(0)
}
