# dotfiles

Bootstraps Fedora/Ubuntu FPGA workstations: packages from `packages.yaml`,
configs from `config/` symlinked into `$HOME`.

```bash
sudo dnf install -y git          # ubuntu: sudo apt install -y git
git clone <repo> ~/dotfiles && cd ~/dotfiles
./install.sh --dry-run          # preview
./install.sh                    # everything
./install.sh --only dotfiles    # or: system | tools | language
```

- Edit `packages.yaml` to add or remove tools. `version: latest` or a quoted version.
- Existing dotfiles are moved to `~/.local/state/dotfiles/backup/<timestamp>/`.
- tmux (TPM) and nvim (lazy.nvim) install their plugins on first start.
- Git name/email go in `~/.gitconfig.local` (not tracked), e.g.
  `git config --file ~/.gitconfig.local user.email you@example.com`.
- The repo must live at `~/dotfiles`: the links point into it, and `install.sh` checks.
- **The list is what you have.** Delete an entry (or set `enabled: false`) and the next
  run undoes it: packages are removed (apt/dnf ask before removing anything), uv tools
  uninstalled, tool folders deleted, and dotfile links replaced by the file they backed up.
  Only what this repo installed is tracked (`~/.local/state/dotfiles/installed.json`), so
  packages that were already on the machine are never removed.

## Tools

Entries with `manager: script` run `scripts/<name>.sh`, which installs into
`~/.local/opt/<name>/<version>`; each `bin:` path is
then linked into `~/.local/bin`. A tool whose `bin:` files already exist is skipped, so
to update a `latest` tool, delete its folder and rerun.

| tool | how |
|---|---|
| opencode | GitHub release build |
| vhdl_ls | GitHub release build (x86-64 only); keeps its IEEE/std libraries next to `bin/` |
| efinity | the tarball you download from the Efinix support center into `~/Downloads`; adds the USB cable rules (sudo) and an `efinity` launcher that sources its `setup.sh` |

A script gets `TOOL_PREFIX`, `TOOL_VERSION` and `TOOL_SOURCE` (the newest file matching
`source:`) and exits 0 when installed, 3 when it's waiting on a download, or 4 when
there's no build for this machine. Anything else is reported as a failure.

## Development

```bash
uv run --with pytest --with pyyaml pytest -q
uv run --with mypy --with pytest --with types-PyYAML --with pyyaml mypy --strict provision.py tests
```
