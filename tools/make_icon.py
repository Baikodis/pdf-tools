"""Draws PDF-Tools.ico, the icon of the .exe, with the code that draws the window's.

Run it after a change of app_icon() in app/glyphs.py: python tools/make_icon.py
"""
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
from app.glyphs import app_icon  # noqa: E402

SIZES = (16, 24, 32, 48, 256)
ICON = HERE / "PDF-Tools.ico"


def write(target=ICON) -> None:
    looks = [app_icon(side) for side in SIZES]
    looks[-1].save(target, "ICO", sizes=[look.size for look in looks],
                   append_images=looks[:-1])


if __name__ == "__main__":
    write()
