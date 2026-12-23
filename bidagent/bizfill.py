# -*- coding: utf-8 -*-
"""商务投标文件自动填充。

设计边界：
- 只自动填充“可结构化获取”的内容：封皮、基本情况表、股东、财务状况、业绩表、
  资格响应表、评分支撑材料索引/占位框；
- 不编造人员关系、信用、业绩证据、证照扫描件；
- 所有需要人工补图/确认的地方，统一用【待补充】/【待确认】标出，并写入填充报告。
"""
from __future__ import annotations

import datetime as _dt
import io
import json
import os
import re
from pathlib import Path
from typing import Any, Optional

from docx import Document
from docx.enum.table import WD_TABLE_ALIGNMENT
from docx.enum.text import WD_ALIGN_PARAGRAPH, WD_COLOR_INDEX
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Cm, Pt, RGBColor

from .assetlib import store
from .asset_search import AssetFinder
from .requirements import _num

try:
    from PIL import Image
except Exception:  # pragma: no cover
    Image = None

PLACEHOLDER_COLOR = RGBColor(0xC0, 0x00, 0x00)


# ---------------------------------------------------------------------------
# Word 基础
# ---------------------------------------------------------------------------

def _set_cn(run, name: str = "宋体"):
    run.font.name = name
    run._element.rPr.rFonts.set(qn("w:eastAsia"), name)


def _setup(doc: Document):
    sec = doc.sections[0]
    sec.page_width, sec.page_height = Cm(21.0), Cm(29.7)
    sec.top_margin = sec.bottom_margin = Cm(2.0)
    sec.left_margin = sec.right_margin = Cm(2.0)
    style = doc.styles["Normal"]
    style.font.name = "宋体"
    style.font.size = Pt(10.5)
    style.element.rPr.rFonts.set(qn("w:eastAsia"), "宋体")
    # 打开时更新 TOC / PAGE 域
    try:
        settings = doc.settings.element
        update = OxmlElement("w:updateFields")
        update.set(qn("w:val"), "true")
        settings.append(update)
    except Exception:
        pass


def _add_field(paragraph, instr: str, placeholder: str = ""):
    run = paragraph.add_run()
    begin = OxmlElement("w:fldChar")
    begin.set(qn("w:fldCharType"), "begin")
    it = OxmlElement("w:instrText")
    it.set(qn("xml:space"), "preserve")
    it.text = instr
    sep = OxmlElement("w:fldChar")
    sep.set(qn("w:fldCharType"), "separate")
    t = OxmlElement("w:t")
    t.text = placeholder
    end = OxmlElement("w:fldChar")
    end.set(qn("w:fldCharType"), "end")
    run._r.append(begin)
    run._r.append(it)
    run._r.append(sep)
    run._r.append(t)
    run._r.append(end)
    return run


def _add_page_footer(doc: Document):
    p = doc.sections[0].footer.paragraphs[0]
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    r = p.add_run("第 ")
    r.font.size = Pt(9)
    _add_field(p, "PAGE", "1")
    r = p.add_run(" 页，共 ")
    r.font.size = Pt(9)
    _add_field(p, "NUMPAGES", "1")
    r = p.add_run(" 页")
    r.font.size = Pt(9)


def _para(doc, text: str = "", size: float = 10.5, bold: bool = False,
          align=None, color: Optional[RGBColor] = None, indent: float = 0,
          space_after: float = 4, highlight: bool = False, style: Optional[str] = None):
    p = doc.add_paragraph(style=style) if style else doc.add_paragraph()
    if align is not None:
        p.alignment = align
    p.paragraph_format.space_after = Pt(space_after)
    p.paragraph_format.line_spacing = 1.3
    if indent:
        p.paragraph_format.left_indent = Cm(indent)
    if text:
        r = p.add_run(text)
        r.font.size = Pt(size)
        r.bold = bold
        if color is not None:
            r.font.color.rgb = color
        if highlight:
            r.font.highlight_color = WD_COLOR_INDEX.YELLOW
        _set_cn(r)
    return p


def _heading(doc, text: str, level: int = 1):
    p = doc.add_heading("", level=level)
    r = p.add_run(text)
    r.font.size = Pt({1: 14, 2: 12, 3: 11}.get(level, 11))
    r.bold = True
    r.font.color.rgb = RGBColor(0x00, 0x00, 0x00)
    _set_cn(r, "黑体")
    p.paragraph_format.space_before = Pt(10 if level == 1 else 8)
    p.paragraph_format.space_after = Pt(4)
    return p


def _placeholder(doc, text: str):
    p = doc.add_paragraph()
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    p.paragraph_format.space_before = Pt(4)
    p.paragraph_format.space_after = Pt(8)
    r = p.add_run(f"【{text}】")
    r.bold = True
    r.font.size = Pt(10)
    r.font.color.rgb = PLACEHOLDER_COLOR
    r.font.highlight_color = WD_COLOR_INDEX.YELLOW
    _set_cn(r)
    return p


