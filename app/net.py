"""One thing only: read a file from GitHub over HTTPS.

The transport is WinHTTP, a part of Windows. It checks certificates against the
system's own list and goes through the system's proxy, and the .exe carries no
OpenSSL that would have to be kept up to date.
"""
from __future__ import annotations

import sys
from typing import Callable, Iterator, Protocol
from urllib.parse import urljoin, urlsplit

AGENT = "PDF-Tools"  # no version and nothing about the computer
MAX_HOPS = 5
CHUNK = 64 * 1024


class NetError(Exception):
    """Its text is for the person at the window, a sentence from a small letter."""


class Offline(NetError):
    pass


class Cancelled(Exception):
    pass


class Reply(Protocol):
    status: int
    location: str
    length: int | None

    def chunks(self) -> Iterator[bytes]: ...
    def close(self) -> None: ...


def allowed(url: str) -> bool:
    """GitHub and the storage it keeps release files in, over HTTPS."""
    try:
        parts = urlsplit(url)
        port = parts.port
    except ValueError:
        return False
    host = parts.hostname or ""
    return (
        parts.scheme == "https" and port in (None, 443)
        and parts.username is None and parts.password is None
        and url.isascii() and url.isprintable() and "\\" not in url and " " not in url
        and (host == "github.com" or host.endswith(".githubusercontent.com"))
    )


def read(url: str, take: Callable[[bytes], None], limit: int,
         stopped: Callable[[], bool] = lambda: False,
         ask: Callable[[str], Reply] | None = None) -> None:
    """Give the file to `take` piece by piece. More than `limit` bytes is an error."""
    ask = ask or _ask_windows
    for _hop in range(MAX_HOPS):
        if stopped():
            raise Cancelled
        if not allowed(url):
            raise NetError("сервер отправил за файлом на чужой адрес.")
        reply = ask(url)
        try:
            if reply.status in (301, 302, 303, 307, 308):
                url = urljoin(url, reply.location)
                continue
            _expect_file(reply.status)
            if reply.length is not None and reply.length > limit:
                raise NetError("файл больше, чем должен быть.")
            got = 0
            for chunk in reply.chunks():
                if stopped():
                    raise Cancelled
                got += len(chunk)
                if got > limit:
                    raise NetError("файл больше, чем должен быть.")
                take(chunk)
            if reply.length is not None and got != reply.length:
                raise Offline("связь оборвалась.")
            return
        finally:
            reply.close()
    raise NetError("сервер слишком долго водит по адресам.")


def _expect_file(status: int) -> None:
    if status == 200:
        return
    if status == 404:
        raise NetError("на GitHub нет ни одного выпуска программы.")
    if status in (403, 429):
        raise NetError("GitHub временно ограничил запросы с этого адреса. Попробуйте через час.")
    if status == 407:
        raise NetError("прокси-сервер сети требует пароль.")
    raise NetError(f"GitHub ответил ошибкой {status}. Попробуйте позже.")


# ---- WinHTTP ---------------------------------------------------------------

_AUTOMATIC_PROXY = 4
_SECURE = 0x00800000
_DISABLE_FEATURE, _NO_COOKIES, _NO_REDIRECTS = 63, 1, 2
_PROTOCOLS, _TLS12, _TLS13 = 84, 0x800, 0x2000
_STATUS, _LENGTH, _LOCATION = 19, 5, 33
_TIMEOUTS = (10_000, 10_000, 15_000, 30_000)  # name, connection, sending, waiting

_CERTIFICATE = {12037, 12038, 12044, 12045, 12055, 12057, 12157, 12169, 12170, 12175, 12179}


def _failure(code: int) -> NetError:
    if code == 12002:
        return Offline("GitHub не отвечает.")
    if code in _CERTIFICATE:
        return NetError("не удалось проверить, что отвечает именно GitHub. Проверьте дату "
                        "на компьютере; в рабочей сети спросите администратора.")
    return Offline("нет связи с GitHub. Проверьте интернет.")


