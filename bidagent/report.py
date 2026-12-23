# -*- coding: utf-8 -*-
"""把响应清单和检查结果渲染为 Markdown / Word。"""
from __future__ import annotations

import datetime as _dt
import os
from typing import Any

from docx import Document
from docx.enum.section import WD_ORIENT
from docx.enum.table import WD_TABLE_ALIGNMENT
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Cm, Pt, RGBColor


# ---------------------------------------------------------------------------
# Markdown
# ---------------------------------------------------------------------------

def _md_table(headers: list[str], rows: list[list[Any]]) -> str:
    out = ["| " + " | ".join(headers) + " |", "|" + "|".join(["---"] * len(headers)) + "|"]
    for r in rows:
        cells = []
        for c in r:
            s = "" if c is None else str(c)
            s = s.replace("\n", " ").replace("|", "／")
            cells.append(s)
        out.append("| " + " | ".join(cells) + " |")
    return "\n".join(out)


def _clip(s: str, n: int) -> str:
    s = (s or "").replace("\n", "；")
    return s if len(s) <= n else s[:n] + "……"


def _fmt_points(v) -> str:
    if v is None:
        return ""
    try:
        f = float(v)
    except (TypeError, ValueError):
        return str(v)
    return str(int(f)) if f.is_integer() else f"{f:g}"


def _fmt_score(x: dict[str, Any]) -> str:
    mn, mx = x.get("min_points"), x.get("max_points")
    if mn is not None and mx is not None and mn < 0:
        return f"{_fmt_points(mn)}~{_fmt_points(mx)}"
    return _fmt_points(mx)


