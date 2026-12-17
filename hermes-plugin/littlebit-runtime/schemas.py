"""Tool schemas for the LittleBit-3 Hermes plugin."""

LITTLEBIT_MODELS = {
    "name": "littlebit_models",
    "description": (
        "Browse, search, refresh, or get hardware-matched local model recommendations "
        "(LittleBit-1/2/3 sub-1-bit, NanoQuant, PrismML Q1_0, and massive IQ1/IQ2/MoE GGUFs) "
        "from the live auto-updating HuggingFace Model Hub, scored for both the Linux RTX 3060 Ti "
        "workstation and Samsung Galaxy S25 Ultra. Also lists downloaded local models and live hardware specs."
    ),
    "parameters": {
        "type": "object",
        "properties": {
            "action": {
                "type": "string",
                "enum": ["recommend", "refresh", "search_hf", "local", "hardware"],
                "description": "Operation: recommend (ranked for hardware), refresh (force live HF sync), search_hf (search ANY HF model), local (list downloaded), hardware (probe Linux + S25 Ultra).",
            },
            "device": {
                "type": "string",
                "enum": ["linux", "s25_ultra"],
                "description": "Target device profile for fit ranking (default: linux).",
            },
            "query": {
                "type": "string",
                "description": "Search filter or HuggingFace search query (e.g. 'qwen3', 'gemma', '70b', 'littlebit').",
            },
            "category": {
                "type": "string",
                "description": "Optional category filter: littlebit_sub1bit, nanoquant_sub1bit, q1_0_1bit, massive_moe, massive_dense, massive_70b, fast_local_agent, draft_edge.",
            },
            "force_refresh": {
                "type": "boolean",
                "description": "Bypass cache TTL and sync live from HuggingFace immediately.",
            },
        },
        "required": ["action"],
    },
}

LITTLEBIT_DOWNLOAD = {
    "name": "littlebit_download",
    "description": (
        "Download ANY LittleBit, LittleBit-2, NanoQuant, or GGUF model from HuggingFace "
        "('org/repo' or 'org/repo:filename.gguf') or a direct URL. Automatically converts "
        "SamsungLabs/LittleBit safetensors checkpoints into GGUF, quantizes dense embeddings/lm_head "
        "(Q4_K/Q6_K), and runs REA inspect-model-artifact verification."
    ),
    "parameters": {
        "type": "object",
        "properties": {
            "source": {
                "type": "string",
                "description": "HuggingFace repo ('DaddyDevam/littlebit-qwen3-0.6b', 'unsloth/Qwen3-30B-A3B-GGUF:Qwen3-30B-A3B-UD-IQ1_S.gguf') or direct https:// URL.",
            },
            "filename": {
                "type": "string",
                "description": "Optional specific GGUF filename inside the HuggingFace repo.",
            },
            "quantize_heads": {
                "type": "boolean",
                "description": "When converting safetensors LittleBit checkpoints, quantize dense embedding/lm_head to Q4_K/Q6_K (default: true).",
            },
            "verify_rea": {
                "type": "boolean",
                "description": "Run REA inspect-model-artifact after download to verify GGUF integrity and LittleBit metadata (default: true).",
            },
        },
        "required": ["source"],
    },
}

LITTLEBIT_SERVER = {
    "name": "littlebit_server",
    "description": (
        "Manage the local LittleBit-3 OpenAI-compatible runtime server (Vulkan RTX 3060 Ti + AVX2), "
        "benchmark models, or launch the interactive Model Download Web Hub UI. Supports automatic GPU "
        "layer offloading (-ngl), Flash Attention, quantized KV cache, and lossless speculative decoding "
        "using a tiny LittleBit-2 draft model."
    ),
    "parameters": {
        "type": "object",
        "properties": {
            "action": {
                "type": "string",
                "enum": ["status", "start", "stop", "bench", "start_hub_ui"],
                "description": "Action to perform on the local LittleBit runtime or Web Hub UI.",
            },
            "model": {
                "type": "string",
                "description": "Local model path or name/substring (required for start/bench).",
            },
            "draft_model": {
                "type": "string",
                "description": "Optional small LittleBit-2 draft GGUF (e.g. littlebit-qwen3-0.6b-q4_k.gguf) for 2-3x lossless speculative decoding on massive models.",
            },
            "port": {
                "type": "integer",
                "description": "HTTP port (default: 11435 for OpenAI server, 11437 for Hub UI).",
            },
            "ngl": {
                "type": "integer",
                "description": "Override Vulkan GPU offload layer count (omit for automatic VRAM-aware tuning).",
            },
            "threads": {
                "type": "integer",
                "description": "Override CPU thread count (omit for physical-core auto-tuning).",
            },
            "ctx": {
                "type": "integer",
                "description": "Context window size (omit for hardware-aware default).",
            },
            "cache_type": {
                "type": "string",
                "enum": ["f16", "q8_0", "q4_0"],
                "description": "KV cache quantization (q8_0 or q4_0 saves 2-4x memory on massive models).",
            },
        },
        "required": ["action"],
    },
}

