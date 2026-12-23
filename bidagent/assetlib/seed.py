# -*- coding: utf-8 -*-
"""从一份商务/技术标初始化资产库（只提取原文事实，证据状态一律“待核”）。

团队真正的资产库在后续按原件补齐；这个模块用于把“已有标书里已经出现过的
业绩、人员、证照名称”快速变成初始记录，避免手工从零录入。
"""
from __future__ import annotations

import re
from typing import Any

from ..checker import _finance_values, _summary_rows
from ..docx_io import DocModel, load_docx, norm
from ..requirements import clean


def _kv(rows: list[list[str]]) -> dict[str, str]:
    """解析“字段 | 值 | 字段 | 值”的两列/多列键值表。"""
    out: dict[str, str] = {}
    for row in rows:
        for i in range(0, len(row) - 1, 2):
            k = clean(row[i])
            if k:
                out[k] = clean(row[i + 1])
    return out


def _key(s: str) -> str:
    return re.sub(r"\s+", "", clean(s)).replace("：", ":")


def _scan_labels(rows: list[list[str]], labels: list[str]) -> dict[str, str]:
    """在任意列布局的表格里按标签找右邻值（适配合并单元格）。"""
    key_to_label = {_key(x): x for x in labels}
    out: dict[str, str] = {}
    for row in rows:
        for i, c in enumerate(row[:-1]):
            k = _key(c)
            if k in key_to_label:
                out[key_to_label[k]] = clean(row[i + 1])
    return out


def _col(row: list[str], keyword: str) -> int | None:
    for i, c in enumerate(row):
        if norm(keyword) in norm(c):
            return i
    return None


def _split_period(v: str) -> tuple[str, str]:
    v = clean(v)
    m = re.match(r"^\s*([0-9]{4}[./年]?[0-9]{0,2})\s*[-—~至]\s*([0-9]{4}[./年]?[0-9]{0,2})\s*$", v)
    if m:
        return m.group(1), m.group(2)
    return v, ""


def _split_contact(v: str) -> tuple[str, str]:
    v = clean(v)
    m = re.search(r"(1[3-9]\d{9})", v)
    if not m:
        return v, ""
    phone = m.group(1)
    name = re.sub(r"[/／]?\s*" + re.escape(phone), "", v).strip(" /／")
    return name, phone


def _entity(biz: DocModel) -> dict[str, str]:
    # 基本情况表是纵向键值表，且部分行有合并单元格；“按标签找右邻值”更稳
    t = None
    for cand in biz.tables:
        firsts = {clean(r[0]) for r in cand.rows if r}
        if "单位名称" in firsts and "统一社会信用代码" in firsts:
            t = cand
            break
    labels = [
        "单位名称", "单位地址及邮编", "统一社会信用代码", "注册资金（万元）",
        "联系人", "电话", "E-mail", "成立时间", "批准部门", "批准文号",
        "单位性质", "开户银行及账号", "经营范围", "网 址", "员工总数",
        "其中：技术人员数", "高级工程师", "工程师", "助理工程师", "技术员",
        "企业资质等级",
    ]
    v = _scan_labels(t.rows, labels) if t else {}
    profile = ""
    if t:
        for row in t.rows:
            if row and clean(row[0]).startswith("单位概况"):
                profile = re.sub(r"^单位概况\s*[：:]\s*[/／]?\s*", "", clean(row[0]))
                profile = profile.replace(" / ", "\n").strip()
                break
    email = v.get("E-mail", "")
    note = "初始数据来自投标文件；负责人、邮箱等需团队确认"
    if email and "@" not in email:
        note = f"标书邮箱栏填为“{email}”，疑似电话，待团队更正"
        email = "待核"
    legal = ""
    m = re.search(r"([\u4e00-\u9fa5]{2,4})（营业执照法定代表人", biz.full_text())
    if m:
        legal = m.group(1)
    return {
        "单位名称": v.get("单位名称", ""),
        "统一社会信用代码": v.get("统一社会信用代码", ""),
        "法定代表人": legal,
        "注册地址": v.get("单位地址及邮编", ""),
        "注册资金（万元）": v.get("注册资金（万元）", ""),
        "联系人": v.get("联系人", ""),
        "电话": v.get("电话", ""),
        "邮箱": email,
        "成立时间": v.get("成立时间", ""),
        "批准部门": v.get("批准部门", ""),
        "批准文号": v.get("批准文号", ""),
        "单位性质": v.get("单位性质", ""),
        "开户银行及账号": v.get("开户银行及账号", ""),
        "经营范围": v.get("经营范围", ""),
        "网址": v.get("网 址", ""),
        "员工总数": v.get("员工总数", ""),
        "技术人员数": v.get("其中：技术人员数", ""),
        "高级工程师": v.get("高级工程师", ""),
        "工程师": v.get("工程师", ""),
        "助理工程师": v.get("助理工程师", ""),
        "技术员": v.get("技术员", ""),
        "企业资质等级": v.get("企业资质等级", ""),
        "单位概况": profile,
        "备注": note,
    }


