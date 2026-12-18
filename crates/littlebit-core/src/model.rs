//! Tiny-model sizing estimates for compound packs.
//!
//! These are arithmetic estimates, not benchmarks. Token counts use the usual ~4 characters
//! per token heuristic for English/JSON text; GGUF sizes compute `params * bits / 8` plus a
//! 10% overhead for metadata, tokenizer and higher-precision embedding/norm tensors. Real
//! files vary with the tokenizer, architecture, KV cache settings and the specific quantizer
//! recipe (for example Q4_K_M is not exactly 4.0 bits per weight). Treat the table as a
//! budget guide and measure the trained artifact.

/// Candidate tiny-model parameter counts, in billions, shown in `compound quant-estimate`.
pub const CANDIDATE_PARAMS_B: &[f64] = &[0.5, 1.0, 1.5, 3.0];

/// Heuristic token estimate: ceil(characters / 4). Zero for empty text.
pub fn estimate_tokens(text: &str) -> usize {
    let chars = text.chars().count();
    if chars == 0 {
        0
    } else {
        chars.div_ceil(4)
    }
}

/// Estimated GGUF size in MB (MiB) for `params_b` billion parameters at `bits` bits per weight.
/// Weights plus a 10% overhead factor. Labelled an estimate everywhere it is used.
pub fn gguf_estimate_mb(params_b: f64, bits: f64) -> f64 {
    let weight_bytes = params_b * 1_000_000_000.0 * (bits / 8.0);
    let total_bytes = weight_bytes * 1.10;
    round_1(total_bytes / (1024.0 * 1024.0))
}

/// Parameters in billions rendered for a human table (`0.5B`, `1B`, ...).
pub fn format_params_b(params_b: f64) -> String {
    if (params_b - params_b.round()).abs() < 1e-9 {
        format!("{}B", params_b.round() as i64)
    } else {
        format!("{params_b}B")
    }
}

fn round_1(x: f64) -> f64 {
    (x * 10.0).round() / 10.0
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn token_estimate_is_chars_over_four_rounded_up() {
        assert_eq!(estimate_tokens(""), 0);
        assert_eq!(estimate_tokens("a"), 1);
        assert_eq!(estimate_tokens("abcd"), 1);
        assert_eq!(estimate_tokens("abcde"), 2);
        assert_eq!(estimate_tokens("one two three four"), 5);
    }

    #[test]
    fn gguf_estimate_scales_with_params_and_bits() {
        // 1B at 4 bits: 1e9 * 0.5 bytes = 500,000,000 bytes * 1.10 = 550,000,000 bytes ≈ 524.5 MiB
        let q4 = gguf_estimate_mb(1.0, 4.0);
        assert!((q4 - 524.5).abs() < 0.2, "{q4}");
        let q8 = gguf_estimate_mb(1.0, 8.0);
        assert!((q8 - 2.0 * q4).abs() < 0.2, "{q8}");
        assert_eq!(format_params_b(0.5), "0.5B", "fractional label keeps the decimal");
        assert_eq!(format_params_b(1.0), "1B");
    }
}
