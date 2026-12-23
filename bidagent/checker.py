# -*- coding: utf-8 -*-
"""对商务/技术投标文件做规则检查。

这是“检查器”，不是“生成器”。原则：
- 能在文本中核实的才自动判定；
- 扫描图片里的内容（证书、签章、发票、查询日期）一律输出到人工核验清单；
- 规则宁可少报，也不要把“需要核对”说成“已否决”。
"""
from __future__ import annotations

import datetime as _dt
import difflib
import re
from typing import Any, Optional

from .docx_io import DocModel, TableData, norm
from .requirements import _num, clean

SEVERITIES = ["高", "中", "低"]


# ---------------------------------------------------------------------------
# 小工具
# ---------------------------------------------------------------------------

def _finding(severity: str, doc: str, category: str, title: str, detail: str,
             evidence: str = "", ref: str = "", action: str = "") -> dict[str, Any]:
    return {
        "severity": severity,
        "doc": doc,
        "category": category,
        "title": title,
        "detail": detail,
        "evidence": evidence,
        "requirement_ref": ref,
        "action": action,
        "source": "auto",
    }


def _table_header_text(table: TableData) -> str:
    return norm("".join(table.rows[0])) if table.rows else ""


def _find_table(doc: DocModel, required: list[str], header_rows: int = 2) -> Optional[TableData]:
    need = [norm(x) for x in required]
    for t in doc.tables:
        for row in t.rows[:header_rows]:
            joined = norm("".join(row))
            if all(x in joined for x in need):
                return t
    return None


def _find_all_tables(doc: DocModel, required: list[str]) -> list[TableData]:
    need = [norm(x) for x in required]
    out = []
    for t in doc.tables:
        for row in t.rows[:2]:
            joined = norm("".join(row))
            if all(x in joined for x in need):
                out.append(t)
                break
    return out


def _doc_text(doc: DocModel) -> str:
    return "\n".join(b.text for b in doc.blocks if b.kind == "p" and b.text)


def _has_text(doc: DocModel, words: list[str]) -> bool:
    txt = norm(doc.all_text())
    return any(norm(w) in txt for w in words)


# ---------------------------------------------------------------------------
# 通用规则
# ---------------------------------------------------------------------------

def _check_capacity(req: dict[str, Any], doc: DocModel, label: str) -> Optional[dict[str, Any]]:
    limits = req.get("project", {}).get("size_limits_mb") or {}
    key = "business" if label == "商务" else "technical"
    limit = limits.get(key)
    if not limit:
        return None
    st = doc.stats()
    if st["mb"] <= limit:
        return None
    sev = "高"
    return _finding(
        sev, label, "容量与上传",
        "文件体积超过平台单包容量上限",
        f"源文件 {st['mb']}MB（{st['images']} 张图片，内嵌媒体 {st['media_mb']}MB，约 {st['pages'] or '?'} 页），"
        f"平台规定单包上限 {limit}M。投标工具生成的双层PDF通常还会另算，必须实测。",
        f"{st['mb']}MB > {limit}M",
        "第二章 11 条（3）“单个标包内上传的电子响应文件容量不能超过：商务文件10M，价格文件30M，技术文件60M”",
        "按1024×768、150/96ppi重新压缩扫描件；只保留必需证明；压缩后再生成双层PDF并实测上传；仍超限则把补充材料放到网盘并确认工具端口。",
    )


def _check_toc(doc: DocModel, label: str) -> Optional[dict[str, Any]]:
    for b in doc.blocks[:150]:
        if b.kind == "p" and clean(b.text) in ("目录", "目 录", "投标文件目录", "响应文件目录"):
            return None
    return _finding(
        "中", label, "编制格式",
        "无投标文件目录",
        "文档前部没有找到“目录/投标文件目录”标题。商务评分 FWSW01 把“有无制作投标文件目录”列入投标响应评审；网盘补充电子文件也要求制作电子目录。",
        "前150个块中未检索到目录标题",
        "FWSW01 4.综合评价—投标响应；第二章 11 条（12）2）“须制作电子目录”",
        "补编目录并与实际页码一一对应；网盘补充电子文件另建电子目录。",
    )


def _check_sections(req: dict[str, Any], rules: dict[str, Any], doc: DocModel, label: str) -> list[dict[str, Any]]:
    key = "business" if label == "商务" else "technical"
    text = norm(_doc_text(doc))
    out = []
    for item in rules.get("section_checks", {}).get(key, []):
        aliases = item.get("aliases") or [item["name"]]
        if any(norm(a) in text for a in aliases):
            continue
        severity = item.get("severity", "中")
        out.append(_finding(
            severity, label, "响应文件完整性",
            f"缺少章节：{item['name']}",
            "按采购文件第五章格式清单核验，未在投标文件中找到对应章节标题。若该章节被合并到其他标题下，请补目录指引；若确实缺失，请补材料。",
            f"未找到以下任一标题：{'、'.join(aliases)}",
            "第五章 响应文件格式（编制内容清单）",
            "补齐该章节并在目录中列明；如为“如有/本项目无需提供”类，可忽略。",
        ))
    return out


