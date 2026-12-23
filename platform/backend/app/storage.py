# -*- coding: utf-8 -*-
from __future__ import annotations

import re
import sqlite3
from pathlib import Path
from typing import Optional

from .settings import projects_dir


KINDS = {
    "procurement": {"label": "采购文件", "exts": {".docx"}},
    "announcement": {"label": "采购公告", "exts": {".docx"}},
    "tech_spec": {"label": "技术规范书", "exts": {".docx", ".doc"}},
    "asset_db": {"label": "资产库数据库", "exts": {".db", ".sqlite", ".sqlite3"}},
}


def safe_filename(name: str) -> str:
    name = Path(str(name or "file")).name
    name = re.sub(r'[\\/:*?"<>|\r\n]+', "_", name).strip()
    return name[:160] or "file"


def project_dir(project_id: int) -> Path:
    p = projects_dir() / str(project_id)
    p.mkdir(parents=True, exist_ok=True)
    return p


def project_out_dir(project_id: int) -> Path:
    p = project_dir(project_id) / "out"
    p.mkdir(parents=True, exist_ok=True)
    return p


def reviewed_out_dir(project_id: int) -> Path:
    p = project_out_dir(project_id) / "reviewed"
    p.mkdir(parents=True, exist_ok=True)
    return p


def user_style_dir(user_id: int) -> Path:
    p = projects_dir().parent / "users" / str(user_id) / "style"
    p.mkdir(parents=True, exist_ok=True)
    return p


def upload_path(project_id: int, kind: str, original_name: str) -> Path:
    meta = KINDS.get(kind)
    if not meta:
        raise ValueError("不支持的文件类型")
    suffix = Path(original_name).suffix.lower()
    if suffix not in meta["exts"]:
        raise ValueError(f"{meta['label']}仅支持：{'、'.join(sorted(meta['exts']))}")
    d = project_dir(project_id) / "uploads"
    d.mkdir(parents=True, exist_ok=True)
    return d / f"{kind}{suffix}"


def validate_asset_db(path: str | Path) -> tuple[bool, str]:
    p = Path(path)
    if not p.is_file():
        return False, "资产库文件不存在"
    try:
        con = sqlite3.connect(str(p), timeout=10)
        try:
            names = {r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()}
            required = {"entities", "projects", "personnel", "personnel_certs", "licenses"}
            missing = required - names
            if missing:
                return False, "不是有效的 BidAgent 资产库，缺少表：" + "、".join(sorted(missing))
        finally:
            con.close()
    except Exception as e:
        return False, f"资产库无法打开：{e}"
    return True, ""
