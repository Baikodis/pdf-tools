"""Converting a PDF into a Word document as a normal, formatted flow of text.

Rebuilding the page geometry takes tables of a pinned height, and Word
then draws only what fits into them - the reader gets half a page. This module
gives up on reproducing the scaffolding and reproduces the *typography*: the
paper size and margins, the typeface and its size, weight and colour, the
alignment, indents, lists and pictures. What comes out is an ordinary Word
document a person can edit, and it looks like the original.
"""
from __future__ import annotations

import math
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

import pymupdf

from . import geometry as geo
from .geometry import Box
from .pdfops import MAX_PIXELS_PER_POINT, Placement, draw_picture

ProgressFn = Callable[[int, int], None]

BOLD_FLAG = 1 << 4
ITALIC_FLAG = 1 << 1
BULLETS = ("•", "▪", "‣", "·", "–", "-", "—")
# Centring is judged against the text area of the page, not the sheet: a document
# with equal margins would otherwise look centred from top to bottom.
CENTRE_TOLERANCE_SHARE = 0.06
# A centred line has visible air on its left; a body paragraph starts at the margin.
MIN_CENTRE_INSET_SHARE = 0.015
# A line reaching this close to the right edge of the text area counts as full.
FULL_LINE_SHARE = 0.985
# Text this much larger than the body is treated as a heading.
HEADING_RATIO = 1.25
# Text covering less of the sheet than this says nothing about its right margin.
NARROW_TEXT_SHARE = 0.5
# A vertical gap wider than this many line heights starts a new paragraph.
PARAGRAPH_GAP_RATIO = 0.45
# A line ending this far short of the block's right edge ends its paragraph.
SHORT_LINE_SHARE = 0.85
# Indents smaller than this are typesetting noise, not a deliberate shift.
MIN_INDENT_PT = 6.0
# Air between paragraphs is carried over. Of a big gap a share is held back: lines
# come out a little taller in Word, and what is at the bottom must still fit.
FULL_GAP_PT = 24.0
BIG_GAP_SHARE = 0.9
# A picture and a line of text are side by side if they share this much height.
MIN_SHARED_ROWS_PT = 3.0
MIN_MARGIN_PT = 18.0
# Word sets lines a hair looser. Without some room at the bottom the last line of
# a full page would slide onto a sheet of its own; the pages are split explicitly.
BOTTOM_SLACK_PT = 28.0
# A ruled line is thin, reasonably long, and sits just under the baseline.
MAX_RULE_THICKNESS_PT = 2.0
MIN_RULE_LENGTH_PT = 8.0
RULE_ABOVE_BASELINE_PT = 3.0
RULE_BELOW_BASELINE_PT = 8.0
# A line covering this much of a piece of text is underlining it.
UNDERLINE_COVER_SHARE = 0.6
# Rough width of a space, as a share of the type size - used to fill a blank rule.
SPACE_WIDTH_SHARE = 0.25
# «3.», «3)» and the «2.2.1.» of contracts.
NUMBERED = re.compile(r"^\s*\d{1,2}(\.\d{1,2}){0,3}\s*[.)]\s")

# Font names inside a PDF are mangled: subset prefixes, PostScript suffixes and
# style tails. Word needs the family a person would pick from the font list.
FAMILIES = (
    "Times New Roman", "Courier New", "Segoe UI", "Liberation Serif",
    "Liberation Sans", "Liberation Mono", "DejaVu Sans", "DejaVu Serif",
    "PT Sans", "PT Serif", "Trebuchet MS", "Comic Sans MS", "Franklin Gothic",
    "Book Antiqua", "Bookman Old Style", "Century Gothic", "Palatino",
    "Cambria", "Calibri", "Georgia", "Tahoma", "Verdana", "Garamond",
    "Helvetica", "Consolas", "Roboto", "Arial", "Symbol", "Wingdings",
)
_TAIL = re.compile(r"(PSMT|PS|MT|MS)$")


def _key(name: str) -> str:
    return re.sub(r"[^a-z]", "", name.lower())


def font_family(raw: str | None) -> str | None:
    """«ABCDEF+TimesNewRomanPS-BoldMTBo» -> «Times New Roman»."""
    if not raw:
        return None
    name = raw.split("+", 1)[-1]
    key = _key(name)
    for family in sorted(FAMILIES, key=len, reverse=True):
        if key.startswith(_key(family)):
            return family
    base = _TAIL.sub("", re.split(r"[-,]", name)[0])
    spaced = re.sub(r"(?<=[a-zа-я])(?=[A-ZА-Я])", " ", base).strip()
    return spaced or None


