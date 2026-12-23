# -*- coding: utf-8 -*-
"""桌面编辑器用的本地图表/文字卡片生成（Pillow，不依赖 matplotlib）。"""
from __future__ import annotations

import io
import math
from pathlib import Path
from typing import Sequence

from PIL import Image, ImageDraw, ImageFont


_PALETTE = [
    (31, 78, 121), (46, 109, 164), (67, 137, 193), (124, 169, 205),
    (155, 194, 230), (82, 129, 163), (153, 115, 85), (191, 144, 0),
    (112, 173, 71), (255, 112, 67), (142, 124, 195),
]


def _font(size: int):
    for p in (r"C:\Windows\Fonts\msyh.ttc", r"C:\Windows\Fonts\msyhbd.ttc",
              r"C:\Windows\Fonts\simhei.ttf", r"C:\Windows\Fonts\simsun.ttc"):
        try:
            return ImageFont.truetype(p, size)
        except Exception:
            pass
    return ImageFont.load_default()


def _wrap(text: str, width: int, font) -> list[str]:
    lines: list[str] = []
    for paragraph in str(text or "").splitlines() or [""]:
        cur = ""
        for ch in paragraph:
            if ch == "\n":
                lines.append(cur)
                cur = ""
                continue
            if font.getlength(cur + ch) > width and cur:
                lines.append(cur)
                cur = ch
            else:
                cur += ch
        lines.append(cur)
    return lines or [""]


def text_card_image(text: str, width: int = 1200, padding: int = 70) -> bytes:
    """未配置图片模型时的本地方案：把文字排成一张可插入 Word 的说明卡片。"""
    body_font = _font(36)
    title_font = _font(42)
    lines = _wrap(text, width - padding * 2, body_font)
    line_h = 54
    height = max(360, padding * 2 + 70 + len(lines) * line_h)
    img = Image.new("RGB", (width, height), "white")
    d = ImageDraw.Draw(img)
    d.rounded_rectangle([24, 24, width - 24, height - 24], radius=24, outline=(31, 78, 121), width=3)
    d.text((padding, padding - 10), "文字示意图", fill=(31, 78, 121), font=title_font)
    y = padding + 80
    for line in lines:
        d.text((padding, y), line, fill=(31, 41, 55), font=body_font)
        y += line_h
    bio = io.BytesIO()
    img.save(bio, format="PNG", optimize=True)
    return bio.getvalue()


def _nice_max(v: float) -> float:
    if v <= 0:
        return 1.0
    exp = math.floor(math.log10(v))
    base = 10 ** exp
    for m in (1, 2, 2.5, 5, 10):
        if v <= m * base * 1.05:
            return m * base
    return 10 ** (exp + 1)


def _fmt(v: float) -> str:
    if abs(v - round(v)) < 1e-9:
        return str(int(round(v)))
    return f"{v:.2f}".rstrip("0").rstrip(".")


