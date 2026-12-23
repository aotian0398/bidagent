# -*- coding: utf-8 -*-
"""SQLite 资产库：从 Excel 导入、查询、审计。"""
from __future__ import annotations

import datetime as _dt
import os
import sqlite3
from typing import Any

from .excel import read_workbook
from .schema import FIELD_MAP, TABLE_MAP, UNIQUE_KEYS


DDL = """
CREATE TABLE IF NOT EXISTS meta (
  key TEXT PRIMARY KEY,
  value TEXT
);
CREATE TABLE IF NOT EXISTS entities (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  name TEXT, credit_code TEXT, legal_rep TEXT, address TEXT,
  reg_capital TEXT, contact TEXT, phone TEXT, email TEXT,
  established TEXT, approval_authority TEXT, approval_no TEXT,
  entity_type TEXT, bank_account TEXT, business_scope TEXT, website TEXT,
  employee_total TEXT, technical_count TEXT,
  senior_engineer TEXT, engineer TEXT, assistant_engineer TEXT, technician TEXT,
  qualification_level TEXT, profile TEXT, notes TEXT
);
CREATE TABLE IF NOT EXISTS entity_leaders (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  name TEXT, title TEXT, age TEXT, major TEXT, notes TEXT
);
CREATE TABLE IF NOT EXISTS shareholders (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  name TEXT, amount TEXT, ratio TEXT, notes TEXT
);
CREATE TABLE IF NOT EXISTS finance (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  year TEXT, reg_capital TEXT, total_liabilities TEXT, total_assets TEXT,
  debt_ratio TEXT, current_assets TEXT, current_liabilities TEXT,
  current_ratio TEXT, quick_ratio TEXT, operating_profit TEXT, revenue TEXT,
  operating_margin TEXT, net_profit TEXT, avg_equity TEXT, roe TEXT, notes TEXT
);
CREATE TABLE IF NOT EXISTS licenses (
  record_id TEXT PRIMARY KEY, entity_name TEXT, license_name TEXT, cert_no TEXT,
  authority TEXT, valid_to TEXT, scope TEXT, file TEXT, status TEXT, notes TEXT
);
CREATE TABLE IF NOT EXISTS projects (
  project_id TEXT PRIMARY KEY, name TEXT, client TEXT, amount TEXT, scope TEXT,
  start_date TEXT, end_date TEXT, progress TEXT, staffing TEXT,
  contact TEXT, phone TEXT, source TEXT, notes TEXT
);
CREATE TABLE IF NOT EXISTS project_evidence (
  project_id TEXT PRIMARY KEY, name TEXT, contract_file TEXT, contract_status TEXT,
  invoice_file TEXT, invoice_status TEXT, verify_file TEXT, verify_status TEXT,
  acceptance_file TEXT, acceptance_status TEXT, elements_complete TEXT,
  reviewer TEXT, notes TEXT
);
CREATE TABLE IF NOT EXISTS personnel (
  person_id TEXT PRIMARY KEY, name TEXT, gender TEXT, age TEXT, education TEXT,
  work_start TEXT, work_years TEXT, title TEXT, role TEXT, social_insurance TEXT,
  availability TEXT, resume_file TEXT, source TEXT, notes TEXT
);
CREATE TABLE IF NOT EXISTS personnel_certs (
  record_id TEXT PRIMARY KEY, person_name TEXT, cert_name TEXT, level TEXT,
  cert_no TEXT, major TEXT, issuer TEXT, valid_to TEXT, file TEXT,
  status TEXT, notes TEXT
);
CREATE TABLE IF NOT EXISTS personnel_experiences (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  person_name TEXT, project_name TEXT, project_scale TEXT,
  period TEXT, role TEXT, award TEXT, notes TEXT
);
CREATE TABLE IF NOT EXISTS templates (
  record_id TEXT PRIMARY KEY, name TEXT, type TEXT, applicable_clause TEXT,
  file TEXT, updated_at TEXT, status TEXT, notes TEXT
);
"""

