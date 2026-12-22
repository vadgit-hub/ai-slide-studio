from io import BytesIO
from docx import Document
from docx.shared import Pt, Mm, RGBColor
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.enum.text import WD_ALIGN_PARAGRAPH


def document(title, label, subtitle=""):
    d = Document()
    s = d.sections[0]
    s.page_width = Mm(210)
    s.page_height = Mm(297)
    s.top_margin = Mm(21)
    s.bottom_margin = Mm(21)
    s.left_margin = Mm(22)
    s.right_margin = Mm(20)
    d.core_properties.author = ""
    d.core_properties.comments = ""
    d.core_properties.title = title
    for name, size, color in [
        ("Normal", 11, "243149"),
        ("Title", 24, "142340"),
        ("Heading 1", 15, "1D4AA0"),
        ("Heading 2", 13, "08776B"),
    ]:
        st = d.styles[name]
        st.font.name = "Arial"
        st.font.size = Pt(size)
        st.font.color.rgb = RGBColor.from_string(color)
        st.paragraph_format.line_spacing = 1.15
    p = s.header.paragraphs[0]
    r = p.add_run(label.upper())
    r.font.name = "Arial"
    r.font.size = Pt(9)
    r.bold = True
    r.font.color.rgb = RGBColor.from_string("117266")
    p = s.footer.paragraphs[0]
    p.alignment = WD_ALIGN_PARAGRAPH.RIGHT
    field = OxmlElement("w:fldSimple")
    field.set(qn("w:instr"), "PAGE")
    p._p.append(field)
    d.add_heading(title, 0)
    if subtitle:
        d.add_paragraph(subtitle)
    return d


def save(obj):
    out = BytesIO()
    obj.save(out)
    return out.getvalue()


def source(d, entry):
    p = d.add_paragraph()
    r = p.add_run(f"[{entry['ref']}] {entry['name']} · {entry['location']}")
    r.font.size = Pt(9)
    r.bold = True
    r.font.color.rgb = RGBColor.from_string("08776B")
    p.add_run("   " + entry["text"]).font.size = Pt(10)


def appendix(d, refs):
    if not refs:
        return
    d.add_heading("Материалы для сверки", level=1)
    for entry in refs:
        source(d, entry)
