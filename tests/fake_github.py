"""A GitHub of our own for the tests: releases over real HTTPS on this computer.

The program is not told about it. Its requests go to github.com as always; the
tests lead them here, by a connection (`Site.ask`) or by a proxy (`Site.proxy`).
"""
from __future__ import annotations

import http.client
import json
import socket
import ssl
import subprocess
import threading
from hashlib import sha256
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit

from app.release import PREFIX

STORE = "release-assets.githubusercontent.com"


def _openssl(*args, **kwargs) -> bytes:
    return subprocess.run(["openssl", *map(str, args)], check=True, capture_output=True,
                          **kwargs).stdout


class Key:
    def __init__(self, folder: Path, name: str = "key") -> None:
        self.file = folder / f"{name}.pem"
        _openssl("genpkey", "-algorithm", "ed25519", "-out", self.file)
        self.public = _openssl("pkey", "-in", self.file, "-pubout", "-outform", "DER")[-32:].hex()

    def sign(self, message: bytes) -> bytes:
        source = self.file.with_suffix(".msg")
        source.write_bytes(message)
        return _openssl("pkeyutl", "-sign", "-inkey", self.file, "-rawin", "-in", source)


def manifest(key: Key, version: str, content: bytes, /, **changes) -> str:
    inner = {"app": "PDF-Tools", "version": version, "size": len(content),
             "sha256": sha256(content).hexdigest(), "notes": ["Новое"], **changes}
    signed = json.dumps(inner, ensure_ascii=False)
    return json.dumps({"signed": signed,
                       "signature": key.sign(PREFIX + signed.encode()).hex()})


class Site:
    """`files` maps «host/path» to bytes, to an address (a redirect) or to a number
    (a status). `cut` ends every download after so many bytes."""

    def __init__(self, folder: Path) -> None:
        self.files: dict[str, bytes | str | int] = {}
        self.cut: int | None = None
        self.slow = threading.Event()  # set: files come by drops
        self.asked: list[str] = []
        self.headers: list[dict[str, str]] = []
        self.authority = folder / "ca.pem"
        self._certificate(folder)
        site = self

        class Handler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def do_GET(self):  # noqa: N802
                site._answer(self)

            def log_message(self, *_args):
                pass

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.server.daemon_threads = True
        self.server.handle_error = lambda *_args: None  # hung up by the program
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        context.load_cert_chain(folder / "site.pem", folder / "site.key")
        self.server.socket = context.wrap_socket(self.server.socket, server_side=True)
        self.port = self.server.server_address[1]
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def _certificate(self, folder: Path) -> None:
        _openssl("req", "-x509", "-newkey", "rsa:2048", "-nodes", "-days", "30",
                 "-subj", "/CN=PDF Tools test authority", "-keyout", folder / "ca.key",
                 "-out", self.authority)
        _openssl("req", "-newkey", "rsa:2048", "-nodes", "-subj", "/CN=github.com",
                 "-keyout", folder / "site.key", "-out", folder / "site.csr")
        names = folder / "names.txt"
        names.write_text("subjectAltName=DNS:github.com,DNS:*.githubusercontent.com\n")
        _openssl("x509", "-req", "-in", folder / "site.csr", "-CA", self.authority,
                 "-CAkey", folder / "ca.key", "-CAcreateserial", "-days", "30",
                 "-extfile", names, "-out", folder / "site.pem")

    def publish(self, version: str, content: bytes, text: str, repository: str) -> None:
        """The addresses GitHub really has, redirects included."""
        base = f"github.com/{repository}/releases"
        self.files.update({
            f"{base}/latest/download/update.json":
                f"https://github.com/{repository}/releases/download/v{version}/update.json",
            f"{base}/download/v{version}/update.json": f"https://{STORE}/{version}/json?sig=a%2Fb",
            f"{base}/download/v{version}/PDF-Tools.exe": f"https://{STORE}/{version}/exe?sig=a%2Fb",
            f"{STORE}/{version}/json": text.encode(),
            f"{STORE}/{version}/exe": content,
        })

    def _answer(self, request) -> None:
        address = f"{request.headers['Host']}{urlsplit(request.path).path}"
        self.asked.append(f"{request.headers['Host']}{request.path}")
        self.headers.append(dict(request.headers))
        found = self.files.get(address, 404)
        if isinstance(found, bytes):
            request.send_response(200)
            request.send_header("Content-Length", str(len(found)))
            request.end_headers()
            self._pour(request, found if self.cut is None else found[:self.cut])
            if self.cut is not None:
                request.close_connection = True
            return
        request.send_response(302 if isinstance(found, str) else found)
        if isinstance(found, str):
            request.send_header("Location", found)
        request.send_header("Content-Length", "0")
        request.end_headers()

    def _pour(self, request, content: bytes) -> None:
        step = 64 * 1024
        try:
            for start in range(0, len(content), step):
                request.wfile.write(content[start:start + step])
                if self.slow.is_set():
                    threading.Event().wait(0.05)
        except OSError:
            pass  # the program has hung up

    def ask(self, url: str) -> _Reply:
        """In place of WinHTTP: the certificate is checked for the name in `url`."""
        parts = urlsplit(url)
        trust = ssl.create_default_context(cafile=str(self.authority))
        plain = socket.create_connection(("127.0.0.1", self.port), timeout=20)
        line = http.client.HTTPConnection(parts.hostname, timeout=20)
        line.sock = trust.wrap_socket(plain, server_hostname=parts.hostname)
        line.request("GET", url.split(parts.hostname, 1)[1])
        return _Reply(line)

    def close(self) -> None:
        self.server.shutdown()
        self.server.server_close()


class _Reply:
    def __init__(self, line: http.client.HTTPConnection) -> None:
        self._line, self._reply = line, line.getresponse()
        self.status = self._reply.status
        self.location = self._reply.headers.get("Location", "")
        length = self._reply.headers.get("Content-Length")
        self.length = None if length is None else int(length)

    def chunks(self):
        while chunk := self._reply.read1(64 * 1024):
            yield chunk

    def close(self) -> None:
        self._line.close()
