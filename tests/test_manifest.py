import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import provision
from provision import Dotfile, ManifestError, OsId, link, load, parse_entry, plan

OS_IDS: tuple[OsId, ...] = ("ubuntu", "fedora")


@pytest.mark.parametrize("os_id", OS_IDS)
def test_manifest_is_valid(os_id: OsId) -> None:
    groups = plan(load(), os_id, "all")
    assert all(e.package for e in groups["distro"])


def test_per_distro_package_name() -> None:
    item = {
        "manager": "distro",
        "package": {"ubuntu": "pkg-config", "fedora": "pkgconf-pkg-config"},
        "enabled": True,
    }
    assert (
        parse_entry("system.pkg-config", "pkg-config", item, "fedora").package
        == "pkgconf-pkg-config"
    )


@pytest.mark.parametrize("manager", ["brew", "release"])
def test_unknown_manager_rejected(manager: str) -> None:
    with pytest.raises(ManifestError):
        parse_entry("tools.x", "x", {"manager": manager, "enabled": True}, "ubuntu")


def bashrc_in(home: Path) -> Dotfile:
    source = home / "repo" / "bashrc"
    source.parent.mkdir()
    source.write_text("new")
    return Dotfile("bash", source, home / ".bashrc")


def test_link_backs_up_existing_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("HOME", str(tmp_path))
    dotfile = bashrc_in(tmp_path)
    dotfile.target.write_text("old")

    link([dotfile], dry=False)

    assert dotfile.target.is_symlink()
    assert dotfile.target.resolve() == dotfile.source
    (saved,) = (tmp_path / ".local/state/dotfiles/backup").glob("*/.bashrc")
    assert saved.read_text() == "old"


def test_link_dry_run_and_rerun_change_nothing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("HOME", str(tmp_path))
    dotfile = bashrc_in(tmp_path)
    dotfile.target.write_text("old")

    link([dotfile], dry=True)
    assert dotfile.target.read_text() == "old"

    link([dotfile], dry=False)
    link([dotfile], dry=False)
    assert len(list((tmp_path / ".local/state/dotfiles/backup").iterdir())) == 1


def test_script_needs_bin_list() -> None:
    item = {"manager": "script", "bin": "opencode", "enabled": True}
    with pytest.raises(ManifestError, match="bin must be a list"):
        parse_entry("tools.opencode", "opencode", item, "fedora")


