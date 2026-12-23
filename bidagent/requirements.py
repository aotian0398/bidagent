# -*- coding: utf-8 -*-
"""从采购公告/采购文件抽取“响应清单”。

抽取原则：
1. 只认文档中明确出现的内容，不猜测；每条结论都尽量带原文。
2. 抽取失败时给出空值/告警，而不是编造。
3. 针对国网服务类采购文件（2026 版）的版式做了适配，但尽量用表头/关键词定位，
   换一个批次时只需调整 rules.json 里的关键词。
"""
from __future__ import annotations

import datetime as _dt
import json
import re
from typing import Any, Optional

from .docx_io import Block, DocModel, TableData, find_table, load_docx, norm
from .tech_spec import load_technical_spec


# ---------------------------------------------------------------------------
# 基础工具
# ---------------------------------------------------------------------------

def clean(s: str) -> str:
    if s is None:
        return ""
    return re.sub(r"[ \t\u3000]+", " ", s.replace("\r", "")).strip()


def _num(s: str) -> Optional[float]:
    if s is None:
        return None
    t = clean(s).replace(",", "").replace("，", "")
    t = t.replace("%", "").replace("％", "")
    neg = t.startswith(("-", "－")) or t.startswith("(") and t.endswith(")")
    t = t.strip("-－()（） ")
    if not t:
        return None
    try:
        v = float(t)
    except ValueError:
        return None
    return -v if neg else v


def _find_para_after(doc: DocModel, marker: str, regex: str = "", within: int = 3) -> str:
    """找某段包含 marker 的文字，并优先返回其后若干段中匹配 regex 的内容。"""
    for i, b in enumerate(doc.blocks):
        if b.kind == "p" and marker in b.text:
            for j in range(i, min(i + within + 1, len(doc.blocks))):
                t = doc.blocks[j].text if doc.blocks[j].kind == "p" else ""
                if not t:
                    continue
                if not regex:
                    return t
                m = re.search(regex, t)
                if m:
                    return t
    return ""


def _match_row(table: TableData, values: dict[str, str]) -> Optional[list[str]]:
    for row in table.rows:
        cells = [clean(c) for c in row]
        if all(any(v == c or v in c for c in cells) for v in values.values()):
            return row
    return None


def _col_index(table: TableData, contains: str) -> Optional[int]:
    """在前两行中找列名包含 contains 的列序号。"""
    for row in table.rows[:2]:
        for i, c in enumerate(row):
            if norm(contains) in norm(c):
                return i
    return None


def _row_dict(table: TableData, row: list[str]) -> dict[str, str]:
    """把数据行按表头列名映射；表头跨两行时取首行，缺失的列忽略。"""
    head = table.rows[0]
    out: dict[str, str] = {}
    for i, name in enumerate(head):
        key = clean(name)
        if not key:
            continue
        out[key] = clean(row[i]) if i < len(row) else ""
    return out


# ---------------------------------------------------------------------------
# 各要素抽取
# ---------------------------------------------------------------------------

