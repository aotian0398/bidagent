# -*- coding: utf-8 -*-
"""技术投标文件自动生成（初稿）。

确定性填充：封面、技术偏差表、业绩表、项目团队汇总/简历、企业履约基础、
技术评分支撑材料索引。
如果响应清单里已接入技术规范书，则用规范书章节自动生成 2.3～2.6 的段落；
未接入时仍保留结构化框架与待补充标记，避免编造服务细节。
"""
from __future__ import annotations

import datetime as _dt
import os
from typing import Any, Optional

from docx import Document

from .asset_search import AssetFinder
from .assetlib import store
from .tech_narrative import (
    capability_blocks,
    commitment_blocks,
    planning_blocks,
    understanding_blocks,
)
from .tech_spec import summary as spec_summary
from .bizfill import (
    _add_page_footer,
    _cell_write,
    _cover,
    _embed_found_images,
    _fix_layout,
    _heading,
    _para,
    _performance_table,
    _placeholder,
    _setup,
    _shade,
    _simple_table,
    _toc,
    _value,
)


def _person_certs(certs: list[dict[str, Any]]) -> dict[str, list[dict[str, Any]]]:
    out: dict[str, list[dict[str, Any]]] = {}
    for c in certs:
        out.setdefault(str(c.get("person_name", "")), []).append(c)
    return out


def _level_of(role: str) -> str:
    return "项目负责人" if ("项目负责人" in role or "项目经理" in role) else "其他主要人员"


def _summary_table(doc, personnel: list[dict[str, Any]], certs_by_person: dict[str, list[dict[str, Any]]]):
    rows = []
    people = sorted(personnel, key=lambda p: (0 if _level_of(str(p.get("role", ""))) == "项目负责人" else 1,
                                               str(p.get("person_id", ""))))
    for p in people:
        name = str(p.get("name", ""))
        certs = certs_by_person.get(name, [])
        c = certs[0] if certs else {}
        role = str(p.get("role", ""))
        rows.append([
            _level_of(role), _value(role), _value(name, True), _value(p.get("title")),
            _value(c.get("cert_name")) if c else "【待补充】",
            _value(c.get("level")) if c else "—",
            _value(c.get("cert_no")) if c else "—",
            _value(c.get("major")) if c else "—",
            "证书待核" if not c else "",
        ])
    if not rows:
        rows = [["【待补充】"] * 9]
    _simple_table(
        doc,
        ["层级", "职务", "姓名", "职称", "证书名称", "级别", "证号", "专业", "备注"],
        rows,
        [1.9, 1.9, 1.2, 1.6, 2.5, 1.2, 2.5, 1.6, 1.4],
        font=7.8,
    )


def _resume_basic_table(doc, p: dict[str, Any], level: str, certs: list[dict[str, Any]]):
    cert_summary = "；".join(
        f"{c.get('cert_name','')}（{c.get('level','')}）" for c in certs if c.get("cert_name")
    ) or "【待补充】"
    rows = [
        ["层级", level, "姓名", _value(p.get("name"), True), "职称", _value(p.get("title"))],
        ["性别", _value(p.get("gender")), "年龄", _value(p.get("age")),
         "学历", _value(p.get("education"))],
        ["参加工作时间", _value(p.get("work_start")), "工作年限", _value(p.get("work_years")),
         "执业/职业资格", cert_summary],
    ]
    table = doc.add_table(rows=3, cols=6)
    table.style = "Table Grid"
    table.autofit = False
    for ri, row in enumerate(rows):
        for ci, val in enumerate(row):
            _cell_write(table.rows[ri].cells[ci], val, size=9,
                        bold=(ci in (0, 2, 4)))
            if ci in (0, 2, 4):
                _shade(table.rows[ri].cells[ci], "F2F5FA")
    _fix_layout(table, [2.4, 2.4, 2.0, 2.8, 3.0, 3.0])


def _experience_table(doc, experiences: list[dict[str, Any]]):
    rows = []
    for e in experiences:
        rows.append([
            _value(e.get("project_name")), _value(e.get("project_scale")),
            _value(e.get("period")), _value(e.get("role")), _value(e.get("award")),
        ])
    if not rows:
        rows = [["【待补充】"] * 5]
    _simple_table(
        doc, ["项目名称", "建设规模", "项目起止时间", "担负的技术职务", "获奖情况"],
        rows, [5.5, 1.9, 3.0, 2.5, 2.0], font=8.2,
    )


