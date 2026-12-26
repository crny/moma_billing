"""DEV-18 / DEV-19 用量明细、汇总明细、部门分表与发财务写出数据。"""
from __future__ import annotations

from typing import Dict, List, Tuple

from moma_billing.common.dates import month_sort_key
from moma_billing.core.aggregator import SummaryRow
from moma_billing.models import FlowRow, SheetData

USAGE_HEADERS_ORIGINAL = [
    "api_key", "姓名", "部门", "dt", "model",
    "夜间总输入（含缓存）", "夜间总输出", "夜间缓存命中", "夜间净输入（不含缓存)",
    "白天总输入(含缓存）", "白天总输出", "白天缓存命中", "白天总输入（不含缓存)",
    "费用（元）", "token总量",
]
USAGE_HEADERS_FIXED = [
    "api_key", "姓名", "部门", "dt", "model",
    "夜间总输入（含缓存）", "夜间总输出", "夜间缓存命中", "夜间净输入（不含缓存）",
    "白天总输入（含缓存）", "白天总输出", "白天缓存命中", "白天净输入（不含缓存）",
    "费用（元）", "token总量",
]
SUMMARY_HEADERS = ["姓名", "部门", "月份", "model", "token量", "费用（元）"]
FINANCE_HEADERS = ["部门", "月份", "费用（元）"]


def build_usage_detail(rows: List[FlowRow], config: Dict) -> SheetData:
    headers = USAGE_HEADERS_FIXED if config.get("head_fix_enabled") else USAGE_HEADERS_ORIGINAL
    ordered = sorted(rows, key=lambda r: (r.period, r.department, r.name, r.dt, r.model, r.api_key))
    body = [
        [
            r.api_key, r.name, r.department, r.dt, r.model,
            r.night_gross_input, r.night_output, r.night_cache_hit, r.night_net_input,
            r.day_gross_input, r.day_output, r.day_cache_hit, r.day_net_input,
            r.fee, r.token_total,
        ]
        for r in ordered
    ]
    return SheetData(
        name="用量明细", headers=headers, rows=body,
        money_cols=[14], token_cols=[6, 7, 8, 9, 10, 11, 12, 13, 15], date_cols=[4],
    )


def build_summary_detail(summary: SummaryRow, config: Dict, name: str = "汇总明细") -> SheetData:
    ordered = sorted(summary.items(),
                     key=lambda kv: (month_sort_key(kv[0][2]), kv[0][1], kv[0][0], kv[0][3]))
    body = [[name_, dept, month, model, token, fee]
            for (name_, dept, month, model), (token, fee) in ordered]
    return SheetData(
        name=name, headers=SUMMARY_HEADERS, rows=body,
        money_cols=[6], token_cols=[5],
    )


def build_department_sheet(
    dept: str, rows: List[Tuple[str, str, str, float, float]], config: Dict,
) -> SheetData:
    body = [[name, dept, month, model, token, fee] for name, month, model, token, fee in rows]
    total_row = ["合计", dept, f"共 {len(rows)} 条", "",
                 sum(r[3] for r in rows), sum(r[4] for r in rows)]
    body.append(total_row)
    return SheetData(
        name=dept, headers=SUMMARY_HEADERS, rows=body,
        money_cols=[6], token_cols=[5], total_row_index=len(body),
    )


def build_finance_sheet(finance: Dict[Tuple[str, str], float], config: Dict, name="发财务") -> SheetData:
    ordered = sorted(finance.items(), key=lambda kv: (month_sort_key(kv[0][1]), kv[0][0]))
    body = [[dept, month, fee] for (dept, month), fee in ordered]
    total_row = ["合计", f"共 {len(body)} 条", sum(r[2] for r in body)]
    body.append(total_row)
    return SheetData(
        name=name, headers=FINANCE_HEADERS, rows=body,
        money_cols=[3], total_row_index=len(body),
    )


def build_unallocated_summary_detail(unalloc_summary: Dict[Tuple[str, str, str], List[float]], config: Dict) -> SheetData:
    ordered = sorted(unalloc_summary.items(),
                     key=lambda kv: (month_sort_key(kv[0][1]), kv[0][0], kv[0][2]))
    dept = config.get("unallocated_department_name", "未分配")
    body = [[api_key, dept, month, model, token, fee]
            for (api_key, month, model), (token, fee) in ordered]
    return SheetData(
        name="汇总明细", headers=SUMMARY_HEADERS, rows=body,
        money_cols=[6], token_cols=[5],
    )
