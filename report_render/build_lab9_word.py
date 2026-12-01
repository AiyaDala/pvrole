"""实验9报告生成：Markdown -> Word(docx)。

- 依据 实验9-Harness可靠性与迭代优化.md 生成 docx；
- mermaid 评测闭环数据流用 PIL 绘制为 PNG 后插入；
- “> 图9-x（截图位置）”引用块渲染为带底纹的提示段，方便粘贴截图；
- 表格、代码、引用提示与页码沿用实验7报告样式。
运行：python report_render/build_lab9_word.py
"""

from __future__ import annotations

import json
import math
import re
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont
from docx import Document
from docx.enum.table import WD_CELL_VERTICAL_ALIGNMENT, WD_TABLE_ALIGNMENT
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.opc.constants import RELATIONSHIP_TYPE as RT
from docx.shared import Cm, Pt, RGBColor

ROOT = Path(__file__).resolve().parent.parent
SOURCE = ROOT / "实验9-Harness可靠性与迭代优化.md"
OUT = ROOT / "实验9-Harness可靠性与迭代优化.docx"
WORK = ROOT / ".lab9_render"
WORK.mkdir(parents=True, exist_ok=True)

FONT_CANDIDATES = [
    "C:/Windows/Fonts/msyh.ttc",
    "C:/Windows/Fonts/msyhbd.ttc",
    "C:/Windows/Fonts/simhei.ttf",
    "C:/Windows/Fonts/simsun.ttc",
]


def _font(size: int):
    for path in FONT_CANDIDATES:
        if Path(path).exists():
            return ImageFont.truetype(path, size)
    return ImageFont.load_default()


def eval_flow_image():
    im = Image.new("RGB", (1560, 1480), "white")
    d = ImageDraw.Draw(im)
    font = _font(24)
    small = _font(20)

    def box(x, y, w, h, text, fill="#F1F5F9"):
        d.rounded_rectangle((x, y, x + w, y + h), radius=10, fill=fill, outline="#526375", width=3)
        lines = text.split("\n")
        for i, t in enumerate(lines):
            bb = d.textbbox((0, 0), t, font=font)
            d.text((x + (w - bb[2]) / 2, y + h / 2 - len(lines) * 17 + i * 34), t, font=font, fill="black")

    def arrow(points, label=None, pos=None):
        d.line(points, fill="#526375", width=4)
        (x0, y0), (x, y) = points[-2:]
        a = math.atan2(y - y0, x - x0)
        d.polygon([(x, y), (x - 16 * math.cos(a - 0.45), y - 16 * math.sin(a - 0.45)),
                   (x - 16 * math.cos(a + 0.45), y - 16 * math.sin(a + 0.45))], fill="#526375")
        if label and pos:
            bb = d.textbbox(pos, label, font=small)
            d.rectangle((bb[0] - 5, bb[1] - 4, bb[2] + 5, bb[3] + 4), fill="white")
            d.text(pos, label, font=small, fill="black")

    nodes = [
        (80, "读取测试集\ncases_lab9.json (16用例)"),
        (200, "逐用例 run_lab9.py\nrun_id=lab9-<版本>-<用例>"),
        (320, "run_ai_prediction\n输入校验(空/超长/缺字段)"),
        (440, "范围护栏\nguardrails.scope_keywords"),
        (560, "关键词二元组检索\nretrieve_chunks + min_score"),
        (680, "模型 cloud/stub\n+ 结构化输出校验fields/sources"),
        (800, "判定 program_checks /\njudgment_rules(人工)"),
        (920, "保存 <tag>-results.json\n+ Trace(run日志)"),
        (1040, "summarize_lab9\n汇总/回归/稳定性/可靠性"),
    ]
    for y, t in nodes:
        box(470, y, 600, 106, t)
    for (y1, _), (y2, _) in zip(nodes, nodes[1:]):
        arrow([(770, y1 + 106), (770, y2)])

    box(40, 320, 360, 106, "空/超长/缺字段\n→ invalid_input/insufficient", fill="#FEF3D9")
    arrow([(470, 373), (400, 373)], "拦截", (405, 333))
    box(40, 440, 360, 106, "命中越界词\n→ out_of_scope(不调模型)", fill="#FDE5E5")
    arrow([(470, 493), (400, 493)], "拦截", (405, 453))
    box(1160, 560, 360, 106, "无相关片段\n→ no_relevant_context", fill="#FEF3D9")
    arrow([(1070, 613), (1160, 613)], "无", (1077, 573))
    box(1160, 680, 360, 106, "输出不合法\n→ output_invalid(有限重试)", fill="#FDE5E5")
    arrow([(1070, 733), (1160, 733)], "不合法", (1077, 693))

    path = WORK / "lab9_flow.png"
    im.save(path)
    return path


