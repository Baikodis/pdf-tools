"""Builds dist/PDF-Tools.exe, or the dist/PDF-Tools folder with `-- --folder`."""
import os
import re
import sys
from pathlib import Path
from struct import calcsize

if sys.platform != "win32" or calcsize("P") != 8:
    raise SystemExit("Build PDF-Tools.exe with 64-bit Windows Python.")

# Optional parts of the libraries the program never reaches. The test
# test_dependencies.py runs the program without every one of them.
EXCLUDES = [
    "numpy", "cv2", "fontTools",
    # AVIF, colour profiles and drawing of text
    "PIL._avif", "PIL.AvifImagePlugin", "PIL._imagingcms", "PIL.ImageCms",
    "PIL._imagingft",
    # python-docx needs lxml.etree only
    "lxml.builder", "lxml.html", "lxml.isoschematron", "lxml.objectify", "lxml.sax",
    # the network is Windows' own, see app/net.py: no OpenSSL to keep up to date
    "ssl", "_ssl", "_hashlib", "_socket", "asyncio", "http", "ftplib", "xmlrpc",
    "multiprocessing", "socketserver",
    "doctest", "pdb", "pydoc", "pydoc_data", "unittest",
]
# Tcl's clock, demo pictures and translations into other languages, encodings no
# Windows uses, the unpacked copy of python-docx's template.
JUNK = re.compile(
    r"_tcl_data/(tzdata|http1\.0|opt0\.4)/"
    r"|_tcl_data/encoding/(?!cp|iso8859|ascii|symbol|utf)"
    r"|_t(cl|k)_data/msgs/(?!en|ru)"
    r"|_tk_data/images/"
    r"|tcl8/.*/(tcltest|http|shell)-"
    r"|docx/templates/default-docx-template/"
    r"|.*\.lib$"
)

root = Path(SPECPATH)
analysis = Analysis([str(root / "run.py")], pathex=[str(root)], excludes=EXCLUDES)


def needed(entry):
    return not JUNK.match(entry[0].replace("\\", "/"))


# PyMuPDF needs a DLL that Windows has only with the Visual C++ runtime installed.
# Microsoft lets those distribute it who have accepted the terms of Visual Studio.
# If that is you, give the path to your copy: VC/Redist/MSVC/<version>/x64/
# Microsoft.VC143.CRT/msvcp140.dll in the folder of Visual Studio.
# Without it the program uses the one in Windows, or says where to get it.
msvcp = os.environ.get("PDF_TOOLS_MSVCP")
binaries = [entry for entry in analysis.binaries
            if not entry[0].lower().startswith(("msvcp", "concrt"))]
if msvcp:
    if not Path(msvcp).is_file():
        raise SystemExit(f"PDF_TOOLS_MSVCP: no such file: {msvcp}")
    binaries.append(("msvcp140.dll", msvcp, "BINARY"))
print("msvcp140.dll:", msvcp or "not included")
datas = [entry for entry in analysis.datas if needed(entry)]
datas += [(name, str(root / name), "DATA") for name in ("LICENSE.txt", "THIRD-PARTY-NOTICES.txt")]

folder = "--folder" in sys.argv
contents = [binaries, datas]
exe = EXE(
    PYZ(analysis.pure),
    analysis.scripts,
    *([] if folder else contents),
    exclude_binaries=folder,
    name="PDF-Tools",
    icon=str(root / "tools" / "PDF-Tools.ico"),  # drawn by tools/make_icon.py
    console=False,
    upx=False,
)
if folder:
    COLLECT(exe, *contents, name="PDF-Tools", upx=False)