# ---------------------------------------------------------------------------
# 偏差表
# ---------------------------------------------------------------------------

def _check_deviation(req: dict[str, Any], rules: dict[str, Any], doc: DocModel, label: str) -> list[dict[str, Any]]:
    out = []
    table = _find_table(doc, ["序号", "偏差说明"])
    expected = rules.get("deviation_expected_headers", ["序号", "采购文件条目号", "采购文件条款", "响应文件条款", "偏差说明"])
    if table is None:
        return out  # 系统可选择“无偏差”而不附此表，不作为缺陷
    actual = [clean(c) for c in table.rows[0]]
    actual_norm = [norm(c) for c in actual]
    expected_norm = [norm(c) for c in expected]
    if actual_norm != expected_norm:
        missing = [e for e in expected if norm(e) not in actual_norm]
        extra = [a for a in actual if norm(a) not in expected_norm]
        duplicate = sorted({a for a in actual if actual_norm.count(norm(a)) > 1})
        bits = []
        if duplicate:
            bits.append("重复列：" + "、".join(duplicate))
        if missing:
            bits.append("缺少列：" + "、".join(missing))
        if extra:
            bits.append("多出/改写列：" + "、".join(extra))
        out.append(_finding(
            "高", label, "格式/否决风险",
            "偏差表表头与采购文件规定格式不一致",
            "偏差表属于采购文件第五章规定的格式文件。对格式文件进行实质性修改，存在被认定不响应、按否决处理的可能。"
            + (" " + "；".join(bits) if bits else ""),
            "实际表头：" + " | ".join(actual) + "；应为：" + " | ".join(expected),
            "第五章 偏差表；第六章 6.5.2 第25项“对采购文件的格式文件进行实质性修改或未按格式进行签署的”",
            "按第五章原表头重制；若本项目技术/商务实际无偏差，可撤回该表并在投标工具中选择“无偏差”。",
        ))

    # 占位符/空表
    tokens = [norm(x) for x in rules.get("deviation_placeholder_tokens", ["*", "所有条目", "无偏差"])]
    data_rows = [r for r in table.rows[1:] if any(clean(c) for c in r)]
    placeholder_hit = False
    for r in data_rows:
        for c in r:
            nc = norm(c)
            if nc and any(tok == nc or tok in nc for tok in tokens):
                placeholder_hit = True
                break
        if placeholder_hit:
            break
    if placeholder_hit:
        out.append(_finding(
            "中", label, "编制格式",
            "偏差表仅用占位符声明无偏差",
            "偏差表未按“采购文件条目号/采购文件条款/响应文件条款”逐条填写，而是用“* / 所有条目 / 无偏差”占位。若实际确实无偏差，系统选择“无偏差”本可不上传该表；既然上传了，应按格式说明，不能像填空未完成。",
            "；".join(" | ".join(clean(c) for c in r) for r in data_rows if any(norm(c) in ("*", "所有条目", "无偏差") for c in r))[:500],
            "第五章 （二）商务偏差表 / （一）技术偏差表；第六章 6.5.2 第23项（未按格式填写）",
            "按条目填写；或撤回该表并在投标工具中选择“无偏差”。",
        ))
    return out


def _check_authorization(req: dict[str, Any], biz: DocModel) -> list[dict[str, Any]]:
    required = req.get("project", {}).get("authorization_required", True)
    text = _doc_text(biz)
    has = "授权委托书" in text
    if not required:
        if not has:
            return []
        # 抬头
        m = re.search(r"致[：:]\s*([^\n]+)", text)
        addressee = clean(m.group(1)) if m else ""
        purchaser = clean(req.get("project", {}).get("purchaser", ""))
        agency = clean(req.get("project", {}).get("agency", ""))
        extra = ""
        if addressee and purchaser and addressee not in purchaser and (not agency or addressee not in agency):
            extra = f"且抬头为“{addressee}”，与采购人“{purchaser}”或代理机构“{agency}”不一致"
        if extra:
            sentence = "商务册却附了一份，" + extra + "；"
        else:
            sentence = "商务册却附了一份；"
        return [_finding(
            "中", "商务", "编制格式",
            "本项目无需提供授权委托书，但商务册仍附",
            "采购文件第五章明确“法定代表人（单位负责人）授权委托书（本项目无需提供）”。"
            + sentence
            + "不需要的文件不仅占用有限容量，抬头/签字错误还可能让评审认为文件套用其他项目模板。",
            "文件含“法定代表人（单位负责人）授权委托书”；" + (f"抬头：{addressee}" if addressee else ""),
            "第五章 二、商务文件（一）“本项目无需提供”；3.5.5 只评审采购文件要求的文件",
            "删除该页；若保留，应改为正确抬头并完成签字/签章。",
        )]
    if not has:
        return [_finding(
            "高", "商务", "编制格式",
            "缺少法定代表人授权委托书",
            "采购文件要求提供授权委托书，但商务册未找到该章节。",
            "未找到“授权委托书”", "第五章 二、商务文件（一）",
            "补授权委托书并按格式签字/盖章；核实被授权人身份与签字。",
        )]
    return []


# ---------------------------------------------------------------------------
# 人员
# ---------------------------------------------------------------------------