def _project_info(proc: DocModel, ann: Optional[DocModel]) -> dict[str, Any]:
    texts = [proc.all_text()]
    if ann:
        texts.insert(0, ann.all_text())
    all_text = "\n".join(texts)

    m = re.search(r"采购编号[：:]\s*([0-9A-Za-z\-]+)", all_text)
    procurement_no = m.group(1) if m else ""

    # 项目名称：取公告中字号最大的那一行“...联合授权谈判采购”
    name = ""
    if ann:
        for b in ann.paragraphs:
            if "联合授权谈判采购" in b.text and "文件" not in b.text and "公告" not in b.text:
                name = clean(b.text)
                break
    if not name:
        for b in proc.paragraphs:
            if "联合授权谈判采购" in b.text and "文件" not in b.text:
                name = clean(b.text)
                break

    def grab(label: str) -> str:
        m = re.search(label + r"[：:]\s*([^\n]+)", all_text)
        return clean(m.group(1)) if m else ""

    purchaser = grab("采购人")
    agency = grab("采购代理机构")

    deadline = ""
    m = re.search(
        r"首次响应[^\n]{0,60}截止时间[^\n：:]*[：:]\s*"
        r"(\d{4}年\d{1,2}月\d{1,2}日\s*\d{1,2}:\d{2}(?::\d{2})?)",
        all_text,
    )
    if not m:
        m = re.search(r"首次响应截止时间[^\n]*?(\d{4}年\d{1,2}月\d{1,2}日\s*\d{1,2}:\d{2})", all_text)
    if m:
        deadline = clean(m.group(1))

    valid_days = None
    m = re.search(r"响应有效期[^。\n]*?(\d+)\s*日", all_text)
    if m:
        valid_days = int(m.group(1))

    bond_free = "免收响应保证金" in all_text

    finance_years = ""
    m = re.search(r"近年财务状况的年份要求\s*[|｜]\s*([0-9]{4}\s*年\s*[-—~至]\s*[0-9]{4}\s*年)", all_text)
    if m:
        finance_years = clean(m.group(1)).replace(" ", "")

    size_limits = None
    m = re.search(
        r"商务文件\s*(\d+)\s*M[，,]\s*价格文件\s*(\d+)\s*M[，,]\s*技术文件\s*(\d+)\s*M",
        all_text,
    )
    if m:
        size_limits = {"business": int(m.group(1)), "price": int(m.group(2)), "technical": int(m.group(3))}

    joint_venture = None
    if "不接受联合体响应" in all_text:
        joint_venture = False
    elif re.search(r"(?<!不)接受联合体响应", all_text):
        joint_venture = True

    return {
        "name": name,
        "procurement_no": procurement_no,
        "purchaser": purchaser,
        "agency": agency,
        "deadline": deadline,
        "response_valid_days": valid_days,
        "bid_bond_required": not bond_free,
        "finance_years": finance_years,
        "size_limits_mb": size_limits,
        "joint_venture_allowed": joint_venture,
    }


def _package_info(proc: DocModel, package_spec: str) -> dict[str, Any]:
    if not package_spec or "/" not in package_spec:
        raise ValueError("请用 --package 指定分标/包，例如 LOT-001/2")
    lot_no, pkg_no = package_spec.rsplit("/", 1)

    weight_table = find_table(proc.tables, ["分标编号", "商务评标模板", "权重比例"])
    if weight_table is None:
        raise ValueError("未在采购文件中找到“评标办法及分值权重构成对应表”")
    wrow = None
    for row in weight_table.rows:
        cells = [clean(c) for c in row]
        if lot_no in cells and pkg_no in cells:
            wrow = cells
            break
    if wrow is None:
        raise ValueError(f"权重表中未找到分标/包：{package_spec}")

    def cell_after(cells: list[str], header_text: str) -> str:
        idx = None
        for i, c in enumerate(weight_table.rows[0]):
            if norm(header_text) in norm(c):
                idx = i
                break
        return cells[idx] if idx is not None and idx < len(cells) else ""

    weights_raw = cell_after(wrow, "权重比例")
    wm = re.search(r"(\d+)\s*:\s*(\d+)\s*:\s*(\d+)", weights_raw)
    weights = {"technical": int(wm.group(1)), "business": int(wm.group(2)), "price": int(wm.group(3))} if wm else None

    # 报价方式表
    pkg_table = find_table(proc.tables, ["分标编号", "报价方式", "结算方式"])
    pkg_row = None
    if pkg_table:
        for row in pkg_table.rows:
            cells = [clean(c) for c in row]
            if lot_no in cells and pkg_no in cells:
                pkg_row = _row_dict(pkg_table, row)
                break

    def pget(key: str, default: str = "") -> str:
        if not pkg_row:
            return default
        for k, v in pkg_row.items():
            if norm(key) in norm(k):
                return v
        return default

    # 排序/限授规则（本包可能不在表中）
    ordering_rule = ""
    ord_table = find_table(proc.tables, ["分标编号", "排序和推荐成交原则"])
    if ord_table:
        for row in ord_table.rows:
            cells = [clean(c) for c in row]
            if lot_no in cells and pkg_no in cells:
                ordering_rule = cells[-1]
                break

    return {
        "package_spec": package_spec,
        "lot_no": lot_no,
        "package_no": pkg_no,
        "lot_name": wrow[1] if len(wrow) > 1 else "",
        "package_table": pkg_row or {},
        "project_name": pget("项目名称"),
        "quote_method": pget("报价方式"),
        "settlement": pget("结算方式"),
        "service_fee_payer": pget("服务费支付方式"),
        "contract_template": pget("合同模板"),
        "is_framework": pget("是否框架"),
        "business_template": cell_after(wrow, "商务评标模板"),
        "technical_template": cell_after(wrow, "技术评标模板"),
        "price_template": cell_after(wrow, "价格评标模板"),
        "weights": weights,
        "ordering_rule": ordering_rule,
        "ordering_rule_note": "" if ordering_rule else "本包未在“排序和推荐成交原则”表中单列，按一般排序规则执行",
    }