def _leaders(biz: DocModel) -> list[dict[str, str]]:
    for t in biz.tables:
        start = None
        for i, r in enumerate(t.rows):
            cells = [_key(c) for c in r]
            if "姓名" in cells and "职务及职称" in cells:
                start = i + 1
                break
        if start is None:
            continue
        out = []
        for r in t.rows[start:]:
            if len(r) < 5:
                continue
            if clean(r[1]) in ("", "姓名"):
                continue
            if "单位概况" in clean(r[0]):
                break
            out.append({
                "姓名": clean(r[1]),
                "职务及职称": clean(r[2]),
                "年龄": clean(r[3]),
                "专业": clean(r[4]),
                "备注": "从标书响应供应商基本情况表抽取",
            })
        if out:
            return out
    return []


def _shareholders(biz: DocModel) -> list[dict[str, str]]:
    for t in biz.tables:
        if not t.rows:
            continue
        h = norm("".join(t.rows[0]))
        if "股东" not in h or "出资" not in h:
            continue
        rows = []
        for r in t.rows[1:]:
            cells = [clean(c) for c in r]
            if len(cells) < 3 or not cells[0]:
                continue
            amount = re.sub(r"[（(]?万元[)）]?", "", cells[1]).strip()
            rows.append({
                "股东名称": cells[0],
                "出资金额（万元）": amount,
                "出资比例": cells[2],
                "备注": "从标书响应供应商基本情况表2抽取",
            })
        return rows
    return []


def _finance(biz: DocModel) -> list[dict[str, str]]:
    from ..checker import _finance_table

    t = _finance_table(biz)
    if t is None:
        return []
    years, data = _finance_values(t)

    def pick(prefix: str, rate: bool = False):
        for k, vals in data.items():
            if not k.startswith(prefix):
                continue
            has_rate_char = ("率" in k or "比" in k)
            if rate == has_rate_char:
                return vals
        return ["", ] * len(years)

    specs = [
        ("注册资本金", "reg_capital", False),
        ("负债总额", "total_liabilities", False),
        ("资产总额", "total_assets", False),
        ("资产负债率", "debt_ratio", True),
        ("流动资产", "current_assets", False),
        ("流动负债", "current_liabilities", False),
        ("流动比率", "current_ratio", True),
        ("速动比率", "quick_ratio", True),
        ("营业利润", "operating_profit", False),
        ("营业收入净额", "revenue", False),
        ("营业利润率", "operating_margin", True),
        ("净利润", "net_profit", False),
        ("平均所有者权益", "avg_equity", False),
        ("净资产收益率", "roe", True),
    ]
    rows = []
    for i, year in enumerate(years):
        row = {"年度": year, "备注": "从上一版标书财务状况表抽取；请以审计报告复核"}
        for prefix, field, rate in specs:
            vals = pick(prefix, rate)
            row[prefix + ("（万元）" if field in (
                "reg_capital", "total_liabilities", "total_assets", "current_assets",
                "current_liabilities", "operating_profit", "revenue", "net_profit", "avg_equity",
            ) else "")] = vals[i] if i < len(vals) else ""
        rows.append(row)
    return rows


LICENSE_NAMES = [
    "企业法人营业执照",
    "承装（修、试）电力设施许可证",
    "劳务施工资质证书",
    "ISO9001质量认证体系证书",
    "ISO45001职业健康安全管理体系证书",
    "ISO14001环境管理体系证书",
    "高新技术企业证书",
    "专精特新企业证书",
]