def _summary_rows(tech: DocModel) -> tuple[Optional[list[str]], list[list[str]]]:
    table = _find_table(tech, ["层级", "职务", "姓名", "职称", "执业或职业资格证明"])
    if table is None:
        return None, []
    labels = ["层级", "职务", "姓名", "职称", "证书名称", "级别", "证号", "专业", "备注"]
    header_idx = 0
    best = -1
    for i, row in enumerate(table.rows[:3]):
        joined = norm("".join(row))
        score = sum(1 for lab in labels if norm(lab) in joined)
        if score > best:
            best = score
            header_idx = i
    header = [clean(c) for c in table.rows[header_idx]]
    return header, table.rows[header_idx + 1:]


def _resume_names(tech: DocModel) -> list[str]:
    names = []
    for t in tech.tables:
        if not t.rows:
            continue
        first = [clean(c) for c in t.rows[0]]
        if len(first) < 2 or norm(first[0]) != "层级":
            continue
        if norm(first[1]) not in ("项目负责人", "其他主要人员"):
            continue
        for r in t.rows:
            if len(r) >= 2 and norm(clean(r[0])) == "姓名" and clean(r[1]):
                names.append(clean(r[1]))
                break
    return names


def _check_personnel(tech: DocModel) -> list[dict[str, Any]]:
    out = []
    header, data = _summary_rows(tech)
    resumes = _resume_names(tech)
    if header is None:
        if resumes:
            return [_finding("高", "技术", "项目团队", "未找到拟委任的主要人员汇总表",
                             f"存在 {len(resumes)} 份主要人员简历，但未找到汇总表。",
                             "、".join(resumes), "第五章 2.项目团队情况 表1", "补汇总表。")]
        return out

    def col(name: str) -> Optional[int]:
        for i, c in enumerate(header):
            if norm(name) in norm(c):
                return i
        return None

    i_name, i_job, i_remark = col("姓名"), col("职务"), col("备注")
    summary = []
    rows = []
    for r in data:
        if i_name is None or i_name >= len(r):
            continue
        name = clean(r[i_name])
        if not name:
            continue
        summary.append(name)
        rows.append(r)
    missing = [n for n in resumes if n not in summary]
    if missing:
        out.append(_finding(
            "高", "技术", "项目团队",
            f"拟委任主要人员汇总表漏列 {len(missing)} 人",
            f"汇总表只列了 {len(summary)} 人（{'、'.join(summary)}），而简历表实际有 {len(resumes)} 人。"
            f"漏列：{'、'.join(missing)}。评审看人员结构时以汇总表为主，漏列会直接压低“项目团队”得分，甚至被视为响应不全。",
            f"汇总表 {len(summary)} 人；简历表 {len(resumes)} 人",
            "第五章 2.项目团队情况 表1/表2；JS-FWTY“项目团队（12-20分）”",
            "汇总表补全全部人员，并逐列填写层级、职务、职称、证书名称/级别/证号/专业，与简历逐人核对。",
        ))
    reverse = [n for n in summary if n not in resumes]
    if reverse:
        out.append(_finding(
            "中", "技术", "项目团队", "汇总表人员没有对应简历",
            "汇总表中以下人员未找到简历：" + "、".join(reverse),
            "、".join(reverse), "第五章 2.项目团队情况 表1/表2", "补简历或从汇总表删除。",
        ))

    # 职务 / 备注 错位
    if i_job is not None and i_remark is not None:
        role_words = ("项目负责人", "项目经理", "技术负责人", "质量负责人")
        bad = []
        for r in rows:
            job = clean(r[i_job]) if i_job < len(r) else ""
            remark = clean(r[i_remark]) if i_remark < len(r) else ""
            hits = [w for w in role_words if w in remark]
            if hits and not any(w in job for w in hits):
                name = clean(r[i_name]) if i_name < len(r) else ""
                bad.append(f"{name}：职务“{job}”，备注“{remark}”")
        if bad:
            out.append(_finding(
                "中", "技术", "项目团队", "人员岗位与备注职责错位",
                "汇总表“职务”列与“备注”中的角色不一致，评审难以判断谁负责技术/质量。"
                + ("；".join(bad)),
                "；".join(bad), "JS-FWTY“项目团队（12-20分）—人员结构”",
                "统一职务、备注与简历中的角色；技术负责人建议由职称/经验更匹配的人担任。",
            ))
    return out


# ---------------------------------------------------------------------------
# 财务
# ---------------------------------------------------------------------------

def _finance_table(biz: DocModel) -> Optional[TableData]:
    for t in biz.tables:
        joined = _table_header_text(t)
        if "年份" in joined and "财务指标" in joined:
            return t
    return None


def _finance_values(table: TableData) -> tuple[list[str], dict[str, list[str]]]:
    years = [clean(c) for c in table.rows[0][1:]]
    data: dict[str, list[str]] = {}
    for row in table.rows[1:]:
        if len(row) < 3:
            continue
        label = clean(row[1])
        vals = [clean(c) for c in row[2:2 + len(years)]]
        if label and any(vals):
            data[label] = vals
    # 公式检查只针对年度列；“平均”列的口径采购文件未明确，且 2023-2025 均值/比率均值容易混用，
    # 因此把它从数据列中剔除，避免对“平均”的算法作臆断。
    keep = [i for i, y in enumerate(years) if "平均" not in y]
    if len(keep) != len(years):
        years = [years[i] for i in keep]
        data = {k: [v[i] for i in keep if i < len(v)] for k, v in data.items()}
    return years, data


