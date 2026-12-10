#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.12"
# dependencies = ["pyyaml==6.0.3"]
# ///
"""Provision a Fedora/Ubuntu workstation from packages.yaml."""

from __future__ import annotations

import argparse
import glob
import io
import json
import os
import shutil
import subprocess
import sys
import time
from collections.abc import Iterator, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Literal, TypedDict, TypeGuard, cast, get_args

import yaml

ROOT = Path(__file__).resolve().parent
CONFIG = ROOT / "config"
MANIFEST = ROOT / "packages.yaml"
SCRIPTS = ROOT / "scripts"

OsId = Literal["ubuntu", "fedora"]
Manager = Literal["distro", "uv", "script"]  # declaration order = install order
Section = Literal["system", "tools", "language"]
Only = Literal["all", "system", "tools", "language", "dotfiles"]

SECTIONS: tuple[Section, ...] = get_args(Section)
MANAGERS: tuple[Manager, ...] = get_args(Manager)
ONLY: tuple[Only, ...] = get_args(Only)

type Yaml = Mapping[str, object]

# script exit codes besides 0 (installed)
WAITING = 3  # needs a file the user downloads first
UNAVAILABLE = 4  # no build for this machine


@dataclass(frozen=True)
class Entry:
    path: str  # e.g. "language.python.ruff", for error messages
    name: str
    manager: Manager
    enabled: bool
    package: str | None  # resolved for the current distro; distro manager only
    version: str | None
    source: str | None = None  # script only: glob of a downloaded file
    bins: tuple[str, ...] = ()  # script only: paths under the prefix to link
    prefix: str | None = None  # script only: overrides the default prefix


@dataclass(frozen=True)
class Dotfile:
    name: str
    source: Path
    target: Path


class ManifestError(Exception):
    pass


class ToolRecord(TypedDict):
    section: str
    prefix: str
    links: list[str]


class State(TypedDict):
    """What this repo installed, so entries removed from packages.yaml can be undone."""

    distro: dict[str, str]  # package -> section
    uv: dict[str, str]  # tool, or python@<version> -> section
    script: dict[str, ToolRecord]
    dotfiles: dict[str, str]  # name -> target


def is_os_id(value: str) -> TypeGuard[OsId]:
    return value in get_args(OsId)


def is_manager(value: object) -> TypeGuard[Manager]:
    return value in MANAGERS


def mapping(value: object, where: str) -> Yaml:
    if value is None:
        return {}
    if not isinstance(value, Mapping):
        raise ManifestError(f"{where}: expected a mapping")
    return cast(Yaml, value)


def load(path: Path = MANIFEST) -> Yaml:
    raw: object = yaml.safe_load(path.read_text(encoding="utf-8"))  # pyright: ignore[reportAny]
    data = mapping(raw, str(path))
    if data.get("schema") != 1:
        raise ManifestError(f"{path}: expected schema: 1")
    return data


def distro() -> OsId:
    lines = Path("/etc/os-release").read_text(encoding="utf-8").splitlines()
    info = dict(line.split("=", 1) for line in lines if "=" in line)
    name = info.get("ID", "").strip('"')
    if not is_os_id(name):
        raise ManifestError(f"unsupported distro: {name!r}")
    return name


def raw_entries(data: Yaml, only: Only) -> Iterator[tuple[str, str, Yaml]]:
    """Yield (path, name, item) for every package entry, flattening language.<lang>."""
    for section in SECTIONS:
        if only not in ("all", section):
            continue
        for key, item in mapping(data.get(section), section).items():
            if section == "language":
                for name, leaf in mapping(item, f"language.{key}").items():
                    path = f"language.{key}.{name}"
                    yield path, name, mapping(leaf, path)
            else:
                path = f"{section}.{key}"
                yield path, key, mapping(item, path)


