"""实验7报告生成：Markdown -> Word(docx)。

- 依据 实验7-软件核心AI能力原型设计与开发.md 生成 docx；
- mermaid 数据流图用 PIL 绘制为 PNG 后插入；
- “> 图7-x（截图位置）”引用块渲染为带底纹的提示段，方便用户粘贴截图。
运行：python report_render/build_lab7_word.py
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
SOURCE = ROOT / "实验7-软件核心AI能力原型设计与开发.md"
OUT = ROOT / "实验7-软件核心AI能力原型设计与开发.docx"
WORK = ROOT / "report_render" / "lab7"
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


def flow_image():
    im = Image.new("RGB", (1600, 1520), "white")
    d = ImageDraw.Draw(im)
    font = _font(26)
    small = _font(23)

    def box(x, y, w, h, text, fill="#F1F5F9"):
        d.rounded_rectangle((x, y, x + w, y + h), radius=10, fill=fill, outline="#526375", width=3)
        lines = text.split("\n")
        for i, t in enumerate(lines):
            bb = d.textbbox((0, 0), t, font=font)
            d.text((x + (w - bb[2]) / 2, y + h / 2 - len(lines) * 18 + i * 36), t, font=font, fill="black")

    def arrow(points, label=None, pos=None):
        d.line(points, fill="#526375", width=4)
        (x0, y0), (x, y) = points[-2:]
        a = math.atan2(y - y0, x - x0)
        d.polygon(
            [(x, y), (x - 17 * math.cos(a - 0.45), y - 17 * math.sin(a - 0.45)),
             (x - 17 * math.cos(a + 0.45), y - 17 * math.sin(a + 0.45))],
            fill="#526375",
        )
        if label and pos:
            bb = d.textbbox(pos, label, font=small)
            d.rectangle((bb[0] - 5, bb[1] - 4, bb[2] + 5, bb[3] + 4), fill="white")
            d.text(pos, label, font=small, fill="black")

    nodes = [
        (85, "用户输入\ncharacter / scene / choices"),
        (205, "输入校验\n场景必填·长度上限·目标与性格"),
        (325, "知识库加载、清洗与切分"),
        (440, "中文二元组关键词检索 Top-k"),
        (555, "是否检索到\n相关片段"),
        (675, "组织 system + user Prompt"),
        (790, "调用模型 deepseek-v4.1-flash"),
        (905, "解析结构化 JSON 输出"),
        (1020, "字段 / 条数 / 置信度\n/ 来源编号校验"),
        (1140, "写入运行日志 data/runs/"),
        (1255, "返回 建议 + 来源 + 耗时 + Token"),
    ]
    for y, t in nodes:
        box(480, y, 610, 110, t)

    for (y1, _), (y2, _) in zip(nodes, nodes[1:]):
        arrow([(785, y1 + 110), (785, y2)])

    # 左侧分支
    box(30, 205, 380, 110, "返回 invalid_input\n/ insufficient", fill="#FEF3D9")
    arrow([(480, 260), (410, 260)], "不通过", (395, 220))
    box(30, 555, 380, 110, "返回 no_relevant_context\n资料不足，不调用模型", fill="#FEF3D9")
    arrow([(480, 610), (410, 610)], "无", (395, 570))

    # 右侧分支
    box(1190, 1020, 380, 110, "不合法：有限重试\n或返回 output_invalid", fill="#FDE5E5")
    arrow([(1090, 1075), (1190, 1075)], "不合法", (1097, 1035))

    d.text((490, 1420), "校验不通过/资料不足均不调用模型；每次运行的检索片段、Prompt、原始输出、Token 与耗时写入 data/runs/。", font=small, fill="black")

    path = WORK / "lab7_flow.png"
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
        3: [2.6, 7.2, 7.2],
        4: [2.2, 5.6, 5.4, 3.8],
        5: [2.0, 4.0, 4.6, 3.4, 3.0],
        6: [1.8, 3.2, 3.4, 3.0, 2.6, 3.0],
        7: [1.7, 2.8, 3.0, 2.8, 2.5, 2.2, 2.0],
        8: [1.5, 2.2, 2.5, 2.6, 1.9, 1.9, 1.9, 2.5],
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
                el.set(qn("w:w"), "70")
                el.set(qn("w:type"), "dxa")
                mar.append(el)
            pr.append(mar)
            if ri == 0 or ri % 2 == 0:
                sh = OxmlElement("w:shd")
                sh.set(qn("w:fill"), "DFEAF3" if ri == 0 else "F7F9FB")
                pr.append(sh)
            p = cell.paragraphs[0]
            p.paragraph_format.space_after = Pt(2)
            p.paragraph_format.line_spacing = 1.1
            if ri == 0:
                p.alignment = WD_ALIGN_PARAGRAPH.CENTER
            inline(p, value)
            for r in p.runs:
                font_run(r, size=8.5, bold=ri == 0)
    p = doc.add_paragraph()
    p.paragraph_format.space_after = Pt(0)
    p.paragraph_format.line_spacing = Pt(2)
    p.add_run().font.size = Pt(2)


def add_note(text):
    """“> 图7-x（截图位置）：…”提示段：加底纹与边框，便于定位截图占位。"""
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
    m = re.match(r"^(图7-\S+?)(：?)(.*)$", text.strip())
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
            p.add_run().add_picture(str(flow_image()), width=Cm(16.3))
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
                font_run(p.add_run(code_line), size=8.5, code=True)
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
        if line.startswith(("表3-", "图3-", "代码3-", "日志3-")):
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

doc.core_properties.title = "实验7 个人软件核心AI能力原型设计与开发"
doc.core_properties.subject = "角色行为预测工具实验报告"
doc.save(OUT)
print(str(OUT))
print("Tables:", len(doc.tables), "Paragraphs:", len(doc.paragraphs))