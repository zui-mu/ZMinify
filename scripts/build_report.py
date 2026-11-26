from pathlib import Path
import argparse
import csv

from docx import Document
from docx.enum.style import WD_STYLE_TYPE
from docx.enum.table import WD_CELL_VERTICAL_ALIGNMENT, WD_TABLE_ALIGNMENT
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Inches, Pt, RGBColor
from docx.opc.constants import RELATIONSHIP_TYPE


ROOT = Path(__file__).resolve().parents[1]
parser = argparse.ArgumentParser(description="从归档实验数据生成课程报告")
parser.add_argument("--output", type=Path, default=ROOT / "runs/report-build/generated-report.docx")
OUTPUT = parser.parse_args().output
STAGE_A = ROOT / "runs/stage-a-chair"
STAGE_B = ROOT / "runs/stage-b-chair"
STAGE_C = ROOT / "runs/stage-c-chair"

doc = Document()
section = doc.sections[0]
section.page_width = Inches(8.5)
section.page_height = Inches(11)
section.left_margin = section.right_margin = Inches(0.85)
section.top_margin = Inches(0.68)
section.bottom_margin = Inches(0.60)
section.footer_distance = Inches(0.28)
doc.core_properties.title = "基于遗传算法的家具网格自适应降面"
doc.core_properties.subject = "遗传算法课程小作业"
doc.core_properties.author = ""
doc.core_properties.keywords = "遗传算法，网格降面，QEM，剪影IoU，面数预算"


def font_style(style, chinese, latin, size, bold=False, color="000000"):
    style.font.name = latin
    style.font.size = Pt(size)
    style.font.bold = bold
    style.font.italic = False
    style.font.color.rgb = RGBColor.from_string(color)
    fonts = style.element.get_or_add_rPr().rFonts
    fonts.set(qn("w:eastAsia"), chinese)
    for attribute in ("asciiTheme", "hAnsiTheme", "eastAsiaTheme", "cstheme"):
        fonts.attrib.pop(qn(f"w:{attribute}"), None)


def setup_style(name, chinese, latin, size, *, bold=False, color="000000", before=0, after=0,
                spacing=1.24, keep=False):
    if name not in doc.styles:
        doc.styles.add_style(name, WD_STYLE_TYPE.PARAGRAPH)
    style = doc.styles[name]
    font_style(style, chinese, latin, size, bold, color)
    fmt = style.paragraph_format
    fmt.space_before = Pt(before)
    fmt.space_after = Pt(after)
    fmt.line_spacing = spacing
    fmt.keep_with_next = keep
    fmt.widow_control = True
    return style


setup_style("Normal", "SimSun", "Times New Roman", 11.5, after=7, spacing=1.26)
setup_style("Title", "Microsoft YaHei", "Microsoft YaHei", 25, bold=True, after=13, spacing=1.17, keep=True)
setup_style("Heading 1", "Microsoft YaHei", "Microsoft YaHei", 17, bold=True, before=4, after=9, keep=True)
setup_style("Heading 2", "Microsoft YaHei", "Microsoft YaHei", 12.4, bold=True, before=9, after=5, keep=True)
setup_style("ReportMeta", "Microsoft YaHei", "Microsoft YaHei", 10.5, color="39434D", after=20)
setup_style("ReportKicker", "Microsoft YaHei", "Microsoft YaHei", 11, bold=True, after=10)
setup_style("ReportCaption", "SimSun", "Times New Roman", 10.5, color="39434D", before=3, after=7, spacing=1.15)
setup_style("ReportTableCaption", "SimSun", "Times New Roman", 10.5, bold=True, before=4, after=4, keep=True)
setup_style("ReportTableText", "SimSun", "Times New Roman", 10.25, after=0, spacing=1.15)
setup_style("ReportCode", "Microsoft YaHei", "Consolas", 10, color="27323E", after=3, spacing=1.13)
setup_style("ReportEquation", "Cambria Math", "Cambria Math", 12, before=1, after=6, spacing=1.12)
setup_style("ReportFooter", "SimSun", "Times New Roman", 9.5, color="39434D")

