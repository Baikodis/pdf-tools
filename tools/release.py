"""Makes the files of a release out of the last commit. Publishes nothing.

    python3 tools/release.py --key ~/keys/pdf-tools.pem [--msvcp msvcp140.dll]

Before that: VERSION in app/version.py, a section in CHANGELOG.md, a commit, and
tools/setup_build.sh once. The whole order is in docs/RELEASING.md.
"""
from __future__ import annotations

import argparse
import ast
import getpass
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from hashlib import sha256
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app import release  # noqa: E402
from app.version import REPOSITORY, UPDATE_KEYS, VERSION  # noqa: E402

NOTICES = "THIRD-PARTY-NOTICES.txt"


class Key:
    """The private key. openssl does the arithmetic, the passphrase goes by a pipe."""

    def __init__(self, file: Path) -> None:
        self._file, self._word = file, None
        if "ENCRYPTED" in file.read_text("ascii"):
            self._word = getpass.getpass(f"Пароль от {file.name}: ").encode()

    def _openssl(self, *args) -> bytes:
        done = subprocess.run(
            ["openssl", *map(str, args), "-passin", "stdin"], capture_output=True,
            input=(self._word or b"") + b"\n")
        if done.returncode:
            raise SystemExit(f"openssl не прочитал ключ: {done.stderr.decode()[-300:]}")
        return done.stdout

    def public(self) -> str:
        return self._openssl(
            "pkey", "-in", self._file, "-pubout", "-outform", "DER")[-32:].hex()

    def sign(self, message: bytes) -> bytes:
        with tempfile.NamedTemporaryFile() as file:
            file.write(message)
            file.flush()
            return self._openssl(
                "pkeyutl", "-sign", "-inkey", self._file, "-rawin", "-in", file.name)


def notes_for(version: str, changelog: str) -> list[str]:
    """The points of the version's section, one line each."""
    found = re.search(rf"^## {re.escape(version)}(?: .*?)?\n(.*?)(?=^## |\Z)", changelog,
                      re.MULTILINE | re.DOTALL)
    points = re.findall(r"^- (.+?)(?=^- |^\s*$|\Z)", found[1] if found else "",
                        re.MULTILINE | re.DOTALL)
    if not points:
        raise SystemExit(f"В CHANGELOG.md нет раздела «## {version}» с пунктами «- …».")
    return [" ".join(point.split()) for point in points]


def manifest(version: str, exe: bytes, notes: list[str], key: Key,
             trusted: tuple[str, ...]) -> str:
    signed = json.dumps({"app": "PDF-Tools", "version": version, "size": len(exe),
                         "sha256": sha256(exe).hexdigest(), "notes": notes}, ensure_ascii=False)
    text = json.dumps({"signed": signed,
                       "signature": key.sign(release.PREFIX + signed.encode()).hex()})
    # As the program will see it: signed by a key it trusts, and complete.
    offer = release.understand(text, trusted)
    if (len(text) > release.MANIFEST_LIMIT or list(offer.notes) != notes
            or (offer.version, offer.size) != (version, len(exe))):
        raise SystemExit("Список изменений слишком длинный: до "
                         f"{release.MAX_NOTES} пунктов по {release.MAX_NOTE} знаков.")
    return text


def _git(*args: str) -> str:
    return subprocess.run(["git", "-C", str(ROOT), *args], check=True, capture_output=True,
                          text=True).stdout.strip()