def requirements_to_md(req: dict[str, Any], rules: dict[str, Any]) -> str:
    p = req["project"]
    pkg = req["package"]
    lines: list[str] = []
    lines.append(f"# 响应清单：{p.get('name','')}")
    lines.append("")
    lines.append(f"- 采购编号：{p.get('procurement_no','')}")
    lines.append(f"- 分标/包：{pkg.get('lot_no','')} / 包 {pkg.get('package_no','')}")
    lines.append(f"- 项目名称：{pkg.get('project_name','')}")
    lines.append(f"- 采购人：{p.get('purchaser','')}；代理机构：{p.get('agency','')}")
    lines.append(f"- 首次响应截止：{p.get('deadline','')}")
    lines.append(f"- 生成时间：{req.get('generated_at','')}")
    lines.append("")
    lines.append("> 本清单从采购文件自动抽取，用于内部编制/复核；带“待补充”的输入缺口未覆盖，不能视为已核验。")
    lines.append("")

    lines.append("## 一、关键约束")
    weights = pkg.get("weights") or {}
    rows = [
        ["评分权重（技:商:价）", f"{weights.get('technical','')}:{weights.get('business','')}:{weights.get('price','')}"],
        ["商务评标模板", pkg.get("business_template", "")],
        ["技术评标模板", pkg.get("technical_template", "")],
        ["价格评标模板", pkg.get("price_template", "")],
        ["报价方式", pkg.get("quote_method", "")],
        ["结算方式", pkg.get("settlement", "")],
        ["合同模板", pkg.get("contract_template", "")],
        ["是否框架", pkg.get("is_framework", "")],
        ["响应有效期", f"{p.get('response_valid_days','')} 日"],
        ["响应保证金", "免收" if not p.get("bid_bond_required") else "需要（详见采购文件）"],
        ["联合体", "接受" if p.get("joint_venture_allowed") else "不接受"],
        ["授权委托书", "需要" if p.get("authorization_required") else "本项目无需提供"],
        ["近年财务状况年份", p.get("finance_years", "")],
        ["平台单包容量上限（商务/价格/技术）", "{business}/{price}/{technical} MB".format(**(p.get("size_limits_mb") or {}) ) if p.get("size_limits_mb") else ""],
        ["排序/限授规则", pkg.get("ordering_rule") or pkg.get("ordering_rule_note", "")],
    ]
    lines.append(_md_table(["项目", "内容"], rows))
    lines.append("")

    gaps = req.get("input_gaps", [])
    lines.append("## 二、待补充输入（影响核验范围）")
    if gaps:
        for i, g in enumerate(gaps, 1):
            lines.append(f"{i}. **{g['item']}**：{g['reason']} 影响：{g['impact']}")
    else:
        lines.append("无。")
    lines.append("")
    ts = req.get("technical_spec")
    if ts:
        lines.append("### 技术规范书（已接入）")
        lines.append(f"- 文件：{ts.get('source','')}")
        lines.append(f"- 标题：{ts.get('title','')}")
        hs = [f"{s.get('number','')} {s.get('title','')}".strip()
              for s in ts.get("sections", []) if int(s.get("level", 1) or 1) <= 2]
        if hs:
            lines.append("- 一级/二级章节：" + "；".join(hs[:30]))
        lines.append("- 已用于技术文件 2.3～2.6 段落自动生成；请结合项目实际复核。")
        lines.append("")

    lines.append("## 三、通用资格要求")
    for q in req["qualifications"]["general"]:
        lines.append(f"- [ ] {q['no']}. {q['text']}")
    lines.append("")
    lines.append("## 四、专用资格要求")
    sp = req["qualifications"]["special"]
    if sp.get("available"):
        lines.append(sp.get("text") or "见下表。")
        if sp.get("rows"):
            lines.append("")
            headers = list(sp["rows"][0].keys())
            lines.append(_md_table(headers, [[r.get(h, "") for h in headers] for r in sp["rows"]]))
    else:
        lines.append(f"> {sp.get('note') or '未找到专用资格要求'}；原文：{sp.get('text','')}")
    lines.append("")

    lines.append("## 五、评分点与达标证据")
    lines.append("")
    lines.append("### 商务评分")
    rows = []
    for i, x in enumerate(req["scoring"]["business"], 1):
        rows.append([
            i, x.get("display") or x["item"], _fmt_score(x),
            _clip(x.get("criteria", ""), 180),
            x.get("evidence_hint", ""),
        ])
    lines.append(_md_table(["序号", "评审要素", "最高分/扣分区间", "评分要点（摘）", "建议准备/核对"], rows))
    lines.append("")
    lines.append("### 技术评分")
    rows = []
    for i, x in enumerate(req["scoring"]["technical"], 1):
        rows.append([
            i, x.get("display") or x["item"], _fmt_score(x),
            _clip(x.get("criteria", ""), 180),
            x.get("evidence_hint", ""),
        ])
    lines.append(_md_table(["序号", "评审要素", "最高分/扣分区间", "评分要点（摘）", "建议准备/核对"], rows))
    lines.append("")

    lines.append("## 六、否决条款清单")
    rows = [[v["no"], v["category"], v["text"]] for v in req.get("veto_clauses", [])]
    lines.append(_md_table(["目号", "类别", "否决事项"], rows))
    lines.append("")

    lines.append("## 七、响应文件编制/提交清单")
    rows = []
    for x in req.get("format_checklist", []):
        rows.append([
            x["group"], x["no"], x["item"], x["platform"], x["netdisk"],
            x["format_required"], x["port"],
        ])
    lines.append(_md_table(["文件组", "序号", "内容", "电商平台", "网盘", "格式要求", "投标工具端口"], rows))
    lines.append("")

    lines.append("## 八、证据/格式硬要求")
    for ev in req.get("evidence_requirements", []):
        lines.append(f"### {ev['topic']}")
        if ev.get("requirement"):
            lines.append(f"- 要求：{ev['requirement']}")
        if ev.get("fields"):
            lines.append("- 必含栏目：" + "、".join(ev["fields"]))
        if ev.get("query_days_before_deadline"):
            lines.append(f"- 查询日期：首次响应截止日前 {ev['query_days_before_deadline']} 天内")
        lines.append("")
    lines.append("## 九、证据链检查要点（人工）")
    lines.append("- 业绩：合同 + 发票 + 发票真伪验证；能体现项目规模与专用资格要素。")
    lines.append("- 人员：简历、汇总表、职称/资格证书、学历；需要时附社保或劳动关系证明。")
    lines.append("- 财务：审计报告三表齐全，与财务状况表逐格一致。")
    lines.append("- 信用：国家企业信用信息公示系统报告、信用中国查询截图，注意查询日期和必含栏目。")
    lines.append("- 签章：按第五章和须知 3.5.3 完成电子签章；需要线下签字的格式文件单独签字后插入。")
    lines.append("")
    return "\n".join(lines)