for name in ("Title", "Heading 1", "Heading 2"):
    ppr = doc.styles[name].element.get_or_add_pPr()
    border = ppr.find(qn("w:pBdr"))
    if border is not None:
        ppr.remove(border)


def element(tag, **attributes):
    node = OxmlElement(tag)
    for key, value in attributes.items():
        node.set(qn(key.replace("_", ":")), str(value))
    return node


def text(contents, style=None):
    return doc.add_paragraph(contents, style)


def heading(contents, level=1):
    return doc.add_heading(contents, level=level)


def new_page(contents):
    title = heading(contents)
    title.paragraph_format.page_break_before = True
    return title


def mixed(leading, rest):
    paragraph = doc.add_paragraph()
    paragraph.add_run(leading).bold = True
    paragraph.add_run(rest)
    return paragraph


def fraction(numerator, denominator):
    n = element("m:num")
    d = element("m:den")
    n.extend(math_parts(numerator))
    d.extend(math_parts(denominator))
    f = element("m:f")
    f.extend((n, d))
    return f


def subscript(base, sub):
    e = element("m:e")
    s = element("m:sub")
    e.extend(math_parts(base))
    s.extend(math_parts(sub))
    result = element("m:sSub")
    result.extend((e, s))
    return result


def math_parts(parts):
    if isinstance(parts, str):
        parts = [parts]
    converted = []
    for part in parts:
        if isinstance(part, str):
            run = element("m:r")
            content = element("m:t")
            content.set(qn("xml:space"), "preserve")
            content.text = part
            run.append(content)
            converted.append(run)
        else:
            converted.append(part)
    return converted


def equation(*parts):
    paragraph = doc.add_paragraph(style="ReportEquation")
    paragraph.alignment = WD_ALIGN_PARAGRAPH.CENTER
    math = element("m:oMath")
    math.extend(math_parts(parts))
    paragraph._p.append(math)
    return paragraph


def table(caption, headers, rows, widths, *, numeric=None):
    text(caption, "ReportTableCaption")
    t = doc.add_table(rows=1, cols=len(headers))
    t.alignment = WD_TABLE_ALIGNMENT.CENTER
    t.autofit = False
    for column, width in zip(t.columns, widths):
        column.width = Inches(width)
    pr = t._tbl.tblPr
    borders = element("w:tblBorders")
    for side in ("top", "left", "bottom", "right", "insideH", "insideV"):
        borders.append(element(f"w:{side}", w_val="single", w_sz=6, w_color="D9D9D9"))
    pr.append(borders)
    margins = element("w:tblCellMar")
    for side, value in (("top", 62), ("bottom", 62), ("left", 100), ("right", 100)):
        margins.append(element(f"w:{side}", w_w=value, w_type="dxa"))
    pr.append(margins)

    numeric = set(range(1, len(headers))) if numeric is None else set(numeric)
    for row_index, values in enumerate([headers, *rows]):
        row = t.rows[0] if row_index == 0 else t.add_row()
        rpr = row._tr.get_or_add_trPr()
        rpr.append(element("w:cantSplit"))
        if row_index == 0:
            rpr.append(element("w:tblHeader"))
        for col_index, (cell, value, width) in enumerate(zip(row.cells, values, widths)):
            cell.width = Inches(width)
            cell.vertical_alignment = WD_CELL_VERTICAL_ALIGNMENT.CENTER
            if row_index == 0 or row_index % 2 == 0:
                cell._tc.get_or_add_tcPr().append(element(
                    "w:shd", w_val="clear", w_fill="E9F0F6" if row_index == 0 else "F8FAFC",
                ))
            paragraph = cell.paragraphs[0]
            paragraph.style = "ReportTableText"
            if row_index == 0:
                paragraph.alignment = WD_ALIGN_PARAGRAPH.CENTER
            elif col_index in numeric:
                paragraph.alignment = WD_ALIGN_PARAGRAPH.RIGHT
            run = paragraph.add_run(str(value))
            run.bold = row_index == 0
    foot = doc.add_paragraph()
    foot.paragraph_format.space_after = Pt(4)
    foot.paragraph_format.line_spacing = Pt(1)
    foot.add_run().font.size = Pt(1)
    return t


