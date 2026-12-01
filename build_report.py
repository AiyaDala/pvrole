from pathlib import Path

from docx import Document
from docx.enum.section import WD_SECTION
from docx.enum.table import WD_CELL_VERTICAL_ALIGNMENT, WD_TABLE_ALIGNMENT
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Cm, Pt, RGBColor


ROOT = Path(__file__).parent
OUTPUT = ROOT / "实验4-软件基础功能开发-角色行为预测应用-测试修订版.docx"


def set_run_font(run, size=10.5, bold=False):
    run.font.name = "宋体"
    run._element.get_or_add_rPr().rFonts.set(qn("w:eastAsia"), "宋体")
    run.font.size = Pt(size)
    run.bold = bold


def set_cell_shading(cell, fill):
    tc_pr = cell._tc.get_or_add_tcPr()
    shading = tc_pr.find(qn("w:shd"))
    if shading is None:
        shading = OxmlElement("w:shd")
        tc_pr.append(shading)
    shading.set(qn("w:fill"), fill)


def set_cell_margins(cell, top=90, start=100, bottom=90, end=100):
    tc = cell._tc
    tc_pr = tc.get_or_add_tcPr()
    tc_mar = tc_pr.first_child_found_in("w:tcMar")
    if tc_mar is None:
        tc_mar = OxmlElement("w:tcMar")
        tc_pr.append(tc_mar)
    for margin, value in (("top", top), ("start", start), ("bottom", bottom), ("end", end)):
        node = tc_mar.find(qn(f"w:{margin}"))
        if node is None:
            node = OxmlElement(f"w:{margin}")
            tc_mar.append(node)
        node.set(qn("w:w"), str(value))
        node.set(qn("w:type"), "dxa")


def set_table_borders(table):
    tbl = table._tbl
    tbl_pr = tbl.tblPr
    borders = tbl_pr.first_child_found_in("w:tblBorders")
    if borders is None:
        borders = OxmlElement("w:tblBorders")
        tbl_pr.append(borders)
    for edge in ("top", "left", "bottom", "right", "insideH", "insideV"):
        tag = f"w:{edge}"
        element = borders.find(qn(tag))
        if element is None:
            element = OxmlElement(tag)
            borders.append(element)
        element.set(qn("w:val"), "single")
        element.set(qn("w:sz"), "4")
        element.set(qn("w:space"), "0")
        element.set(qn("w:color"), "D9D9D9")


def add_para(doc, text="", style=None, bold_prefix=None):
    p = doc.add_paragraph(style=style)
    p.paragraph_format.line_spacing = 1.35
    p.paragraph_format.space_after = Pt(5)
    if bold_prefix and text.startswith(bold_prefix):
        r = p.add_run(bold_prefix)
        set_run_font(r, bold=True)
        r2 = p.add_run(text[len(bold_prefix):])
        set_run_font(r2)
    else:
        r = p.add_run(text)
        set_run_font(r)
    return p


def add_bullets(doc, items):
    for item in items:
        add_para(doc, item, style="List Bullet")


def add_table(doc, headers, rows, widths=None):
    table = doc.add_table(rows=1, cols=len(headers))
    table.alignment = WD_TABLE_ALIGNMENT.CENTER
    table.autofit = True
    set_table_borders(table)
    for i, header in enumerate(headers):
        cell = table.rows[0].cells[i]
        set_cell_shading(cell, "1F4E79")
        cell.vertical_alignment = WD_CELL_VERTICAL_ALIGNMENT.CENTER
        set_cell_margins(cell)
        p = cell.paragraphs[0]
        p.alignment = WD_ALIGN_PARAGRAPH.CENTER
        r = p.add_run(header)
        set_run_font(r, size=9.5, bold=True)
        r.font.color.rgb = RGBColor(255, 255, 255)
    for row_index, row in enumerate(rows):
        cells = table.add_row().cells
        for i, value in enumerate(row):
            cell = cells[i]
            cell.vertical_alignment = WD_CELL_VERTICAL_ALIGNMENT.CENTER
            set_cell_margins(cell)
            if row_index % 2 == 1:
                set_cell_shading(cell, "F3F6F9")
            p = cell.paragraphs[0]
            p.paragraph_format.line_spacing = 1.2
            r = p.add_run(str(value))
            set_run_font(r, size=9)
    if widths:
        for row in table.rows:
            for i, width in enumerate(widths):
                row.cells[i].width = Cm(width)
    doc.add_paragraph().paragraph_format.space_after = Pt(1)
    return table


