# -*- coding: utf-8 -*-
from __future__ import annotations

import re
import shutil
import sqlite3
import zipfile
from pathlib import Path, PurePosixPath
from typing import Optional

from .settings import projects_dir


KINDS = {
    "procurement": {"label": "采购文件", "exts": {".docx"}},
    "announcement": {"label": "采购公告", "exts": {".docx"}},
    "tech_spec": {"label": "技术规范书", "exts": {".docx", ".doc"}},
    "asset_db": {"label": "资产库数据库", "exts": {".db", ".sqlite", ".sqlite3"}},
    "bid_business": {"label": "商务投标文件", "exts": {".docx"}},
    "bid_technical": {"label": "技术投标文件", "exts": {".docx"}},
    "asset_zip": {"label": "资产图片目录", "exts": {".zip"}},
}

ASSET_EXTS = {".png", ".jpg", ".jpeg", ".bmp", ".gif", ".webp", ".tif", ".tiff", ".pdf"}
MAX_ASSET_FILES = 5000
MAX_ASSET_BYTES = 1024 * 1024 * 1024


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


def asset_root_dir(project_id: int) -> Path:
    p = project_dir(project_id) / "asset_root"
    p.mkdir(parents=True, exist_ok=True)
    return p


def extract_asset_zip(zip_path: str | Path, dest_dir: str | Path) -> int:
    """安全解压资产图片/PDF  ZIP，保留子目录，拒绝路径穿越和超额文件。"""
    dest = Path(dest_dir)
    tmp = dest.with_name(dest.name + ".tmp")
    if tmp.exists():
        shutil.rmtree(tmp, ignore_errors=True)
    tmp.mkdir(parents=True, exist_ok=True)
    count = 0
    total = 0
    try:
        with zipfile.ZipFile(zip_path) as zf:
            infos = [i for i in zf.infolist() if not i.is_dir()]
            if len(infos) > MAX_ASSET_FILES:
                raise ValueError(f"压缩包文件数超过 {MAX_ASSET_FILES} 个")
            for info in infos:
                total += int(info.file_size or 0)
                if total > MAX_ASSET_BYTES:
                    raise ValueError("压缩包解压后超过 1GB 限制")
                name = (info.filename or "").replace("\\", "/")
                if not name or name.startswith("/") or re.match(r"^[A-Za-z]:/", name):
                    raise ValueError("压缩包包含非法绝对路径")
                p = PurePosixPath(name)
                if any(part == ".." for part in p.parts):
                    raise ValueError("压缩包包含路径穿越条目")
                if "__MACOSX" in p.parts or any(part.startswith(".") for part in p.parts):
                    continue
                if p.suffix.lower() not in ASSET_EXTS:
                    continue
                target = tmp / Path(*p.parts)
                target.parent.mkdir(parents=True, exist_ok=True)
                with zf.open(info) as src, open(target, "wb") as dst:
                    shutil.copyfileobj(src, dst)
                count += 1
        if count == 0:
            raise ValueError("压缩包中没有可用的图片或 PDF")
        if dest.exists():
            shutil.rmtree(dest, ignore_errors=True)
        tmp.rename(dest)
        return count
    except Exception:
        shutil.rmtree(tmp, ignore_errors=True)
        raise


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
