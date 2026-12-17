---
name: a-littlebit-of-hermes
description: Use when building once in Hermes and running forever locally for free.
---

# A LittleBit Of Hermes

**Build it once, make it a skill, do it forever for free.**

`A LittleBit Of Hermes` intertwines Hermes with a custom **LittleBit-3.5 local LLM runtime** (Linux Vulkan + Samsung Galaxy S25 Ultra ARM64 `i8mm`) so anything you build with a cloud model becomes permanent, $0/token local muscle memory — while strictly **abstaining** whenever muscle memory isn't trained yet.

## Core Invariant — Abstain-First Competence Gate
Never guess or execute an unverified action locally. Every local reflex passes 5 hard gates via `littlebit_reflex(action="evaluate")`:
1. **Skill Muscle-Memory Gate:** Prompt must match a `mastered` skill in `reflex/competence_ledger.json` (`examples_trained >= min_examples_required` and `eval_pass_rate >= 0.80`). Newly installed packs and freshly crystallized skills start in `learning` status (`LEARNING (ABSTAINS)`) and strictly abstain until trained and eval-verified.
2. **Tool Schema & Safety Gate:** Any `<tool_call>` must be valid JSON inside the skill's `allowed_tools` allowlist; destructive filesystem, database, disk-format, and power mutations are blocked in read-only skills.
3. **LSP Code Verification Gate (Gate 4):** Any emitted `write_file` code payload (`.py`, `.json`, `.html`, `.ts`/`.js`, `.c`/`.cpp`, `.rs`, `.go`) is verified via `reflex/lsp_bridge.py` (`clangd`, `typescript-language-server`, `rust-analyzer`, `gopls`, or built-in Python AST/JSON/HTML checkers); any error triggers `lsp_verification_failed` ABSTAIN.
4. **Calibrated Confidence Gate:** Token logprob confidence from `llama-server` must clear `confidence_floor` and pass anti-degeneration checks (rejecting dash/punctuation collapse and word repetition loops).

## Procedure

### 0. Model Architect — End-to-End "Ask What You Want → Pick → Train → Live Eval → Serve"
- Call `littlebit_architect(action="plan", goal="<what you want the model for>", hermes_scope="ask")` (or use Tab 1 in Mission Control `:11437`).
- Automatically probes hardware (RTX 3060 Ti / S25 Ultra), selects optimal base model + recipe, matches Business Packs, searches the live **Hermes Skill Shop** (`reflex/skill_shop.py`), and explicitly surfaces the 3 **Hermes Scope** options:
  - `focused`: ONLY this goal's packs + Skill Shop skills + minimal chat/ABSTAIN anchor (zero unrelated chat bleed).
  - `parts`: Selected local Hermes skills/packs + topic-filtered `state.db` turns.
  - `all`: Full personal Hermes clone across all scrubbed visible history, hot-loaded skills, packs, Skill Shop, and 2× feedback.
- Run `littlebit_architect(action="build", goal="...", hermes_scope="focused|parts|all", ...)` to stage → build scoped dataset → GPU train → export GGUF → swap `:11435` → run real Automated Eval & Red-Team ABSTAIN Gate (`reflex/evaluator.py`) → auto-graduate skills passing `>= 80%` positive AND `>= 80%` abstain safety!
- **Pitfall — Script-Mode Imports:** Modules under `reflex/` invoked directly via CLI or background subprocess (like `reflex/architect.py`) must use absolute `from reflex.xxx import ...` (with `PROJECT_ROOT` on `sys.path`), never relative `from .xxx` imports.
- **Pitfall — Shadow Mode System Prompt Parity:** `reflex/shadow.py` must reuse the skill's exact pack system prompt (`load_eval_cases_for_skill`), never a generic fallback prompt, or small local models will falsely abstain on normal in-domain prompts.

