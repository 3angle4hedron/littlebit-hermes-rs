// Modified by the A LittleBit Of Hermes contributors, 2026 (Apache-2.0, see LICENSE):
//   thread count for homogeneous x86_64 SMT CPUs counts unique physical cores, and
//   the big-core threshold for heterogeneous CPUs is 70% of the fastest rather than
//   80%. Upstream: GritHat/littlebit-runtime. Provenance: docs/LICENSE-MAP.md.

#include "littlebit.h"
#include "internal.h"

#include "ggml-backend.h"

#include <algorithm>
#include <chrono>
#include <cstdio>
#include <fstream>
#include <mutex>
#include <thread>
#include <vector>

#ifndef LITTLEBIT_VERSION
#define LITTLEBIT_VERSION "0.0.0"
#endif

namespace {

thread_local std::string g_error;
thread_local std::string g_log_error; // first error line logged by llama.cpp or ggml on this thread

std::mutex       g_log_mutex;
littlebit_log_cb g_log_cb = [](int level, const char * text, void *) {
    if (level >= 3) {
        fputs(text, stderr);
    }
};
void * g_log_user = nullptr;

} // namespace

namespace littlebit_internal {

void log_forward(ggml_log_level level, const char * text, void *) {
    thread_local ggml_log_level last = GGML_LOG_LEVEL_INFO;
    if (level != GGML_LOG_LEVEL_CONT) {
        last = level;
    }
    if (last == GGML_LOG_LEVEL_ERROR && g_log_error.empty()) {
        g_log_error = text;
        while (!g_log_error.empty() && g_log_error.back() == '\n') {
            g_log_error.pop_back();
        }
    }
    std::lock_guard<std::mutex> lock(g_log_mutex);
    if (g_log_cb) {
        g_log_cb((int) last, text, g_log_user);
    }
}

void init() {
    static std::once_flag once;
    std::call_once(once, [] {
        ggml_log_set(log_forward, nullptr);
        ggml_backend_load_all();
    });
}

void set_error(const std::string & what) { g_error = what; }
std::string & log_error() { return g_log_error; }

double now_ms() {
    using namespace std::chrono;
    return duration<double, std::milli>(steady_clock::now().time_since_epoch()).count();
}

} // namespace littlebit_internal

extern "C" {

const char * littlebit_version(void)    { return LITTLEBIT_VERSION; }
const char * littlebit_last_error(void) { return g_error.c_str(); }

void littlebit_set_log(littlebit_log_cb cb, void * user) {
    std::lock_guard<std::mutex> lock(g_log_mutex);
    g_log_cb   = cb;
    g_log_user = user;
}

// one value per CPU, or nothing if the file is missing for some CPU
static std::vector<long> read_cpus(int32_t n, const char * file) {
    std::vector<long> res;
    for (int32_t i = 0; i < n; ++i) {
        std::ifstream f("/sys/devices/system/cpu/cpu" + std::to_string(i) + "/" + file);
        long v = 0;
        if (!(f >> v) || v <= 0) {
            return {};
        }
        res.push_back(v);
    }
    return res;
}

// Heterogeneous CPUs (phones, watches): cores within 70% of the fastest (catches Snapdragon 8 Elite's
// 2x Prime 4.47GHz + 6x Perf 3.53GHz Oryon cores while excluding slow efficiency cores).
// Homogeneous x86_64 SMT CPUs: count unique physical cores first so matmul threads never fight over hyperthreads.
int32_t littlebit_default_threads(void) {
    const int32_t n = std::max(1, (int32_t) std::thread::hardware_concurrency());
    for (const char * file : { "cpu_capacity", "cpufreq/cpuinfo_max_freq" }) {
        const std::vector<long> speed = read_cpus(n, file);
        if (speed.empty()) {
            continue;
        }
        const long top = *std::max_element(speed.begin(), speed.end());
        const int32_t big = (int32_t) std::count_if(speed.begin(), speed.end(), [top](long v) { return v * 10 >= top * 7; });
        if (big < n) {
            return big >= 8 ? big - 2 : big;
        }
    }
    // Count physical cores on Linux when all logical CPUs have identical capacity (e.g., x86_64 SMT)
    int32_t phys = 0;
    std::vector<long> seen;
    for (int32_t i = 0; i < n; ++i) {
        std::ifstream fpkg("/sys/devices/system/cpu/cpu" + std::to_string(i) + "/topology/physical_package_id");
        std::ifstream fcore("/sys/devices/system/cpu/cpu" + std::to_string(i) + "/topology/core_id");
        long pkg = 0, core = 0;
        if (fpkg >> pkg && fcore >> core) {
            const long key = (pkg << 16) ^ core;
            if (std::find(seen.begin(), seen.end(), key) == seen.end()) {
                seen.push_back(key);
                ++phys;
            }
        }
    }
    const int32_t base = (phys > 0 && phys < n) ? phys : n;
    return base >= 8 ? base - 2 : base >= 4 ? base - 1 : base;
}

} // extern "C"