def test_script_needs_its_file(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(provision, "SCRIPTS", tmp_path)
    data = {
        "schema": 1,
        "tools": {"x": {"manager": "script", "bin": ["bin/x"], "enabled": True}},
    }
    with pytest.raises(ManifestError, match="add scripts/x.sh"):
        plan(data, "fedora", "all")


def tool_setup(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, body: str
) -> provision.Entry:
    """A fake tool whose script is `body`, with $HOME and scripts/ under tmp_path."""
    monkeypatch.setenv("HOME", str(tmp_path))
    scripts = tmp_path / "scripts"
    scripts.mkdir()
    (scripts / "x.sh").write_text(body)
    monkeypatch.setattr(provision, "SCRIPTS", scripts)
    item = {
        "manager": "script",
        "version": "1.0",
        "source": str(tmp_path / "x-*.tar"),
        "bin": ["bin/x"],
        "enabled": True,
    }
    return parse_entry("tools.x", "x", item, "fedora")


def test_script_installs_and_links(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    body = 'mkdir -p "$TOOL_PREFIX/bin"; echo "$TOOL_VERSION $TOOL_SOURCE" > "$TOOL_PREFIX/bin/x"\n'
    entry = tool_setup(tmp_path, monkeypatch, body)
    (tmp_path / "x-1.tar").touch()
    (tmp_path / "x-2.tar").touch()

    report = provision.install_scripts([entry], dry=False)

    prefix = tmp_path / ".local/opt/x/1.0"
    assert report == {"waiting": [], "unavailable": [], "failed": []}
    assert (tmp_path / ".local/bin/x").resolve() == prefix / "bin/x"
    assert (prefix / "bin/x").read_text() == f"1.0 {tmp_path / 'x-2.tar'}\n"


def test_script_skipped_once_installed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    entry = tool_setup(tmp_path, monkeypatch, "exit 1\n")
    (tmp_path / ".local/opt/x/1.0/bin").mkdir(parents=True)
    (tmp_path / ".local/opt/x/1.0/bin/x").touch()

    assert provision.install_scripts([entry], dry=False)["failed"] == []
    assert (tmp_path / ".local/bin/x").is_symlink()


@pytest.mark.parametrize(
    ("code", "key"), [(3, "waiting"), (4, "unavailable"), (1, "failed")]
)
def test_script_exit_codes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, code: int, key: str
) -> None:
    entry = tool_setup(tmp_path, monkeypatch, f"exit {code}\n")

    report = provision.install_scripts([entry], dry=False)

    assert report[key] == ["x"]
    assert not (tmp_path / ".local/bin/x").exists()
    assert not (tmp_path / ".local/opt/x").exists()


@pytest.mark.parametrize(("raw", "expected"), [("latest", None), ("3.14", "3.14")])
def test_version_latest_or_string(raw: str, expected: str | None) -> None:
    item = {"manager": "uv", "version": raw, "enabled": True}
    assert parse_entry("language.python.python", "python", item, "fedora").version == (
        expected
    )


@pytest.mark.parametrize("raw", [None, 3.10])
def test_version_null_or_number_rejected(raw: object) -> None:
    item = {"manager": "uv", "version": raw, "enabled": True}
    with pytest.raises(ManifestError, match="latest"):
        parse_entry("language.python.python", "python", item, "fedora")


def empty_state() -> provision.State:
    return {"distro": {}, "uv": {}, "script": {}, "dotfiles": {}}


NOTHING: dict[provision.Manager, list[provision.Entry]] = {
    "distro": [],
    "uv": [],
    "script": [],
}


def test_unlisted_dotfile_restores_backup(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setattr(provision, "CONFIG", tmp_path / "repo")
    dotfile = bashrc_in(tmp_path)
    dotfile.target.write_text("old")
    link([dotfile], dry=False)
    state = empty_state()
    state["dotfiles"]["bash"] = str(dotfile.target)

    provision.remove_unlisted(state, NOTHING, [], {"dotfiles"}, "fedora", dry=False)

    assert not dotfile.target.is_symlink()
    assert dotfile.target.read_text() == "old"
    assert state["dotfiles"] == {}


def test_unlisted_tool_is_removed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    body = 'mkdir -p "$TOOL_PREFIX/bin"; touch "$TOOL_PREFIX/bin/x"\n'
    entry = tool_setup(tmp_path, monkeypatch, body)
    state = empty_state()
    provision.install_scripts([entry], dry=False, state=state)
    assert state["script"]["x"]["section"] == "tools"

    provision.remove_unlisted(state, NOTHING, [], {"tools"}, "fedora", dry=False)

    assert not (tmp_path / ".local/bin/x").exists()
    assert not (tmp_path / ".local/opt/x").exists()
    assert state["script"] == {}


def test_unlisted_packages_removed_only_in_selected_sections(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    commands: list[list[str]] = []

    def fake_run(cmd: list[str], dry: bool, check: bool = True) -> bool:
        commands.append(cmd)
        return True

    monkeypatch.setattr(provision, "run", fake_run)
    monkeypatch.setattr(provision, "is_installed", lambda package, os_id: False)
    state = empty_state()
    state["distro"] = {"git": "system", "neovim": "system", "default-jre": "tools"}
    state["uv"] = {"ruff": "language"}
    git = parse_entry(
        "system.git",
        "git",
        {"manager": "distro", "package": "git", "enabled": True},
        "ubuntu",
    )
    wanted = NOTHING | {"distro": [git]}

    provision.remove_unlisted(state, wanted, [], {"system"}, "ubuntu", dry=False)

    assert commands == [["sudo", "apt-get", "remove", "neovim"]]
    assert state["distro"] == {"git": "system", "default-jre": "tools"}
    assert state["uv"] == {"ruff": "language"}