def horizontal_rules(page: pymupdf.Page) -> list[tuple[float, float, float]]:
    """The ruled lines drawn on the page, as (x0, x1, y).

    Forms leave blanks to sign on and underline printed names, and both are
    vector strokes - the text layer knows nothing about them, so a conversion
    that only reads text hands back a document with nowhere to sign.
    """
    rules: list[tuple[float, float, float]] = []
    try:
        drawings = page.get_drawings()
    except Exception:  # a drawing PyMuPDF cannot parse must not lose the page
        return rules
    for drawing in drawings:
        rect = drawing["rect"]
        if rect.height > MAX_RULE_THICKNESS_PT or rect.width < MIN_RULE_LENGTH_PT:
            continue  # a page border is tall, a tick mark is short
        rules.append((rect.x0, rect.x1, (rect.y0 + rect.y1) / 2))
    return rules


def rule_width_under(rules, x0: float, x1: float, bottom: float) -> float:
    """How much of the span x0..x1 is ruled just below the given baseline."""
    if x1 <= x0:
        return 0.0
    covered = 0.0
    for left, right, y in rules:
        if not bottom - RULE_ABOVE_BASELINE_PT <= y <= bottom + RULE_BELOW_BASELINE_PT:
            continue
        covered += max(min(right, x1) - max(left, x0), 0.0)
    return covered


def _span_style(spans: list[dict]) -> tuple[float, bool, bool]:
    """Dominant size and weight of a line, weighted by how much text each span has."""
    if not spans:
        return 0.0, False, False
    total = sum(len(s.get("text", "")) for s in spans) or 1
    size = sum(s.get("size", 0) * len(s.get("text", "")) for s in spans) / total
    bold = sum(len(s["text"]) for s in spans if s.get("flags", 0) & BOLD_FLAG) * 2 > total
    italic = sum(len(s["text"]) for s in spans if s.get("flags", 0) & ITALIC_FLAG) * 2 > total
    return size, bold, italic


def _line_text(line: dict) -> str:
    return "".join(span.get("text", "") for span in line.get("spans", []))


def same_visual_line(previous: dict, line: dict) -> bool:
    """Two «lines» of one block that a reader sees as one.

    PyMuPDF starts a new line whenever the typeface or the horizontal position
    jumps, so a heading followed by a bold value, or a signature row with tab
    stops, arrives as several lines sharing one baseline.
    """
    top, bottom = previous["bbox"][1], previous["bbox"][3]
    middle = (line["bbox"][1] + line["bbox"][3]) / 2
    if not top <= middle <= bottom:
        return False
    return line["bbox"][0] >= previous["bbox"][0]


def split_into_paragraphs(lines: list[dict], block_width: float) -> list[list[dict]]:
    """Cut one PyMuPDF block into the paragraphs a reader would see.

    A block often holds a whole column, so the text arrives as one slab unless
    it is split on the cues people actually use: blank space between paragraphs,
    list markers, and a short line finishing the previous thought.
    """
    groups: list[list[dict]] = []
    previous: dict | None = None
    for line in lines:
        text = _line_text(line).strip()
        if not text:
            continue
        starts_new = previous is None
        if previous is not None and same_visual_line(previous, line):
            starts_new = False
        elif previous is not None:
            height = max(previous["bbox"][3] - previous["bbox"][1], 1.0)
            gap = line["bbox"][1] - previous["bbox"][3]
            prev_text = _line_text(previous).rstrip()
            short_before = (
                previous["bbox"][2] - previous["bbox"][0]
                < block_width * SHORT_LINE_SHARE
            )
            starts_new = (
                gap > height * PARAGRAPH_GAP_RATIO
                or text.startswith(BULLETS)
                or bool(NUMBERED.match(text))
                or (short_before and prev_text.endswith((".", ":", ";", "!", "?")))
                # A line that stopped short has finished its thought; a capital
                # after it opens the next one, even without a full stop.
                or (short_before and text[:1].isupper())
            )
        if starts_new:
            groups.append([line])
        else:
            groups[-1].append(line)
        previous = line
    return groups