def _tech_support_keywords(display: str) -> list[str]:
    if "专利" in display:
        return ["专利", "实用新型", "发明专利"]
    if "绩效" in display:
        return ["绩效", "履约评价", "评价"]
    if "项目团队" in display:
        return ["职称", "证书", "高级工程师", "PMP", "项目经理"]
    if "业绩" in display:
        return ["业绩", "合同", "发票", "验收"]
    return []


def _llm_narrative_blocks(llm_content: Optional[dict[str, Any]], key: str) -> list[tuple]:
    val = ((llm_content or {}).get("narrative") or {}).get(key)
    if isinstance(val, str):
        val = [val]
    if not isinstance(val, list):
        return []
    return [("p", str(x).strip()) for x in val if str(x).strip()]


def _find_scoring_response(llm_content: Optional[dict[str, Any]],
                           display: str) -> Optional[dict[str, Any]]:
    for r in (llm_content or {}).get("scoring_responses") or []:
        item = str(r.get("item", "")).strip()
        if item and (item == display or item in display or display in item):
            return r
    return None


def _render_blocks(doc, blocks: list[tuple]) -> None:
    for block in blocks:
        kind = block[0]
        if kind == "p":
            _para(doc, str(block[1]), size=9.7)
        elif kind == "p_bold":
            _para(doc, str(block[1]), bold=True, size=10)
        elif kind == "bullets":
            for item in block[1]:
                _para(doc, "• " + str(item), size=9.5, indent=0.4)
        elif kind == "table":
            _, headers, rows, widths = block
            _simple_table(doc, headers, rows, widths, font=8.4)


def _render_report(r: dict[str, Any]) -> str:
    lines = ["# 技术文件自动填充报告", ""]
    lines.append(f"- 项目：{r.get('requirements_project','')}")
    lines.append(f"- 分标/包：{r.get('package','')}")
    lines.append(f"- 包名称：{r.get('project_name','')}")
    lines.append(f"- 生成时间：{r.get('generated_at','')}")
    lines.append(f"- 输出文件：{r.get('output_docx','')}")
    lines.append(f"- 资产目录：{r.get('asset_root','') or '未指定'}")
    ts = r.get("technical_spec") or {}
    if ts:
        lines.append(f"- 技术规范书：{ts.get('title','')}（{ts.get('section_count',0)} 节）")
    else:
        lines.append("- 技术规范书：未提供（技术标2.3～2.6保持待补充框架）")
    lines.append("")
    lines.append("## 自动填充内容")
    f = r.get("filled", {})
    lines.append(f"- 技术规范书：{'已接入并用于2.3～2.6' if f.get('technical_spec') else '未接入'}")
    lines.append(f"- 大模型技术应答：{'已生成（需人工复核）' if f.get('llm_generated') else '未使用'}")
    lines.append(f"- 主体信息：{'已填充' if f.get('entity') else '缺失'}")
    lines.append(f"- 业绩：{f.get('projects', 0)} 项")
    lines.append(f"- 人员：{f.get('personnel', 0)} 人")
    lines.append(f"- 人员经历：{f.get('experiences', 0)} 条")
    lines.append(f"- 证书记录：{f.get('certs', 0)} 条")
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
    lines.append("## 大模型技术应答校验")
    if f.get("llm_generated"):
        v = r.get("llm_validation") or {}
        lines.append("- 已生成：2.3～2.6 段落、2.7 评分点应答、附件A 技术规范逐条应答。")
        if v.get("manual_reviewed"):
            lines.append("- 已通过人工复核工作台逐项复核并导出。")
        if v.get("narrative_invalid_citations"):
            lines.append("- 2.3～2.6 中存在未在规范书中找到的引用：" +
                         "；".join(str(x) for x in v["narrative_invalid_citations"]))
        cl = v.get("clause") or {}
        if cl.get("missing_sections"):
            lines.append("- 逐条应答未覆盖规范章节：" + "、".join(cl["missing_sections"]))
        if cl.get("invalid_citations"):
            lines.append("- 逐条应答中存在无效引用：" + "；".join(
                f"{x.get('item')}：{'、'.join(x.get('invalid', []))}" for x in cl["invalid_citations"]))
        sc = v.get("scoring") or {}
        if sc.get("uncited"):
            lines.append("- 评分点应答缺少规范依据：" + "、".join(sc["uncited"]))
        if sc.get("invalid_citations"):
            lines.append("- 评分点应答中存在无效引用：" + "；".join(
                f"{x.get('item')}：{'、'.join(x.get('invalid', []))}" for x in sc["invalid_citations"]))
        lines.append("- 以上校验只检查引用章节是否存在、条款是否覆盖，不能替代对事实和数字的人工核验。")
    else:
        lines.append("未使用大模型生成；本报告对应确定性初稿。")
    lines.append("")
    lines.append("## 【待补充】材料/表格（需人工补录）")
    if r.get("placeholders"):
        for i, x in enumerate(r["placeholders"], 1):
            lines.append(f"{i}. {x}")
    else:
        lines.append("无。")
    lines.append("")
    lines.append("## 【待确认】事项")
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
    lines.append("## 提交前检查")
    lines.append("- 【待补充】/【待确认】标记必须人工处理；")
    if f.get("llm_generated"):
        if (r.get("llm_validation") or {}).get("manual_reviewed"):
            lines.append("- 2.3～2.6、2.7 评分点应答及附件A 已通过人工复核；导出前仍需最终核对事实、数字、承诺和规范依据；")
        else:
            lines.append("- 2.3～2.6、2.7 评分点应答及附件A 由大模型生成，必须逐条复核事实、数字、承诺和规范依据；")
    elif f.get("technical_spec"):
        lines.append("- 2.3～2.6 已按技术规范书自动生成初稿，请逐段复核，确保与项目实际、采购人最新口径和公司承诺一致；")
    else:
        lines.append("- 对项目的理解、工作规划、质量保证、服务承诺必须结合第四章技术规范书编写；")
    lines.append("- 项目团队证书、社保、业绩证据按原件核对；")
    lines.append("- 技术偏差表如实际存在偏离，请补表；")
    lines.append("- 打开 Word 后更新目录域。")
    lines.append("")
    return "\n".join(lines)


