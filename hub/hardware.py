#!/usr/bin/env python3
"""Hardware profiler, LittleBit/GGUF memory calculator, and optimal launch auto-tuner.

Supports both:
  - Local Linux workstation (CPU cores/AVX2, live RAM, NVIDIA VRAM + Vulkan)
  - Samsung Galaxy S25 Ultra (Snapdragon 8 Elite 8x Oryon armv8.6-a+i8mm, 12GB LPDDR5X,
    UFS 4.0 ~4GB/s, Adreno 830 Vulkan — enriched via live adb probe when connected)
"""
from __future__ import annotations

import os
import platform
import re
import shutil
import subprocess
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any


@dataclass
class DeviceProfile:
    id: str
    name: str
    os_kind: str              # "linux" | "android"
    arch: str                 # "x86_64" | "arm64-v8a"
    cpu_model: str
    physical_cores: int
    logical_cores: int
    recommended_threads: int
    isa_flags: list[str]
    ram_total_mib: int
    ram_available_mib: int
    safe_ram_budget_mib: int
    gpu_name: str
    vram_total_mib: int
    vram_free_mib: int
    vulkan_available: bool
    storage_fast_gbps: float  # NVMe or UFS 4.0 sequential read GB/s
    adb_connected: bool = False
    adb_serial: str = ""

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def _count_linux_physical_cores() -> tuple[int, int]:
    logical = os.cpu_count() or 4
    seen: set[tuple[int, int]] = set()
    for i in range(logical):
        pkg_p = Path(f"/sys/devices/system/cpu/cpu{i}/topology/physical_package_id")
        core_p = Path(f"/sys/devices/system/cpu/cpu{i}/topology/core_id")
        try:
            pkg = int(pkg_p.read_text().strip())
            core = int(core_p.read_text().strip())
            seen.add((pkg, core))
        except Exception:
            pass
    phys = len(seen) if seen else logical
    return phys, logical


def _read_linux_cpu_info() -> tuple[str, list[str]]:
    model = platform.processor() or "x86_64 CPU"
    flags: list[str] = []
    try:
        txt = Path("/proc/cpuinfo").read_text(errors="ignore")
        for line in txt.splitlines():
            if line.startswith("model name") and ":" in line:
                model = line.split(":", 1)[1].strip()
            elif line.startswith("flags") and ":" in line:
                raw = set(line.split(":", 1)[1].split())
                for want in ("avx512f", "avx2", "fma", "f16c", "bmi2", "popcnt", "neon", "asimddp", "i8mm"):
                    if want in raw:
                        flags.append(want)
                break
    except Exception:
        pass
    return model, flags


def _read_linux_mem_mib() -> tuple[int, int]:
    total = avail = 0
    try:
        for line in Path("/proc/meminfo").read_text().splitlines():
            if line.startswith("MemTotal:"):
                total = int(line.split()[1]) // 1024
            elif line.startswith("MemAvailable:"):
                avail = int(line.split()[1]) // 1024
    except Exception:
        pass
    return total, avail


def _probe_nvidia_gpu() -> tuple[str, int, int]:
    if not shutil.which("nvidia-smi"):
        return "", 0, 0
    try:
        out = subprocess.check_output(
            ["nvidia-smi", "--query-gpu=name,memory.total,memory.free", "--format=csv,noheader,nounits"],
            text=True,
            timeout=4,
            stderr=subprocess.DEVNULL,
        ).strip()
        if out:
            first = out.splitlines()[0].split(",")
            return first[0].strip(), int(float(first[1].strip())), int(float(first[2].strip()))
    except Exception:
        pass
    return "", 0, 0


def _probe_vulkan() -> bool:
    if Path("/usr/lib/x86_64-linux-gnu/libvulkan.so.1").exists():
        return True
    return shutil.which("vulkaninfo") is not None


