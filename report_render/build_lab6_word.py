from pathlib import Path
import re, json
from PIL import Image, ImageDraw, ImageFont
from docx import Document
from docx.shared import Cm, Pt, RGBColor
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.enum.table import WD_TABLE_ALIGNMENT, WD_CELL_VERTICAL_ALIGNMENT
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.opc.constants import RELATIONSHIP_TYPE as RT

ROOT = Path(__file__).resolve().parent.parent
SOURCE = ROOT / '实验6-工具调用、Agent与Harness实现.md'
OUT = SOURCE.with_suffix('.docx')
WORK = ROOT / 'report_render' / 'lab6'
WORK.mkdir(parents=True, exist_ok=True)

def flow_image():
    im = Image.new('RGB', (1600, 1700), 'white')
    d = ImageDraw.Draw(im)
    font = ImageFont.truetype('C:/Windows/Fonts/msyh.ttc', 26)
    small = ImageFont.truetype('C:/Windows/Fonts/msyh.ttc', 23)
    def box(x,y,w,h,text):
        d.rounded_rectangle((x,y,x+w,y+h),radius=10,fill='#F1F5F9',outline='#526375',width=3)
        lines=text.split('\n')
        for i,t in enumerate(lines):
            bb=d.textbbox((0,0),t,font=font)
            d.text((x+(w-bb[2])/2,y+h/2-len(lines)*18+i*36),t,font=font,fill='black')
    def arrow(points,label=None,pos=None):
        import math
        d.line(points,fill='#526375',width=4)
        (x0,y0),(x,y)=points[-2:];a=math.atan2(y-y0,x-x0)
        d.polygon([(x,y),(x-17*math.cos(a-.45),y-17*math.sin(a-.45)),(x-17*math.cos(a+.45),y-17*math.sin(a+.45))],fill='#526375')
        if label and pos:
            bb=d.textbbox(pos,label,font=small);d.rectangle((bb[0]-5,bb[1]-4,bb[2]+5,bb[3]+4),fill='white');d.text(pos,label,font=small,fill='black')
    nodes=[(25,85,'接收目标与输入校验'),(145,85,'创建任务编号和消息上下文'),(265,100,'检查步数 总时限 取消状态'),(405,100,'确认外发范围\n拒绝或超时不发送'),(545,85,'调用模型并解析响应'),(670,100,'判断工具请求或最终回答'),(810,100,'工具白名单 参数 权限校验'),(950,100,'检查操作确认\n按剩余时限执行工具'),(1090,95,'记录成功 异常 或超时结果'),(1225,100,'请求与对应结果加入上下文')]
    for y,h,t in nodes:box(480,y,610,h,t)
    for (y,h,t),(y2,h2,t2) in zip(nodes,nodes[1:]):arrow([(785,y+h),(785,y2)])
    arrow([(480,1275),(375,1275),(375,315),(480,315)],'下一轮',(382,1090))
    box(1160,265,400,110,'停止\n记录终态和原因');arrow([(1090,315),(1160,315)],'超限',(1097,275))
    box(1160,670,400,115,'最终回答\n检查结构及本轮证据');arrow([(1090,720),(1160,720)],'最终',(1097,680))
    box(1160,890,400,100,'通过则成功返回\n内容供人工复核');arrow([(1360,785),(1360,890)],'通过',(1380,820))
    box(25,670,330,145,'协议或模型异常\n参数或验收错误\n有限重试或修正');arrow([(480,720),(355,720)],'错误',(390,680));arrow([(190,670),(190,315),(480,315)])
    arrow([(1160,760),(1125,760),(1125,1430),(190,1430),(190,815)],'未通过可修正；额度耗尽则停止',(450,1390))
    d.text((500,1360),'工具请求按主列向下执行',font=small,fill='black')
    d.text((115,1530),'每次调用前后均检查总时限；人工确认拒绝或超时均停止。',font=font,fill='black')
    d.text((115,1590),'工具结果与调用编号匹配，加入下一轮模型上下文。',font=font,fill='black')
    path=WORK/'agent_flow.png';im.save(path);return path

