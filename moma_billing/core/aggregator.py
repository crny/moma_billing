"""DEV-13～16 主汇总、部门分表、未分配汇总、财务与行政部汇总数据。"""
from __future__ import annotations

from collections import defaultdict
from typing import Dict, List, Tuple

from moma_billing.common.dates import month_sort_key
from moma_billing.common.logging_utils import setup_logger
from moma_billing.models import FlowRow, Issue, IssueLevel

logger = setup_logger()

# 汇总行：(姓名, 部门, 月份, model) -> [token量, 费用]
SummaryRow = Dict[Tuple[str, str, str, str], List[float]]
# 未分配汇总行：(api_key, 月份, model) -> [token量, 费用]
UnallocRow = Dict[Tuple[str, str, str], List[float]]


def format_month(period: str, config: Dict) -> str:
    fmt = config.get("month_format", "YYYYMM")
    if fmt == "YYYY-MM" and len(period) == 6:
        return f"{period[:4]}-{period[4:]}"
    if fmt == "CN" and len(period) == 6:
        return f"{int(period[4:])}月"
    return period


def build_summary(flows: List[FlowRow], config: Dict, issues: List[Issue]) -> SummaryRow:
    """按 姓名 × 月份 × model 汇总；同名跨部门时按 Q-15 拆分并告警。"""
    protect = bool(config.get("same_name_multi_department_split", True))
    name_depts: Dict[str, set[str]] = defaultdict(set)
    for r in flows:
        name_depts[r.name].add(r.department)
    conflict_names = {n for n, depts in name_depts.items() if len(depts) > 1}

    out: SummaryRow = defaultdict(lambda: [0.0, 0.0])
    for r in flows:
        dept = r.department if (protect and r.name in conflict_names) else r.department
        key = (r.name, dept, format_month(r.period, config), r.model)
        out[key][0] += r.token_total
        out[key][1] += r.fee

    if conflict_names:
        issues.append(
            Issue(IssueLevel.WARNING, "SAME_NAME_MULTI_DEPT",
                  f"以下姓名对应多个部门，已按姓名+部门拆分：{', '.join(sorted(conflict_names))}")
        )
    return dict(out)


def build_unallocated_summary(flows: List[FlowRow], config: Dict) -> UnallocRow:
    """未分配工作簿的汇总明细：姓名列填 api_key，部门列填未分配。"""
    out: UnallocRow = defaultdict(lambda: [0.0, 0.0])
    for r in flows:
        key = (r.api_key, format_month(r.period, config), r.model)
        out[key][0] += r.token_total
        out[key][1] += r.fee
    return dict(out)


def build_department_rows(summary: SummaryRow) -> Dict[str, List[Tuple[str, str, str, float, float]]]:
    """按部门拆分：部门 -> [(姓名, 月份, model, token量, 费用)]。"""
    out: Dict[str, List[Tuple[str, str, str, float, float]]] = defaultdict(list)
    for (name, dept, month, model), (token, fee) in summary.items():
        out[dept].append((name, month, model, token, fee))
    for dept in out:
        out[dept].sort(key=lambda x: (month_sort_key(x[1]), x[0], x[2]))
    return dict(out)


def build_finance_rows(summary: SummaryRow) -> Dict[Tuple[str, str], float]:
    out: Dict[Tuple[str, str], float] = defaultdict(float)
    for (_, dept, month, _), (_, fee) in summary.items():
        out[(dept, month)] += fee
    return dict(out)


def build_admin_rows(
    summary: SummaryRow, model_order: List[str]
) -> Dict[Tuple[str, str], Dict[str, Tuple[float, float]]]:
    """部门×月份 -> {model: (token量, 费用)}。"""
    out: Dict[Tuple[str, str], Dict[str, Tuple[float, float]]] = defaultdict(dict)
    for (_, dept, month, model), (token, fee) in summary.items():
        cell = out[(dept, month)].get(model, (0.0, 0.0))
        out[(dept, month)][model] = (cell[0] + token, cell[1] + fee)
    for cell in out.values():
        for m in model_order:
            cell.setdefault(m, (0.0, 0.0))
    return dict(out)


def order_models(flows: List[FlowRow], config: Dict, registry_order: List[str]) -> List[str]:
    found = sorted({r.model for r in flows})
    if config.get("admin_model_order", "registry") == "first_seen":
        seen = []
        for r in flows:
            if r.model not in seen:
                seen.append(r.model)
        return seen
    registered = [m for m in registry_order if m in found]
    extra = [m for m in found if m not in registered]
    return registered + extra