def _qualifications(ann: Optional[DocModel], proc: DocModel, package_spec: str) -> dict[str, Any]:
    doc = ann or proc
    general_lots: list[str] = []
    special_lots: list[str] = []
    current = None
    for b in doc.blocks:
        if b.kind != "p":
            continue
        t = clean(b.text)
        if re.match(r"^3\.1\b", t):
            current = "general"
            continue
        if re.match(r"^3\.2\b", t):
            current = "special"
            continue
        if re.match(r"^3\.3\b", t):
            current = None
        if current == "general":
            m = re.match(r"^[（(]\s*\d+\s*[）)]\s*(.+)$", t)
            if m:
                general_lots.append(clean(m.group(1)))
        elif current == "special" and t:
            special_lots.append(t)

    general = [{"no": i + 1, "text": t} for i, t in enumerate(general_lots)]

    # 专用资格：看公告里是否带了“需求一览表/专用资格”表格
    special_available = False
    special_rows: list[dict[str, str]] = []
    for table in doc.tables:
        for hrow in table.rows[:2]:
            htext = norm("".join(hrow))
            if "专用资格" in htext and ("分标编号" in htext or "包号" in htext):
                special_available = True
                for r in table.rows:
                    cells = [clean(c) for c in r]
                    if package_spec and any(package_spec.rsplit("/", 1)[0] in c for c in cells):
                        special_rows.append(_row_dict(table, r))
                break
        if special_available:
            break

    special_text = " ".join(special_lots)
    # 3.2 的正文可能落在下一个段落
    if not special_text:
        idxs = [i for i, b in enumerate(doc.blocks) if b.kind == "p" and b.text.startswith("3.2")]
        if idxs:
            j = idxs[0] + 1
            if j < len(doc.blocks) and doc.blocks[j].kind == "p":
                special_text = clean(doc.blocks[j].text)

    return {
        "general": general,
        "special": {
            "available": special_available,
            "text": special_text,
            "rows": special_rows,
            "note": "公告注明专用资格详见附件，但输入文件中未包含“招标需求一览表”" if not special_available else "",
        },
    }


def _parse_score_range(text: str) -> tuple[Optional[float], Optional[float]]:
    """解析“（-30-0分）/（0-3分）/（26-36分）/（1-3分）/（0分）”为 (最小, 最大)。"""
    t = clean(text)
    m = re.search(r"[（(]\s*(-?\d+(?:\.\d+)?)\s*[-—~至]\s*(-?\d+(?:\.\d+)?)\s*分\s*[）)]", t)
    if m:
        a, b = float(m.group(1)), float(m.group(2))
        return (min(a, b), max(a, b))
    m = re.search(r"[（(]\s*(-?\d+(?:\.\d+)?)\s*分\s*[）)]", t)
    if m:
        v = float(m.group(1))
        return (v, v)
    return (None, None)


