# A LittleBit Of Hermes

**Build it once, make it a skill, do it forever for free.**

`A LittleBit Of Hermes` is an **Abstain-First local LLM runtime, GPU skill-distillation factory, and Hermes Agent plugin** that turns workflows you build once with cloud models into permanent, private, **$0/token local muscle memory** on desktop GPUs (8 GB VRAM) and flagship Android phones (Snapdragon 8 Elite).

> **Core Safety Guarantee — Abstain-First Competence Gate**
> Small local models fail in business when they hallucinate actions they never learned. Every local reflex passes 3 hard gates before executing:
> 1. **Muscle-Memory Gate:** If the requested skill isn't trained and eval-verified (`mastered`), the runtime **refuses to guess**, tells you plainly, and escalates to your primary model.
> 2. **Tool Schema & Safety Gate:** Emitted `<tool_call>` JSON must match an explicit per-skill tool allowlist; destructive mutations are blocked in read-only skills.
> 3. **Calibrated Confidence Gate:** Token logprobs from `llama-server` must clear `confidence_floor` and pass anti-degeneration checks.

---

## Why This Exists

| Problem | Traditional Ollama / Local LLM | **A LittleBit Of Hermes** |
|---|---|---|
| **Cost** | Cloud APIs charge forever on repeated tasks | **Build once with cloud → crystallize skill → run forever at $0/token** |
| **Hallucinated actions** | Small models guess blindly on unfamiliar tasks | **Abstain-First Gate refuses unlearned tasks & tells you honestly** |
| **Massive models on 8 GB VRAM** | Stock Q4 caps at ~8B–12B | **Dual-dialect LittleBit `Q1_0` + hybrid MoE (`Qwen4-35B-A3B` live in 6.2 GB VRAM!)** |
| **Cross-client generalization** | Raw chat logs only memorize one example | **Parameterized Workflow Crystallizer (`<plan>` micro-thinking + multi-client variations)** |
| **Continuous learning** | Static frozen weights | **Passive `post_llm_call` cloud capture + retroactive `~/.agents/skills` hot-loader** |
| **Supply-chain trust** | Unverified downloaded blobs | **Cryptographic REA (`inspect-model-artifact`) SHA-256 verification** |

---

## Architecture

```
                     ┌────────────────────────────────────────────────────────┐
                     │           Hermes Agent (Desktop / CLI / Skills)        │
                     │   8 Plugin Tools · /littlebit · post_llm_call Hook     │
                     └──────────────┬───────────────────────────┬─────────────┘
                                    │                           │
                   (Cloud / Primary Brain)          (Abstain-First Reflex Gate)
                                    │                           │
                                    ▼                           ▼
                   ┌────────────────────────┐   ┌─────────────────────────────┐
                   │  Workflow Crystallizer │   │   Competence Ledger + 3     │
                   │  + Passive Cloud Hook  │   │   Hard Safety Gates         │
                   │  • ~/.agents/skills    │   │   1. Skill Mastered?        │
                   │  • Scrubbed state.db   │   │   2. Tool Allowlist/Schema? │
                   │  • Multi-client <plan> │   │   3. Logprob Confidence OK? │
                   └───────────┬────────────┘   └───────┬─────────────┬───────┘
                               │                        │ PASS        │ FAIL
                               ▼                        ▼             ▼
                   ┌────────────────────────┐   ┌──────────────┐ ┌──────────────┐
                   │ LittleBit-3.5 GPU QAT  │   │ Execute Free │ │   ABSTAIN    │
                   │ • Dual-Side DAW-ITQ    │──▶│ Linux :11435 │ │ Tell User +  │
                   │ • Scale-First Anneal   │   │ S25   :11436 │ │ Escalate +   │
                   │ • Dense-Skeleton FFN   │   │ ($0 / token) │ │ Learn Fix    │
                   └────────────────────────┘   └──────────────┘ └──────────────┘
```

---

## Real-Silicon Benchmarks (Measured on Hardware)

