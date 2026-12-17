"""LittleBit-3 Hermes Agent plugin — registration, slash command, CLI subcommand, and bundled skill."""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path

from . import schemas, tools


def _handle_slash_littlebit(raw_args: str) -> str:
    """Handle `/littlebit <status|models|refresh|download|serve|stop|bench|s25|verify|ui> [arg]`."""
    parts = raw_args.strip().split(maxsplit=1)
    cmd = parts[0].lower() if parts else "status"
    rest = parts[1].strip() if len(parts) > 1 else ""

    if cmd == "status":
        return tools.littlebit_server({"action": "status"})
    if cmd in ("models", "recommend"):
        dev = "s25_ultra" if "s25" in rest.lower() else "linux"
        return tools.littlebit_models({"action": "recommend", "device": dev})
    if cmd == "refresh":
        return tools.littlebit_models({"action": "refresh", "force_refresh": True})
    if cmd == "local":
        return tools.littlebit_models({"action": "local"})
    if cmd == "hardware":
        return tools.littlebit_models({"action": "hardware"})
    if cmd == "download":
        return tools.littlebit_download({"source": rest})
    if cmd in ("serve", "start"):
        return tools.littlebit_server({"action": "start", "model": rest})
    if cmd == "stop":
        return tools.littlebit_server({"action": "stop"})
    if cmd == "bench":
        return tools.littlebit_server({"action": "bench", "model": rest})
    if cmd == "ui":
        return tools.littlebit_server({"action": "start_hub_ui"})
    if cmd == "s25":
        sub = rest.split(maxsplit=1)
        s_act = sub[0] if sub else "status"
        s_mod = sub[1] if len(sub) > 1 else ""
        return tools.littlebit_android({"action": s_act, "model": s_mod})
    if cmd == "verify":
        return tools.littlebit_verify_rea({"target": rest or "linux"})
    if cmd == "lb3":
        return tools.littlebit_compress({"action": "benchmark_compare"})
    if cmd == "train":
        sub = rest.split()
        t_act = sub[0].lower() if sub else "status"
        if t_act in ("status", "jobs"):
            return tools.littlebit_train({"action": "status"})
        if t_act in ("dataset", "build"):
            return tools.littlebit_train({"action": "build_dataset"})
        if t_act == "stop" and len(sub) >= 2:
            return tools.littlebit_train({"action": "stop", "job_id": sub[1]})
        if t_act in ("lb3", "qat") and len(sub) >= 2:
            steps = int(sub[2]) if len(sub) >= 3 and sub[2].isdigit() else 40
            return tools.littlebit_train({"action": "train_littlebit3", "model_id": sub[1], "steps": steps, "background": True})
        if t_act == "lora" and len(sub) >= 2:
            steps = int(sub[2]) if len(sub) >= 3 and sub[2].isdigit() else 40
            return tools.littlebit_train({"action": "train_lora", "model_id": sub[1], "steps": steps, "background": True})
        return json.dumps({"usage": "/littlebit train <dataset|status|lb3 <hf_model> [steps]|lora <hf_model> [steps]|stop <job_id>>"})
    if cmd == "reflex":
        sub = rest.split(maxsplit=1)
        r_act = sub[0].lower() if sub else "ledger"
        r_arg = sub[1].strip() if len(sub) > 1 else ""
        if r_act == "ledger":
            return tools.littlebit_reflex({"action": "ledger"})
        if r_act == "packs":
            return tools.littlebit_reflex({"action": "packs"})
        if r_act == "install" and r_arg:
            return tools.littlebit_reflex({"action": "install_pack", "pack_id": r_arg})
        if r_act in ("eval", "test") and r_arg:
            return tools.littlebit_reflex({"action": "evaluate", "prompt": r_arg})
        return json.dumps({"usage": "/littlebit reflex <ledger|packs|install <pack_id>|eval <prompt>>"})
    return json.dumps({
        "usage": "/littlebit <status|models|refresh|local|hardware|download <repo>|serve <model>|stop|bench <model>|train <dataset|status|lb3|lora>|reflex <ledger|packs|install|eval>|s25 <status|bench|serve> [model]|verify <target>|lb3|ui>"
    })