def _parse_max_points(text: str) -> Optional[float]:
    return _parse_score_range(text)[1]


def _clean_criteria(s: str) -> str:
    s = clean(s).replace(" / ", "；").replace("\n", "；")
    s = re.sub(r"(；\s*){2,}", "；", s)
    s = s.replace("。；", "。").replace("：；", "：").replace("；。", "。")
    return s.strip("； ")


def _scoring_table(doc: DocModel, marker: str) -> Optional[TableData]:
    for i, b in enumerate(doc.blocks):
        if b.kind == "p" and marker in b.text:
            j = i + 1
            while j < len(doc.blocks) and doc.blocks[j].kind == "p" and not clean(doc.blocks[j].text):
                j += 1
            if j < len(doc.blocks) and doc.blocks[j].kind == "table":
                return doc.blocks[j].table
    return None


def _extract_scoring(proc: DocModel, pkg: dict[str, Any], hints: list[dict[str, str]]) -> dict[str, Any]:
    def hint_for(name: str) -> str:
        for h in hints:
            try:
                if re.search(h["match"], name):
                    return h["hint"]
            except re.error:
                if h["match"] in name:
                    return h["hint"]
        return ""

    business: list[dict[str, Any]] = []
    t = _scoring_table(proc, "FWSW01：服务类通用商务详评细则")
    if t:
        for row in t.rows[1:]:
            if len(row) < 3:
                continue
            cat, item, content = clean(row[0]), clean(row[1]), _clean_criteria(row[2])
            if not item:
                continue
            mn, mx = _parse_score_range(item)
            if mx is None:
                mn, mx = _parse_score_range(cat)
            display = item
            if "投标响应" in item:
                if "报价质量" in content:
                    display = "投标响应—报价质量"
                elif "整体情况" in content:
                    display = "投标响应—商务文件"
            business.append({
                "category": cat,
                "item": item,
                "display": display,
                "min_points": mn,
                "max_points": mx,
                "criteria": content,
                "evidence_hint": hint_for(display),
            })

    technical: list[dict[str, Any]] = []
    t = _scoring_table(proc, "JS-FWTY：服务技术详评模板（通用）")
    if t:
        for row in t.rows[1:]:
            if len(row) < 2:
                continue
            item, content = clean(row[0]), _clean_criteria(row[1])
            if not item:
                continue
            mn, mx = _parse_score_range(item)
            display = item
            if "项目团队" in item:
                if "项目负责人" in content:
                    display = "项目团队—项目负责人"
                elif "人员结构" in content:
                    display = "项目团队—人员结构"
            technical.append({
                "item": item,
                "display": display,
                "min_points": mn,
                "max_points": mx,
                "criteria": content,
                "evidence_hint": hint_for(display),
            })

    return {
        "business_template": pkg.get("business_template"),
        "technical_template": pkg.get("technical_template"),
        "business": business,
        "technical": technical,
    }


def _veto_clauses(proc: DocModel) -> list[dict[str, Any]]:
    t = find_table(proc.tables, ["目号", "否决情形", "否决事项"])
    if not t:
        return []
    out = []
    for row in t.rows[1:]:
        cells = [clean(c) for c in row]
        if len(cells) < 3 or not cells[0].isdigit():
            continue
        out.append({"no": int(cells[0]), "category": cells[1], "text": cells[2]})
    return out


def _format_checklist(proc: DocModel) -> list[dict[str, Any]]:
    t = find_table(proc.tables, ["提交方式", "投标工具上传端口"])
    if not t:
        return []
    out = []
    group = ""
    for row in t.rows:
        cells = [clean(c) for c in row]
        while len(cells) < 6:
            cells.append("")
        no, item = cells[0], cells[1]
        if no in ("序号",) or item in ("内容", "电子商务平台", "提交方式"):
            continue
        gm = re.match(r"^(价格|商务|技术)文件", item)
        if gm:
            group = gm.group(1) + "文件"
            continue
        if not item:
            continue
        out.append({
            "group": group,
            "no": no,
            "item": item,
            "platform": cells[2],
            "netdisk": cells[3],
            "format_required": cells[4],
            "port": cells[5],
        })
    return out