def chart_image(chart_type: str, labels: Sequence[str], values: Sequence[float],
                title: str = "") -> bytes:
    labels = [str(x) for x in labels]
    vals = [float(v) for v in values]
    if not labels or len(labels) != len(vals):
        raise ValueError("图表标签和数值数量必须一致，且不能为空")
    chart_type = (chart_type or "柱状图").strip()
    W, H = 1200, 720
    img = Image.new("RGB", (W, H), "white")
    d = ImageDraw.Draw(img)
    title_font = _font(38)
    label_font = _font(24)
    small_font = _font(20)
    d.text((60, 30), title or "数据图表", fill=(31, 78, 121), font=title_font)

    if chart_type in ("饼图", "pie", "饼状图"):
        total = sum(max(0.0, v) for v in vals)
        if total <= 0:
            raise ValueError("饼图数值必须大于 0")
        box = [120, 170, 540, 590]
        start = -90.0
        for i, v in enumerate(vals):
            sweep = 360.0 * max(0.0, v) / total
            color = _PALETTE[i % len(_PALETTE)]
            d.pieslice(box, start=start, end=start + sweep, fill=color, outline="white", width=3)
            start += sweep
        y = 190
        for i, (lab, v) in enumerate(zip(labels, vals)):
            color = _PALETTE[i % len(_PALETTE)]
            d.rectangle([620, y, 646, y + 24], fill=color)
            pct = 100.0 * max(0.0, v) / total
            d.text((662, y - 3), f"{lab}  {_fmt(v)}（{pct:.1f}%）", fill=(31, 41, 55), font=small_font)
            y += 40
            if y > H - 80:
                break
        bio = io.BytesIO(); img.save(bio, format="PNG", optimize=True); return bio.getvalue()

    left, right, top, bottom = 100, W - 60, 140, H - 100
    vmax = _nice_max(max(vals) if vals else 1)
    # 网格与 y 轴刻度
    for i in range(5):
        y = bottom - (bottom - top) * i / 4
        d.line([left, y, right, y], fill=(230, 236, 244), width=1)
        d.text((left - 12 - len(_fmt(vmax * i / 4)) * 12, y - 12), _fmt(vmax * i / 4),
               fill=(107, 114, 128), font=small_font)
    d.line([left, top, left, bottom], fill=(100, 116, 139), width=2)
    d.line([left, bottom, right, bottom], fill=(100, 116, 139), width=2)

    if chart_type in ("折线图", "line", "曲线图"):
        pts = []
        n = len(vals)
        for i, v in enumerate(vals):
            x = left + (right - left) * (i + 0.5) / max(1, n)
            y = bottom - (bottom - top) * max(0.0, v) / vmax
            pts.append((x, y))
        if len(pts) > 1:
            d.line(pts, fill=_PALETTE[0], width=4, joint="curve")
        for (x, y), v in zip(pts, vals):
            d.ellipse([x - 7, y - 7, x + 7, y + 7], fill=_PALETTE[0], outline="white", width=2)
            d.text((x - len(_fmt(v)) * 7, y - 34), _fmt(v), fill=(31, 41, 55), font=small_font)
        for i, lab in enumerate(labels):
            x = left + (right - left) * (i + 0.5) / max(1, n)
            d.text((x - label_font.getlength(lab) / 2, bottom + 16), lab, fill=(31, 41, 55), font=label_font)
    else:
        n = len(vals)
        slot = (right - left) / max(1, n)
        bw = min(92, max(20, slot * 0.56))
        for i, v in enumerate(vals):
            x = left + slot * i + (slot - bw) / 2
            y = bottom - (bottom - top) * max(0.0, v) / vmax
            d.rectangle([x, y, x + bw, bottom], fill=_PALETTE[i % len(_PALETTE)])
            d.text((x + bw / 2 - len(_fmt(v)) * 7, max(top - 4, y - 32)), _fmt(v),
                   fill=(31, 41, 55), font=small_font)
            d.text((left + slot * i + slot / 2 - label_font.getlength(labels[i]) / 2, bottom + 16),
                   labels[i], fill=(31, 41, 55), font=label_font)
    bio = io.BytesIO(); img.save(bio, format="PNG", optimize=True); return bio.getvalue()


def parse_series(text: str) -> tuple[list[str], list[float]]:
    """解析“标签,数值”或“标签<TAB>数值”，每行一项。"""
    labels: list[str] = []
    vals: list[float] = []
    for raw in str(text or "").splitlines():
        line = raw.strip()
        if not line:
            continue
        parts = [p.strip() for p in (line.split("\t") if "\t" in line else line.rsplit(",", 1))]
        if len(parts) < 2:
            parts = [p.strip() for p in line.replace("，", ",").rsplit(",", 1)]
        if len(parts) < 2:
            raise ValueError(f"图表数据格式应为“标签,数值”：{line}")
        try:
            v = float(parts[-1])
        except ValueError:
            raise ValueError(f"数值不是数字：{line}")
        labels.append(",".join(parts[:-1]).strip())
        vals.append(v)
    if not labels:
        raise ValueError("请输入图表数据")
    return labels, vals
