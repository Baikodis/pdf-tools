"""What a published version is, and how the program convinces itself it is ours.

update.json, a file of every release:

    {"signed": "<the text below>", "signature": "<Ed25519, hex>"}
    {"app": "PDF-Tools", "version": "1.1.0", "size": 30733633, "sha256": "...",
     "notes": ["..."]}

The signature covers the version as well, so an old release cannot be passed off
as a new one, and the hash, so the .exe cannot be another one either. Whoever gets
into the GitHub account still cannot sign.
"""
from __future__ import annotations

import json
import os
import re
from contextlib import suppress
from dataclasses import dataclass
from hashlib import sha256
from pathlib import Path
from typing import Callable

from . import ed25519, net
from .version import HOME, UPDATE_KEYS, VERSION

EXE = "PDF-Tools.exe"
MANIFEST = "update.json"
PREFIX = b"PDF-Tools update 1\n"  # the key signs nothing else in these words

MANIFEST_LIMIT = 64 * 1024
EXE_LIMIT = 300 * 1024 * 1024
MAX_NOTES, MAX_NOTE = 12, 300

_VERSION = re.compile(r"(0|[1-9]\d{0,4})\.(0|[1-9]\d{0,4})\.(0|[1-9]\d{0,4})")


class BadRelease(Exception):
    """Its text is for the person at the window."""


@dataclass(frozen=True)
class Offer:
    version: str
    size: int
    sha256: str
    notes: tuple[str, ...]
    text: str  # the whole signed file, to be checked again after a restart

    @property
    def url(self) -> str:
        return f"{HOME}/releases/download/v{self.version}/{EXE}"

    @property
    def page(self) -> str:
        return f"{HOME}/releases/tag/v{self.version}"


def numbers(version: str) -> tuple[int, ...]:
    if not isinstance(version, str) or not is_version(version):
        raise ValueError(f"not a version: {version!r}")
    return tuple(int(part) for part in version.split("."))


def is_version(text: str) -> bool:
    return _VERSION.fullmatch(text) is not None


def understand(text: str, keys: tuple[str, ...] = UPDATE_KEYS) -> Offer:
    """The offer in update.json, if one of our keys has signed it."""
    try:
        outer = json.loads(text)
        signed, signature = outer["signed"], bytes.fromhex(outer["signature"])
        message = PREFIX + signed.encode("utf-8")
    except (ValueError, KeyError, TypeError, AttributeError, RecursionError):
        raise BadRelease("описание выпуска повреждено.") from None
    if not any(ed25519.verify(bytes.fromhex(key), message, signature) for key in keys):
        raise BadRelease("подпись выпуска не совпала. Ничего не скачано.")
    try:
        inner = json.loads(signed)
        numbers(inner["version"])
        size, digest, notes = inner["size"], inner["sha256"], inner["notes"]
        good = (inner["app"] == "PDF-Tools" and type(size) is int and 0 < size <= EXE_LIMIT
                and re.fullmatch("[0-9a-f]{64}", digest) and isinstance(notes, list)
                and all(isinstance(note, str) for note in notes))
    except (ValueError, KeyError, TypeError, RecursionError):
        good = False
    if not good:
        raise BadRelease("описание выпуска повреждено.")
    short = tuple(" ".join(note.split())[:MAX_NOTE] for note in notes[:MAX_NOTES])
    return Offer(inner["version"], size, digest, short, text)


def newer(offer: Offer, than: str = VERSION) -> bool:
    return numbers(offer.version) > numbers(than)


def latest(read: Callable = net.read) -> Offer:
    """Asks GitHub. The file of the latest release has an address of its own, so
    the API and its limit of requests are not involved."""
    data = bytearray()
    read(f"{HOME}/releases/latest/download/{MANIFEST}", data.extend, MANIFEST_LIMIT)
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError:
        raise BadRelease("описание выпуска повреждено.") from None
    return understand(text)


def download(offer: Offer, target: Path, progress: Callable[[int], None],
             stopped: Callable[[], bool], read: Callable = net.read) -> None:
    """The .exe of the offer as `target`: complete and checked, or not there."""
    try:
        with target.open("xb") as file:
            digest, got = sha256(), 0

            def take(chunk: bytes) -> None:
                nonlocal got
                file.write(chunk)
                digest.update(chunk)
                got += len(chunk)
                progress(got)

            read(offer.url, take, offer.size, stopped)
            if got < offer.size:
                raise net.Offline("связь оборвалась.")
            if digest.hexdigest() != offer.sha256:
                raise BadRelease("скачанный файл не совпал с подписанным. Он удалён, "
                                 "программа прежняя.")
            file.flush()
            os.fsync(file.fileno())
    except BaseException:
        with suppress(OSError):  # held by an antivirus; tidied up some other day
            target.unlink(missing_ok=True)
        raise


def intact(offer: Offer, file: Path) -> bool:
    digest = sha256()
    with file.open("rb") as content:
        while chunk := content.read(1024 * 1024):
            digest.update(chunk)
    return digest.hexdigest() == offer.sha256
