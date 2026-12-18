//! `littlebit` — one binary for the LittleBit-Hermes kernel: reflex gate and teach, ledger,
//! packs (verify/install/list/templates/create/from-profile), hotload (sync/status/capture), distillation
//! datasets, the local runtime (status/start/stop/bench), the hub server, doctor.

use clap::{Args, Parser, Subcommand, ValueEnum};
use littlebit_core::dataset::{self, DatasetOpts};
use littlebit_core::hotload::{self, HotloadOpts};
use littlebit_core::ledger::Ledger;
use littlebit_core::packs::{self, CreatePackOpts};
use littlebit_core::profile_pack::{self, FromProfileOpts};
use littlebit_core::router::{evaluate_reflex, record_mastery_example, ReflexOpts, TeachOpts};
use littlebit_hub::{runtime, Hub};
use serde_json::{json, Value as Json};
use std::path::PathBuf;
use std::sync::Arc;

#[derive(Parser)]
#[command(name = "littlebit", version, about = "A LittleBit Of Hermes — abstain-first local skill runtime (Rust)")]
struct Cli {
    /// Project root (default: $LITTLEBIT_ROOT or the current directory)
    #[arg(long, global = true)]
    root: Option<String>,
    #[command(subcommand)]
    cmd: Cmd,
}

#[derive(Subcommand)]
enum Cmd {
    /// Evaluate a prompt through the three-gate abstain-first reflex router, or teach a skill
    Reflex {
        #[command(subcommand)]
        cmd: ReflexCmd,
    },
    /// Print the competence ledger
    Ledger {
        /// Print the ledger summary as JSON
        #[arg(long)]
        json: bool,
    },
    /// Business skill packs: verify, install, list, templates, create
    Packs {
        #[command(subcommand)]
        cmd: PacksCmd,
    },
    /// Hot-load SKILL.md skills from the skill libraries into the ledger
    Hotload {
        #[command(subcommand)]
        cmd: HotloadCmd,
    },
    /// Distillation data for a local model that does what a Hermes agent does
    Distill {
        #[command(subcommand)]
        cmd: DistillCmd,
    },
    /// Local llama-server runtime: status, start, stop, bench, android-status
    Runtime {
        #[command(subcommand)]
        cmd: RuntimeCmd,
    },
    /// Serve the mission-control HTTP API (hub) on 127.0.0.1
    Serve {
        #[arg(long, default_value_t = 11437)]
        port: u16,
        #[arg(long, default_value = "127.0.0.1")]
        host: String,
    },
    /// Check ledger, packs, runtime and hardware
    Doctor,
}

#[derive(Subcommand)]
enum ReflexCmd {
    /// Run one prompt through the router (dry run: never calls a model)
    Evaluate {
        #[arg(long)]
        prompt: String,
    },
    /// Record a verified primary-model solution into a skill's muscle-memory corpus
    Teach {
        #[arg(long)]
        skill_id: String,
        #[arg(long)]
        prompt: String,
        #[arg(long)]
        response: String,
        #[arg(long, default_value = "")]
        title: String,
        #[arg(long, default_value = "custom")]
        domain: String,
        #[arg(long, value_delimiter = ',')]
        triggers: Vec<String>,
        #[arg(long, value_delimiter = ',')]
        tools: Vec<String>,
    },
}

#[derive(Subcommand)]
enum PacksCmd {
    /// Structural, ABSTAIN-boundary, tool-allowlist and untrained-abstain self-tests
    Verify {
        #[arg(long)]
        packs_dir: Option<String>,
    },
    /// Register a pack's skills in the ledger and stage its examples
    Install { pack_id: String },
    /// List the packs with skill and example counts
    List,
    /// List the pack studio templates
    Templates,
    /// Create a custom pack JSON with an ABSTAIN boundary example and eval cases
    Create(Box<CreatePackArgs>),
    /// Turn a Hermes Powerkit profile's focused skills into a verified LittleBit pack
    FromProfile(Box<FromProfileArgs>),
}