def findings_to_md(req: dict[str, Any], check: dict[str, Any]) -> str:
    p = req["project"]
    pkg = req["package"]
    lines = []
    lines.append("# 标书检查报告（自动检查）")
    lines.append("")
    lines.append(f"- 项目：{p.get('name','')}")
    lines.append(f"- 分标/包：{pkg.get('lot_no','')} / 包 {pkg.get('package_no','')}")
    lines.append(f"- 项目名称：{pkg.get('project_name','')}")
    lines.append(f"- 检查时间：{check.get('generated_at','')}")
    lines.append("")
    lines.append("## 一、检查范围")
    for k, v in check.get("documents", {}).items():
        label = "商务文件" if k == "business" else "技术文件"
        lines.append(f"- {label}：{v['path']}（{v['mb']}MB，{v['images']} 张图片，约 {v.get('pages') or '?'} 页）")
    if check.get("assets"):
        a = check["assets"]
        lines.append("- 资产库：{}（业绩 {} / 证据 {} / 人员 {} / 证书 {}）".format(
            a.get("db", ""), a.get("projects", 0), a.get("project_evidence", 0),
            a.get("personnel", 0), a.get("personnel_certs", 0),
        ))
    lines.append("")
    gaps = check.get("input_gaps", [])
    lines.append("### 资料缺口")
    if gaps:
        for g in gaps:
            lines.append(f"- **{g['item']}**：{g['reason']} {g['impact']}")
    else:
        lines.append("无。")
    lines.append("")

    s = check["summary"]
    lines.append("## 二、结论摘要")
    lines.append(f"- 自动发现：{s['total_findings']} 项（高 {s['high']} / 中 {s['medium']} / 低 {s['low']}）")
    lines.append(f"- 人工核验：{s['manual_checks']} 项")
    lines.append("- 本报告只做文本/结构检查；扫描图片中的证书、签章、查询日期、发票真伪不在自动判定范围。")
    lines.append("")

    def section(title: str, items: list[dict[str, Any]]):
        lines.append(f"## {title}")
        if not items:
            lines.append("无自动发现项。")
            lines.append("")
            return
        rows = []
        for x in items:
            rows.append([
                x["id"], x["severity"], f"**{x['title']}**<br>{x['detail']}",
                x.get("requirement_ref", ""), x.get("action", ""),
            ])
        lines.append(_md_table(["编号", "等级", "问题与依据", "采购文件依据", "整改建议"], rows))
        lines.append("")

    section("三、商务投标文件", [x for x in check["findings"] if x["doc"] == "商务"])
    section("四、技术投标文件", [x for x in check["findings"] if x["doc"] == "技术"])
    section("五、跨册与通用", [x for x in check["findings"] if x["doc"] == "跨册"])
    section("六、资产库核验", [x for x in check["findings"] if x["doc"] == "资产库"])

    lines.append("## 七、需人工核验")
    rows = [[m["id"], m["item"], m["where"], m["point"]] for m in check.get("manual_checks", [])]
    lines.append(_md_table(["编号", "事项", "位置", "核验要点"], rows))
    lines.append("")

    lines.append("## 八、整改优先级")
    for sev, label in (("高", "P0（不改正不建议提交）"), ("中", "P1（影响评分，尽量改）"), ("低", "P2（提升观感）")):
        items = [x for x in check["findings"] if x["severity"] == sev]
        if items:
            lines.append(f"### {label}")
            for x in items:
                lines.append(f"- {x['id']} {x['title']}")
            lines.append("")
    lines.append("## 九、说明")
    lines.append("1. 采购需求一览表、第四章技术规范书、第三章合同条款是否提供，见“资料缺口”；缺失部分的专用资格、强制附件、合同商务条件不在本次自动结论内。")
    lines.append("2. 自动规则以采购文件格式/文本为准；被标注“人工核验”的事项必须由编制人/复核人逐项确认。")
    lines.append("3. 任何业绩、证书、人员、财务、信用信息都必须以真实原件/官方查询为准，不得用生成内容替代。")
    lines.append("")
    return "\n".join(lines)


# ---------------------------------------------------------------------------
# Word 格式
# ---------------------------------------------------------------------------

def _set_cn(run, name: str = "宋体"):
    run.font.name = name
    run._element.rPr.rFonts.set(qn("w:eastAsia"), name)


def _fix_layout(table, widths_cm: list[float]) -> None:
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
    tblW.set(qn("w:w"), str(int(sum(widths_cm) / 2.54 * 1440)))

    grid = tbl.find(qn("w:tblGrid"))
    if grid is not None:
        for gc, w in zip(grid.findall(qn("w:gridCol")), widths_cm):
            gc.set(qn("w:w"), str(int(w / 2.54 * 1440)))
    for idx, row in enumerate(table.rows):
        trPr = row._tr.get_or_add_trPr()
        if idx == 0:
            trPr.append(OxmlElement("w:tblHeader"))
        trPr.append(OxmlElement("w:cantSplit"))
        for cell, w in zip(row.cells, widths_cm):
            cell.width = Cm(w)


