"""Markdown sencillo -> .docx (títulos, viñetas, tablas |a|b|, **negrita**, líneas _cursiva_).
Uso: python -I md_a_docx.py <entrada.md> <salida.docx>
"""
import re, sys
from docx import Document
from docx.enum.table import WD_TABLE_ALIGNMENT
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Pt, RGBColor, Cm

if len(sys.argv) < 3:
    sys.exit(__doc__)
MD, DOCX = sys.argv[1], sys.argv[2]
doc = Document()
for s in doc.sections:
    s.left_margin = s.right_margin = Cm(2.2)
    s.top_margin = s.bottom_margin = Cm(2.2)
st = doc.styles["Normal"]
st.font.name = "Calibri"
st.font.size = Pt(11)
st.paragraph_format.space_after = Pt(6)
st.paragraph_format.line_spacing = 1.15
GRIS = RGBColor(0x55, 0x55, 0x55)
AZUL = RGBColor(0x1F, 0x4E, 0x79)


def add_runs(p, text):
    for part in re.split(r"(\*\*[^*]+\*\*)", text):
        if not part:
            continue
        if part.startswith("**") and part.endswith("**"):
            inner = part[2:-2]
            r = p.add_run(inner)
            r.bold = True
            if re.fullmatch(r"\[\d\d:\d\d:\d\d\]", inner):
                r.font.color.rgb = GRIS
            elif inner.endswith(":"):  # etiqueta de quien habla
                r.font.color.rgb = AZUL
        else:
            p.add_run(part)


def shade(cell, hexcolor):
    tcPr = cell._tc.get_or_add_tcPr()
    shd = OxmlElement("w:shd")
    shd.set(qn("w:val"), "clear")
    shd.set(qn("w:color"), "auto")
    shd.set(qn("w:fill"), hexcolor)
    tcPr.append(shd)


def add_table(rows):
    cols = len(rows[0])
    t = doc.add_table(rows=len(rows), cols=cols)
    t.style = "Table Grid"
    t.alignment = WD_TABLE_ALIGNMENT.CENTER
    for i, row in enumerate(rows):
        for j, val in enumerate(row):
            c = t.cell(i, j)
            c.text = ""
            p = c.paragraphs[0]
            p.paragraph_format.space_after = Pt(0)
            add_runs(p, val)
            for r in p.runs:
                r.font.size = Pt(10)
                if i == 0:
                    r.bold = True
            if i == 0:
                shade(c, "DCE6F1")
    doc.add_paragraph()


with open(MD, encoding="utf-8") as fh:
    lines = fh.read().splitlines()
i = 0
while i < len(lines):
    line = lines[i]
    if not line.strip():
        i += 1
        continue
    if line.startswith("|"):
        block = []
        while i < len(lines) and lines[i].startswith("|"):
            cells = [c.strip() for c in lines[i].strip().strip("|").split("|")]
            if not all(re.fullmatch(r":?-{2,}:?", c) for c in cells):
                block.append(cells)
            i += 1
        add_table(block)
        continue
    if line.startswith("# "):
        doc.add_heading(line[2:], level=0)
    elif line.startswith("## "):
        doc.add_heading(line[3:], level=1)
    elif line.startswith("### "):
        doc.add_heading(line[4:], level=2)
    elif line.startswith("- "):
        add_runs(doc.add_paragraph(style="List Bullet"), line[2:])
    elif line.startswith("_") and line.endswith("_"):
        r = doc.add_paragraph().add_run(line[1:-1])
        r.italic = True
        r.font.color.rgb = GRIS
    else:
        add_runs(doc.add_paragraph(), line)
    i += 1

doc.core_properties.title = next((l[2:] for l in lines if l.startswith("# ")), "Transcripción")
doc.save(DOCX)
print("ok", DOCX)
