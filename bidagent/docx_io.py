# -*- coding: utf-8 -*-
"""Word 文档读取：按文档顺序输出段落/表格，并统计图片与内嵌媒体体积。

只依赖 python-docx；不安装额外库。读取只做文本与结构抽取，
扫描件（图片）内容不在这里识别，报告里统一列入“人工核验”。
"""
from __future__ import annotations

import os
import re
import zipfile
from dataclasses import dataclass, field
from typing import Iterable, Optional

from docx import Document
from docx.oxml.ns import qn
from docx.table import Table
from docx.text.paragraph import Paragraph


@dataclass
class TableData:
    rows: list[list[str]]

    @property
    def header(self) -> list[str]:
        return self.rows[0] if self.rows else []

    def text(self, sep: str = " | ") -> str:
        return "\n".join(sep.join(r) for r in self.rows if any(c for c in r))


@dataclass
class Block:
    kind: str                       # "p" | "table"
    text: str = ""
    style: str = ""
    table: Optional[TableData] = None
    images: int = 0


@dataclass
class DocModel:
    path: str
    blocks: list[Block]
    _full_text: Optional[str] = field(default=None, repr=False)

    # ---------- 便捷访问 ----------
    @property
    def paragraphs(self) -> list[Block]:
        return [b for b in self.blocks if b.kind == "p"]

    @property
    def tables(self) -> list[TableData]:
        return [b.table for b in self.blocks if b.kind == "table" and b.table is not None]

    def full_text(self, sep: str = "\n") -> str:
        if self._full_text is None:
            parts = [b.text for b in self.blocks if b.kind == "p" and b.text]
            self._full_text = sep.join(parts)
        return self._full_text

    def tables_text(self, sep: str = "\n") -> str:
        return sep.join(t.text() for t in self.tables)

    def all_text(self, sep: str = "\n") -> str:
        """段落 + 表格全文，用于关键字/正则抽取（表格里常有关键约束）。"""
        parts = []
        for b in self.blocks:
            if b.kind == "p" and b.text:
                parts.append(b.text)
            elif b.kind == "table" and b.table is not None:
                parts.append(b.table.text())
        return sep.join(parts)

    # ---------- 统计 ----------
    def image_sections(self) -> list[dict]:
        """每张图片归到它最近的前一段文字，返回 [{section, images}]。"""
        out: list[dict] = []
        cur = "(文首)"
        for b in self.blocks:
            if b.kind == "p" and b.text:
                cur = b.text[:80]
            if b.images:
                out.append({"section": cur, "images": b.images})
        return out

    def stats(self) -> dict:
        images = sum(b.images for b in self.blocks)
        size = os.path.getsize(self.path)
        media_files = 0
        media_bytes = 0
        pages = None
        try:
            with zipfile.ZipFile(self.path) as z:
                media = [i for i in z.namelist() if i.startswith("word/media/")]
                media_files = len(media)
                media_bytes = sum(z.getinfo(i).file_size for i in media)
                try:
                    xml = z.read("docProps/app.xml").decode("utf-8", "ignore")
                    m = re.search(r"<Pages>(\d+)</Pages>", xml)
                    if m:
                        pages = int(m.group(1))
                except KeyError:
                    pass
        except Exception:
            pass
        return {
            "bytes": size,
            "mb": round(size / 1048576, 1),
            "images": images,
            "media_files": media_files,
            "media_mb": round(media_bytes / 1048576, 1),
            "pages": pages,
        }


# ---------- 解析 ----------

def _cell_text(cell) -> str:
    parts = []
    for p in cell.paragraphs:
        t = p.text.strip()
        if t:
            parts.append(t)
    return " / ".join(parts)


def _iter_blocks(doc):
    body = doc.element.body
    for child in body.iterchildren():
        if child.tag == qn("w:p"):
            yield Paragraph(child, doc)
        elif child.tag == qn("w:tbl"):
            yield Table(child, doc)


def _count_images(element) -> int:
    return len(element.findall(".//" + qn("w:drawing"))) + len(
        element.findall(".//" + qn("w:pict"))
    )


def load_docx(path: str) -> DocModel:
    """读取 .docx，得到按顺序排列的段落与表格。"""
    if not os.path.exists(path):
        raise FileNotFoundError(path)
    doc = Document(path)
    blocks: list[Block] = []
    for item in _iter_blocks(doc):
        if isinstance(item, Paragraph):
            style = item.style.name if item.style is not None else ""
            blocks.append(
                Block(
                    kind="p",
                    text=item.text.strip(),
                    style=style or "",
                    images=_count_images(item._p),
                )
            )
        else:
            rows: list[list[str]] = []
            for row in item.rows:
                cells = []
                seen = set()
                for c in row.cells:
                    if id(c._tc) in seen:
                        continue
                    seen.add(id(c._tc))
                    cells.append(_cell_text(c))
                if any(cell.strip() for cell in cells):
                    rows.append(cells)
            blocks.append(
                Block(
                    kind="table",
                    table=TableData(rows=rows),
                    images=_count_images(item._tbl),
                )
            )
    return DocModel(path=path, blocks=blocks)


# ---------- 文本工具 ----------

def norm(s: str) -> str:
    """比较用：去空白、统一全半角斜杠/括号、统一“应答/投标/响应”。"""
    if not s:
        return ""
    s = re.sub(r"\s+", "", s)
    trans = str.maketrans({
        "（": "(", "）": ")", "：": ":", "，": ",", "；": ";",
        "／": "/", "—": "-", "–": "-", "~": "-",
    })
    s = s.translate(trans)
    s = s.replace("应答", "响应").replace("投标", "响应")
    return s


def contains_any(text: str, words: Iterable[str]) -> bool:
    n = norm(text)
    return any(norm(w) in n for w in words if w)


def find_blocks(blocks: list[Block], pattern: str, kind: str = "p") -> list[Block]:
    rx = re.compile(pattern)
    return [b for b in blocks if b.kind == kind and rx.search(b.text)]


def find_table(
    tables: list[TableData],
    required: Iterable[str],
    header_rows: int = 2,
) -> Optional[TableData]:
    """找到表头包含全部 required 关键词的表。只检查前 header_rows 行。"""
    need = [norm(x) for x in required]
    for t in tables:
        for row in t.rows[:header_rows]:
            joined = norm("".join(row))
            if all(x in joined for x in need):
                return t
    return None