def trusted_by_people(version: str, keys: tuple[str, ...]) -> tuple[str, ...]:
    """The keys that the programs out there believe, which are those of the last
    release: this one has to be signed for them and to be newer than theirs."""
    if not keys or not all(re.fullmatch("[0-9a-f]{64}", key) for key in keys):
        raise SystemExit("В UPDATE_KEYS в app/version.py нет открытого ключа из 64 знаков.")
    if "origin" in _git("remote").split():
        try:  # it may have been released from another computer
            _git("fetch", "--quiet", "--tags", "origin")
        except subprocess.CalledProcessError as error:
            raise SystemExit(f"GitHub не сказал, что уже выпущено: {error.stderr}") from None
    released = [tag[1:] for tag in _git("tag", "--list", "v*").split()
                if release.is_version(tag[1:])]
    if not released:
        return keys
    last = max(released, key=release.numbers)
    if release.numbers(version) <= release.numbers(last):
        raise SystemExit(f"Уже выпущена {last}. Поднимите VERSION в app/version.py выше.")
    source = ast.parse(_git("show", f"v{last}:app/version.py"))
    return next(ast.literal_eval(line.value) for line in source.body
                if isinstance(line, ast.AnnAssign) and line.target.id == "UPDATE_KEYS")


def _build(commit: str, msvcp: Path | None) -> bytes:
    """From the commit and not from the folder, where anything may lie about."""
    with tempfile.TemporaryDirectory() as folder:
        archive = subprocess.run(["git", "-C", str(ROOT), "archive", commit], check=True,
                                 capture_output=True).stdout
        subprocess.run(["tar", "x", "-C", folder], input=archive, check=True)
        environment = {
            **os.environ,
            "PDF_TOOLS_BUILD": os.environ.get("PDF_TOOLS_BUILD", str(ROOT / ".build")),
            "PDF_TOOLS_MSVCP": str(msvcp.resolve()) if msvcp else "",
            "SOURCE_DATE_EPOCH": _git("log", "-1", "--format=%ct", commit),
        }
        subprocess.run(["bash", f"{folder}/tools/build_exe.sh"], check=True, env=environment)
        return Path(folder, "dist", release.EXE).read_bytes()


def main() -> None:
    options = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    options.add_argument("--key", type=Path, required=True, help="закрытый ключ, PEM")
    options.add_argument("--msvcp", type=Path, help="msvcp140.dll, которую вложить в .exe")
    chosen = options.parse_args()

    notes = notes_for(VERSION, (ROOT / "CHANGELOG.md").read_text("utf-8"))
    if _git("status", "--porcelain"):
        raise SystemExit("Есть незакоммиченные изменения: выпуск собирается из коммита.")
    commit = _git("rev-parse", "HEAD")
    trusted = trusted_by_people(VERSION, UPDATE_KEYS)
    key = Key(chosen.key)
    if key.public() not in trusted:
        raise SystemExit("Этому ключу не верят программы, которые уже у людей:\n"
                         f"  {key.public()}\nПодпишите одним из прежних:\n  "
                         + "\n  ".join(trusted))

    exe = _build(commit, chosen.msvcp)
    folder = ROOT / "dist" / f"v{VERSION}"
    shutil.rmtree(folder, ignore_errors=True)
    folder.mkdir(parents=True)
    (folder / release.EXE).write_bytes(exe)
    (folder / release.MANIFEST).write_text(
        manifest(VERSION, exe, notes, key, trusted), "utf-8")
    shutil.copy(ROOT / NOTICES, folder)
    (folder / "SHA256SUMS.txt").write_text("".join(
        f"{sha256((folder / name).read_bytes()).hexdigest()}  {name}\n"
        for name in (release.EXE, release.MANIFEST, NOTICES)))
    (ROOT / "dist" / f"v{VERSION}-notes.md").write_text(
        "\n".join(f"- {note}" for note in notes)
        + f"\n\nСкачайте `{release.EXE}` и запустите, установка не нужна. Windows может "
        "предупредить о неизвестном издателе, что с этим делать – в README.\n\n"
        f"SHA-256: `{sha256(exe).hexdigest()}`\n", "utf-8")
    print(f"""
Готово: {folder}

Дальше – руками, это уже публикация:
  git tag v{VERSION} {commit}
  git push origin main v{VERSION}
  gh release create v{VERSION} --repo {REPOSITORY} --verify-tag --title "PDF Tools {VERSION}" \\
    --notes-file dist/v{VERSION}-notes.md dist/v{VERSION}/*""")


if __name__ == "__main__":
    main()
