# -*- coding: utf-8 -*-
"""Excel 模板与读写。"""
from __future__ import annotations

import datetime as _dt
import os
from typing import Any

from openpyxl import Workbook, load_workbook
from openpyxl.formatting.rule import CellIsRule
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.datavalidation import DataValidation

from .schema import (
    FIELD_MAP,
    INSTRUCTIONS,
    SHEET_ORDER,
    TEXT_COLUMNS,
    VALIDATIONS,
    WIDTHS,
)

HEADER_FILL = PatternFill("solid", fgColor="1F4E79")
HEADER_FONT = Font(name="微软雅黑", bold=True, color="FFFFFF", size=10)
BODY_FONT = Font(name="微软雅黑", size=10)
TITLE_FONT = Font(name="微软雅黑", bold=True, size=16, color="1F4E79")
NOTE_FONT = Font(name="微软雅黑", size=10, color="404040")
THIN = Side(style="thin", color="BFBFBF")
BORDER = Border(left=THIN, right=THIN, top=THIN, bottom=THIN)
WRAP = Alignment(vertical="top", wrap_text=True)
CENTER = Alignment(horizontal="center", vertical="center", wrap_text=True)

STATUS_FILLS = {
    "有": "E2EFDA", "有效": "E2EFDA", "是": "E2EFDA", "已完成": "E2EFDA", "可用": "E2EFDA",
    "待核": "FFF2CC",
    "无": "FCE4D6", "过期": "FCE4D6", "否": "FCE4D6", "未开始": "FCE4D6", "停用": "FCE4D6",
    "实施中": "DDEBF7",
}


def _today() -> str:
    return _dt.date.today().strftime("%Y-%m-%d")


def _add_instruction_sheet(wb: Workbook) -> None:
    ws = wb.create_sheet("说明")
    ws.sheet_view.showGridLines = False
    ws.column_dimensions["A"].width = 18
    ws.column_dimensions["B"].width = 110
    ws["A1"] = "投标资产库（团队内部版）"
    ws["A1"].font = TITLE_FONT
    ws.merge_cells("A1:B1")
    ws["A2"] = f"版本 {_today()} · Excel 维护 / SQLite 查询"
    ws["A2"].font = NOTE_FONT
    ws.merge_cells("A2:B2")
    row = 4
    for k, v in INSTRUCTIONS:
        ws.cell(row=row, column=1, value=k).font = Font(name="微软雅黑", bold=True, size=10)
        ws.cell(row=row, column=1).alignment = WRAP
        c = ws.cell(row=row, column=2, value=v)
        c.font = BODY_FONT
        c.alignment = WRAP
        ws.row_dimensions[row].height = max(22, 16 * (v.count("\n") + 1))
        row += 1
    # 状态图例
    row += 1
    ws.cell(row=row, column=1, value="状态约定").font = Font(name="微软雅黑", bold=True, size=10)
    ws.cell(row=row, column=2, value="有/有效/是 = 材料已确认存在；无/过期/否 = 已确认缺失/失效；待核 = 尚未核对。").font = BODY_FONT
    row += 1
    for word in ("有/有效/是", "待核", "无/过期/否"):
        color = STATUS_FILLS.get(word.split("/")[0], "FFFFFF")
        ws.cell(row=row, column=2, value=word).fill = PatternFill("solid", fgColor=color)
        row += 1


def _add_data_validation(ws, sheet: str) -> None:
    validations = VALIDATIONS.get(sheet, {})
    headers = list(FIELD_MAP[sheet].keys())
    for col_name, values in validations.items():
        if col_name not in headers:
            continue
        col_idx = headers.index(col_name) + 1
        formula = '"' + ",".join(values) + '"'
        dv = DataValidation(type="list", formula1=formula, allow_blank=True)
        dv.error = "请从下拉列表选择"
        dv.errorTitle = "取值不在允许范围"
        dv.prompt = " / ".join(values)
        dv.promptTitle = col_name
        ws.add_data_validation(dv)
        letter = get_column_letter(col_idx)
        dv.add(f"{letter}2:{letter}500")

    # 状态单元格配色
    for col_name in validations:
        if col_name not in headers:
            continue
        letter = get_column_letter(headers.index(col_name) + 1)
        for value, color in STATUS_FILLS.items():
            ws.conditional_formatting.add(
                f"{letter}2:{letter}500",
                CellIsRule(operator="equal", formula=[f'"{value}"'], fill=PatternFill("solid", fgColor=color)),
            )


