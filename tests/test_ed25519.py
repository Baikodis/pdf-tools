"""The signature check against the vectors of RFC 8032 and against OpenSSL."""
import pytest

from app import ed25519
from fake_github import Key

# RFC 8032, 7.1: public key, message, signature
VECTORS = [
    ("d75a980182b10ab7d54bfed3c964073a0ee172f3daa62325af021a68f707511a", "",
     "e5564300c360ac729086e2cc806e828a84877f1eb8e5d974d873e065224901555fb8821590a33bac"
     "c61e39701cf9b46bd25bf5f0595bbe24655141438e7a100b"),
    ("3d4017c3e843895a92b70aa74d1b7ebc9c982ccf2ec4968cc0cd55f12af4660c", "72",
     "92a009a9f0d4cab8720e820b5f642540a2b27b5416503f8fb3762223ebdb69da085ac1e43e15996e"
     "458f3613d0f11d8c387b2eaeb4302aeeb00d291612bb0c00"),
    ("fc51cd8e6218a1a38da47ed00230f0580816ed13ba3303ac5deb911548908025", "af82",
     "6291d657deec24024827e69c3abe01a30ce548a284743a445e3680d7db5ac3ac18ff9b538d16f290"
     "ae67f760984dc6594a7c15e9716ed28dc027beceea1ec40a"),
]


@pytest.mark.parametrize("key,message,signature", VECTORS)
def test_the_vectors_of_the_standard(key, message, signature):
    key, message, signature = map(bytes.fromhex, (key, message, signature))
    assert ed25519.verify(key, message, signature)
    assert not ed25519.verify(key, message + b"!", signature)
    for spot in (0, 31, 32, 63):
        spoiled = bytearray(signature)
        spoiled[spot] ^= 1
        assert not ed25519.verify(key, message, bytes(spoiled))


def test_agrees_with_openssl(tmp_path):
    ours, other = Key(tmp_path, "ours"), Key(tmp_path, "other")
    for message in (b"x", "Обновление".encode(), bytes(5000)):
        signature = ours.sign(message)
        assert ed25519.verify(bytes.fromhex(ours.public), message, signature)
        assert not ed25519.verify(bytes.fromhex(other.public), message, signature)


def test_a_signature_has_one_spelling():
    """S + L would pass the equation too."""
    key, message, signature = map(bytes.fromhex, VECTORS[1])
    order = 2 ** 252 + 27742317777372353535851937790883648493
    again = int.from_bytes(signature[32:], "little") + order
    assert not ed25519.verify(key, message, signature[:32] + again.to_bytes(32, "little"))


@pytest.mark.parametrize("y", [1, 0, 2 ** 255 - 20, 2 ** 255 - 19, 2 ** 255 - 18])
def test_a_key_of_small_order_opens_nothing(y):
    key = y.to_bytes(32, "little")
    assert not ed25519.verify(key, b"x", key + bytes(32))
    neutral = (1).to_bytes(32, "little")
    assert not ed25519.verify(key, b"x", neutral + bytes(32))


@pytest.mark.parametrize("key,signature", [(b"", bytes(64)), (bytes(32), b""), (bytes(31), bytes(64))])
def test_wrong_lengths(key, signature):
    assert not ed25519.verify(key, b"", signature)


def test_a_point_has_one_spelling():
    one, prime = 1, 2 ** 255 - 19
    assert ed25519._point(one.to_bytes(32, "little"))
    assert ed25519._point((prime + one).to_bytes(32, "little")) is None