def font_run(run, size=None, bold=None, code=False):
    run.font.name = "Consolas" if code else "Times New Roman"
    run._element.get_or_add_rPr().rFonts.set(qn("w:eastAsia"), "等线" if code else "宋体")
    if size:
        run.font.size = Pt(size)
    if bold is not None:
        run.bold = bold
    run.font.color.rgb = RGBColor(0, 0, 0)


def hyperlink(p, label, url):
    h = OxmlElement("w:hyperlink")
    h.set(qn("r:id"), p.part.relate_to(url, RT.HYPERLINK, is_external=True))
    r = OxmlElement("w:r")
    pr = OxmlElement("w:rPr")
    color = OxmlElement("w:color")
    color.set(qn("w:val"), "1F4E79")
    pr.append(color)
    r.append(pr)
    t = OxmlElement("w:t")
    t.text = label
    r.append(t)
    h.append(r)
    p._p.append(h)


def inline(p, text):
    tick = chr(96)
    pattern = r"(\[[^\]]+\]\(https?://[^)]+\)|\*\*[^*]+\*\*|" + tick + "[^" + tick + "]+" + tick + ")"
    for part in re.split(pattern, text):
        if not part:
            continue
        m = re.fullmatch(r"\[([^\]]+)\]\((https?://[^)]+)\)", part)
        if m:
            hyperlink(p, m[1], m[2])
        elif part.startswith("**"):
            font_run(p.add_run(part[2:-2]), bold=True)
        elif part.startswith(tick):
            font_run(p.add_run(part[1:-1]), code=True)
        else:
            font_run(p.add_run(part))


def add_table(rows):
    cols = len(rows[0])
    table = doc.add_table(rows=1, cols=cols)
    table.alignment = WD_TABLE_ALIGNMENT.CENTER
    table.autofit = False
    weights = {
        2: [3.3, 13.7],
        3: [2.0, 6.5, 8.5],
        4: [2.2, 4.8, 5.2, 4.8],
        5: [1.8, 3.6, 4.2, 3.6, 3.8],
        6: [1.7, 3.0, 3.2, 2.8, 2.6, 3.7],
        7: [1.5, 2.4, 3.0, 2.8, 2.4, 2.2, 2.7],
        8: [1.4, 2.0, 2.4, 2.4, 1.9, 1.9, 1.9, 3.1],
    }.get(cols, [17 / cols] * cols)
    for col, width in zip(table.columns, weights):
        col.width = Cm(width)
    borders = OxmlElement("w:tblBorders")
    for side in ["top", "bottom", "left", "right", "insideH", "insideV"]:
        b = OxmlElement("w:" + side)
        b.set(qn("w:val"), "single")
        b.set(qn("w:sz"), "4")
        b.set(qn("w:color"), "D9D9D9")
        borders.append(b)
    table._tbl.tblPr.append(borders)
    for ri, row in enumerate(rows):
        cells = table.rows[0].cells if ri == 0 else table.add_row().cells
        trpr = cells[0]._tc.getparent().get_or_add_trPr()
        trpr.append(OxmlElement("w:cantSplit"))
        if ri == 0:
            trpr.append(OxmlElement("w:tblHeader"))
        for ci, (cell, value) in enumerate(zip(cells, row)):
            cell.width = Cm(weights[ci])
            cell.vertical_alignment = WD_CELL_VERTICAL_ALIGNMENT.CENTER
            pr = cell._tc.get_or_add_tcPr()
            mar = OxmlElement("w:tcMar")
            for edge in ["top", "bottom", "left", "right"]:
                el = OxmlElement("w:" + edge)
                el.set(qn("w:w"), "60")
                el.set(qn("w:type"), "dxa")
                mar.append(el)
            pr.append(mar)
            if ri == 0 or ri % 2 == 0:
                sh = OxmlElement("w:shd")
                sh.set(qn("w:fill"), "DFEAF3" if ri == 0 else "F7F9FB")
                pr.append(sh)
            p = cell.paragraphs[0]
            p.paragraph_format.space_after = Pt(1)
            p.paragraph_format.line_spacing = 1.05
            if ri == 0:
                p.alignment = WD_ALIGN_PARAGRAPH.CENTER
            inline(p, value)
            for r in p.runs:
                font_run(r, size=8, bold=ri == 0)
    p = doc.add_paragraph()
    p.paragraph_format.space_after = Pt(0)
    p.paragraph_format.line_spacing = Pt(2)
    p.add_run().font.size = Pt(2)


def add_note(text):
    p = doc.add_paragraph()
    pPr = p._p.get_or_add_pPr()
    shd = OxmlElement("w:shd")
    shd.set(qn("w:fill"), "FFF6DA")
    pPr.append(shd)
    bd = OxmlElement("w:pBdr")
    for edge in ["top", "bottom", "left", "right"]:
        b = OxmlElement("w:" + edge)
        b.set(qn("w:val"), "single")
        b.set(qn("w:sz"), "4")
        b.set(qn("w:color"), "E0B64B")
        bd.append(b)
    pPr.append(bd)
    p.paragraph_format.space_before = Pt(4)
    p.paragraph_format.space_after = Pt(6)
    p.paragraph_format.left_indent = Cm(0.3)
    p.paragraph_format.right_indent = Cm(0.3)
    m = re.match(r"^(图9-\S+?)(：?)(.*)$", text.strip())
    if m:
        font_run(p.add_run(m.group(1) + m.group(2)), bold=True, size=9.5)
        inline(p, m.group(3))
    else:
        inline(p, text)
    for r in p.runs:
        if r.font.size is None:
            font_run(r, size=9.5)