TABLES = [
    "entities", "entity_leaders", "shareholders", "finance",
    "licenses", "projects", "project_evidence", "personnel",
    "personnel_certs", "personnel_experiences", "templates",
]


def _s(v) -> str:
    if v is None:
        return ""
    if isinstance(v, (_dt.date, _dt.datetime)):
        return v.strftime("%Y-%m-%d")
    return str(v).strip()


def _ident(prefix: str, used: set[str], start: int = 1) -> str:
    n = start
    while True:
        v = f"{prefix}{n:03d}"
        if v not in used:
            used.add(v)
            return v
        n += 1


def connect(db_path: str) -> sqlite3.Connection:
    os.makedirs(os.path.dirname(os.path.abspath(db_path)), exist_ok=True)
    con = sqlite3.connect(db_path)
    con.row_factory = sqlite3.Row
    return con


def init_db(db_path: str, reset: bool = False) -> None:
    """初始化 SQLite。reset=True 用于 import 时按新表结构重建（Excel 是事实源）。"""
    con = connect(db_path)
    try:
        if reset:
            for t in TABLES:
                con.execute(f"DROP TABLE IF EXISTS {t}")
            con.execute("DROP TABLE IF EXISTS meta")
        con.executescript(DDL)
        con.commit()
    finally:
        con.close()


def _insert_rows(con: sqlite3.Connection, sheet: str, rows: list[dict[str, Any]]) -> list[str]:
    table = TABLE_MAP[sheet]
    fmap = FIELD_MAP[sheet]
    warnings: list[str] = []
    if not rows:
        return warnings

    # 唯一键检查
    key_cn = UNIQUE_KEYS.get(sheet)
    if key_cn:
        keys = [_s(r.get(key_cn)) for r in rows]
        dups = sorted({k for k in keys if k and keys.count(k) > 1})
        if dups:
            raise ValueError(f"[{sheet}] {key_cn} 重复：{', '.join(dups)}")

    cols = list(fmap.values())
    placeholders = ",".join("?" for _ in cols)
    sql = f"INSERT INTO {table} ({','.join(cols)}) VALUES ({placeholders})"

    for r in rows:
        vals = []
        for cn in fmap:
            v = _s(r.get(cn))
            # 证据状态推导：有文件但状态为空 => 有；两者都空 => 待核
            col = fmap[cn]
            if sheet == "业绩证据" and col.endswith("_status"):
                file_col = col.replace("_status", "_file")
                file_cn = next((k for k, v2 in fmap.items() if v2 == file_col), None)
                if not v:
                    v = "有" if file_cn and _s(r.get(file_cn)) else "待核"
            vals.append(v)
        con.execute(sql, vals)
    return warnings


