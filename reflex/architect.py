#!/usr/bin/env python3
"""Model Architect — End-to-End 'Ask What You Want -> Pick -> Train -> Test -> Serve' Pipeline.

Given a plain-English goal (e.g. 'Build a fast local client website builder' or 'Private CRM +
support triage model'), the Architect:
  1. Probes real hardware (Linux RTX 3060 Ti 8GB VRAM / 32GB RAM or Galaxy S25 Ultra 12GB) and
     selects the best base model + training recipe (LoRA Q4_K_M or LittleBit-3.5 Dense-Skeleton).
  2. Matches turnkey Business Skill Packs + searches the live Hermes Skill Shop + lists available
     local Hermes skills and MCP servers.
  3. Explicitly asks/honors the user's Hermes Knowledge Scope:
       - 'focused' : ONLY this goal's packs, Skill Shop skills, and minimal chat/abstain anchor
       - 'parts'   : Selected local Hermes skills/packs + topic-filtered Hermes history
       - 'all'     : Full personal Hermes clone (all scrubbed visible sessions + all skills + packs)
  4. Builds the scoped dataset -> trains on RTX 3060 Ti -> exports GGUF -> swaps :11435 ->
     runs the REAL Automated Eval & Red-Team ABSTAIN Gate -> graduates passing skills ->
     leaves the tested model live and ready to use!
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

PROJECT_ROOT = Path(__file__).resolve().parents[1]
for _p in (str(PROJECT_ROOT), str(PROJECT_ROOT / "hub"), str(PROJECT_ROOT / "littlebit3")):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from reflex.competence import CompetenceLedger, DATASETS_DIR, PACKS_DIR, install_business_pack, list_business_packs
from reflex.evaluator import evaluate_multiple_skills
from reflex.lsp_bridge import detect_lsp_servers
from reflex.mcp_bridge import discover_hermes_mcp_servers, introspect_mcp_to_pack
from reflex.router import local_api_port
from reflex.skill_shop import inspect_and_stage_skill, search_skill_shop

ARCHITECT_JOBS_DIR = PROJECT_ROOT / "littlebit3" / "jobs" / "architect"

MODEL_CATALOG_TIERS: dict[str, dict[str, Any]] = {
    "edge_fast": {
        "model_id": "Qwen/Qwen3-0.6B",
        "mode": "lora_sft",
        "skeleton_hybrid": False,
        "steps": 65,
        "lr": 1.8e-4,
        "max_seq_len": 256,
        "est_gguf_mb": 395,
        "est_train_s": 55,
        "why": "Ultra-fast ~395 MB Q4_K_M model; fits 100% in RTX VRAM and runs ~60+ tok/s on Galaxy S25 Ultra. Ideal for voice controllers, Mimic phone actions, and instant reflexes.",
    },
    "specialist_balanced": {
        "model_id": "Qwen/Qwen3-1.7B",
        "mode": "lora_sft",
        "skeleton_hybrid": False,
        "steps": 80,
        "lr": 1.4e-4,
        "max_seq_len": 320,
        "est_gguf_mb": 1100,
        "est_train_s": 130,
        "why": "Sweet-spot 1.7B specialist (~1.1 GB Q4_K_M); razor-sharp JSON extraction, support triage, CRM, and structured tool calling while still fitting comfortably on both RTX 3060 Ti and S25 Ultra.",
    },
    "agency_pro": {
        "model_id": "Qwen/Qwen3-4B",
        "mode": "lora_sft",
        "skeleton_hybrid": False,
        "steps": 90,
        "lr": 1.0e-4,
        "max_seq_len": 384,
        "est_gguf_mb": 2500,
        "est_train_s": 240,
        "why": "High-IQ 4B local builder (~2.5 GB Q4_K_M); best choice for multi-section client websites, code editing, and full-Hermes personal clones on 8 GB VRAM.",
    },
    "littlebit_sub1bit": {
        "model_id": "Qwen/Qwen3-0.6B",
        "mode": "littlebit3_qat",
        "skeleton_hybrid": True,
        "steps": 140,
        "lr": 3.0e-4,
        "max_seq_len": 256,
        "est_gguf_mb": 260,
        "est_train_s": 120,
        "why": "Novel LittleBit-3.5 Dense-Skeleton Hybrid (DAW-ITQ sub-1-bit FFNs + Q4_K attention skeleton) for ultra-compact experimental compression.",
    },
}


def _slugify(text: str, max_len: int = 32) -> str:
    s = re.sub(r"[^a-z0-9]+", "-", (text or "custom-model").lower()).strip("-")
    return (s[:max_len].strip("-")) or "custom-model"


def _is_hf_model_cached(model_id: str) -> bool:
    cache_name = "models--" + model_id.replace("/", "--")
    return (Path.home() / ".cache" / "huggingface" / "hub" / cache_name).is_dir()


def _pick_recipe_for_goal(goal: str, target_device: str, quality_tier: str, prefer_cached: bool = False) -> dict[str, Any]:
    g = (goal or "").lower()
    if quality_tier in MODEL_CATALOG_TIERS:
        tier_key = quality_tier
    elif any(k in g for k in ("littlebit", "sub-1-bit", "sub 1 bit", "1-bit", "qat")):
        tier_key = "littlebit_sub1bit"
    elif target_device == "s25_ultra" or any(k in g for k in ("phone", "s25", "voice", "mimic", "ultra-fast", "tiny", "fast")):
        tier_key = "edge_fast"
    elif any(k in g for k in ("website", "code", "coding", "full-stack", "agency", "clone", "all of my hermes")):
        tier_key = "agency_pro" if not prefer_cached else "edge_fast"
    else:
        tier_key = "specialist_balanced" if not prefer_cached else "edge_fast"

    # If caller asks for fastest zero-download turn-around and larger model isn't cached yet, note it clearly
    recipe = dict(MODEL_CATALOG_TIERS[tier_key])
    recipe["tier"] = tier_key
    recipe["cached_locally"] = _is_hf_model_cached(recipe["model_id"])
    if prefer_cached and not recipe["cached_locally"] and _is_hf_model_cached("Qwen/Qwen3-0.6B"):
        recipe = dict(MODEL_CATALOG_TIERS["edge_fast"])
        recipe["tier"] = "edge_fast"
        recipe["cached_locally"] = True
        recipe["why"] += " (Selected cached Qwen3-0.6B for immediate zero-download GPU training.)"
    return recipe


def _match_packs_for_goal(goal: str) -> list[dict[str, Any]]:
    g = (goal or "").lower()
    g_toks = set(re.findall(r"[a-z0-9]+", g))
    packs = list_business_packs()
    scored = []
    for p in packs:
        hay = f"{p['pack_id']} {p['name']} {p['domain']} {p['description']}".lower()
        score = 0
        if p["pack_id"].replace("-", " ") in g:
            score += 5
        for tok in g_toks:
            if len(tok) >= 3 and tok in hay:
                score += 2
        # Extra domain synonyms
        if p["pack_id"] == "website-builder" and any(k in g for k in ("site", "web", "html", "landing", "agency")):
            score += 4
        if p["pack_id"] == "support-triage" and any(k in g for k in ("support", "ticket", "helpdesk", "sla", "customer")):
            score += 4
        if p["pack_id"] == "devops-ops" and any(k in g for k in ("devops", "log", "server", "docker", "nginx", "oom", "linux")):
            score += 4
        if p["pack_id"] == "sales-crm" and any(k in g for k in ("sales", "crm", "lead", "deal", "meeting", "call notes")):
            score += 4
        if p["pack_id"] == "hermes-coder" and any(k in g for k in ("code", "coder", "repo", "hermes", "debug", "git")):
            score += 4
        if p["pack_id"] == "mimic-s25-phone" and any(k in g for k in ("phone", "s25", "mimic", "voice", "android", "alarm", "battery")):
            score += 4
        scored.append({**p, "match_score": score, "recommended": score >= 2})
    scored.sort(key=lambda x: x["match_score"], reverse=True)
    return scored


def plan_model_for_goal(
    goal: str,
    *,
    target_device: str = "linux",
    hermes_scope: str = "ask",
    selected_packs: list[str] | None = None,
    selected_skills: list[str] | None = None,
    include_skill_shop: bool = True,
    quality_tier: str = "auto",
    prefer_cached: bool = False,
) -> dict[str, Any]:
    """Analyze the user's goal, probe hardware, search Skill Shop, and return a concrete build plan.

    Always surfaces the explicit Hermes Scope choice ('focused' | 'parts' | 'all') when `hermes_scope='ask'`.
    """
    from hardware import detect_all_devices

    g = (goal or "").strip()
    if not g:
        return {"ok": False, "error": "Tell me what you want this model for (goal is required)."}

    hw = detect_all_devices(probe_adb=True)
    recipe = _pick_recipe_for_goal(g, target_device, quality_tier, prefer_cached=prefer_cached)
    matched_packs = _match_packs_for_goal(g)
    auto_packs = selected_packs if selected_packs is not None else [p["pack_id"] for p in matched_packs if p["recommended"]][:3]

    # Live Hermes Skill Shop lookup for the goal
    shop_results: list[dict[str, Any]] = []
    if include_skill_shop:
        # Pick 1-3 crisp keywords for Skill Shop query
        stop = {"build", "make", "want", "model", "local", "that", "for", "with", "my", "the", "and", "fast", "create", "train", "need"}
        kws = [w for w in re.findall(r"[a-z0-9-]+", g.lower()) if len(w) >= 3 and w not in stop]
        q = " ".join(kws[:2]) or g[:30]
        sr = search_skill_shop(q, limit=6)
        if sr.get("ok"):
            shop_results = sr.get("results") or []

    led = CompetenceLedger()
    local_skills = [
        {"skill_id": s.skill_id, "title": s.title, "domain": s.domain, "status": s.status, "examples_collected": s.examples_collected}
        for s in sorted(led.skills.values(), key=lambda x: (-x.examples_collected, x.skill_id))
    ]

    output_slug = f"{_slugify(g, 26)}-{recipe['model_id'].split('/')[-1].lower().replace('.', '')}"
    scope_options = [
        {
            "scope": "focused",
            "label": "Focused Specialist (Recommended for single-purpose models)",
            "description": "Train ONLY on this goal's matched Business Packs + chosen Hermes Skill Shop skills + lightweight conversation/ABSTAIN safety anchor. Zero bleed from unrelated chats.",
        },
        {
            "scope": "parts",
            "label": "Parts of My Hermes (Pick specific skills & topic history)",
            "description": "Include your chosen local Hermes skills/packs plus ONLY the scrubbed Hermes conversation history matching those skills/topics.",
        },
        {
            "scope": "all",
            "label": "All of My Hermes (Full Personal Local Clone)",
            "description": "Train on ALL scrubbed visible Hermes sessions (state.db), ALL hot-loaded ~/.agents/skills, cloud captures, installed packs, Skill Shop skills, and 2x upweighted feedback fixes.",
        },
    ]

    return {
        "ok": True,
        "goal": g,
        "target_device": target_device,
        "output_slug": output_slug,
        "recommended_model": recipe,
        "available_tiers": list(MODEL_CATALOG_TIERS.keys()),
        "matched_packs": matched_packs,
        "selected_packs": auto_packs,
        "skill_shop_matches": shop_results,
        "local_hermes_skills": local_skills[:40],
        "selected_skills": selected_skills or [],
        "hermes_scope": hermes_scope,
        "needs_scope_choice": hermes_scope == "ask",
        "hermes_scope_options": scope_options,
        "hardware_summary": {
            "linux_gpu": hw["linux"].get("gpu_name"),
            "linux_vram_free_mib": hw["linux"].get("vram_free_mib"),
            "linux_ram_avail_mib": hw["linux"].get("ram_available_mib"),
            "s25_connected": hw["s25_ultra"].get("adb_connected"),
        },
        "lsp_servers": detect_lsp_servers(),
        "mcp_servers": discover_hermes_mcp_servers(),
    }


def _write_job_state(job_file: Path | None, state: dict[str, Any]) -> None:
    if not job_file:
        return
    job_file.parent.mkdir(parents=True, exist_ok=True)
    tmp = job_file.with_suffix(f".{os.getpid()}.tmp")
    tmp.write_text(json.dumps(state, indent=2, ensure_ascii=False), encoding="utf-8")
    tmp.replace(job_file)


def build_model_pipeline(
    goal: str,
    *,
    hermes_scope: str = "focused",
    target_device: str = "linux",
    model_id: str | None = None,
    mode: str | None = None,
    skeleton_hybrid: bool | None = None,
    steps: int | None = None,
    selected_packs: list[str] | None = None,
    selected_skills: list[str] | None = None,
    skill_shop_identifiers: list[str] | None = None,
    mcp_server_commands: list[dict[str, Any]] | None = None,
    auto_serve: bool = True,
    auto_eval: bool = True,
    prefer_cached: bool = True,
    output_slug: str | None = None,
    job_file: Path | None = None,
) -> dict[str, Any]:
    """Execute the full Architect pipeline: Stage -> Build Scoped Dataset -> Train -> Serve -> Live Eval -> Graduate!"""
    import trainer
    from runtime_mgr import start_server

    t0 = time.time()
    scope = hermes_scope if hermes_scope in ("focused", "parts", "all") else "focused"
    plan = plan_model_for_goal(
        goal,
        target_device=target_device,
        hermes_scope=scope,
        selected_packs=selected_packs,
        selected_skills=selected_skills,
        include_skill_shop=False,
        prefer_cached=prefer_cached,
    )
    recipe = plan["recommended_model"]
    use_model = (model_id or recipe["model_id"]).strip()
    use_mode = (mode or recipe["mode"]).strip()
    use_skel = recipe["skeleton_hybrid"] if skeleton_hybrid is None else bool(skeleton_hybrid)
    use_steps = int(steps or recipe["steps"])
    slug = _slugify(output_slug or plan["output_slug"], 44)
    out_dir = PROJECT_ROOT / "models" / slug

    state: dict[str, Any] = {
        "ok": True,
        "goal": goal,
        "slug": slug,
        "hermes_scope": scope,
        "target_device": target_device,
        "model_id": use_model,
        "mode": use_mode,
        "steps": use_steps,
        "stage": "staging_skills",
        "started_at": int(t0),
        "stages_completed": [],
        "staged_packs": [],
        "staged_shop_skills": [],
        "staged_mcp_packs": [],
        "eval_skill_ids": [],
    }
    _write_job_state(job_file, state)

    led = CompetenceLedger()
    packs_to_use = list(selected_packs) if selected_packs is not None else list(plan["selected_packs"])
    eval_skill_ids: list[str] = []

    # 1. Stage Business Skill Packs
    for pid in packs_to_use:
        ins = install_business_pack(pid, ledger=led)
        if ins.get("ok"):
            state["staged_packs"].append(pid)
            for sk in ins.get("installed_skills") or []:
                if sk.get("skill_id") and sk["skill_id"] not in eval_skill_ids:
                    eval_skill_ids.append(sk["skill_id"])

    # 2. Stage chosen Hermes Skill Shop skills
    shop_slugs: list[str] = []
    for ident in (skill_shop_identifiers or []):
        res = inspect_and_stage_skill(ident, install=False, ledger=led)
        if res.get("ok"):
            state["staged_shop_skills"].append({"identifier": ident, "skill_id": res["skill_id"], "examples": res["examples_staged"]})
            shop_slugs.append(res["skill_id"])
            if res["skill_id"] not in eval_skill_ids:
                eval_skill_ids.append(res["skill_id"])

    # 3. Optional MCP server auto-introspection into packs
    for mspec in (mcp_server_commands or []):
        mname = str(mspec.get("name") or "mcp")
        mcmd = mspec.get("command")
        if mcmd:
            mres = introspect_mcp_to_pack(mname, mcmd, ledger=led, install_now=True)
            if mres.get("ok"):
                state["staged_mcp_packs"].append(mres["pack_id"])
                packs_to_use.append(mres["pack_id"])
                if mres.get("skill_id") and mres["skill_id"] not in eval_skill_ids:
                    eval_skill_ids.append(mres["skill_id"])

    for sid in (selected_skills or []):
        if sid not in eval_skill_ids:
            eval_skill_ids.append(sid)

    state["eval_skill_ids"] = eval_skill_ids
    state["stages_completed"].append("staging_skills")
    state["stage"] = "building_dataset"
    _write_job_state(job_file, state)

    # 4. Build Scoped Training Dataset (focused | parts | all)
    ds_path = DATASETS_DIR / f"architect_{slug}.jsonl"
    ds_res = trainer.build_hermes_dataset(
        ds_path,
        hermes_scope=scope,
        selected_packs=packs_to_use,
        selected_skills=selected_skills or [],
        selected_skill_shop=shop_slugs,
        include_curriculum=True,
    )
    state["dataset"] = ds_res
    state["stages_completed"].append("building_dataset")
    state["stage"] = "training_gpu"
    _write_job_state(job_file, state)

    # 5. Train on RTX 3060 Ti & Export GGUF
    train_job_file = PROJECT_ROOT / "littlebit3" / "jobs" / f"arch_{slug}.json"
    train_res = trainer.run_training(
        mode=use_mode,
        model_id=use_model,
        output_dir=out_dir,
        dataset_path=ds_path,
        steps=use_steps,
        eff_bit=0.55,
        lr=float(recipe["lr"]),
        max_seq_len=int(recipe["max_seq_len"]),
        grad_accum=2,
        use_teacher_kl=(use_mode == "littlebit3_qat"),
        skeleton_hybrid=use_skel,
        lora_rank=16,
        export_gguf=True,
        job_file=train_job_file,
    )
    final_gguf = str(((train_res.get("export") or {}).get("final_gguf")) or "")
    state["training"] = {
        "ok": train_res.get("ok"),
        "start_loss": train_res.get("start_loss"),
        "end_loss": train_res.get("end_loss"),
        "loss_drop_pct": train_res.get("loss_drop_pct"),
        "end_ce_ppl": train_res.get("end_ce_ppl"),
        "peak_vram_mb": train_res.get("peak_vram_mb"),
        "train_elapsed_s": train_res.get("train_elapsed_s"),
        "final_gguf": final_gguf,
        "final_size_mb": (train_res.get("export") or {}).get("final_size_mb"),
    }
    state["stages_completed"].append("training_gpu")

    # 6. Serve the newly built GGUF on the configured local API port
    if auto_serve and final_gguf and Path(final_gguf).is_file():
        state["stage"] = "serving_model"
        _write_job_state(job_file, state)
        srv_res = start_server(final_gguf, port=local_api_port(), alias=slug)
        state["server"] = srv_res
        state["stages_completed"].append("serving_model")

        # 7. Real Automated Eval & Red-Team ABSTAIN Gate + Auto-Graduation!
        if auto_eval and srv_res.get("ok") and eval_skill_ids:
            state["stage"] = "evaluating_live"
            _write_job_state(job_file, state)
            eval_res = evaluate_multiple_skills(eval_skill_ids, ledger=CompetenceLedger(), auto_graduate=True)
            state["evaluation"] = eval_res
            state["stages_completed"].append("evaluating_live")

    state["stage"] = "completed"
    state["finished_at"] = int(time.time())
    state["total_elapsed_s"] = round(time.time() - t0, 1)
    _write_job_state(job_file, state)
    return state


def start_architect_job(payload: dict[str, Any]) -> dict[str, Any]:
    """Launch a Model Architect pipeline as a non-blocking background job with live status polling."""
    ARCHITECT_JOBS_DIR.mkdir(parents=True, exist_ok=True)
    ts = int(time.time())
    slug = _slugify(str(payload.get("output_slug") or payload.get("goal") or "model"), 32)
    job_id = f"arch_{slug}_{ts}"
    job_file = ARCHITECT_JOBS_DIR / f"{job_id}.json"
    cfg_file = ARCHITECT_JOBS_DIR / f"{job_id}.req.json"
    log_file = ARCHITECT_JOBS_DIR / f"{job_id}.log"

    req = dict(payload)
    req["job_file"] = str(job_file)
    cfg_file.write_text(json.dumps(req, indent=2, ensure_ascii=False), encoding="utf-8")

    py = os.environ.get("LITTLEBIT_TRAIN_PYTHON") or str(PROJECT_ROOT / ".venv" / "bin" / "python")
    if not Path(py).is_file():
        py = sys.executable

    _write_job_state(job_file, {
        "ok": True,
        "job_id": job_id,
        "goal": payload.get("goal", ""),
        "hermes_scope": payload.get("hermes_scope", "focused"),
        "stage": "starting",
        "log_file": str(log_file),
        "started_at": ts,
    })
    with open(log_file, "ab") as fh:
        proc = subprocess.Popen(
            [py, str(Path(__file__).resolve()), "run-job", str(cfg_file)],
            stdout=fh,
            stderr=subprocess.STDOUT,
            start_new_session=True,
        )
    st = json.loads(job_file.read_text(encoding="utf-8"))
    st["pid"] = proc.pid
    _write_job_state(job_file, st)
    return {"ok": True, "job_id": job_id, "pid": proc.pid, "job_file": str(job_file), "log_file": str(log_file)}


def list_architect_jobs() -> dict[str, Any]:
    ARCHITECT_JOBS_DIR.mkdir(parents=True, exist_ok=True)
    jobs = []
    for p in sorted(ARCHITECT_JOBS_DIR.glob("arch_*.json"), key=lambda x: x.stat().st_mtime, reverse=True):
        if p.name.endswith(".req.json"):
            continue
        try:
            d = json.loads(p.read_text(encoding="utf-8"))
        except Exception:
            continue
        pid = d.get("pid")
        alive = False
        if isinstance(pid, int) and pid > 0:
            try:
                os.kill(pid, 0)
                alive = True
            except OSError:
                alive = False
        d["job_id"] = p.stem
        d["alive"] = alive
        jobs.append(d)
    return {"ok": True, "jobs": jobs[:12]}


if __name__ == "__main__":
    import argparse
    ap = argparse.ArgumentParser(description="A LittleBit Of Hermes — Model Architect")
    sub = ap.add_subparsers(dest="cmd", required=True)
    p_pl = sub.add_parser("plan")
    p_pl.add_argument("goal")
    p_pl.add_argument("--device", default="linux", choices=["linux", "s25_ultra"])
    p_pl.add_argument("--no-shop", action="store_true")
    p_run = sub.add_parser("build")
    p_run.add_argument("goal")
    p_run.add_argument("--scope", default="focused", choices=["focused", "parts", "all"])
    p_run.add_argument("--steps", type=int, default=40)
    p_run.add_argument("--packs", nargs="*", default=None)
    p_run.add_argument("--shop", nargs="*", default=None)
    p_job = sub.add_parser("run-job")
    p_job.add_argument("req_json")
    args = ap.parse_args()
    if args.cmd == "plan":
        print(json.dumps(plan_model_for_goal(args.goal, target_device=args.device, include_skill_shop=not args.no_shop), indent=2))
    elif args.cmd == "build":
        print(json.dumps(build_model_pipeline(
            args.goal, hermes_scope=args.scope, steps=args.steps,
            selected_packs=args.packs, skill_shop_identifiers=args.shop,
        ), indent=2))
    elif args.cmd == "run-job":
        req = json.loads(Path(args.req_json).read_text(encoding="utf-8"))
        jf = Path(req.pop("job_file")) if req.get("job_file") else None
        try:
            res = build_model_pipeline(
                goal=req.get("goal", ""),
                hermes_scope=req.get("hermes_scope", "focused"),
                target_device=req.get("target_device", "linux"),
                model_id=req.get("model_id"),
                mode=req.get("mode"),
                skeleton_hybrid=req.get("skeleton_hybrid"),
                steps=req.get("steps"),
                selected_packs=req.get("selected_packs"),
                selected_skills=req.get("selected_skills"),
                skill_shop_identifiers=req.get("skill_shop_identifiers"),
                mcp_server_commands=req.get("mcp_server_commands"),
                auto_serve=bool(req.get("auto_serve", True)),
                auto_eval=bool(req.get("auto_eval", True)),
                prefer_cached=bool(req.get("prefer_cached", True)),
                output_slug=req.get("output_slug"),
                job_file=jf,
            )
            print(json.dumps(res, indent=2))
        except Exception as e:
            _write_job_state(jf, {"ok": False, "stage": "failed", "error": str(e), "goal": req.get("goal", "")})
            raise