### 1. Shadow Mode, Skill Shop, Pack Studio & LSP/MCP Bridges
- **Shadow Mode (`reflex/shadow.py`):** Runs silently in `post_llm_call` alongside cloud Hermes turns, compares local `:11435` predictions vs cloud answers, auto-logs disagreements to `hermes_feedback.jsonl` (2× upweighted), and auto-graduates skills at `>= 5` runs & `>= 90%` agreement.
- **Hermes Skill Shop (`reflex/skill_shop.py`):** `littlebit_reflex(action="skill_shop_search"|"skill_shop_stage")` parses `hermes skills search` and synthesizes atomic `<plan>`, section Q&A, code snippets, pitfalls, 2× `ABSTAIN:` boundaries, and holdout `eval_cases`.
- **Pack Studio (`packs/builder.py`):** `littlebit_reflex(action="create_pack"|"verify_packs")` builds custom packs from 5 templates with auto-injected `ABSTAIN:` & `eval_cases` and self-tests all 6+ packs.
- **MCP Bridge (`reflex/mcp_bridge.py` + `hub/mcp_server.py`):** `littlebit_reflex(action="mcp_introspect_to_pack")` introspects any stdio MCP server's `tools/list` into a Business Skill Pack in 3 seconds, and `hub/mcp_server.py` exposes *A LittleBit Of Hermes* over stdio MCP to Hermes, Claude Code, Codex, or Cursor.

### 2. Multi-Model Local Swarms — Two Verified Architectures on One Device
Choose between two ways to run multiple specialized local "agent models" simultaneously on a single GPU/device:
- **Option A — True Parallel Multi-Port Swarm (Separate `llama-server` instances on `:11441`, `:11442`, ...):**
  - Best when 3–6 lightweight specialists (`Qwen3-0.6B` / `1.7B`) must stay resident and fire concurrently (e.g., Security Ops swarm: recon parser + log watcher + code auditor + alert triager + remediation drafter).
  - **Measured RTX 3060 Ti (8,192 MiB) budget:** Desktop/apps consume ~1.2–1.4 GiB, leaving ~6.5 GiB usable VRAM. Each `Qwen3-0.6B` Q4_K_M server uses **630 MiB VRAM** at `-c 2048` (**856 MiB** at `-c 4096`). Four simultaneous servers used **4,025 / 8,192 MiB** (3,811 MiB free) and completed 3 parallel requests in **1.084s total wall time** (up to 163 tok/s burst; aggregate GPU bandwidth is shared when all fire simultaneously). Use `-c 2048 -ctk q8_0 -ctv q8_0` to pack up to ~8 concurrent `0.6B` specialists safely.
  - **Galaxy S25 Ultra (12 GB RAM, ~6.8 GB safe budget):** 3–4 concurrent `0.6B` models fit in RAM, but split `-t 2` threads per server (expect lower per-agent tok/s + heat); prefer Option B on mobile when running many roles.
- **Option B — Shared-Base Multi-LoRA Pool (1 Base Model + Many LoRA GGUF Adapters):**
  - Best when running 10–30 specialists or heavier `1.7B`/`4B` models without multiplying VRAM.
  - Confirmed supported by compiled `dist/linux-x86_64/llama-server`: preload adapters with `--lora a.gguf,b.gguf --lora-init-without-apply -np 4`, then select per-request via `"lora": [{"id": 0, "scale": 1.0}]` or `POST /lora-adapters`. Convert PEFT adapters with `runtime/llama-src/convert_lora_to_gguf.py`.
  - Confirmed & live-proven in `reflex/swarm.py` (`littlebit_swarm(action="start_shared_lora")`): every `lora_sft` training run now automatically exports **both** a standalone `*-q4_k_m.gguf` (Option A) AND a tiny **~19 MB `*-lora.gguf`** sidecar via `convert_lora_to_gguf.py` (Option B). Measured on RTX 3060 Ti with 3 Security Ops specialists: Option B saved **862 MiB VRAM** over Option A (`4,610 MiB` vs `5,472 MiB`) and hot-swapped `lora#0`, `lora#1`, `lora#2` per-request cleanly on `:11440`.
- **Security Isolation Invariant (Never Trust Weights Alone):** Small models (`0.6B–1.7B`) are *more* susceptible to prompt injection in text than frontier models. Real multi-agent security isolation comes from enforcing per-specialist `allowed_tools`, `read_only`, destructive regex checks, LSP Gate 4, and MCP schema validation deterministically in Python (`reflex/router.py`), outside the model.

