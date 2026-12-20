Closes #

## Summary

## Testing

- [ ] `cargo fmt --all -- --check` and `cargo clippy --locked --workspace --all-targets -- -D warnings`
- [ ] `cargo test --workspace --locked`
- [ ] `cargo deny check` (when `Cargo.lock`, a `Cargo.toml` or `deny.toml` changed)
- [ ] `sh examples/demo.sh` and `sh tests/smoke.sh`
- [ ] Rust only: no new `.py`/`.js` in the tree; shell stays glue