def _add_heading(doc, text: str, level: int = 1, size: int = 14):
    p = doc.add_paragraph()
    p.paragraph_format.space_before = Pt(10 if level == 1 else 6)
    p.paragraph_format.space_after = Pt(4)
    r = p.add_run(text)
    r.bold = True
    r.font.size = Pt(size)
    _set_cn(r, "黑体")
    if level == 1:
        r.font.color.rgb = RGBColor(0x1F, 0x3B, 0x63)
    return p


def _add_para(doc, text: str, size: float = 10, bold: bool = False, indent: float = 0):
    p = doc.add_paragraph()
    p.paragraph_format.space_after = Pt(2)
    p.paragraph_format.line_spacing = 1.2
    if indent:
        p.paragraph_format.left_indent = Cm(indent)
    r = p.add_run(text)
    r.font.size = Pt(size)
    r.bold = bold
    _set_cn(r)
    return p


def _add_table(doc, headers: list[str], rows: list[list[Any]], widths: list[float], font: float = 8.5):
    t = doc.add_table(rows=1, cols=len(headers))
    t.style = "Table Grid"
    t.alignment = WD_TABLE_ALIGNMENT.CENTER
    t.autofit = False
    for i, h in enumerate(headers):
        cell = t.rows[0].cells[i]
        cell.text = ""
        p = cell.paragraphs[0]
        p.alignment = WD_ALIGN_PARAGRAPH.CENTER
        r = p.add_run(h)
        r.bold = True
        r.font.size = Pt(font)
        _set_cn(r, "黑体")
    for row in rows:
        cells = t.add_row().cells
        for i, v in enumerate(row):
            cells[i].text = ""
            p = cells[i].paragraphs[0]
            p.paragraph_format.space_after = Pt(1)
            r = p.add_run("" if v is None else str(v))
            r.font.size = Pt(font)
            _set_cn(r)
            if i == 1 and str(v) == "高":
                r.bold = True
                r.font.color.rgb = RGBColor(0xC0, 0x00, 0x00)
            elif i == 1 and str(v) == "中":
                r.bold = True
                r.font.color.rgb = RGBColor(0xBF, 0x62, 0x00)
    _fix_layout(t, widths)
    return t