def fig(path, width, caption, alt):
    paragraph = doc.add_paragraph()
    paragraph.alignment = WD_ALIGN_PARAGRAPH.CENTER
    paragraph.paragraph_format.space_before = Pt(3)
    paragraph.paragraph_format.space_after = Pt(0)
    paragraph.paragraph_format.keep_with_next = True
    picture = paragraph.add_run().add_picture(str(path), width=Inches(width))
    picture._inline.docPr.set("descr", alt)
    caption_p = text(caption, "ReportCaption")
    caption_p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    return picture


def code(contents):
    paragraph = text(contents, "ReportCode")
    paragraph.paragraph_format.left_indent = Inches(0.15)
    return paragraph


def source(label, url):
    paragraph = doc.add_paragraph()
    paragraph.paragraph_format.left_indent = Inches(0.30)
    paragraph.paragraph_format.first_line_indent = Inches(-0.30)
    paragraph.paragraph_format.space_after = Pt(4)
    paragraph.add_run(label + " ")
    hyperlink = element("w:hyperlink")
    hyperlink.set(qn("r:id"), paragraph.part.relate_to(url, RELATIONSHIP_TYPE.HYPERLINK, is_external=True))
    run, props, token = element("w:r"), element("w:rPr"), element("w:t")
    props.append(element("w:color", w_val="245579"))
    props.append(element("w:u", w_val="single"))
    run.append(props)
    token.text = "来源链接"
    run.append(token)
    hyperlink.append(run)
    paragraph._p.append(hyperlink)


def csv_rows(path):
    with path.open(encoding="utf-8", newline="") as source_file:
        return list(csv.DictReader(source_file))


footer = section.footer.paragraphs[0]
footer.style = "ReportFooter"
footer.alignment = WD_ALIGN_PARAGRAPH.CENTER
page = element("w:fldSimple", w_instr="PAGE")
page_run = element("w:r")
page_value = element("w:t")
page_value.text = "1"
page_run.append(page_value)
page.append(page_run)
footer._p.append(page)

# Page 1
text("课程小作业报告", "ReportKicker")
text("基于遗传算法的家具网格自适应降面", "Title")
text("姓名  ____________________     学号  ____________________", "ReportMeta")
heading("摘要", 2)
text(
    "本实验研究一把八分件弯木椅在 2,000 个三角面内的降面分配。先用二次误差度量（QEM）为每个部件生成离散候选，"
    "再用遗传算法（GA）最大化整椅多视角剪影交并比与面积加权部件表面误差构成的适应度。四组四档的穷举用于验证评分与搜索，"
    "八实体六档用于正式对比。等同的 512 次不同可行组合评估预算下，GA 在五个种子上的历史最优适应度均高于对应的随机搜索，"
    "平均值分别为 0.98809733 和 0.98776017。GA 代表解在原三视角的 1024 像素复测中平均 IoU 最高，"
    "整椅 QEM 的整椅表面距离最小，统一比例方案的扶手距离和后斜留出视角表现最好。"
)
mixed("关键词　", "遗传算法　网格降面　QEM　三角面预算　剪影 IoU")
heading("1 研究问题与假设")
text(
    "同一把椅子的弯曲扶手、椅背、座面和椅腿对降面有不同的敏感度。统一比例能够直接给出可行方案，"
    "却会继承高模的原始三角面分布。本实验从“弯曲扶手可能需要保留更多面数”的假设出发，"
    "检验重新分配能否提高形状保真度，并用等量独立评分比较 GA 与随机搜索。"
)
fig(ROOT / "data/chair/chair_preview.png", 3.65, "图 1　作为实验对象的八分件弯木椅",
    "原创弯木椅的斜侧渲染，展示椅背、座面、两条扶手和四条椅腿。")