def _evidence_requirements(proc: DocModel, ann: Optional[DocModel]) -> list[dict[str, Any]]:
    out = []
    text = (ann.all_text() if ann else "") + "\n" + proc.all_text()

    # 信用报告
    credit_text = ""
    for b in (ann.paragraphs if ann else []):
        if "查询结果" in b.text and "查询日期" in b.text:
            credit_text = clean(b.text)
            break
    if not credit_text:
        m = re.search(r"查询日期应在[^\n]+", text)
        credit_text = clean(m.group(0)) if m else ""
    fields = []
    m = re.search(r"包含(.{0,200}?)的查询结果", (ann.all_text() if ann else ""))
    if m:
        fields = re.findall(r"[“\"]([^”\"]+)[”\"]", m.group(1))
    days = None
    m = re.search(r"首次响应截止日前\s*(\d+)\s*天内", text)
    if m:
        days = int(m.group(1))
    out.append({
        "id": "EV-CREDIT",
        "topic": "企业信用信息公示报告 / 信用中国",
        "requirement": credit_text,
        "fields": fields,
        "query_days_before_deadline": days,
    })

    # 业绩证明
    perf = ""
    m = re.search(r"业绩证明文件应提供([^。]+)", text)
    if m:
        perf = clean(m.group(0))
    out.append({"id": "EV-PERF", "topic": "业绩证明", "requirement": perf})

    # 财务
    fin = ""
    m = re.search(r"近年财务状况表应附[^。]+。", text)
    if m:
        fin = clean(m.group(0))
    out.append({"id": "EV-FIN", "topic": "财务状况", "requirement": fin})
    return out


def _section_is_separate_volume(doc: DocModel, chapter: str, title: str) -> Optional[bool]:
    """判断某章是否只是“单独成册”的占位，而不是正文已包含。

    返回 True=单独成册（未提供），False=正文包含，None=找不到章节标题。
    """
    for i, b in enumerate(doc.blocks):
        if b.kind != "p":
            continue
        t = re.sub(r"\s+", "", b.text)
        if t.startswith(chapter) and title in t and len(t) <= len(chapter + title) + 4:
            window = []
            for k in range(i + 1, min(i + 5, len(doc.blocks))):
                if doc.blocks[k].kind == "p":
                    window.append(re.sub(r"\s+", "", doc.blocks[k].text))
            joined = "".join(window)
            if "单独成册" in joined:
                return True
    return None


def _input_gaps(proc: DocModel, ann: Optional[DocModel], qual: dict[str, Any],
                tech_spec: Optional[dict[str, Any]] = None) -> list[dict[str, str]]:
    gaps = []
    if not qual["special"]["available"]:
        gaps.append({
            "item": "采购公告附件 · 招标需求一览表（含专用资格要求）",
            "reason": "公告正文写明“详见采购公告附件”，但输入文件中没有该附表。",
            "impact": "无法逐条核验本包专用资格（资质、业绩门槛、人员要求）；技术评分中的业绩项以“满足专用资格条件”为前提。",
        })
    cc = _section_is_separate_volume(proc, "第三章", "合同条款")
    if cc is not False:
        gaps.append({
            "item": "第三章 合同条款",
            "reason": "采购文件注明“单独成册”，输入文件中只有占位说明。",
            "impact": "商务偏差、合同付款/违约/知识产权等条款无法审查。",
        })
    ts = _section_is_separate_volume(proc, "第四章", "技术规范书")
    if ts is not False and not tech_spec:
        gaps.append({
            "item": "第四章 技术规范书",
            "reason": "采购文件注明“单独成册”，输入文件中只有占位说明。",
            "impact": "无法核对服务范围、人员配置、交付频次及“第四章规定的其他应提交文件”；技术册相应声明“无”无法确认。",
        })
    return gaps


# ---------------------------------------------------------------------------
# 主入口
# ---------------------------------------------------------------------------

