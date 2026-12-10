#!/usr/bin/env bash
# opencode: github release build into $TOOL_PREFIX/bin
set -euo pipefail

case $(uname -m) in
  x86_64) target=linux-x64 ;;
  aarch64) target=linux-arm64 ;;
  *) exit 4 ;;
esac
release=latest/download
[[ -z $TOOL_VERSION ]] || release="download/v${TOOL_VERSION#v}"

tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
curl -fL --progress-bar -o "$tmp/opencode.tar.gz" \
  "https://github.com/anomalyco/opencode/releases/$release/opencode-$target.tar.gz"
tar -xzf "$tmp/opencode.tar.gz" -C "$tmp"
install -D -m 755 "$tmp/opencode" "$TOOL_PREFIX/bin/opencode"
