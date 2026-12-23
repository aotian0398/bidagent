# -*- coding: utf-8 -*-
"""技术规范书解析：支持 .docx 和 Windows 下用 Word 转换的 .doc。"""
from __future__ import annotations

import os
import re
import subprocess
import tempfile
import unicodedata
from pathlib import Path
from typing import Any, Optional

from docx import Document

_NUM_RE = re.compile(r"^\s*(\d+(?:\.\d+)*)[.、]?\s*(.*)$")


def _norm(s: str) -> str:
    s = unicodedata.normalize("NFKC", str(s or "")).lower()
    s = re.sub(r"[\s_\-—–·•（）()\[\]【】「」『』《》<>\"'“”‘’]+", "", s)
    return s


def _style_name(p) -> str:
    try:
        return str(p.style.name or "")
    except Exception:
        return ""


def _is_toc_style(style: str) -> bool:
    s = style.lower()
    return s.startswith("toc") or s in ("目录", "toc heading")


def _clean_title(s: str) -> str:
    return re.sub(r"[\s.、:：]+$", "", str(s or "").strip())


def _convert_doc_to_docx(src: Path) -> tuple[Path, tempfile.TemporaryDirectory]:
    """用最小化的 Word COM 脚本把 .doc 另存为 .docx；不执行宏。"""
    if os.name != "nt":
        raise RuntimeError("当前运行环境不是 Windows，无法调用 Word 转换 .doc；请上传 .docx 技术规范书")
    tmp = tempfile.TemporaryDirectory(prefix="bidagent-spec-")
    dst = Path(tmp.name) / "spec.docx"
    ps1 = Path(tmp.name) / "convert.ps1"
    ps1.write_text(r'''
param([string]$Src, [string]$Dst)
$ErrorActionPreference = 'Stop'
$w = $null
try {
    $w = New-Object -ComObject Word.Application
    $w.Visible = $false
    $w.DisplayAlerts = 0
    $w.AutomationSecurity = 3
    $d = $w.Documents.Open($Src, $false, $true)
    $d.SaveAs2($Dst, 16)
    $d.Close()
} finally {
    if ($w -ne $null) { $w.Quit() }
}
''', encoding="ascii")
    cmd = [
        "powershell", "-NoProfile", "-ExecutionPolicy", "Bypass",
        "-WindowStyle", "Hidden", "-File", str(ps1),
        "-Src", str(src), "-Dst", str(dst),
    ]
    kwargs: dict[str, Any] = {}
    if os.name == "nt":
        kwargs["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True,
                              encoding="utf-8", errors="replace", timeout=60, **kwargs)
    except subprocess.TimeoutExpired:
        tmp.cleanup()
        raise RuntimeError("Word 转换 .doc 超时（60秒）。文件可能损坏，或 Word 弹出了恢复/登录对话框；"
                           "请用 Word 打开并另存为 .docx 后再选择。")
    except Exception as e:
        tmp.cleanup()
        raise RuntimeError(f"调用 Word 转换 .doc 失败：{e}") from e
    if proc.returncode != 0 or not dst.exists():
        tmp.cleanup()
        msg = (proc.stderr or proc.stdout or "").strip()
        raise RuntimeError(
            "无法转换 .doc 文件。请确认已安装 Word，或用 Word 打开后另存为 .docx 再选择。"
            + (f"（Word 返回：{msg[:300]}）" if msg else "")
        )
    return dst, tmp