def fill_technical(req: dict[str, Any], db_path: str, out_dir: str,
                   date_str: Optional[str] = None,
                   asset_root: Optional[str] = None,
                   llm_content: Optional[dict[str, Any]] = None,
                   vision_config: Any = None) -> dict[str, Any]:
    os.makedirs(out_dir, exist_ok=True)
    date_str = date_str or _dt.date.today().strftime("%Y年%m月%d日")
    entity = store.fetch_entity(db_path)
    projects = store.fetch_projects_with_evidence(db_path)
    personnel = store.fetch_personnel(db_path)
    certs = store.fetch_certs(db_path)
    experiences = store.fetch_experiences(db_path)
    licenses = store.fetch_licenses(db_path)
    certs_by_person = _person_certs(certs)
    exp_by_person: dict[str, list[dict[str, Any]]] = {}
    for e in experiences:
        exp_by_person.setdefault(str(e.get("person_name", "")), []).append(e)

    finder = AssetFinder(asset_root or None, vision_config=vision_config)
    used_images: set = set()
    project = req.get("project", {})
    pkg = req.get("package", {})
    spec = req.get("technical_spec") or None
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
            "projects": len(projects),
            "personnel": len(personnel),
            "certs": len(certs),
            "experiences": len(experiences),
            "licenses": len(licenses),
            "technical_spec": bool(spec),
            "spec_sections": len(spec.get("sections", [])) if spec else 0,
            "llm_generated": bool(llm_content),
        },
        "technical_spec": spec_summary(spec),
        "llm_content": llm_content or {},
        "llm_validation": (llm_content or {}).get("validation") or {},
        "confirmations": [],
        "placeholders": [],
        "warnings": [],
        "inserted_images": [],
        "output_docx": "",
    }
    if asset_root and not finder.available:
        result["warnings"].append(f"资产目录不存在，无法自动插入图片：{asset_root}")

    doc = Document()
    _setup(doc)
    doc.core_properties.title = "技术投标文件（自动生成初稿）"
    doc.core_properties.author = "bid-agent"
    _add_page_footer(doc)
    _cover(doc, req, entity, date_str, "技术文件")
    _toc(doc)
    if llm_content:
        reviewed = bool((llm_content or {}).get("manual_reviewed"))
        if reviewed:
            _para(doc, "说明：本技术文件 2.3～2.6、2.7 中的部分应答及附件A由大模型依据技术规范书和公司资产生成，"
                       "已通过人工复核工作台逐项复核；涉及资质、业绩、人员、证书、财务的事实以原件或官方查询为准。",
                  size=9, bold=True)
        else:
            _para(doc, "说明：本技术文件 2.3～2.6、2.7 中的部分应答及附件A由大模型依据技术规范书和公司资产生成，"
                       "需人工逐条复核；涉及资质、业绩、人员、证书、财务的事实以原件或官方查询为准。",
                  size=9, bold=True)

    # 1 技术偏差表
    _heading(doc, "1 技术偏差表", 1)
    _para(doc, "项目名称：" + pkg.get("project_name", "") + "　采购编号：" + project.get("procurement_no", ""))
    _simple_table(
        doc, ["序号", "采购文件条目号", "采购文件条款", "响应文件条款", "偏差说明"],
        [["1", "—", "—", "—", "无偏差"]], [1.0, 3.0, 4.2, 4.2, 4.0], font=8.8,
    )
    _para(doc, "响应供应商声明：针对本采购标的，除本表已列明偏差外，我们接受采购文件规定的其余全部技术条件，"
               "并承诺按照采购文件规定的技术条件提供对应产品和服务。", size=9.5)
    result["confirmations"].append("技术偏差表默认填写“无偏差”，请确认是否存在技术偏离。")

    # 2 专项投标文件
    _heading(doc, "2 专项投标文件", 1)

    _heading(doc, "2.1 业绩文件", 2)
    _para(doc, "近年完成的类似项目情况如下（合同、发票、发票真伪验证另附）：", size=9.5)
    if projects:
        _performance_table(doc, projects)
    else:
        _placeholder(doc, "待补充：同类服务业绩表")
        result["placeholders"].append("2.1 业绩文件")

    _heading(doc, "2.2 项目团队情况", 2)
    _heading(doc, "2.2.1 拟委任的主要人员汇总表", 3)
    _para(doc, "按项目负责人、其他主要人员列示；证书信息以证书原件为准。", size=9.3)
    _summary_table(doc, personnel, certs_by_person)
    missing_cert_people = [p.get("name") for p in personnel
                           if not certs_by_person.get(str(p.get("name", "")))]
    if missing_cert_people:
        result["warnings"].append("以下人员暂无证书记录：" + "、".join(missing_cert_people))
    if not personnel:
        result["placeholders"].append("2.2 项目团队人员")
        result["warnings"].append("资产库缺少人员数据，项目团队部分为空。")

    _heading(doc, "2.2.2 主要人员简历", 3)
    if personnel:
        for p in personnel:
            name = str(p.get("name", ""))
            role = str(p.get("role", ""))
            level = _level_of(role)
            _heading(doc, f"{name}（{role or level}）", 3)
            _resume_basic_table(doc, p, level, certs_by_person.get(name, []))
            _para(doc, "主要资历、经验及承担过的项目：", bold=True, size=9.5)
            _experience_table(doc, exp_by_person.get(name, []))
            if not exp_by_person.get(name):
                result["warnings"].append(f"{name}：资产库暂无项目经历记录。")
    else:
        _placeholder(doc, "待补充：主要人员简历")

    _heading(doc, "2.3 对项目的理解", 2)
    llm_blocks = _llm_narrative_blocks(llm_content, "2.3")
    if llm_blocks:
        _render_blocks(doc, llm_blocks)
    elif spec:
        _render_blocks(doc, understanding_blocks(spec, req, entity))
    else:
        _para(doc, f"本项目为{pkg.get('project_name','')}，采购编号{project.get('procurement_no','')}，"
                   f"分标/包 {pkg.get('lot_no','')}/{pkg.get('package_no','')}。", size=10)
        _para(doc, "【待补充】请结合采购文件第四章技术规范书，补充以下内容：", size=9.8)
        for text in (
            "（一）项目背景、服务对象与服务边界；",
            "（二）服务范围、数据范围、交付物及验收要求；",
            "（三）本项目重点、难点及风险识别；",
            "（四）我方理解与应对思路。",
        ):
            _para(doc, text, size=9.5, indent=0.4)
        result["placeholders"].append("2.3 对项目的理解（需结合第四章技术规范书编写）")

    _heading(doc, "2.4 工作规划描述", 2)
    llm_blocks = _llm_narrative_blocks(llm_content, "2.4")
    if llm_blocks:
        _render_blocks(doc, llm_blocks)
    elif spec:
        _render_blocks(doc, planning_blocks(spec, req, entity))
    else:
        _para(doc, "【待补充】请结合技术规范书和评分标准，说明总体工作安排、阶段划分、人员投入、"
                   "进度控制、质量控制与风险应对。", size=9.8)
        _simple_table(
            doc, ["阶段", "主要工作", "交付物/成果", "时间安排", "责任人"],
            [["准备阶段", "【待补充】", "【待补充】", "【待补充】", "【待补充】"],
             ["实施阶段", "【待补充】", "【待补充】", "【待补充】", "【待补充】"],
             ["检查/验收阶段", "【待补充】", "【待补充】", "【待补充】", "【待补充】"],
             ["服务结束/移交", "【待补充】", "【待补充】", "【待补充】", "【待补充】"]],
            [2.2, 4.2, 3.2, 2.8, 2.2], font=8.5,
        )
        result["placeholders"].append("2.4 工作规划描述（阶段表与保证措施）")

    _heading(doc, "2.5 履约能力及质量保证措施", 2)
    llm_blocks = _llm_narrative_blocks(llm_content, "2.5")
    if llm_blocks:
        _render_blocks(doc, llm_blocks)
    elif spec:
        _render_blocks(doc, capability_blocks(spec, req, entity, personnel, certs, projects, licenses))
    else:
        _para(doc, "（一）履约能力基础", bold=True, size=10)
        _para(doc, f"企业：{_value(entity.get('name'), True)}；员工总数 {_value(entity.get('employee_total'))} 人，"
                   f"其中技术人员 {_value(entity.get('technical_count'))} 人；"
                   f"高级工程师 {_value(entity.get('senior_engineer'))} 人、工程师 {_value(entity.get('engineer'))} 人、"
                   f"助理工程师 {_value(entity.get('assistant_engineer'))} 人、技术员 {_value(entity.get('technician'))} 人。",
              size=9.5)
        if licenses:
            _para(doc, "现有资质/体系证书：" + "；".join(
                f"{l.get('license_name','')}（{l.get('status','待核')}）" for l in licenses), size=9.2)
        _para(doc, "（二）质量保证措施", bold=True, size=10)
        _para(doc, "【待补充】请结合技术规范书和评分标准，补充质量控制流程、检查机制、问题闭环、"
                   "数据安全与保密措施。", size=9.5)
        _para(doc, "（三）人员与设备保障", bold=True, size=10)
        _para(doc, "【待补充】请补充项目人员投入、设备/工具、备份与应急安排。", size=9.5)
        _para(doc, "（四）风险与应急", bold=True, size=10)
        _para(doc, "【待补充】请补充进度、质量、人员、数据安全等风险及应对措施。", size=9.5)
        result["placeholders"].append("2.5 履约能力及质量保证措施（除企业基础数据外）")

    _heading(doc, "2.6 服务承诺", 2)
    llm_blocks = _llm_narrative_blocks(llm_content, "2.6")
    if llm_blocks:
        _render_blocks(doc, llm_blocks)
    elif spec:
        _render_blocks(doc, commitment_blocks(spec, req, entity))
    else:
        for text in (
            "服务期限：按采购文件及合同约定执行（【待补充】具体服务期）。",
            "人员投入：按本响应文件承诺配置项目团队；未经采购人同意不随意更换关键人员。",
            "响应时效：【待补充】。",
            "质量与保密：严格遵守采购人质量、保密和数据安全管理要求，按要求提交工作计划、月报及交付物。",
            "配合验收：按采购文件、技术规范书和合同约定配合过程检查与最终验收。",
        ):
            _para(doc, text, size=9.6)
        result["placeholders"].append("2.6 服务承诺（服务期、响应时效等具体承诺需补充）")

    _heading(doc, "2.7 采购文件“投标人须知前附表附件一评审办法”技术评分标准涉及的支撑材料", 2)
    _para(doc, "以下按技术评分要素给出对应章节或支撑材料；标有【待补充】的需人工补入。", size=9.5)
    tech_items = req.get("scoring", {}).get("technical", [])
    for idx, item in enumerate(tech_items, 1):
        display = item.get("display") or item.get("item", "")
        _heading(doc, f"2.7.{idx} {display}", 3)
        hint = item.get("evidence_hint") or ""
        if hint:
            _para(doc, "建议材料：" + hint, size=9.2)
        if "总体评价" in display:
            _para(doc, "由整册技术文件的规范性、完整性和逻辑性体现，请复核目录、页码、签章及前后一致性。", size=9.4)
        elif "项目团队" in display:
            _para(doc, "详见 2.2 项目团队情况。", size=9.4)
        elif "业绩" in display:
            _para(doc, "详见 2.1 业绩文件。", size=9.4)
        elif "服务方案" in display or "工作进度" in display:
            _para(doc, "详见 2.3 对项目的理解、2.4 工作规划描述。", size=9.4)
        else:
            kws = _tech_support_keywords(display)
            files = finder.find_images(kws, exclude=used_images, limit=8) if kws else []
            n = _embed_found_images(doc, files, used_images, result, f"2.7.{idx} {display}") if files else 0
            if n == 0:
                _placeholder(doc, f"待补充：{display}支撑材料")
                result["placeholders"].append(f"2.7.{idx} {display}支撑材料")
        resp = _find_scoring_response(llm_content, display)
        if resp and resp.get("response"):
            _para(doc, "我方技术应答：" + str(resp.get("response")), size=9.5)
            cites = resp.get("citations") or []
            if cites:
                _para(doc, "规范依据：" + "、".join(str(x) for x in cites), size=8.5)

    _heading(doc, "2.8 采购文件“第四章技术规范书”规定的其他应提交的文件（如有）", 2)
    if spec:
        mentions_extra = any(k in str(spec.get("text", "")) for k in ("其他应提交", "其他文件", "附件"))
        if mentions_extra:
            _placeholder(doc, "技术规范书提及其他文件/附件，请按规范书逐项整理")
            result["placeholders"].append("2.8 第四章技术规范书提及的其他文件/附件")
        else:
            _para(doc, "技术规范书未列明其他应提交文件；如项目单位另有要求，按其通知执行。", size=9.6)
            result["confirmations"].append("技术规范书未列明其他强制附件，请复核后确认。")
    else:
        _placeholder(doc, "待补充：第四章技术规范书未提供，无法确认是否还有其他强制附件")
        result["placeholders"].append("2.8 第四章技术规范书规定的其他文件")
        result["warnings"].append("技术规范书未提供，技术方案与强制附件要求无法逐条核验。")

    _heading(doc, "2.9 其他", 2)
    _placeholder(doc, "如采购文件要求，请在此补充合同履约及资信情况等其他材料")
    result["placeholders"].append("2.9 其他材料")

    # 大模型逐条技术应答表
    clause_responses = (llm_content or {}).get("clause_responses") or []
    if clause_responses:
        doc.add_page_break()
        _heading(doc, "附件A 技术规范逐条应答表", 1)
        reviewed = bool((llm_content or {}).get("manual_reviewed"))
        if reviewed:
            _para(doc, "说明：本表由大模型依据技术规范书和公司资产生成，已通过人工复核；"
                       "涉及资质、业绩、人员、证书、财务的事实以原件或官方查询为准。", size=9.5, bold=True)
        else:
            _para(doc, "说明：本表由大模型依据技术规范书和公司资产生成，需逐条复核；"
                       "缺少依据或存在虚构风险的表述应按原件纠正。", size=9.5, bold=True)
        rows = []
        for r in clause_responses:
            rows.append([
                f"{r.get('number','')} {r.get('title','')}".strip(),
                str(r.get("requirement", "")),
                str(r.get("response", "")),
                "、".join(str(x) for x in (r.get("citations") or [])),
            ])
        _simple_table(doc, ["规范章节", "规范要求", "我方应答", "引用"], rows,
                      [2.2, 4.8, 8.0, 2.0], font=7.6)

    # 资产告警
    miss = [p for p in projects if store.evidence_missing(p)]
    if miss:
        result["warnings"].append(f"资产库中有 {len(miss)} 项业绩证据三件套/要素未齐（待核或缺失）。")
    if not certs:
        result["warnings"].append("资产库缺少人员证书记录。")

    result["image_analysis"] = finder.stats()
    docx_path = os.path.join(out_dir, "技术文件（自动生成）.docx")
    doc.save(docx_path)
    result["output_docx"] = os.path.abspath(docx_path)
    report_path = os.path.join(out_dir, "技术文件-填充报告.md")
    with open(report_path, "w", encoding="utf-8", newline="\n") as f:
        f.write(_render_report(result))
    result["report_md"] = os.path.abspath(report_path)
    json_path = os.path.join(out_dir, "技术文件-填充结果.json")
    import json
    with open(json_path, "w", encoding="utf-8", newline="\n") as f:
        json.dump(result, f, ensure_ascii=False, indent=2)
    result["result_json"] = os.path.abspath(json_path)
    return result