def _embed_image(doc, path: Path, max_width_cm: float = 14.0, max_height_cm: float = 19.0) -> bool:
    """压缩后嵌入图片；PDF/损坏文件/无 Pillow 返回 False，由调用方保留占位。"""
    if Image is None or path.suffix.lower() not in {".png", ".jpg", ".jpeg", ".bmp", ".gif", ".tif", ".tiff", ".webp"}:
        return False
    try:
        with Image.open(path) as im:
            try:
                if getattr(im, "is_animated", False):
                    im.seek(0)
            except Exception:
                pass
            if im.mode in ("RGBA", "LA") or (im.mode == "P" and "transparency" in im.info):
                bg = Image.new("RGB", im.size, (255, 255, 255))
                rgba = im.convert("RGBA")
                bg.paste(rgba, mask=rgba.split()[-1])
                im = bg
            else:
                im = im.convert("RGB")
            im.thumbnail((1800, 1800))
            buf = io.BytesIO()
            im.save(buf, format="JPEG", quality=82, optimize=True)
            w, h = im.size
    except Exception:
        return False
    if w <= 0 or h <= 0:
        return False
    if w / h >= max_width_cm / max_height_cm:
        width = max_width_cm
        height = width * h / w
    else:
        height = max_height_cm
        width = height * w / h
    buf.seek(0)
    try:
        doc.add_picture(buf, width=Cm(width), height=Cm(height))
        doc.paragraphs[-1].alignment = WD_ALIGN_PARAGRAPH.CENTER
        return True
    except Exception:
        return False


def _embed_found_images(doc, files: list[Path], used: set[Path], result: dict[str, Any],
                        section: str, max_images: int = 8) -> int:
    n = 0
    for p in files:
        if p in used or n >= max_images:
            continue
        if _embed_image(doc, p):
            used.add(p)
            n += 1
            result["inserted_images"].append({"section": section, "file": str(p)})
            _para(doc, f"图：{p.name}", size=8, align=WD_ALIGN_PARAGRAPH.CENTER,
                  color=RGBColor(0x6B, 0x72, 0x80), space_after=8)
    return n


def _support_keywords(display: str) -> list[str]:
    if "绿电" in display:
        return ["绿电", "绿证", "绿色电力"]
    if "创新成果" in display:
        return ["创新成果", "科技成果", "科技奖", "科学技术奖", "科技进步奖"]
    if "创新激励" in display:
        return ["创新激励", "研发激励", "创新制度", "科技奖励制度", "创新奖励"]
    if "研发团队" in display:
        return ["职称", "高级工程师", "高级技师", "研发团队", "技术人员"]
    if "科研经费" in display:
        return ["研发费用", "科研经费", "研发投入"]
    if "综合实力" in display:
        return ["资质", "许可证", "认证", "高新技术", "专精特新", "ISO", "专利", "软著", "著作权", "质量奖"]
    return []


def _cell_write(cell, text: Any, bold: bool = False, size: float = 9, align=None):
    cell.text = ""
    p = cell.paragraphs[0]
    if align is not None:
        p.alignment = align
    p.paragraph_format.space_after = Pt(1)
    r = p.add_run("" if text is None else str(text))
    r.font.size = Pt(size)
    r.bold = bold
    _set_cn(r)
    return p


def _shade(cell, color: str = "D9E2F3"):
    tcPr = cell._tc.get_or_add_tcPr()
    shd = OxmlElement("w:shd")
    shd.set(qn("w:val"), "clear")
    shd.set(qn("w:color"), "auto")
    shd.set(qn("w:fill"), color)
    tcPr.append(shd)


def _compress_empty_paragraphs(cell):
    """合并单元格会把各被合并格里的空段落一起带进来；清掉它们，否则行高会被撑高。"""
    paras = list(cell.paragraphs)
    nonempty = [p for p in paras if p.text.strip()]
    if nonempty:
        for p in paras:
            if not p.text.strip():
                p._element.getparent().remove(p._element)
    elif len(paras) > 1:
        for p in paras[1:]:
            p._element.getparent().remove(p._element)


def _compress_merged_cells(table):
    # 不按 id(_tc) 去重：lxml 代理对象 id 可能复用，且重复处理同一个合并单元格无害。
    for row in table.rows:
        for cell in row.cells:
            _compress_empty_paragraphs(cell)


def _fix_layout(table, widths: list[float]) -> None:
    tbl = table._tbl
    tblPr = tbl.tblPr
    for old in tblPr.findall(qn("w:tblLayout")):
        tblPr.remove(old)
    layout = OxmlElement("w:tblLayout")
    layout.set(qn("w:type"), "fixed")
    tblPr.append(layout)
    tblW = tblPr.find(qn("w:tblW"))
    if tblW is None:
        tblW = OxmlElement("w:tblW")
        tblPr.append(tblW)
    tblW.set(qn("w:type"), "dxa")
    tblW.set(qn("w:w"), str(int(sum(widths) / 2.54 * 1440)))
    grid = tbl.find(qn("w:tblGrid"))
    if grid is not None:
        for gc, w in zip(grid.findall(qn("w:gridCol")), widths):
            gc.set(qn("w:w"), str(int(w / 2.54 * 1440)))
    for row in table.rows:
        trPr = row._tr.get_or_add_trPr()
        trPr.append(OxmlElement("w:cantSplit"))
        for cell, w in zip(row.cells, widths):
            cell.width = Cm(w)


def _simple_table(doc, headers: list[str], rows: list[list[str]], widths: list[float],
                  font: float = 8.8, first_col_bold: bool = False):
    table = doc.add_table(rows=1 + len(rows), cols=len(headers))
    table.style = "Table Grid"
    table.alignment = WD_TABLE_ALIGNMENT.CENTER
    table.autofit = False
    for i, h in enumerate(headers):
        c = table.rows[0].cells[i]
        _cell_write(c, h, bold=True, size=font, align=WD_ALIGN_PARAGRAPH.CENTER)
        _shade(c, "D9E2F3")
    for ri, row in enumerate(rows, 1):
        for ci, v in enumerate(row):
            _cell_write(table.rows[ri].cells[ci], v, size=font,
                        bold=first_col_bold and ci == 0)
    _fix_layout(table, widths)
    return table