#[derive(Args)]
struct FromProfileArgs {
    /// Profile directory name under the Hermes profiles home (e.g. web-builder)
    profile: String,
    /// Directory holding Hermes profiles (default: $HERMES_HOME/profiles, else ~/.hermes/profiles)
    #[arg(long)]
    profile_home: Option<String>,
    /// Pack slug (default: the profile name)
    #[arg(long)]
    name: Option<String>,
    /// Directory to write the pack into (default: `<root>/packs`)
    #[arg(long)]
    out: Option<String>,
    /// Print what would be written; change nothing
    #[arg(long)]
    dry_run: bool,
    /// Archive an existing pack to `<root>/attic/` and regenerate it
    #[arg(long)]
    force: bool,
}

#[derive(Args)]
struct CreatePackArgs {
    pack_id: String,
    #[arg(long, default_value = "")]
    name: String,
    #[arg(long, default_value = "")]
    domain: String,
    #[arg(long, default_value = "")]
    description: String,
    #[arg(long, default_value = "custom")]
    template: String,
    /// Comma separated trigger phrases (default: pack id words + domain)
    #[arg(long, value_delimiter = ',')]
    trigger: Vec<String>,
    /// Comma separated allowed tools (default: the template's)
    #[arg(long, value_delimiter = ',')]
    tool: Vec<String>,
    /// Read-only skill (the template decides when neither --read-only nor --writable is set)
    #[arg(long)]
    read_only: bool,
    /// Skill may call tools that mutate state
    #[arg(long)]
    writable: bool,
    /// JSON file: array of {"user": "...", "assistant": "..."} (default: template starters)
    #[arg(long)]
    examples_file: Option<String>,
    #[arg(long, default_value = "")]
    abstain_prompt: String,
    #[arg(long, default_value = "")]
    abstain_reason: String,
    #[arg(long, default_value_t = 0.72)]
    confidence_floor: f64,
    /// Write the pack JSON only; do not install it into the ledger
    #[arg(long)]
    no_install: bool,
}

#[derive(Subcommand)]
enum HotloadCmd {
    /// Scan skill dirs, stage demos, match state.db history
    Sync {
        /// Comma separated skill roots (default: ~/.agents/skills + $HERMES_HOME skills)
        #[arg(long, value_delimiter = ',')]
        dir: Vec<String>,
        /// Hermes state.db (default: $HERMES_HOME/state.db)
        #[arg(long)]
        db: Option<String>,
        #[arg(long, default_value_t = 250)]
        max_history_pairs: usize,
    },
    /// Tracked skill files, cloud captures, ready-to-train list and ledger totals
    Status,
    /// Capture one scrubbed cloud-teacher turn into cloud_captures.jsonl
    Capture {
        #[arg(long)]
        prompt: String,
        #[arg(long)]
        response: String,
        #[arg(long, default_value = "")]
        provider: String,
        #[arg(long, default_value = "")]
        model: String,
    },
}

#[derive(Clone, Copy, ValueEnum)]
enum Scope {
    All,
    Parts,
    Focused,
}

#[derive(Subcommand)]
enum DistillCmd {
    /// Build the ChatML JSONL training dataset (state.db + packs + teacher files + curriculum)
    Build {
        #[arg(long)]
        out: String,
        #[arg(long)]
        db: Option<String>,
        #[arg(long, value_enum, default_value = "all")]
        scope: Scope,
        #[arg(long, value_delimiter = ',')]
        packs: Vec<String>,
        #[arg(long, value_delimiter = ',')]
        skills: Vec<String>,
        #[arg(long, value_delimiter = ',')]
        shop: Vec<String>,
        #[arg(long)]
        no_curriculum: bool,
        #[arg(long, default_value_t = 300)]
        max_conversations: usize,
    },
    /// Export scrubbed visible turns from state.db as {"role","text"} JSONL (calibration traces)
    Traces {
        #[arg(long)]
        out: String,
        #[arg(long)]
        db: Option<String>,
        #[arg(long, default_value_t = 256)]
        max_samples: usize,
        #[arg(long, default_value_t = 60)]
        min_chars: usize,
    },
}

