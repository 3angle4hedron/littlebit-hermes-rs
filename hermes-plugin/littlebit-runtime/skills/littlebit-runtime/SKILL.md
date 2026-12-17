---
name: littlebit-runtime
description: "Use when running, downloading, compressing, or deploying local LittleBit/sub-1-bit & massive LLMs on Linux or Galaxy S25 Ultra."
version: 1.0.0
author: Hunter & ENI
license: Apache-2.0
platforms: [linux, android]
metadata:
  hermes:
    tags: [littlebit, littlebit-2, littlebit-3, local-llm, quantization, vulkan, android, s25-ultra, rea]
---

# LittleBit-3 Local LLM Runtime for Hermes

Run sub-1-bit **LittleBit / LittleBit-2 / LittleBit-3** (`0.1–1.0 bpw`), **Samsung NanoQuant**, **PrismML `Q1_0`**, and **massive ultra-low-bit / MoE GGUF models** (14B–32B–70B) natively on BOTH:
- **Linux Workstation**: AMD Ryzen 9 3900X (10 physical threads, AVX2/FMA) + **NVIDIA RTX 3060 Ti 8 GB VRAM (Vulkan `Q1_0`)** + 31 GB RAM
- **Samsung Galaxy S25 Ultra**: Snapdragon 8 Elite (8× Oryon `armv8.6-a+dotprod+fp16+i8mm`, 6 threads) + 12 GB LPDDR5X + UFS 4.0 (~4 GB/s) + optional Adreno 830 Vulkan

Project root: `$LITTLEBIT_ROOT` (defaults to the repository this skill ships inside).

## Architecture & Why Combining Hermes + LittleBit-3 Works

1. **Universal Dual-Dialect Patch (`llama.cpp` b12257)**:
   One binary seamlessly loads BOTH community LittleBit GGUF dialects (`littlebit.version=1` with `lb_v2`/fused-`lb_u` AND `littlebit.format_version=1|2` with `lb_g`/split-`lb_u_r`), plus standard/IQ1/IQ2/MoE/Q1_0 GGUFs.
2. **LittleBit-3 (`AW-ITQ` + Adaptive Spectral Mixed-Rank)**:
   - Activation-Weighted Joint-ITQ (`littlebit3/compressor.py`) measures per-channel RMS input salience on scrubbed Hermes session traces (`state.db`) and folds $s^{-1}$ directly into `lb_v2` (**0 extra bytes, 0 extra FLOPs**; measured **-23.4% lower activation error** vs LittleBit-2 at 0.55 bpw).
   - Adaptive Mixed-Rank protects attention & first/last blocks while crushing middle FFN layers (`gate/up/down`) to `0.15–0.35 bpw`.
3. **Hermes External Cortex + Speculative Decoding**:
   - Pair a tiny 125 MB LittleBit-2 0.6B draft model (`--draft-model`) with massive 14B–32B–70B target models for 2–3× lossless speedup.
   - Use Hermes's tools, memory, and skills as the external cortex so compressed models focus on orchestration rather than memorization.
   - Switch Hermes directly onto local models via the `littlebit` model provider (`http://127.0.0.1:11435/v1` Linux, `http://127.0.0.1:11436/v1` S25 Ultra ADB bridge).

## Plugin Tools (Preferred Workflow)

| Tool | Use |
|---|---|
| `littlebit_models` | `hardware` (probe Linux + S25 Ultra), `recommend` (ranked for `linux` or `s25_ultra`), `refresh` (force live HuggingFace sync), `search_hf` (search ANY HF model), `local` (list installed GGUFs) |
| `littlebit_download` | Download ANY HF repo (`org/repo` or `org/repo:file.gguf`) or URL; auto-converts SamsungLabs/LittleBit safetensors to GGUF, quantizes dense embedding/lm_head (`Q4_K`/`Q6_K`), and verifies with REA |
| `littlebit_server` | `start` (auto-tuned Vulkan `-ngl`, `-fa on`, `q8_0`/`q4_0` KV, optional `draft_model`), `stop`, `status`, `bench`, `start_hub_ui` (interactive Model Download Web Hub at `http://127.0.0.1:11437`) |
| `littlebit_compress` | `benchmark_compare` (LB1 vs LB2 vs LB3 on RTX 3060 Ti CUDA), `export_hermes_traces` (scrubbed `state.db` calibration JSONL), `compress` (quantize any HF CausalLM into LittleBit-3 AW-ITQ GGUF) |
| `littlebit_android` | `status`, `push_bins`, `bench`, `run`, `serve` (deploys ARM64 `armv8.6-a+dotprod+fp16+i8mm` runtime + model to Galaxy S25 Ultra over ADB and forwards port `11436` into Hermes) |
| `littlebit_verify_rea` | Run REA (`inspect-model-artifact`, `inspect-native-exports`, `inspect-elf-notes`) on any GGUF or compiled Linux/Android ELF binary |

## Fast Recipes

1. **Refresh & pick best massive model for RTX 3060 Ti or S25 Ultra**:
   Call `littlebit_models(action="recommend", device="linux", force_refresh=True)` or `device="s25_ultra"`.
2. **Download + auto-verify + serve with speculative decoding**:
   - `littlebit_download(source="unsloth/Qwen3-30B-A3B-GGUF:Qwen3-30B-A3B-UD-IQ1_S.gguf")`
   - `littlebit_server(action="start", model="Qwen3-30B-A3B-UD-IQ1_S", draft_model="littlebit-qwen3-0.6b-q4_k")`
   - Switch Hermes: `/model --provider littlebit`
3. **Run standalone or ADB-bridged on Samsung Galaxy S25 Ultra**:
   - ADB bridge: `littlebit_android(action="serve", model="<model>.gguf")` → serves on `http://127.0.0.1:11436/v1`.
   - Zero-PC offline in Termux: copy `$LITTLEBIT_ROOT/dist/android-s25-ultra/*` + `android-bundle/s25_termux_install.sh` to the phone.
4. **Compress any HuggingFace model into LittleBit-3 AW-ITQ on RTX 3060 Ti**:
   `littlebit_compress(action="compress", model_id="Qwen/Qwen3-0.6B", output_name="qwen3-0.6b-lb3", eff_bit=0.55, mixed_rank=True, use_hermes_traces=True)`
5. **Verify artifacts with REA**:
   Always run `littlebit_verify_rea` (resolves symlinks automatically) after rebuilding binaries or downloading unknown GGUFs to confirm architecture (`amd64` / `arm64`), exported C symbols, and genuine `littlebit.*` metadata.
