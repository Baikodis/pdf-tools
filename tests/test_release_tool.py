"""tools/release.py: what it makes for GitHub is what the program accepts."""
import importlib.util
import subprocess
from pathlib import Path

import pytest

from app import release
from app.version import VERSION
from fake_github import Key

ROOT = Path(__file__).resolve().parents[1]
_spec = importlib.util.spec_from_file_location("release_tool", ROOT / "tools" / "release.py")
tool = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(tool)

CHANGELOG = """# История

## 1.2.0 – 1 января

Слова о выпуске.

- Первое,
  в две строки
- Второе

## 1.1.0

- Старое
"""


def test_the_notes_come_from_the_section_of_the_version():
    assert tool.notes_for("1.2.0", CHANGELOG) == ["Первое, в две строки", "Второе"]
    assert tool.notes_for("1.1.0", CHANGELOG) == ["Старое"]
    for missing in ("1.2", "1.3.0"):
        with pytest.raises(SystemExit):
            tool.notes_for(missing, CHANGELOG)


def test_this_version_can_be_released():
    assert tool.notes_for(VERSION, (ROOT / "CHANGELOG.md").read_text("utf-8"))


@pytest.mark.parametrize("word", [None, "пароль с пробелом"])
def test_the_manifest_is_accepted_by_the_program(tmp_path, monkeypatch, word):
    pair = Key(tmp_path)
    if word:
        shut = tmp_path / "shut.pem"
        subprocess.run(["openssl", "pkey", "-in", pair.file, "-aes-256-cbc", "-passout",
                        f"pass:{word}", "-out", shut], check=True)
        monkeypatch.setattr(tool.getpass, "getpass", lambda _prompt: word)
        key = tool.Key(shut)
    else:
        key = tool.Key(pair.file)
    assert key.public() == pair.public
    text = tool.manifest("1.2.0", b"MZ new", ["Да", "Ещё"], key, (pair.public,))
    offer = release.understand(text, (pair.public,))
    assert (offer.version, offer.size, offer.notes) == ("1.2.0", 6, ("Да", "Ещё"))


def test_a_release_the_program_would_refuse_is_not_made(tmp_path):
    ours, other = Key(tmp_path, "ours"), Key(tmp_path, "other")
    with pytest.raises(release.BadRelease):
        tool.manifest("1.2.0", b"MZ", ["Да"], tool.Key(ours.file), (other.public,))
    for notes in (["x" * 301], ["Да"] * 13):
        with pytest.raises(SystemExit):
            tool.manifest("1.2.0", b"MZ", notes, tool.Key(ours.file), (ours.public,))


def test_a_wrong_passphrase_is_told(tmp_path, monkeypatch):
    shut = tmp_path / "shut.pem"
    subprocess.run(["openssl", "genpkey", "-algorithm", "ed25519", "-aes-256-cbc", "-pass",
                    "pass:right", "-out", shut], check=True)
    monkeypatch.setattr(tool.getpass, "getpass", lambda _prompt: "wrong")
    with pytest.raises(SystemExit, match="openssl"):
        tool.Key(shut).public()


@pytest.fixture
def published(tmp_path, monkeypatch):
    """A repository of its own, with releases: published(version, *keys)."""
    root = tmp_path / "repository"
    (root / "app").mkdir(parents=True)

    def git(*args):
        subprocess.run(["git", "-C", root, "-c", "user.name=t", "-c", "user.email=t@t", *args],
                       check=True, capture_output=True)

    git("init", "-q")
    monkeypatch.setattr(tool, "ROOT", root)

    def publish(version, *keys):
        (root / "app" / "version.py").write_text(
            f'VERSION = "{version}"\nUPDATE_KEYS: tuple[str, ...] = {keys!r}\n')
        git("add", "-A")
        git("commit", "-qm", version)
        git("tag", f"v{version}")

    return publish


A, B, C = "a" * 64, "b" * 64, "c" * 64


def test_the_first_release_needs_a_key_of_this_version(published):
    assert tool.trusted_by_people("1.0.0", (A,)) == (A,)
    for keys in ((), ("a" * 63,)):
        with pytest.raises(SystemExit, match="UPDATE_KEYS"):
            tool.trusted_by_people("1.0.0", keys)


def test_a_release_is_judged_by_the_programs_that_people_have(published):
    published("1.9.0", C)
    published("1.10.0", A)
    # The key is being changed: the old programs believe only the old one.
    assert tool.trusted_by_people("1.11.0", (B,)) == (A,)
    for version in ("1.10.0", "1.9.5", "1.2.0"):
        with pytest.raises(SystemExit, match="1.10.0"):
            tool.trusted_by_people(version, (A,))


def test_the_download_that_breaks_and_cannot_be_removed(tmp_path, monkeypatch):
    offer = release.Offer("1.1.0", 5, "0" * 64, (), "")

    def held(*_args, **_options):
        raise PermissionError(13, "held")

    monkeypatch.setattr("pathlib.Path.unlink", held)
    with pytest.raises(release.net.Offline):
        release.download(offer, tmp_path / "x", lambda _n: None, lambda: False,
                         lambda *_args: None)