#[derive(Subcommand)]
enum RuntimeCmd {
    /// What this installation started, and separately what is listening on the port
    Status {
        #[arg(long)]
        port: Option<u16>,
    },
    /// Start the local llama-server with fit-based flags
    Start {
        model: String,
        #[arg(long)]
        port: Option<u16>,
        #[arg(long, default_value = "127.0.0.1")]
        host: String,
        #[arg(long)]
        alias: Option<String>,
        #[arg(long)]
        ngl: Option<i64>,
        #[arg(long)]
        threads: Option<i64>,
        #[arg(long)]
        ctx: Option<i64>,
        #[arg(long)]
        cache_type: Option<String>,
        #[arg(long)]
        draft_model: Option<String>,
        #[arg(long, default_value_t = 30.0)]
        wait_ready: f64,
        /// Replace a server on the port this installation did not start
        #[arg(long)]
        force: bool,
    },
    /// Stop the recorded server on this port and reap an orphaned llama-server on it
    Stop {
        #[arg(long)]
        port: Option<u16>,
    },
    /// Run the runtime's own bench on a model
    Bench {
        model: String,
        #[arg(long)]
        ngl: Option<i64>,
        #[arg(long)]
        threads: Option<i64>,
    },
    /// S25 Ultra profile and the binaries staged for Android
    AndroidStatus,
}

#[derive(Args)]
struct NoArgs;

fn home_dir() -> PathBuf {
    std::env::var("HOME").map(PathBuf::from).unwrap_or_else(|_| PathBuf::from("."))
}

/// `$HERMES_HOME`, else the single profile under `~/.hermes/profiles`, else `~/.hermes`.
fn hermes_home() -> PathBuf {
    if let Ok(h) = std::env::var("HERMES_HOME") {
        if !h.trim().is_empty() {
            return PathBuf::from(h);
        }
    }
    hotload::default_hermes_profile_home(&home_dir())
}

fn resolve_root(cli: &Cli) -> PathBuf {
    if let Some(r) = &cli.root {
        return PathBuf::from(r);
    }
    if let Ok(r) = std::env::var("LITTLEBIT_ROOT") {
        if !r.trim().is_empty() {
            return PathBuf::from(r);
        }
    }
    std::env::current_dir().unwrap_or_else(|_| PathBuf::from("."))
}

fn print(v: &Json) {
    println!("{}", serde_json::to_string_pretty(v).unwrap_or_default());
}

