# -*- coding: utf-8 -*-
"""桌面版 Word 结构化预览编辑：读取目录/段落/表格/图片，并回写原 Word。

导出策略：从原 .docx 重新打开，按块原位修改；未修改的块保持原始格式，
页眉页脚、封面、样式、分节和目录域尽量保留。修改过的段落/表格重建其内容。
"""
from __future__ import annotations

import copy
import io
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Optional

from docx import Document
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Cm
from docx.table import Table
from docx.text.paragraph import Paragraph

try:
    from PIL import Image
except Exception:  # pragma: no cover
    Image = None


@dataclass
class ImageData:
    data: bytes
    ext: str = ".png"
    width_cm: float = 0.0
    height_cm: float = 0.0
    px_width: int = 0
    px_height: int = 0


@dataclass
class EditorBlock:
    id: int
    kind: str                       # heading | paragraph | table | image
    level: int = 0
    text: str = ""
    images: list[ImageData] = field(default_factory=list)
    rows: list[list[str]] = field(default_factory=list)
    orig_index: Optional[int] = None
    orig_kind: str = ""
    orig_text: str = ""
    orig_rows: list[list[str]] = field(default_factory=list)
    orig_image_count: int = 0
    table_style: str = ""


@dataclass
class EditorModel:
    path: str
    blocks: list[EditorBlock]


def _heading_level(style_name: str) -> int:
    s = (style_name or "").strip().lower()
    m = re.match(r"(?:heading|标题)\s*(\d+)", s)
    if m:
        try:
            return max(1, min(9, int(m.group(1))))
        except ValueError:
            pass
    return 0


def _iter_body_blocks(doc):
    body = doc.element.body
    for idx, child in enumerate(body.iterchildren()):
        if child.tag == qn("w:sectPr"):
            continue
        if child.tag == qn("w:p"):
            yield idx, child, "paragraph"
        elif child.tag == qn("w:tbl"):
            yield idx, child, "table"


def _image_size(blob: bytes) -> tuple[int, int]:
    if Image is None:
        return 0, 0
    try:
        with Image.open(io.BytesIO(blob)) as im:
            return im.size
    except Exception:
        return 0, 0


def _extract_images(element, doc) -> list[ImageData]:
    out: list[ImageData] = []
    for drawing in element.findall(".//" + qn("w:drawing")):
        blips = drawing.findall(".//" + qn("a:blip"))
        if not blips:
            continue
        ext_el = drawing.find(".//" + qn("wp:extent"))
        width_cm = height_cm = 0.0
        if ext_el is not None:
            try:
                width_cm = int(ext_el.get("cx")) / 360000.0
                height_cm = int(ext_el.get("cy")) / 360000.0
            except Exception:
                pass
        for blip in blips:
            rid = blip.get(qn("r:embed"))
            if not rid:
                continue
            part = doc.part.related_parts.get(rid)
            if part is None:
                continue
            try:
                blob = bytes(part.blob)
            except Exception:
                continue
            if not blob:
                continue
            suffix = Path(str(getattr(part, "partname", ""))).suffix.lower()
            if suffix not in (".png", ".jpg", ".jpeg", ".gif", ".bmp", ".tif", ".tiff", ".webp"):
                suffix = ".png"
            px_w, px_h = _image_size(blob)
            out.append(ImageData(blob, suffix, width_cm, height_cm, px_w, px_h))
    return out


def _table_rows(table: Table) -> list[list[str]]:
    rows: list[list[str]] = []
    for row in table.rows:
        cells = []
        seen = set()
        for cell in row.cells:
            if id(cell._tc) in seen:
                continue
            seen.add(id(cell._tc))
            cells.append(re.sub(r"\s*\n+\s*", " / ", cell.text.strip()))
        if any(c.strip() for c in cells):
            rows.append(cells)
    return rows


def load_document(path: str) -> EditorModel:
    doc = Document(path)
    blocks: list[EditorBlock] = []
    next_id = 1
    for idx, el, kind in _iter_body_blocks(doc):
        if kind == "paragraph":
            p = Paragraph(el, doc)
            style = p.style.name if p.style is not None else ""
            level = _heading_level(style)
            text = p.text or ""
            images = _extract_images(el, doc)
            blocks.append(EditorBlock(
                id=next_id, kind="heading" if level else "paragraph", level=level,
                text=text, images=images, orig_index=idx, orig_kind="paragraph",
                orig_text=text, orig_image_count=len(images),
            ))
        else:
            t = Table(el, doc)
            rows = _table_rows(t)
            try:
                style = t.style.name if t.style is not None else ""
            except Exception:
                style = ""
            blocks.append(EditorBlock(
                id=next_id, kind="table", rows=rows, orig_index=idx, orig_kind="table",
                orig_rows=copy.deepcopy(rows), table_style=style,
            ))
        next_id += 1
    return EditorModel(path=str(path), blocks=blocks)


def _max_cols(rows: list[list[str]]) -> int:
    return max((len(r) for r in rows), default=0) or 1