def import_excel(excel_path: str, db_path: str) -> dict[str, Any]:
    """从 Excel 全量重建 SQLite。Excel 是唯一事实源。"""
    data, warnings = read_workbook(excel_path)
    init_db(db_path, reset=True)
    con = connect(db_path)
    try:
        # 主体信息
        for r in data.get("主体信息", []):
            if not _s(r.get("单位名称")):
                continue
            cols = list(FIELD_MAP["主体信息"].values())
            con.execute(
                f"INSERT INTO entities ({','.join(cols)}) VALUES ({','.join('?' for _ in cols)})",
                [_s(r.get(k)) for k in FIELD_MAP["主体信息"]],
            )

        # 单位负责人 / 股东 / 财务
        _insert_rows(con, "单位负责人", data.get("单位负责人", []))
        _insert_rows(con, "股东信息", data.get("股东信息", []))
        _insert_rows(con, "财务数据", data.get("财务数据", []))

        # 资质证照
        used: set[str] = set()
        rows = data.get("资质证照", [])
        for r in rows:
            rid = _s(r.get("记录编号"))
            if not rid:
                rid = _ident("L", used)
                r["记录编号"] = rid
            else:
                used.add(rid)
        _insert_rows(con, "资质证照", rows)

        # 业绩
        rows = data.get("业绩", [])
        used = set()
        for r in rows:
            pid = _s(r.get("项目编号"))
            if not pid:
                pid = _ident("P", used)
                r["项目编号"] = pid
            else:
                used.add(pid)
        _insert_rows(con, "业绩", rows)

        # 业绩证据：项目编号缺失时按项目名称匹配；项目名称缺失时按编号补
        proj_by_id = {_s(r.get("项目编号")): _s(r.get("项目名称")) for r in data.get("业绩", [])}
        proj_by_name = {_s(r.get("项目名称")): _s(r.get("项目编号")) for r in data.get("业绩", [])}
        rows = data.get("业绩证据", [])
        ev_used: set[str] = set()
        for r in rows:
            pid = _s(r.get("项目编号"))
            name = _s(r.get("项目名称"))
            if not pid and name:
                pid = proj_by_name.get(name, "")
            if not name and pid:
                name = proj_by_id.get(pid, "")
            if pid:
                r["项目编号"] = pid
                r["项目名称"] = name
            if not pid:
                warnings.append(f"业绩证据行缺少有效项目编号/名称（{name or '未填名称'}），后续检查会按未匹配处理")
            else:
                ev_used.add(pid)
        # 未出现在证据表中的项目补空证据行，保证联表查询完整
        for item in data.get("业绩", []):
            pid = _s(item.get("项目编号"))
            if pid and pid not in ev_used:
                rows.append({"项目编号": pid, "项目名称": _s(item.get("项目名称"))})
        _insert_rows(con, "业绩证据", rows)

        # 人员
        rows = data.get("人员", [])
        used = set()
        for r in rows:
            rid = _s(r.get("人员编号"))
            if not rid:
                rid = _ident("R", used)
                r["人员编号"] = rid
            else:
                used.add(rid)
        _insert_rows(con, "人员", rows)

        # 人员证书
        rows = data.get("人员证书", [])
        used = set()
        valid_rows = []
        for r in rows:
            name = _s(r.get("人员姓名"))
            cert = _s(r.get("证书名称"))
            if not name or not cert:
                warnings.append(f"人员证书行缺少姓名/证书名称，已跳过：{name or '?'} / {cert or '?'}")
                continue
            rid = _s(r.get("记录编号"))
            if not rid:
                rid = _ident("C", used)
                r["记录编号"] = rid
            else:
                used.add(rid)
            valid_rows.append(r)
        _insert_rows(con, "人员证书", valid_rows)

        # 人员经历
        exp_rows = []
        for r in data.get("人员经历", []):
            if not _s(r.get("人员姓名")) or not _s(r.get("项目名称")):
                warnings.append("人员经历行缺少姓名/项目名称，已跳过")
                continue
            exp_rows.append(r)
        _insert_rows(con, "人员经历", exp_rows)

        # 模板
        rows = data.get("模板库", [])
        used = set()
        for r in rows:
            rid = _s(r.get("记录编号"))
            if not rid:
                rid = _ident("T", used)
                r["记录编号"] = rid
            else:
                used.add(rid)
        _insert_rows(con, "模板库", rows)

        counts = {t: con.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0] for t in TABLES}
        meta = {
            "source_excel": os.path.abspath(excel_path),
            "imported_at": _dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            "counts": str(counts),
        }
        for k, v in meta.items():
            con.execute("INSERT INTO meta(key,value) VALUES (?,?)", (k, v))
        con.commit()
    finally:
        con.close()

    return {"counts": counts, "warnings": warnings, "db": os.path.abspath(db_path)}


# ---------------------------------------------------------------------------
# 查询与审计
# ---------------------------------------------------------------------------