def _blocks_of(page: pymupdf.Page) -> list[dict]:
    data = page.get_text("dict")
    blocks = [b for b in data["blocks"] if b.get("type") in (0, 1)]
    # A picture hanging over the edge of the page is left out of the usual answer.
    known = {b["bbox"] for b in blocks}
    everything = page.get_text("dict", clip=pymupdf.INFINITE_RECT())
    blocks += [
        b | {"number": len(everything["blocks"]) + b["number"]}
        for b in everything["blocks"]
        if b.get("type") == 1 and b["bbox"] not in known
        and pymupdf.Rect(b["bbox"]).intersects(page.rect)
    ]
    blocks.sort(key=lambda b: (round(b["bbox"][1], 1), round(b["bbox"][0], 1)))
    return blocks


def text_area(blocks: list[dict]) -> tuple[float, float]:
    """Left and right edge of the page's text, ignoring the paper margins."""
    edges = [
        (line["bbox"][0], line["bbox"][2])
        for block in blocks
        for line in block.get("lines", [])
        if _line_text(line).strip()
    ]
    if not edges:
        return 0.0, 0.0
    return min(e[0] for e in edges), max(e[1] for e in edges)


def _vertical_area(blocks: list[dict]) -> tuple[float, float]:
    tops = [b["bbox"][1] for b in blocks]
    bottoms = [b["bbox"][3] for b in blocks]
    if not tops:
        return 0.0, 0.0
    return min(tops), max(bottoms)


def _body_size(pages: list[pymupdf.Page]) -> float:
    """The most common text size in the document - the yardstick for headings."""
    counts: dict[int, int] = {}
    for page in pages:
        for block in _blocks_of(page):
            for line in block.get("lines", []):
                size, _bold, _italic = _span_style(line.get("spans", []))
                key = int(round(size))
                counts[key] = counts.get(key, 0) + len(_line_text(line))
    return max(counts, key=counts.get) if counts else 11.0


def _body_font(pages: list[pymupdf.Page]) -> str | None:
    """The typeface most of the document is set in."""
    counts: dict[str, int] = {}
    for page in pages:
        for block in _blocks_of(page):
            for line in block.get("lines", []):
                for span in line.get("spans", []):
                    family = font_family(span.get("font"))
                    if family:
                        counts[family] = counts.get(family, 0) + len(span.get("text", ""))
    return max(counts, key=counts.get) if counts else None


def _apply_page_setup(document, page: pymupdf.Page, blocks: list[dict]) -> None:
    """Give the Word document the paper and the margins the PDF page had."""
    from docx.shared import Pt

    rect = page.rect
    left, right = text_area(blocks)
    top, bottom = _vertical_area(blocks)
    section = document.sections[-1]
    section.page_width = Pt(rect.width)
    section.page_height = Pt(rect.height)
    if right - left < rect.width * NARROW_TEXT_SHARE:
        right = rect.width - left  # a few words must not become a narrow column
    if right > left:
        section.left_margin = Pt(max(left, MIN_MARGIN_PT))
        section.right_margin = Pt(max(rect.width - right, MIN_MARGIN_PT))
    if bottom > top:
        section.top_margin = Pt(max(top, MIN_MARGIN_PT))
        section.bottom_margin = Pt(
            max(rect.height - bottom - BOTTOM_SLACK_PT, MIN_MARGIN_PT)
        )


def _differ(page: pymupdf.Page, other: pymupdf.Page) -> bool:
    return (abs(page.rect.width - other.rect.width) > 2
            or abs(page.rect.height - other.rect.height) > 2)


def _start_section(document, page: pymupdf.Page, blocks: list[dict]) -> None:
    """Begin a sheet of another size, say a landscape page among portrait ones."""
    from docx.enum.section import WD_SECTION

    document.add_section(WD_SECTION.NEW_PAGE)
    # python-docx ends the section with an empty paragraph, which after a full
    # page would take a sheet of its own. The last real one can do that job.
    holder = document.element.body[-2]
    last = holder.getprevious()
    if last is not None and last.get_or_add_pPr().sectPr is None:
        last.pPr._insert_sectPr(holder.pPr.sectPr)
        holder.getparent().remove(holder)
    _apply_page_setup(document, page, blocks)


def _opening_paragraph(document, written_before: int):
    """The first paragraph of the page just written; an empty page gets one too."""
    paragraphs = document.paragraphs
    if len(paragraphs) > written_before:
        return paragraphs[written_before]
    return document.add_paragraph()