def _row(data: dict[str, list[str]], prefix: str) -> Optional[list[str]]:
    for k, v in data.items():
        if k.startswith(prefix) and not any(x in k for x in ("率", "比", "＝", "=")):
            return v
    for k, v in data.items():
        if k.startswith(prefix):
            return v
    return None


def _check_finance(biz: DocModel) -> list[dict[str, Any]]:
    out = []
    table = _finance_table(biz)
    if table is None:
        return out
    years, data = _finance_values(table)
    if not years:
        return out

    def get(label: str) -> list[Optional[float]]:
        row = _row(data, label)
        if not row:
            return [None] * len(years)
        return [_num(x) for x in row]

    liab = get("负债总额")
    assets = get("资产总额")
    curr_assets = get("流动资产")
    curr_liab = get("流动负债")
    op_profit = get("营业利润")
    revenue = get("营业收入净额")
    net_profit = get("净利润")
    equity = get("平均所有者权益")
    reported = {
        "资产负债率": get("资产负债率"),
        "流动比率": get("流动比率"),
        "营业利润率": get("营业利润率"),
        "净资产收益率": get("净资产收益率"),
    }

    def ratio(numer, denom, i, pct=True):
        a, b = numer[i], denom[i]
        if a is None or b in (None, 0):
            return None
        return (a / b) * (100 if pct else 1)

    calc = {
        "资产负债率": [ratio(liab, assets, i) for i in range(len(years))],
        "流动比率": [ratio(curr_assets, curr_liab, i) for i in range(len(years))],
        "营业利润率": [ratio(op_profit, revenue, i) for i in range(len(years))],
        "净资产收益率": [ratio(net_profit, equity, i) for i in range(len(years))],
    }
    mismatches = []
    for k, vals in calc.items():
        for i, v in enumerate(vals):
            r = reported[k][i]
            if v is None or r is None:
                continue
            if abs(v - r) > 0.05:
                mismatches.append(f"{years[i]} {k}：填报 {r:.2f}%，按表内数据应为 {v:.2f}%")
    if mismatches:
        out.append(_finding(
            "中", "商务", "财务数据",
            "财务状况表比率与表内数据不符",
            "；".join(mismatches),
            "；".join(mismatches),
            "第五章 7.财务状况；FWSW01 综合实力",
            "按审计报告和表内公式重算并修改。",
        ))

    neg = [(years[i], revenue[i]) for i in range(len(years)) if revenue[i] is not None and revenue[i] < 0]
    if neg:
        out.append(_finding(
            "高", "商务", "财务数据",
            "财务状况表营业收入出现负值",
            "；".join(f"{y}年营业收入净额 {v:g} 万元" for y, v in neg)
            + "。营业收入为负意味着营业利润率等指标失去通常意义，评审会直接质疑财务表真实性；若填错行/串列，属于响应与事实不符的风险点。",
            "；".join(f"{y}年营业收入净额 {v:g} 万元" for y, v in neg),
            "第五章 7.财务状况（须附经审计资产负债表、利润表、现金流量表）；6.5.2 第19项（响应与事实不符）",
            "对照三年审计报告逐格重填；先核对利润表“营业收入、营业利润、净利润”三行，不能把净利润填到营业收入行。",
        ))

    if net_profit and revenue and len(years) >= 2:
        equal_all = all(
            net_profit[i] is not None and revenue[i] is not None and abs(net_profit[i] - revenue[i]) < 1e-6
            for i in range(len(years))
        )
        if equal_all:
            out.append(_finding(
                "高", "商务", "财务数据",
                "净利润与营业收入净额三年完全相同",
                "三个年度“净利润”与“营业收入净额”数值完全相同："
                + "；".join(f"{years[i]}年 {net_profit[i]:g}" for i in range(len(years)))
                + "。正常情况下两者不应完全相同，疑似把净利润重复填到了营业收入行。",
                "净利润 = 营业收入净额：" + " / ".join(f"{years[i]}={net_profit[i]:g}" for i in range(len(years))),
                "第五章 7.财务状况；6.5.2 第19项",
                "以审计报告利润表为准更正；同时重算营业利润率。",
            ))

    # 文中自述收入/研发费用与财务表不一致
    claim_rx_rd = re.compile(r"研发费用\s*(\d+(?:\.\d+)?)\s*万元?")
    claim_rx_rev = re.compile(r"营业收入\s*(\d+(?:\.\d+)?)\s*万元?")
    for b in biz.paragraphs:
        if "研发费用" not in b.text or "营业收入" not in b.text:
            continue
        rd = claim_rx_rd.search(b.text)
        rv = claim_rx_rev.search(b.text)
        if not rv:
            continue
        ym = re.search(r"(20\d{2})\s*年", b.text)
        if ym and ym.group(1) in years:
            idx = years.index(ym.group(1))
        else:
            idx = len(years) - 1
        claimed = float(rv.group(1))
        actual = revenue[idx] if idx < len(revenue) else None
        if actual is not None and abs(claimed - actual) > max(50, abs(actual) * 0.3):
            out.append(_finding(
                "高", "商务", "财务数据",
                "文中营业收入与财务状况表矛盾",
                f"文字材料称 {years[idx]}年营业收入 {claimed:g} 万元"
                + (f"、研发费用 {rd.group(1)} 万元" if rd else "")
                + f"，但同册财务状况表该年营业收入净额为 {actual:g} 万元。两处必有一处失真，评审会认定材料不自洽。",
                clean(b.text)[:300],
                "第五章 7.财务状况；FWSW01 科研创新评价—科研经费占比；6.5.2 第19项",
                "统一营业收入口径（以审计报告为准），再写研发费占比；如确为集团口径，应注明并附证明。",
            ))
    return out