LITTLEBIT_COMPRESS = {
    "name": "littlebit_compress",
    "description": (
        "Run LittleBit-3 Activation-Weighted Joint-ITQ (AW-ITQ) + Adaptive Spectral Mixed-Rank compression "
        "on a HuggingFace CausalLM (using RTX 3060 Ti CUDA), export scrubbed calibration traces from "
        "Hermes session history (state.db), or run the LB1 vs LB2 vs LB3 empirical accuracy benchmark."
    ),
    "parameters": {
        "type": "object",
        "properties": {
            "action": {
                "type": "string",
                "enum": ["benchmark_compare", "export_hermes_traces", "compress"],
                "description": "Action: benchmark_compare (prove LB3 vs LB2 vs LB1), export_hermes_traces (build calibration JSONL from state.db), compress (quantize HF model to LittleBit-3 GGUF).",
            },
            "model_id": {
                "type": "string",
                "description": "HuggingFace model ID or local path to compress (e.g. 'Qwen/Qwen3-0.6B').",
            },
            "output_name": {
                "type": "string",
                "description": "Output folder name under models/ (e.g. 'qwen3-0.6b-lb3').",
            },
            "eff_bit": {
                "type": "number",
                "description": "Target effective bits per weight (0.1 to 1.0, default: 0.55).",
            },
            "mixed_rank": {
                "type": "boolean",
                "description": "Enable LittleBit-3 agent-critical adaptive mixed-rank allocation (default: true).",
            },
            "hybrid_protect_ends": {
                "type": "boolean",
                "description": "Keep first/last block attention projections dense while compressing FFN/middle blocks (default: false).",
            },
            "use_hermes_traces": {
                "type": "boolean",
                "description": "Calibrate AW-ITQ input salience on scrubbed Hermes session traces (default: true).",
            },
        },
        "required": ["action"],
    },
}

LITTLEBIT_ANDROID = {
    "name": "littlebit_android",
    "description": (
        "Inspect, deploy, benchmark, run, or serve LittleBit-3 and massive GGUF models on the "
        "Samsung Galaxy S25 Ultra (Snapdragon 8 Elite armv8.6-a+dotprod+fp16+i8mm, 12GB RAM, UFS 4.0) "
        "over ADB, including starting an on-device OpenAI server forwarded to localhost:11436 for Hermes."
    ),
    "parameters": {
        "type": "object",
        "properties": {
            "action": {
                "type": "string",
                "enum": ["status", "push_bins", "bench", "run", "serve"],
                "description": "Operation: status (check ADB + binaries), push_bins, bench, run, or serve (with adb forward).",
            },
            "model": {
                "type": "string",
                "description": "Local GGUF model path or name to push and execute on S25 Ultra.",
            },
            "prompt": {
                "type": "string",
                "description": "Prompt text when action='run'.",
            },
            "prefer_vulkan": {
                "type": "boolean",
                "description": "Use Adreno 830 Vulkan build if compiled (default: false = Oryon i8mm CPU).",
            },
            "port": {
                "type": "integer",
                "description": "ADB forwarded port for action='serve' (default: 11436).",
            },
        },
        "required": ["action"],
    },
}