def _apply_base_style(document, family: str | None, size: float) -> None:
    """Word's default style adds 8pt after every paragraph and 1.08 line spacing;
    left alone, a one-page form spills onto two."""
    from docx.shared import Pt

    style = document.styles["Normal"]
    if family:
        style.font.name = family
    style.font.size = Pt(round(size, 1))
    fmt = style.paragraph_format
    fmt.space_before = Pt(0)
    fmt.space_after = Pt(0)
    fmt.line_spacing = 1.0


def _spaces(width: float, size: float) -> str:
    step = max(size * SPACE_WIDTH_SHARE, 1.0)
    return " " * max(int(round(width / step)), 1)


def _gap_pieces(rules, left: float, right: float, bottom: float, size: float,
                base: tuple) -> list[tuple[str, tuple]]:
    """Fill the space between two pieces of text, ruled where the page is ruled.

    A signature row is «date ____ / ____ name»: the blanks are strokes on the
    page, and without them the Word document has nowhere to sign.
    """
    found = sorted(
        (max(x0, left), min(x1, right))
        for x0, x1, y in rules
        if bottom - RULE_ABOVE_BASELINE_PT <= y <= bottom + RULE_BELOW_BASELINE_PT
        and min(x1, right) - max(x0, left) >= MIN_RULE_LENGTH_PT
    )
    if not found:
        return []
    pieces: list[tuple[str, tuple]] = []
    cursor = left
    for start, end in found:
        if start > cursor:
            pieces.append((_spaces(start - cursor, size), base + (False,)))
        pieces.append((_spaces(end - start, size), base + (True,)))
        cursor = end
    if right > cursor:
        pieces.append((_spaces(right - cursor, size), base + (False,)))
    return pieces


def _chunks(lines: list[dict], rules) -> list[tuple[str, tuple]]:
    """The paragraph's text split into pieces of one style each.

    Lines are glued the way a reader reads them - a hyphen at a line break is a
    split word, not punctuation.
    """
    pieces: list[tuple[str, tuple]] = []
    previous_line: dict | None = None
    carried_right: float | None = None
    for index, line in enumerate(lines):
        spans = [s for s in line.get("spans", []) if s.get("text", "").strip()]
        if not spans:
            continue
        if pieces:
            previous, style = pieces[-1]
            if previous.rstrip().endswith("-") and not previous.rstrip().endswith(" -"):
                pieces[-1] = (previous.rstrip()[:-1], style)
            else:
                pieces[-1] = (previous.rstrip() + " ", style)
        bottom = line["bbox"][3]
        # A ruled blank sits between two pieces of one visual row, and PyMuPDF
        # splits such a row into several lines - carry the right edge across.
        previous_right = (
            carried_right
            if previous_line is not None and same_visual_line(previous_line, line)
            else None
        )
        for position, span in enumerate(spans):
            text = span.get("text", "")
            text = text.lstrip() if position == 0 else text
            left, right = span["bbox"][0], span["bbox"][2]
            size = round(span.get("size", 0), 1)
            base = (
                font_family(span.get("font")),
                size,
                bool(span.get("flags", 0) & BOLD_FLAG),
                bool(span.get("flags", 0) & ITALIC_FLAG),
                span.get("color", 0),
            )
            if previous_right is not None:
                pieces.extend(
                    _gap_pieces(rules, previous_right, left, bottom, size, base)
                )
            underlined = (
                rule_width_under(rules, left, right, bottom)
                >= (right - left) * UNDERLINE_COVER_SHARE
            )
            style = base + (underlined,)
            if pieces and pieces[-1][1] == style:
                pieces[-1] = (pieces[-1][0] + text, style)
            else:
                pieces.append((text, style))
            previous_right = right
        carried_right = previous_right
        previous_line = line
        _ = index
    if pieces:
        pieces[-1] = (pieces[-1][0].rstrip(), pieces[-1][1])
    return [(text, style) for text, style in pieces if text]


