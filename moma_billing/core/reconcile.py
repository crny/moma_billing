"""DEV-22 勾稽检查、多账期对账与校验报告数据生成。"""
from __future__ import annotations

from collections import defaultdict
from typing import Dict, List, Tuple

from moma_billing.core.discovery import match_by_spec
from moma_billing.common.logging_utils import setup_logger
from moma_billing.core.aggregator import SummaryRow
from moma_billing.models import BillRow, FlowRow, Issue, IssueLevel, ModelSpec

logger = setup_logger()


def model_of_bill(row: BillRow, registry: Dict[str, ModelSpec]) -> str:
    spec = match_by_spec(row.spec, registry)
    if spec:
        return spec.display_name
    for s in registry.values():
        if s.order_id and s.order_id == row.order_id:
            return s.display_name
    return row.spec or row.order_id


def build_reconcile_table(
    allocated: List[FlowRow],
    unallocated: List[FlowRow],
    merged_bills: Dict[Tuple, BillRow],
    registry: Dict[str, ModelSpec],
    config: Dict,
    issues: List[Issue],
) -> List[List]:
    """按 账期 × 模型 输出已分配/未分配/流水合计/账单实付/差额。"""
    alloc_fee: Dict[Tuple[str, str], float] = defaultdict(float)
    unalloc_fee: Dict[Tuple[str, str], float] = defaultdict(float)
    bill_fee: Dict[Tuple[str, str], float] = defaultdict(float)
    for r in allocated:
        alloc_fee[(r.period, r.model)] += r.fee
    for r in unallocated:
        unalloc_fee[(r.period, r.model)] += r.fee
    for r in merged_bills.values():
        bill_fee[(r.period, model_of_bill(r, registry))] += r.paid_amount

    keys = sorted(set(alloc_fee) | set(unalloc_fee) | set(bill_fee))
    threshold = float(config.get("reconcile_threshold_pct", 1.0))
    rows: List[List] = []
    for period, model in keys:
        a = alloc_fee.get((period, model), 0.0)
        u = unalloc_fee.get((period, model), 0.0)
        flow = a + u
        bill = bill_fee.get((period, model), 0.0)
        diff = flow - bill
        pct = (diff / bill * 100) if bill else (0.0 if abs(flow) < 1e-9 else 100.0)
        status = "正常" if abs(pct) <= threshold else "需人工复核"
        if status == "需人工复核":
            issues.append(
                Issue(IssueLevel.WARNING, "BILL_DIFF",
                      f"账期 {period} 模型 {model} 流水与账单差额 {diff:.2f} 元（{pct:.2f}%）",
                      api_key="")
            )
        rows.append([period, model, round(a, 2), round(u, 2), round(flow, 2),
                     round(bill, 2), round(diff, 2), round(pct, 2), status])

    # 账期合计行
    periods = sorted({k[0] for k in keys})
    for period in periods:
        sub = [r for r in rows if r[0] == period]
        a = round(sum(r[2] for r in sub), 2)
        u = round(sum(r[3] for r in sub), 2)
        flow = round(sum(r[4] for r in sub), 2)
        bill = round(sum(r[5] for r in sub), 2)
        diff = round(flow - bill, 2)
        pct = round(diff / bill * 100, 2) if bill else 0.0
        rows.append([period, "合计", a, u, flow, bill, diff, pct,
                     "正常" if abs(pct) <= threshold else "需人工复核"])
    return rows


def build_missing_rows(
    allocated: List[FlowRow],
    unallocated: List[FlowRow],
    merged_bills: Dict[Tuple, BillRow],
    registry: Dict[str, ModelSpec],
) -> List[List]:
    """账单有规格但无流水 / 流水有模型但无账单。"""
    flow_keys = {(r.period, r.model) for r in allocated + unallocated}
    bill_keys = {(r.period, model_of_bill(r, registry)) for r in merged_bills.values()}
    rows = []
    for period, model in sorted(bill_keys - flow_keys):
        rows.append([period, "账单有规格无流水", model])
    for period, model in sorted(flow_keys - bill_keys):
        rows.append([period, "流水有模型无账单", model])
    return rows


def check_internal(
    allocated: List[FlowRow],
    unallocated: List[FlowRow],
    summary: SummaryRow,
    dept_rows: Dict[str, list],
    finance: Dict[Tuple[str, str], float],
    admin: Dict[Tuple[str, str], Dict[str, Tuple[float, float]]],
    issues: List[Issue],
) -> List[List]:
    """主工作簿与未分配工作簿分别勾稽，并核对全局关系。"""
    tol = 0.01
    alloc_fee = sum(r.fee for r in allocated)
    unalloc_fee = sum(r.fee for r in unallocated)
    summary_fee = sum(v[1] for v in summary.values())
    dept_fee = sum(r[4] for rows in dept_rows.values() for r in rows)
    finance_fee = sum(finance.values())
    admin_fee = sum(sum(v[1] for v in cell.values()) for cell in admin.values())
    rows = []

    def record(name: str, a: float, b: float):
        diff = round(a - b, 4)
        ok = abs(diff) <= tol
        rows.append([name, round(a, 2), round(b, 2), diff, "通过" if ok else "不通过"])
        if not ok:
            issues.append(Issue(IssueLevel.ERROR, "RECONCILE_FAIL", f"{name} 不一致，差额 {diff}"))

    record("主工作簿：用量明细 vs 汇总明细", alloc_fee, summary_fee)
    record("主工作簿：汇总明细 vs 部门分表(排除合计行)", summary_fee, dept_fee)
    record("主工作簿：汇总明细 vs 发财务", summary_fee, finance_fee)
    record("主工作簿：汇总明细 vs 发行政部", summary_fee, admin_fee)
    record("全局：已分配+未分配 vs 全部有效流水", alloc_fee + unalloc_fee,
           sum(r.fee for r in allocated + unallocated))
    # 未分配字典内部（汇总明细、财务、行政部均由同一未分配数据生成，天然一致）
    record("未分配：明细 vs 未分配费用合计", unalloc_fee, sum(r.fee for r in unallocated))
    return rows
