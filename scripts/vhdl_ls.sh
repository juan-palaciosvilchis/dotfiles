#!/usr/bin/env bash
# vhdl_ls: rust_hdl release build; the ieee/std libraries must stay next to bin/
set -euo pipefail

[[ $(uname -m) == x86_64 ]] || exit 4  # linux builds are x86-64 only
release=latest/download
[[ -z $TOOL_VERSION ]] || release="download/v${TOOL_VERSION#v}"

tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
curl -fL --progress-bar -o "$tmp/vhdl_ls.zip" \
  "https://github.com/VHDL-LS/rust_hdl/releases/$release/vhdl_ls-x86_64-unknown-linux-gnu.zip"
unzip -q "$tmp/vhdl_ls.zip" -d "$tmp"
cp -r "$tmp"/vhdl_ls-x86_64-unknown-linux-gnu/. "$TOOL_PREFIX"/