fn main() {
    let cli = Cli::parse();
    let root = resolve_root(&cli);
    let ledger_path = root.join("reflex/competence_ledger.json");
    let code = match cli.cmd {
        Cmd::Reflex { cmd } => match cmd {
            ReflexCmd::Evaluate { prompt } => {
                let led = Ledger::load(&ledger_path);
                let dec = evaluate_reflex(&prompt, &led, &ReflexOpts { dry_run: true, mock_completion: None });
                print(&dec.to_json());
                0
            }
            ReflexCmd::Teach { skill_id, prompt, response, title, domain, triggers, tools } => {
                let mut led = Ledger::load(&ledger_path);
                let rep = record_mastery_example(
                    &mut led,
                    &TeachOpts {
                        skill_id,
                        prompt,
                        verified_response: response,
                        datasets_dir: root.join("littlebit3/datasets"),
                        title,
                        domain,
                        triggers,
                        allowed_tools: tools,
                    },
                );
                if let Err(e) = led.save(&ledger_path) {
                    eprintln!("ledger save failed: {e}");
                    1
                } else {
                    print(&rep);
                    0
                }
            }
        },
        Cmd::Ledger { json } => {
            let led = Ledger::load(&ledger_path);
            if json {
                print(&led.summary(&ledger_path.to_string_lossy()));
            } else {
                if led.skills.is_empty() {
                    println!("no skills in {}", ledger_path.display());
                }
                for r in &led.skills {
                    println!(
                        "{:<34} {:<9} examples {}/{}  eval {:.2}  tools {}  {}",
                        r.skill_id,
                        r.status(),
                        r.examples_collected,
                        r.min_examples_required,
                        r.eval_pass_rate,
                        r.allowed_tools.len(),
                        r.title
                    );
                }
            }
            0
        }
        Cmd::Packs { cmd } => match cmd {
            PacksCmd::Verify { packs_dir } => {
                let dir = packs_dir.map(PathBuf::from).unwrap_or_else(|| root.join("packs"));
                let tmp = std::env::temp_dir().join(format!("littlebit-verify-{}", std::process::id()));
                let rep = packs::verify_all_packs(&dir, &tmp);
                let _ = std::fs::remove_dir_all(&tmp);
                print(&rep);
                if rep["ok"] == json!(true) {
                    0
                } else {
                    1
                }
            }
            PacksCmd::Install { pack_id } => {
                let mut led = Ledger::load(&ledger_path);
                match packs::install_pack(&pack_id, &mut led, &root.join("packs"), &root.join("littlebit3/datasets")) {
                    Ok(rep) => {
                        if let Err(e) = led.save(&ledger_path) {
                            eprintln!("ledger save failed: {e}");
                            return_code(1);
                        }
                        print(&rep);
                        0
                    }
                    Err(e) => {
                        eprintln!("{e}");
                        1
                    }
                }
            }
            PacksCmd::List => {
                print(&json!({"packs": packs::list_packs(&root.join("packs"))}));
                0
            }
            PacksCmd::Templates => {
                print(&json!({"templates": packs::list_pack_templates()}));
                0
            }
            PacksCmd::Create(args) => {
                let CreatePackArgs {
                    pack_id,
                    name,
                    domain,
                    description,
                    template,
                    trigger,
                    tool,
                    read_only,
                    writable,
                    examples_file,
                    abstain_prompt,
                    abstain_reason,
                    confidence_floor,
                    no_install,
                } = *args;
                let examples: Vec<(String, String)> = match &examples_file {
                    None => Vec::new(),
                    Some(f) => match std::fs::read_to_string(f)
                        .map_err(|e| e.to_string())
                        .and_then(|t| serde_json::from_str::<Json>(&t).map_err(|e| e.to_string()))
                    {
                        Ok(Json::Array(a)) => a
                            .iter()
                            .map(|e| {
                                (
                                    e["user"].as_str().unwrap_or("").to_string(),
                                    e["assistant"].as_str().unwrap_or("").to_string(),
                                )
                            })
                            .collect(),
                        Ok(_) => {
                            eprintln!("{f}: expected a JSON array of {{\"user\",\"assistant\"}}");
                            return_code(1);
                            Vec::new()
                        }
                        Err(e) => {
                            eprintln!("{f}: {e}");
                            return_code(1);
                            Vec::new()
                        }
                    },
                };
                let tpl_ro = packs::template_by_id(&template).read_only;
                let ro = if writable {
                    false
                } else if read_only {
                    true
                } else {
                    tpl_ro
                };
                let mut led = Ledger::load(&ledger_path);
                let rep = packs::create_custom_pack(
                    &CreatePackOpts {
                        pack_id,
                        name,
                        domain,
                        description,
                        triggers: trigger,
                        examples,
                        allowed_tools: if tool.is_empty() { None } else { Some(tool) },
                        read_only: ro,
                        template,
                        abstain_example_prompt: abstain_prompt,
                        abstain_example_reason: abstain_reason,
                        confidence_floor,
                        eval_cases: None,
                        packs_dir: root.join("packs"),
                        datasets_dir: root.join("littlebit3/datasets"),
                        install_now: !no_install,
                    },
                    &mut led,
                );
                if rep["ok"] == json!(true) && !no_install {
                    if let Err(e) = led.save(&ledger_path) {
                        eprintln!("ledger save failed: {e}");
                        return_code(1);
                    }
                }
                print(&rep);
                if rep["ok"] == json!(true) {
                    0
                } else {
                    1
                }
            }
            PacksCmd::FromProfile(args) => {
                let a = *args;
                let profile_home = match a.profile_home {
                    Some(d) => PathBuf::from(d),
                    None => profile_pack::resolve_profile_home(&home_dir()),
                };
                let out_dir = a.out.map(PathBuf::from).unwrap_or_else(|| root.join("packs"));
                let rep = profile_pack::from_profile(&FromProfileOpts {
                    profile: a.profile,
                    profile_home,
                    name: a.name,
                    out_dir,
                    attic_dir: root.join("attic"),
                    dry_run: a.dry_run,
                    force: a.force,
                });
                print(&rep);
                if rep["ok"] == json!(true) {
                    0
                } else {
                    1
                }
            }
        },
        Cmd::Hotload { cmd } => match cmd {
            HotloadCmd::Sync { dir, db, max_history_pairs } => {
                let mut led = Ledger::load(&ledger_path);
                let dirs: Vec<PathBuf> =
                    if dir.is_empty() { default_skill_dirs() } else { dir.iter().map(PathBuf::from).collect() };
                let db_path = db.map(PathBuf::from).unwrap_or_else(|| hermes_home().join("state.db"));
                let opts = HotloadOpts {
                    dirs,
                    state_path: root.join("reflex/hotload_state.json"),
                    datasets_dir: root.join("littlebit3/datasets"),
                    db_path: if db_path.is_file() { Some(db_path) } else { None },
                    max_history_pairs,
                };
                let rep = hotload::sync_existing_skills(&mut led, &opts);
                if let Err(e) = led.save(&ledger_path) {
                    eprintln!("ledger save failed: {e}");
                    return_code(1);
                }
                print(&rep);
                0
            }
            HotloadCmd::Status => {
                let led = Ledger::load(&ledger_path);
                print(&hotload::hotload_status(
                    &root.join("reflex/hotload_state.json"),
                    &led,
                    &root.join("littlebit3/datasets"),
                ));
                0
            }
            HotloadCmd::Capture { prompt, response, provider, model } => {
                let mut led = Ledger::load(&ledger_path);
                let rep = hotload::capture_cloud_turn(
                    &root.join("reflex/hotload_state.json"),
                    &root.join("littlebit3/datasets"),
                    &mut led,
                    &hotload::CaptureOpts {
                        prompt: &prompt,
                        response: &response,
                        provider: &provider,
                        model: &model,
                        tool_calls: None,
                    },
                );
                if let Err(e) = led.save(&ledger_path) {
                    eprintln!("ledger save failed: {e}");
                    return_code(1);
                }
                print(&rep);
                0
            }
        },
        Cmd::Distill { cmd } => match cmd {
            DistillCmd::Build { out, db, scope, packs: p, skills, shop, no_curriculum, max_conversations } => {
                let db_path = db.map(PathBuf::from).unwrap_or_else(|| hermes_home().join("state.db"));
                let scope_s = match scope {
                    Scope::All => "all",
                    Scope::Parts => "parts",
                    Scope::Focused => "focused",
                };
                let opts = DatasetOpts {
                    datasets_dir: root.join("littlebit3/datasets"),
                    max_conversations,
                    include_curriculum: !no_curriculum,
                    scope: scope_s.to_string(),
                    selected_packs: p,
                    selected_skills: skills,
                    selected_skill_shop: shop,
                    ..Default::default()
                };
                let rep = dataset::build_hermes_dataset(&PathBuf::from(&out), &db_path, &opts);
                print(&rep);
                if rep["ok"] == json!(true) {
                    0
                } else {
                    1
                }
            }
            DistillCmd::Traces { out, db, max_samples, min_chars } => {
                let db_path = db.map(PathBuf::from).unwrap_or_else(|| hermes_home().join("state.db"));
                let rep =
                    dataset::export_hermes_calibration_traces(&PathBuf::from(&out), &db_path, max_samples, min_chars);
                print(&rep);
                if rep["ok"] == json!(true) {
                    0
                } else {
                    1
                }
            }
        },
        Cmd::Runtime { cmd } => match cmd {
            RuntimeCmd::Status { port } => {
                print(&runtime::get_server_status(&root, port));
                0
            }
            RuntimeCmd::Start {
                model,
                port,
                host,
                alias,
                ngl,
                threads,
                ctx,
                cache_type,
                draft_model,
                wait_ready,
                force,
            } => {
                let rep = runtime::start_server(
                    &root,
                    &runtime::StartOpts {
                        model,
                        port,
                        host,
                        alias,
                        ngl,
                        threads,
                        ctx,
                        cache_type,
                        draft_model,
                        wait_ready_s: wait_ready,
                        force,
                    },
                );
                print(&rep);
                if rep["ok"] == json!(true) {
                    0
                } else {
                    1
                }
            }
            RuntimeCmd::Stop { port } => {
                print(&runtime::stop_server(&root, port));
                0
            }
            RuntimeCmd::Bench { model, ngl, threads } => {
                let rep = runtime::benchmark_model(&root, &model, ngl, threads);
                print(&rep);
                if rep["ok"] == json!(true) {
                    0
                } else {
                    1
                }
            }
            RuntimeCmd::AndroidStatus => {
                print(&runtime::android_status(&root));
                0
            }
        },
        Cmd::Serve { port, host } => {
            let hub = Arc::new(Hub::new(&root, runtime::default_port()));
            println!("[hub] LittleBit Hub on http://{host}:{port}/ (root {})", root.display());
            use std::io::Write;
            let _ = std::io::stdout().flush();
            if let Err(e) = littlebit_hub::serve(hub, &host, port) {
                eprintln!("hub server error: {e}");
                return_code(1);
            }
            0
        }
        Cmd::Doctor => {
            let led = Ledger::load(&ledger_path);
            let packs_dir = root.join("packs");
            let tmp = std::env::temp_dir().join(format!("littlebit-verify-{}", std::process::id()));
            let pv = packs::verify_all_packs(&packs_dir, &tmp);
            let _ = std::fs::remove_dir_all(&tmp);
            let status = runtime::get_server_status(&root, None);
            let report = json!({
                "root": root.to_string_lossy(),
                "ledger": {"path": ledger_path.to_string_lossy(), "skills": led.skills.len()},
                "packs": {"dir": packs_dir.to_string_lossy(), "count": pv["pack_count"], "ok": pv["ok"]},
                "runtime": {"binary": runtime::server_binary(&root).to_string_lossy(), "binary_present": runtime::server_binary(&root).is_file(), "status": status["linux"]},
                "hardware": runtime::hardware(),
                "hermes_home": hermes_home().to_string_lossy(),
            });
            print(&report);
            0
        }
    };
    std::process::exit(code);
}

fn return_code(c: i32) {
    std::process::exit(c);
}

fn default_skill_dirs() -> Vec<PathBuf> {
    let mut dirs = vec![home_dir().join(".agents/skills")];
    let hh = hermes_home();
    dirs.push(hh.join("skills"));
    if let Ok(rd) = std::fs::read_dir(hh.join("profiles")) {
        let mut v: Vec<PathBuf> = rd
            .flatten()
            .filter(|e| e.file_type().map(|t| t.is_dir()).unwrap_or(false))
            .map(|e| e.path().join("skills"))
            .collect();
        v.sort();
        dirs.extend(v);
    }
    dirs.retain(|d| d.is_dir());
    dirs
}

#[allow(dead_code)]
fn _unused(_: NoArgs) {}