# ---------------------------------------------------------------------------
# 业绩
# ---------------------------------------------------------------------------

def _perf_items(doc: DocModel) -> list[dict[str, Any]]:
    items = []
    for t in doc.tables:
        if not t.rows:
            continue
        head = [norm(c) for c in t.rows[0]]
        name_i = next((i for i, c in enumerate(head) if "项目名称" in c), None)
        amt_i = next((i for i, c in enumerate(head) if "项目规模" in c), None)
        if name_i is None or amt_i is None:
            continue
        if any("项目法人" in c for c in head):
            src = "业绩表"
        elif any("业主单位" in c for c in head):
            src = "履约情况表"
        else:
            src = "其他业绩表"
        for r in t.rows[1:]:
            if len(r) <= max(name_i, amt_i):
                continue
            name = clean(r[name_i])
            if not name or name in ("项目名称",):
                continue
            items.append({
                "name": name, "amount": clean(r[amt_i]), "amount_num": _amount_num(r[amt_i]),
                "source": src, "doc": "商务" if "商务" in doc.path else "技术",
            })
    return items


def _amount_num(s: str) -> Optional[float]:
    t = clean(s).replace("万元", "").replace("万", "").replace("元", "")
    return _num(t)


def _years_in(name: str) -> set[str]:
    return set(re.findall(r"20\d{2}", name))


def _strip_year(name: str) -> str:
    """比较项目名时忽略年份前缀，但年份本身另做一致性判断。"""
    return re.sub(r"20\d{2}\s*年?", "", name)


def _check_performance(biz: DocModel, tech: DocModel) -> list[dict[str, Any]]:
    out = []
    bi = _perf_items(biz)
    ti = _perf_items(tech)
    bmain = [x for x in bi if x["source"] == "业绩表"]
    tmain = [x for x in ti if x["source"] == "业绩表"]

    def key(name: str) -> str:
        return norm(name)

    bmap = {key(x["name"]): x for x in bmain}
    tmap = {key(x["name"]): x for x in tmain}
    missing_in_tech = [x for k, x in bmap.items() if k not in tmap]
    if missing_in_tech:
        out.append(_finding(
            "中", "技术", "业绩一致性",
            f"技术册业绩表比商务册少 {len(missing_in_tech)} 项",
            "技术册“近年完成的类似项目情况表”未包含商务册中的以下项目："
            + "；".join(f"{x['name']}（{x['amount']}）" for x in missing_in_tech),
            "；".join(x["name"] for x in missing_in_tech)[:500],
            "JS-FWTY 业绩情况（12-20分）；两册业绩信息应一致",
            "把漏项补入技术册；若该项目不符合技术评分条件，商务册也应移除以避免两册不一致。",
        ))
    for k, bx in bmap.items():
        if k in tmap:
            tx = tmap[k]
            if bx["amount"] and tx["amount"] and norm(bx["amount"]) != norm(tx["amount"]):
                out.append(_finding(
                    "中", "跨册", "业绩一致性", "同一业绩在两册金额不一致",
                    f"“{bx['name']}”：商务册 {bx['amount']}，技术册 {tx['amount']}。",
                    f"{bx['name']}：{bx['amount']} vs {tx['amount']}",
                    "JS-FWTY 业绩情况；6.5.2 第19项",
                    "以合同为准统一金额；核对是否写错小数位。",
                ))
    # 业绩表 vs 履约情况表的近似项目
    main_items = bmain + tmain
    eval_items = [x for x in (bi + ti) if x["source"] == "履约情况表"]
    for ev in eval_items:
        for m in main_items:
            if norm(ev["name"]) == norm(m["name"]):
                continue
            if ev["amount_num"] is None or m["amount_num"] is None:
                continue
            if abs(ev["amount_num"] - m["amount_num"]) < 1e-6:
                continue
            ye, ym = _years_in(ev["name"]), _years_in(m["name"])
            if ye and ym and ye != ym:
                continue
            score = difflib.SequenceMatcher(None, norm(_strip_year(ev["name"])), norm(_strip_year(m["name"]))).ratio()
            if score >= 0.80:
                out.append(_finding(
                    "中", "跨册", "业绩一致性",
                    "同一项目在不同业绩表中金额/名称不一致",
                    f"履约情况表“{ev['name']}”（{ev['amount']}）与业绩表“{m['name']}”（{m['amount']}）高度相似但金额不同。"
                    "同一项目在不同表中出现两个金额/两种写法，会被质疑业绩真实性。",
                    f"{ev['name']}：{ev['amount']}；{m['name']}：{m['amount']}",
                    "6.5.2 第19项；FWSW01 投标响应—遗漏项数",
                    "核对合同，统一项目名称和金额；两册、两表保持一致。",
                ))
                break

    # 履约情况表格式：序号重复、服务时间 20232024
    for t in tech.tables:
        joined = _table_header_text(t)
        if not ("序号" in joined and "项目名称" in joined and "业主单位" in joined):
            continue
        rows = t.rows[1:]
        seqs = [clean(r[0]) for r in rows if r and clean(r[0])]
        dup = sorted({s for s in seqs if seqs.count(s) > 1})
        time_i = None
        for i, c in enumerate(t.rows[0]):
            if "服务" in norm(c) and "时间" in norm(c):
                time_i = i
                break
        bad_times = []
        if time_i is not None:
            for r in rows:
                if len(r) > time_i:
                    v = clean(r[time_i])
                    if re.fullmatch(r"\d{8}", v):
                        bad_times.append(v)
        if dup or bad_times:
            parts = []
            if dup:
                parts.append("序号重复：" + "、".join(dup))
            if bad_times:
                parts.append("服务时间异常：" + "、".join(sorted(set(bad_times))) + "（应为“YYYY.Y-YYYY.M”或“YYYY年”）")
            out.append(_finding(
                "中", "技术", "业绩一致性",
                "履约情况表序号重复、服务时间格式异常",
                "；".join(parts) + "。表格本身是证明类材料，序号/时间不规范会拉低评审对材料严谨性的判断。",
                "；".join(parts),
                "FWSW01 投标响应—遗漏项数；JS-FWTY 业绩情况",
                "重新编号；把“20232024”等连写时间改为明确的起止年月；补全业主联系人电话。",
            ))
    return out


