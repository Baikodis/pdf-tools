"""The one place for the version and for where newer ones come from."""

VERSION = "1.0.0"

REPOSITORY = "Baikodis/pdf-tools"  # on GitHub
HOME = f"https://github.com/{REPOSITORY}"

# Public Ed25519 keys, as hex. An update is taken only if one of them has signed
# it; without a key the program never goes to the network. The private halves are
# not kept anywhere near this repository, see docs/RELEASING.md.
UPDATE_KEYS: tuple[str, ...] = ()