def _licenses(biz: DocModel, entity_name: str) -> list[dict[str, str]]:
    text = "\n".join(b.text for b in biz.paragraphs)
    found = [x for x in LICENSE_NAMES if x in text]
    rows = []
    for i, name in enumerate(found, 1):
        rows.append({
            "记录编号": f"L{i:03d}",
            "单位名称": entity_name,
            "证照名称": name,
            "证书编号": "",
            "发证机关": "",
            "有效期至": "",
            "覆盖范围": "",
            "证照文件": "历史标书-商务.docx（扫描件）",
            "状态": "待核",
            "备注": "从投标文件抽取；编号、有效期、覆盖范围待按原件补录",
        })
    return rows


def _projects(biz: DocModel) -> tuple[list[dict[str, str]], list[dict[str, str]]]:
    t = None
    for cand in biz.tables:
        if not cand.rows:
            continue
        h = [norm(c) for c in cand.rows[0]]
        if any("项目名称" in c for c in h) and any("项目规模" in c for c in h) and any("项目法人" in c for c in h):
            t = cand
            break
    if t is None:
        return [], []
    head = t.rows[0]
    i_client = _col(head, "项目法人")
    i_name = _col(head, "项目名称")
    i_amount = _col(head, "项目规模")
    i_scope = _col(head, "服务范围")
    i_period = _col(head, "服务期间")
    i_progress = _col(head, "项目目前进度")
    i_staff = _col(head, "服务人员人数")
    i_contact = _col(head, "建设单位联系人")

    projects, evidence = [], []
    for n, row in enumerate(t.rows[1:], 1):
        if i_name is None or i_name >= len(row):
            continue
        name = clean(row[i_name])
        if not name:
            continue
        pid = f"P{n:03d}"
        start, end = _split_period(row[i_period]) if i_period is not None and i_period < len(row) else ("", "")
        contact, phone = _split_contact(row[i_contact]) if i_contact is not None and i_contact < len(row) else ("", "")
        projects.append({
            "项目编号": pid,
            "项目名称": name,
            "项目法人/服务对象": clean(row[i_client]) if i_client is not None and i_client < len(row) else "",
            "项目规模（万元）": clean(row[i_amount]) if i_amount is not None and i_amount < len(row) else "",
            "服务范围": clean(row[i_scope]) if i_scope is not None and i_scope < len(row) else "",
            "服务开始": start,
            "服务结束": end,
            "项目进度": clean(row[i_progress]) if i_progress is not None and i_progress < len(row) else "",
            "服务人员人数（高峰/平均）": clean(row[i_staff]) if i_staff is not None and i_staff < len(row) else "",
            "建设单位联系人": contact,
            "联系电话": phone,
            "来源文件": "历史标书-商务.docx",
            "备注": "从商务册业绩表抽取；证据状态待核",
        })
        evidence.append({
            "项目编号": pid,
            "项目名称": name,
            "合同文件": "",
            "合同状态": "待核",
            "发票文件": "",
            "发票状态": "待核",
            "验真文件": "",
            "验真状态": "待核",
            "验收/评价文件": "",
            "验收状态": "待核",
            "要素齐全": "待核",
            "核对人": "",
            "备注": "三件套（合同/发票/验真）待按原件补齐",
        })
    return projects, evidence