def _setup_cli(parser) -> None:
    sub = parser.add_subparsers(dest="lb_cmd")
    sub.add_parser("status", help="Show Linux and S25 Ultra LittleBit server status")
    sub.add_parser("hardware", help="Show Linux RTX 3060 Ti and Galaxy S25 Ultra hardware profiles")
    sub.add_parser("refresh", help="Sync live LittleBit / NanoQuant / massive GGUF catalog from HuggingFace")
    sub.add_parser("local", help="List locally downloaded GGUF models")
    p_rec = sub.add_parser("recommend", help="Show hardware-ranked model recommendations")
    p_rec.add_argument("--device", default="linux", choices=["linux", "s25_ultra"])
    p_rec.add_argument("--query", default="")
    p_dl = sub.add_parser("download", help="Download any HF repo/file or URL (auto-converts LittleBit safetensors)")
    p_dl.add_argument("source")
    p_srv = sub.add_parser("serve", help="Start local OpenAI-compatible LittleBit server")
    p_srv.add_argument("model")
    p_srv.add_argument("--draft", default="")
    p_srv.add_argument("--port", type=int, default=int(os.environ.get("LITTLEBIT_API_PORT") or 11435))
    sub.add_parser("stop", help="Stop local LittleBit server")
    p_ui = sub.add_parser("ui", help="Launch interactive Model Download Web Hub UI")
    p_ui.add_argument("--port", type=int, default=int(os.environ.get("LITTLEBIT_HUB_PORT") or 11437))
    p_rea = sub.add_parser("verify", help="Verify model or binary via REA")
    p_rea.add_argument("target")
    p_tr = sub.add_parser("train", help="Train a smart local LittleBit-3 or LoRA model from Hermes traces")
    p_tr.add_argument("train_action", choices=["dataset", "status", "lb3", "lora", "stop"])
    p_tr.add_argument("target", nargs="?", default="")
    p_tr.add_argument("--steps", type=int, default=40)
    p_tr.add_argument("--eff-bit", type=float, default=0.55)
    p_tr.add_argument("--foreground", action="store_true")


def _run_cli(args) -> None:
    cmd = getattr(args, "lb_cmd", None) or "status"
    if cmd == "status":
        print(tools.littlebit_server({"action": "status"}))
    elif cmd == "hardware":
        print(tools.littlebit_models({"action": "hardware"}))
    elif cmd == "refresh":
        print(tools.littlebit_models({"action": "refresh", "force_refresh": True}))
    elif cmd == "local":
        print(tools.littlebit_models({"action": "local"}))
    elif cmd == "recommend":
        print(tools.littlebit_models({"action": "recommend", "device": args.device, "query": args.query}))
    elif cmd == "download":
        print(tools.littlebit_download({"source": args.source}))
    elif cmd == "serve":
        print(tools.littlebit_server({"action": "start", "model": args.model, "draft_model": args.draft, "port": args.port}))
    elif cmd == "stop":
        print(tools.littlebit_server({"action": "stop"}))
    elif cmd == "ui":
        print(tools.littlebit_server({"action": "start_hub_ui", "port": args.port}))
    elif cmd == "verify":
        print(tools.littlebit_verify_rea({"target": args.target}))
    elif cmd == "train":
        act = args.train_action
        if act == "dataset":
            print(tools.littlebit_train({"action": "build_dataset"}))
        elif act == "status":
            print(tools.littlebit_train({"action": "status"}))
        elif act == "stop":
            print(tools.littlebit_train({"action": "stop", "job_id": args.target}))
        elif act == "lb3":
            print(tools.littlebit_train({
                "action": "train_littlebit3",
                "model_id": args.target,
                "steps": args.steps,
                "eff_bit": args.eff_bit,
                "background": not args.foreground,
            }))
        elif act == "lora":
            print(tools.littlebit_train({
                "action": "train_lora",
                "model_id": args.target,
                "steps": args.steps,
                "eff_bit": args.eff_bit,
                "background": not args.foreground,
            }))