def _winhttp():
    import ctypes
    from ctypes import wintypes as w

    # From System32 only: the program often lives in «Загрузки», where a file of
    # that name may have been left by anybody.
    lib = ctypes.WinDLL("winhttp.dll", use_last_error=True, winmode=0x800)
    handle, text, number = ctypes.c_void_p, w.LPCWSTR, w.DWORD
    for name, result, *args in (
            ("WinHttpOpen", handle, text, number, text, text, number),
            ("WinHttpSetTimeouts", w.BOOL, handle, *[ctypes.c_int] * 4),
            ("WinHttpSetOption", w.BOOL, handle, number, w.LPVOID, number),
            ("WinHttpConnect", handle, handle, text, w.WORD, number),
            ("WinHttpOpenRequest", handle, handle, text, text, text, text, w.LPVOID, number),
            ("WinHttpSendRequest", w.BOOL, handle, text, number, w.LPVOID, number, number,
             ctypes.c_size_t),
            ("WinHttpReceiveResponse", w.BOOL, handle, w.LPVOID),
            ("WinHttpQueryHeaders", w.BOOL, handle, number, text, w.LPVOID, w.LPDWORD, w.LPDWORD),
            ("WinHttpReadData", w.BOOL, handle, w.LPVOID, number, w.LPDWORD),
            ("WinHttpCloseHandle", w.BOOL, handle)):
        function = getattr(lib, name)
        function.restype, function.argtypes = result, args
    return lib


class _ask_windows:  # noqa: N801 - it is called like a function
    """One request. Redirects come back to `read`, which looks where they lead."""

    def __init__(self, url: str) -> None:
        if sys.platform != "win32":
            raise NetError("обновление работает только в Windows.")
        import ctypes

        self._c, self._lib, self._open = ctypes, _winhttp(), []
        parts = urlsplit(url)
        path = parts.path or "/"
        if parts.query:
            path += "?" + parts.query
        try:
            session = self._keep(
                self._lib.WinHttpOpen(AGENT, _AUTOMATIC_PROXY, None, None, 0))
            self._check(self._lib.WinHttpSetTimeouts(session, *_TIMEOUTS))
            # An old Windows knows no TLS 1.3 and refuses the pair.
            if not self._option(session, _PROTOCOLS, _TLS12 | _TLS13):
                self._check(self._option(session, _PROTOCOLS, _TLS12))
            server = self._keep(
                self._lib.WinHttpConnect(session, parts.hostname, parts.port or 443, 0))
            self._request = self._keep(self._lib.WinHttpOpenRequest(
                server, "GET", path, None, None, None, _SECURE))
            self._check(self._option(
                self._request, _DISABLE_FEATURE, _NO_COOKIES | _NO_REDIRECTS))
            self._check(self._lib.WinHttpSendRequest(self._request, None, 0, None, 0, 0, 0))
            self._check(self._lib.WinHttpReceiveResponse(self._request, None))
            self.status = int(self._header(_STATUS) or 0)
            self.location = self._header(_LOCATION) or ""
            length = self._header(_LENGTH) or ""
            self.length = int(length) if length.isdecimal() else None
        except BaseException:
            self.close()
            raise

    def _check(self, good) -> None:
        if not good:
            raise _failure(self._c.get_last_error())

    def _keep(self, handle):
        self._check(handle)
        self._open.append(handle)
        return handle

    def _option(self, handle, option: int, value: int) -> bool:
        data = self._c.c_ulong(value)
        return bool(self._lib.WinHttpSetOption(
            handle, option, self._c.byref(data), self._c.sizeof(data)))

    def _header(self, which: int) -> str | None:
        size = self._c.c_ulong(0)
        self._lib.WinHttpQueryHeaders(self._request, which, None, None,
                                      self._c.byref(size), None)
        if not size.value:
            return None
        text = self._c.create_unicode_buffer(size.value // 2 + 1)
        if not self._lib.WinHttpQueryHeaders(self._request, which, None, text,
                                             self._c.byref(size), None):
            return None
        return text.value

    def chunks(self) -> Iterator[bytes]:
        data, got = self._c.create_string_buffer(CHUNK), self._c.c_ulong(0)
        while True:
            self._check(self._lib.WinHttpReadData(
                self._request, data, CHUNK, self._c.byref(got)))
            if not got.value:
                return
            yield data.raw[:got.value]

    def close(self) -> None:
        while self._open:
            self._lib.WinHttpCloseHandle(self._open.pop())