def parse_entry(path: str, name: str, item: Yaml, os_id: OsId) -> Entry:
    enabled = item.get("enabled")
    if not isinstance(enabled, bool):
        raise ManifestError(f"{path}: enabled must be true or false")
    manager = item.get("manager")
    if not is_manager(manager):
        raise ManifestError(f"{path}: unknown manager {manager!r}")

    package: str | None = None
    if manager == "distro":
        raw = item.get("package")
        value = (
            raw if isinstance(raw, str) else mapping(raw, f"{path}.package").get(os_id)
        )
        if not isinstance(value, str) or not value:
            raise ManifestError(f"{path}: no package name for {os_id}")
        package = value

    raw_version = item.get("version", "latest")
    if not isinstance(raw_version, str) or not raw_version:
        raise ManifestError(f'{path}: version must be "latest" or a quoted version')
    version = None if raw_version == "latest" else raw_version
    if manager != "script":
        return Entry(path, name, manager, enabled, package, version)

    bins = item.get("bin")
    if (
        not isinstance(bins, list)
        or not bins
        or not all(isinstance(b, str) and b for b in cast(list[object], bins))
    ):
        raise ManifestError(f"{path}: bin must be a list of paths under the prefix")
    source, prefix = item.get("source"), item.get("prefix")
    for key, value in (("source", source), ("prefix", prefix)):
        if value is not None and not isinstance(value, str):
            raise ManifestError(f"{path}: {key} must be a string")
    return Entry(
        path,
        name,
        manager,
        enabled,
        package,
        version,
        cast(str | None, source),
        tuple(cast(list[str], bins)),
        cast(str | None, prefix),
    )


def plan(data: Yaml, os_id: OsId, only: Only) -> dict[Manager, list[Entry]]:
    """Validate every entry, then group the enabled ones by manager. Raises before any change."""
    groups: dict[Manager, list[Entry]] = {m: [] for m in MANAGERS}
    for path, name, item in raw_entries(data, only):
        entry = parse_entry(path, name, item, os_id)
        if not entry.enabled:
            continue
        if entry.manager == "script" and not (SCRIPTS / f"{entry.name}.sh").is_file():
            raise ManifestError(f"{path}: add scripts/{entry.name}.sh to install it")
        groups[entry.manager].append(entry)
    return groups


def dotfiles(data: Yaml) -> list[Dotfile]:
    home = Path.home()
    result: list[Dotfile] = []
    for name, raw in mapping(data.get("dotfiles"), "dotfiles").items():
        item = mapping(raw, f"dotfiles.{name}")
        source, target, enabled = (
            item.get("source"),
            item.get("target"),
            item.get("enabled"),
        )
        if (
            not isinstance(enabled, bool)
            or not isinstance(source, str)
            or not isinstance(target, str)
        ):
            raise ManifestError(f"dotfiles.{name}: needs source, target and enabled")
        if not enabled:
            continue
        src = (CONFIG / source).resolve(strict=True)
        dst = Path(target).expanduser()
        if not src.is_relative_to(CONFIG) or not dst.is_relative_to(home):
            raise ManifestError(
                f"dotfiles.{name}: source must be in config/, target in $HOME"
            )
        result.append(Dotfile(name, src, dst))
    return result


def is_installed(package: str, os_id: OsId) -> bool:
    cmd = (
        ["dpkg-query", "-W", "-f=${Status}", package]
        if os_id == "ubuntu"
        else ["rpm", "-q", package]
    )
    out = subprocess.run(cmd, capture_output=True, text=True, check=False)
    return out.returncode == 0 and (
        os_id == "fedora" or out.stdout.endswith(" installed")
    )


def run(cmd: Sequence[str], dry: bool, check: bool = True) -> bool:
    print("+", " ".join(cmd))
    if dry:
        return True
    return subprocess.run(cmd, check=check).returncode == 0


def state_file() -> Path:
    return Path.home() / ".local/state/dotfiles/installed.json"


def load_state() -> State:
    state: State = {"distro": {}, "uv": {}, "script": {}, "dotfiles": {}}
    if state_file().exists():
        saved = cast(State, json.loads(state_file().read_text(encoding="utf-8")))
        state.update(saved)
    return state


def save_state(state: State) -> None:
    state_file().parent.mkdir(parents=True, exist_ok=True)
    state_file().write_text(json.dumps(state, indent=2, sort_keys=True) + "\n")


def section_of(entry: Entry) -> str:
    return entry.path.split(".", 1)[0]


def uv_key(entry: Entry) -> str:
    return (
        f"python@{entry.version or 'latest'}" if entry.name == "python" else entry.name
    )


def uv_tools() -> set[str]:
    out = subprocess.run(
        ["uv", "tool", "list"], capture_output=True, text=True, check=False
    )
    return {
        line.split()[0]
        for line in out.stdout.splitlines()
        if line.strip() and not line.startswith("-")
    }


def tool_prefix(entry: Entry) -> Path:
    if entry.prefix:
        return Path(entry.prefix).expanduser()
    return Path.home() / ".local/opt" / entry.name / (entry.version or "latest")