def findings_to_docx(req: dict[str, Any], check: dict[str, Any], path: str) -> None:
    doc = Document()
    sec = doc.sections[0]
    sec.orientation = WD_ORIENT.LANDSCAPE
    sec.page_width, sec.page_height = Cm(29.7), Cm(21.0)
    sec.top_margin = sec.bottom_margin = Cm(1.6)
    sec.left_margin = sec.right_margin = Cm(1.5)

    st = doc.styles["Normal"]
    st.font.name = "宋体"
    st.font.size = Pt(10)
    st.element.rPr.rFonts.set(qn("w:eastAsia"), "宋体")

    p = req["project"]
    pkg = req["package"]
    title = doc.add_paragraph()
    title.alignment = WD_ALIGN_PARAGRAPH.CENTER
    r = title.add_run("投标文件检查报告")
    r.bold = True
    r.font.size = Pt(22)
    _set_cn(r, "黑体")
    for text, size in [
        (p.get("name", ""), 11),
        (f"分标：{pkg.get('lot_no','')}　包号：{pkg.get('package_no','')}", 11),
        (f"包名称：{pkg.get('project_name','')}", 10),
        (f"检查时间：{check.get('generated_at','')}", 10),
    ]:
        pp = doc.add_paragraph()
        pp.alignment = WD_ALIGN_PARAGRAPH.CENTER
        rr = pp.add_run(text)
        rr.font.size = Pt(size)
        _set_cn(rr)

    _add_heading(doc, "一、检查范围", 1, 13)
    rows = []
    for k, v in check.get("documents", {}).items():
        label = "商务文件" if k == "business" else "技术文件"
        limit = ((req.get("project", {}).get("size_limits_mb") or {}).get(k if k == "business" else "technical"))
        rows.append([label, os.path.basename(v["path"]), f"{v['mb']}MB", f"{v['images']} 张", str(v.get("pages") or "?"), f"{limit}M" if limit else "—"])
    _add_table(doc, ["文件", "文件名", "大小", "图片", "页数", "平台上限"], rows, [2.2, 11.0, 2.2, 2.2, 2.0, 2.2], font=9)
    _add_para(doc, "自动检查依据：采购公告/采购文件中的资格要求、否决条款、评标办法、第五章响应文件格式及前附表容量/签章要求。", 9.5)
    if check.get("assets"):
        a = check["assets"]
        _add_para(doc, "资产库：{}（业绩 {} / 证据 {} / 人员 {} / 证书 {}）".format(
            a.get("db", ""), a.get("projects", 0), a.get("project_evidence", 0),
            a.get("personnel", 0), a.get("personnel_certs", 0),
        ), 9.5)

    gaps = check.get("input_gaps", [])
    if gaps:
        _add_heading(doc, "二、资料缺口（影响结论范围）", 1, 13)
        rows = [[g["item"], g["reason"], g["impact"]] for g in gaps]
        _add_table(doc, ["缺口材料", "原因", "无法核验的内容"], rows, [6.5, 8.0, 9.0], font=9)
    else:
        _add_heading(doc, "二、资料缺口", 1, 13)
        _add_para(doc, "未发现采购文件层面的输入缺口。", 9.5)

    s = check["summary"]
    _add_heading(doc, "三、结论摘要", 1, 13)
    _add_para(doc, f"自动发现 {s['total_findings']} 项（高 {s['high']} / 中 {s['medium']} / 低 {s['low']}）；另有 {s['manual_checks']} 项需人工核验。")
    _add_para(doc, "自动检查只读取文字和表格结构；扫描图片里的证书、签章、查询日期、发票真伪不在自动判定范围内，统一列入第八部分。", 9.5)

    def add_section(heading: str, items: list[dict[str, Any]]):
        _add_heading(doc, heading, 1, 13)
        if not items:
            _add_para(doc, "无自动发现项。", 9.5)
            return
        rows = []
        for x in items:
            detail = x["detail"]
            if x.get("evidence"):
                # 证据太长时保留前 320 字
                ev = x["evidence"].replace("\n", " ")
                detail = detail + " 证据：" + (ev if len(ev) <= 320 else ev[:320] + "……")
            rows.append([x["id"], x["severity"], x["title"], detail, x.get("requirement_ref", ""), x.get("action", "")])
        _add_table(
            doc, ["编号", "等级", "问题", "详情与证据", "采购文件依据", "整改建议"],
            rows, [1.0, 0.9, 3.8, 9.8, 4.6, 4.6], font=8.2,
        )

    add_section("四、商务投标文件", [x for x in check["findings"] if x["doc"] == "商务"])
    add_section("五、技术投标文件", [x for x in check["findings"] if x["doc"] == "技术"])
    add_section("六、跨册与通用", [x for x in check["findings"] if x["doc"] == "跨册"])
    add_section("七、资产库核验", [x for x in check["findings"] if x["doc"] == "资产库"])

    _add_heading(doc, "八、需人工核验事项", 1, 13)
    rows = [[m["id"], m["item"], m["where"], m["point"]] for m in check.get("manual_checks", [])]
    _add_table(doc, ["编号", "事项", "位置", "核验要点"], rows, [1.0, 3.5, 5.5, 14.0], font=8.5)

    _add_heading(doc, "九、整改优先级", 1, 13)
    for sev, label in (("高", "P0（不改正不建议提交）"), ("中", "P1（影响评分，尽量改）"), ("低", "P2（提升观感）")):
        items = [x for x in check["findings"] if x["severity"] == sev]
        if not items:
            continue
        _add_para(doc, label, 10, bold=True)
        for x in items:
            _add_para(doc, f"· {x['id']} {x['title']}：{x['action']}", 9.5, indent=0.4)
        doc.add_paragraph()

    _add_heading(doc, "十、说明", 1, 13)
    for text in [
        "1. 本报告由 bid-agent 自动生成，供内部编制/复核使用；所有“高/中/低”均为提示等级，不等于评审委员会的最终否决认定。",
        "2. 采购需求一览表、第四章技术规范书、第三章合同条款若未提供，专用资格、强制附件和合同条件不在本次自动结论之内。",
        "3. 人工核验事项必须逐项确认；业绩、证书、人员、财务、信用信息必须真实可追溯，不得以生成内容替代。",
        "4. 自动规则见 bid-agent/rules/rules.json，可按团队习惯调整阈值和关键词。",
    ]:
        _add_para(doc, text, 9.5)

    doc.save(path)
