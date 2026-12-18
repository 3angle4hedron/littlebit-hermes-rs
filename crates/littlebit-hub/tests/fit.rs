//! `hub/hardware.py: assess_model_fit` parity: the expected numbers were captured from the
//! Python function on the same synthetic device profiles.

use littlebit_hub::hardware::{assess_model_fit, DeviceProfile};

fn linux_device() -> DeviceProfile {
    DeviceProfile {
        id: "linux-host".into(),
        name: "test".into(),
        os_kind: "linux".into(),
        arch: "x86_64".into(),
        cpu_model: "cpu".into(),
        physical_cores: 8,
        logical_cores: 8,
        recommended_threads: 8,
        isa_flags: vec![],
        ram_total_mib: 32000,
        ram_available_mib: 15000,
        safe_ram_budget_mib: 12000,
        gpu_name: "gpu".into(),
        vram_total_mib: 8192,
        vram_free_mib: 8000,
        vulkan_available: true,
        storage_fast_gbps: 3.5,
        adb_connected: false,
        adb_serial: String::new(),
    }
}

#[allow(clippy::too_many_arguments)]
fn assert_fit(mb: u64, dev: &DeviceProfile, tier: &str, ngl: i64, kv: &str, ctx: i64, repack: bool, total: f64) {
    let fit = assess_model_fit(mb * 1024 * 1024, dev, false, 0.0, 4096);
    assert_eq!(fit["tier"], tier, "{fit}");
    assert_eq!(fit["recommended_flags"]["ngl"], ngl, "{fit}");
    assert_eq!(fit["recommended_flags"]["cache_type_k"], kv, "{fit}");
    assert_eq!(fit["recommended_flags"]["ctx"], ctx, "{fit}");
    assert_eq!(fit["recommended_flags"]["repack"], repack, "{fit}");
    assert_eq!(fit["est_total_mib"], total, "{fit}");
    assert_eq!(fit["size_mib"], mb as f64, "{fit}");
}

#[test]
fn linux_tiers_match_python() {
    let d = linux_device();
    // 400 MiB -> full_gpu
    assert_fit(400, &d, "full_gpu", 99, "f16", 4096, true, 584.0);
    // 6000 MiB -> full_gpu (fits under 7450 MiB VRAM budget after 550 headroom)
    assert_fit(6000, &d, "full_gpu", 99, "f16", 4096, true, 6664.0);
    // 14000 MiB -> hybrid_gpu_cpu, 18 layers in VRAM, Q4_0 KV because total > safe RAM
    assert_fit(14000, &d, "hybrid_gpu_cpu", 18, "q4_0", 4096, true, 15176.0);
    // 60000 MiB -> too_large, no repack, 2048 ctx
    assert_fit(60000, &d, "too_large", 0, "q4_0", 2048, false, 64120.0);
    let fit = assess_model_fit(60000 * 1024 * 1024, &d, false, 0.0, 4096);
    assert_eq!(fit["fits"], false);
}

#[test]
fn cpu_ram_tier_without_vulkan() {
    let mut d = linux_device();
    d.vulkan_available = false;
    // 2000 MiB model on CPU RAM: total 2408 <= 12000 safe budget.
    assert_fit(2000, &d, "cpu_ram", 0, "q8_0", 4096, true, 2408.0);
}

#[test]
fn phone_tiers_match_python() {
    let p = DeviceProfile {
        id: "s25-ultra".into(),
        name: "phone".into(),
        os_kind: "android".into(),
        arch: "arm64-v8a".into(),
        cpu_model: "snapdragon".into(),
        physical_cores: 8,
        logical_cores: 8,
        recommended_threads: 6,
        isa_flags: vec![],
        ram_total_mib: 12288,
        ram_available_mib: 7600,
        safe_ram_budget_mib: 6800,
        gpu_name: "adreno".into(),
        vram_total_mib: 6800,
        vram_free_mib: 6800,
        vulkan_available: true,
        storage_fast_gbps: 4.0,
        adb_connected: false,
        adb_serial: String::new(),
    };
    let tier = |mb: u64| assess_model_fit(mb * 1024 * 1024, &p, false, 0.0, 4096);
    assert_eq!(tier(2000)["tier"], "phone_fast");
    assert_eq!(tier(5000)["tier"], "phone_fit");
    assert_eq!(tier(5000)["recommended_flags"]["repack"], false);
    assert_eq!(tier(11000)["tier"], "phone_ufs_stream");
    assert_eq!(tier(11000)["recommended_flags"]["ctx"], 2048);
    assert_eq!(tier(20000)["tier"], "too_large");
    assert_eq!(tier(20000)["recommended_flags"]["ctx"], 1024);
}