def _value(v: Any, required: bool = False) -> str:
    s = "" if v is None else str(v).strip()
    if s in ("", "待核", "待补充", "None"):
        return "【待补充】" if required else "—"
    return s


# ---------------------------------------------------------------------------
# 内容块
# ---------------------------------------------------------------------------

def _cover(doc, req: dict[str, Any], entity: dict[str, Any], date_str: str,
           doc_type: str = "商务文件"):
    project = req.get("project", {})
    pkg = req.get("package", {})
    for _ in range(3):
        _para(doc, "", space_after=2)
    _para(doc, project.get("name", ""), size=15, bold=True, align=WD_ALIGN_PARAGRAPH.CENTER,
          color=RGBColor(0x1F, 0x3B, 0x63))
    _para(doc, "", space_after=6)
    _para(doc, "响应文件", size=28, bold=True, align=WD_ALIGN_PARAGRAPH.CENTER)
    _para(doc, doc_type, size=22, bold=True, align=WD_ALIGN_PARAGRAPH.CENTER)
    _para(doc, "", space_after=10)
    info = [
        ("采购编号", project.get("procurement_no", "")),
        ("分标名称", pkg.get("lot_name", "")),
        ("分标编号", pkg.get("lot_no", "")),
        ("包号", str(pkg.get("package_no", ""))),
        ("包名称", pkg.get("project_name", "")),
    ]
    for k, v in info:
        _para(doc, f"{k}：{v}", size=12, align=WD_ALIGN_PARAGRAPH.CENTER, space_after=3)
    for _ in range(4):
        _para(doc, "", space_after=2)
    _para(doc, f"响应供应商：{entity.get('name', '【待补充】')}", size=12,
          align=WD_ALIGN_PARAGRAPH.CENTER, space_after=3)
    _para(doc, "法定代表人或其委托代理人：（签字或盖章）", size=12,
          align=WD_ALIGN_PARAGRAPH.CENTER, space_after=3)
    _para(doc, f"日期：{date_str}", size=12, align=WD_ALIGN_PARAGRAPH.CENTER)
    doc.add_page_break()


def _toc(doc):
    p = doc.add_paragraph()
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    r = p.add_run("目　录")
    r.bold = True
    r.font.size = Pt(18)
    _set_cn(r, "黑体")
    _para(doc, "", space_after=6)
    _add_field(doc.add_paragraph(), r'TOC \o "1-3" \h \z \u', "目录将在 Word 中更新")
    _para(doc, "（打开 Word 后，在目录处右键选择“更新域”即可生成页码。）",
          size=9, align=WD_ALIGN_PARAGRAPH.CENTER, color=RGBColor(0x7F, 0x7F, 0x7F))
    doc.add_page_break()


def _basic_info_table(doc, entity: dict[str, Any], leaders: list[dict[str, Any]]):
    rows: list[list[str]] = []
    rows.append(["单位名称", _value(entity.get("name"), True), "", "", "", ""])
    rows.append(["单位地址及邮编", _value(entity.get("address"), True), "", "", "", ""])
    rows.append(["主管部门", "—", "", "", "", ""])
    rows.append([
        "成立时间", _value(entity.get("established")), "批准部门",
        _value(entity.get("approval_authority")), "批准文号", _value(entity.get("approval_no")),
    ])
    rows.append([
        "统一社会信用代码", _value(entity.get("credit_code"), True), "企业资质等级",
        _value(entity.get("qualification_level")), "注册资金（万元）", _value(entity.get("reg_capital"), True),
    ])
    rows.append(["单位性质", _value(entity.get("entity_type")), "开户银行及账号",
                 _value(entity.get("bank_account")), "", ""])
    rows.append(["经营范围", _value(entity.get("business_scope"), True), "", "", "", ""])
    rows.append(["联系人", _value(entity.get("contact")), "电话", _value(entity.get("phone")), "", ""])
    rows.append(["E-mail", _value(entity.get("email"), True), "网址", _value(entity.get("website")), "", ""])
    rows.append(["职 / 工 / 概 / 况", "员工总数", _value(entity.get("employee_total")),
                 "其中：技术人员数", _value(entity.get("technical_count")), ""])
    rows.append(["", "高级工程师", _value(entity.get("senior_engineer")),
                 "工程师", _value(entity.get("engineer")), ""])
    rows.append(["", "助理工程师", _value(entity.get("assistant_engineer")),
                 "技术员", _value(entity.get("technician")), ""])
    rows.append(["", "单位行政和技术负责人", "", "", "", ""])
    rows.append(["", "姓名", "职务及职称", "年龄", "专业", ""])
    if leaders:
        for ld in leaders:
            rows.append(["", _value(ld.get("name")), _value(ld.get("title")),
                         _value(ld.get("age")), _value(ld.get("major")), ""])
    else:
        rows.append(["", "【待补充】", "【待补充】", "【待补充】", "【待补充】", ""])
    rows.append(["单位概况", _value(entity.get("profile"), True), "", "", "", ""])

    table = doc.add_table(rows=len(rows), cols=6)
    table.style = "Table Grid"
    table.alignment = WD_TABLE_ALIGNMENT.CENTER
    table.autofit = False
    for ri, row in enumerate(rows):
        for ci, val in enumerate(row):
            _cell_write(table.rows[ri].cells[ci], val, size=9,
                        bold=(ci in (0, 2, 4) and val in (
                            "单位名称", "单位地址及邮编", "主管部门", "成立时间", "批准部门", "批准文号",
                            "统一社会信用代码", "企业资质等级", "注册资金（万元）", "单位性质",
                            "开户银行及账号", "经营范围", "联系人", "电话", "E-mail", "网址",
                            "员工总数", "其中：技术人员数", "高级工程师", "工程师", "助理工程师",
                            "技术员", "姓名", "职务及职称", "年龄", "专业", "单位概况",
                        )))

    # 行合并
    def merge_row(ri: int, c1: int, c2: int):
        table.rows[ri].cells[c1].merge(table.rows[ri].cells[c2])

    for ri in range(len(rows)):
        label = rows[ri][0]
        if label in ("单位名称", "单位地址及邮编", "主管部门", "经营范围"):
            merge_row(ri, 1, 5)
        elif label == "单位性质":
            merge_row(ri, 3, 5)
        elif label in ("联系人", "E-mail"):
            merge_row(ri, 3, 5)
        elif rows[ri][1] == "单位行政和技术负责人":
            merge_row(ri, 1, 5)
        elif label == "单位概况":
            merge_row(ri, 1, 5)

    # 职工概况首列纵向合并
    emp_start = next((i for i, r in enumerate(rows) if r[0].startswith("职 / 工")), None)
    leader_header = next((i for i, r in enumerate(rows) if r[1] == "姓名"), None)
    profile_row = next((i for i, r in enumerate(rows) if r[0] == "单位概况"), None)
    if emp_start is not None and profile_row is not None:
        table.rows[emp_start].cells[0].merge(table.rows[profile_row - 1].cells[0])

    _compress_merged_cells(table)
    _fix_layout(table, [2.7, 3.7, 2.7, 3.6, 2.4, 1.9])