def detect_linux_host() -> DeviceProfile:
    phys, logical = _count_linux_physical_cores()
    cpu_model, flags = _read_linux_cpu_info()
    ram_total, ram_avail = _read_linux_mem_mib()
    gpu_name, vram_total, vram_free = _probe_nvidia_gpu()
    vulkan = _probe_vulkan()
    rec_threads = max(1, phys - 2 if phys >= 8 else (phys - 1 if phys >= 4 else phys))
    safe_ram = max(2048, int(ram_avail * 0.80))
    return DeviceProfile(
        id="linux-host",
        name=f"Linux Workstation ({gpu_name or cpu_model})",
        os_kind="linux",
        arch=platform.machine(),
        cpu_model=cpu_model,
        physical_cores=phys,
        logical_cores=logical,
        recommended_threads=rec_threads,
        isa_flags=flags,
        ram_total_mib=ram_total,
        ram_available_mib=ram_avail,
        safe_ram_budget_mib=safe_ram,
        gpu_name=gpu_name,
        vram_total_mib=vram_total,
        vram_free_mib=vram_free,
        vulkan_available=vulkan,
        storage_fast_gbps=3.5,
    )


def detect_s25_ultra(probe_adb: bool = True) -> DeviceProfile:
    """Samsung Galaxy S25 Ultra profile (Snapdragon 8 Elite / Oryon, 12GB LPDDR5X, UFS 4.0).

    If an Android device is attached via adb, enriches RAM/serial/model live.
    """
    profile = DeviceProfile(
        id="s25-ultra",
        name="Samsung Galaxy S25 Ultra (Snapdragon 8 Elite)",
        os_kind="android",
        arch="arm64-v8a",
        cpu_model="Qualcomm Snapdragon 8 Elite (2x4.47GHz + 6x3.53GHz Oryon)",
        physical_cores=8,
        logical_cores=8,
        recommended_threads=6,
        isa_flags=["armv8.6-a", "neon", "dotprod", "fp16", "i8mm"],
        ram_total_mib=12288,
        ram_available_mib=7600,
        safe_ram_budget_mib=6800,
        gpu_name="Qualcomm Adreno 830 (Vulkan 1.3)",
        vram_total_mib=6800,   # unified LPDDR5X
        vram_free_mib=6800,
        vulkan_available=True,
        storage_fast_gbps=4.0,  # UFS 4.0
        adb_connected=False,
        adb_serial="",
    )
    if not probe_adb or not shutil.which("adb"):
        return profile
    try:
        out = subprocess.check_output(["adb", "devices"], text=True, timeout=3, stderr=subprocess.DEVNULL)
        serials = []
        for line in out.splitlines()[1:]:
            parts = line.strip().split()
            if len(parts) >= 2 and parts[1] == "device":
                serials.append(parts[0])
        if not serials:
            return profile
        serial = serials[0]
        profile.adb_connected = True
        profile.adb_serial = serial
        model_name = subprocess.check_output(
            ["adb", "-s", serial, "shell", "getprop", "ro.product.model"],
            text=True, timeout=3, stderr=subprocess.DEVNULL
        ).strip()
        if model_name:
            profile.name = f"Android ADB ({model_name})"
        meminfo = subprocess.check_output(
            ["adb", "-s", serial, "shell", "grep -E 'MemTotal|MemAvailable' /proc/meminfo"],
            text=True, timeout=3, stderr=subprocess.DEVNULL
        )
        for line in meminfo.splitlines():
            m = re.match(r"MemTotal:\s+(\d+)", line)
            if m:
                profile.ram_total_mib = int(m.group(1)) // 1024
            m2 = re.match(r"MemAvailable:\s+(\d+)", line)
            if m2:
                profile.ram_available_mib = int(m2.group(1)) // 1024
                profile.safe_ram_budget_mib = max(1536, int(profile.ram_available_mib * 0.80))
    except Exception:
        pass
    return profile


