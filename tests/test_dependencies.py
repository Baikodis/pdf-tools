"""What the program needs to run, and what it must not drag into the .exe."""
import ast
import subprocess
import sys
from pathlib import Path

import pytest
from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from app.cli import main as cli_main  # noqa: E402
from conftest import write_pdf  # noqa: E402

EXCLUDES = next(
    ast.literal_eval(node.value)
    for node in ast.parse((ROOT / "PDF-Tools.spec").read_text("utf-8")).body
    if isinstance(node, ast.Assign) and node.targets[0].id == "EXCLUDES"
)

# A None entry makes every import of the module fail, as it does in the .exe.
WITHOUT = f"""
import sys
sys.modules.update(dict.fromkeys({[*EXCLUDES, "pdf2docx"]!r}))
"""


def _run(code: str, *args) -> None:
    done = subprocess.run(
        [sys.executable, "-c", WITHOUT + code, *map(str, args)],
        cwd=ROOT, capture_output=True, text=True,
    )
    assert done.returncode == 0, done.stderr


def test_every_module_loads_without_what_the_exe_lacks():
    _run("""
import importlib, pathlib
for path in pathlib.Path("app").glob("*.py"):
    importlib.import_module("app." + path.stem)
""")


@pytest.mark.parametrize("mode", ["rich", "text"])
def test_word_export_works_without_what_the_exe_lacks(tmp_path, cyrillic_font, mode):
    pdf = write_pdf(tmp_path / "a.pdf", ["Договор оказания услуг"], cyrillic_font)
    out = tmp_path / "a.docx"
    _run("""
from app.cli import main
sys.exit(main(["--pdf", sys.argv[1], "--out", sys.argv[2], "--mode", sys.argv[3]]))
""", pdf, out, mode)
    assert out.stat().st_size > 0


@pytest.mark.parametrize("name", ["PNG", "JPEG", "BMP", "GIF", "TIFF", "WEBP"])
def test_every_promised_picture_opens_and_goes_into_the_pdf(tmp_path, cyrillic_font, name):
    pdf = write_pdf(tmp_path / "a.pdf", ["Договор"], cyrillic_font)
    picture = tmp_path / f"a.{name.lower()}"
    Image.new("RGB", (40, 20), "red").save(picture)
    _run("""
import pymupdf
from app import dnd
from app.images import load_normalised
from app.pdfops import Placement, apply_placements
from pathlib import Path
source, picture, out = sys.argv[1:]
assert dnd.looks_like_image(Path(picture))
image = load_normalised(picture)
apply_placements(source, out, [Placement(0, "", 10, 10, 50, 30, image)], {})
with pymupdf.open(out) as doc:
    assert doc[0].get_images()
""", pdf, picture, tmp_path / "out.pdf")


def test_the_layout_mode_is_gone(tmp_path, capsys):
    with pytest.raises(SystemExit):
        cli_main(["--pdf", "a.pdf", "--out", str(tmp_path / "a.docx"), "--mode", "layout"])
    assert "invalid choice" in capsys.readouterr().err