# ---------------------------------------------------------------------------
# 资产库：业绩证据三件套
# ---------------------------------------------------------------------------

def _check_assets(biz: Optional[DocModel], tech: Optional[DocModel], assets_db: str) -> list[dict[str, Any]]:
    import os
    from .assetlib import store

    if not os.path.exists(assets_db):
        raise FileNotFoundError(f"资产库数据库不存在：{assets_db}（先执行 assets import）")
    projects = store.fetch_projects_with_evidence(assets_db)
    exact = {norm(p.get("name", "")): p for p in projects}

    def match(name: str):
        k = norm(name)
        if k in exact:
            return exact[k]
        best, best_score = None, 0.0
        for p in projects:
            yn, yp = _years_in(name), _years_in(p.get("name", ""))
            if yn and yp and yn != yp:
                continue
            score = difflib.SequenceMatcher(
                None, norm(_strip_year(name)), norm(_strip_year(p.get("name", "")))
            ).ratio()
            if score > best_score:
                best, best_score = p, score
        return best if best_score >= 0.85 else None

    # 取两册的“业绩表”项目（不含履约情况表），按名称去重
    items: list[dict[str, Any]] = []
    seen = set()
    for doc in (biz, tech):
        if not doc:
            continue
        for x in _perf_items(doc):
            if x["source"] != "业绩表":
                continue
            k = norm(x["name"])
            if k in seen:
                continue
            seen.add(k)
            items.append(x)

    unmatched, definitive, pending, amount_mismatch = [], [], [], []
    for x in items:
        p = match(x["name"])
        if p is None:
            unmatched.append(x)
            continue
        # 金额核对
        if x["amount_num"] is not None and p.get("amount"):
            asset_amount = _amount_num(p["amount"])
            if asset_amount is not None and abs(asset_amount - x["amount_num"]) > 0.01:
                amount_mismatch.append((x["name"], x["amount"], p.get("amount")))
        miss = store.evidence_missing(p)
        if not miss:
            continue
        if any(("（无）" in m or "（有但无文件）" in m or "（否）" in m) for m in miss):
            definitive.append((x["name"], p, miss))
        else:
            pending.append((x["name"], p, miss))

    out = []
    if unmatched:
        out.append(_finding(
            "中", "资产库", "资产库核验",
            "业绩未收录资产库，无法核验证据三件套",
            "以下业绩在投标文件中有，但在资产库中找不到："
            + "；".join(f"{x['name']}（{x['amount']}）" for x in unmatched)
            + "。无法确认合同、发票、验真是否齐全，也不利于后续复用。",
            "；".join(x["name"] for x in unmatched)[:500],
            "第五章 1.业绩文件注（合同、发票、发票真伪验证）；JS-FWTY 业绩情况",
            "把项目补入资产库（业绩 + 业绩证据）；若该项目不符合本项目条件，从标书中移除。",
        ))
    def summarize(rows):
        from collections import Counter

        cnt = Counter()
        names = []
        for name, p, miss in rows:
            # 数量多时只在报告里列编号，完整名称在 assets audit 中查看
            names.append(f"{p.get('project_id')} {name}" if len(rows) <= 5 else str(p.get("project_id")))
            cnt.update(miss)
        stat = "、".join(f"{k}×{v}" for k, v in cnt.items())
        return stat, names

    if definitive:
        stat, names = summarize(definitive)
        out.append(_finding(
            "高", "资产库", "资产库核验",
            "业绩证据在资产库中标记为缺失",
            f"共 {len(definitive)} 项。缺项统计：{stat}。涉及项目：{'；'.join(names[:20])}"
            + ("……" if len(names) > 20 else ""),
            f"{stat}；{'；'.join(names[:20])}"[:800],
            "第五章 1.业绩文件注；JS-FWTY 业绩情况",
            "按原件补齐证据；补不齐的项目不要放进标书。",
        ))
    if pending:
        stat, names = summarize(pending)
        out.append(_finding(
            "中", "资产库", "资产库核验",
            "业绩证据三件套在资产库中仍为待核",
            f"共 {len(pending)} 项。缺项统计：{stat}。涉及项目：{'；'.join(names[:20])}"
            + ("……" if len(names) > 20 else ""),
            f"{stat}；{'；'.join(names[:20])}"[:800],
            "第五章 1.业绩文件注；JS-FWTY 业绩情况",
            "逐项补齐原件并把状态改为“有/是”；核对前不要当作已完成业绩使用。",
        ))
    if amount_mismatch:
        out.append(_finding(
            "中", "资产库", "资产库核验",
            "业绩金额与资产库不一致",
            "；".join(f"{name}：投标 {bid}，资产库 {asset}" for name, bid, asset in amount_mismatch),
            "；".join(f"{name}：{bid} vs {asset}" for name, bid, asset in amount_mismatch)[:500],
            "6.5.2 第19项；FWSW01 投标响应",
            "以合同为准统一金额，确认是写错还是另有补充协议。",
        ))
    return out