def font_run(run,size=None,bold=None,code=False):
    run.font.name='Consolas' if code else 'Times New Roman'
    run._element.get_or_add_rPr().rFonts.set(qn('w:eastAsia'),'等线' if code else '宋体')
    if size:run.font.size=Pt(size)
    if bold is not None:run.bold=bold
    run.font.color.rgb=RGBColor(0,0,0)

def hyperlink(p,label,url):
    h=OxmlElement('w:hyperlink');h.set(qn('r:id'),p.part.relate_to(url,RT.HYPERLINK,is_external=True))
    r=OxmlElement('w:r');pr=OxmlElement('w:rPr');color=OxmlElement('w:color');color.set(qn('w:val'),'1F4E79');pr.append(color)
    r.append(pr);t=OxmlElement('w:t');t.text=label;r.append(t);h.append(r);p._p.append(h)

def inline(p,text):
    tick=chr(96)
    pattern=r'(\[[^\]]+\]\(https?://[^)]+\)|\*\*[^*]+\*\*|'+tick+'[^'+tick+']+'+tick+')'
    for part in re.split(pattern,text):
        if not part:continue
        m=re.fullmatch(r'\[([^\]]+)\]\((https?://[^)]+)\)',part)
        if m:hyperlink(p,m[1],m[2])
        elif part.startswith('**'):font_run(p.add_run(part[2:-2]),bold=True)
        elif part.startswith(tick):font_run(p.add_run(part[1:-1]),code=True)
        else:font_run(p.add_run(part))

doc=Document();s=doc.sections[0]
s.page_width=Cm(21);s.page_height=Cm(29.7)
s.top_margin=Cm(1.8);s.bottom_margin=Cm(1.8);s.left_margin=Cm(2);s.right_margin=Cm(2);s.footer_distance=Cm(.8)
for name in ['Normal','Title','Heading 1','Heading 2','Heading 3','List Bullet']:
    st=doc.styles[name];st.font.color.rgb=RGBColor(0,0,0);st.font.name='Times New Roman'
    st._element.get_or_add_rPr().rFonts.set(qn('w:eastAsia'),'黑体' if name.startswith('Heading') or name=='Title' else '宋体')
    st.font.size=Pt({'Normal':10.5,'Title':20,'Heading 1':15,'Heading 2':12.5,'Heading 3':11,'List Bullet':10.5}[name])
    st.paragraph_format.line_spacing=1.22;st.paragraph_format.space_after=Pt(5)
    if name.startswith('Heading'):
        st.paragraph_format.keep_with_next=True;st.paragraph_format.space_before=Pt(12 if name=='Heading 1' else 8)

def add_table(rows):
    cols=len(rows[0]);table=doc.add_table(rows=1,cols=cols);table.alignment=WD_TABLE_ALIGNMENT.CENTER;table.autofit=False
    weights={2:[3.3,13.7],3:[3,7,7],4:[2.5,5,6,3.5],5:[2.2,4.5,5.2,2.6,2.5]}.get(cols,[17/cols]*cols)
    for col,width in zip(table.columns,weights):col.width=Cm(width)
    borders=OxmlElement('w:tblBorders')
    for side in ['top','bottom','left','right','insideH','insideV']:
        b=OxmlElement('w:'+side);b.set(qn('w:val'),'single');b.set(qn('w:sz'),'4');b.set(qn('w:color'),'D9D9D9');borders.append(b)
    table._tbl.tblPr.append(borders)
    for ri,row in enumerate(rows):
        cells=table.rows[0].cells if ri==0 else table.add_row().cells
        trpr=cells[0]._tc.getparent().get_or_add_trPr();trpr.append(OxmlElement('w:cantSplit'))
        if ri==0:trpr.append(OxmlElement('w:tblHeader'))
        for ci,(cell,value) in enumerate(zip(cells,row)):
            cell.width=Cm(weights[ci]);cell.vertical_alignment=WD_CELL_VERTICAL_ALIGNMENT.CENTER
            pr=cell._tc.get_or_add_tcPr();mar=OxmlElement('w:tcMar')
            for edge in ['top','bottom','left','right']:
                el=OxmlElement('w:'+edge);el.set(qn('w:w'),'80');el.set(qn('w:type'),'dxa');mar.append(el)
            pr.append(mar)
            if ri==0 or ri%2==0:
                sh=OxmlElement('w:shd');sh.set(qn('w:fill'),'DFEAF3' if ri==0 else 'F7F9FB');pr.append(sh)
            p=cell.paragraphs[0];p.paragraph_format.space_after=Pt(2);p.paragraph_format.line_spacing=1.15
            if ri==0:p.alignment=WD_ALIGN_PARAGRAPH.CENTER
            inline(p,value)
            for r in p.runs:font_run(r,size=9,bold=ri==0)
    p=doc.add_paragraph();p.paragraph_format.space_after=Pt(0);p.paragraph_format.line_spacing=Pt(2);p.add_run().font.size=Pt(2)

