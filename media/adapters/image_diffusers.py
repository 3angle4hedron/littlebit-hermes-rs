"""Text-to-image through diffusers — the first real generator of the media layer.

Runs inside the interpreter named by `LITTLEBIT_MEDIA_PYTHON` (it needs torch and
diffusers; the console's python must never import them). The PNG lands at
`<media dir>/outputs/<job id>.png`, with a sidecar JSON holding the exact prompt,
seed, step count and the measured peak VRAM — the same provenance the benchmark
captures keep.

Defaults come from the manifest row; params override them: prompt, steps,
guidance, width, height, seed, repo.
"""
from __future__ import annotations

import json
import os
import time

from .. import jobs


def run(job: dict, report) -> None:
    import torch
    import diffusers
    from diffusers import AutoPipelineForText2Image

    params = job.get("params") or {}
    prompt = (job.get("prompt") or "").strip()
    if not prompt:
        raise ValueError("empty prompt")
    repo = params.get("repo") or job.get("repo") or "stabilityai/sd-turbo"
    cuda = torch.cuda.is_available()
    steps = int(params.get("steps") or 1)
    guidance = float(params.get("guidance", 0.0))
    width = int(params.get("width") or 512)
    height = int(params.get("height") or 512)
    seed = params.get("seed")
    seed = int(seed) if seed is not None else int.from_bytes(os.urandom(4), "big") % (2**31 - 1)

    report(phase="loading", seed=seed)
    load_t0 = time.time()
    kwargs = {"torch_dtype": torch.float16 if cuda else torch.float32}
    if cuda:
        kwargs["variant"] = "fp16"
    pipe = AutoPipelineForText2Image.from_pretrained(repo, **kwargs)
    pipe.set_progress_bar_config(disable=True)
    if cuda:
        pipe.to("cuda")
    load_s = time.time() - load_t0

    generator = torch.Generator(device="cuda" if cuda else "cpu").manual_seed(seed)
    if cuda:
        torch.cuda.reset_peak_memory_stats()
    report(phase="generating")
    gen_t0 = time.time()
    image = pipe(
        prompt=prompt, num_inference_steps=steps, guidance_scale=guidance,
        width=width, height=height, generator=generator,
    ).images[0]
    gen_s = time.time() - gen_t0
    peak = round(torch.cuda.max_memory_allocated() / 2**20) if cuda else 0

    out_dir = jobs.outputs_dir()
    out_dir.mkdir(parents=True, exist_ok=True)
    out = out_dir / (job["id"] + ".png")
    image.save(out)
    sidecar = {
        "entry": job["entry"], "repo": repo, "prompt": prompt,
        "params": {"steps": steps, "guidance": guidance, "width": width,
                   "height": height, "seed": seed},
        "cuda": cuda,
        "load_seconds": round(load_s, 2),
        "generate_seconds": round(gen_s, 2),
        "vram_peak_mib": peak,
        "torch": torch.__version__,
        "diffusers": diffusers.__version__,
        "image_bytes": out.stat().st_size,
    }
    (out_dir / (job["id"] + ".json")).write_text(json.dumps(sidecar, indent=2), encoding="utf-8")
    report(phase="saved", output=str(out), vram_peak_mib=peak,
           load_seconds=round(load_s, 2), generate_seconds=round(gen_s, 2))