def convert_rich_text(
    pdf_path: str | Path,
    out_path: str | Path,
    first_page: int = 0,
    last_page: int | None = None,
    progress: ProgressFn | None = None,
    pictures: list[Placement] = (),
) -> Path:
    """Write the PDF into a .docx that keeps the look of the original.

    `pictures` are laid over the text where the user put them, page numbers and
    points as in the PDF.
    """
    from docx import Document

    document = Document()
    with pymupdf.open(pdf_path) as doc:
        end = doc.page_count if last_page is None else min(last_page, doc.page_count)
        pages = [doc[i] for i in range(first_page, end)]
        body_size = _body_size(pages)
        body_font = _body_font(pages)
        _apply_base_style(document, body_font, body_size)
        if pages:
            _apply_page_setup(document, pages[0], _blocks_of(pages[0]))
        total = max(len(pages), 1)

        for offset, page in enumerate(pages, start=1):
            width = page.rect.width
            blocks = _blocks_of(page)
            new_size = offset > 1 and _differ(page, pages[offset - 2])
            if new_size:
                _start_section(document, page, blocks)
            written_before = len(document.paragraphs)
            area = text_area(blocks)
            rules = horizontal_rules(page)
            previous_bottom: float | None = None
            written: list[_Written] = []
            beside: list[dict] = []
            for block in blocks:
                if block.get("type") == 1:
                    if _shares_rows_with_text(block, blocks, page.rect):
                        beside.append(block)
                        continue
                    _add_image(document, block, width)
                    previous_bottom = max(block["bbox"][3], previous_bottom or 0)
                    continue
                x0, _y0, x1, _y1 = block["bbox"]
                for group in split_into_paragraphs(block.get("lines", []), x1 - x0):
                    paragraph = _add_paragraph(
                        document, group, area, width, body_size, previous_bottom,
                        rules,
                    )
                    if paragraph is not None:
                        written.append(_Written(
                            paragraph, group[0]["bbox"][1], group[-1]["bbox"][3]
                        ))
                    # Of two columns the taller one counts, or its height would
                    # come back as a gap below the shorter one.
                    previous_bottom = max(group[-1]["bbox"][3], previous_bottom or 0)
            opening = _opening_paragraph(document, written_before)
            if offset > 1 and not new_size:
                # Not a separate paragraph with a page break: after a full page it
                # does not fit any more, moves to the next sheet and leaves an
                # empty one behind.
                opening.paragraph_format.page_break_before = True
            for block in beside:
                _hang_own_picture(page, block, blocks, written, opening)
            _lay_over(page, [p for p in pictures if p.page == page.number],
                      written, opening)
            if progress:
                progress(offset, total)

    document.save(str(out_path))
    return Path(out_path)


@dataclass
class _Written:
    """A paragraph of the Word document and where its text was on the PDF page."""

    paragraph: object
    top: float
    bottom: float


def _lay_over(page: pymupdf.Page, pictures: list[Placement],
              written: list[_Written], opening) -> None:
    """Put the user's pictures over the page without moving its text.

    A picture hangs on the paragraph it lies next to, not on the sheet: Word sets
    the text a little tighter or looser than the PDF, and a signature has to stay
    on its line, wherever the line ends up.
    """
    for picture in pictures:
        seen = _on_sheet(geo.bounds(picture.box, picture.angle), page)
        if seen.width < 1 or seen.height < 1:
            continue
        # Turned and mirrored in pixels: programs disagree about where a picture
        # with a rotation attribute is.
        drawn = draw_picture(picture.image, picture.box, picture.angle,
                             picture.flipped, MAX_PIXELS_PER_POINT, seen)
        _hang(drawn, seen, written, opening)


def _on_sheet(box: Box, page: pymupdf.Page) -> Box:
    """What hangs over the edge is cut off: Word would push the picture back in."""
    return Box(max(box.x0, 0), max(box.y0, 0),
               min(box.x1, page.rect.width), min(box.y1, page.rect.height))


def _hang(image, place: Box, written: list[_Written], opening,
          behind: bool = False) -> None:
    import io

    from .floating import float_picture

    data = io.BytesIO()
    image.save(data, format="PNG")
    size = place.width, place.height
    if not written:
        float_picture(opening, data.getvalue(), *size, place.x0, place.y0, behind=behind)
        return
    middle = (place.y0 + place.y1) / 2
    host = min(written, key=lambda w: max(w.top - middle, middle - w.bottom, 0))
    _hand_gap_over(host.paragraph)
    float_picture(host.paragraph, data.getvalue(), *size, place.x0,
                  place.y0 - host.top, from_paragraph=True, behind=behind)


def _hand_gap_over(paragraph) -> None:
    """Move the air above a paragraph below the previous one.

    It looks the same, but programs differ on whether the top of a paragraph is
    above or below that air, and a floating picture is measured from the top.
    """
    from docx.shared import Pt
    from docx.text.paragraph import Paragraph

    gap = paragraph.paragraph_format.space_before
    previous = paragraph._p.getprevious()
    if gap and previous is not None:
        paragraph.paragraph_format.space_before = Pt(0)
        Paragraph(previous, paragraph._parent).paragraph_format.space_after = gap


