//! littlebit-hub — the Rust port of `hub/`: the mission-control HTTP API/server
//! (`web_server.py` core routes), the local llama-server lifecycle (`runtime_mgr.py`) and the
//! hardware profiler / launch auto-tuner (`hardware.py`).

pub mod hardware;
pub mod http;
pub mod multi;
pub mod runtime;

pub use hardware::{assess_model_fit, detect_all_devices, detect_linux_host, detect_s25_ultra, DeviceProfile};
pub use http::{serve, Hub};
pub use runtime::{get_server_status, spawn_seat_server, start_server, stop_server, StartOpts};

/// Python's `round(x)` (ties to even) for the launch-flag arithmetic.
pub fn round_half_even(x: f64) -> f64 {
    x.round_ties_even()
}