def assess_model_fit(file_size_bytes: int, device: DeviceProfile, *, is_littlebit: bool = False,
                     params_b: float = 0.0, ctx: int = 4096) -> dict[str, Any]:
    """Classify how well a model fits on a target device and compute optimal launch flags."""
    size_mib = file_size_bytes / (1024 * 1024)
    # Approximate Q8_0 KV cache + compute buffer overhead (scales mildly with model size)
    est_kv_mib = max(64.0, (params_b or max(1.0, size_mib / 500.0)) * (ctx / 4096.0) * 32.0)
    est_compute_mib = 280.0 if size_mib > 1000 else 120.0
    total_mib = size_mib + est_kv_mib + est_compute_mib

    if device.os_kind == "linux":
        vram_budget = max(0, device.vram_free_mib - 550)  # leave display/desktop headroom
        if device.vulkan_available and total_mib <= vram_budget:
            tier = "full_gpu"
            label = "Fits 100% in RTX VRAM (blazing fast)"
            ngl = 99
            kv_type = "q8_0"
            use_ctx = min(ctx, 8192)
            repack = True
        elif device.vulkan_available and vram_budget >= 2048 and total_mib <= (vram_budget + device.safe_ram_budget_mib):
            tier = "hybrid_gpu_cpu"
            frac = min(0.90, max(0.15, (vram_budget - est_compute_mib) / max(size_mib, 1.0)))
            est_layers = int(round(frac * (80 if params_b >= 60 else 48 if params_b >= 25 else 36)))
            ngl = max(1, est_layers)
            label = f"Hybrid Vulkan GPU (~{ngl} layers in VRAM) + AVX2 RAM"
            kv_type = "q8_0" if total_mib < device.safe_ram_budget_mib else "q4_0"
            use_ctx = min(ctx, 4096)
            repack = True
        elif total_mib <= device.safe_ram_budget_mib:
            tier = "cpu_ram"
            label = "Fits in System RAM (AVX2 CPU)"
            ngl = 0
            kv_type = "q8_0"
            use_ctx = min(ctx, 4096)
            repack = True
        elif size_mib <= device.ram_total_mib * 1.6:
            tier = "mmap_stream"
            label = "Large model — NVMe mmap streaming (--no-repack)"
            ngl = max(0, int((vram_budget / max(size_mib, 1.0)) * 40)) if device.vulkan_available and vram_budget > 2048 else 0
            kv_type = "q4_0"
            use_ctx = 2048
            repack = False
        else:
            tier = "too_large"
            label = "Exceeds comfortable memory budget"
            ngl = 0
            kv_type = "q4_0"
            use_ctx = 2048
            repack = False
    else:
        # Samsung Galaxy S25 Ultra (12GB LPDDR5X unified, UFS 4.0 ~4GB/s, 8x Oryon i8mm)
        if total_mib <= device.safe_ram_budget_mib * 0.65:
            tier = "phone_fast"
            label = "S25 Ultra Fast Resident (mmap + i8mm repack)"
            ngl = 0
            kv_type = "q8_0"
            use_ctx = min(ctx, 4096)
            repack = True
        elif total_mib <= device.safe_ram_budget_mib:
            tier = "phone_fit"
            label = "S25 Ultra Memory-Safe (--no-repack, Q8_0 KV)"
            ngl = 0
            kv_type = "q8_0"
            use_ctx = min(ctx, 4096)
            repack = False
        elif size_mib <= device.ram_total_mib * 0.95:
            tier = "phone_ufs_stream"
            label = "S25 Ultra Massive UFS 4.0 Stream (--mmap --no-repack, Q4_0 KV)"
            ngl = 0
            kv_type = "q4_0"
            use_ctx = 2048
            repack = False
        else:
            tier = "too_large"
            label = "Too large for 12GB phone RAM"
            ngl = 0
            kv_type = "q4_0"
            use_ctx = 1024
            repack = False

    return {
        "fits": tier != "too_large",
        "tier": tier,
        "label": label,
        "size_mib": round(size_mib, 1),
        "est_total_mib": round(total_mib, 1),
        "recommended_flags": {
            "ngl": ngl,
            "threads": device.recommended_threads,
            "ctx": use_ctx,
            "cache_type_k": kv_type,
            "cache_type_v": kv_type,
            "flash_attn": True,
            "mmap": True,
            "repack": repack,
        },
        "is_littlebit": is_littlebit,
    }


def detect_all_devices(probe_adb: bool = True) -> dict[str, dict[str, Any]]:
    return {
        "linux": detect_linux_host().to_dict(),
        "s25_ultra": detect_s25_ultra(probe_adb=probe_adb).to_dict(),
    }


if __name__ == "__main__":
    import json
    print(json.dumps(detect_all_devices(), indent=2))
