#!/usr/bin/env bash
# bootstrap curl + uv as user, then hand off to provision.py

set -euo pipefail

[[ $EUID -ne 0 ]] || { echo "Run as your user; sudo is called when needed." >&2; exit 1; }
cd "$(dirname "${BASH_SOURCE[0]}")"

# links point into this folder, so it must live at ~/dotfiles
[[ $(pwd -P) == "$(cd ~/dotfiles 2>/dev/null && pwd -P)" ]] || { echo "Clone this repo to ~/dotfiles first." >&2; exit 1; }

if ! command -v curl >/dev/null; then
  if command -v apt-get >/dev/null; then
    sudo apt-get update && sudo apt-get install -y curl
  else
    sudo dnf install -y curl;
  fi
fi

export PATH="$HOME/.local/bin:$PATH"
# UV_NO_MODIFY_PATH: don't let the installer append to ~/.bashrc (it may be a symlink into this repo)
command -v uv >/dev/null || curl -LsSf https://astral.sh/uv/install.sh | UV_NO_MODIFY_PATH=1 sh

exec uv run --script provision.py "$@"
