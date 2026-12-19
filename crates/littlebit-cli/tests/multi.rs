#![cfg(unix)]
//! Multi-seat runtime CLI tests: plan/port logic, state file, fake runtime command, start/status/
//! stop and refusals. No real llama-server or GGUF is needed: `$LITTLEBIT_BIN` points at a tiny
//! fake executable that ignores the llama-server args and sleeps (`exec sleep 30`), and
//! `--wait-ready 0` skips the `/health` probe. A Drop guard kills any surviving seat so tests
//! never leak processes.

use serde_json::Value as Json;
use std::net::TcpListener;
use std::os::unix::fs::PermissionsExt;
use std::path::{Path, PathBuf};
use std::process::Command;

fn tmp_root(name: &str) -> PathBuf {
    let d = std::env::temp_dir().join(format!(
        "lb-multi-{name}-{}-{}",
        std::process::id(),
        std::time::SystemTime::now().duration_since(std::time::UNIX_EPOCH).unwrap().as_nanos()
    ));
    std::fs::create_dir_all(&d).unwrap();
    d
}

struct Guard {
    state_dir: PathBuf,
    root: PathBuf,
}

impl Drop for Guard {
    fn drop(&mut self) {
        let state = self.state_dir.join("seats.json");
        if let Ok(text) = std::fs::read_to_string(&state) {
            if let Ok(v) = serde_json::from_str::<Json>(&text) {
                if let Some(seats) = v["seats"].as_array() {
                    for s in seats {
                        if let Some(pid) = s["pid"].as_i64() {
                            if Path::new(&format!("/proc/{pid}")).exists() {
                                let _ = Command::new("kill").args(["-9", &pid.to_string()]).status();
                            }
                        }
                    }
                }
            }
        }
        let _ = std::fs::remove_dir_all(&self.root);
    }
}

fn run(args: &[&str], bin: Option<&Path>) -> (i32, Json, String) {
    let mut cmd = Command::new(env!("CARGO_BIN_EXE_littlebit"));
    cmd.args(args);
    if let Some(b) = bin {
        cmd.env("LITTLEBIT_BIN", b);
    }
    let out = cmd.output().unwrap();
    let stdout = String::from_utf8_lossy(&out.stdout).to_string();
    let json = serde_json::from_str(&stdout).unwrap_or(Json::Null);
    (out.status.code().unwrap_or(-1), json, String::from_utf8_lossy(&out.stderr).to_string())
}

fn fake_runtime(root: &Path) -> PathBuf {
    let p = root.join("fake-runtime.sh");
    std::fs::write(&p, "#!/bin/sh\nexec sleep 30\n").unwrap();
    let mut perm = std::fs::metadata(&p).unwrap().permissions();
    perm.set_mode(0o755);
    std::fs::set_permissions(&p, perm).unwrap();
    p
}

fn write_model(root: &Path, name: &str) -> PathBuf {
    let p = root.join("models").join(name);
    std::fs::create_dir_all(p.parent().unwrap()).unwrap();
    std::fs::write(&p, vec![0u8; 2048]).unwrap();
    p
}