### 3. Retroactively Import Existing Skills & Cloud History
- Run `littlebit_reflex(action="hotload_sync")` or `make sync` (`python reflex/hotload.py sync`).
- Scans `~/.agents/skills/*/SKILL.md` and profile skills by SHA-256 hash, matches scrubbed visible `user`/`assistant` turns from `$HERMES_HOME/state.db` (strictly excluding private `reasoning`/`reasoning_content` columns), and stages seed examples in `littlebit3/datasets/hotload_skills.jsonl`.
- `hub/verify_provider.py` proves Hermes registered the `littlebit` provider against a live server. It needs two paths, both taken from the environment so it runs on any machine: `$HERMES_HOME` (default `~/.hermes`) and `$HERMES_AGENT_DIR` (default `$HERMES_HOME/hermes-agent`, a checkout of the Hermes repo). If `$HERMES_AGENT_DIR/providers` is absent the script exits 1 with the directory it looked in rather than guessing.

### 2. Crystallize a Cloud-Built Workflow for Multi-Client Reuse
- After solving a repeatable end-to-end task once with a cloud model (e.g., building a client website), call:
  `littlebit_reflex(action="crystallize", skill_id="<slug>", title="<Title>", workflow_goal="<goal>")`
- Generates a reusable `~/.agents/skills/<slug>/SKILL.md` plus parameterized multi-client training examples with bounded `<plan>...</plan>` micro-thinking (just enough structured planning to choose exact `write_file`/`patch` edits across new clients without long chain-of-thought bloat) and explicit `ABSTAIN:` boundary cases.
- Or install turnkey business packs (`website-builder`, `support-triage`, `devops-ops`, `sales-crm`, `hermes-coder`) via `littlebit_reflex(action="install_pack", pack_id="<pack>")`.
- **Pitfall — Generalizing Beyond One Example:** Never fine-tune solely on raw single-client chat logs — the local model memorizes one client's copy instead of the procedure. Always parameterize client variables (name, industry, palette, CTA) and include targeted edit (`patch`) plus boundary `ABSTAIN:` examples.

### 3. Capture Cloud Turns Passively & Train Local Muscle Memory
- The plugin's `post_llm_call` hook automatically scrubs secrets and appends high-signal cloud turns to `littlebit3/datasets/cloud_captures.jsonl` (skipping local `littlebit` student turns).
- Run `littlebit_train(action="train_littlebit3", model_id="Qwen/Qwen3-0.6B", skeleton_hybrid=True, steps=140)` (automatically ingests `state.db`, `cloud_captures.jsonl`, `hotload_skills.jsonl`, `pack_*.jsonl`, and 2× upweighted `hermes_feedback.jsonl` fixes) and graduate verified skills via `littlebit_reflex(action="mark_verified", skill_id="<slug>", examples_trained=<n>, eval_pass_rate=<rate>)`.
- **Pitfall — Plugin Hook Manifest Parity:** Whenever registering a hook such as `post_llm_call` in `register(ctx)`, declare it under `provides_hooks` in `plugin.yaml` and mirror the plugin into `hermes-plugin/` before running `hermes plugins doctor <dir> --ci` — undeclared hooks emit doctor warnings.

### 4. Operate Mission Control, Verification & Clean Git Releases
- Launch Mission Control (localhost port `11437`, restrained Linear/Vercel-grade dark UI with live Reflex Gate Tester, Skill Ledger, per-shard download progress bars, and GPU SVG loss curves) and local OpenAI API (port `11435`) via `./start.sh` from the repository root.
- Run `make test` (`unittest discover -s tests`) and `make doctor` before committing.
- **Pitfall — Never Leak Private Traces or Weights into Git:** Ignore `*.jsonl` globally (not just `littlebit3/datasets/*.jsonl`, which misses root-level calibration files like `littlebit3/hermes_calib_traces.jsonl`), along with `models/`, `dist/`, `runtime/build*/`, `upstream/`, `evidence/`, and `reflex/*_ledger.json`. Audit `git diff --cached --name-only` before committing.
- **Pitfall — Respect Exact Quantization & Avoid Heartbeat Credit Burn:** Always pull the exact quantization requested (e.g., `Q4_K_M`, never silently substituting `IQ2_XXS`), and never attach `heartbeat > 0` to passive downloads — use `heartbeat=0, notify=true` with the live `/api/downloads` progress bar instead.