def _shares_rows_with_text(block: dict, blocks: list[dict], sheet) -> bool:
    """A picture next to text or on top of it, such as a stamp or a logo.

    Standing in the text it would push those very lines away from itself, so it
    has to float. A picture with its rows to itself takes its room in the text;
    so does a scan, whose text is an invisible layer underneath.
    """
    from .pdfops import SCAN_COVER_SHARE

    x0, top, x1, bottom = block["bbox"]
    if (x1 - x0) * (bottom - top) > sheet.width * sheet.height * SCAN_COVER_SHARE:
        return False
    return any(
        min(line["bbox"][3], bottom) - max(line["bbox"][1], top) > MIN_SHARED_ROWS_PT
        for other in blocks for line in other.get("lines", [])
        if _line_text(line).strip()
    )


def _hang_own_picture(page: pymupdf.Page, block: dict, blocks: list[dict],
                      written: list[_Written], opening) -> None:
    import io

    from PIL import Image

    # Blocks are numbered in the order they are drawn.
    behind = any(
        other.get("lines") and other["number"] > block["number"]
        and pymupdf.Rect(other["bbox"]).intersects(block["bbox"])
        for other in blocks
    )
    try:
        with Image.open(io.BytesIO(_picture_as_shown(block))) as image:
            place = Box(*block["bbox"])
            seen = _on_sheet(place, page)
            if seen != place:
                per_x, per_y = image.width / place.width, image.height / place.height
                image = image.crop((
                    round((seen.x0 - place.x0) * per_x), round((seen.y0 - place.y0) * per_y),
                    round((seen.x1 - place.x0) * per_x), round((seen.y1 - place.y0) * per_y),
                ))
            _hang(image, seen, written, opening, behind)
    except Exception:
        pass  # an image Word cannot take is not worth losing the document over


def _picture_as_shown(block: dict) -> bytes:
    """The picture's bytes the way the page shows it.

    The PDF keeps the pixels as they were embedded and applies transparency and
    any turn separately. Taken raw, a cut-out signature arrives on a solid
    rectangle and a scan on a turned page lies on its side.
    """
    import io

    from PIL import Image, ImageOps

    from .pdfops import quarter_of, turned

    data, mask = block["image"], block.get("mask")
    a, b, c, d = block.get("transform", (1, 0, 0, 1))[:4]
    angle = math.degrees(math.atan2(-c, d))
    turns, flipped = quarter_of(d, -c), a * d - b * c < 0
    tilted = abs(geo.neat_angle(angle - 90 * turns)) > 0.5
    if not (mask or turns or flipped or tilted):
        return data
    try:
        image = Image.open(io.BytesIO(data))
        if mask:
            alpha = Image.open(io.BytesIO(mask)).convert("L")
            image = image.convert("RGB")
            image.putalpha(alpha.resize(image.size))
        if tilted:
            place = Box(*block["bbox"])
            box = geo.around(*geo.centre(place), math.hypot(a, b), math.hypot(c, d))
            image = draw_picture(image, box, angle, flipped, MAX_PIXELS_PER_POINT, place)
        else:
            image = turned(ImageOps.mirror(image) if flipped else image, turns)
        out = io.BytesIO()
        image.save(out, format="PNG")
        return out.getvalue()
    except Exception:  # better an unturned picture than a lost one
        return data


def _add_image(document, block: dict, page_width: float) -> None:
    """Carry a picture over at roughly the width it had on the page."""
    import io

    from docx.shared import Pt

    if not block.get("image"):
        return
    x0, _y0, x1, _y1 = block["bbox"]
    width_pt = max(min(x1 - x0, page_width - 100), 20)
    try:
        document.add_picture(io.BytesIO(_picture_as_shown(block)), width=Pt(width_pt))
    except Exception:
        pass  # an image Word cannot take is not worth losing the document over