#[test]
fn multi_plan_assigns_free_ports_and_derives_errors() {
    let root = tmp_root("plan");
    let state = root.join("state");
    let root_s = root.to_str().unwrap();
    let state_s = state.to_str().unwrap();
    let _g = Guard { state_dir: state.clone(), root: root.clone() };

    // Dry-run plan with nonexistent model files: ports auto-picked from 8081 upward.
    let (code, v, _) = run(
        &[
            "--root",
            root_s,
            "multi",
            "plan",
            "--seat",
            "a=x.gguf",
            "--seat",
            "b=y.gguf",
            "--dry-run",
            "--state-dir",
            state_s,
        ],
        None,
    );
    assert_eq!(code, 0, "{v}");
    assert_eq!(v["ok"], true, "{v}");
    assert_eq!(v["dry_run"], true);
    let seats = v["seats"].as_array().unwrap();
    assert_eq!(seats.len(), 2);
    let p0 = seats[0]["port"].as_u64().unwrap();
    let p1 = seats[1]["port"].as_u64().unwrap();
    assert!(p0 >= 8081 && p1 >= 8081 && p0 != p1, "{seats:?}");
    assert_eq!(seats[0]["url"], format!("http://127.0.0.1:{p0}/v1"));
    assert_eq!(seats[0]["model_exists"], false);
    assert_eq!(seats[1]["model_exists"], false);
    assert!(v["warnings"].as_array().unwrap().iter().any(|w| w.as_str().unwrap().contains("x.gguf")));
    assert!(!state.join("seats.json").exists());

    // Explicit busy port is refused.
    let listener = TcpListener::bind("127.0.0.1:0").unwrap();
    let busy = listener.local_addr().unwrap().port();
    let spec = format!("c=x.gguf:{busy}");
    let (code, v, _) = run(&["--root", root_s, "multi", "plan", "--seat", &spec, "--state-dir", state_s], None);
    assert_eq!(code, 1, "{v}");
    assert_eq!(v["ok"], false);
    assert!(v["error"].as_str().unwrap().contains("already in use"), "{v}");
    drop(listener);

    // Duplicate seat name in one command is refused.
    let (code, v, _) = run(
        &["--root", root_s, "multi", "plan", "--seat", "a=x.gguf", "--seat", "a=y.gguf", "--state-dir", state_s],
        None,
    );
    assert_eq!(code, 1);
    assert!(v["error"].as_str().unwrap().contains("duplicate seat name"), "{v}");

    // Memory budget check is reported and clearly labelled when unavailable; a huge budget
    // exceeds any readable source (or is explicitly unverified when no probe exists).
    let (_, v, _) = run(
        &["--root", root_s, "multi", "plan", "--seat", "a=x.gguf", "--vram-mb", "999999999999", "--state-dir", state_s],
        None,
    );
    let mc = &v["memory_check"];
    assert!(mc["note"].as_str().unwrap().len() > 10, "{v}");
    if mc["check_against"] != "unavailable" {
        assert_eq!(mc["ok"], false, "{mc}");
        assert_eq!(v["feasible"], false, "{v}");
    } else {
        assert!(mc["note"].as_str().unwrap().contains("unavailable"));
    }

    // Plan with no seats is an error.
    let (code, v, _) = run(&["--root", root_s, "multi", "plan", "--state-dir", state_s], None);
    assert_eq!(code, 1);
    assert!(v["error"].as_str().unwrap().contains("at least one"), "{v}");
}