def fetch_entity(db_path: str) -> dict[str, Any]:
    con = connect(db_path)
    try:
        row = con.execute("SELECT * FROM entities ORDER BY id LIMIT 1").fetchone()
        return dict(row) if row else {}
    finally:
        con.close()


def fetch_leaders(db_path: str) -> list[dict[str, Any]]:
    con = connect(db_path)
    try:
        return [dict(r) for r in con.execute("SELECT * FROM entity_leaders ORDER BY id").fetchall()]
    finally:
        con.close()


def fetch_shareholders(db_path: str) -> list[dict[str, Any]]:
    con = connect(db_path)
    try:
        return [dict(r) for r in con.execute("SELECT * FROM shareholders ORDER BY id").fetchall()]
    finally:
        con.close()


def fetch_finance(db_path: str) -> list[dict[str, Any]]:
    con = connect(db_path)
    try:
        return [dict(r) for r in con.execute("SELECT * FROM finance ORDER BY year").fetchall()]
    finally:
        con.close()


def fetch_projects_with_evidence(db_path: str) -> list[dict[str, Any]]:
    con = connect(db_path)
    try:
        rows = con.execute(
            """
            SELECT p.project_id, p.name, p.client, p.amount, p.scope, p.start_date, p.end_date,
                   p.progress, p.staffing, p.contact, p.phone, p.source, p.notes,
                   e.contract_file, e.contract_status, e.invoice_file, e.invoice_status,
                   e.verify_file, e.verify_status, e.acceptance_file, e.acceptance_status,
                   e.elements_complete, e.reviewer, e.notes AS evidence_notes
            FROM projects p LEFT JOIN project_evidence e ON e.project_id = p.project_id
            ORDER BY p.project_id
            """
        ).fetchall()
        return [dict(r) for r in rows]
    finally:
        con.close()


def fetch_personnel(db_path: str) -> list[dict[str, Any]]:
    con = connect(db_path)
    try:
        return [dict(r) for r in con.execute("SELECT * FROM personnel ORDER BY person_id").fetchall()]
    finally:
        con.close()


def fetch_certs(db_path: str) -> list[dict[str, Any]]:
    con = connect(db_path)
    try:
        return [dict(r) for r in con.execute("SELECT * FROM personnel_certs ORDER BY record_id").fetchall()]
    finally:
        con.close()


def fetch_experiences(db_path: str) -> list[dict[str, Any]]:
    con = connect(db_path)
    try:
        return [dict(r) for r in con.execute("SELECT * FROM personnel_experiences ORDER BY id").fetchall()]
    finally:
        con.close()


def fetch_licenses(db_path: str) -> list[dict[str, Any]]:
    con = connect(db_path)
    try:
        return [dict(r) for r in con.execute("SELECT * FROM licenses ORDER BY record_id").fetchall()]
    finally:
        con.close()


def counts(db_path: str) -> dict[str, int]:
    con = connect(db_path)
    try:
        out = {}
        for t in TABLES:
            try:
                out[t] = con.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0]
            except sqlite3.Error:
                out[t] = 0
        return out
    finally:
        con.close()


def evidence_missing(ev: dict[str, Any] | None) -> list[str]:
    """返回业绩证据缺项。三件套=合同、发票、发票验真；另检查要素齐全。"""
    if not ev:
        return ["合同", "发票", "发票验真", "要素齐全"]
    out = []
    for status_col, file_col, label in (
        ("contract_status", "contract_file", "合同"),
        ("invoice_status", "invoice_file", "发票"),
        ("verify_status", "verify_file", "发票验真"),
    ):
        status = _s(ev.get(status_col))
        file = _s(ev.get(file_col))
        if status != "有":
            out.append(label + (f"（{status or '未填'}）" if status else "（未填）"))
        elif not file:
            out.append(label + "（有但无文件）")
    elem = _s(ev.get("elements_complete"))
    if elem != "是":
        out.append(f"要素齐全（{elem or '未填'}）")
    return out


