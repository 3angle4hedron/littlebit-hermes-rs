//! Mission-control HTTP server: `hub/web_server.py` reduced to the core routes, on tiny_http.
//! GET `/` page, `/api/health`, `/api/status`, `/api/hardware`, `/api/reflex/ledger`,
//! `/api/reflex/packs`, `/api/reflex/hotload_status`; POST `/api/reflex/evaluate`,
//! `/api/reflex/hotload_sync`, `/api/reflex/install_pack`, `/api/packs/verify`,
//! `/api/serve`, `/api/stop`, `/api/chat_proxy`.

use crate::runtime;
use littlebit_core::hotload::{self, HotloadOpts};
use littlebit_core::ledger::Ledger;
use littlebit_core::packs;
use littlebit_core::router::{evaluate_reflex, Decision, ReflexOpts};
use serde_json::{json, Value as Json};
use std::io::Read;
use std::path::{Path, PathBuf};
use std::sync::Arc;
use std::sync::Mutex;
use tiny_http::{Header, Method, Request, Response, Server};

pub struct Hub {
    pub root: PathBuf,
    pub ledger: Mutex<Ledger>,
    pub ledger_path: PathBuf,
    pub packs_dir: PathBuf,
    pub datasets_dir: PathBuf,
    pub hotload_state: PathBuf,
    pub skill_dirs: Vec<PathBuf>,
    pub port: u16,
}

impl Hub {
    pub fn new(root: &Path, port: u16) -> Hub {
        let ledger_path = root.join("reflex/competence_ledger.json");
        let ledger = Ledger::load(&ledger_path);
        let mut skill_dirs = vec![home_dir().join(".agents/skills")];
        let hh = hermes_home();
        skill_dirs.push(hh.join("skills"));
        if let Ok(prof) = std::fs::read_dir(hh.join("profiles")) {
            let mut v: Vec<PathBuf> = prof
                .flatten()
                .filter(|e| e.file_type().map(|t| t.is_dir()).unwrap_or(false))
                .map(|e| e.path().join("skills"))
                .collect();
            v.sort();
            skill_dirs.extend(v);
        }
        Hub {
            root: root.to_path_buf(),
            ledger: Mutex::new(ledger),
            ledger_path,
            packs_dir: root.join("packs"),
            datasets_dir: root.join("littlebit3/datasets"),
            hotload_state: root.join("reflex/hotload_state.json"),
            skill_dirs,
            port,
        }
    }
}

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
    littlebit_core::hotload::default_hermes_profile_home(&home_dir())
}

fn hdr(k: &str, v: &str) -> Header {
    Header::from_bytes(k.as_bytes(), v.as_bytes()).expect("static header")
}

fn send_json(req: Request, code: u16, body: Json) {
    let raw = serde_json::to_vec(&body).unwrap_or_default();
    let resp = Response::from_data(raw)
        .with_status_code(code)
        .with_header(hdr("Content-Type", "application/json"))
        .with_header(hdr("Cache-Control", "no-store"));
    let _ = req.respond(resp);
}

fn send_text(req: Request, code: u16, body: &str, ctype: &str) {
    let resp =
        Response::from_data(body.as_bytes().to_vec()).with_status_code(code).with_header(hdr("Content-Type", ctype));
    let _ = req.respond(resp);
}

fn read_json(req: &mut Request) -> Json {
    let mut buf = Vec::new();
    let _ = req.as_reader().take(4 * 1024 * 1024).read_to_end(&mut buf);
    serde_json::from_slice::<Json>(&buf).unwrap_or_else(|_| json!({}))
}

