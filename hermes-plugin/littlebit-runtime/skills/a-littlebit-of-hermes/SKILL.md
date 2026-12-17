---
name: a-littlebit-of-hermes
description: Use when building once in Hermes and running forever locally for free.
---

# A LittleBit Of Hermes

**Build it once, make it a skill, do it forever for free.**

Intertwines Hermes with our LittleBit-3.5 local LLM runtime (Linux Vulkan + Galaxy S25 Ultra ARM64 `i8mm`) and enforces an **Abstain-First Competence Gate**: if local muscle memory is missing, untrained, or low-confidence, it refuses to guess and escalates cleanly.

## Key Actions
- `littlebit_reflex(action="hotload_sync")` — import all existing `~/.agents/skills/*/SKILL.md` + historical Hermes sessions
- `littlebit_reflex(action="crystallize", skill_id="...", title="...", workflow_goal="...")` — turn any cloud-built end-to-end workflow into a parameterized multi-client skill with bounded `<plan>` editing
- `littlebit_reflex(action="install_pack", pack_id="website-builder")` — install turnkey business packs (`website-builder`, `support-triage`, `devops-ops`, `sales-crm`, `hermes-coder`)
- `littlebit_reflex(action="evaluate", prompt="...")` — run all 3 Abstain-First safety gates
- `littlebit_train(action="train_littlebit3", model_id="Qwen/Qwen3-0.6B", skeleton_hybrid=True)` — distill into a fast local GGUF