def find_source(pattern: str) -> Path | None:
    matches = sorted(glob.glob(os.path.expanduser(pattern)))
    return Path(matches[-1]) if matches else None


def install_scripts(
    entries: Sequence[Entry], dry: bool, state: State | None = None
) -> dict[str, list[str]]:
    """Run scripts/<name>.sh for tools not yet in their prefix, then link their bins."""
    report: dict[str, list[str]] = {"waiting": [], "unavailable": [], "failed": []}
    for entry in entries:
        prefix = tool_prefix(entry)
        bins = [prefix / b for b in entry.bins]
        if not all(b.exists() for b in bins):
            source = find_source(entry.source) if entry.source else None
            print(f"+ scripts/{entry.name}.sh  (into {prefix})")
            if not dry:
                prefix.mkdir(parents=True, exist_ok=True)
                env = os.environ | {
                    "TOOL_NAME": entry.name,
                    "TOOL_PREFIX": str(prefix),
                    "TOOL_VERSION": entry.version or "",
                    "TOOL_SOURCE": str(source or ""),
                }
                script = SCRIPTS / f"{entry.name}.sh"
                code = subprocess.run(
                    ["bash", str(script)], env=env, check=False
                ).returncode
                if code and not any(prefix.iterdir()):
                    prefix.rmdir()  # nothing was installed
                    if not any(prefix.parent.iterdir()):
                        prefix.parent.rmdir()
                if code == WAITING:
                    report["waiting"].append(entry.name)
                    continue
                if code == UNAVAILABLE:
                    report["unavailable"].append(entry.name)
                    continue
                if code or not all(b.exists() for b in bins):
                    report["failed"].append(entry.name)
                    continue
        local_bin = Path.home() / ".local/bin"
        link([Dotfile(entry.name, b, local_bin / b.name) for b in bins], dry)
        if state is not None and not dry:
            state["script"][entry.name] = {
                "section": section_of(entry),
                "prefix": str(prefix),
                "links": [str(local_bin / b.name) for b in bins],
            }
    return report


def install(
    groups: Mapping[Manager, Sequence[Entry]], os_id: OsId, dry: bool, state: State
) -> dict[str, list[str]]:
    missing = {
        e.package: section_of(e)
        for e in groups["distro"]
        if e.package and not is_installed(e.package, os_id)
    }
    if missing and os_id == "ubuntu":
        run(["sudo", "apt-get", "update"], dry)
        run(["sudo", "apt-get", "install", "-y", *missing], dry)
    elif missing:
        run(["sudo", "dnf", "install", "-y", *missing], dry)
    if not dry:
        state["distro"].update(missing)  # only what this run installed

    present = uv_tools()
    for entry in groups["uv"]:
        if not dry and (entry.name == "python" or entry.name not in present):
            state["uv"][uv_key(entry)] = section_of(entry)
        if entry.name == "python":
            run(
                [
                    "uv",
                    "python",
                    "install",
                    *([entry.version] if entry.version else []),
                ],
                dry,
            )
        else:
            spec = f"{entry.name}=={entry.version}" if entry.version else entry.name
            run(["uv", "tool", "install", spec], dry)

    return install_scripts(groups["script"], dry, state)


def unlink_dotfile(target: Path, dry: bool) -> None:
    """Remove a link into config/ and put back the newest backup of what it replaced."""
    if not (target.is_symlink() and target.resolve().is_relative_to(CONFIG)):
        return  # no longer our link
    home = Path.home()
    backups = sorted(
        (home / ".local/state/dotfiles/backup").glob(f"*/{target.relative_to(home)}")
    )
    print(f"+ rm {target}" + (f"  (restoring {backups[-1]})" if backups else ""))
    if dry:
        return
    target.unlink()
    if backups:
        shutil.move(backups[-1], target)


def remove_tool(record: ToolRecord, dry: bool) -> None:
    prefix = Path(record["prefix"])
    for link_path in map(Path, record["links"]):
        if link_path.is_symlink() and link_path.resolve().is_relative_to(
            prefix.resolve()
        ):
            print(f"+ rm {link_path}")
            if not dry:
                link_path.unlink()
    opt = Path.home() / ".local/opt"
    if not prefix.is_relative_to(opt):
        print(f"note: {prefix} is outside ~/.local/opt; remove it by hand")
        return
    print(f"+ rm -r {prefix}")
    if not dry:
        shutil.rmtree(prefix, ignore_errors=True)
        if prefix.parent != opt and not any(prefix.parent.iterdir()):
            prefix.parent.rmdir()  # last version of this tool