def load_technical_spec(path: str) -> dict[str, Any]:
    """解析技术规范书为结构化 JSON 可存对象。"""
    src = Path(path).expanduser().resolve()
    if not src.is_file():
        raise FileNotFoundError(f"技术规范书不存在：{src}")
    suffix = src.suffix.lower()
    converted = None
    tmp: Optional[tempfile.TemporaryDirectory] = None
    if suffix in (".docx", ".docm"):
        docx_path = src
    elif suffix == ".doc":
        docx_path, tmp = _convert_doc_to_docx(src)
        converted = True
    else:
        raise ValueError("技术规范书仅支持 .docx 或 .doc")

    try:
        doc = Document(str(docx_path))
    finally:
        if tmp is not None:
            tmp.cleanup()

    paras = [p for p in doc.paragraphs if (p.text or "").strip()]
    # 1) 目录用于补全“正文标题缺编号”的情况。
    toc_map: dict[str, str] = {}
    toc_entries: list[dict[str, str]] = []
    for p in paras:
        style = _style_name(p)
        if not _is_toc_style(style):
            continue
        first = (p.text or "").split("\t")[0].strip()
        m = _NUM_RE.match(first)
        if not m:
            continue
        num, title = m.group(1), _clean_title(m.group(2))
        if title and not title.isdigit():
            toc_map[_norm(title)] = num
            toc_entries.append({"number": num, "title": title})

    # 2) 判断文档是否使用 Heading 样式，决定是否启用编号文本兜底。
    styled = [p for p in paras
              if _style_name(p).lower().startswith(("heading", "标题"))]
    use_text_heads = not bool(styled)

    cover: list[str] = []
    sections: list[dict[str, Any]] = []
    current: Optional[dict[str, Any]] = None
    top_counter = 0
    for p in paras:
        style = _style_name(p)
        if _is_toc_style(style):
            continue
        text = (p.text or "").strip()
        if not text:
            continue
        is_heading = style.lower().startswith(("heading", "标题"))
        if not is_heading and use_text_heads:
            m0 = _NUM_RE.match(text)
            # 兜底识别编号标题时，排除带冒号/句号的正文句子。
            is_heading = bool(
                m0 and len(text) <= 100
                and not re.search(r"[。；;，,]$", text)
                and "：" not in text and ":" not in text
            )
        if is_heading:
            m = _NUM_RE.match(text)
            if m:
                num, title = m.group(1), _clean_title(m.group(2))
            else:
                title = _clean_title(text)
                num = toc_map.get(_norm(title), "")
                if not num and (style.lower().startswith("heading 1") or style.startswith("标题 1")):
                    top_counter += 1
                    num = str(top_counter)
            if not title:
                continue
            level = num.count(".") + 1 if num else 1
            if style.lower().startswith("heading") or style.startswith("标题"):
                try:
                    mh = re.search(r"(\d+)", style)
                    if mh:
                        level = int(mh.group(1))
                except Exception:
                    pass
            current = {"number": num, "title": title, "level": level,
                       "paragraphs": [], "tables": []}
            sections.append(current)
            continue
        if current is None:
            if text != "目录":
                cover.append(text)
        else:
            current["paragraphs"].append(text)

    # 表格：作为顶层补充，避免丢失技术参数表。
    tables: list[dict[str, Any]] = []
    for t in doc.tables:
        rows = [[(c.text or "").strip() for c in r.cells] for r in t.rows]
        if rows:
            tables.append({"rows": rows})

    title = cover[0] if cover else src.stem
    return {
        "source": str(src),
        "title": title,
        "cover": cover,
        "toc": toc_entries,
        "sections": sections,
        "tables": tables,
        "converted": bool(converted),
        "text": "\n".join((p.text or "").strip() for p in paras
                          if (p.text or "").strip() and not _is_toc_style(_style_name(p))),
    }


def find_section(spec: Optional[dict[str, Any]], number: Optional[str] = None,
                 title_contains: Optional[str] = None) -> Optional[dict[str, Any]]:
    if not spec:
        return None
    for s in spec.get("sections", []):
        if number and str(s.get("number", "")) == str(number):
            return s
    if title_contains:
        key = _norm(title_contains)
        for s in spec.get("sections", []):
            if key and key in _norm(s.get("title", "")):
                return s
    return None


def section_text(spec: Optional[dict[str, Any]], number: Optional[str] = None,
                 title_contains: Optional[str] = None) -> str:
    s = find_section(spec, number=number, title_contains=title_contains)
    return "\n".join(s.get("paragraphs", [])) if s else ""


def sections_under(spec: Optional[dict[str, Any]], prefix: str) -> list[dict[str, Any]]:
    if not spec:
        return []
    p = str(prefix).strip(".")
    out = []
    for s in spec.get("sections", []):
        n = str(s.get("number", ""))
        if n == p or n.startswith(p + "."):
            out.append(s)
    return out


def summary(spec: Optional[dict[str, Any]]) -> dict[str, Any]:
    if not spec:
        return {}
    return {
        "source": spec.get("source", ""),
        "title": spec.get("title", ""),
        "section_count": len(spec.get("sections", [])),
        "headings": [
            {"number": s.get("number", ""), "title": s.get("title", ""), "level": s.get("level", 1)}
            for s in spec.get("sections", [])
            if s.get("level", 1) <= 2
        ],
    }