def _shareholders_table(doc, shareholders: list[dict[str, Any]]):
    _para(doc, "响应供应商基本情况表2（股东/出资人）", bold=True, size=11)
    if shareholders:
        rows = [[_value(s.get("name")), _value(s.get("amount")), _value(s.get("ratio"))] for s in shareholders]
    else:
        rows = [["【待补充】", "【待补充】", "【待补充】"]]
    _simple_table(doc, ["股东名称", "出资金额（万元）", "出资比例"], rows, [7.5, 4.5, 4.5], font=9)


def _performance_table(doc, projects: list[dict[str, Any]]):
    headers = [
        "项目法人\n（服务对象单位名称）", "项目名称", "项目规模\n（万元）", "服务范围",
        "服务期间", "项目目前进度", "服务人员人数\n（高峰/平均）", "建设单位联系人及电话",
    ]
    rows = []
    for p in projects:
        period = ""
        if p.get("start_date") or p.get("end_date"):
            period = f"{p.get('start_date', '')} - {p.get('end_date', '')}".strip(" -")
        contact = " ".join(x for x in (p.get("contact", ""), p.get("phone", "")) if x)
        rows.append([
            _value(p.get("client")), _value(p.get("name")), _value(p.get("amount")),
            _value(p.get("scope")), _value(period), _value(p.get("progress")),
            _value(p.get("staffing")), _value(contact),
        ])
    if not rows:
        rows = [["【待补充】"] * len(headers)]
    _simple_table(
        doc, headers, rows,
        [2.0, 3.5, 1.5, 2.0, 1.8, 1.4, 1.6, 1.8], font=7.8,
    )


FINANCE_ROWS = [
    ("注册资本金", "reg_capital", "注册资本金"),
    ("负债总额", "total_liabilities", "负债总额"),
    ("资产总额", "total_assets", "资产总额"),
    ("资产负债率＝负债总额÷资产总额×100％", "debt_ratio", "资产负债率"),
    ("流动资产", "current_assets", "流动资产"),
    ("流动负债", "current_liabilities", "流动负债"),
    ("流动比率＝流动资产/流动负债", "current_ratio", "流动比率"),
    ("速动比率=（流动资产-存货）÷流动负债", "quick_ratio", "速动比率"),
    ("营业利润", "operating_profit", "营业利润"),
    ("营业收入净额", "revenue", "营业收入净额"),
    ("营业利润率＝营业利润÷营业收入净额×100％", "operating_margin", "营业利润率"),
    ("净利润", "net_profit", "净利润"),
    ("平均所有者权益=（年初所有者权益合计＋年末所有者权益合计）÷2", "avg_equity", "平均所有者权益"),
    ("净资产收益率＝净利润÷平均所有者权益×100％", "roe", "净资产收益率"),
]


def _fmt_avg(values: list[str]) -> str:
    nums = [_num(v) for v in values]
    nums = [x for x in nums if x is not None]
    if not nums:
        return ""
    a = sum(nums) / len(nums)
    if all("%" in str(v) for v in values):
        return f"{a:.2f}%"
    if abs(a - round(a)) < 1e-9:
        return str(int(round(a)))
    return f"{a:.2f}".rstrip("0").rstrip(".")


def _finance_table(doc, finance: list[dict[str, Any]]) -> bool:
    if not finance:
        _placeholder(doc, "待补充：财务状况表（资产库暂无财务数据）")
        return False
    years = [str(x.get("year", "")) for x in finance]
    headers = ["年份 / 财务指标"] + years + ["平均"]
    rows = []
    for label, field, _ in FINANCE_ROWS:
        vals = [str(x.get(field, "") or "") for x in finance]
        rows.append([label] + vals + [_fmt_avg(vals)])
    _simple_table(doc, headers, rows, [6.4, 2.4, 2.4, 2.4, 2.4] if len(years) == 3 else
                  [6.0] + [2.7] * len(years) + [2.7], font=8.2)
    return True