# Page 2
new_page("2 网格建模与适应度")
heading("2.1 资产与候选档位", 2)
text(
    "输入为本项目在 Blender 5.2.3 LTS 中制作的原创弯木椅。椅背 5,376 面，座面 5,760 面，左右扶手各 9,040 面，"
    "四条腿各 2,560 面，共 39,456 面。八份 PLY 使用同一世界坐标系，以米为单位，+Y 朝前、+Z 向上。"
    "部件各自封闭，装配接触处保留少量几何交叠。"
)
text(
    "以原整椅包围盒中心 c 和对角线 D 归一化顶点。每个部件从同一原始网格独立调用 Open3D 的 QEM 降面接口 [1–2]。"
    "程序以统一比例为起点校准实际面数，选得 r₀≈5.0791%，正好产生 2,000 面。正式实验的六档请求倍率为 "
    "0.45、0.65、0.85、1.00、1.25、1.50，预算和实验表都使用回读核对过的实际面数。"
)
equation("v′ = ", fraction("v − c", "D"), "     D = 1.250361 m")
heading("2.2 染色体与约束", 2)
text(
    "正式染色体按椅背、座面、左扶手、右扶手、左前腿、右前腿、左后腿、右后腿排列。"
    "每个基因 lᵢ 取 0 至 5，指向该实体的一种 QEM 档位。nᵢ,ₗ 表示该档严格按网格读取的三角面数。"
)
equation("x = (", subscript("l", "1"), ", … , ", subscript("l", "8"), ")     ",
         "N(x) = ∑ ", subscript("n", "i,lᵢ"), " ≤ 2,000")
heading("2.3 轮廓与表面误差", 2)
text(
    "在正面（0°，0°）、右侧（90°，0°）和前斜（45°，20°）建立固定 512×512 正交视角。"
    "每个像素的光线命中任意三角形即为前景 [3]。各视角将选中档位的部件掩码逐像素取 OR，"
    "与原整椅剪影 R 比较，再等权平均。存在投影重叠时，同一个部件升档的 IoU 收益可随其他部件档位改变。"
)
equation(subscript("IoU", "v"), "(x) = ", fraction("|Mᵥ(x) ∩ Rᵥ|", "|Mᵥ(x) ∪ Rᵥ|"),
         "     ", subscript("M", "v"), "(x) = ⋃ ", subscript("M", "i,lᵢ,v"))
text(
    "部件误差 eᵢ,ₗ 取两个方向的平均点到表面距离再平均，每个方向按三角形面积抽取 20,000 点并固定种子 [4]。"
    "距离在整椅归一化坐标中计算。wᵢ 为原始部件面积占比。最终适应度越大越好，预算作为硬约束。"
)
equation(subscript("E", "part"), "(x) = ∑ ", subscript("w", "i"), " ", subscript("e", "i,lᵢ"),
         "     F(x) = (IoU₁ + IoU₂ + IoU₃)/3 − λ", subscript("E", "part"), "(x)")
text(
    "每件每档的剪影、表面误差与面数均在搜索前缓存。只使用可加的部件误差时可以按面数做动态规划。"
    "复合目标还包含依赖整个组合的投影并集，因此本实验采用 GA 搜索，并用小规模穷举核对。"
)

# Page 3
new_page("3 遗传算法设计与实现")
heading("3.1 种群初始化与遗传操作", 2)
text(
    "随机为每个基因抽档，修复超预算的提案后组成初始种群。用锦标赛选择父代，比较顺序依次为"
    "适应度较高、实际面数较少及档位元组字典序。每个子代以 0.8 的概率做均匀交叉，每个位点等概率继承其中一个父代。"
    "每代直接继承一个精英。阶段 B 的原始参数用于穷举验收和消融，正式参数在先导试跑后锁定。"
)
table("表 1　原始和正式 GA 参数", ["环节", "阶段 B 原始方案", "阶段 C 正式方案"], [
    ["种群与选择", "16 个体，三元锦标赛", "24 个体，二元锦标赛"],
    ["交叉与保留", "0.8 均匀交叉，保留 1 个精英", "0.8 均匀交叉，保留 1 个精英"],
    ["变异", "以 0.25 的概率随机改一个基因", "0.5 的概率尝试一升一降，否则按基因独立以 0.15 的概率换档"],
    ["超预算修复", "优先用最接近超额面数的一步足额降档", "每步按单位节省面数的误差增量选档"],
    ["每种子停止条件", "64 个不同可行评估或 2,048 次提交", "512 个不同可行评估或 8,192 次提交"],
], [1.33, 2.55, 2.92], numeric=[])
text(
    "预算转移在两个不同基因上同时执行相邻升档与降档，从结果可行的档位对中随机抽取。无可行对时使用独立基因变异。"
    "独立变异在触发的位点从其他有效档中随机换档，允许一次改变多个部件。"
)
heading("3.2 预算修复与评估计数", 2)
text(
    "设一档降级实际释放 sᵢ 个面，引起面积加权表面误差变化 δᵢ。原修复先找一步即可覆盖预算超额的操作，"
    "优先选择剩余差值最小者。没有足额一步操作时，按 δᵢ/sᵢ 选择并继续评估剩余超额。正式修复每一步直接选择"
    "δᵢ/sᵢ 最小的相邻降档，平局按基因顺序处理，直到 N(x)≤2,000。"
)
equation(subscript("δ", "i"), " = ", subscript("w", "i"), " (", subscript("e", "i,lᵢ−1"), " − ",
         subscript("e", "i,lᵢ"), ")     ", subscript("s", "i"), " = ", subscript("n", "i,lᵢ"), " − ", subscript("n", "i,lᵢ−1"))