def extract_requirements(
    procurement_path: str,
    package_spec: str,
    announcement_path: Optional[str] = None,
    hints: Optional[list[dict[str, str]]] = None,
    tech_spec_path: Optional[str] = None,
) -> dict[str, Any]:
    proc = load_docx(procurement_path)
    ann = load_docx(announcement_path) if announcement_path else None
    tech_spec = load_technical_spec(tech_spec_path) if tech_spec_path else None

    project = _project_info(proc, ann)
    package = _package_info(proc, package_spec)
    qual = _qualifications(ann, proc, package_spec)
    scoring = _extract_scoring(proc, package, hints or [])
    veto = _veto_clauses(proc)
    fmt = _format_checklist(proc)
    evidence = _evidence_requirements(proc, ann)
    gaps = _input_gaps(proc, ann, qual, tech_spec=tech_spec)

    # 授权委托书是否需要（有的项目无需提供）
    authorization_required = True
    for x in fmt:
        if "授权委托书" in x["item"]:
            if "无需提供" in x["item"] or "本项目无需提供" in x["item"]:
                authorization_required = False
            elif x["item"]:
                authorization_required = True
    project["authorization_required"] = authorization_required
    project["uncertain_special_qualification"] = not qual["special"]["available"]
    project["technical_spec_provided"] = bool(tech_spec)

    return {
        "schema_version": "1.0",
        "generated_at": _dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "source_files": {
            "procurement": procurement_path,
            "announcement": announcement_path or "",
            "technical_spec": tech_spec.get("source", "") if tech_spec else "",
        },
        "project": project,
        "package": package,
        "qualifications": qual,
        "scoring": scoring,
        "veto_clauses": veto,
        "format_checklist": fmt,
        "evidence_requirements": evidence,
        "technical_spec": tech_spec,
        "input_gaps": gaps,
        "stats": {
            "veto_count": len(veto),
            "format_item_count": len(fmt),
            "business_scoring_count": len(scoring["business"]),
            "technical_scoring_count": len(scoring["technical"]),
            "general_qualification_count": len(qual["general"]),
        },
    }


def list_packages(procurement_path: str) -> list[dict[str, str]]:
    """读取采购文件里的“报价方式”表，列出可选分标/包，供 GUI 下拉选择。"""
    proc = load_docx(procurement_path)
    table = find_table(proc.tables, ["分标编号", "报价方式", "结算方式"])
    if table is None:
        return []
    head = table.rows[0]

    def idx(name: str) -> Optional[int]:
        for i, c in enumerate(head):
            if norm(name) in norm(c):
                return i
        return None

    cols = {k: idx(k) for k in ("分标编号", "分标名称", "包号", "项目名称", "报价方式", "是否框架")}
    out = []
    seen = set()
    for row in table.rows[1:]:
        cells = [clean(c) for c in row]
        lot = cells[cols["分标编号"]] if cols["分标编号"] is not None and cols["分标编号"] < len(cells) else ""
        pkg = cells[cols["包号"]] if cols["包号"] is not None and cols["包号"] < len(cells) else ""
        if not lot or not pkg:
            continue
        spec = f"{lot}/{pkg}"
        if spec in seen:
            continue
        seen.add(spec)
        out.append({
            "spec": spec,
            "lot_no": lot,
            "lot_name": cells[cols["分标名称"]] if cols["分标名称"] is not None and cols["分标名称"] < len(cells) else "",
            "package_no": pkg,
            "project_name": cells[cols["项目名称"]] if cols["项目名称"] is not None and cols["项目名称"] < len(cells) else "",
            "quote_method": cells[cols["报价方式"]] if cols["报价方式"] is not None and cols["报价方式"] < len(cells) else "",
            "is_framework": cells[cols["是否框架"]] if cols["是否框架"] is not None and cols["是否框架"] < len(cells) else "",
        })
    return out


def save_json(obj: dict[str, Any], path: str) -> None:
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        json.dump(obj, f, ensure_ascii=False, indent=2)