#[test]
fn multi_start_status_stop_with_fake_runtime_and_state() {
    let root = tmp_root("run");
    let state = root.join("state");
    let root_s = root.to_str().unwrap();
    let state_s = state.to_str().unwrap();
    let _g = Guard { state_dir: state.clone(), root: root.clone() };
    let fake = fake_runtime(&root);
    let m1 = write_model(&root, "one.gguf");
    let m2 = write_model(&root, "two.gguf");
    let m1s = m1.to_str().unwrap().to_string();
    let m2s = m2.to_str().unwrap().to_string();
    let s1 = format!("a={m1s}");
    let s2 = format!("b={m2s}");

    // start --dry-run does not spawn or write state, even for missing models.
    let (code, v, _) = run(
        &["--root", root_s, "multi", "start", "--seat", "a=x.gguf", "--dry-run", "--state-dir", state_s],
        Some(&fake),
    );
    assert_eq!(code, 0, "{v}");
    assert_eq!(v["dry_run"], true);
    assert_eq!(v["status"], "would_start");
    assert!(!state.join("seats.json").exists());

    // Real start with the fake runtime binary and no health wait.
    let (code, v, _) = run(
        &[
            "--root",
            root_s,
            "multi",
            "start",
            "--seat",
            &s1,
            "--seat",
            &s2,
            "--wait-ready",
            "0",
            "--state-dir",
            state_s,
        ],
        Some(&fake),
    );
    assert_eq!(code, 0, "{v}");
    assert_eq!(v["ok"], true, "{v}");
    assert_eq!(v["status"], "started");
    let started = v["seats"].as_array().unwrap();
    assert_eq!(started.len(), 2);
    let pid_a = started[0]["pid"].as_i64().unwrap();
    let pid_b = started[1]["pid"].as_i64().unwrap();
    let port_a = started[0]["port"].as_u64().unwrap();
    let port_b = started[1]["port"].as_u64().unwrap();
    assert!(port_a >= 8081 && port_b >= 8081 && port_a != port_b, "{started:?}");
    assert_eq!(started[0]["name"], "a");
    assert_eq!(started[1]["name"], "b");
    assert_eq!(started[0]["url"], format!("http://127.0.0.1:{port_a}/v1"));
    assert!(Path::new(&format!("/proc/{pid_a}")).exists());
    assert!(Path::new(&format!("/proc/{pid_b}")).exists());
    assert!(state.join("seats.json").is_file());
    let st: Json = serde_json::from_str(&std::fs::read_to_string(state.join("seats.json")).unwrap()).unwrap();
    assert_eq!(st["seats"][0]["pid"], pid_a);
    assert!(st["seats"][0]["started_at"].as_i64().unwrap() > 0);
    assert_eq!(st["seats"][0]["model_path"], m1s);

    // Status table and JSON.
    let (_, table, _) = run(&["--root", root_s, "multi", "status", "--state-dir", state_s], None);
    assert!(table.is_null()); // table mode is not JSON
    let (code, v, _) = run(&["--root", root_s, "multi", "status", "--json", "--state-dir", state_s], None);
    assert_eq!(code, 0, "{v}");
    assert_eq!(v["ok"], true);
    assert_eq!(v["count"], 2);
    assert_eq!(v["up_count"], 2);
    for s in v["seats"].as_array().unwrap() {
        assert_eq!(s["up"], true, "{s}");
        assert_eq!(s["status"], "up");
        assert!(s["url"].as_str().unwrap().starts_with("http://127.0.0.1:"));
    }

    // Existing seat name is refused.
    let (code, v, _) = run(
        &["--root", root_s, "multi", "start", "--seat", &s1, "--wait-ready", "0", "--state-dir", state_s],
        Some(&fake),
    );
    assert_eq!(code, 1, "{v}");
    assert!(v["error"].as_str().unwrap().contains("already exists"), "{v}");

    // Busy / already-recorded port is refused for a new seat.
    let s_busy = format!("c={m1s}:{port_a}");
    let (code, v, _) = run(
        &["--root", root_s, "multi", "start", "--seat", &s_busy, "--wait-ready", "0", "--state-dir", state_s],
        Some(&fake),
    );
    assert_eq!(code, 1, "{v}");
    assert!(v["error"].as_str().unwrap().contains("already in use"), "{v}");

    // Stop one seat: a is killed, b remains up.
    let (code, v, _) = run(&["--root", root_s, "multi", "stop", "--name", "a", "--state-dir", state_s], None);
    assert_eq!(code, 0, "{v}");
    assert_eq!(v["ok"], true, "{v}");
    assert_eq!(v["remaining"], 1);
    assert_eq!(v["stopped"][0]["name"], "a");
    assert!(!Path::new(&format!("/proc/{pid_a}")).exists());
    assert!(Path::new(&format!("/proc/{pid_b}")).exists());
    let (_, v, _) = run(&["--root", root_s, "multi", "status", "--json", "--state-dir", state_s], None);
    assert_eq!(v["count"], 1);
    assert_eq!(v["seats"][0]["name"], "b");
    assert_eq!(v["seats"][0]["up"], true);

    // Unknown stop name is a clean error.
    let (code, v, _) = run(&["--root", root_s, "multi", "stop", "--name", "zzz", "--state-dir", state_s], None);
    assert_eq!(code, 1, "{v}");
    assert!(v["error"].as_str().unwrap().contains("not found"), "{v}");

    // Stop all: b is killed and seats.json is removed.
    let (code, v, _) = run(&["--root", root_s, "multi", "stop", "--state-dir", state_s], None);
    assert_eq!(code, 0, "{v}");
    assert_eq!(v["remaining"], 0);
    assert_eq!(v["removed_state"], true);
    assert!(!Path::new(&format!("/proc/{pid_b}")).exists());
    assert!(!state.join("seats.json").exists());
    let (_, v, _) = run(&["--root", root_s, "multi", "status", "--json", "--state-dir", state_s], None);
    assert_eq!(v["count"], 0);
}