LITTLEBIT_VERIFY_REA = {
    "name": "littlebit_verify_rea",
    "description": (
        "Verify a LittleBit GGUF/safetensors model or compiled Linux/Android ELF binary using REA "
        "(Reverse Engineer Anything: inspect-model-artifact, inspect-native-exports, inspect-elf-notes). "
        "Returns cryptographic SHA-256 digests, Evidence IDs, architecture/ABI checks, and LittleBit GGUF metadata."
    ),
    "parameters": {
        "type": "object",
        "properties": {
            "target": {
                "type": "string",
                "description": "Path to a .gguf/.safetensors/ELF binary, local model name, or shortcut ('linux', 'android', 's25-ultra').",
            },
        },
        "required": ["target"],
    },
}

LITTLEBIT_TRAIN = {
    "name": "littlebit_train",
    "description": (
        "Train a genuinely smart local model using Hermes conversations, tool trajectories, and frontier "
        "teacher distillation on the local RTX 3060 Ti (8 GB VRAM). Supports: "
        "(1) build_dataset (harvest + scrub Hermes state.db + teacher traces + hard-example feedback), "
        "(2) teacher_generate (distill high-IQ examples from a frontier OpenAI-compatible teacher), "
        "(3) log_feedback (record a local mistake + better frontier fix, 2x upweighted on next run), "
        "(4) train_littlebit3 (true LittleBit-3 AW-ITQ + SmoothSign STE + Attention-Sink-Aware Top-K Teacher KL QAT -> auto GGUF + REA), "
        "(5) train_lora (fast native LoRA SFT -> merge -> optional LittleBit-3 GGUF export), "
        "(6) status / stop (inspect live loss curves, CE perplexity, VRAM usage, or stop a job)."
    ),
    "parameters": {
        "type": "object",
        "properties": {
            "action": {
                "type": "string",
                "enum": ["build_dataset", "teacher_generate", "log_feedback", "train_littlebit3", "train_lora", "status", "stop"],
                "description": "Training workflow step to run.",
            },
            "model_id": {
                "type": "string",
                "description": "HuggingFace base model ID or local path (e.g. 'Qwen/Qwen3-0.6B', 'Qwen/Qwen3-1.7B', 'Qwen/Qwen3-4B').",
            },
            "output_name": {
                "type": "string",
                "description": "Output folder name under models/ (e.g. 'qwen3-0.6b-hermes-lb3').",
            },
            "steps": {
                "type": "integer",
                "description": "Optimizer training steps (default: 40; use 100-500 for deep QAT/SFT).",
            },
            "eff_bit": {
                "type": "number",
                "description": "Target LittleBit-3 effective bits/weight (0.1 to 1.0, default: 0.55).",
            },
            "lr": {
                "type": "number",
                "description": "Learning rate (default: 1.5e-4).",
            },
            "max_seq_len": {
                "type": "integer",
                "description": "Max sequence length in tokens (default: 384, safe for 8 GB RTX 3060 Ti).",
            },
            "use_teacher_kl": {
                "type": "boolean",
                "description": "Enable Disk/RAM Top-K dense teacher KL + sink-free multi-layer hidden-state MSE distillation (default: true).",
            },
            "skeleton_hybrid": {
                "type": "boolean",
                "description": "NOVEL LittleBit-3.5 Dense-Skeleton Hybrid: keep attention + first/last 2 blocks dense Q4_K while crushing middle FFNs to sub-1-bit DAW-ITQ (10x faster convergence, recommended: true).",
            },
            "lora_rank": {
                "type": "integer",
                "description": "LoRA rank for action='train_lora' (default: 16).",
            },
            "export_gguf": {
                "type": "boolean",
                "description": "Auto-export trained model to LittleBit-3 GGUF + Q4_K/Q6_K heads + REA verification (default: true).",
            },
            "background": {
                "type": "boolean",
                "description": "Run training in a detached background job with live status polling (default: true).",
            },
            "topics": {
                "type": "array",
                "items": {"type": "string"},
                "description": "List of skill/coding topics for action='teacher_generate'.",
            },
            "teacher_base_url": {
                "type": "string",
                "description": "OpenAI-compatible teacher base URL for action='teacher_generate'.",
            },
            "teacher_model": {
                "type": "string",
                "description": "Teacher model ID for action='teacher_generate'.",
            },
            "prompt": {
                "type": "string",
                "description": "Prompt where local model struggled (for action='log_feedback').",
            },
            "better_response": {
                "type": "string",
                "description": "Ideal frontier response to learn from (for action='log_feedback').",
            },
            "bad_local_response": {
                "type": "string",
                "description": "Optional weak local response for comparison (for action='log_feedback').",
            },
            "job_id": {
                "type": "string",
                "description": "Job ID for action='stop'.",
            },
        },
        "required": ["action"],
    },
}