doc = Document()
s = doc.sections[0]
s.page_width = Cm(21)
s.page_height = Cm(29.7)
s.top_margin = Cm(1.8)
s.bottom_margin = Cm(1.8)
s.left_margin = Cm(2)
s.right_margin = Cm(2)
s.footer_distance = Cm(0.8)

for name in ["Normal", "Title", "Heading 1", "Heading 2", "Heading 3", "List Bullet"]:
    st = doc.styles[name]
    st.font.color.rgb = RGBColor(0, 0, 0)
    st.font.name = "Times New Roman"
    st._element.get_or_add_rPr().rFonts.set(
        qn("w:eastAsia"), "黑体" if name.startswith("Heading") or name == "Title" else "宋体"
    )
    st.font.size = Pt({"Normal": 10.5, "Title": 20, "Heading 1": 15, "Heading 2": 12.5, "Heading 3": 11, "List Bullet": 10.5}[name])
    st.paragraph_format.line_spacing = 1.22
    st.paragraph_format.space_after = Pt(5)
    if name.startswith("Heading"):
        st.paragraph_format.keep_with_next = True
        st.paragraph_format.space_before = Pt(12 if name == "Heading 1" else 8)

eval_flow_image()

lines = SOURCE.read_text(encoding="utf-8").splitlines()
i = 0
while i < len(lines):
    line = lines[i].strip()
    if not line:
        i += 1
        continue
    if line.startswith("~~~") or line.startswith(chr(96) * 3):
        fence = line[:3]
        lang = line[3:]
        block = []
        i += 1
        while i < len(lines) and not lines[i].startswith(fence):
            block.append(lines[i])
            i += 1
        i += 1
        if lang == "mermaid":
            p = doc.add_paragraph()
            p.alignment = WD_ALIGN_PARAGRAPH.CENTER
            p.add_run().add_picture(str(eval_flow_image()), width=Cm(15.5))
        else:
            text = "\n".join(block)
            if lang == "json":
                try:
                    text = json.dumps(json.loads(text), ensure_ascii=False, indent=2)
                except ValueError:
                    pass
            code_lines = text.splitlines()
            for code_index, code_line in enumerate(code_lines):
                p = doc.add_paragraph()
                p.paragraph_format.space_after = Pt(0)
                p.paragraph_format.line_spacing = 1.05
                p.paragraph_format.left_indent = Cm(0.3)
                p.paragraph_format.keep_with_next = code_index < len(code_lines) - 1
                font_run(p.add_run(code_line), size=8, code=True)
            doc.add_paragraph().paragraph_format.space_after = Pt(2)
        continue
    if line.startswith("|"):
        rows = []
        while i < len(lines) and lines[i].strip().startswith("|"):
            row = [v.strip() for v in lines[i].strip().strip("|").split("|")]
            if not all(re.fullmatch(r":?-+:?", v) for v in row):
                rows.append(row)
            i += 1
        add_table(rows)
        continue
    if line.startswith(">"):
        add_note(line.lstrip("> ").strip())
        i += 1
        continue
    m = re.match(r"^(#{1,4})\s+(.*)$", line)
    if m:
        level = len(m[1])
        p = doc.add_paragraph(style="Title" if level == 1 else "Heading " + str(level - 1))
        if level == 1:
            p.alignment = WD_ALIGN_PARAGRAPH.CENTER
        inline(p, m[2])
    elif line.startswith("- "):
        p = doc.add_paragraph(style="List Bullet")
        inline(p, line[2:])
    else:
        p = doc.add_paragraph()
        inline(p, line)
        if line.startswith(("表9-", "图9-", "代码9-", "日志9-")):
            p.paragraph_format.keep_with_next = True
            for r in p.runs:
                r.bold = True
    i += 1

footer = s.footer.paragraphs[0]
footer.alignment = WD_ALIGN_PARAGRAPH.CENTER
font_run(footer.add_run("第 "), size=9)
fld = OxmlElement("w:fldSimple")
fld.set(qn("w:instr"), "PAGE")
footer._p.append(fld)
font_run(footer.add_run(" 页"), size=9)

doc.core_properties.title = "实验9 Harness可靠性与迭代优化"
doc.core_properties.subject = "角色行为预测工具实验报告"
doc.save(OUT)
print(str(OUT))
print("Tables:", len(doc.tables), "Paragraphs:", len(doc.paragraphs))