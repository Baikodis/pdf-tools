"""Finding and downloading a release: what is taken and, above all, what is not."""
import json

import pytest

from app import net, release
from app.version import HOME, REPOSITORY
from fake_github import STORE, Key, Site, manifest

NEW = b"MZ" + bytes(range(256)) * 2000


@pytest.fixture(scope="module")
def keys(tmp_path_factory):
    folder = tmp_path_factory.mktemp("keys")
    return Key(folder, "ours"), Key(folder, "thief")


@pytest.fixture
def key(keys, monkeypatch):
    monkeypatch.setattr(release.understand, "__defaults__", ((keys[0].public,),))
    return keys[0]


@pytest.fixture(scope="module")
def shared_site(tmp_path_factory):
    site = Site(tmp_path_factory.mktemp("site"))
    yield site
    site.close()


@pytest.fixture
def site(shared_site):
    shared_site.files.clear()
    shared_site.asked.clear()
    shared_site.headers.clear()
    shared_site.cut = None
    shared_site.slow.clear()
    return shared_site


@pytest.fixture
def read(site):
    return lambda *args: net.read(*args, ask=site.ask)


def _download(offer, target, read, progress=lambda _got: None, stopped=lambda: False):
    release.download(offer, target, progress, stopped, read)


def test_a_newer_release_is_found_and_downloaded(site, read, key, tmp_path):
    site.publish("1.1.0", NEW, manifest(key, "1.1.0", NEW, notes=["Быстрее", "Тише"]), REPOSITORY)
    offer = release.latest(read)
    assert (offer.version, offer.size, offer.notes) == ("1.1.0", len(NEW), ("Быстрее", "Тише"))
    assert release.newer(offer, "1.0.9")
    seen = []
    _download(offer, tmp_path / "x", read, seen.append)
    assert (tmp_path / "x").read_bytes() == NEW
    assert seen == sorted(seen) and seen[-1] == len(NEW)
    assert release.intact(offer, tmp_path / "x")


def test_a_request_says_nothing_about_the_person_or_the_program(site, read, key):
    site.publish("1.1.0", NEW, manifest(key, "1.1.0", NEW), REPOSITORY)
    release.latest(read)
    assert site.asked[0] == f"github.com/{REPOSITORY}/releases/latest/download/update.json"
    assert net.AGENT == "PDF-Tools"


@pytest.mark.parametrize("ours,theirs,is_newer", [
    ("1.0.0", "1.0.0", False), ("1.0.0", "0.9.9", False), ("1.1.0", "1.0.9", False),
    ("1.9.0", "1.10.0", True), ("1.0.0", "1.0.1", True), ("1.9.9", "2.0.0", True)])
def test_versions_are_compared_as_numbers(key, ours, theirs, is_newer):
    assert release.newer(release.understand(manifest(key, theirs, NEW)), ours) is is_newer


def test_another_key_is_not_ours(site, read, key, keys):
    site.publish("1.1.0", NEW, manifest(keys[1], "1.1.0", NEW), REPOSITORY)
    with pytest.raises(release.BadRelease, match="подпись"):
        release.latest(read)


def test_without_keys_nothing_is_ours(key):
    with pytest.raises(release.BadRelease, match="подпись"):
        release.understand(manifest(key, "1.1.0", NEW), ())


@pytest.mark.parametrize("old,new", [
    ('1.1.0', '1.2.0'), ('"size\\": ', '"size\\": 1'), ('Новое', 'Другое')])
def test_a_signed_text_cannot_be_edited(key, old, new):
    text = json.dumps(json.loads(manifest(key, "1.1.0", NEW)), ensure_ascii=False)
    assert old in text
    with pytest.raises(release.BadRelease, match="подпись"):
        release.understand(text.replace(old, new))


def test_a_signature_of_something_else_is_no_good(key):
    """The key signs a mark of its own before the text."""
    signed = json.loads(manifest(key, "1.1.0", NEW))["signed"]
    bare = json.dumps({"signed": signed, "signature": key.sign(signed.encode()).hex()})
    with pytest.raises(release.BadRelease, match="подпись"):
        release.understand(bare)


@pytest.mark.parametrize("changes", [
    {"app": "Other"}, {"version": "1.1"}, {"version": "../1.1.0"}, {"version": 1},
    {"version": "1.1.0\n"}, {"version": "٣.1.0"}, {"size": 0}, {"size": -1}, {"size": True},
    {"size": 10 ** 12}, {"size": "5"}, {"sha256": "ab"}, {"sha256": 5}, {"notes": "x"},
    {"notes": [1]}])
def test_nonsense_is_refused_even_when_signed(key, changes):
    with pytest.raises(release.BadRelease, match="повреждено"):
        release.understand(manifest(key, "1.1.0", NEW, **changes))


@pytest.mark.parametrize("text", [
    "", "[]", "null", "{}", '{"signed": 1, "signature": ""}', '{"signed": "x", "signature": "zz"}',
    '{"signed": "\\ud800", "signature": ""}', "[" * 60000])
def test_garbage_instead_of_the_manifest(key, text):
    with pytest.raises(release.BadRelease):
        release.understand(text)