LITTLEBIT_REFLEX = {
    "name": "littlebit_reflex",
    "description": (
        "Abstain-First Hermes × LittleBit Reflex Router, Competence Ledger, Skill Shop Bridge, "
        "Pack Studio, Real Automated Evaluator, Shadow Mode, and LSP/MCP Verification Bridges. "
        "Core safety rule: skills start in LEARNING (ABSTAINS) until trained & eval-verified; "
        "if muscle memory is missing, low-confidence, disallowed, or fails LSP verification, it ABSTAINS honestly."
    ),
    "parameters": {
        "type": "object",
        "properties": {
            "action": {
                "type": "string",
                "enum": [
                    "evaluate", "ledger", "packs", "install_pack", "create_pack", "verify_packs",
                    "teach", "run_eval", "mark_verified", "hotload_sync", "hotload_status", "crystallize",
                    "skill_shop_search", "skill_shop_stage",
                    "shadow_status", "shadow_toggle", "shadow_compare",
                    "lsp_detect", "lsp_check",
                    "mcp_discover", "mcp_introspect_to_pack",
                ],
                "description": "Reflex, Skill Shop, Pack Studio, Real Eval, Shadow Mode, LSP, or MCP operation.",
            },
            "title": {"type": "string", "description": "Title for crystallize or create_pack."},
            "workflow_goal": {"type": "string", "description": "Goal description for crystallize or create_pack."},
            "prompt": {"type": "string", "description": "Prompt for evaluate, teach, or shadow_compare."},
            "skill_id": {"type": "string", "description": "Skill identifier for teach, run_eval, or mark_verified."},
            "verified_response": {"type": "string", "description": "Authoritative cloud/verified response for teach or shadow_compare."},
            "pack_id": {"type": "string", "description": "Pack ID for install_pack or create_pack."},
            "query": {"type": "string", "description": "Search query for skill_shop_search."},
            "identifier": {"type": "string", "description": "Skill Shop identifier for skill_shop_stage."},
            "install": {"type": "boolean", "description": "Also install Skill Shop skill into Hermes when staging."},
            "domain": {"type": "string", "description": "Domain name for create_pack."},
            "template": {"type": "string", "enum": ["json-extractor", "tool-controller", "code-builder", "readonly-ops", "custom"]},
            "triggers": {"type": "array", "items": {"type": "string"}, "description": "Trigger keywords for create_pack."},
            "allowed_tools": {"type": "array", "items": {"type": "string"}, "description": "Allowed tools for create_pack."},
            "examples": {
                "type": "array",
                "items": {"type": "object"},
                "description": "List of {user, assistant} examples for create_pack.",
            },
            "read_only": {"type": "boolean", "description": "Read-only flag for create_pack."},
            "enabled": {"type": "boolean", "description": "Toggle Shadow Mode on/off for shadow_toggle."},
            "filename": {"type": "string", "description": "Filename with extension for lsp_check."},
            "content": {"type": "string", "description": "Source code text for lsp_check."},
            "server_name": {"type": "string", "description": "Name of MCP server for mcp_introspect_to_pack."},
            "command": {"type": "string", "description": "Stdio command line to launch MCP server for mcp_introspect_to_pack."},
            "examples_trained": {"type": "integer", "description": "Number of trained examples for mark_verified."},
            "eval_pass_rate": {"type": "number", "description": "Verified evaluation pass rate in [0, 1] for mark_verified."},
            "dry_run": {"type": "boolean", "description": "If true on evaluate, check Gate 1 without invoking local model."},
        },
        "required": ["action"],
    },
}