text(
    "总提交数记录初始化和每一个新提案，直接继承的精英不重复提交。修复后首次出现的可行染色体才扣减有效评估预算。"
    "重复染色体从本轮缓存获取分数。随机搜索逐基因独立抽档，并使用与同阶段 GA 相同的修复、目标和计数方式。"
)
heading("3.3 实现过程", 2)
code("生成并缓存各档候选 → 初始化 → 修复并查缓存 → 评分与更新历史最优")
code("达到任一上限即结束，否则保留精英，选择、交叉和变异后进入下一代")
text(
    "Python 实现分为网格和候选、组合评分、搜索与分阶段入口。正式对比同时生成统一比例分件 QEM 和直接整椅 QEM。"
    "直接整椅 QEM 的输出用共同几何指标比较。"
)

# Page 4
new_page("4 试跑与验证设计")
text(
    "实验分三个阶段。阶段 A 从正式资产取左扶手，检查网格读取、QEM、正交剪影和表面距离。"
    "阶段 B 将八件合成椅背、座面、扶手、椅腿四组，穷举四档组合并核对搜索。"
    "阶段 C 允许八个实体独立选六档，先校准评分权重和预算，再按预定种子比较。"
)
heading("4.1 阶段 A 左扶手试跑", 2)
text(
    "左扶手原始模型有 9,040 个三角面。分别请求 400 面和 80 面，两份文件回读所得面数都达到请求值。"
    "阶段 A 使用左扶手自身的包围盒尺度，表中显示还原到原坐标系后的毫米值。"
)
table("表 2　左扶手两档实测", ["请求面数", "回读面数", "三视角平均 IoU", "双向平均表面距离 mm"], [
    ["400", "400", "0.97333", "0.662"],
    ["80", "80", "0.85734", "3.269"],
], [1.26, 1.25, 1.82, 2.47], numeric=[0, 1, 2, 3])
fig(STAGE_A / "figures/silhouette_overlay.png", 5.68,
    "图 2　原始左扶手与 400 面及 80 面候选的三视角剪影叠加",
    "两行分别比较400面、80面，三列为正面、右侧和前斜。橙色低模缺失，蓝色低模多出。")
text(
    "80 面档在弯曲段的侧面和斜侧轮廓上出现更宽的漏缺与多出条带，呈现粗三角网格近似曲线时的弦切偏差。"
    "双向表面距离约为 400 面档的 4.9 倍。这次试跑确认剪影与距离能共同区分同一资产的两档质量。"
)
mixed("基础验收。", "手算样例核对 IoU 为 1、0 和 1/3。同一网格自测与已知法向位移的平行方片核对表面距离。"
      "阶段 B、C 继续验证预算、网格回读、搜索单调性与剪影缓存。")

# Page 5
new_page("5 阶段 B 穷举与停滞诊断")
text(
    "四组四档共有 256 种原始组合，实际面数为 1,196–2,802。160 种满足预算、96 种超限。"
    "所有组合通过预算修复核对，三个视角共 768 次整椅直接投射和 OR 缓存逐像素一致。"
    "最低档座面为 174 面，四条腿各 78 面。九处预定接触的 144 种档位配对均保留几何相交。"
)
fig(STAGE_B / "figures/exhaustive_distribution.png", 6.68,
    "图 3　阶段 B 的面数分布及 160 个可行组合的适应度",
    "左图为256种组合实际面数分布，右图为可行候选适应度散点，标出统一比例和穷举最优。")