def write_workbook(path: str, data: dict[str, list[dict[str, Any]]] | None = None) -> None:
    """生成模板或带数据的资产库工作簿。data 的 key 为 sheet 名，行 dict 的 key 为中文表头。"""
    data = data or {}
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    wb = Workbook()
    wb.remove(wb.active)
    _add_instruction_sheet(wb)

    for sheet in SHEET_ORDER:
        if sheet == "说明":
            continue
        headers = list(FIELD_MAP[sheet].keys())
        ws = wb.create_sheet(sheet)
        ws.freeze_panes = "A2"
        for i, h in enumerate(headers, 1):
            c = ws.cell(row=1, column=i, value=h)
            c.fill = HEADER_FILL
            c.font = HEADER_FONT
            c.alignment = CENTER
            c.border = BORDER
        ws.row_dimensions[1].height = 30
        for i, w in enumerate(WIDTHS.get(sheet, [18] * len(headers)), 1):
            ws.column_dimensions[get_column_letter(i)].width = w

        rows = data.get(sheet, [])
        for r_i, row in enumerate(rows, 2):
            for c_i, h in enumerate(headers, 1):
                v = row.get(h, "")
                c = ws.cell(row=r_i, column=c_i, value=v)
                c.font = BODY_FONT
                c.border = BORDER
                c.alignment = WRAP
                if h in TEXT_COLUMNS.get(sheet, []):
                    c.number_format = "@"
        last_row = max(2, len(rows) + 1)
        ws.auto_filter.ref = f"A1:{get_column_letter(len(headers))}{last_row}"
        _add_data_validation(ws, sheet)

    wb.save(path)


def read_workbook(path: str) -> tuple[dict[str, list[dict[str, Any]]], list[str]]:
    """读取资产库；返回 {sheet: [ {中文表头: 值} ]} 与告警。"""
    if not os.path.exists(path):
        raise FileNotFoundError(path)
    wb = load_workbook(path, data_only=True)
    out: dict[str, list[dict[str, Any]]] = {}
    warnings: list[str] = []
    for sheet in SHEET_ORDER:
        if sheet == "说明":
            continue
        if sheet not in wb.sheetnames:
            raise ValueError(f"Excel 缺少工作表：{sheet}")
        ws = wb[sheet]
        headers = [str(c.value).strip() if c.value is not None else "" for c in ws[1]]
        expected = list(FIELD_MAP[sheet].keys())
        missing = [h for h in expected if h not in headers]
        if missing:
            raise ValueError(f"[{sheet}] 缺少列：{', '.join(missing)}")
        extra = [h for h in headers if h and h not in expected]
        if extra:
            warnings.append(f"[{sheet}] 有未识别列（已忽略）：{', '.join(extra)}")
        idx = {h: headers.index(h) for h in expected}
        rows: list[dict[str, Any]] = []
        for row in ws.iter_rows(min_row=2, values_only=True):
            if all(v is None or str(v).strip() == "" for v in row):
                continue
            item = {}
            for h in expected:
                v = row[idx[h]] if idx[h] < len(row) else None
                if isinstance(v, (_dt.datetime, _dt.date)):
                    v = v.strftime("%Y-%m-%d")
                if isinstance(v, str):
                    v = v.strip()
                item[h] = v if v is not None else ""
            rows.append(item)
        out[sheet] = rows
    return out, warnings
