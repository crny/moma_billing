"""DEV-17 工作簿生成框架：样式基线、排序、冻结、筛选与原子写出。"""
from __future__ import annotations

from pathlib import Path
from typing import List

from openpyxl import Workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter

from moma_billing.common.excel_utils import atomic_save
from moma_billing.models import SheetData

HEADER_FILL = PatternFill("solid", fgColor="FF0070C0")
HEADER_FONT = Font(name="宋体", size=11, bold=True, color="FFFFFFFF")
BODY_FONT = Font(name="宋体", size=10, bold=False, color="FF212121")
TOTAL_FILL = PatternFill("solid", fgColor="FFE8EEF5")
TOTAL_FONT = Font(name="宋体", size=10, bold=True, color="FF212121")
THIN = Side(style="thin", color="FFB0B8C4")
BORDER = Border(left=THIN, right=THIN, top=THIN, bottom=THIN)
MONEY_FMT = r"\¥#,##0.00"
TOKEN_FMT = "#,##0"


def new_workbook() -> Workbook:
    wb = Workbook()
    wb.remove(wb.active)
    return wb


def add_sheet(wb: Workbook, data: SheetData, config: dict | None = None) -> None:
    ws = wb.create_sheet(title=data.name[:31])
    if data.header_rows >= 2:
        for row in data.headers:
            ws.append(row)
    else:
        ws.append(data.headers)
    for row in data.rows:
        ws.append(row)
    for rng in data.merged_ranges:
        ws.merge_cells(rng)

    header_rows = max(1, data.header_rows)
    max_col = max(1, len(data.headers) if data.headers else 1)

    for r in range(1, ws.max_row + 1):
        for c in range(1, max_col + 1):
            cell = ws.cell(row=r, column=c)
            cell.border = BORDER
            if r <= header_rows:
                cell.fill = HEADER_FILL
                cell.font = HEADER_FONT
                cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
            else:
                cell.font = TOTAL_FONT if r == data.total_row_index else BODY_FONT
                if r == data.total_row_index:
                    cell.fill = TOTAL_FILL
                cell.alignment = Alignment(vertical="center", wrap_text=False)
                if c in data.money_cols:
                    cell.number_format = MONEY_FMT
                elif c in data.date_cols:
                    cell.number_format = "yyyy-mm-dd"
                elif c in data.token_cols:
                    cell.number_format = TOKEN_FMT

    # 列宽自适应（中文按 2 字符宽度估算）
    for c in range(1, max_col + 1):
        longest = 0
        for r in range(1, min(ws.max_row, 400) + 1):
            val = ws.cell(row=r, column=c).value
            if val is None:
                continue
            s = str(val)
            w = sum(2 if ord(ch) > 127 else 1 for ch in s)
            longest = max(longest, w)
        ws.column_dimensions[get_column_letter(c)].width = max(10, min(36, longest + 3))

    ws.freeze_panes = "A3" if header_rows >= 2 else "A2"
    # 自动筛选仅覆盖数据行，避免合计行被筛选/排序打乱
    last_data_row = data.total_row_index - 1 if data.total_row_index else ws.max_row
    if header_rows == 1 and last_data_row >= 2:
        ws.auto_filter.ref = f"A1:{get_column_letter(max_col)}{last_data_row}"
    ws.page_setup.orientation = "landscape"
    ws.sheet_properties.pageSetUpPr.fitToPage = True
    ws.page_setup.fitToWidth = 1
    ws.page_setup.fitToHeight = 0
    ws.print_options.horizontalCentered = True


def save_workbook(wb: Workbook, path: Path) -> Path:
    atomic_save(wb, path)
    return path
