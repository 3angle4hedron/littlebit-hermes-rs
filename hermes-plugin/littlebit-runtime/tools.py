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

DEFAULT_PROJECT_ROOT = Path("/home/hunter/projects/littlebit-hermes")


def _hub_dir() -> Path:
    root = Path(os.environ.get("LITTLEBIT_PROJECT_ROOT", str(DEFAULT_PROJECT_ROOT)))
    hub = root / "hub"
    if str(hub) not in sys.path:
        sys.path.insert(0, str(hub))
    return hub


def _py_gpu() -> str:
    cand = Path("/home/hunter/.venvs/diffusion/bin/python")
    return str(cand) if cand.is_file() else sys.executable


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
            return json.dumps({"ok": True, **get_server_status(port=int(args.get("port") or 11435))})
        if action == "stop":
            return json.dumps(stop_server())
        if action == "start_hub_ui":
            port = int(args.get("port") or 11437)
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
                port=int(args.get("port") or 11435),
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
            port=int(args.get("port") or 11436),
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
            base_url = (args.get("teacher_base_url") or os.environ.get("OPENAI_BASE_URL") or "http://127.0.0.1:11435/v1").strip()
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
    """Run the Abstain-First Reflex Gate, Competence Ledger, Business Packs, or Skill Hot-Loader."""
    try:
        root = Path(os.environ.get("LITTLEBIT_PROJECT_ROOT", str(DEFAULT_PROJECT_ROOT)))
        if str(root) not in sys.path:
            sys.path.insert(0, str(root))
        from reflex import (
            CompetenceLedger,
            crystallize_workflow,
            evaluate_reflex,
            hotload_status,
            install_business_pack,
            list_business_packs,
            record_mastery_example,
            sync_existing_skills_and_history,
        )

        action = (args.get("action") or "ledger").strip()
        ledger = CompetenceLedger()

        if action == "ledger":
            return json.dumps({"ok": True, **ledger.summary()})
        if action == "packs":
            return json.dumps({"ok": True, "packs": list_business_packs()})
        if action == "install_pack":
            pid = (args.get("pack_id") or "").strip()
            if not pid:
                return json.dumps({"ok": False, "error": "pack_id is required"})
            return json.dumps(install_business_pack(pid, ledger=ledger))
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

        return json.dumps({"ok": False, "error": f"Unknown reflex action: {action}"})
    except Exception as e:
        return json.dumps({"ok": False, "error": str(e)})