lines=SOURCE.read_text(encoding='utf-8').splitlines();i=0
while i<len(lines):
    line=lines[i].strip()
    if not line:i+=1;continue
    if line.startswith('~~~') or line.startswith(chr(96)*3):
        fence=line[:3];lang=line[3:];block=[];i+=1
        while i<len(lines) and not lines[i].startswith(fence):block.append(lines[i]);i+=1
        i+=1
        if lang=='mermaid':
            p=doc.add_paragraph();p.alignment=WD_ALIGN_PARAGRAPH.CENTER;p.add_run().add_picture(str(flow_image()),width=Cm(16.6))
        else:
            text='\n'.join(block)
            if lang=='json':
                try:text=json.dumps(json.loads(text),ensure_ascii=False,indent=2)
                except ValueError:pass
            code_lines=text.splitlines()
            for code_index,code_line in enumerate(code_lines):
                p=doc.add_paragraph();p.paragraph_format.space_after=Pt(0);p.paragraph_format.line_spacing=1.05;p.paragraph_format.left_indent=Cm(.3)
                p.paragraph_format.keep_with_next=code_index<len(code_lines)-1
                font_run(p.add_run(code_line),size=8.5,code=True)
            doc.add_paragraph().paragraph_format.space_after=Pt(2)
        continue
    if line.startswith('|'):
        rows=[]
        while i<len(lines) and lines[i].strip().startswith('|'):
            row=[v.strip() for v in lines[i].strip().strip('|').split('|')]
            if not all(re.fullmatch(r':?-+:?',v) for v in row):rows.append(row)
            i+=1
        add_table(rows);continue
    m=re.match(r'^(#{1,4})\s+(.*)$',line)
    if m:
        level=len(m[1]);p=doc.add_paragraph(style='Title' if level==1 else 'Heading '+str(level-1))
        if level==1:
            p.alignment=WD_ALIGN_PARAGRAPH.CENTER
            borders=OxmlElement('w:pBdr')
            for edge in ['top','left','bottom','right','between','bar']:
                border=OxmlElement('w:'+edge);border.set(qn('w:val'),'nil');borders.append(border)
            p._p.get_or_add_pPr().append(borders)
        inline(p,m[2])
    elif line.startswith('- '):
        p=doc.add_paragraph(style='List Bullet');inline(p,line[2:])
    else:
        p=doc.add_paragraph();inline(p,line.lstrip('> ').strip())
        if line.startswith(('表3-','图3-','代码3-','日志3-')):
            p.paragraph_format.keep_with_next=True
            for r in p.runs:r.bold=True
    i+=1
footer=s.footer.paragraphs[0];footer.alignment=WD_ALIGN_PARAGRAPH.CENTER
font_run(footer.add_run('第 '),size=9);fld=OxmlElement('w:fldSimple');fld.set(qn('w:instr'),'PAGE');footer._p.append(fld);font_run(footer.add_run(' 页'),size=9)
doc.core_properties.title='实验6 工具调用 Agent与Harness实现';doc.core_properties.subject='角色行为预测工具实验报告'
doc.save(OUT)
print(str(OUT));print('Tables:',len(doc.tables),'Paragraphs:',len(doc.paragraphs))
