# -*- coding: utf-8 -*-
"""技术标叙事段落生成：以技术规范书章节为依据，结合资产库事实。

输出与 docx 无关的 block 列表，便于测试，也便于以后替换成 LLM 润色：
  ("p", 普通段落)
  ("p_bold", 小标题/强调段落)
  ("bullets", [段落, ...])
  ("table", headers, rows, widths)
"""
from __future__ import annotations

import re
from typing import Any, Optional

from .tech_spec import find_section, sections_under


def _paras(spec: Optional[dict[str, Any]], number: str) -> list[str]:
    s = find_section(spec, number=number)
    return list(s.get("paragraphs", [])) if s else []


def _first_sentence(text: str) -> str:
    t = str(text or "").strip()
    m = re.split(r"(?<=[。！？])", t, maxsplit=1)
    return (m[0] if m else t).strip()


def _sentences(text: str) -> list[str]:
    return [x.strip() for x in re.split(r"(?<=[。！？])", str(text or "")) if x.strip()]


def _sentence_containing(spec: Optional[dict[str, Any]], *keywords: str) -> str:
    if not spec:
        return ""
    for sec in spec.get("sections", []):
        for para in sec.get("paragraphs", []):
            for sent in _sentences(para):
                if all(k in sent for k in keywords):
                    return sent
    return ""


def _job_sections(spec: Optional[dict[str, Any]]) -> list[dict[str, Any]]:
    return [s for s in sections_under(spec, "2")
            if str(s.get("number", "")) != "2"]


def _frequency(title: str) -> str:
    t = str(title or "")
    if "日度" in t or "每日" in t:
        return "每日"
    if "周度" in t or "每周" in t:
        return "每周"
    if "月度" in t or "每月" in t:
        return "每月"
    if "专项" in t:
        return "按项目单位安排"
    if "整改" in t or "跟踪" in t or "复核" in t:
        return "持续跟踪"
    return "按项目单位安排"


def _job_bullets(spec: Optional[dict[str, Any]]) -> list[str]:
    out = []
    for s in _job_sections(spec):
        ps = s.get("paragraphs", [])
        brief = _first_sentence(ps[0]) if ps else ""
        line = f"{s.get('number','')} {s.get('title','')}（{_frequency(s.get('title',''))}）"
        if brief:
            line += "：" + brief
        out.append(line)
    return out


def understanding_blocks(spec: dict[str, Any], req: dict[str, Any],
                         entity: dict[str, Any]) -> list[tuple]:
    blocks: list[tuple] = []
    pkg = req.get("package", {})
    project_name = pkg.get("project_name") or spec.get("title") or "本项目"
    blocks.append(("p", f"根据采购文件第四章《技术规范书》，本项目为{project_name}。"
                        "技术规范书对项目背景、服务范围、工作内容、质量要求和管理要求作出了明确规定。"))
    for number, label in (("1.1", "（一）项目背景与目标"),
                          ("1.2", "（二）项目范围"),
                          ("1.3", "（三）服务范围")):
        ps = _paras(spec, number)
        if ps:
            blocks.append(("p_bold", label))
            for p in ps:
                blocks.append(("p", p))
    jobs = _job_sections(spec)
    if jobs:
        blocks.append(("p_bold", "（四）工作内容与技术要求"))
        for s in jobs:
            blocks.append(("p_bold", f"{s.get('number','')} {s.get('title','')}"))
            for p in s.get("paragraphs", []):
                blocks.append(("p", p))
        titles = "、".join(s.get("title", "") for s in jobs if s.get("title"))
        blocks.append(("p", f"本项目工作内容涵盖{titles}，呈现例行监控、周期核查、专项分析、"
                            "整改复核和资料整理相结合的特点。"))
    # 关键时限/质量要求直接取自规范书，避免模型编造指标。
    deadline = _sentence_containing(spec, "发现时限", "工作日")
    trace = _sentence_containing(spec, "追溯", "核查底稿")
    blocks.append(("p_bold", "（五）重点难点与我方理解"))
    if deadline:
        blocks.append(("p", "技术规范书对时效提出了明确要求：" + deadline))
    if trace:
        blocks.append(("p", "技术规范书对成果质量提出了明确要求：" + trace))
    blocks.append(("p", "我方理解，本项目重点在于数据质量与统计口径一致性、异常发现与反馈时效、"
                        "整改跟踪与结果复核闭环、成果可追溯，以及现场服务与后方支撑的协同。"
                        "难点主要在于不同业务环节和设备的核查规则存在差异、规则版本可能调整、"
                        "周期性数据比对，以及跨单位异常处理需要持续跟踪。"))
    blocks.append(("p", "针对上述重点难点，我方将以技术规范书确认的工作计划和口径为基准，"
                        "按日、周、月例行任务与专项任务相结合的方式组织实施，"
                        "对异常发现、反馈、处理、复核和归档全过程留痕，确保提交成果与核查底稿一致。"))
    return blocks


