#!/bin/sh
# Install littlebit-hermes-rs: the `littlebit` binary (Rust -> $PREFIX/bin) and its agent skill
# (-> ~/.agents/skills/autonomous-ai-agents/littlebit-hermes). Safe to run again; PREFIX
# overrides ~/.local.
#
# With Rust (cargo) it builds from this checkout. Without cargo, or when the build fails, it
# downloads the prebuilt Linux x86_64 binary of this version from the GitHub release and checks
# it against the release's SHA256SUMS before installing it.
set -eu
here=$(cd "$(dirname "$0")" && pwd)
prefix=${PREFIX:-$HOME/.local}
version=$(sed -n 's/^version = "\(.*\)"/\1/p' "$here/Cargo.toml" | head -n 1)
skill_rel="autonomous-ai-agents/littlebit-hermes"

prebuilt() {
  [ "$(uname -s)-$(uname -m)" = Linux-x86_64 ] || {
    echo "no prebuilt binary for $(uname -sm): install Rust (rustup.rs) and run again" >&2
    exit 1
  }
  command -v curl >/dev/null || { echo "missing: curl (or install Rust to build instead)" >&2; exit 1; }
  url="https://github.com/hunterlaidlawwork/littlebit-hermes-rs/releases/download/v$version"
  dir=$(mktemp -d)
  trap 'rm -rf "$dir"' EXIT
  curl -fsSL -o "$dir/littlebit-x86_64-linux" "$url/littlebit-v$version-x86_64-linux"
  curl -fsSL -o "$dir/SHA256SUMS.txt" "$url/SHA256SUMS.txt"
  (cd "$dir" && grep ' littlebit-v.*-x86_64-linux$' SHA256SUMS.txt | sha256sum -c -) >/dev/null || {
    echo "checksum mismatch: not installing" >&2
    exit 1
  }
  chmod 755 "$dir/littlebit-x86_64-linux"
  bin="$dir/littlebit-x86_64-linux"
}

if command -v cargo >/dev/null 2>&1; then
  if cargo build --release --locked --manifest-path "$here/Cargo.toml" --bin littlebit; then
    bin="$here/target/release/littlebit"
    [ -x "$bin" ] || bin="$(cargo metadata --format-version 1 --no-deps --manifest-path "$here/Cargo.toml" \
      | sed -n 's/.*"target_directory":"\([^"]*\)".*/\1/p')/release/littlebit"
  elif [ "$(uname -s)-$(uname -m)" = Linux-x86_64 ] && command -v curl >/dev/null; then
    echo "the build failed: using the prebuilt binary of this version instead" >&2
    prebuilt
  else
    exit 1
  fi
else
  prebuilt
fi

mkdir -p "$prefix/bin" "$HOME/.agents/skills/$skill_rel"
cp "$bin" "$prefix/bin/littlebit"
chmod 755 "$prefix/bin/littlebit"
rm -rf "$HOME/.agents/skills/$skill_rel"
cp -R "$here/skills/$skill_rel" "$HOME/.agents/skills/$skill_rel"
echo "installed: $prefix/bin/littlebit ($version)"
echo "installed: $HOME/.agents/skills/$skill_rel"
