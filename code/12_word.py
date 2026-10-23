#!/usr/bin/env python3
"""Word (.docx) version of the arXiv-format preprint.

Reads the compiled LaTeX build in paper/arxiv (run code/11_arxiv.py first): expands the number
macros and tables, turns natbib citations into the same [n] numbers as the PDF (from main.aux),
writes the reference list from main.bbl, converts with pandoc (equations become editable Word
equations), then styles the result with python-docx.
Output: paper/available/MAKD-Natality_preprint.docx (respects MAKD_CONFIG for the paper folder).
"""
import datetime
import re
import subprocess
import sys
import tempfile
from pathlib import Path

from docx import Document
from docx.enum.table import WD_TABLE_ALIGNMENT
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.text.paragraph import Paragraph
from docx.shared import Inches, Pt, RGBColor

sys.path.insert(0, str(Path(__file__).parent))
from makd.common import ROOT, load_config  # noqa: E402

AX = ROOT / "paper" / "arxiv"
FONT = "Times New Roman"


def macros():
    out = {}
    for m in re.finditer(r"\\newcommand\{\\(\w+)\}\{(.*)\}\s*$", (AX / "numbers.tex").read_text(), re.M):
        out[m.group(1)] = m.group(2)
    return out


def expand(s, mac):
    for _ in range(3):
        s = re.sub(r"\\([A-Za-z]+)(\{\})?", lambda m: mac.get(m.group(1), m.group(0)) if m.group(1) in mac
                   else m.group(0), s)
    return s


def cite_numbers():
    return {m.group(1): int(m.group(2)) for m in
            re.finditer(r"\\bibcite\{([^}]+)\}\{\{(\d+)\}", (AX / "main.aux").read_text())}


def cite_repl(nums):
    def f(m):
        ns = sorted(nums[k.strip()] for k in m.group(1).split(","))
        parts, i = [], 0
        while i < len(ns):
            j = i
            while j + 1 < len(ns) and ns[j + 1] == ns[j] + 1:
                j += 1
            parts.append(f"{ns[i]}--{ns[j]}" if j - i >= 2 else ", ".join(str(n) for n in ns[i:j + 1]))
            i = j + 1
        return "[" + ", ".join(parts) + "]"
    return f


def bib_items():
    bbl = (AX / "main.bbl").read_text()
    items = re.split(r"\\bibitem(?:\[[^\]]*(?:\][^\]]*)*?\])?\{[^}]+\}", bbl.split("\\begin{thebibliography}")[1])[1:]
    out = []
    for it in items:
        it = it.split("\\end{thebibliography}")[0]
        it = re.sub(r"\\newblock\s*", " ", it)
        it = it.replace("\\natexlab{a}", "")
        it = re.sub(r"\\doi\{([^}]+)\}", r"doi: \1", it)
        it = re.sub(r"\\url\{([^}]+)\}", r"\1", it)
        it = re.sub(r"\s+", " ", it).strip()
        out.append(it)
    return out


def preprocess(cfg):
    mac = macros()
    tex = (AX / "main.tex").read_text()
    # tables: inline, drop the resize wrapper, single header row for the natural-missingness table
    for t in ("tab_mar", "tab_mech", "tab_natural"):
        body = (AX / f"{t}.tex").read_text()
        if t == "tab_natural":
            body = re.sub(r"\\toprule\n.*?\\cmidrule\(lr\)\{4-5\}\n.*?\\\\\n",
                          "\\\\toprule\nModel & AUROC (95\\\\% CI) & PPV, \\\\% (95\\\\% CI) & AUROC difference, distilled minus "
                          "comparator (95\\\\% CI) & PPV difference, points (95\\\\% CI)\\\\\\\\\n", body, flags=re.S)
        body = body.replace("\\addlinespace\n", "").replace("\\quad ", "")
        tex = tex.replace(f"\\resizebox{{\\textwidth}}{{!}}{{\\input{{{t}.tex}}}}", body)
        tex = tex.replace(f"\\input{{{t}.tex}}", body)
    tex = tex.replace("\\input{numbers.tex}", "").replace("$\\Delta$", "\u0394")
    tex = tex.replace("$-$", "\u2212").replace("$\\times$", "\u00d7")
    tex = expand(tex, mac)
    tex = tex.replace("$-$", "\u2212").replace("$\\times$", "\u00d7")
    tex = re.sub(r"\\citep\{([^}]+)\}", cite_repl(cite_numbers()), tex)
    labels = {m.group(1): m.group(2) for m in
              re.finditer(r"\\newlabel\{([^}]+)\}\{\{([\d.]+)\}", (AX / "main.aux").read_text())}
    tex = re.sub(r"~?\\ref\{([^}]+)\}", lambda m: " " + labels[m.group(1)], tex)
    d = datetime.date.today()
    tex = tex.replace("\\date{\\today}", f"\\date{{{d:%B} {d.day}, {d.year}}}")
    tex = re.sub(r"\\author\{.*?\}\n", "\\\\author{" + mac["AuthorName"] + "}\n", tex)
    refs = "\\section*{References}\n\n" + "\n\n".join(f"[{i}] {r}" for i, r in enumerate(bib_items(), 1))
    tex = re.sub(r"\\bibliographystyle\{[^}]*\}\s*\\bibliography\{[^}]*\}", lambda _: refs, tex)
    tex = tex.replace("\\paragraph{", "\\textbf{").replace("[H]", "")
    return tex, mac


