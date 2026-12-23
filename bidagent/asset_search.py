# -*- coding: utf-8 -*-
"""按用户指定的资产目录查找证照/报告/支撑材料图片。"""
from __future__ import annotations

import re
import unicodedata
from pathlib import Path
from typing import Iterable


IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".bmp", ".gif", ".tif", ".tiff", ".webp"}
DOC_EXTS = {".pdf"}


def norm_name(s: str) -> str:
    s = unicodedata.normalize("NFKC", str(s or "")).lower()
    s = re.sub(r"[\s_\-—–·•（）()\[\]【】「」『』《》<>\"'“”‘’]+", "", s)
    return s


class AssetFinder:
    def __init__(self, root: str | None):
        self.root = Path(root).expanduser().resolve() if root else None
        self._files: list[Path] | None = None

    @property
    def available(self) -> bool:
        return bool(self.root and self.root.is_dir())

    def _index(self) -> list[Path]:
        if self._files is None:
            self._files = []
            if self.available:
                for p in self.root.rglob("*"):
                    try:
                        if p.is_file() and not p.name.startswith("~$"):
                            self._files.append(p)
                    except OSError:
                        continue
            self._files.sort(key=lambda p: str(p).lower())
        return self._files

    def find(self, keywords: Iterable[str], year: str | None = None,
             exclude: set[Path] | None = None, limit: int = 8,
             images_only: bool = False) -> list[Path]:
        if not self.available:
            return []
        keys = [norm_name(k) for k in keywords if norm_name(k)]
        if not keys:
            return []
        exclude = exclude or set()
        rows = []
        for p in self._index():
            if p in exclude:
                continue
            if images_only and p.suffix.lower() not in IMAGE_EXTS:
                continue
            text = norm_name(str(p.relative_to(self.root)))
            if year and str(year) not in text:
                continue
            score = 0
            matched = 0
            for k in keys:
                if k and k in text:
                    matched += 1
                    score += 10 + len(k)
            if matched:
                rows.append((score, len(p.name), str(p).lower(), p))
        rows.sort(key=lambda x: (-x[0], x[1], x[2]))
        return [x[3] for x in rows[:limit]]

    def find_images(self, keywords: Iterable[str], year: str | None = None,
                    exclude: set[Path] | None = None, limit: int = 8) -> list[Path]:
        return self.find(keywords, year=year, exclude=exclude, limit=limit, images_only=True)

    def find_pdfs(self, keywords: Iterable[str], year: str | None = None,
                  exclude: set[Path] | None = None, limit: int = 8) -> list[Path]:
        keys = [norm_name(k) for k in keywords if norm_name(k)]
        exclude = exclude or set()
        out = []
        for p in self._index():
            if p.suffix.lower() not in DOC_EXTS or p in exclude:
                continue
            text = norm_name(str(p.relative_to(self.root)))
            if year and str(year) not in text:
                continue
            if any(k in text for k in keys):
                out.append(p)
        out.sort(key=lambda p: str(p).lower())
        return out[:limit]