text(
    "取 λ=10 时，穷举最优 (3,2,1,2) 使用 1,926 面，适应度为 0.98694131，高于 2,000 面统一比例的 0.98628746。"
    "椅背增加 110 面，两条扶手各减少 92 面，平均 IoU 从 0.990151 升至 0.990691，侧面 IoU 略降。"
    "在 1,980–2,000 面的五个近同面数方案中，统一比例的适应度最高。"
)
text(
    "原 GA 的五个种子都达到 2,048 次提交上限，实际评估 22–46 个不同组合，重复率 97.75%–98.93%。"
    "以统一比例为例，单独将椅背升档得到 2,110 面，原修复恰好省 110 面，从而撤销变化。"
    "按单位面数误差修复时，降扶手的代价约为 8.87×10⁻⁸，低于降椅背的 2.52×10⁻⁷，"
    "同一提案因此进入 1,926 面的穷举最优。"
)
table("表 3　阶段 B 的两因素回放（各设置五个种子）", ["选择与变异", "预算修复", "每种子不同评估数", "命中穷举最优"], [
    ["原始", "原始", "22–46", "1/5"],
    ["原始", "单位面数误差", "28–41", "4/5"],
    ["改进", "原始", "64", "5/5"],
    ["改进", "单位面数误差", "64", "5/5"],
], [1.54, 1.75, 1.80, 1.71], numeric=[2, 3])
text(
    "改修复提高了原算子的命中次数，五次仍触及提交上限。改进选择与变异后，两种修复均能跑满 64 次评估。"
    "新修复还将映射到穷举最优的原始提案由 1 个增加到 6 个，随机搜索采用同一修复也五次命中。"
)

# Page 6
new_page("6 阶段 C 先导与正式搜索")
text(
    "八实体六档生成 48 份候选。面数计数得到 1,679,616 个组合，其中 1,076,809 个满足预算。"
    "先导独立抽取 384 个可行组合，以第 10 至第 90 百分位的跨度衡量两项得分。取 λ=10 时，表面误差惩罚值跨度"
    "约为 IoU 跨度的 0.573 倍，因此保留该权重。先导种子 101、102 均完成 512 次可行独立评分，"
    "正式实验冻结参数并使用种子 0–4。"
)
inset = ROOT / "docs/figures/search_efficiency_inset.png"
fig(inset if inset.is_file() else STAGE_C / "figures/search_efficiency.png", 6.67,
    "图 4　正式实验的历史最优适应度曲线及后段局部放大" if inset.is_file()
    else "图 4　正式实验的历史最优适应度曲线",
    "横轴为不同可行组合的累计评分次数，纵轴为至当时的最高适应度。实线为遗传算法，虚线为随机搜索。")

summary = csv_rows(STAGE_C / "search_common_prefix.csv")
by_method = {(row["method"], int(row["seed"])): float(row["best_fitness"]) for row in summary}
table("表 4　每个种子完成 512 次独立评分时的历史最优适应度",
      ["种子", "遗传算法", "随机搜索", "GA 减随机"],
      [[str(seed), f"{by_method['ga', seed]:.8f}", f"{by_method['random', seed]:.8f}",
        f"{by_method['ga', seed] - by_method['random', seed]:+.8f}"] for seed in range(5)],
      [0.97, 1.98, 1.98, 1.87], numeric=[0, 1, 2, 3])
text(
    "GA 与随机搜索的五种子均值±样本标准差分别为 0.98809733±0.00007500 和 0.98776017±0.00011850。"
    "两条均值曲线第 8 次首次超过统一比例。GA 均值自第 61 次持续更高，阴影带自第 332 次起持续分离。"
    "阴影显示五个种子的样本标准差。GA 用 581–610 次提交完成预算，有效率为 83.93%–88.12%，随机搜索用 513–517 次提交。"
)