def _parse_date(s: str):
    s = _s(s)
    for fmt in ("%Y-%m-%d", "%Y/%m/%d", "%Y.%m.%d", "%Y%m%d"):
        try:
            return _dt.datetime.strptime(s, fmt).date()
        except ValueError:
            continue
    return None


def audit(db_path: str) -> dict[str, Any]:
    today = _dt.date.today()
    projects = fetch_projects_with_evidence(db_path)
    proj_missing = []
    complete = 0
    for p in projects:
        miss = evidence_missing(p)
        if not miss:
            complete += 1
        else:
            proj_missing.append({"project_id": p["project_id"], "name": p["name"], "missing": miss})

    personnel = fetch_personnel(db_path)
    certs = fetch_certs(db_path)
    cert_names = {_s(c.get("person_name")) for c in certs}
    missing_cert = [p["name"] for p in personnel if p.get("name") not in cert_names]

    licenses = fetch_licenses(db_path)
    lic_attention = []
    for x in licenses:
        status = _s(x.get("status"))
        d = _parse_date(x.get("valid_to"))
        if status != "有效":
            lic_attention.append({"name": x.get("license_name"), "reason": status or "未填", "valid_to": x.get("valid_to")})
        elif d and d < today:
            lic_attention.append({"name": x.get("license_name"), "reason": "已过期", "valid_to": x.get("valid_to")})
        elif d and (d - today).days <= 90:
            lic_attention.append({"name": x.get("license_name"), "reason": f"{ (d - today).days }天内到期", "valid_to": x.get("valid_to")})
        elif not d:
            lic_attention.append({"name": x.get("license_name"), "reason": "有效期待核", "valid_to": x.get("valid_to")})
    # 注意：status=有效但 valid_to 为空同样提示
    if licenses:
        known = {(x.get("license_name"), x.get("reason")) for x in lic_attention}
        for x in licenses:
            if _s(x.get("status")) == "有效" and not _parse_date(x.get("valid_to")):
                key = (x.get("license_name"), "有效期待核")
                if key not in known:
                    lic_attention.append({"name": x.get("license_name"), "reason": "有效期待核", "valid_to": ""})
                    known.add(key)

    cert_attention = []
    for c in certs:
        status = _s(c.get("status"))
        d = _parse_date(c.get("valid_to"))
        if status != "有效":
            cert_attention.append({"name": c.get("person_name"), "cert": c.get("cert_name"), "reason": status or "未填", "valid_to": c.get("valid_to")})
        elif d and d < today:
            cert_attention.append({"name": c.get("person_name"), "cert": c.get("cert_name"), "reason": "已过期", "valid_to": c.get("valid_to")})
        elif d and (d - today).days <= 90:
            cert_attention.append({"name": c.get("person_name"), "cert": c.get("cert_name"), "reason": f"{(d - today).days}天内到期", "valid_to": c.get("valid_to")})
        elif not d:
            cert_attention.append({"name": c.get("person_name"), "cert": c.get("cert_name"), "reason": "有效期待核", "valid_to": ""})

    # 证据表指向不存在的项目
    con = connect(db_path)
    try:
        orphans = [
            dict(r) for r in con.execute(
                "SELECT e.project_id, e.name FROM project_evidence e "
                "LEFT JOIN projects p ON p.project_id=e.project_id WHERE p.project_id IS NULL"
            ).fetchall()
        ]
    finally:
        con.close()

    return {
        "date": today.strftime("%Y-%m-%d"),
        "counts": counts(db_path),
        "project_evidence": {
            "total": len(projects),
            "complete": complete,
            "missing": proj_missing,
        },
        "personnel": {
            "total": len(personnel),
            "with_cert": len(cert_names),
            "missing_cert": missing_cert,
        },
        "licenses": {"total": len(licenses), "attention": lic_attention},
        "certs": {"total": len(certs), "attention": cert_attention},
        "orphan_evidence": orphans,
    }
