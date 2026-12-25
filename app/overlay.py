"""Handing the user's pictures over to the process that writes PDF or Word.

For Word they are not baked into the PDF: the converter has to know them from
the document's own pictures to put them back exactly where they were.
"""
from __future__ import annotations

import json
from dataclasses import replace
from pathlib import Path

from PIL import Image

from . import geometry as geo
from .pdfops import Placement

_FIELDS = ("page", "x0", "y0", "x1", "y1", "angle", "flipped")


def store(placements: list[Placement], folder: str | Path) -> Path:
    rows = []
    for number, placement in enumerate(placements):
        name = f"picture-{number}.png"
        # Barely packed: the file lives for a second and is never sent anywhere.
        placement.image.save(Path(folder) / name, compress_level=1)
        rows.append({field: getattr(placement, field) for field in _FIELDS} | {"file": name})
    listing = Path(folder) / "pictures.json"
    listing.write_text(json.dumps(rows), encoding="utf-8")
    return listing


def load(listing: str | Path) -> list[Placement]:
    listing = Path(listing)
    placements = []
    for row in json.loads(listing.read_text(encoding="utf-8")):
        with Image.open(listing.parent / row.pop("file")) as image:
            image.load()
        placements.append(Placement(image_path="", image=image, **row))
    return placements


def turned_with_page(placement: Placement, width: float, height: float,
                     turns: int) -> Placement:
    """The same picture after its page (of the given size) is turned clockwise."""
    box = geo.quarter_turned(placement.box, width, height, turns)
    return replace(
        placement, x0=box.x0, y0=box.y0, x1=box.x1, y1=box.y1,
        angle=placement.angle + 90 * turns,
    )