def alignment_of(lines, area, page_width, align_enum):
    """Left, centred or justified - judged the way the page looks to a reader."""
    area_left, area_right = area
    area_width = area_right - area_left
    if area_width <= 0:
        return None
    x0 = min(line["bbox"][0] for line in lines)
    x1 = max(line["bbox"][2] for line in lines)
    left_gap = x0 - area_left
    right_gap = area_right - x1

    inset = left_gap >= area_width * MIN_CENTRE_INSET_SHARE
    even_in_area = abs(left_gap - right_gap) <= area_width * CENTRE_TOLERANCE_SHARE
    even_on_page = (
        abs(x0 - (page_width - x1)) <= page_width * CENTRE_TOLERANCE_SHARE and x0 > 0
    )
    if inset and (even_in_area or even_on_page):
        return align_enum.CENTER

    # Justified text is recognised by its own shape: every line but the last
    # ends exactly at the right edge of the text area.
    if len(lines) > 1:
        edge = area_left + area_width * FULL_LINE_SHARE
        if all(line["bbox"][2] >= edge for line in lines[:-1]):
            return align_enum.JUSTIFY
    return None


def _add_paragraph(document, lines, area, page_width, body_size, previous_bottom,
                   rules=()):
    from docx.enum.text import WD_ALIGN_PARAGRAPH
    from docx.shared import Pt, RGBColor

    pieces = _chunks(lines, rules)
    if not pieces or not "".join(text for text, _ in pieces).strip():
        return

    size, _bold, _italic = _span_style(
        [s for line in lines for s in line.get("spans", [])]
    )
    heading = bool(size) and size >= body_size * HEADING_RATIO

    first = pieces[0][0].lstrip()
    bullet = first.startswith(BULLETS)
    style = "List Bullet" if bullet else None
    if bullet:
        text, piece_style = pieces[0]
        pieces[0] = (text.lstrip()[1:].lstrip(), piece_style)

    try:
        paragraph = document.add_paragraph(style=style)
    except KeyError:  # the template may not carry the list style
        paragraph = document.add_paragraph()
        pieces.insert(0, ("• ", pieces[0][1]))

    for text, style_key in pieces:
        if not text:
            continue
        family, piece_size, piece_bold, piece_italic, colour, underlined = style_key
        run = paragraph.add_run(text)
        run.bold = piece_bold or heading
        run.italic = piece_italic
        run.underline = underlined
        if family:
            run.font.name = family
        if piece_size:
            run.font.size = Pt(piece_size)
        if colour:
            run.font.color.rgb = RGBColor(
                (colour >> 16) & 0xFF, (colour >> 8) & 0xFF, colour & 0xFF
            )

    fmt = paragraph.paragraph_format
    fmt.space_before = Pt(0)
    fmt.space_after = Pt(0)
    fmt.line_spacing = 1.0

    paragraph.alignment = alignment_of(lines, area, page_width, WD_ALIGN_PARAGRAPH)
    _apply_indents(fmt, lines, area, bullet, Pt)

    if previous_bottom is not None:
        gap = lines[0]["bbox"][1] - previous_bottom
        if gap > FULL_GAP_PT:
            gap = FULL_GAP_PT + (gap - FULL_GAP_PT) * BIG_GAP_SHARE
        height = max(lines[0]["bbox"][3] - lines[0]["bbox"][1], 1.0)
        if gap > height * PARAGRAPH_GAP_RATIO:
            fmt.space_before = Pt(round(gap, 1))
    return paragraph


def visual_lines(lines: list[dict]) -> list[list[dict]]:
    """Group the block's lines into the rows a reader sees."""
    rows: list[list[dict]] = []
    for line in lines:
        if rows and same_visual_line(rows[-1][-1], line):
            rows[-1].append(line)
        else:
            rows.append([line])
    return rows


def _apply_indents(fmt, lines, area, bullet: bool, Pt) -> None:
    """Carry over a deliberate shift from the margin and a first-line indent.

    A centred paragraph is placed by its alignment; adding an indent on top of
    that pushes it off centre.
    """
    from docx.enum.text import WD_ALIGN_PARAGRAPH

    if bullet or fmt.alignment == WD_ALIGN_PARAGRAPH.CENTER:
        return
    rows = visual_lines(lines)
    starts = [min(line["bbox"][0] for line in row) for row in rows]
    body_left = min(starts)
    if body_left - area[0] > MIN_INDENT_PT:
        fmt.left_indent = Pt(round(body_left - area[0], 1))
    if len(rows) > 1:
        # A red line: the first row starts to the right of all the others.
        first_shift = starts[0] - min(starts[1:])
        if first_shift > MIN_INDENT_PT:
            fmt.first_line_indent = Pt(round(first_shift, 1))
