"""Which key was pressed, whatever the keyboard layout.

Tk names a key by the letter it types, so in the Russian layout Ctrl+C arrives
as Ctrl+С and an ordinary binding stays silent. Windows also reports the key
itself; elsewhere the Russian letter of the same key is looked up.
"""
from __future__ import annotations

_WINDOWS = {ord(letter): letter.lower() for letter in "ACDOSVXYZ"} | {
    187: "plus", 107: "plus", 189: "minus", 109: "minus",
    ord("0"): "0", 96: "0", ord("1"): "1", 97: "1",
}
_NAMES = {
    "Cyrillic_ef": "a", "Cyrillic_es": "c", "Cyrillic_ve": "d", "Cyrillic_shcha": "o", "Cyrillic_yeru": "s",
    "Cyrillic_em": "v", "Cyrillic_che": "x", "Cyrillic_en": "y", "Cyrillic_ya": "z",
    # Tk 8 spells the signs out, Tk 9 gives them as they are.
    "=": "plus", "+": "plus", "-": "minus", "_": "minus",
    "equal": "plus", "KP_Add": "plus", "underscore": "minus", "KP_Subtract": "minus",
    "KP_0": "0", "KP_1": "1",
}


def key_name(keysym: str, keycode: int, windows: bool) -> str:
    """"c", "plus", "Delete"… – the Latin letter or the Tk name of the key."""
    if windows and keycode in _WINDOWS:
        return _WINDOWS[keycode]
    if keysym.startswith("Cyrillic_"):
        keysym = keysym.lower().capitalize()  # with Shift or Caps Lock on
    name = _NAMES.get(keysym, keysym)
    return name.lower() if len(name) == 1 else name
