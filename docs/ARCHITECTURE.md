# Architecture — A LittleBit Of Hermes

## 1. Universal Dual-Dialect LittleBit Runtime (`runtime/`)
The open-source LittleBit ecosystem split into two incompatible GGUF metadata conventions:
- `GritHat/littlebit-runtime`: `littlebit.version = 1`, `lb_v2`, fused `lb_u`
- `GeniusDevam/littlebit-gguf`: `littlebit.format_version = 1|2`, `lb_g`, split `lb_u` + `lb_u_r`

Our patched `llama.cpp` b12257 engine loads **both** dialects transparently alongside standard `Q1_0`, `IQ1/IQ2`, `Q4_K_M`, `Qwen4` (`qwen4exp` + `qwen4` pre-tokenizer), `Qwen3.5`, `Gemma 4`, and `DeepSeek V4.1` GGUFs — and supports **per-tensor mixed dense + LittleBit layers** inside a single GGUF file.

## 2. LittleBit-3.5 Compression & Training Engine (`littlebit3/`)
1. **Dual-Side Activation & Sensitivity Weighted Joint-ITQ (`DAW-ITQ`):**
   Whiten weight matrices on both sides ($W_{rs} = \operatorname{diag}(r) W \operatorname{diag}(s)$) before truncated SVD + Joint-ITQ orthogonal rotation, then absorb $r^{-1}$ into existing FP32 `u1` and $s^{-1}$ into existing FP32 `v2`. Zero additional inference bytes or FLOPs.
2. **Dense-Skeleton + Sub-1-Bit Middle FFNs (`--skeleton-hybrid`):**
   Empirical per-block error sweeps show a steep U-shaped error curve (blocks `0..1` and the final ~15% of blocks carry up to 18× higher quantization error than middle layers). Keeping attention (`q/k/v/o`) and boundary blocks dense `Q4_K` while compressing middle FFNs (~65% of parameters) to sub-1-bit `DAW-ITQ` eliminates catastrophic collapse.
3. **2-Phase `Scale-First → Flip-Anneal` QAT + Sink-Free Normalized Hidden MSE:**
   - Phase A freezes binary signs `U, V` and aligns FP32 scales + unfrozen `RMSNorm` layers at 6× LR.
   - Phase B unfreezes `U, V` with progressively sharpened `SmoothSign` STE (`beta: 1.5 → 12.0`).
   - Teacher top-32 logits and strided hidden states (excluding token 0 attention sinks) are cached on CPU RAM before student initialization so training fits inside 8 GB VRAM with zero teacher/student overlap.

## 3. Abstain-First Reflex Engine & Workflow Crystallizer (`reflex/`)
- `reflex/competence.py` — Persistent `CompetenceLedger` tracking skill status (`untrained` → `learning` → `mastered`).
- `reflex/router.py` — 3-gate evaluator enforcing muscle-memory mastery, tool allowlist / read-only destructive blocking, anti-degeneration checks, and calibrated logprob confidence floors.
- `reflex/hotload.py` — Retroactive scanner for `~/.agents/skills/*/SKILL.md` + historical Hermes `state.db` turns, plus passive `post_llm_call` cloud-teacher capture (secret-scrubbed).
- `reflex/crystallizer.py` — Converts a completed end-to-end cloud workflow into a parameterized `SKILL.md` and multi-client `<plan>` micro-thinking training variations so skills generalize across new clients.