# Page 7
new_page("7 共同几何指标与面数分配")
text(
    "分别按 512 像素下的复合适应度选定 GA 和随机搜索的代表解。四份方案重新读取网格后，用同一相机和参考点"
    "计算原三视角在两个分辨率下的 IoU，并额外核对后斜视角（135°，20°）。整椅距离为双向平均，扶手距离为"
    "同一批原左、右扶手点到各整椅低模的单向平均，均还原到实际毫米尺度。"
)
metric_rows = []
method_names = {"uniform_qem": "统一比例 QEM", "ga": "遗传算法", "random": "随机搜索", "whole_qem": "整椅 QEM"}
for row in csv_rows(STAGE_C / "metrics.csv"):
    metric_rows.append([
        method_names[row["method"]], f"{int(row['actual_triangles']):,}", f"{float(row['mean_iou_512']):.6f}",
        f"{float(row['mean_iou_1024']):.6f}", f"{float(row['holdout_iou_1024']):.6f}",
        f"{float(row['surface_error_mm']):.3f}", f"{float(row['surface_error_arms_to_mesh_mm']):.3f}",
    ])
table("表 5　四种方法的共同几何指标", [
    "方法", "面数", "三视角\n512 IoU", "三视角\n1024 IoU", "后斜\n1024 IoU", "整椅距离\nmm", "扶手距离\nmm",
], metric_rows, [1.28, 0.65, 0.95, 0.96, 1.00, 0.98, 0.98])
text(
    "统一比例、GA 和整椅 QEM 都用满 2,000 面，随机搜索用 1,994 面。GA 在原三视角平均 IoU 上领先，"
    "由 512 提高到 1024 像素后仍保持同样排序。整椅 QEM 的整椅距离最小，统一比例的扶手距离最小，"
    "且在未参与搜索的后斜视角取得最高 IoU。"
)
part_names = {"back": "椅背", "seat": "座面", "arm_left": "左扶手", "arm_right": "右扶手",
              "leg_front_left": "左前腿", "leg_front_right": "右前腿",
              "leg_rear_left": "左后腿", "leg_rear_right": "右后腿"}
allocation_rows = []
for row in csv_rows(STAGE_C / "allocations.csv"):
    vals = [int(row[k]) for k in ("high_triangles", "uniform_qem_triangles", "ga_triangles", "random_triangles")]
    allocation_rows.append([part_names[row["part"]], *(f"{v:,}" for v in vals), f"{vals[2] - vals[1]:+d}" if vals[2] != vals[1] else "0"])
allocation_rows.append(["整椅", "39,456", "2,000", "2,000", "1,994", "0"])
table("表 6　逐实体的实际三角面数", ["实体", "高模", "统一比例", "遗传算法", "随机搜索", "GA 相对统一比例"],
      allocation_rows, [1.20, 0.84, 1.03, 1.03, 1.02, 1.68])
text(
    "GA 将椅背从 272 面提到 408 面，随机搜索则给座面分了 438 面。GA 保留左前腿 130 面，右前腿降为"
    " 110 面，两条后腿均增至 162 面。两个独立搜索的代表解都保留左扶手 458 面，将右扶手降到 206 面。"
)

# Page 8
new_page("8 讨论与局限性")
fig(STAGE_C / "figures/arm_wireframe.png", 5.73,
    "图 5　四种方法的右扶手线框与原始轮廓",
    "四种方案以相同前斜相机和裁切范围显示右扶手。橙线为原轮廓，GA与随机搜索的管件线框更稀疏。")
heading("8.1 分配结果与初始假设", 2)
text(
    "原双扶手占 45.82% 的三角面，却只占 13.57% 的原始表面积。座面和椅背的面积占比分别为 34.14% 和 32.65%。"
    "统一比例为两条扶手保留了 916 面。阶段 B 的最优方案反而给椅背增加预算，说明原始采样密度与当前评分下的"
    "边际收益存在差异。阶段 C 进一步显示，按同一整体目标搜索时，局部曲面与整椅投影的得分会有取舍。"
)
heading("8.2 左右非对称及适用范围", 2)
text(
    "两种搜索的代表解独立得到左 458 面、右 206 面。图 5 中两种搜索的右扶手线框明显更稀疏，局部线段偏离原始轮廓。"
    "这一结果与非镜像相机下不同部件的遮挡和轮廓贡献差异相符。同为 206 面时，左、右独立 QEM 候选的无量纲"
    "表面误差分别为 0.00106450 和 0.00099612，几何项本身也有差异。现有设计无法分离这两种影响。"
)
text(
    "结论适用于本椅子、候选档位、2,000 面预算和指定目标。五个种子考察搜索随机性，后斜视角用于检验同一模型"
    "的新观察方向。若应用要求对称，后续可比较镜像相机或对称部件共享基因。"
)