# ---------------------------------------------------------------------------
# 跨册一致的文本声明
# ---------------------------------------------------------------------------

def _check_certificates(biz: DocModel, tech: DocModel) -> list[dict[str, Any]]:
    text_biz = biz.all_text()
    text_tech = tech.all_text()
    facts = []
    for label, pat in [
        ("发明专利", r"发明专利\s*(\d+)\s*项"),
        ("实用新型", r"实用新型\s*(\d+)\s*项"),
        ("软件著作权", r"软件著作权\s*(\d+)\s*项"),
    ]:
        m = re.search(pat, text_biz)
        if m:
            facts.append(f"商务文本：{label}{m.group(1)}项")
    for label, pat in [("企业专利证书", r"企业专利证书\s*[（(]\s*(\d+)\s*项"),
                       ("软件著作权", r"软件著作权\s*[（(]\s*(\d+)\s*项")]:
        m = re.search(pat, text_tech)
        if m:
            facts.append(f"技术文本：{label}{m.group(1)}项")

    # 附图按“专利/软著”聚合，避免每个图片段重复输出同一条
    def images_matching(doc: DocModel, keyword: str) -> int:
        return sum(sec["images"] for sec in doc.image_sections() if keyword in sec["section"])

    for label, doc in [("商务", biz), ("技术", tech)]:
        patent_n = images_matching(doc, "专利证书")
        soft_n = images_matching(doc, "软件著作权")
        if patent_n:
            facts.append(f"{label}附图：专利证书{patent_n}张")
        if soft_n:
            facts.append(f"{label}附图：软件著作权{soft_n}张")

    facts = list(dict.fromkeys(facts))
    nums = re.findall(r"(\d+)", " ".join(facts))
    if len(set(nums)) > 1:
        return [_finding(
            "中", "跨册", "材料一致性",
            "专利/软件著作权数量多处表述不一致",
            "；".join(facts) + "。不同口径（发明/实用新型/证书张数/技术册标注）互相矛盾，评审可能据此质疑证明材料真实性。",
            "；".join(facts),
            "6.5.2 第19项；FWSW01 综合实力；JS-FWTY 专利数量",
            "以证书实际数量为准统一两册表述，并附“专利/软著清单”（名称、类型、专利号/登记号、授权/登记日）；证书扫描件数量与清单逐项对应。",
        )]
    return []


def _check_boilerplate(tech: DocModel, rules: dict[str, Any]) -> list[dict[str, Any]]:
    kws = rules.get("boilerplate_keywords", [])
    hits = []
    for b in tech.paragraphs:
        for kw in kws:
            if kw in b.text:
                hits.append((kw, clean(b.text)))
    if not hits:
        return []
    kws_hit = []
    for kw, _ in hits:
        if kw not in kws_hit:
            kws_hit.append(kw)
    sample = hits[0][1][:260]
    return [_finding(
        "中", "技术", "方案针对性",
        "技术方案存在设计/施工模板痕迹",
        "技术文件多处出现与本包技术规范书要求不符的设计/施工用语，例如："
        + "、".join(kws_hit[:8])
        + "。这类通用模板会削弱“服务方案”的针对性和可操作性得分，也可能被评审认为未理解项目。",
        f"命中词：{'、'.join(kws_hit[:10])}；示例：{sample}",
        "JS-FWTY“1.总体评价（6-10分）”“4.服务方案（18-30分）”“5.工作进度（8-13分）”",
        "改写为本项目语言：数据核查口径、监控频次、异常闭环、报表交付、考核指标；删除设计/施工术语和无关的“项目部/分包”表述。",
    )]


