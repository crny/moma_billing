"""DEV-20 发行政部动态列组生成器：支持任意数量模型横向扩展。"""
from __future__ import annotations

from typing import Dict, List, Tuple

from openpyxl.utils import get_column_letter

from moma_billing.common.dates import month_sort_key
from moma_billing.models import SheetData


def build_admin_sheet(
    data: Dict[Tuple[str, str], Dict[str, Tuple[float, float]]],
    models: List[str],
    config: Dict,
    name: str = "发行政部",
) -> SheetData:
    n = len(models)
    row1: List = ["部门", "月份"]
    row2: List = [None, None]
    merged = ["A1:A2", "B1:B2"]
    token_cols: List[int] = []
    money_cols: List[int] = []

    for i, model in enumerate(models):
        c_token = 3 + 2 * i
        c_fee = c_token + 1
        l_token, l_fee = get_column_letter(c_token), get_column_letter(c_fee)
        row1.extend([model, None])
        row2.extend(["token量", "费用"])
        merged.append(f"{l_token}1:{l_fee}1")
        token_cols.append(c_token)
        money_cols.append(c_fee)

    total_col = 3 + 2 * n
    total_letter = get_column_letter(total_col)
    row1.append("合计")
    row2.append(None)
    merged.append(f"{total_letter}1:{total_letter}2")
    money_cols.append(total_col)

    body: List[List] = []
    for (dept, month), cell in sorted(data.items(), key=lambda kv: (month_sort_key(kv[0][1]), kv[0][0])):
        row: List = [dept, month]
        fee_sum = 0.0
        for model in models:
            token, fee = cell.get(model, (0.0, 0.0))
            row.extend([token, fee])
            fee_sum += fee
        row.append(fee_sum)
        body.append(row)

    # 底部合计行：各模型 token量/费用分别求和，合计列为各模型费用之和
    total_row: List = ["合计", f"共 {len(body)} 条"]
    grand_fee = 0.0
    for i in range(n):
        c_token, c_fee = 2 + 2 * i, 3 + 2 * i
        tok_sum = sum(r[c_token] for r in body)
        fee_sum = sum(r[c_fee] for r in body)
        total_row.extend([tok_sum, fee_sum])
        grand_fee += fee_sum
    total_row.append(grand_fee)
    body.append(total_row)

    return SheetData(
        name=name, headers=[row1, row2], rows=body, merged_ranges=merged,
        header_rows=2, money_cols=money_cols, token_cols=token_cols,
        total_row_index=2 + len(body),
    )
