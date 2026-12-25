"""Pictures that float over the text of a Word document.

python-docx only knows pictures that stand in the text like a big letter and
push everything after them down. A signature or a stamp lies on top of the page,
which in Word is `wp:anchor` without wrapping.
"""
from __future__ import annotations

import io

from docx.oxml import parse_xml
from docx.oxml.ns import nsdecls, qn
from docx.shared import Pt


def float_picture(paragraph, data: bytes, width: float, height: float,
                  left: float, top: float, *, from_paragraph: bool = False,
                  behind: bool = False) -> None:
    """Hang a picture on `paragraph` without giving it any room in the text.

    Points; `left` is counted from the edge of the sheet, `top` from the edge of
    the sheet or from the top of the paragraph.
    """
    run = paragraph.add_run()
    inline = run.part.new_pic_inline(io.BytesIO(data), Pt(width), Pt(height))
    number = inline.docPr.id
    vertical = "paragraph" if from_paragraph else "page"
    # The order of the children is fixed by the schema, Word refuses any other.
    anchor = parse_xml(f"""
        <wp:anchor {nsdecls("wp", "a")} distT="0" distB="0" distL="0" distR="0"
            simplePos="0" relativeHeight="{251658240 + number}"
            behindDoc="{int(behind)}" locked="0" layoutInCell="1" allowOverlap="1">
          <wp:simplePos x="0" y="0"/>
          <wp:positionH relativeFrom="page">
            <wp:posOffset>{int(Pt(left))}</wp:posOffset>
          </wp:positionH>
          <wp:positionV relativeFrom="{vertical}">
            <wp:posOffset>{int(Pt(top))}</wp:posOffset>
          </wp:positionV>
          <wp:extent cx="{int(Pt(width))}" cy="{int(Pt(height))}"/>
          <wp:effectExtent l="0" t="0" r="0" b="0"/>
          <wp:wrapNone/>
        </wp:anchor>""")
    for tag in ("wp:docPr", "wp:cNvGraphicFramePr", "a:graphic"):
        anchor.append(inline.find(qn(tag)))
    drawing = run._r.makeelement(qn("w:drawing"))
    drawing.append(anchor)
    run._r.append(drawing)