def _finance_warnings(finance: list[dict[str, Any]]) -> list[str]:
    out = []
    for x in finance:
        year = x.get("year", "?")
        rev = _num(x.get("revenue", ""))
        net = _num(x.get("net_profit", ""))
        if rev is not None and rev < 0:
            out.append(f"{year}年营业收入净额为 {rev:g} 万元（负值）")
        if rev is not None and net is not None and rev == net:
            out.append(f"{year}年净利润与营业收入净额相同")
    return out


def _qual_response(text: str) -> str:
    t = text or ""
    if "境内依法注册" in t:
        return "满足：已提供企业法人营业执照（见4.4）。"
    if "同一人" in t or ("控股" in t and "管理关系" in t):
        return "不存在上述情形。"
    if "有效许可证" in t or "强制认证" in t:
        return "满足：相关许可证/强制认证证书见本文件支撑材料及附件。"
    if "财务状况和商业信用" in t:
        return "见本文件4.7财务状况及4.8相关支撑材料。"
    if "不良行为" in t and "处理" in t:
        return "【待确认】不存在处于处理有效期内的不良行为，未触发安全及质量重大问题熔断机制。"
    if "失信被执行人" in t or "严重失信主体" in t:
        return "【待确认】未被列为失信被执行人、未被列入严重失信主体名单；查询报告见4.6.2。"
    if "严重违法失信" in t or "经营异常" in t:
        return "【待确认】未被列入严重违法失信名单或经营异常名录；查询报告见4.6.2。"
    if "合并、分立、破产" in t:
        return "如发生合并、分立、破产等重大变化，将及时书面告知采购人。"
    if t.strip("。 ") == "其他":
        return "无。"
    return "【待补充响应说明】"


def _credit_requirement(req: dict[str, Any]) -> dict[str, Any]:
    for ev in req.get("evidence_requirements", []):
        if ev.get("id") == "EV-CREDIT":
            return ev
    return {}


def _license_names(licenses: list[dict[str, Any]]) -> list[str]:
    return [str(x.get("license_name", "")) for x in licenses if x.get("license_name")]


# ---------------------------------------------------------------------------
# 主流程
# ---------------------------------------------------------------------------