def add_heading(doc, text, level):
    p = doc.add_paragraph(style=f"Heading {level}")
    p.paragraph_format.space_before = Pt(10 if level == 1 else 6)
    p.paragraph_format.space_after = Pt(5)
    r = p.add_run(text)
    set_run_font(r, size=14 if level == 1 else 11.5, bold=True)
    return p


def build():
    doc = Document()
    section = doc.sections[0]
    section.top_margin = Cm(2.2)
    section.bottom_margin = Cm(2.0)
    section.left_margin = Cm(2.3)
    section.right_margin = Cm(2.3)

    normal = doc.styles["Normal"]
    normal.font.name = "宋体"
    normal._element.rPr.rFonts.set(qn("w:eastAsia"), "宋体")
    normal.font.size = Pt(10.5)
    for style_name in ("Heading 1", "Heading 2"):
        style = doc.styles[style_name]
        style.font.name = "黑体"
        style._element.rPr.rFonts.set(qn("w:eastAsia"), "黑体")
        style.font.color.rgb = RGBColor(0, 0, 0)

    title = doc.add_paragraph(style="Title")
    title.alignment = WD_ALIGN_PARAGRAPH.CENTER
    r = title.add_run("实验4 软件基础功能开发")
    set_run_font(r, size=18, bold=True)
    sub = doc.add_paragraph()
    sub.alignment = WD_ALIGN_PARAGRAPH.CENTER
    r = sub.add_run("角色行为预测应用测试修订版实验报告")
    set_run_font(r, size=12, bold=True)
    add_para(doc, "本报告依据《实验4：软件基础功能开发》完成，保留实验目的和实验内容原文，仅补充第3部分操作记录和第4部分实验小结。")

    add_heading(doc, "1. 实验目的", 1)
    add_bullets(doc, [
        "依据需求与设计基线实现个人软件的非AI业务闭环，形成可持续迭代的工程骨架。",
        "以Spring Boot + Vue前后端开发为课堂讲解和示范案例，理解界面、接口、业务逻辑与数据保存之间的协作方式，并能将这些方法应用到本人选择的技术栈中。",
        "学会审查AI辅助生成的代码，并以版本记录、测试和解释证明本人完成。",
    ])
    add_heading(doc, "2. 实验内容", 1)
    content = [
        ("2.1 迭代计划", [
            "将实验四拆分为“可运行初版”和“测试修订版”两个版本迭代，列出任务、完成条件和风险。",
            "“可运行初版”完成项目骨架，使程序能够正常启动，并至少完成一次核心数据的读取或保存以及一个页面、接口或操作入口。",
            "“测试修订版”补全一条基础业务流程，根据检查和测试结果修复问题。",
            "为初版和修订版分别保留可运行、可演示的Commit或Tag，并说明两个版本之间的具体变化。",
        ]),
        ("2.2 项目骨架与核心数据", [
            "以课堂示例项目为例，后端可以按照控制层、业务层和数据访问层组织代码，前端可以按照页面、组件、路由和接口调用组织代码；不限制技术栈，但需说明各目录或模块承担的职责。",
            "实现核心数据结构及数据保存或状态管理，说明数据库、文件或内存数据的初始化方式。数据库类型和数据访问技术可根据项目需要自行选择并给出选择理由。",
            "提供一组可重复使用的样例数据，并说明如何初始化、清空或恢复；同时处理数据为空、重复、格式错误或读取失败等与本项目有关的情况。",
        ]),
        ("2.3 主要页面、接口与数据交互", [
            "在课堂示例项目中，使用后端接口接收请求、调用业务逻辑并返回结果，由Vue页面发起请求和显示数据；采用其他技术栈时，应实现等价的界面或操作入口与业务逻辑之间的数据交互。",
            "根据个人软件的核心流程，实现必要的输入、列表或详情、编辑或业务操作页面。",
            "说明主要接口或模块调用的输入、输出和校验规则，并分别展示正常数据、空数据和错误输入时的页面、接口或程序反馈。",
        ]),
        ("2.4 非AI关键业务闭环", [
            "选择一条核心用户故事，从用户输入、业务处理、数据保存到结果反馈完整实现。",
            "对照实验3的设计结果，说明各步骤对应的页面、接口、业务模块、数据处理和验收条件。",
            "模拟真实用户，使用具有真实业务含义的测试输入完整运行该流程，保存关键步骤和最终结果，不能用静态页面代替实际执行。",
        ]),
        ("2.5 异常处理、日志与基础测试", [
            "选择与个人软件实际有关的无效输入、数据不存在、依赖不可用或数据冲突等异常进行处理，避免程序直接崩溃或没有反馈。",
            "结合实验2和实验3的设计，整理并执行不少于6个测试用例，记录预期结果、初版结果、修复内容和修订版复测结果。",
            "记录能够帮助定位问题的必要日志，说明日志位置和主要内容。",
        ]),
        ("2.6 AI辅助编码审查", [
            "选取一次AI生成或修改代码的任务，使用AI协作记录说明任务、关键输入、AI建议、采用或拒绝的内容、人工修改和测试验证。",
            "不得只粘贴AI回答；必须解释关键代码为何正确、有哪些局限。",
            "使用代码审查检查不存在的接口、无用依赖、遗漏的异常处理或明显安全问题，并记录至少一处“AI初稿—人工修正—测试通过”的完整证据。",
        ]),
    ]
    for heading, items in content:
        add_heading(doc, heading, 2)
        add_bullets(doc, items)

    add_heading(doc, "3. 操作记录", 1)
    add_para(doc, "本次操作以实验4的“可运行初版—测试修订版”迭代为主线。项目采用Python标准库HTTP Server、SQLite和原生HTML/CSS/JavaScript，代码保存在项目根目录，测试修订版单独保存在test文件夹中。")

    add_heading(doc, "3.1 可运行初版启动与核心数据操作", 2)
    add_para(doc, "操作1：在项目根目录启动初版服务，确认程序能够正常启动并打开角色行为预测页面。初版提供角色设定输入、场景输入和预测操作入口。")
    add_para(doc, "操作2：填写角色“沈砚”，身份为“边境城药师”，目标为“保护妹妹并查明失踪原因”，性格为“谨慎、重承诺”，然后保存角色。页面通过接口将角色档案保存到SQLite数据库，并可重新读取角色列表。")
    add_para(doc, "操作3：输入场景“妹妹被城主带走，沈砚需要决定是否立即行动”，填写候选选择“直接闯入、先寻找证据”，提交预测。初版能够返回规则版行为建议，证明页面、接口、业务逻辑和数据访问层已经连通。")
    add_para(doc, "证据位置：初版入口为app.py，数据访问代码位于storage/database.py，规则预测代码位于services/behavior_engine.py，页面位于templates/index.html，前端操作代码位于static/app.js。")

    add_heading(doc, "3.2 测试修订版结构与启动", 2)
    add_para(doc, "测试修订版放置于test文件夹中，不覆盖初版。启动命令为python test/app.py，服务地址为http://127.0.0.1:8001。启动后先访问/api/health，返回{“status”: “ok”, “version”: “test-revision”}，说明测试修订版服务正常。")
    add_para(doc, "图3-1 操作说明：测试修订版页面用于创建角色、读取角色列表、输入场景和候选选择，并在提交后显示预测建议和预测记录编号。报告中的操作证据对应文件为test/templates/index.html、test/static/app.js和test/static/style.css。")
    add_para(doc, "测试修订版的数据库为test/data/role_predictor_test.db，日志为test/data/app.log；自动化测试使用临时数据库，不覆盖该演示数据。")

    add_heading(doc, "3.3 基础业务闭环操作", 2)
    add_para(doc, "本次完整执行的核心用户故事是：用户保存角色档案，在具体场景下请求角色行为建议，并保存本次预测记录。实际操作顺序如下。")
    add_table(doc, ["步骤", "用户操作", "程序处理", "验收结果"], [
        ("1", "填写并保存沈砚的角色设定", "POST /api/characters；校验必填字段并写入characters表", "返回角色编号，保存成功"),
        ("2", "刷新并选择已保存角色", "GET /api/characters读取SQLite中的角色列表", "页面显示已保存角色"),
        ("3", "输入妹妹失踪或被带走的场景及候选选择", "页面提交character_id、scene、choices", "输入内容进入接口"),
        ("4", "点击生成行为建议", "POST /api/predict；服务端依据character_id重新读取角色档案，再调用规则引擎", "返回3条行为建议及说明"),
        ("5", "查看结果和记录编号", "将scene、choices、result_json写入predictions表", "结果显示，预测记录保存成功"),
    ], widths=[1.0, 4.0, 6.0, 4.0])
    add_para(doc, "本次闭环实际返回3条建议，例如“沈砚会先观察局势，再选择风险较低的行动”。结果明确标注为基础规则版建议，不代表确定预测，复杂或冲突场景需要人工确认。")

    add_heading(doc, "3.4 检查、测试、修复与复测", 2)
    add_para(doc, "初版检查发现：预测时浏览器可以直接拼装角色数据，服务端没有强制依据已保存角色读取；预测结果也没有落库，不能形成从输入到结果保存的完整业务闭环。测试修订版针对这些问题完成了服务端读取角色、预测记录保存、输入校验、重复角色约束和日志记录。")
    add_table(doc, ["编号", "测试用例", "预期结果", "初版检查/问题", "修订版复测"], [
        ("T1", "保存角色后按编号读取", "读取到沈砚且列表有1条记录", "基本功能可用", "通过"),
        ("T2", "保存相同名称和身份的角色", "提示重复，不写入重复数据", "缺少明确冲突处理", "通过"),
        ("T3", "读取不存在的角色编号", "返回角色不存在的错误", "未形成统一反馈", "通过"),
        ("T4", "场景为空时提交预测", "提示请输入当前场景", "校验不完整", "通过"),
        ("T5", "输入有效场景和候选选择", "返回3条规则建议并保存预测记录", "可预测但未保存预测记录", "通过"),
        ("T6", "使用临时数据库执行全套测试", "测试不污染正式演示数据", "缺少隔离说明", "通过"),
    ], widths=[1.0, 4.0, 4.3, 4.3, 2.0])
    add_para(doc, "复测命令为python test/run_tests.py，实际结果为Ran 6 tests in 0.111s，最终输出OK。测试代码位于test/run_tests.py，覆盖角色保存读取、重复角色、角色不存在、空场景、预测使用已保存角色数据和预测记录保存。")

    add_heading(doc, "3.5 异常处理与日志记录", 2)
    add_para(doc, "测试修订版对以下异常给出明确反馈：非法JSON返回“请求数据格式错误，请重新提交”；未选择或不存在的角色返回“请选择有效的角色”或“角色不存在，请刷新角色列表后重试”；空场景返回“请输入当前场景或角色面临的问题”；场景超过1000个字符、候选选择超过500个字符时返回长度限制；相同名称和身份的角色返回重复提示。")
    add_para(doc, "日志文件为test/data/app.log。正常操作记录character_created和prediction_created，校验失败记录validation_failed，未预期异常记录request_failed及堆栈信息。通过日志中的请求路径、角色编号和预测编号可以定位一次业务操作。")

    add_heading(doc, "3.6 AI辅助编码审查记录", 2)
    add_para(doc, "本次实现使用AI协助整理HTTP接口、SQLite数据访问和规则预测代码。AI初稿能够完成基本保存和预测，但审查时发现预测接口如果直接信任浏览器提交的完整角色对象，可能使用未保存或被篡改的人设数据；同时初稿没有保存预测记录，也没有覆盖重复角色、角色不存在和非法输入。")
    add_para(doc, "人工修正内容：将预测接口改为只接收character_id，由服务端通过CharacterRepository.get_by_id读取数据库角色；增加predictions表和save_prediction方法；增加输入长度、空值、重复数据和非法JSON校验；增加health接口和app.log日志。修正后运行6个自动化测试全部通过，并手工执行一次完整业务闭环。")
    add_para(doc, "代码审查结论：当前版本不依赖不存在的接口或第三方包，使用SQL参数绑定降低注入风险，数据库启用外键约束；规则引擎仍然是非AI的基础实现，不能保证真实人物或复杂剧情的确定性，后续若接入大语言模型仍需保留输入校验、结果解释和人工确认。")

    add_heading(doc, "4. 实验小结", 1)
    add_para(doc, "本次实验完成了角色行为预测应用的基础功能开发和测试修订。通过Python标准库HTTP Server搭建服务入口，使用原生HTML/CSS/JavaScript完成页面交互，使用SQLite保存角色档案和预测记录，并将页面、接口、规则业务和数据访问划分为相对独立的模块。")
    add_para(doc, "实验中完成了一条可实际运行的业务闭环：保存角色设定、读取已保存角色、输入当前场景和候选选择、生成行为建议、保存预测记录并反馈记录编号。测试修订版补充了角色编号服务端读取、重复角色检测、异常输入反馈、健康检查和日志记录，六个自动化测试用例全部通过。")
    add_para(doc, "本次实现的预测逻辑是规则版，主要用于验证软件结构和业务流程，暂未接入大语言模型，因此对复杂语义、长期剧情和多角色关系的理解能力有限。后续可以在保持数据校验和人工确认机制的前提下接入模型服务，并增加预测历史查询、角色编辑、更多测试场景和更细致的结果评价。")
    add_para(doc, "通过本次开发，我进一步理解了需求、界面、接口、业务处理、数据保存和测试之间的对应关系，也认识到AI生成代码必须经过接口核对、异常处理审查和可重复测试，才能作为可靠的软件实现。")

    footer = section.footer.paragraphs[0]
    footer.alignment = WD_ALIGN_PARAGRAPH.CENTER
    fr = footer.add_run("实验4 角色行为预测应用")
    set_run_font(fr, size=9)
    doc.save(OUTPUT)
    print(OUTPUT)


if __name__ == "__main__":
    build()
