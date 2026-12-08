"""实验10报告生成：Markdown -> Word(docx)。

- 依据 实验10-AI软件安全风险分析与防护.md 生成 docx；
- 图10-1（核心任务数据流与信任边界）用 PIL 绘制为 PNG 后插入；
- 表格、代码、引用提示与页码沿用实验9报告样式。
运行：python report_render/build_lab10_word.py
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
SOURCE = ROOT / "实验10-AI软件安全风险分析与防护.md"
OUT = ROOT / "实验10-AI软件安全风险分析与防护.docx"
WORK = ROOT / ".lab10_runtime" / "render"
WORK.mkdir(parents=True, exist_ok=True)

FONT_CANDIDATES = [
    "C:/Windows/Fonts/msyh.ttc",
    "C:/Windows/Fonts/msyhbd.ttc",
    "C:/Windows/Fonts/simhei.ttf",
    "C:/Windows/Fonts/simsun.ttc",
]


def _font(size: int, bold: bool = False):
    candidates = ["C:/Windows/Fonts/msyhbd.ttc"] if bold else []
    candidates += FONT_CANDIDATES
    for path in candidates:
        if Path(path).exists():
            return ImageFont.truetype(path, size)
    return ImageFont.load_default()


def flow_image():
    """图10-1：核心任务数据流与信任边界（简化为纵向泳道图）。"""
    im = Image.new("RGB", (1560, 1560), "white")
    d = ImageDraw.Draw(im)
    font = _font(22)
    small = _font(19)
    tiny = _font(17)

    def box(x, y, w, h, text, fill="#F1F5F9", outline="#526375", tf=None):
        d.rounded_rectangle((x, y, x + w, y + h), radius=10, fill=fill, outline=outline, width=3)
        tf = tf or font
        lines = text.split("\n")
        lh = 28
        start = y + h / 2 - (len(lines) - 1) * lh / 2
        for idx, line in enumerate(lines):
            bb = d.textbbox((0, 0), line, font=tf)
            d.text((x + (w - bb[2]) / 2, start + idx * lh - 12), line, font=tf, fill="black")

    def arrow(points, color="#526375", width_line=4, dashed=False):
        if dashed:
            for (x1, y1), (x2, y2) in zip(points, points[1:]):
                length = math.hypot(x2 - x1, y2 - y1)
                step = 16
                for start in range(0, int(length), step * 2):
                    t1 = start / length
                    t2 = min((start + step) / length, 1.0)
                    d.line([(x1 + (x2 - x1) * t1, y1 + (y2 - y1) * t1),
                            (x1 + (x2 - x1) * t2, y1 + (y2 - y1) * t2)], fill=color, width=width_line)
        else:
            d.line(points, fill=color, width=width_line)
        (x0, y0), (x, y) = points[-2:]
        a = math.atan2(y - y0, x - x0)
        d.polygon([(x, y), (x - 16 * math.cos(a - 0.45), y - 16 * math.sin(a - 0.45)),
                   (x - 16 * math.cos(a + 0.45), y - 16 * math.sin(a + 0.45))], fill=color)

    # 三列泳道标题
    for cx, title in [(150, "用户界面（浏览器）"), (760, "本机后端 127.0.0.1:8000"), (1370, "外部云端模型")]:
        box(cx - 110, 20, 220, 46, title, fill="#1F4E79", outline="#1F4E79", tf=_font(21, True))
        # 白字标题
        d.rounded_rectangle((cx - 110, 20, cx + 110, 66), radius=10, fill="#1F4E79", outline="#1F4E79", width=3)
        bb = d.textbbox((0, 0), title, font=_font(21, True))
        d.text((cx - bb[2] / 2, 30), title, font=_font(21, True), fill="white")

    nodes = [
        (120, "① 填 client_id + character_id\n+ scene + choices（JSON≤64KB）", "#F1F5F9", 520),
        (260, "信任边界 B1（用户输入进入后端）\n检查：client_id/body大小/长度/角色档案", "#FEF3D9", 520),
        (400, "② 范围护栏 + 直接注入检测(scene/choices)", "#F1F5F9", 520),
        (540, "③ 知识库检索 + 间接注入过滤(片段文本)", "#F1F5F9", 520),
        (680, "④ Prompt组织：只发任务字段 + 脱敏", "#F1F5F9", 520),
        (820, "信任边界 B2（资料发给外部模型）\n检查：仅发送脱敏字段；密钥仅环境变量", "#FEF3D9", 520),
        (960, "⑤ 模型原始输出返回 → 校验\nstrict_json/字段/条数/置信度/来源白名单", "#F1F5F9", 520),
        (1100, "信任边界 B3（结果写回/展示）\n检查：client_id归属/并发上限/保存再校验", "#FEF3D9", 520),
        (1240, "⑥ 展示建议 + “AI结果需人工核验”\n编辑/保存/转人工/放弃", "#F1F5F9", 520),
    ]
    for y, text, fill, w in nodes:
        box(760 - w / 2, y, w, 90, text, fill=fill)

    # 左侧/右侧泳道节点
    box(40, 120, 280, 80, "静态页面 JS\nclient_id 存 localStorage", fill="#E3F2EE")
    box(40, 1240, 280, 80, "展示/编辑/保存/重新生成\n转人工/放弃", fill="#E3F2EE")
    box(1180, 960, 320, 90, "POST /chat/completions\nAuthorization: Bearer KEY\n仅接收脱敏字段", fill="#FDE5E5")

    # 主链路箭头
    for (y1, *_rest), (y2, *_rest2) in zip(nodes, nodes[1:]):
        arrow([(760, y1 + 90), (760, y2)])
    arrow([(320, 160), (450, 160), (450, 120 + 40), (500, 120 + 40)])
    # 请求跨到后端
    arrow([(320, 200), (500, 200)], dashed=True)
    # B2 到外部模型
    arrow([(1060, 820 + 45), (1180, 820 + 45), (1180, 1005)], dashed=True)
    arrow([(1180, 1005), (1060, 1005)], dashed=True)
    # B3 回到用户界面
    arrow([(600, 1240 + 40), (320, 1240 + 40)], dashed=True)

    path = WORK / "lab10_flow.png"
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
    m = re.match(r"^(图10-\S+?)(：?)(.*)$", text.strip())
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

flow_image()

lines = SOURCE.read_text(encoding="utf-8").splitlines()
i = 0
while i < len(lines):
    line = lines[i].strip()
    if not line:
        i += 1
        continue
    # 图10-1 的 ASCII 流程图代码块：替换为 PNG 图。
    if line.startswith("图10-1") and i + 1 < len(lines) and lines[i + 1].strip().startswith(chr(96) * 3):
        p = doc.add_paragraph(style="List Bullet")
        inline(p, line)
        # 跳过代码块直到闭合
        i += 1
        while i < len(lines) and not lines[i].strip().startswith(chr(96) * 3):
            i += 1
        i += 1  # 跳过闭合 ```
        img = doc.add_paragraph()
        img.alignment = WD_ALIGN_PARAGRAPH.CENTER
        img.add_run().add_picture(str(WORK / "lab10_flow.png"), width=Cm(15.0))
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
        if line.startswith(("表10-", "图10-", "代码10-", "日志10-")):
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

doc.core_properties.title = "实验10 AI软件安全风险分析与防护"
doc.core_properties.subject = "角色行为预测工具实验报告"
doc.save(OUT)
print(str(OUT))
print("Tables:", len(doc.tables), "Paragraphs:", len(doc.paragraphs))