def fill_business(req: dict[str, Any], db_path: str, out_dir: str,
                  date_str: Optional[str] = None,
                  asset_root: Optional[str] = None,
                  vision_config: Any = None) -> dict[str, Any]:
    os.makedirs(out_dir, exist_ok=True)
    date_str = date_str or _dt.date.today().strftime("%Y年%m月%d日")
    entity = store.fetch_entity(db_path)
    leaders = store.fetch_leaders(db_path)
    shareholders = store.fetch_shareholders(db_path)
    finance = store.fetch_finance(db_path)
    projects = store.fetch_projects_with_evidence(db_path)
    licenses = store.fetch_licenses(db_path)

    finder = AssetFinder(asset_root or None, vision_config=vision_config)
    used_images: set[Path] = set()
    project = req.get("project", {})
    pkg = req.get("package", {})
    result: dict[str, Any] = {
        "generated_at": _dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "requirements_project": project.get("name", ""),
        "procurement_no": project.get("procurement_no", ""),
        "package": f"{pkg.get('lot_no','')}/{pkg.get('package_no','')}",
        "project_name": pkg.get("project_name", ""),
        "assets_db": os.path.abspath(db_path),
        "asset_root": str(finder.root) if finder.root else "",
        "filled": {
            "entity": bool(entity),
            "leaders": len(leaders),
            "shareholders": len(shareholders),
            "finance_years": len(finance),
            "projects": len(projects),
            "licenses": len(licenses),
        },
        "confirmations": [],
        "placeholders": [],
        "warnings": [],
        "inserted_images": [],
        "skipped_sections": [],
        "output_docx": "",
    }
    if asset_root and not finder.available:
        result["warnings"].append(f"资产目录不存在，无法自动插入图片：{asset_root}")

    doc = Document()
    _setup(doc)
    doc.core_properties.title = "商务投标文件（自动填充初稿）"
    doc.core_properties.author = "bid-agent"
    _add_page_footer(doc)
    _cover(doc, req, entity, date_str)
    _toc(doc)

    # 1 授权委托书（本项目无需提供，保留编号）
    _heading(doc, "1 法定代表人（单位负责人）授权委托书", 1)
    if project.get("authorization_required") is False:
        _para(doc, "本项目采购文件明确规定无需提供法定代表人授权委托书，本节不附。")
        result["skipped_sections"].append("1 法定代表人授权委托书（本项目无需提供）")
    else:
        _para(doc, "【待补充】按采购文件格式提供法定代表人授权委托书，并完成签字/盖章。")
        result["placeholders"].append("1 法定代表人授权委托书")

    # 2 商务偏差表
    _heading(doc, "2 商务偏差表", 1)
    _para(doc, "项目名称：" + pkg.get("project_name", "") + "　采购编号：" + project.get("procurement_no", ""))
    _simple_table(doc, ["序号", "采购文件条目号", "采购文件条款", "响应文件条款", "偏差说明"],
                  [["1", "—", "—", "—", "无偏差"]], [1.0, 3.0, 4.2, 4.2, 4.0], font=8.8)
    _para(doc, "响应供应商声明：针对本采购标的，除本表已列明偏差外，我们接受采购文件规定的其余全部商务条件，"
               "并承诺按照采购文件规定的商务条件提供对应产品和服务。", size=9.5)
    result["confirmations"].append("商务偏差表默认填写“无偏差”，请确认是否存在商务偏离。")

    # 3 投标保证保险
    _heading(doc, "3 响应保证保险（如有）", 1)
    if not project.get("bid_bond_required"):
        _para(doc, "本项目免收响应保证金，采购文件中保证金的相关要求均不适用，无需提交响应保证保险。")
    else:
        _placeholder(doc, "待补充：按采购文件提交响应保证金/响应保证保险，并附凭证")
        result["placeholders"].append("3 响应保证保险/保证金凭证")

    # 4 补充文件
    _heading(doc, "4 补充文件", 1)

    _heading(doc, "4.1 应答保证金", 2)
    if not project.get("bid_bond_required"):
        _para(doc, "本项目免收响应保证金，无需提交。")
    else:
        _placeholder(doc, "待补充：应答保证金汇款凭证/保函/保单及基本账户证明")
        result["placeholders"].append("4.1 应答保证金材料")

    _heading(doc, "4.2 响应供应商与国家电网公司系统人员关系说明", 2)
    _para(doc, "【待确认】截至首次响应截止日，本企业法定代表人（或单位负责人）、出资人、高管中，"
               "不存在国家电网公司系统在职、离职、退休人员及上述人员亲属（配偶、子女及其配偶）担任职务、"
               "投资入股，或者从事、代理与原任职企业经营业务相关的经营活动。", size=9.8)
    _para(doc, "如存在上述情形，请按采购文件格式填写《本企业员工与国家电网公司系统人员关系说明表》并随附。", size=9.5)
    result["confirmations"].append("4.2 人员关系说明：请核实是否存在相关情形，再保留/改写标准声明。")

    _heading(doc, "4.3 响应供应商基本情况表", 2)
    _basic_info_table(doc, entity, leaders)
    _shareholders_table(doc, shareholders)
    if not entity:
        result["warnings"].append("资产库缺少主体信息，基本情况表为待补充状态。")

    _heading(doc, "4.4 企业法人营业执照", 2)
    _para(doc, "企业法人营业执照（副本）扫描件：")
    lic_files = finder.find_images(["营业执照"], exclude=used_images, limit=3)
    if _embed_found_images(doc, lic_files, used_images, result, "4.4 企业法人营业执照", max_images=3) == 0:
        _placeholder(doc, "待插入：企业法人营业执照（副本）扫描件")
        result["placeholders"].append("4.4 企业法人营业执照扫描件")

    _heading(doc, "4.5 有效的税务登记证明", 2)
    tax_files = finder.find_images(["税务登记", "税务"], exclude=used_images, limit=2)
    if tax_files and _embed_found_images(doc, tax_files, used_images, result, "4.5 税务登记证明", max_images=2):
        _para(doc, "有效的税务登记证明（或三证合一证明）：")
    else:
        _para(doc, "已提供“三证合一/多证合一”营业执照副本（见4.4），税务登记信息已合并，无需单独提供税务登记证。")

    _heading(doc, "4.6 符合采购文件响应供应商资格要求的证明文件", 2)
    _heading(doc, "4.6.1 符合采购公告响应供应商资格要求的证明文件", 3)
    general = req.get("qualifications", {}).get("general", [])
    rows = [[str(i + 1), q.get("text", ""), _qual_response(q.get("text", ""))]
            for i, q in enumerate(general)]
    if rows:
        _simple_table(doc, ["序号", "采购文件资格要求", "响应情况"], rows, [1.0, 8.4, 6.8], font=8.3)
    else:
        _placeholder(doc, "待补充：通用资格要求响应")
        result["placeholders"].append("4.6.1 通用资格要求响应")
    if not req.get("qualifications", {}).get("special", {}).get("available"):
        _placeholder(doc, "待补充：专用资格要求详见采购公告附件，取得附件后逐条响应并附证明")
        result["placeholders"].append("4.6.1 专用资格要求响应与证明")
        result["warnings"].append("专用资格要求（招标需求一览表）未提供，无法自动生成对应响应。")

    _para(doc, "同类服务业绩", bold=True, size=11)
    _para(doc, "近年完成的类似项目情况如下（合同、发票、发票真伪验证另附）：", size=9.5)
    if projects:
        _performance_table(doc, projects)
    else:
        _placeholder(doc, "待补充：同类服务业绩表")
        result["placeholders"].append("4.6.1 同类服务业绩表")
        result["warnings"].append("资产库缺少业绩数据，无法自动填制业绩表。")

    _heading(doc, "4.6.2 查询报告及截图", 3)
    ev = _credit_requirement(req)
    days = ev.get("query_days_before_deadline")
    fields = ev.get("fields") or []
    _para(doc, "需提供国家企业信用信息公示系统查询报告、信用中国查询截图。", size=9.8)
    if days:
        _para(doc, f"查询日期应在首次响应截止日前 {days} 天内，查询结果应为网站自动生成的 PDF 文件。", size=9.5)
    if fields:
        _para(doc, "国家企业信用信息公示报告应包含：" + "、".join(fields) + "。", size=9.5)
    # 先找“信用中国”，再找国家企业信用信息公示报告，避免互相抢文件
    cn_files = finder.find_images(["信用中国"], exclude=used_images, limit=2)
    report_files = finder.find_images(["企业信用", "信用信息公示", "信用报告", "查询报告", "信用信息"],
                                      exclude=used_images, limit=3)
    n_cn = _embed_found_images(doc, cn_files, used_images, result, "4.6.2 信用中国查询截图", max_images=2)
    n_report = _embed_found_images(doc, report_files, used_images, result, "4.6.2 国家企业信用信息公示报告", max_images=3)
    if n_report == 0:
        _placeholder(doc, "待插入：国家企业信用信息公示报告")
        result["placeholders"].append("4.6.2 国家企业信用信息公示报告")
    if n_cn == 0:
        _placeholder(doc, "待插入：信用中国查询截图")
        result["placeholders"].append("4.6.2 信用中国查询截图")

    _heading(doc, "4.7 财务状况", 2)
    fw = _finance_warnings(finance)
    if fw:
        _para(doc, "【财务数据校验】资产库财务数据存在以下异常：" + "；".join(fw)
                   + "。本表按资产库原值填入，请先按审计报告更正后再提交。",
              size=9.5, color=PLACEHOLDER_COLOR, bold=True)
        result["warnings"].extend(fw)
    if _finance_table(doc, finance):
        _para(doc, "财务数据来源：资产库“财务数据”表；具体以经审计的财务会计报表为准。", size=9)
        for x in finance:
            year = str(x.get("year", ""))
            _para(doc, f"{year}年度审计报告：", bold=True, size=10)
            audit_files = finder.find_images(["审计报告", "审计"], year=year, exclude=used_images, limit=2)
            if _embed_found_images(doc, audit_files, used_images, result, f"4.7 {year}年度审计报告", max_images=2) == 0:
                _placeholder(doc, f"待插入：{year}年度审计报告（资产负债表、利润表、现金流量表）")
                result["placeholders"].append(f"4.7 {year}年度审计报告")
    else:
        result["warnings"].append("资产库缺少财务数据。")

    _heading(doc, "4.8 采购文件“响应供应商须知前附表附件（2）商务评分标准”涉及的支撑材料", 2)
    _para(doc, "以下按采购文件商务评分要素组织支撑材料；标有【待补充】的，请从资产库附件或原件补入。", size=9.5)
    scoring_items = req.get("scoring", {}).get("business", [])
    idx = 0
    for item in scoring_items:
        cat = item.get("category", "")
        display = item.get("display") or item.get("item", "")
        if "诚信评价" in cat:
            continue
        if any(k in display for k in ("投标响应", "报价质量")):
            continue
        idx += 1
        _heading(doc, f"4.8.{idx} {display}", 3)
        hint = item.get("evidence_hint") or "按本项评分标准提供支撑材料"
        _para(doc, "需提供：" + hint, size=9.5)
        if "综合实力" in display and licenses:
            ps = []
            for l in licenses:
                ps.append(f"{l.get('license_name', '')}（{l.get('status', '待核')}）")
            _para(doc, "资产库已收录证照：" + "；".join(ps), size=9)
        if "研发团队规模" in display:
            _para(doc, "资产库人员统计：员工总数 {} 人，技术人员 {} 人；高级工程师 {} 人、工程师 {} 人、"
                       "助理工程师 {} 人、技术员 {} 人。".format(
                           _value(entity.get("employee_total")), _value(entity.get("technical_count")),
                           _value(entity.get("senior_engineer")), _value(entity.get("engineer")),
                           _value(entity.get("assistant_engineer")), _value(entity.get("technician")),
                       ), size=9)
            result["warnings"].append("研发团队规模项：资产库缺少高级技师等完整人员清单，无法自动证明评分门槛。")
        if "科研经费" in display:
            result["warnings"].append("科研经费占比项：资产库财务数据未包含研发费用，需补充分项证明。")
        kws = _support_keywords(display)
        sup_files = finder.find_images(kws, exclude=used_images, limit=12 if "综合实力" in display else 8) if kws else []
        n_sup = _embed_found_images(doc, sup_files, used_images, result,
                                    f"4.8.{idx} {display}", max_images=12 if "综合实力" in display else 8)
        if n_sup == 0:
            _placeholder(doc, f"待插入：{display}对应的支撑材料")
            result["placeholders"].append(f"4.8.{idx} {display}支撑材料")

    _heading(doc, "4.9 企业名称变更（如有）", 2)
    _para(doc, "【待确认】本项目是否存在企业名称变更；如存在，请提供名称变更证明。")
    result["confirmations"].append("4.9 企业名称变更：请确认是否存在；存在时补名称变更证明。")

    _heading(doc, "4.10 联合体协议书（如有）", 2)
    if project.get("joint_venture_allowed") is False:
        _para(doc, "本项目不接受联合体响应，无需提供联合体协议书。")
    else:
        _placeholder(doc, "待补充：联合体协议书（如以联合体形式响应）")
        result["placeholders"].append("4.10 联合体协议书")

    _heading(doc, "4.11 供应商关于配合开展资质能力信息核实的承诺函", 2)
    _para(doc, "供应商关于配合开展资质能力信息核实的承诺函", bold=True, align=WD_ALIGN_PARAGRAPH.CENTER)
    _para(doc, "国家电网有限公司/国网物资有限公司：")
    _para(doc, f"我方{entity.get('name', '【待补充】')}现郑重承诺如下：")
    _para(doc, "我方及外购外协供应商将充分配合国家电网有限公司开展供应商资质能力核实工作，如我方或外购外协供应商"
               "未配合，或应答信息不真实准确，或经核实不具备生产应答产品所需的生产能力，我方同意被取消成交资格。"
               "同时如我方或外购外协供应商存在虚假应答信息，我方同意接受被纳入供应商不良行为处理的后果。", size=10)
    _para(doc, "响应供应商：（盖章）", align=WD_ALIGN_PARAGRAPH.RIGHT)
    _para(doc, f"时间：{date_str}", align=WD_ALIGN_PARAGRAPH.RIGHT)

    _heading(doc, "4.12 其他", 2)
    _para(doc, "【如有其他补充材料，请在此列明；没有则填“无”。】")

    # 资产库数据告警
    evid_missing = [p for p in projects if store.evidence_missing(p)]
    if evid_missing:
        result["warnings"].append(f"资产库中有 {len(evid_missing)} 项业绩证据三件套/要素未齐（待核或缺失）。")
    pending_lic = [l.get("license_name") for l in licenses if str(l.get("status", "")) != "有效"]
    if pending_lic:
        result["warnings"].append(f"资产库有 {len(pending_lic)} 条证照状态不是“有效”（含待核）。")
    if str(entity.get("email", "")) == "待核":
        result["warnings"].append("主体信息邮箱仍为待核，请在基本情况表改用有效邮箱。")
    if str(entity.get("name", "")) == "":
        result["warnings"].append("资产库缺少供应商名称。")

    result["image_analysis"] = finder.stats()
    docx_name = "商务文件（自动生成）.docx"
    docx_path = os.path.join(out_dir, docx_name)
    doc.save(docx_path)
    result["output_docx"] = os.path.abspath(docx_path)

    report_path = os.path.join(out_dir, "商务文件-填充报告.md")
    with open(report_path, "w", encoding="utf-8", newline="\n") as f:
        f.write(_render_report(result))
    result["report_md"] = os.path.abspath(report_path)

    json_path = os.path.join(out_dir, "商务文件-填充结果.json")
    with open(json_path, "w", encoding="utf-8", newline="\n") as f:
        json.dump(result, f, ensure_ascii=False, indent=2)
    result["result_json"] = os.path.abspath(json_path)
    return result