const PAGE: &str = r#"<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>LittleBit Hub</title>
<style>
:root{color-scheme:dark} body{margin:0;font:13px/1.5 ui-monospace,Menlo,Consolas,monospace;background:#101010;color:#ddd}
header{padding:12px 18px;border-bottom:1px solid #232323;display:flex;gap:14px;align-items:baseline}
h1{font-size:16px;margin:0} h2{font-size:11px;letter-spacing:.08em;text-transform:uppercase;color:#888;margin:16px 0 8px}
main{display:grid;grid-template-columns:1fr 1fr;gap:0} section{padding:12px 16px;border-right:1px solid #232323;min-height:70vh}
.dim{color:#7a7a7a} .green{color:#4ad17c} .red{color:#e06060}
input,textarea,button{font:inherit;background:#191919;color:#e8e8e8;border:1px solid #333;border-radius:5px;padding:5px 7px}
textarea{width:100%} button{cursor:pointer} .row{display:flex;gap:6px} .row input{flex:1}
pre{white-space:pre-wrap;word-break:break-word;margin:0;font-size:12px;color:#9a9a9a}
.card{border:1px solid #292929;border-radius:6px;padding:8px 10px;margin-bottom:8px;background:#161616}
</style></head><body>
<header><h1>LittleBit Hub</h1><span id="h" class="dim">…</span><span style="margin-left:auto" class="dim">Mission Control</span></header>
<main>
<section>
  <h2>Server</h2><div id="status" class="card"><pre>loading…</pre></div>
  <div class="row"><input id="model" placeholder="models/your-model.gguf or a name in models/"><button onclick="serveModel()">Serve</button><button onclick="stopSrv()">Stop</button></div>
  <h2>Chat (proxied to llama-server)</h2>
  <textarea id="chatprompt" rows="3" placeholder="ask the local model"></textarea>
  <button onclick="chat()">Send</button><div id="chatout" class="card"><pre>—</pre></div>
  <h2>Hardware</h2><div id="hw" class="card"><pre>…</pre></div>
</section>
<section>
  <h2>Reflex — abstain-first gate</h2>
  <textarea id="prompt" rows="2" placeholder="prompt to evaluate against the competence ledger"></textarea>
  <button onclick="evaluate()">Evaluate</button><div id="decision" class="card"><pre>—</pre></div>
  <h2>Competence ledger</h2><button onclick="loadLedger()">Reload</button> <button onclick="hotload()">Hotload sync</button> <button onclick="verifyPacks()">Verify packs</button>
  <div id="ledger" class="card"><pre>…</pre></div>
  <div id="packs" class="card"><pre>…</pre></div>
</section>
</main>
<script>
const $=id=>document.getElementById(id);
const esc=s=>String(s??'').replace(/[&<>"]/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[c]));
async function api(path,body){
  const r=await fetch(path,{method:body?'POST':'GET',headers:{'Content-Type':'application/json'},body:body?JSON.stringify(body):undefined});
  let j=null; try{ j=await r.json(); }catch(e){}
  return {status:r.status,body:j};
}
async function refresh(){
  const s=await api('/api/status'); if(s.body){ const l=s.body.linux||{};
    $('h').textContent=l.running?('running · '+l.port):(l.foreign?'foreign server on port '+l.port:'stopped');
    $('h').className=l.running?'green':(l.foreign?'red':'dim');
    $('status').innerHTML='<pre>'+esc(JSON.stringify(s.body,null,1))+'</pre>';
  }
  const h=await api('/api/hardware'); if(h.body) $('hw').innerHTML='<pre>'+esc(JSON.stringify(h.body))+'</pre>';
}
async function evaluate(){ const p=($('prompt').value||'').trim(); if(!p) return;
  const r=await api('/api/reflex/evaluate',{prompt:p}); $('decision').innerHTML='<pre>'+esc(JSON.stringify(r.body,null,1))+'</pre>'; }
async function loadLedger(){ const r=await api('/api/reflex/ledger');
  const sk=(r.body&&r.body.skills)||{}; const rows=Object.keys(sk).map(k=>{const x=sk[k];return `${k}  [${x.status}]  ex=${x.examples_collected}/${x.min_examples_required}  eval=${x.eval_pass_rate}`});
  const pk=await api('/api/reflex/packs'); const pl=(pk.body&&pk.body.packs)||[];
  $('ledger').innerHTML='<pre>'+esc(rows.slice(0,60).join('\n')||'no skills in the ledger yet')+'</pre>';
  $('packs').innerHTML='<pre>'+esc(pl.map(p=>`${p.pack_id}: ${p.skill_count} skills, ${p.example_count} examples`).join('\n')||'no packs')+'</pre>'; }
async function hotload(){ const r=await api('/api/reflex/hotload_sync',{}); $('decision').innerHTML='<pre>'+esc(JSON.stringify(r.body,null,1))+'</pre>'; loadLedger(); }
async function verifyPacks(){ const r=await api('/api/packs/verify',{}); $('packs').innerHTML='<pre>'+esc(JSON.stringify(r.body,null,1))+'</pre>'; }
async function serveModel(){ const m=($('model').value||'').trim(); if(!m) return; const r=await api('/api/serve',{model:m}); $('status').innerHTML='<pre>'+esc(JSON.stringify(r.body,null,1))+'</pre>'; refresh(); }
async function stopSrv(){ const r=await api('/api/stop',{}); $('status').innerHTML='<pre>'+esc(JSON.stringify(r.body,null,1))+'</pre>'; refresh(); }
async function chat(){ const p=($('chatprompt').value||'').trim(); if(!p) return; $('chatout').innerHTML='<pre>thinking…</pre>';
  const r=await api('/api/chat_proxy',{prompt:p}); $('chatout').innerHTML='<pre>'+esc(JSON.stringify(r.body,null,1))+'</pre>'; }
refresh(); loadLedger(); setInterval(refresh,5000);
</script></body></html>"#;

pub fn serve(hub: Arc<Hub>, host: &str, port: u16) -> std::io::Result<()> {
    let server = Server::http(format!("{host}:{port}")).map_err(|e| std::io::Error::other(e.to_string()))?;
    for req in server.incoming_requests() {
        let h = hub.clone();
        std::thread::spawn(move || handle(h, req));
    }
    Ok(())
}

fn handle(hub: Arc<Hub>, mut req: Request) {
    let url = req.url().to_string();
    let path = url.split('?').next().unwrap_or("").to_string();
    match req.method().clone() {
        Method::Get => handle_get(hub, req, &path),
        Method::Post => {
            let body = read_json(&mut req);
            handle_post(hub, req, &path, body);
        }
        _ => {
            let _ = req.respond(Response::from_data(Vec::new()).with_status_code(405));
        }
    }
}

fn handle_get(hub: Arc<Hub>, req: Request, path: &str) {
    match path {
        "/" | "/index.html" => send_text(req, 200, PAGE, "text/html; charset=utf-8"),
        "/api/health" => {
            send_json(req, 200, json!({"ok": true, "service": "littlebit-hub", "version": env!("CARGO_PKG_VERSION")}))
        }
        "/api/status" => send_json(req, 200, runtime::get_server_status(&hub.root, Some(hub.port))),
        "/api/hardware" => send_json(req, 200, runtime::hardware()),
        "/api/reflex/ledger" => send_json(req, 200, hub.ledger.lock().unwrap().to_json()),
        "/api/reflex/packs" => send_json(req, 200, json!({"packs": packs::list_packs(&hub.packs_dir)})),
        "/api/reflex/hotload_status" => {
            let led = hub.ledger.lock().unwrap();
            send_json(req, 200, hotload::hotload_status(&hub.hotload_state, &led, &hub.datasets_dir))
        }
        _ => send_json(req, 404, json!({"error": "no such path"})),
    }
}

fn handle_post(hub: Arc<Hub>, req: Request, path: &str, body: Json) {
    match path {
        "/api/reflex/evaluate" => {
            let prompt = body["prompt"].as_str().unwrap_or("");
            if prompt.trim().is_empty() {
                return send_json(req, 400, json!({"error": "prompt required"}));
            }
            let led = hub.ledger.lock().unwrap();
            let dec: Decision = evaluate_reflex(prompt, &led, &ReflexOpts { dry_run: true, mock_completion: None });
            send_json(req, 200, dec.to_json());
        }
        "/api/reflex/hotload_sync" => {
            let opts = HotloadOpts {
                dirs: hub.skill_dirs.clone(),
                state_path: hub.hotload_state.clone(),
                datasets_dir: hub.datasets_dir.clone(),
                db_path: {
                    let p = hermes_home().join("state.db");
                    if p.is_file() {
                        Some(p)
                    } else {
                        None
                    }
                },
                max_history_pairs: 250,
            };
            let mut led = hub.ledger.lock().unwrap();
            let rep = hotload::sync_existing_skills(&mut led, &opts);
            let _ = led.save(&hub.ledger_path);
            send_json(req, 200, rep);
        }
        "/api/reflex/install_pack" => {
            let pid = body["pack_id"].as_str().unwrap_or("");
            let mut led = hub.ledger.lock().unwrap();
            match packs::install_pack(pid, &mut led, &hub.packs_dir, &hub.datasets_dir) {
                Ok(rep) => {
                    let _ = led.save(&hub.ledger_path);
                    send_json(req, 200, rep);
                }
                Err(e) => send_json(req, 400, json!({"error": e})),
            }
        }
        "/api/packs/verify" => {
            let tmp = std::env::temp_dir().join(format!("littlebit-verify-{}", std::process::id()));
            let rep = packs::verify_all_packs(&hub.packs_dir, &tmp);
            let _ = std::fs::remove_dir_all(&tmp);
            send_json(req, 200, rep);
        }
        "/api/serve" => {
            let opts = runtime::StartOpts {
                model: body["model"].as_str().unwrap_or("").to_string(),
                port: body["port"].as_u64().map(|p| p as u16),
                host: body["host"].as_str().unwrap_or("127.0.0.1").to_string(),
                alias: body["alias"].as_str().map(|s| s.to_string()),
                ngl: body["ngl"].as_i64(),
                threads: body["threads"].as_i64(),
                ctx: body["ctx"].as_i64(),
                ..Default::default()
            };
            send_json(req, 200, runtime::start_server(&hub.root, &opts));
        }
        "/api/stop" => send_json(req, 200, runtime::stop_server(&hub.root, body["port"].as_u64().map(|p| p as u16))),
        "/api/chat_proxy" => {
            let prompt = body["prompt"].as_str().unwrap_or("");
            if prompt.trim().is_empty() {
                return send_json(req, 400, json!({"error": "prompt required"}));
            }
            let port = hub.port;
            send_json(req, 200, runtime::chat_completion(port, prompt, 512));
        }
        _ => send_json(req, 404, json!({"error": "no such path"})),
    }
}
