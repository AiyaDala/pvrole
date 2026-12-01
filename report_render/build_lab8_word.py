"""实验8报告生成：Markdown -> Word(docx)。

- 依据 实验8-AI能力与软件系统集成.md 生成 docx；
- 图8-1（集成调用流程）与图8-2（任务状态）用 PIL 绘制；
- 页面截图来自 report_render/lab8/，按文件名设置宽度；
- 表格、代码、引用提示与页码沿用实验7报告样式。
运行：python report_render/build_lab8_word.py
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
SOURCE = ROOT / "实验8-AI能力与软件系统集成.md"
OUT = ROOT / "实验8-AI能力与软件系统集成.docx"
WORK = ROOT / "report_render" / "lab8"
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
    width, height = 1600, 2160
    im = Image.new("RGB", (width, height), "white")
    d = ImageDraw.Draw(im)
    font = _font(25)
    small = _font(20)
    tiny = _font(18)
    label_font = _font(19)

    def box(x, y, w, h, text, fill="#F1F5F9", outline="#526375", text_font=None):
        d.rounded_rectangle((x, y, x + w, y + h), radius=10, fill=fill, outline=outline, width=3)
        lines = text.split("\n")
        text_font = text_font or font
        line_height = 34
        start_y = y + h / 2 - (len(lines) - 1) * line_height / 2
        for index, line in enumerate(lines):
            bb = d.textbbox((0, 0), line, font=text_font)
            d.text((x + (w - bb[2]) / 2, start_y + index * line_height - 10), line, font=text_font, fill="black")

    def arrow(points, color="#526375", dashed=False, width_line=4):
        if dashed:
            for (x1, y1), (x2, y2) in zip(points, points[1:]):
                length = math.hypot(x2 - x1, y2 - y1)
                if length == 0:
                    continue
                step = 16
                for start in range(0, int(length), step * 2):
                    t1 = start / length
                    t2 = min((start + step) / length, 1.0)
                    d.line(
                        [(x1 + (x2 - x1) * t1, y1 + (y2 - y1) * t1),
                         (x1 + (x2 - x1) * t2, y1 + (y2 - y1) * t2)],
                        fill=color, width=width_line,
                    )
        else:
            d.line(points, fill=color, width=width_line)
        (x0, y0), (x, y) = points[-2:]
        angle = math.atan2(y - y0, x - x0)
        d.polygon(
            [(x, y), (x - 16 * math.cos(angle - 0.45), y - 16 * math.sin(angle - 0.45)),
             (x - 16 * math.cos(angle + 0.45), y - 16 * math.sin(angle + 0.45))],
            fill=color,
        )

    steps = [
        (60, "① 用户/页面：选择角色，填写场景与候选选择", "#F1F5F9"),
        (220, "② HTTP入口：校验 client_id、长度、角色档案  [B1]", "#F1F5F9"),
        (380, "③ 任务服务：创建 task_id，写 queued 任务与事件，立即返回 202", "#E3F2EE"),
        (540, "④ 页面：显示“排队中/处理中”，按 0.7s 轮询【等待步骤】", "#FFF6DA"),
        (700, "⑤ 任务线程：读取角色快照 → 检索 knowledge/ 相关片段  [B2]", "#F1F5F9"),
        (860, "⑥ 模型调用：cloud / stub / mock（超时、不可用、拒答）", "#F1F5F9"),
        (1020, "⑦ 输出校验：JSON结构、字段、条数、置信度、来源编号", "#F1F5F9"),
        (1180, "⑧ 数据层：写结果/来源/耗时/事件 + data/runs/<task_id>.json", "#F1F5F9"),
        (1340, "⑨ 页面：展示建议、置信度、来源与“AI结果需人工核验”  [B3]", "#E3F2EE"),
        (1500, "⑩ 用户接力：编辑保存/重新生成/人工/规则/缓存/放弃", "#F1F5F9"),
        (1660, "⑪ HTTP：复核任务状态、字段与来源编号，防止伪造/重复写入", "#F1F5F9"),
        (1820, "⑫ 数据层：写 saved_results；按保留期清理  [B4]", "#E3F2EE"),
    ]
    main_x, main_w, main_h = 430, 740, 110
    for y, text, fill in steps:
        box(main_x, y, main_w, main_h, text, fill=fill)
    for (y1, _, _), (y2, _, _) in zip(steps, steps[1:]):
        arrow([(800, y1 + main_h), (800, y2)])

    # 侧边分支
    box(20, 200, 370, 110, "输入不合法/超长\n→ 400，不创建任务", fill="#FDECEA")
    arrow([(430, 255), (390, 255)], color="#A33F32")
    box(20, 840, 370, 120, "模型超时/不可用/\n输出异常\n→ failed + 降级入口", fill="#FDECEA", text_font=small)
    arrow([(430, 900), (390, 900)], color="#A33F32")
    box(1210, 520, 370, 110, "刷新/重开页面\n按 client_id 恢复任务列表", fill="#E8F0F8")
    arrow([(1170, 575), (1210, 575)], color="#1F4E79")
    box(1210, 840, 370, 120, "用户取消\n→ cancelled\n迟到结果丢弃并记录", fill="#F1F1F1", text_font=small)
    arrow([(1170, 900), (1210, 900)], color="#526375")
    box(1210, 1320, 370, 110, "服务重启\n→ failed/server_restarted", fill="#FDECEA", text_font=small)
    arrow([(1170, 1375), (1210, 1375)], color="#A33F32")
    box(1210, 1800, 370, 110, "任务归属校验\nclient_id 不匹配 → 404", fill="#E8F0F8", text_font=small)
    arrow([(1170, 1855), (1210, 1855)], color="#1F4E79")

    # 等待标注
    d.line([(300, 540), (300, 650)], fill="#B98220", width=3)
    d.text((310, 570), "等待\n（不可知进度，只显示已等待时间）", font=tiny, fill="#8A5C10")

    legend = (
        "信任边界：B1 用户输入/会话号进入后端，由后端校验并读取角色快照；"
        "B2 仅 knowledge/ 片段进入模型上下文；"
        "B3 模型输出通过结构、字段与来源校验后才进入页面；"
        "B4 保存前再次校验任务状态、字段、来源与任务归属。"
    )
    d.rounded_rectangle((40, 1990, 1560, 2110), radius=10, fill="#F7F9FB", outline="#D9D9D9", width=2)
    d.text((58, 2004), "说明：任务线程与 HTTP 线程分离；轮询期间页面不阻塞；取消只停止界面等待，已发出的模型请求无法中断。", font=tiny, fill="black")
    d.text((58, 2040), legend, font=tiny, fill="black")

    path = WORK / "lab8_flow.png"
    im.save(path)
    return path


def state_image():
    width, height = 1600, 900
    im = Image.new("RGB", (width, height), "white")
    d = ImageDraw.Draw(im)
    font = _font(24)
    label = _font(19)
    small = _font(18)

    def box(x, y, w, h, text, fill, outline):
        d.rounded_rectangle((x, y, x + w, y + h), radius=12, fill=fill, outline=outline, width=3)
        lines = text.split("\n")
        total_h = (len(lines) - 1) * 32
        for index, line in enumerate(lines):
            bb = d.textbbox((0, 0), line, font=font)
            d.text((x + (w - bb[2]) / 2, y + h / 2 - total_h / 2 + index * 32 - 12), line, font=font, fill="black")

    def arrow(points, color="#526375", dashed=False):
        if dashed:
            for (x1, y1), (x2, y2) in zip(points, points[1:]):
                length = math.hypot(x2 - x1, y2 - y1)
                if length == 0:
                    continue
                step = 14
                for start in range(0, int(length), step * 2):
                    t1 = start / length
                    t2 = min((start + step) / length, 1.0)
                    d.line([(x1 + (x2 - x1) * t1, y1 + (y2 - y1) * t1),
                            (x1 + (x2 - x1) * t2, y1 + (y2 - y1) * t2)], fill=color, width=3)
        else:
            d.line(points, fill=color, width=3)
        (x0, y0), (x, y) = points[-2:]
        angle = math.atan2(y - y0, x - x0)
        d.polygon([(x, y), (x - 14 * math.cos(angle - 0.45), y - 14 * math.sin(angle - 0.45)),
                   (x - 14 * math.cos(angle + 0.45), y - 14 * math.sin(angle + 0.45))], fill=color)

    def text(x, y, value, text_font=label, fill="black"):
        bb = d.textbbox((0, 0), value, font=text_font)
        d.rectangle((x - 4, y - 3, x + bb[2] + 4, y + bb[3] + 3), fill="white")
        d.text((x, y), value, font=text_font, fill=fill)

    # 第一行
    box(60, 70, 260, 95, "queued\n排队中", "#E8EEF2", "#526375")
    box(500, 70, 260, 95, "processing\n处理中", "#FFF1D6", "#B98220")
    box(940, 70, 260, 95, "succeeded\n已完成", "#E3F2EE", "#176B62")
    box(1300, 70, 240, 95, "saved\n已保存", "#E3EDF7", "#1F4E79")
    # 第二行
    box(60, 300, 260, 95, "cancelled\n已取消", "#F1F1F1", "#6B6B6B")
    box(500, 300, 260, 95, "failed\n失败", "#FBE4DE", "#A33F32")
    box(940, 300, 260, 95, "manual\n已转人工", "#ECE8F7", "#4D3F87")
    box(1300, 300, 240, 95, "abandoned\n已放弃", "#F1F1F1", "#6B6B6B")
    # 第三行：新任务说明
    box(500, 600, 700, 110, "retry / regenerate：创建新 task_id\n旧任务保留，不覆盖、不重复保存", "#FBF7EC", "#B98220")

    arrow([(320, 117), (500, 117)])
    text(335, 78, "开始执行")
    arrow([(760, 117), (940, 117)])
    text(780, 78, "结构/来源校验通过")
    arrow([(1200, 117), (1300, 117)])
    text(1203, 78, "保存")
    arrow([(630, 165), (630, 300)])
    text(645, 205, "超时/不可用/输出异常")
    arrow([(760, 347), (940, 347)])
    text(780, 307, "人工/规则/缓存")
    arrow([(1070, 165), (1070, 300)])
    text(1085, 200, "转人工")
    # succeeded -> abandoned
    arrow([(1200, 150), (1250, 150), (1250, 347), (1300, 347)])
    text(1150, 380, "放弃", small)
    # failed -> abandoned
    arrow([(760, 395), (1250, 395), (1250, 375), (1300, 375)])
    text(1030, 402, "放弃", small)
    # queued -> cancelled
    arrow([(170, 165), (170, 300)])
    text(185, 210, "排队中取消")
    # processing -> cancelled
    arrow([(500, 155), (430, 155), (430, 347), (320, 347)])
    text(335, 255, "取消（迟到结果丢弃）", small)
    # cancelled -> manual
    arrow([(320, 332), (940, 332)])
    text(600, 300, "人工/规则/缓存", small)
    # retry dashed
    arrow([(500, 360), (380, 360), (380, 117), (320, 117)], dashed=True, color="#B98220")
    text(70, 420, "重试 = 新 task_id（虚线）", small, "#8A5C10")
    # cancelled -> queued dashed
    arrow([(120, 300), (120, 165)], dashed=True, color="#B98220")

    d.rounded_rectangle((40, 760, 1560, 860), radius=10, fill="#F7F9FB", outline="#D9D9D9", width=2)
    d.text((60, 774), "说明：实线为正常状态转换；虚线为重试/重新发起（创建新任务）；saved/manual/abandoned 为终态，只允许删除记录。", font=small, fill="black")
    d.text((60, 808), "所有状态更新与对应状态事件在同一 SQLite 事务中提交；服务重启时 queued/processing → failed/server_restarted。", font=small, fill="black")

    path = WORK / "lab8_state.png"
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
        2: [4.0, 13.0],
        3: [4.2, 5.6, 7.2],
        4: [2.3, 5.4, 5.3, 4.0],
        5: [2.0, 4.0, 4.6, 3.4, 3.0],
        6: [1.7, 3.0, 3.5, 3.0, 3.0, 2.8],
        7: [1.4, 2.5, 2.8, 2.7, 2.6, 2.6, 2.4],
        8: [1.3, 2.1, 2.3, 2.4, 1.9, 1.9, 1.9, 2.2],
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
    inline(p, text)
    for r in p.runs:
        if r.font.size is None:
            font_run(r, size=9.5)


IMAGE_WIDTHS = {
    "lab8_flow.png": 14.2,
    "lab8_state.png": 15.6,
    "lab8_input.png": 9.2,
    "lab8_tasks.png": 13.2,
    "lab8_waiting.png": 15.6,
    "lab8_result.png": 15.4,
    "lab8_edit.png": 12.8,
    "lab8_error.png": 15.4,
    "lab8_cache.png": 15.0,
    "lab8_manual.png": 13.8,
    "lab8_saved_list.png": 14.0,
}


def add_image(path_text, alt):
    path = (ROOT / path_text).resolve()
    if not path.exists():
        p = doc.add_paragraph()
        inline(p, f"（缺图：{path_text}）")
        return
    p = doc.add_paragraph()
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    p.paragraph_format.space_before = Pt(3)
    p.paragraph_format.space_after = Pt(2)
    p.paragraph_format.keep_with_next = True
    width = IMAGE_WIDTHS.get(path.name, 15.0)
    p.add_run().add_picture(str(path), width=Cm(width))


doc = Document()
s = doc.sections[0]
s.page_width = Cm(21)
s.page_height = Cm(29.7)
s.top_margin = Cm(1.7)
s.bottom_margin = Cm(1.7)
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
state_image()

lines = SOURCE.read_text(encoding="utf-8").splitlines()
i = 0
while i < len(lines):
    line = lines[i].strip()
    if not line:
        i += 1
        continue
    image_match = re.fullmatch(r"!\[(.*?)\]\((.+?)\)", line)
    if image_match:
        alt, path_text = image_match[1], image_match[2]
        add_image(path_text, alt)
        i += 1
        if i < len(lines) and lines[i].strip() == alt:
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
            p.add_run().add_picture(str(flow_image()), width=Cm(16.0))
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
                p.paragraph_format.line_spacing = 1.02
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
        if line.startswith("图8-"):
            p.alignment = WD_ALIGN_PARAGRAPH.CENTER
            p.paragraph_format.space_before = Pt(1)
            p.paragraph_format.space_after = Pt(8)
            for r in p.runs:
                r.bold = True
                r.font.size = Pt(9)
        elif line.startswith(("表8-", "代码8-", "日志8-")):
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

doc.core_properties.title = "实验8 AI能力与软件系统集成"
doc.core_properties.subject = "角色行为预测工具实验报告"
doc.save(OUT)
print(str(OUT))
print("Tables:", len(doc.tables), "Paragraphs:", len(doc.paragraphs))