def _personnel(tech: DocModel) -> tuple[list[dict[str, str]], list[dict[str, str]]]:
    header, srows = _summary_rows(tech)
    by_name: dict[str, dict[str, str]] = {}
    cert_rows: list[dict[str, str]] = []
    if header:
        def col(k: str) -> int | None:
            for i, c in enumerate(header):
                if norm(k) in norm(c):
                    return i
            return None
        i_name, i_title, i_job, i_remark = col("姓名"), col("职称"), col("职务"), col("备注")
        i_cert, i_level, i_no, i_major = col("证书名称"), col("级别"), col("证号"), col("专业")
        role_words = ("项目经理", "项目负责人", "技术负责人", "质量负责人")
        for r in srows:
            if i_name is None or i_name >= len(r):
                continue
            name = clean(r[i_name])
            if not name:
                continue
            job = clean(r[i_job]) if i_job is not None and i_job < len(r) else ""
            remark = clean(r[i_remark]) if i_remark is not None and i_remark < len(r) else ""
            role = next((w for w in role_words if w in remark), "") or job
            by_name[name] = {
                "role": role,
                "title": clean(r[i_title]) if i_title is not None and i_title < len(r) else "",
            }
            cert = clean(r[i_cert]) if i_cert is not None and i_cert < len(r) else ""
            if cert:
                title = by_name[name]["title"]
                if title and title.upper() == "PMP":
                    cert = "项目管理（PMP）"
                cert_rows.append({
                    "记录编号": f"C{len(cert_rows) + 1:03d}",
                    "人员姓名": name,
                    "证书名称": cert,
                    "级别": clean(r[i_level]) if i_level is not None and i_level < len(r) else "",
                    "证书编号": clean(r[i_no]) if i_no is not None and i_no < len(r) else "",
                    "专业": clean(r[i_major]) if i_major is not None and i_major < len(r) else "",
                    "发证机关": "",
                    "有效期至": "",
                    "证书文件": "",
                    "状态": "待核",
                    "备注": "从标书人员汇总表抽取；证书原件/有效期待核",
                })

    people = []
    for t in tech.tables:
        if not t.rows:
            continue
        first = [clean(c) for c in t.rows[0]]
        if len(first) < 2 or norm(first[0]) != "层级":
            continue
        if norm(first[1]) not in ("项目负责人", "其他主要人员"):
            continue
        kv: dict[str, str] = {}
        for row in t.rows:
            kv.update(_kv([row]))
        name = kv.get("姓名", "")
        if not name:
            continue
        info = by_name.get(name, {})
        people.append({
            "人员编号": f"R{len(people) + 1:03d}",
            "姓名": name,
            "性别": kv.get("性别", ""),
            "年龄": kv.get("年龄", ""),
            "学历": kv.get("学历", ""),
            "参加工作时间": kv.get("参加工作时间", ""),
            "工作年限": kv.get("工作年限", ""),
            "职称": info.get("title", ""),
            "职务/岗位": info.get("role", "") or first[1],
            "社保/劳动关系": "待核",
            "可投入档期": "",
            "简历文件": "历史标书-技术.docx（简历页）",
            "来源文件": "历史标书-技术.docx",
            "备注": "从技术册简历抽取；证书/社保待核",
        })
    return people, cert_rows


def _person_experiences(tech: DocModel) -> list[dict[str, str]]:
    rows = []
    for t in tech.tables:
        if not t.rows:
            continue
        first = [clean(c) for c in t.rows[0]]
        if len(first) < 2 or norm(first[0]) != "层级":
            continue
        if norm(first[1]) not in ("项目负责人", "其他主要人员"):
            continue
        name = ""
        for r in t.rows:
            if len(r) >= 2 and norm(clean(r[0])) == "姓名":
                name = clean(r[1])
                break
        if not name:
            continue
        start = None
        for i, r in enumerate(t.rows):
            joined = norm("".join(r))
            if "项目名称" in joined and "建设规模" in joined and "项目起止时间" in joined:
                start = i + 1
                break
        if start is None:
            continue
        for r in t.rows[start:]:
            cells = [clean(c) for c in r]
            if len(cells) < 5 or not cells[0]:
                continue
            if norm(cells[0]) in ("项目名称", "主要资历、经验及承担过的项目"):
                continue
            rows.append({
                "人员姓名": name,
                "项目名称": cells[0],
                "项目规模": cells[1],
                "项目起止时间": cells[2],
                "担任职务": cells[3],
                "获奖情况": cells[4],
                "备注": "从标书人员简历抽取",
            })
    return rows


def build_seed_data(biz_path: str, tech_path: str) -> dict[str, list[dict[str, Any]]]:
    biz = load_docx(biz_path)
    tech = load_docx(tech_path)
    entity = _entity(biz)
    entity_name = entity["单位名称"]
    projects, evidence = _projects(biz)
    people, certs = _personnel(tech)
    return {
        "主体信息": [entity],
        "单位负责人": _leaders(biz),
        "股东信息": _shareholders(biz),
        "财务数据": _finance(biz),
        "资质证照": _licenses(biz, entity_name),
        "业绩": projects,
        "业绩证据": evidence,
        "人员": people,
        "人员证书": certs,
        "人员经历": _person_experiences(tech),
        "模板库": [],
    }