def _check_tech_spec_claim(req: dict[str, Any], tech: DocModel) -> list[dict[str, Any]]:
    gaps = req.get("input_gaps", [])
    spec_gap = any("技术规范书" in g.get("item", "") for g in gaps)
    if not spec_gap:
        return []
    for idx, b in enumerate(tech.blocks):
        if b.kind == "p" and "其他应提交的文件" in b.text and "第四章" in b.text:
            # 附近是否有“无”
            near = " ".join(
                tech.blocks[i].text
                for i in range(idx + 1, min(idx + 3, len(tech.blocks)))
                if tech.blocks[i].kind == "p"
            )
            if clean(near).startswith("无"):
                return [_finding(
                    "中", "技术", "输入缺口",
                    "技术册声明“第四章其他文件：无”，但技术规范书未提供",
                    "技术册第2.8项写“无”，而采购文件第四章技术规范书单独成册、本次输入未包含；无法确认是否存在承诺书、保密协议、人员配置表、报价清单等强制附件。",
                    "第四章技术规范书规定的其他应提交的文件（如有）：无",
                    "第五章 2.8；第四章 技术规范书（未提供）",
                    "取得技术规范书后逐条比对；如确有附件要求，按清单补入。",
                )]
    return []


# ---------------------------------------------------------------------------
# 主入口
# ---------------------------------------------------------------------------

def run_checks(req: dict[str, Any], rules: dict[str, Any],
               biz_path: Optional[str], tech_path: Optional[str],
               assets_db: Optional[str] = None) -> dict[str, Any]:
    from .docx_io import load_docx

    biz = load_docx(biz_path) if biz_path else None
    tech = load_docx(tech_path) if tech_path else None

    business: list[dict[str, Any]] = []
    technical: list[dict[str, Any]] = []
    cross: list[dict[str, Any]] = []
    assets: list[dict[str, Any]] = []

    if biz:
        for fn in (_check_capacity,):
            f = fn(req, biz, "商务")
            if f:
                business.append(f)
        f = _check_toc(biz, "商务")
        if f:
            business.append(f)
        business += _check_sections(req, rules, biz, "商务")
        business += _check_deviation(req, rules, biz, "商务")
        business += _check_authorization(req, biz)
        business += _check_finance(biz)

    if tech:
        f = _check_capacity(req, tech, "技术")
        if f:
            technical.append(f)
        f = _check_toc(tech, "技术")
        if f:
            technical.append(f)
        technical += _check_sections(req, rules, tech, "技术")
        technical += _check_deviation(req, rules, tech, "技术")
        technical += _check_personnel(tech)
        technical += _check_boilerplate(tech, rules)
        technical += _check_tech_spec_claim(req, tech)

    if biz and tech:
        cross += _check_performance(biz, tech)
        cross += _check_certificates(biz, tech)

    asset_stats = None
    if assets_db and (biz or tech):
        from .assetlib.store import counts as asset_counts

        assets += _check_assets(biz, tech, assets_db)
        asset_stats = {"db": assets_db, **asset_counts(assets_db)}

    # 编号：按严重度排序后给 B/T/X/A 前缀
    sev_rank = {s: i for i, s in enumerate(SEVERITIES)}

    def assign(items: list[dict[str, Any]], prefix: str) -> list[dict[str, Any]]:
        items = sorted(items, key=lambda x: sev_rank.get(x["severity"], 9))
        for i, x in enumerate(items, 1):
            x["id"] = f"{prefix}{i:02d}"
        return items

    business = assign(business, "B")
    technical = assign(technical, "T")
    cross = assign(cross, "X")
    assets = assign(assets, "A")
    findings = business + technical + cross + assets

    manual = []
    for i, m in enumerate(rules.get("manual_checks", []), 1):
        manual.append({**m, "id": m.get("id") or f"M{i}", "status": "待人工"})

    docs = {}
    for label, doc in (("business", biz), ("technical", tech)):
        if doc:
            docs[label] = {"path": doc.path, **doc.stats()}

    summary = {
        "total_findings": len(findings),
        "high": sum(1 for x in findings if x["severity"] == "高"),
        "medium": sum(1 for x in findings if x["severity"] == "中"),
        "low": sum(1 for x in findings if x["severity"] == "低"),
        "business": len(business),
        "technical": len(technical),
        "cross": len(cross),
        "asset": len(assets),
        "manual_checks": len(manual),
        "input_gaps": len(req.get("input_gaps", [])),
    }
    return {
        "schema_version": "1.0",
        "generated_at": _dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "project": req.get("project"),
        "package": req.get("package"),
        "documents": docs,
        "assets": asset_stats,
        "findings": findings,
        "manual_checks": manual,
        "input_gaps": req.get("input_gaps", []),
        "summary": summary,
    }
