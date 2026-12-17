"""Tool handlers for the LittleBit-3 Hermes plugin.

All handlers receive (args: dict, **kwargs), never raise, and always return JSON strings.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import time
from pathlib import Path
from typing import Any


def _env_port(env: str, default: int) -> int:
    """Port from the environment, falling back to the documented default."""
    try:
        return int(os.environ.get(env) or default)
    except ValueError:
        return default


def _api_port() -> int:
    return _env_port("LITTLEBIT_API_PORT", 11435)


def _android_port() -> int:
    return _env_port("LITTLEBIT_ANDROID_PORT", 11436)


def _hub_port() -> int:
    return _env_port("LITTLEBIT_HUB_PORT", 11437)


def _resolve_project_root() -> Path:
    """Locate the repository without any hardcoded home path.

    Order: LITTLEBIT_PROJECT_ROOT, then LITTLEBIT_ROOT, then the nearest parent
    of this file that looks like the repo, then the current directory.
    """
    for env in ("LITTLEBIT_PROJECT_ROOT", "LITTLEBIT_ROOT"):
        val = os.environ.get(env)
        if val and (Path(val) / "hub" / "web_server.py").is_file():
            return Path(val)
    here = Path(__file__).resolve()
    for cand in (here.parents[2] if len(here.parents) > 2 else here.parent,
                 here.parent, Path.cwd()):
        if (cand / "hub" / "web_server.py").is_file():
            return cand
    return Path.cwd()


DEFAULT_PROJECT_ROOT = _resolve_project_root()


def _hub_dir() -> Path:
    root = Path(os.environ.get("LITTLEBIT_PROJECT_ROOT", str(DEFAULT_PROJECT_ROOT)))
    hub = root / "hub"
    if str(hub) not in sys.path:
        sys.path.insert(0, str(hub))
    return hub


def _py_gpu() -> str:
    """Interpreter carrying the optional training stack, if one exists."""
    for cand in (os.environ.get("LITTLEBIT_TRAIN_PYTHON"),
                 str(DEFAULT_PROJECT_ROOT / ".venv" / "bin" / "python")):
        if cand and Path(cand).is_file():
            return cand
    return sys.executable


def littlebit_models(args: dict, **kwargs) -> str:
    try:
        _hub_dir()
        from catalog import recommend_for_device, refresh_catalog, scan_local_models, search_any_hf
        from hardware import detect_all_devices

        action = (args.get("action") or "recommend").strip()
        device = (args.get("device") or "linux").strip()
        query = (args.get("query") or "").strip() or None
        category = (args.get("category") or "").strip() or None
        force = bool(args.get("force_refresh", False))

        if action == "hardware":
            return json.dumps({"ok": True, "devices": detect_all_devices(probe_adb=True)})
        if action == "local":
            return json.dumps({"ok": True, "local_models": scan_local_models()})
        if action == "refresh":
            cat = refresh_catalog(force=True)
            return json.dumps({
                "ok": True,
                "updated_iso": cat.get("updated_iso"),
                "entry_count": cat.get("entry_count"),
                "new_count": cat.get("new_count"),
                "updated_count": cat.get("updated_count"),
                "errors": cat.get("errors", []),
            })
        if action == "search_hf":
            if not query:
                return json.dumps({"ok": False, "error": "query is required for action='search_hf'"})
            return json.dumps({"ok": True, "query": query, "results": search_any_hf(query, limit=12)})

        res = recommend_for_device(device, category=category, query=query, force_refresh=force)
        # Keep response compact while preserving full fit details for top 15 matches
        res["recommendations"] = res.get("recommendations", [])[:15]
        return json.dumps({"ok": True, **res})
    except Exception as e:
        return json.dumps({"ok": False, "error": str(e)})


def littlebit_download(args: dict, **kwargs) -> str:
    try:
        _hub_dir()
        from catalog import download_model

        source = (args.get("source") or "").strip()
        if not source:
            return json.dumps({"ok": False, "error": "source is required"})
        res = download_model(
            source,
            filename=(args.get("filename") or "").strip() or None,
            quantize_heads=bool(args.get("quantize_heads", True)),
            verify_rea=bool(args.get("verify_rea", True)),
        )
        return json.dumps(res)
    except Exception as e:
        return json.dumps({"ok": False, "error": str(e)})


def littlebit_server(args: dict, **kwargs) -> str:
    try:
        hub = _hub_dir()
        from runtime_mgr import benchmark_model, get_server_status, start_server, stop_server

        action = (args.get("action") or "status").strip()
        if action == "status":
            return json.dumps({"ok": True, **get_server_status(port=int(args.get("port") or _api_port()))})
        if action == "stop":
            return json.dumps(stop_server())
        if action == "start_hub_ui":
            port = int(args.get("port") or _hub_port())
            log_p = hub / "logs" / f"hub-ui-{port}.log"
            log_p.parent.mkdir(parents=True, exist_ok=True)
            with open(log_p, "ab") as fh:
                proc = subprocess.Popen(
                    [sys.executable, str(hub / "web_server.py"), "--host", "127.0.0.1", "--port", str(port)],
                    stdout=fh, stderr=subprocess.STDOUT, start_new_session=True,
                )
            time.sleep(0.4)
            return json.dumps({"ok": True, "pid": proc.pid, "url": f"http://127.0.0.1:{port}", "log_file": str(log_p)})

        model = (args.get("model") or "").strip()
        if not model:
            return json.dumps({"ok": False, "error": f"model is required for action='{action}'"})
        if action == "bench":
            return json.dumps(benchmark_model(model, ngl=args.get("ngl"), threads=args.get("threads")))
        if action == "start":
            return json.dumps(start_server(
                model,
                port=int(args.get("port") or _api_port()),
                ngl=args.get("ngl"),
                threads=args.get("threads"),
                ctx=args.get("ctx"),
                cache_type=args.get("cache_type"),
                draft_model=(args.get("draft_model") or "").strip() or None,
            ))
        return json.dumps({"ok": False, "error": f"Unknown action: {action}"})
    except Exception as e:
        return json.dumps({"ok": False, "error": str(e)})


def littlebit_compress(args: dict, **kwargs) -> str:
    try:
        root = Path(os.environ.get("LITTLEBIT_PROJECT_ROOT", str(DEFAULT_PROJECT_ROOT)))
        py = _py_gpu()
        action = (args.get("action") or "benchmark_compare").strip()

        if action == "benchmark_compare":
            eff = str(float(args.get("eff_bit") or 0.55))
            r = subprocess.run(
                [py, str(root / "littlebit3" / "compressor.py"), "benchmark-compare", "--eff-bit", eff],
                capture_output=True, text=True, timeout=120,
            )
            if r.returncode != 0:
                return json.dumps({"ok": False, "error": r.stderr[-800:]})
            return r.stdout.strip()

        if action == "export_hermes_traces":
            out_jsonl = root / "littlebit3" / "hermes_calib_traces.jsonl"
            r = subprocess.run(
                [py, str(root / "littlebit3" / "hermes_distill.py"), "--out", str(out_jsonl)],
                capture_output=True, text=True, timeout=60,
            )
            if r.returncode != 0:
                return json.dumps({"ok": False, "error": r.stderr[-800:]})
            return r.stdout.strip()

        if action == "compress":
            model_id = (args.get("model_id") or "").strip()
            if not model_id:
                return json.dumps({"ok": False, "error": "model_id is required for action='compress'"})
            out_name = (args.get("output_name") or model_id.split("/")[-1] + "-lb3").strip()
            out_dir = root / "models" / out_name
            cmd = [
                py, str(root / "littlebit3" / "compressor.py"), "compress", model_id,
                "--output-dir", str(out_dir),
                "--eff-bit", str(float(args.get("eff_bit") or 0.55)),
            ]
            if not bool(args.get("mixed_rank", True)):
                cmd.append("--uniform-rank")
            if bool(args.get("hybrid_protect_ends", False)):
                cmd.append("--hybrid-protect-ends")
            if bool(args.get("use_hermes_traces", True)):
                calib = root / "littlebit3" / "hermes_calib_traces.jsonl"
                subprocess.run([py, str(root / "littlebit3" / "hermes_distill.py"), "--out", str(calib)],
                               capture_output=True, text=True, timeout=60)
                if calib.is_file():
                    cmd.extend(["--calib-jsonl", str(calib)])
            r = subprocess.run(cmd, capture_output=True, text=True, timeout=1800)
            if r.returncode != 0:
                return json.dumps({"ok": False, "error": r.stderr[-1200:]})
            return r.stdout.strip()

        return json.dumps({"ok": False, "error": f"Unknown action: {action}"})
    except Exception as e:
        return json.dumps({"ok": False, "error": str(e)})


def littlebit_android(args: dict, **kwargs) -> str:
    try:
        _hub_dir()
        from runtime_mgr import android_deploy, android_status

        action = (args.get("action") or "status").strip()
        if action == "status":
            return json.dumps({"ok": True, **android_status()})
        model = (args.get("model") or "").strip() or None
        act = "push" if action == "push_bins" else action
        return json.dumps(android_deploy(
            model=model,
            action=act,
            port=int(args.get("port") or _android_port()),
            prefer_vulkan=bool(args.get("prefer_vulkan", False)),
            prompt=str(args.get("prompt") or "Explain low-rank binary quantization in two sentences."),
        ))
    except Exception as e:
        return json.dumps({"ok": False, "error": str(e)})


def littlebit_verify_rea(args: dict, **kwargs) -> str:
    try:
        _hub_dir()
        from runtime_mgr import rea_verify_artifact

        target = (args.get("target") or "").strip()
        if not target:
            return json.dumps({"ok": False, "error": "target is required"})
        return json.dumps(rea_verify_artifact(target))
    except Exception as e:
        return json.dumps({"ok": False, "error": str(e)})


def littlebit_train(args: dict, **kwargs) -> str:
    """Train & distill a smart local LittleBit-3 or LoRA model from Hermes traces on the local GPU."""
    try:
        root = Path(os.environ.get("LITTLEBIT_PROJECT_ROOT", str(DEFAULT_PROJECT_ROOT)))
        lb3_dir = root / "littlebit3"
        if str(lb3_dir) not in sys.path:
            sys.path.insert(0, str(lb3_dir))
        import trainer

        action = (args.get("action") or "status").strip()
        dataset_path = lb3_dir / "datasets" / "hermes_train.jsonl"

        if action == "status":
            return json.dumps(trainer.list_jobs())
        if action == "stop":
            jid = (args.get("job_id") or "").strip()
            if not jid:
                return json.dumps({"ok": False, "error": "job_id is required for action='stop'"})
            return json.dumps(trainer.stop_job(jid))
        if action == "build_dataset":
            return json.dumps(trainer.build_hermes_dataset(dataset_path))
        if action == "log_feedback":
            prompt = (args.get("prompt") or "").strip()
            better = (args.get("better_response") or "").strip()
            if not prompt or not better:
                return json.dumps({"ok": False, "error": "prompt and better_response are required"})
            return json.dumps(trainer.log_feedback_example(
                prompt, better, bad_local_response=(args.get("bad_local_response") or "").strip()
            ))
        if action == "teacher_generate":
            topics = args.get("topics") or [
                "Hermes JSON tool calling and multi-step debugging",
                "Python and C++ systems engineering",
                "Linux shell diagnostics and Android ADB workflows",
            ]
            base_url = (args.get("teacher_base_url") or os.environ.get("OPENAI_BASE_URL") or f"http://127.0.0.1:{_api_port()}/v1").strip()
            t_model = (args.get("teacher_model") or os.environ.get("HERMES_MODEL") or "local").strip()
            api_key = os.environ.get("OPENROUTER_API_KEY") or os.environ.get("OPENAI_API_KEY") or "local"
            return json.dumps(trainer.generate_teacher_data(
                list(topics), base_url=base_url, model=t_model, api_key=api_key
            ))

        if action in ("train_littlebit3", "train_lora"):
            model_id = (args.get("model_id") or "").strip()
            if not model_id:
                return json.dumps({"ok": False, "error": "model_id is required (e.g. 'Qwen/Qwen3-0.6B' or 'Qwen/Qwen3-1.7B')"})
            mode = "littlebit3_qat" if action == "train_littlebit3" else "lora_sft"
            default_slug = model_id.split("/")[-1].lower() + ("-hermes-lb3" if mode == "littlebit3_qat" else "-hermes-lora")
            out_name = (args.get("output_name") or default_slug).strip()
            out_dir = root / "models" / out_name
            steps = int(args.get("steps") or 40)
            eff_bit = float(args.get("eff_bit") or 0.55)
            lr = float(args.get("lr") or 1.5e-4)
            max_seq_len = int(args.get("max_seq_len") or 384)
            lora_rank = int(args.get("lora_rank") or 16)
            use_kl = bool(args.get("use_teacher_kl", True))
            export_gguf = bool(args.get("export_gguf", True))
            background = bool(args.get("background", True))

            # Always refresh Hermes training dataset first so latest traces & feedback are included
            trainer.build_hermes_dataset(dataset_path)

            cli_args = [
                "train",
                "--mode", mode,
                "--model-id", model_id,
                "--output-dir", str(out_dir),
                "--dataset", str(dataset_path),
                "--steps", str(steps),
                "--eff-bit", str(eff_bit),
                "--lr", str(lr),
                "--max-seq-len", str(max_seq_len),
                "--lora-rank", str(lora_rank),
            ]
            if not use_kl:
                cli_args.append("--no-teacher-kl")
            if bool(args.get("skeleton_hybrid", True)) and mode == "littlebit3_qat":
                cli_args.append("--skeleton-hybrid")
            if not export_gguf:
                cli_args.append("--no-export-gguf")

            if background:
                return json.dumps(trainer.start_background_job(cli_args, out_name))

            py = _py_gpu()
            r = subprocess.run(
                [py, str(lb3_dir / "trainer.py"), *cli_args],
                capture_output=True, text=True, timeout=1800,
            )
            if r.returncode != 0:
                return json.dumps({"ok": False, "error": r.stderr[-1200:] or r.stdout[-1200:]})
            return r.stdout.strip()

        return json.dumps({"ok": False, "error": f"Unknown train action: {action}"})
    except Exception as e:
        return json.dumps({"ok": False, "error": str(e)})


def littlebit_reflex(args: dict, **kwargs) -> str:
    """Run the Abstain-First Reflex Gate, Skill Shop, Pack Studio, Real Evaluator, Shadow Mode, or LSP/MCP Bridges."""
    try:
        root = Path(os.environ.get("LITTLEBIT_PROJECT_ROOT", str(DEFAULT_PROJECT_ROOT)))
        if str(root) not in sys.path:
            sys.path.insert(0, str(root))
        from packs.builder import create_custom_pack, list_pack_templates, verify_all_packs
        from reflex import (
            CompetenceLedger,
            check_code_with_lsp,
            crystallize_workflow,
            detect_lsp_servers,
            discover_hermes_mcp_servers,
            evaluate_reflex,
            evaluate_skill_live,
            get_shadow_status,
            hotload_status,
            inspect_and_stage_skill,
            install_business_pack,
            introspect_mcp_to_pack,
            list_business_packs,
            record_mastery_example,
            run_shadow_comparison,
            search_skill_shop,
            set_shadow_mode,
            sync_existing_skills_and_history,
        )

        action = (args.get("action") or "ledger").strip()
        ledger = CompetenceLedger()

        if action == "ledger":
            return json.dumps({"ok": True, **ledger.summary()})
        if action == "packs":
            return json.dumps({"ok": True, "packs": list_business_packs(), "templates": list_pack_templates()})
        if action == "install_pack":
            pid = (args.get("pack_id") or "").strip()
            if not pid:
                return json.dumps({"ok": False, "error": "pack_id is required"})
            return json.dumps(install_business_pack(pid, ledger=ledger))
        if action == "create_pack":
            return json.dumps(create_custom_pack(
                pack_id=str(args.get("pack_id") or ""),
                name=str(args.get("title") or args.get("pack_id") or "Custom Pack"),
                domain=str(args.get("domain") or "custom"),
                description=str(args.get("workflow_goal") or ""),
                triggers=list(args.get("triggers") or []),
                examples=list(args.get("examples") or []),
                allowed_tools=args.get("allowed_tools"),
                read_only=bool(args.get("read_only", True)),
                template=str(args.get("template") or "custom"),
                ledger=ledger,
            ))
        if action == "verify_packs":
            return json.dumps(verify_all_packs())
        if action == "hotload_sync":
            return json.dumps(sync_existing_skills_and_history(ledger=ledger))
        if action == "hotload_status":
            return json.dumps(hotload_status())
        if action == "crystallize":
            sid = (args.get("skill_id") or "").strip()
            title = (args.get("title") or sid.replace("-", " ").title()).strip()
            goal = (args.get("workflow_goal") or args.get("prompt") or f"Execute {title} end-to-end across clients").strip()
            if not sid:
                return json.dumps({"ok": False, "error": "skill_id is required for action='crystallize'"})
            return json.dumps(crystallize_workflow(skill_id=sid, title=title, workflow_goal=goal, ledger=ledger))
        if action == "evaluate":
            prompt = (args.get("prompt") or "").strip()
            if not prompt:
                return json.dumps({"ok": False, "error": "prompt is required for action='evaluate'"})
            dec = evaluate_reflex(prompt, ledger=ledger, dry_run=bool(args.get("dry_run", False)))
            return json.dumps({"ok": True, **dec.to_dict()})
        if action == "run_eval":
            sid = (args.get("skill_id") or "").strip()
            if not sid:
                return json.dumps({"ok": False, "error": "skill_id is required for action='run_eval'"})
            return json.dumps(evaluate_skill_live(sid, ledger=ledger, auto_graduate=True))
        if action == "teach":
            sid = (args.get("skill_id") or "").strip()
            prompt = (args.get("prompt") or "").strip()
            verified = (args.get("verified_response") or "").strip()
            if not sid or not prompt or not verified:
                return json.dumps({"ok": False, "error": "skill_id, prompt, and verified_response are required"})
            return json.dumps(record_mastery_example(sid, prompt, verified, ledger=ledger))
        if action == "mark_verified":
            sid = (args.get("skill_id") or "").strip()
            ex_n = int(args.get("examples_trained") or 5)
            pr = float(args.get("eval_pass_rate") or 0.9)
            rec = ledger.register_training_result(sid, examples_trained=ex_n, eval_pass_rate=pr)
            return json.dumps({"ok": True, "skill": rec.to_dict()})
        if action == "skill_shop_search":
            return json.dumps(search_skill_shop(str(args.get("query") or "")))
        if action == "skill_shop_stage":
            return json.dumps(inspect_and_stage_skill(
                str(args.get("identifier") or ""),
                install=bool(args.get("install", False)),
                ledger=ledger,
            ))
        if action == "shadow_status":
            return json.dumps(get_shadow_status())
        if action == "shadow_toggle":
            return json.dumps(set_shadow_mode(bool(args.get("enabled", True))))
        if action == "shadow_compare":
            return json.dumps(run_shadow_comparison(
                prompt=str(args.get("prompt") or ""),
                cloud_response=str(args.get("verified_response") or ""),
                skill_id=(args.get("skill_id") or "").strip() or None,
                ledger=ledger,
                force=True,
            ))
        if action == "lsp_detect":
            return json.dumps(detect_lsp_servers())
        if action == "lsp_check":
            return json.dumps(check_code_with_lsp(str(args.get("filename") or "check.py"), str(args.get("content") or "")))
        if action == "mcp_discover":
            return json.dumps(discover_hermes_mcp_servers())
        if action == "mcp_introspect_to_pack":
            return json.dumps(introspect_mcp_to_pack(
                server_name=str(args.get("server_name") or "mcp-server"),
                command=str(args.get("command") or ""),
                ledger=ledger,
            ))

        return json.dumps({"ok": False, "error": f"Unknown reflex action: {action}"})
    except Exception as e:
        return json.dumps({"ok": False, "error": str(e)})


def littlebit_architect(args: dict, **kwargs) -> str:
    """End-to-End Local Model Architect (Plan -> Pick Model & Scope -> Train -> Live Eval -> Serve)."""
    try:
        root = Path(os.environ.get("LITTLEBIT_PROJECT_ROOT", str(DEFAULT_PROJECT_ROOT)))
        if str(root) not in sys.path:
            sys.path.insert(0, str(root))
        from reflex.architect import build_model_pipeline, list_architect_jobs, plan_model_for_goal, start_architect_job

        action = (args.get("action") or "plan").strip()
        if action == "status":
            return json.dumps(list_architect_jobs())
        if action == "plan":
            return json.dumps(plan_model_for_goal(
                goal=str(args.get("goal") or ""),
                target_device=str(args.get("target_device") or "linux"),
                hermes_scope=str(args.get("hermes_scope") or "ask"),
                selected_packs=args.get("selected_packs"),
                selected_skills=args.get("selected_skills"),
                include_skill_shop=True,
            ))
        if action == "build":
            scope = str(args.get("hermes_scope") or "ask")
            if scope == "ask":
                # Explicitly require the user's Focused / Parts / All Hermes scope choice before training!
                plan = plan_model_for_goal(
                    goal=str(args.get("goal") or ""),
                    target_device=str(args.get("target_device") or "linux"),
                    hermes_scope="ask",
                )
                return json.dumps({
                    "ok": True,
                    "action_required": "choose_hermes_scope",
                    "message": "Pick hermes_scope ('focused', 'parts', or 'all') before starting GPU training.",
                    "plan": plan,
                })
            if bool(args.get("background", True)):
                return json.dumps(start_architect_job(args))
            return json.dumps(build_model_pipeline(
                goal=str(args.get("goal") or ""),
                hermes_scope=scope,
                target_device=str(args.get("target_device") or "linux"),
                model_id=args.get("model_id"),
                mode=args.get("mode"),
                steps=args.get("steps"),
                selected_packs=args.get("selected_packs"),
                selected_skills=args.get("selected_skills"),
                skill_shop_identifiers=args.get("skill_shop_identifiers"),
                auto_serve=bool(args.get("auto_serve", True)),
                auto_eval=bool(args.get("auto_eval", True)),
            ))
        return json.dumps({"ok": False, "error": f"Unknown architect action: {action}"})
    except Exception as e:
        return json.dumps({"ok": False, "error": str(e)})


def littlebit_swarm(args: dict, **kwargs) -> str:
    """Swarm Studio: Plan, train, launch (Option A Multi-Port or Option B Shared-Base Multi-LoRA), and dispatch parallel local swarms."""
    try:
        root = Path(os.environ.get("LITTLEBIT_PROJECT_ROOT", str(DEFAULT_PROJECT_ROOT)))
        if str(root) not in sys.path:
            sys.path.insert(0, str(root))
        from reflex.swarm import (
            build_swarm_preset,
            dispatch_swarm_task,
            get_swarm_status,
            list_swarm_presets,
            plan_swarm,
            scan_trained_swarm_assets,
            start_multi_port_swarm,
            start_shared_lora_swarm,
            stop_swarm,
        )

        action = (args.get("action") or "status").strip()
        if action == "status":
            return json.dumps(get_swarm_status())
        if action == "presets":
            return json.dumps({"ok": True, "presets": list_swarm_presets()})
        if action == "assets":
            return json.dumps(scan_trained_swarm_assets())
        if action == "plan":
            return json.dumps(plan_swarm(
                preset_id=args.get("preset_id"),
                custom_roles=args.get("agents"),
                mode=str(args.get("mode") or "auto"),
                target_device=str(args.get("target_device") or "linux"),
            ))
        if action == "start_multi_port":
            return json.dumps(start_multi_port_swarm(list(args.get("agents") or [])))
        if action == "start_shared_lora":
            return json.dumps(start_shared_lora_swarm(
                base_model_path=str(args.get("base_model_path") or ""),
                adapters=list(args.get("agents") or []),
            ))
        if action == "stop":
            return json.dumps(stop_swarm())
        if action == "dispatch":
            return json.dumps(dispatch_swarm_task(
                prompt=args.get("prompt") or "",
                roles=args.get("roles"),
            ))
        if action == "build_preset":
            return json.dumps(build_swarm_preset(
                preset_id=str(args.get("preset_id") or "security-ops"),
                mode=str(args.get("mode") or "multi_port"),
                steps_per_agent=int(args.get("steps_per_agent") or 45),
            ))
        return json.dumps({"ok": False, "error": f"Unknown swarm action: {action}"})
    except Exception as e:
        return json.dumps({"ok": False, "error": str(e)})