def _add_picture(run, img: ImageData) -> None:
    if not img.data:
        return
    width = Cm(img.width_cm) if img.width_cm and img.width_cm > 0.2 else Cm(14.0)
    # 高度过大时按最大 19cm 等比缩减
    if img.width_cm and img.height_cm and img.height_cm > 19.0:
        ratio = 19.0 / img.height_cm
        width = Cm(img.width_cm * ratio)
    try:
        run.add_picture(io.BytesIO(img.data), width=width)
    except Exception:
        pass


def _clear_paragraph(p: Paragraph) -> None:
    for child in list(p._p):
        if child.tag != qn("w:pPr"):
            p._p.remove(child)


def _rebuild_paragraph(el, doc, text: str, images: list[ImageData]) -> None:
    p = Paragraph(el, doc)
    _clear_paragraph(p)
    if text:
        p.add_run(text)
    for img in images:
        _add_picture(p.add_run(), img)


def _fill_table(table: Table, rows: list[list[str]]) -> None:
    ncols = _max_cols(rows)
    while len(table.rows) < len(rows):
        table.add_row()
    while len(table.rows) > max(1, len(rows)):
        tbl = table._tbl
        tr = tbl.tr_lst[-1]
        tbl.remove(tr)
    while len(table.columns) < ncols:
        table.add_column(Cm(2.5))
    for r_i, row in enumerate(rows):
        for c_i in range(ncols):
            value = str(row[c_i]) if c_i < len(row) else ""
            try:
                table.cell(r_i, c_i).text = value
            except Exception:
                pass


def _new_table(doc, rows: list[list[str]], style: str = ""):
    ncols = _max_cols(rows)
    table = doc.add_table(rows=max(1, len(rows)), cols=ncols)
    try:
        table.style = style or "Table Grid"
    except Exception:
        try:
            table.style = "Table Grid"
        except Exception:
            pass
    _fill_table(table, rows)
    return table


def _insert_before(el, target) -> None:
    if target is None:
        return
    target.addprevious(el)


def _new_paragraph_element(doc, text: str, images: list[ImageData], heading_level: int = 0):
    if heading_level:
        p = doc.add_heading("", level=heading_level)
    else:
        p = doc.add_paragraph()
    if text:
        p.add_run(text)
    for img in images:
        _add_picture(p.add_run(), img)
    if images and not text:
        p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    return p._p


def _set_update_fields(doc) -> None:
    try:
        settings = doc.settings.element
        node = settings.find(qn("w:updateFields"))
        if node is None:
            node = OxmlElement("w:updateFields")
            settings.append(node)
        node.set(qn("w:val"), "true")
    except Exception:
        pass


def export_document(model_path: str, blocks: list[EditorBlock], out_path: str) -> str:
    """把编辑器当前内容写回 Word。

    blocks 的顺序就是导出顺序；orig_index 指向原文档正文块序号。
    """
    doc = Document(model_path)
    body = doc.element.body
    sect_pr = body.find(qn("w:sectPr"))
    orig_children = [ch for ch in body.iterchildren() if ch.tag != qn("w:sectPr")]

    # 预计算每个块之后最近的原始块元素，供新插入块定位
    next_orig: dict[int, Any] = {}
    nxt = None
    for b in reversed(blocks):
        next_orig[b.id] = nxt
        if b.orig_index is not None and 0 <= b.orig_index < len(orig_children):
            nxt = orig_children[b.orig_index]

    for b in blocks:
        if b.orig_index is not None and 0 <= b.orig_index < len(orig_children):
            el = orig_children[b.orig_index]
            if b.orig_kind == "table":
                rows = b.rows if b.rows else [[]]
                if rows != b.orig_rows:
                    if len(rows) == len(b.orig_rows) and all(
                        len(r) == len(orow) for r, orow in zip(rows, b.orig_rows)
                    ):
                        try:
                            _fill_table(Table(el, doc), rows)
                        except Exception:
                            pass
                    else:
                        try:
                            new_tbl = _new_table(doc, rows, b.table_style)
                            el.addprevious(new_tbl._tbl)
                            el.getparent().remove(el)
                        except Exception:
                            pass
            else:
                images = list(b.images or [])
                unchanged = (b.text == b.orig_text and len(images) == b.orig_image_count)
                if not unchanged:
                    _rebuild_paragraph(el, doc, b.text, images)
        else:
            target = next_orig.get(b.id)
            if target is None:
                target = sect_pr
            try:
                if b.kind == "table":
                    el = _new_table(doc, b.rows if b.rows else [[]], b.table_style)._tbl
                    _insert_before(el, target)
                elif b.kind == "image" or (b.images and b.kind == "paragraph" and not b.text):
                    el = _new_paragraph_element(doc, b.text, b.images)
                    _insert_before(el, target)
                elif b.kind == "heading":
                    el = _new_paragraph_element(doc, b.text, b.images, heading_level=max(1, b.level or 1))
                    _insert_before(el, target)
                else:
                    el = _new_paragraph_element(doc, b.text, b.images)
                    _insert_before(el, target)
            except Exception:
                continue

    _set_update_fields(doc)
    Path(out_path).parent.mkdir(parents=True, exist_ok=True)
    doc.save(out_path)
    return out_path


def block_plain_text(block: EditorBlock) -> str:
    if block.kind == "table":
        return "\n".join("\t".join(r) for r in block.rows)
    return block.text