def set_font(run, size=None, bold=None, italic=None, color=None):
    run.font.name = FONT
    run._element.rPr.rFonts.set(qn("w:eastAsia"), FONT)
    if size:
        run.font.size = Pt(size)
    if bold is not None:
        run.bold = bold
    if italic is not None:
        run.italic = italic
    if color is not None:
        run.font.color.rgb = color


def border(cell, edges):
    tcPr = cell._tc.get_or_add_tcPr()
    b = tcPr.find(qn("w:tcBorders"))
    if b is None:
        b = OxmlElement("w:tcBorders")
        after = [qn(f"w:{t}") for t in ("shd", "noWrap", "tcMar", "textDirection", "tcFitText", "vAlign", "hideMark")]
        nxt = next((c for c in tcPr if c.tag in after), None)
        if nxt is not None:
            nxt.addprevious(b)
        else:
            tcPr.append(b)
    for e, sz in edges.items():
        el = OxmlElement(f"w:{e}")
        el.set(qn("w:val"), "single")
        el.set(qn("w:sz"), str(sz))
        el.set(qn("w:color"), "000000")
        b.append(el)


def style(path, mac):
    doc = Document(path)
    sec = doc.sections[0]
    sec.page_width, sec.page_height = Inches(8.5), Inches(11)
    sec.gutter = 0
    sec.header_distance, sec.footer_distance = Inches(0.5), Inches(0.5)
    for side in ("left_margin", "right_margin", "top_margin", "bottom_margin"):
        setattr(sec, side, Inches(1))
    st = {s.name: s for s in doc.styles}
    for name in ("Normal", "Body Text", "First Paragraph", "Compact", "Abstract", "Bibliography",
                 "Table Caption", "Image Caption", "Captioned Figure", "Date", "Author"):
        if name in st:
            s = st[name]
            s.font.name, s.font.size = FONT, Pt(11)
            s.element.rPr.rFonts.set(qn("w:eastAsia"), FONT)
            s.font.color.rgb = RGBColor(0, 0, 0)
            s.paragraph_format.space_after = Pt(6)
            s.paragraph_format.line_spacing = 1.15
    if "Abstract Title" in st:
        a = st["Abstract Title"]
        a.font.name, a.font.size, a.font.bold = FONT, Pt(11), True
        a.font.color.rgb = RGBColor(0, 0, 0)
    for name, size in (("Title", 16), ("Heading 1", 13), ("Heading 2", 11.5), ("Heading 3", 11)):
        if name in st:
            s = st[name]
            s.font.name, s.font.size, s.font.bold = FONT, Pt(size), True
            s.element.rPr.rFonts.set(qn("w:eastAsia"), FONT)
            s.element.rPr.rFonts.set(qn("w:ascii"), FONT)
            s.element.rPr.rFonts.set(qn("w:hAnsi"), FONT)
            s.font.color.rgb = RGBColor(0, 0, 0)
            s.font.italic = False
            s.paragraph_format.space_before = Pt(12 if name != "Title" else 0)
            s.paragraph_format.space_after = Pt(6)
    for name in ("Table Caption", "Image Caption"):
        if name in st:
            st[name].font.size = Pt(10)
            st[name].font.italic = False

    body = doc.paragraphs
    # author block under the date-free author line pandoc writes
    for p in body:
        if p.style.name == "Author":
            idx = p._p
            for extra in reversed((mac["AuthorAff"], f"ORCID {mac['AuthorOrcid']}", mac["AuthorEmail"])):
                new = OxmlElement("w:p")
                idx.addnext(new)
                para = Paragraph(new, p._parent)
                para.style = p.style
                para.alignment = WD_ALIGN_PARAGRAPH.CENTER
                r = para.add_run(extra)
                set_font(r, size=10.5)
                para.paragraph_format.space_after = Pt(0)
            p.paragraph_format.space_after = Pt(0)
            break
    for p in doc.paragraphs:
        if p.style.name in ("Title", "Author", "Date"):
            p.alignment = WD_ALIGN_PARAGRAPH.CENTER
        if p.style.name == "Abstract":
            p.alignment = WD_ALIGN_PARAGRAPH.JUSTIFY
            p.paragraph_format.left_indent = Inches(0.4)
            p.paragraph_format.right_indent = Inches(0.4)
        if p.text.startswith("Keywords:"):
            p.paragraph_format.space_before = Pt(6)
        if p.style.name in ("Body Text", "First Paragraph"):
            p.alignment = WD_ALIGN_PARAGRAPH.JUSTIFY
        if re.match(r"^\[\d+\] ", p.text):
            p.paragraph_format.left_indent = Inches(0.35)
            p.paragraph_format.first_line_indent = Inches(-0.35)
            for r in p.runs:
                r.font.size = Pt(10)
        for r in p.runs:
            if r._element.rPr is not None and r.font.name is None:
                r.font.name = FONT
    # images: fit to text width
    for shape in doc.inline_shapes:
        w, h = shape.width, shape.height
        maxw = Inches(6.3)
        if w > maxw:
            shape.width, shape.height = maxw, int(h * maxw / w)
    for p in doc.paragraphs:
        if p._p.xpath(".//pic:pic"):
            p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    # number captions as in the PDF
    nt = nf = 0
    for p in doc.paragraphs:
        if p.style.name == "Table Caption" and p.runs:
            nt += 1
            r = p.runs[0]
            r.text = f"Table {nt}: " + r.text
        elif p.style.name == "Image Caption" and p.runs:
            nf += 1
            p.runs[0].text = f"Figure {nf}: " + p.runs[0].text
        if p.style.name == "Table Caption":
            p.paragraph_format.keep_with_next = True
    # tables: three-line (booktabs-like) layout
    for t in doc.tables:
        t.alignment = WD_TABLE_ALIGNMENT.CENTER
        tblPr = t._tbl.tblPr
        for b in tblPr.findall(qn("w:tblBorders")):
            tblPr.remove(b)
        n = len(t.rows)
        ncol = len(t.columns)
        total = 6.5
        first = 2.4 if ncol > 4 else 3.0
        widths = [first] + [(total - first) / (ncol - 1)] * (ncol - 1)
        t.autofit = False
        grid = t._tbl.tblGrid
        for gc, w in zip(grid.findall(qn("w:gridCol")), widths):
            gc.set(qn("w:w"), str(int(w * 1440)))
        for row in t.rows:
            trPr = row._tr.get_or_add_trPr()
            cs = OxmlElement("w:cantSplit")
            trPr.append(cs)
            for c, w in zip(row.cells, widths):
                c.width = Inches(w)
                for p in c.paragraphs:
                    p.paragraph_format.keep_with_next = True
        for i, row in enumerate(t.rows):
            for j, cell in enumerate(row.cells):
                edges = {}
                if i == 0:
                    edges.update(top=12, bottom=6)
                if i == n - 1:
                    edges["bottom"] = 12
                if edges:
                    border(cell, edges)
                for p in cell.paragraphs:
                    p.paragraph_format.space_after = Pt(0)
                    p.paragraph_format.space_before = Pt(0)
                    p.paragraph_format.line_spacing = 1.0
                    if j > 0:
                        p.alignment = WD_ALIGN_PARAGRAPH.CENTER
                    for r in p.runs:
                        set_font(r, size=8.5, bold=True if i == 0 else None)
            # outcome rows (e.g. "Low birthweight") in italics, spanning the row visually
            first = row.cells[0].text.strip()
            if first in ("Low birthweight", "Preterm birth"):
                for r in row.cells[0].paragraphs[0].runs:
                    r.italic = True
                    r.bold = False
    # page numbers in footer
    fp = sec.footer.paragraphs[0]
    fp.alignment = WD_ALIGN_PARAGRAPH.CENTER
    run = fp.add_run()
    for tag, txt in (("begin", None), (None, "PAGE"), ("end", None)):
        if tag:
            el = OxmlElement("w:fldChar")
            el.set(qn("w:fldCharType"), tag)
        else:
            el = OxmlElement("w:instrText")
            el.set(qn("xml:space"), "preserve")
            el.text = txt
        run._r.append(el)
    set_font(run, size=10)
    doc.core_properties.author = mac["AuthorName"]
    doc.core_properties.title = "Missingness-Aware Knowledge Distillation for Low Birthweight and Preterm Birth Prediction"
    doc.save(path)


def main():
    cfg = load_config()
    tex, mac = preprocess(cfg)
    out = cfg["paths"]["paper"] / "MAKD-Natality_preprint.docx"
    with tempfile.TemporaryDirectory() as td:
        src = Path(td) / "word.tex"
        src.write_text(tex)
        subprocess.run(["pandoc", str(src), "-f", "latex", "-t", "docx", "--number-sections", "-o", str(out),
                        f"--resource-path={AX}"], check=True)
    style(out, mac)
    print(f"[word] -> {out}")


if __name__ == "__main__":
    main()