### 1. LittleBit-3.5 Novel Compression & Single-8GB-GPU QAT (`NVIDIA RTX 3060 Ti 8 GB`)
| Method | Metric | Measured Result | Inference Overhead |
|---|---|---|---:|
| LittleBit-1 (`Dual-SVID`) | Salient output error (`2048×2048`, `0.55 bpw`) | `0.6097` (`cos 0.793`) | 0 bytes |
| LittleBit-2 (`Joint-ITQ`) | Salient output error (`2048×2048`, `0.55 bpw`) | `0.3779` (`cos 0.942`) | 0 bytes |
| LittleBit-3 (`Input AW-ITQ`) | Salient output error (`2048×2048`, `0.55 bpw`) | `0.2894` (`cos 0.969`) | 0 bytes |
| **LittleBit-3.5 (`Dual DAW-ITQ`)** | **Salient output error (`2048×2048`, `0.55 bpw`)** | **`0.2484` (`-34.3%` vs LB2 · `cos 0.980`)** | **0 bytes / 0 FLOPs** |
| **Scale-First + Sink-Free MSE (Full 0.55 bpw)** | Qwen3-0.6B CE PPL (32 steps, 42.2s, `3.59 GiB` VRAM) | `66,312 → 2,046.5` (**32.4× lower**) | Standard GGUF |
| **Dense-Skeleton Hybrid (`DAW-ITQ` FFNs)** | Qwen3-0.6B CE PPL (140 steps, 96.7s, `2.84 GiB` VRAM) | `1,778,763 → 44.88` (`229.7 MiB` GGUF) | **279.6 tok/s Vulkan** |

### 2. Inference Throughput (Patched Dual-Dialect `llama.cpp` b12257)
| Hardware | Model | Size | Prefill | Decode |
|---|---|---:|---:|---:|
| **Linux RTX 3060 Ti (Vulkan `-ngl 99`)** | `littlebit-qwen3-0.6b-q4_k.gguf` (`0.55 bpw`) | 125 MiB | **14,490 tok/s** | **227.5 tok/s** |
| **Linux RTX 3060 Ti (Vulkan `-ngl 99`)** | `qwen3-0.6b-lb35-skeleton-140` (Mixed `Q1_0+Q4_K`) | 230 MiB | **11,909 tok/s** | **279.6 tok/s** |
| **Linux Ryzen 9 3900X + RTX 3060 Ti Hybrid** | `Qwen4-35B-A3B-Uncensored-AD-Q4_K_M` (`--cpu-moe`) | 35.93 GiB | 1.71 tok/s (cold) | **3.70 tok/s** (`6.25 GiB` VRAM) |
| **Samsung Galaxy S25 Ultra (`SM-S938W`, 6T `i8mm`)** | `littlebit-qwen3-0.6b-q4_k.gguf` (`0.55 bpw`) | 125 MiB | **944.8 tok/s** | **160.8 tok/s** |

---

## 3-Command Quickstart

```bash
# 1. Start Mission Control (:11437) and Local OpenAI API (:11435)
bash start.sh

# 2. Run the automated test suite (Abstain-First gates, packs, crystallizer, secret scrubber)
make test

# 3. Open Mission Control in your browser or Hermes Desktop Preview Pane
#    http://127.0.0.1:11437
```

### Using Inside Hermes Agent (`a-littlebit-of-hermes`)
* Switch Hermes to your running local model: `/model qwen4-local` (or `/model s25-ultra`)
* Import all existing `~/.agents/skills` & session history: `/littlebit reflex ledger` or `littlebit_reflex(action="hotload_sync")`
* Crystallize a workflow into a reusable multi-client skill: `littlebit_reflex(action="crystallize", skill_id="client-website-builder", ...)`
* Train & auto-export on your GPU: `littlebit_train(action="train_littlebit3", model_id="Qwen/Qwen3-0.6B", skeleton_hybrid=True)`

---

## Included Business Skill Packs (`packs/`)
* **`website-builder`** — Parameterized multi-client responsive website scaffolding & targeted `<plan>` edits (abstains on payment/auth/compliance backends).
* **`support-triage`** — Ticket classification, SLA severity JSON, and mandatory escalation on legal/chargeback disputes.
* **`devops-ops`** — Strictly read-only log & service diagnostics (blocks destructive commands).
* **`sales-crm`** — Private on-prem call-notes-to-CRM BANT JSON extraction.
* **`hermes-coder`** — Schema-locked codebase search, file reads, and REA verification reflexes.

---

## Documentation
* [Architecture & LittleBit-3.5 Math](docs/ARCHITECTURE.md)
* [Business Deployment, ROI & Privacy](docs/BUSINESS.md)
* [Security & Abstain-First Safety Model](SECURITY.md)
* [Contributing](CONTRIBUTING.md)

## License
Apache-2.0 — see [LICENSE](LICENSE) and [NOTICE](NOTICE).