LITTLEBIT_ARCHITECT = {
    "name": "littlebit_architect",
    "description": (
        "End-to-End Local Model Architect: tell it what you want a local model for, and it "
        "auto-picks the best base model for your hardware (RTX 3060 Ti / Galaxy S25 Ultra), "
        "searches the Hermes Skill Shop + Business Packs, explicitly asks whether to train on "
        "Focused goal only / Selected Parts of your Hermes / All of your Hermes, trains it on GPU, "
        "runs the real automated Eval & Red-Team ABSTAIN suite, graduates passing skills, and serves it live."
    ),
    "parameters": {
        "type": "object",
        "properties": {
            "action": {
                "type": "string",
                "enum": ["plan", "build", "status"],
                "description": "plan (pick model, search Skill Shop, present Focused/Parts/All scope options), build (train -> test -> graduate -> serve), or status (check background build jobs).",
            },
            "goal": {"type": "string", "description": "Plain-English description of what you want this local model to do."},
            "target_device": {"type": "string", "enum": ["linux", "s25_ultra"], "description": "Target hardware device (default: linux)."},
            "hermes_scope": {
                "type": "string",
                "enum": ["ask", "focused", "parts", "all"],
                "description": "What parts of your Hermes to train on: 'ask' (present options first), 'focused' (only this goal + chosen packs/Skill Shop), 'parts' (selected skills/packs + topic history), 'all' (full Hermes clone).",
            },
            "model_id": {"type": "string", "description": "Optional base model override (e.g. Qwen/Qwen3-0.6B, Qwen/Qwen3-1.7B, Qwen/Qwen3-4B)."},
            "mode": {"type": "string", "enum": ["lora_sft", "littlebit3_qat"], "description": "Optional training mode override."},
            "steps": {"type": "integer", "description": "Optional training steps override."},
            "selected_packs": {"type": "array", "items": {"type": "string"}, "description": "Business pack IDs to include."},
            "selected_skills": {"type": "array", "items": {"type": "string"}, "description": "Specific local Hermes skill IDs to include when hermes_scope='parts'."},
            "skill_shop_identifiers": {"type": "array", "items": {"type": "string"}, "description": "Hermes Skill Shop identifiers to stage directly into training."},
            "background": {"type": "boolean", "description": "Run build asynchronously in background (default: true)."},
            "auto_serve": {"type": "boolean", "description": "Auto-serve built GGUF on :11435 (default: true)."},
            "auto_eval": {"type": "boolean", "description": "Auto-run real eval & red-team ABSTAIN suite after serving (default: true)."},
        },
        "required": ["action"],
    },
}

LITTLEBIT_SWARM = {
    "name": "littlebit_swarm",
    "description": (
        "Swarm Studio — Run multiple custom specialized local models simultaneously on ONE device "
        "(RTX 3060 Ti 8GB VRAM / Galaxy S25 Ultra). Supports BOTH Option A (True Parallel Multi-Port "
        "Swarm on :11441+) AND Option B (Shared-Base Multi-LoRA Pool on :11440 with per-request "
        "LoRA adapter hot-swapping). Includes Security Ops, Business Ops, and Agency presets, live "
        "VRAM budget planning, and parallel fan-out dispatch with deterministic per-agent safety gates."
    ),
    "parameters": {
        "type": "object",
        "properties": {
            "action": {
                "type": "string",
                "enum": ["status", "presets", "plan", "assets", "start_multi_port", "start_shared_lora", "stop", "dispatch", "build_preset"],
                "description": "Swarm Studio operation.",
            },
            "preset_id": {
                "type": "string",
                "enum": ["security-ops", "business-ops", "agency-dev"],
                "description": "Turnkey swarm preset ID.",
            },
            "mode": {
                "type": "string",
                "enum": ["auto", "multi_port", "shared_base_lora"],
                "description": "Swarm execution mode: Option A (multi_port) or Option B (shared_base_lora).",
            },
            "target_device": {"type": "string", "enum": ["linux", "s25_ultra"]},
            "base_model_path": {"type": "string", "description": "Base GGUF path for Option B (start_shared_lora)."},
            "agents": {
                "type": "array",
                "items": {"type": "object"},
                "description": "List of agent specs ({role, model_path|lora_path, skill_id}) for start_multi_port or start_shared_lora.",
            },
            "prompt": {"type": "string", "description": "Prompt to fan out simultaneously across active swarm specialists (action='dispatch')."},
            "roles": {"type": "array", "items": {"type": "string"}, "description": "Optional subset of active roles for dispatch."},
            "steps_per_agent": {"type": "integer", "description": "Training steps per specialist for build_preset (default: 45)."},
        },
        "required": ["action"],
    },
}