def test_a_replaced_exe_is_thrown_away(site, read, key, tmp_path):
    site.publish("1.1.0", NEW, manifest(key, "1.1.0", NEW), REPOSITORY)
    site.files[f"{STORE}/1.1.0/exe"] = NEW[:-1] + b"!"
    with pytest.raises(release.BadRelease, match="не совпал"):
        _download(release.latest(read), tmp_path / "x", read)
    assert not list(tmp_path.iterdir())


def test_a_longer_exe_is_cut_off_at_once(site, read, key, tmp_path):
    site.publish("1.1.0", NEW, manifest(key, "1.1.0", NEW), REPOSITORY)
    site.files[f"{STORE}/1.1.0/exe"] = NEW * 3
    with pytest.raises(net.NetError, match="больше"):
        _download(release.latest(read), tmp_path / "x", read)
    assert not list(tmp_path.iterdir())


def test_a_shorter_exe(site, read, key, tmp_path):
    site.publish("1.1.0", NEW, manifest(key, "1.1.0", NEW), REPOSITORY)
    site.files[f"{STORE}/1.1.0/exe"] = NEW[:-5]
    with pytest.raises(net.Offline):
        _download(release.latest(read), tmp_path / "x", read)
    assert not list(tmp_path.iterdir())


def test_a_broken_connection_leaves_nothing(site, read, key, tmp_path):
    site.publish("1.1.0", NEW, manifest(key, "1.1.0", NEW), REPOSITORY)
    offer = release.latest(read)
    site.cut = 100_000
    with pytest.raises(net.Offline, match="оборвалась"):
        _download(offer, tmp_path / "x", read)
    assert not list(tmp_path.iterdir())


def test_cancelling_leaves_nothing(site, read, key, tmp_path):
    site.publish("1.1.0", NEW, manifest(key, "1.1.0", NEW), REPOSITORY)
    got = []
    with pytest.raises(net.Cancelled):
        _download(release.latest(read), tmp_path / "x", read, got.append, lambda: bool(got))
    assert not list(tmp_path.iterdir())


@pytest.mark.parametrize("url,good", [
    ("https://github.com/a/b", True),
    ("https://objects.githubusercontent.com/x?a=%2F", True),
    ("https://release-assets.githubusercontent.com:443/x", True),
    ("http://github.com/a", False),
    ("https://github.com.evil.org/", False),
    ("https://evil.org/github.com", False),
    ("https://evilgithubusercontent.com/", False),
    ("https://githubusercontent.com/", False),
    ("https://github.com@evil.org/", False),
    ("https://user:x@github.com/", False),
    ("https://github.com:8443/", False),
    ("https://github.com:x/", False),
    ("https://gist.github.com/", False),
    ("https://evil.org\\@github.com/", False),
    ("https://github.com/a b", False),
    ("https://github.com/\r\nHost: x", False),
    ("file:///etc/passwd", False),
    ("//github.com/", False),
    ("", False)])
def test_only_github_over_https(url, good):
    assert net.allowed(url) is good


@pytest.mark.parametrize("where", [
    "http://github.com/x", "https://example.org/x", "//example.org/x", "ftp://github.com/x"])
def test_a_redirect_elsewhere_is_not_followed(site, read, where):
    site.files["github.com/a"] = where
    with pytest.raises(net.NetError, match="чужой адрес"):
        read("https://github.com/a", bytearray().extend, 10)
    assert len(site.asked) == 1


def test_a_circle_of_redirects_ends(site, read):
    site.files["github.com/a"] = "https://github.com/a"
    with pytest.raises(net.NetError):
        read("https://github.com/a", bytearray().extend, 10)
    assert len(site.asked) == net.MAX_HOPS


@pytest.mark.parametrize("status,words", [
    (404, "ни одного выпуска"), (403, "ограничил"), (429, "ограничил"), (500, "500")])
def test_what_github_may_answer(site, read, status, words):
    site.files[f"github.com/{REPOSITORY}/releases/latest/download/update.json"] = status
    with pytest.raises(net.NetError, match=words):
        release.latest(read)


def test_a_huge_manifest_is_not_read(site, read):
    site.files["github.com/a"] = bytes(release.MANIFEST_LIMIT + 1)
    with pytest.raises(net.NetError, match="больше"):
        read("https://github.com/a", bytearray().extend, release.MANIFEST_LIMIT)


def test_the_addresses_are_ours(key):
    offer = release.understand(manifest(key, "1.1.0", NEW))
    assert offer.url == f"{HOME}/releases/download/v1.1.0/PDF-Tools.exe"
    assert net.allowed(offer.url)


class _Reply:
    status, location = 200, ""

    def __init__(self, length, *chunks):
        self.length, self._chunks = length, chunks

    def chunks(self):
        return iter(self._chunks)

    def close(self):
        pass


@pytest.mark.parametrize("length,chunks,error,words", [
    (None, [b"12345", b"67"], net.NetError, "больше"),  # it does not say how much is coming
    (6, [b"1234"], net.Offline, "оборвалась"),
])
def test_a_reply_of_another_length(length, chunks, error, words):
    with pytest.raises(error, match=words):
        net.read("https://github.com/x", lambda _chunk: None, 6,
                 ask=lambda _url: _Reply(length, *chunks))