def _render_report(r: dict[str, Any]) -> str:
    lines = ["# 商务文件自动填充报告", ""]
    lines.append(f"- 项目：{r.get('requirements_project','')}")
    lines.append(f"- 分标/包：{r.get('package','')}")
    lines.append(f"- 包名称：{r.get('project_name','')}")
    lines.append(f"- 生成时间：{r.get('generated_at','')}")
    lines.append(f"- 输出文件：{r.get('output_docx','')}")
    lines.append(f"- 资产目录：{r.get('asset_root','') or '未指定'}")
    lines.append("")
    lines.append("## 自动填充内容")
    f = r.get("filled", {})
    lines.append(f"- 主体信息：{'已填充' if f.get('entity') else '缺失'}")
    lines.append(f"- 单位负责人：{f.get('leaders', 0)} 人")
    lines.append(f"- 股东：{f.get('shareholders', 0)} 条")
    lines.append(f"- 财务年度：{f.get('finance_years', 0)} 个")
    lines.append(f"- 业绩：{f.get('projects', 0)} 项")
    lines.append(f"- 证照：{f.get('licenses', 0)} 条")
    lines.append("")
    ia = r.get("image_analysis") or {}
    if ia:
        lines.append(f"- 图片识别统计：共 {ia.get('images', 0)} 张，OCR {ia.get('ocr_used', 0)} 张，大模型视觉 {ia.get('vision_used', 0)} 张，仅文件名 {ia.get('filename_only', 0)} 张")
        lines.append("")
    lines.append("## 自动插入的图片/扫描件")
    if r.get("inserted_images"):
        for i, x in enumerate(r["inserted_images"], 1):
            lines.append(f"{i}. {x.get('section','')}：{os.path.basename(x.get('file',''))}")
    else:
        lines.append("未指定资产目录，或目录中未找到匹配图片。")
    lines.append("")
    lines.append("## 【待补充】材料/表格（需人工插入或补录）")
    if r.get("placeholders"):
        for i, x in enumerate(r["placeholders"], 1):
            lines.append(f"{i}. {x}")
    else:
        lines.append("无。")
    lines.append("")
    lines.append("## 【待确认】事项（需人工核实后再提交）")
    if r.get("confirmations"):
        for i, x in enumerate(r["confirmations"], 1):
            lines.append(f"{i}. {x}")
    else:
        lines.append("无。")
    lines.append("")
    lines.append("## 数据与资产库告警")
    if r.get("warnings"):
        for i, x in enumerate(r["warnings"], 1):
            lines.append(f"{i}. {x}")
    else:
        lines.append("无。")
    lines.append("")
    lines.append("## 已跳过/无需生成的章节")
    if r.get("skipped_sections"):
        for x in r["skipped_sections"]:
            lines.append(f"- {x}")
    else:
        lines.append("无。")
    lines.append("")
    lines.append("## 提交前检查")
    lines.append("- 删除/替换所有【待补充】【待确认】标记；")
    lines.append("- 核对资产库中的财务、业绩、证照、人员与原件一致；")
    lines.append("- 按采购文件完成电子签章、封面盖章；")
    lines.append("- 打开 Word 后更新目录域，核对目录页码；")
    lines.append("- 商务偏差表如实际存在偏离，请补表；")
    lines.append("- 价格文件另行编制，并与本商务文件的口径保持一致。")
    lines.append("")
    return "\n".join(lines)