def remove_unlisted(
    state: State,
    wanted: Mapping[Manager, Sequence[Entry]],
    wanted_links: Sequence[Dotfile],
    sections: set[str],
    os_id: OsId,
    dry: bool,
) -> None:
    """Undo whatever this repo installed that is no longer enabled in packages.yaml."""
    if "dotfiles" in sections:
        keep = {f.name: str(f.target) for f in wanted_links}
        for name, target in list(state["dotfiles"].items()):
            if keep.get(name) != target:
                unlink_dotfile(Path(target), dry)
                if not dry:
                    del state["dotfiles"][name]

    keep_tools = {e.name: str(tool_prefix(e)) for e in wanted["script"]}
    for name, record in list(state["script"].items()):
        if record["section"] in sections and keep_tools.get(name) != record["prefix"]:
            remove_tool(record, dry)
            if not dry:
                del state["script"][name]

    keep_uv = {uv_key(e) for e in wanted["uv"]}
    for key, section in list(state["uv"].items()):
        if section not in sections or key in keep_uv:
            continue
        if key == "python@latest":
            print("note: remove that python by hand (uv python uninstall <version>)")
        elif key.startswith("python@"):
            run(["uv", "python", "uninstall", key.removeprefix("python@")], dry, False)
        else:
            run(["uv", "tool", "uninstall", key], dry, check=False)
        if not dry:
            del state["uv"][key]

    keep_packages = {e.package for e in wanted["distro"]}
    drop = [
        package
        for package, section in state["distro"].items()
        if section in sections and package not in keep_packages
    ]
    if drop:
        manager = "apt-get" if os_id == "ubuntu" else "dnf"
        # no -y: the package manager lists what goes (dependents too) and asks first
        run(["sudo", manager, "remove", *drop], dry, check=False)
        if not dry:
            for package in drop:
                if not is_installed(package, os_id):
                    del state["distro"][package]


def link(files: Sequence[Dotfile], dry: bool) -> None:
    home = Path.home()
    backup = home / ".local/state/dotfiles/backup" / time.strftime("%Y%m%d-%H%M%S")
    for f in files:
        if f.target.is_symlink() and f.target.resolve() == f.source:
            continue
        occupied = f.target.exists() or f.target.is_symlink()
        print(
            f"+ ln -s {f.source} {f.target}"
            + ("  (backing up existing)" if occupied else "")
        )
        if dry:
            continue
        if occupied:
            saved = backup / f.target.relative_to(home)
            saved.parent.mkdir(parents=True, exist_ok=True)
            shutil.move(f.target, saved)
        f.target.parent.mkdir(parents=True, exist_ok=True)
        f.target.symlink_to(f.source)


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--only", choices=ONLY, default="all")
    parser.add_argument(
        "--dry-run", action="store_true", help="print what would change"
    )
    args = parser.parse_args(argv)
    cast(io.TextIOWrapper, sys.stdout).reconfigure(line_buffering=True)  # keep order
    only = cast(Only, args.only)
    dry = cast(bool, args.dry_run)

    sections: set[str] = {*SECTIONS, "dotfiles"} if only == "all" else {only}
    try:
        data, os_id = load(), distro()
        wanted = plan(data, os_id, "all")  # validates the whole file first
        groups = plan(data, os_id, only)
        links = dotfiles(data) if "dotfiles" in sections else []
    except (ManifestError, FileNotFoundError) as err:
        print(f"error: {err}", file=sys.stderr)
        return 1

    state = load_state()
    try:
        remove_unlisted(state, wanted, links, sections, os_id, dry)
        report = install(groups, os_id, dry, state)
        link(links, dry)
        if not dry:
            state["dotfiles"].update({f.name: str(f.target) for f in links})
    finally:
        if not dry:
            save_state(state)

    notes = {
        "waiting": "waiting on a downloaded file (see the script)",
        "unavailable": "no build for this machine",
        "failed": "install failed",
    }
    for key, names in report.items():
        if names:
            print(f"{notes[key]}: {', '.join(names)}", file=sys.stderr)
    return 1 if report["failed"] else 0


if __name__ == "__main__":
    sys.exit(main())
