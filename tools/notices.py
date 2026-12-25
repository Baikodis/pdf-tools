"""Writes THIRD-PARTY-NOTICES.txt from the libraries that go into the .exe:

    python3 tools/notices.py <folder of the Windows Python>
"""
import sys
from pathlib import Path

HEAD = """\
PDF-Tools.exe contains the works listed here. Its own code is under the GNU
Affero General Public License 3.0 or later, see LICENSE.txt.

PyMuPDF 1.26.7 with MuPDF 1.26.12, copyright Artifex Software, Inc.
    GNU Affero General Public License 3.0, the text is in LICENSE.txt.
    Used unchanged. Source: https://pypi.org/project/PyMuPDF/1.26.7/#files and
    https://mupdf.com/releases (or https://github.com/ArtifexSoftware/mupdf).
    MuPDF in its turn contains Brotli, FreeType, Gumbo, HarfBuzz, jbig2dec,
    Leptonica, libjpeg, Little CMS, OpenJPEG, Tesseract, Zint, zlib and ZXing;
    their notices are in the folder "thirdparty" of the MuPDF source.
PyInstaller 6.22.3 (its loader), copyright PyInstaller Development Team and others
    GPL 2.0 or later with an exception that lets the loader be distributed
    within any program. Source: https://github.com/pyinstaller/pyinstaller
msvcp140.dll, if this build carries it, and vcruntime140.dll, copyright Microsoft
    Distributed under the terms of Microsoft, unchanged. These files are not
    covered by the licence of PDF Tools.

The rest follows with the full texts of the licences.
"""
PACKAGES = ("pillow", "lxml", "python_docx", "tkinterdnd2", "typing_extensions")


def main(python: Path) -> None:
    parts = [HEAD]

    def add(title: str, text: str) -> None:
        lines = (line.rstrip() for line in text.replace("\f", "").splitlines())
        parts.append("\n".join(["=" * 78, title, "=" * 78, "", *lines, ""]))

    for name in PACKAGES:
        info, = (python / "Lib" / "site-packages").glob(f"{name}-*.dist-info")
        for file in sorted((info / "licenses").iterdir()):
            add(info.name.removesuffix(".dist-info").replace("-", " "),
                file.read_text("utf-8"))
    # Only its files carry the licence; the wheel has that of the wrapper alone.
    tkdnd = python / "Lib/site-packages/tkinterdnd2/tkdnd/win-x64/tkdnd.tcl"
    lines = tkdnd.read_text("utf-8").splitlines()
    first = lines.index("# This software is copyrighted by:")
    last = next(n for n in range(first, len(lines)) if not lines[n].startswith("#"))
    add("tkdnd, the library within tkinterdnd2",
        "\n".join(line[2:] for line in lines[first:last]).rstrip())
    add("Python 3.12, with the libraries it is built with",
        (python / "LICENSE.txt").read_text("utf-8"))
    add("Tcl/Tk 8.6", (python / "tcl" / "tk8.6" / "license.terms").read_text("utf-8"))
    target = Path(__file__).resolve().parents[1] / "THIRD-PARTY-NOTICES.txt"
    target.write_text("\n".join(parts), "utf-8")


if __name__ == "__main__":
    main(Path(sys.argv[1]))