# Page 9
new_page("9 结论与复现")
text(
    "本实验在固定三角面预算下完成了部件级离散分配。小规模穷举验证了评分和硬约束，搜索消融表明"
    "修复规则可改变可达解，而选择与变异的组合改变了在提交上限内发现新解的能力。"
    "正式实验中，改进 GA 在等同的 512 次可行独立评分下五次获得更高的复合适应度，代表解在原三视角"
    "上保留了更多整椅轮廓。局部扶手与后斜视角存在实际损失，整椅 QEM 在全局表面距离上表现更好。"
)
heading("9.1 实现环境与运行入口", 2)
text(
    "实验使用 Python 3.11.9、Open3D 0.19.0、NumPy 2.4.6 和 Matplotlib 3.11.2。"
    "在项目虚拟环境中，从项目根目录按下列命令复跑。再次执行时使用新的运行名。"
)
for command in (
    r"python run.py probe",
    r"python run.py stage-b --run-id report-b",
    r"python run.py replay-b-search --baseline-run report-b",
    r"python run.py stage-c-pilot --run-id report-pilot",
    r"python run.py stage-c --config runs/report-pilot/formal_config.json",
    r"python -m unittest discover -s tests",
):
    code(command)
text("39 项自动化测试通过。48 个候选和 4 个代表网格均已回读核对面数。抽查 8 个组合，三个视角均为零像素差异。")
heading("9.2 结果文件索引", 2)
table("表 7　报告数据的项目内位置", ["用途", "运行目录与主要文件"], [
    ["阶段 A 单扶手", "runs/stage-a-chair · metrics.csv"],
    ["阶段 B 穷举与投影", "runs/stage-b-chair · exhaustive.csv、or_consistency.csv"],
    ["搜索修复与消融", "runs/stage-b-search-replay · repair_steps.csv、ga_ablation.csv"],
    ["阶段 C 权重与预算", "runs/stage-c-pilot · pilot_manifest.json、formal_config.json"],
    ["阶段 C 正式证据", "runs/stage-c-chair · search_common_prefix.csv、metrics.csv、allocations.csv"],
], [1.75, 5.05], numeric=[])
heading("参考文献", 2)
source("[1] Garland M, Heckbert P S. Surface Simplification Using Quadric Error Metrics. SIGGRAPH, 1997, pp. 209–216.",
       "https://doi.org/10.1145/258734.258849")
source("[2] Open3D 0.19.0. TriangleMesh Python API. simplify_quadric_decimation.",
       "https://www.open3d.org/docs/0.19.0/python_api/open3d.geometry.TriangleMesh.html#open3d.geometry.TriangleMesh.simplify_quadric_decimation")
source("[3] Open3D 0.19.0. Ray Casting.",
       "https://www.open3d.org/docs/release/tutorial/geometry/ray_casting.html")
source("[4] Open3D 0.19.0. Distance Queries.",
       "https://www.open3d.org/docs/release/tutorial/geometry/distance_queries.html")

# Page 10
new_page("附录 正式实验整椅剪影")
text(
    "四行依次对应统一比例 QEM、遗传算法、随机搜索和整椅 QEM。三列为正面、右侧和前斜。"
    "各方案均使用相同的正交相机和 512×512 像素网格，表 5 给出对应的平均 IoU 及高分辨率复测结果。"
)
fig(STAGE_C / "figures/chair_silhouette_overlay.png", 6.64,
    "图 6　正式实验四种方法的整椅剪影叠加与差异像素",
    "四种方案对比原整椅剪影。灰色为重合，橙色为低模漏缺，蓝色为低模多出的轮廓区域。")

OUTPUT.parent.mkdir(parents=True, exist_ok=True)
doc.save(OUTPUT)
print(OUTPUT)
