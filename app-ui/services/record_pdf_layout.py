"""Reuse the print templates' table rows, spans and heights in the downloadable PDF."""
from base64 import b64encode
from functools import lru_cache
from html import escape
from html.parser import HTMLParser
from io import BytesIO
import os
from pathlib import Path
from threading import Lock

_render_lock = Lock()


@lru_cache(maxsize=2)
def _checkbox_image(checked):
    from PIL import Image, ImageDraw

    image = Image.new("RGBA", (64, 64))
    draw = ImageDraw.Draw(image)
    draw.rectangle((4, 4, 59, 59), outline="black", width=4)
    if checked:
        draw.line(((15, 32), (27, 44), (49, 19)), fill="black", width=5, joint="curve")
    output = BytesIO()
    image.save(output, format="PNG")
    return "data:image/png;base64," + b64encode(output.getvalue()).decode("ascii")


def _inline_checkboxes(text, size):
    for symbol, checked in (("☐", False), ("☑", True)):
        if symbol in text:
            icon = f'<img src="{_checkbox_image(checked)}" width="{size}" height="{size}" valign="middle"/>'
            text = text.replace(symbol, icon)
    return text


class _PrintTables(HTMLParser):
    def __init__(self):
        super().__init__()
        self.tables = []
        self.cell_text = None

    def handle_starttag(self, tag, attrs):
        attributes = dict(attrs)
        if tag == "table":
            self.tables.append([])
        elif tag == "tr":
            height = attributes["style"].removeprefix("height:").removesuffix("pt")
            self.tables[-1].append((float(height), []))
        elif tag == "td":
            self.cell_text = []
            self.tables[-1][-1][1].append((
                attributes.get("class", "value"), int(attributes.get("colspan", "1")), self.cell_text))
        elif tag == "br" and self.cell_text is not None:
            self.cell_text.append("<br/>")

    def handle_endtag(self, tag):
        if tag == "td":
            self.cell_text = None

    def handle_data(self, data):
        if self.cell_text is not None:
            self.cell_text.append(escape(data).replace("\n", "<br/>"))


def _font():
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.cidfonts import UnicodeCIDFont
    from reportlab.pdfbase.ttfonts import TTFont

    configured = os.environ.get("BALANCE_PDF_FONT")
    font_path = Path(configured) if configured else Path(os.environ.get("SystemRoot", "C:/Windows")) / "Fonts/simsun.ttc"
    name = "BalanceSong" if font_path.is_file() else "STSong-Light"
    if name not in pdfmetrics.getRegisteredFontNames():
        font = TTFont(name, str(font_path), subfontIndex=0) if name == "BalanceSong" else UnicodeCIDFont(name)
        pdfmetrics.registerFont(font)
    return name


def _table(source, width, font):
    from reportlab.lib import colors
    from reportlab.lib.enums import TA_CENTER, TA_LEFT
    from reportlab.lib.styles import ParagraphStyle
    from reportlab.platypus import Paragraph, Table

    count = sum(span for _, span, _ in source[0][1])
    weekly = count == 6
    label_fraction = .1518 if weekly else .257778
    widths = [width * label_fraction] + [width * (1 - label_fraction) / (count - 1)] * (count - 1)
    size = 8 if weekly else 11
    base = ParagraphStyle("value", fontName=font, fontSize=size, leading=size * 1.14,
                          alignment=TA_CENTER, wordWrap="CJK")
    styles = {
        "title": ParagraphStyle("title", parent=base, fontSize=14 if weekly else 16, leading=16),
        "note": ParagraphStyle("note", parent=base, alignment=TA_LEFT),
    }
    rows, heights = [], []
    commands = [
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("TOPPADDING", (0, 0), (-1, -1), 1),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 1),
        ("LEFTPADDING", (0, 0), (-1, -1), 2),
        ("RIGHTPADDING", (0, 0), (-1, -1), 2),
    ]
    for index, (height, cells) in enumerate(source):
        values = []
        heights.append(height)
        for kind, span, content in cells:
            start = (len(values), index)
            end = (len(values) + span - 1, index)
            if span > 1:
                commands.append(("SPAN", start, end))
            text = "".join(content).strip()
            values.append(Paragraph(_inline_checkboxes(text, size), styles.get(kind, base)) if text else "")
            values.extend([""] * (span - 1))
            if kind in ("value", "label"):
                commands.append(("BOX", start, end, .45, colors.black))
        rows.append(values)
    return Table(rows, colWidths=widths, minRowHeights=heights, style=commands)


def render_pdf(html):
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.units import inch
    from reportlab.platypus import BaseDocTemplate, Frame, PageBreak, PageTemplate

    parser = _PrintTables()
    parser.feed(html)
    output = BytesIO()
    doc = BaseDocTemplate(output, pagesize=A4, leftMargin=.7 * inch, rightMargin=.7 * inch,
                          topMargin=.75 * inch, bottomMargin=.75 * inch, invariant=True)
    frame = Frame(doc.leftMargin, doc.bottomMargin, doc.width, doc.height,
                  leftPadding=0, rightPadding=0, topPadding=0, bottomPadding=0)
    doc.addPageTemplates(PageTemplate(id="calibration", frames=[frame]))
    with _render_lock:
        font = _font()
        story = []
        for rows in parser.tables:
            if story:
                story.append(PageBreak())
            story.append(_table(rows, doc.width, font))
        doc.build(story)
    return output.getvalue()