def planning_blocks(spec: dict[str, Any], req: dict[str, Any], entity: dict[str, Any]) -> list[tuple]:
    blocks: list[tuple] = []
    ps = _paras(spec, "4.4")
    blocks.append(("p_bold", "（一）总体工作安排"))
    if ps:
        for p in ps:
            blocks.append(("p", p))
    else:
        blocks.append(("p", "项目启动阶段提交工作计划；实施阶段按日、周、月开展例行任务；"
                            "收尾阶段提交年度总结和资料移交清单。"))
    blocks.append(("p_bold", "（二）阶段划分与主要工作"))
    blocks.append(("table",
                   ["阶段", "主要工作", "交付物/成果", "依据"],
                   [
                       ["启动阶段",
                        "提交工作计划，明确人员职责、数据来源、核查对象、规则版本、报表模板及提交节点",
                        "工作计划、人员职责表",
                        "技术规范书4.4"],
                       ["实施阶段",
                        "按日、周、月开展例行任务，记录异常发现、反馈、处理和复核过程；开展专项分析、整改跟踪与资料整理",
                        "按技术规范书3.1交付成果清单提交",
                        "技术规范书2.1-2.7、4.4"],
                       ["收尾阶段",
                        "提交年度总结及资料移交清单，逐项说明尚未完成事项及后续处理建议",
                        "年度总结、资料移交清单",
                        "技术规范书3.1、4.4"],
                   ],
                   [1.8, 6.4, 5.2, 2.8]))
    bullets = _job_bullets(spec)
    if bullets:
        blocks.append(("p_bold", "（三）例行工作安排"))
        blocks.append(("bullets", bullets))
    deliverables = _paras(spec, "3.1")
    if deliverables:
        blocks.append(("p_bold", "（四）交付成果"))
        for p in deliverables:
            blocks.append(("p", p))
    blocks.append(("p_bold", "（五）进度、变更与风险控制"))
    for number in ("4.2", "3.2", "3.3"):
        for p in _paras(spec, number):
            blocks.append(("p", p))
    return blocks


def capability_blocks(spec: dict[str, Any], req: dict[str, Any], entity: dict[str, Any],
                      personnel: list[dict[str, Any]], certs: list[dict[str, Any]],
                      projects: list[dict[str, Any]], licenses: list[dict[str, Any]]) -> list[tuple]:
    blocks: list[tuple] = []
    blocks.append(("p_bold", "（一）履约能力基础"))
    blocks.append(("p", f"企业：{entity.get('name','【待补充】')}；员工总数 {entity.get('employee_total','【待补充】')} 人，"
                        f"其中技术人员 {entity.get('technical_count','【待补充】')} 人；"
                        f"高级工程师 {entity.get('senior_engineer','【待补充】')} 人、"
                        f"工程师 {entity.get('engineer','【待补充】')} 人、"
                        f"助理工程师 {entity.get('assistant_engineer','【待补充】')} 人、"
                        f"技术员 {entity.get('technician','【待补充】')} 人。"))
    if licenses:
        blocks.append(("p", "现有资质/体系证书：" + "；".join(
            f"{l.get('license_name','')}（{l.get('status','待核')}）" for l in licenses)))
    if personnel:
        pm = [p for p in personnel if "项目负责人" in str(p.get("role", "")) or "项目经理" in str(p.get("role", ""))]
        pm_n = len(pm)
        blocks.append(("p", f"本项目拟投入人员 {len(personnel)} 人，其中项目负责人 {pm_n} 人、"
                            f"其他主要人员 {len(personnel) - pm_n} 人；"
                            f"资产库已有类似业绩 {len(projects)} 项、证书记录 {len(certs)} 条，"
                            "详见2.1业绩文件和2.2项目团队情况。"))
    blocks.append(("p_bold", "（二）质量保证措施"))
    for number in ("3.2", "3.3"):
        for p in _paras(spec, number):
            blocks.append(("p", p))
    blocks.append(("p", "我方将在成果提交前核对统计口径、汇总结果和明细记录，确保报表与台账一致；"
                        "按项目单位要求提供核查底稿、差异计算和复核记录，对发现问题登记并提交修订成果和整改说明。"))
    blocks.append(("p_bold", "（三）组织与人员保障"))
    for p in _paras(spec, "4.1"):
        blocks.append(("p", p))
    if personnel:
        blocks.append(("p", f"我方拟配置项目负责人及相关业务核查、数据分析、业务协调人员，"
                            f"当前项目团队共 {len(personnel)} 人；人员调整将按约定报项目单位确认并做好交接。"))
    blocks.append(("p_bold", "（四）实施地点与后方支撑"))
    for p in _paras(spec, "4.3"):
        blocks.append(("p", p))
    blocks.append(("p_bold", "（五）需求变更与进度管理"))
    for number in ("4.2", "4.4"):
        for p in _paras(spec, number):
            blocks.append(("p", p))
    blocks.append(("p_bold", "（六）保密与资料移交"))
    for p in _paras(spec, "4.5"):
        blocks.append(("p", p))
    return blocks


def commitment_blocks(spec: dict[str, Any], req: dict[str, Any], entity: dict[str, Any]) -> list[tuple]:
    blocks: list[tuple] = []
    titles = "、".join(s.get("title", "") for s in _job_sections(spec) if s.get("title"))
    bullets = [
        f"工作内容：按技术规范书第2章组织实施，涵盖{titles or '技术规范书约定的各项工作'}。",
        "成果质量：按技术规范书第3章提交成果，配合项目单位开展验收、抽查、修订和整改。",
        "人员投入：按技术规范书4.1配备项目负责人及相关业务核查、数据分析、业务协调人员；人员调整报项目单位确认并交接。",
        "需求变更：新增核查对象、核查规则、数据批次或专项任务时，与项目单位确认工作内容、完成时限和交付成果；涉及服务范围、工作量或合同价款调整的，按合同约定办理。",
        "进度管理：项目启动阶段提交工作计划，实施阶段按日、周、月开展例行任务，收尾阶段提交年度总结及资料移交清单。",
        "保密管理：按项目单位数据流转和保密要求处理业务数据，保留数据处理与移交记录；服务结束后完成资料移交及账号权限交接。",
    ]
    deadline = _sentence_containing(spec, "发现时限", "工作日")
    if deadline:
        bullets.insert(1, "响应时限：" + deadline)
    blocks.append(("p", "我方郑重承诺，按采购文件、技术规范书及合同约定完成本项目服务工作："))
    blocks.append(("bullets", bullets))
    return blocks