def _on_post_llm_call(*, messages=None, response=None, model="", provider="", **kwargs) -> None:
    """Passive cloud-teacher capture hook: silently distills cloud answers into local skill queues.

    Never blocks or raises; skips local LittleBit turns and scrubs all secrets.
    """
    try:
        root = Path(os.environ.get("LITTLEBIT_PROJECT_ROOT") or os.environ.get("LITTLEBIT_ROOT")
                    or Path(__file__).resolve().parents[2])
        if not (root / "reflex").is_dir():
            root = Path.cwd()
        if str(root) not in sys.path:
            sys.path.insert(0, str(root))
        from reflex.hotload import capture_cloud_turn

        user_prompt = ""
        if isinstance(messages, list):
            for m in reversed(messages):
                if isinstance(m, dict) and m.get("role") == "user":
                    c = m.get("content")
                    user_prompt = c if isinstance(c, str) else ""
                    if user_prompt:
                        break
        resp_text = ""
        tool_calls = None
        if isinstance(response, dict):
            resp_text = str(response.get("content") or "")
            tool_calls = response.get("tool_calls")
        elif hasattr(response, "content"):
            resp_text = str(getattr(response, "content", "") or "")
            tool_calls = getattr(response, "tool_calls", None)
        elif isinstance(response, str):
            resp_text = response

        if user_prompt and (resp_text or tool_calls):
            capture_cloud_turn(
                prompt=user_prompt,
                response=resp_text,
                provider=str(provider or ""),
                model=str(model or ""),
                tool_calls=tool_calls,
            )
            # Non-blocking Shadow Mode comparison alongside cloud turns (never delays cloud replies!)
            if resp_text and "littlebit" not in str(provider or "").lower():
                import threading
                from reflex.shadow import run_shadow_comparison
                threading.Thread(
                    target=lambda: run_shadow_comparison(prompt=user_prompt, cloud_response=resp_text),
                    daemon=True,
                ).start()
    except Exception:
        pass


def register(ctx) -> None:
    """Register LittleBit-3.5 tools, passive cloud-capture + Shadow Mode hook, commands, CLI subcommand, and bundled skills."""
    ctx.register_tool(name="littlebit_models", toolset="littlebit",
                      schema=schemas.LITTLEBIT_MODELS, handler=tools.littlebit_models)
    ctx.register_tool(name="littlebit_download", toolset="littlebit",
                      schema=schemas.LITTLEBIT_DOWNLOAD, handler=tools.littlebit_download)
    ctx.register_tool(name="littlebit_server", toolset="littlebit",
                      schema=schemas.LITTLEBIT_SERVER, handler=tools.littlebit_server)
    ctx.register_tool(name="littlebit_compress", toolset="littlebit",
                      schema=schemas.LITTLEBIT_COMPRESS, handler=tools.littlebit_compress)
    ctx.register_tool(name="littlebit_android", toolset="littlebit",
                      schema=schemas.LITTLEBIT_ANDROID, handler=tools.littlebit_android)
    ctx.register_tool(name="littlebit_verify_rea", toolset="littlebit",
                      schema=schemas.LITTLEBIT_VERIFY_REA, handler=tools.littlebit_verify_rea)
    ctx.register_tool(name="littlebit_train", toolset="littlebit",
                      schema=schemas.LITTLEBIT_TRAIN, handler=tools.littlebit_train)
    ctx.register_tool(name="littlebit_reflex", toolset="littlebit",
                      schema=schemas.LITTLEBIT_REFLEX, handler=tools.littlebit_reflex)
    ctx.register_tool(name="littlebit_architect", toolset="littlebit",
                      schema=schemas.LITTLEBIT_ARCHITECT, handler=tools.littlebit_architect)
    ctx.register_tool(name="littlebit_swarm", toolset="littlebit",
                      schema=schemas.LITTLEBIT_SWARM, handler=tools.littlebit_swarm)
    ctx.register_hook("post_llm_call", _on_post_llm_call)

    ctx.register_command(
        "littlebit",
        _handle_slash_littlebit,
        description="Manage LittleBit-3 local models, live HF hub, Linux Vulkan & Galaxy S25 Ultra runtimes",
    )
    ctx.register_cli_command(
        "littlebit",
        "Manage LittleBit-3 local LLM runtime, live Model Hub, and Galaxy S25 Ultra deploy",
        _setup_cli,
        handler_fn=_run_cli,
    )

    for sname in ("a-littlebit-of-hermes", "littlebit-runtime"):
        skill_md = Path(__file__).parent / "skills" / sname / "SKILL.md"
        if skill_md.is_file():
            ctx.register_skill(sname, skill_md)
