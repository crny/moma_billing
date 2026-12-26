"""端到端处理流水线：扫描 → 标准化 → 关联 → 汇总 → 勾稽 → 导出。"""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, Iterable, List, Tuple

from moma_billing.common.logging_utils import setup_logger
from moma_billing.core.aggregator import (
    SummaryRow,
    build_admin_rows,
    build_department_rows,
    build_finance_rows,
    build_summary,
    build_unallocated_summary,
    order_models,
)
from moma_billing.core.bills import merge_bills, parse_bill_sheet
from moma_billing.core.normalizer import normalize_flow_sheet
from moma_billing.core.reconcile import build_missing_rows, build_reconcile_table, check_internal
from moma_billing.core.scanner import scan_paths
from moma_billing.core.users import link_users, parse_user_sheets
from moma_billing.export.reports import generate_workbooks
from moma_billing.models import BillRow, FlowRow, Issue, IssueLevel, ModelSpec, RunSummary

logger = setup_logger()


@dataclass
class PipelineResult:
    config: Dict
    issues: List[Issue] = field(default_factory=list)
    summary: RunSummary = field(default_factory=RunSummary)
    flows: List[FlowRow] = field(default_factory=list)
    allocated: List[FlowRow] = field(default_factory=list)
    unallocated: List[FlowRow] = field(default_factory=list)
    merged_bills: Dict[Tuple, BillRow] = field(default_factory=dict)
    pending_specs: List[str] = field(default_factory=list)
    summary_data: SummaryRow = field(default_factory=dict)
    dept_rows: Dict[str, list] = field(default_factory=dict)
    finance: Dict[Tuple[str, str], float] = field(default_factory=dict)
    admin_rows: Dict = field(default_factory=dict)
    models: List[str] = field(default_factory=list)
    unalloc_summary: Dict = field(default_factory=dict)
    unalloc_finance: Dict = field(default_factory=dict)
    unalloc_admin: Dict = field(default_factory=dict)
    unalloc_models: List[str] = field(default_factory=list)
    reconcile_rows: List[List] = field(default_factory=list)
    missing_rows: List[List] = field(default_factory=list)
    internal_rows: List[List] = field(default_factory=list)
    sheet_map: List[List] = field(default_factory=list)
    output_paths: Dict[str, Path] = field(default_factory=dict)

    @property
    def has_blocking_errors(self) -> bool:
        return any(i.level == IssueLevel.ERROR for i in self.issues)


def run(
    config: Dict,
    registry: Dict[str, ModelSpec],
    inputs: Iterable[Path],
    user_paths: Iterable[Path] | None = None,
    out_dir: Path | None = None,
    write_outputs: bool = True,
) -> PipelineResult:
    """执行完整流水线并生成主结果、未分配结果与校验报告。"""
    res = PipelineResult(config=config)
    issues = res.issues
    all_inputs = [Path(p) for p in inputs]
    if user_paths:
        all_inputs += [Path(p) for p in user_paths]
    scan = scan_paths(all_inputs, issues)
    res.summary.flow_files = len({r.path for r in scan.flows})
    res.summary.bill_files = len({r.path for r in scan.bills})

    for ref in scan.flows:
        res.flows.extend(normalize_flow_sheet(ref, registry, config, issues))
    bill_rows: List[BillRow] = []
    for ref in scan.bills:
        bill_rows.extend(parse_bill_sheet(ref, issues))
    res.merged_bills, res.pending_specs = merge_bills(bill_rows, registry, config, issues)

    users = parse_user_sheets(scan.users, issues)
    res.allocated, res.unallocated = link_users(res.flows, users, config, issues)
    res.summary.user_keys = len(users)
    res.summary.active_users = sum(1 for u in users.values() if u.employment_status == "在职")
    res.summary.resigned_users = sum(1 for u in users.values() if u.employment_status == "离职")
    res.summary.public_keys = sum(1 for u in users.values() if u.is_public)
    res.summary.public_fee = sum(r.fee for r in res.allocated if r.is_public)

    registry_order = []
    seen = set()
    for spec in registry.values():
        if spec.display_name not in seen:
            seen.add(spec.display_name)
            registry_order.append(spec.display_name)
    # 模型清单 M 来自全部有效流水（含未分配），保证主表与未分配工作簿列结构一致
    res.models = order_models(res.flows, config, registry_order)
    res.unalloc_models = list(res.models)

    res.summary_data = build_summary(res.allocated, config, issues)
    res.dept_rows = build_department_rows(res.summary_data)
    res.finance = build_finance_rows(res.summary_data)
    res.admin_rows = build_admin_rows(res.summary_data, res.models)

    res.unalloc_summary = build_unallocated_summary(res.unallocated, config)
    unalloc_dept = config.get("unallocated_department_name", "未分配")
    res.unalloc_finance = {
        (unalloc_dept, month): sum(v[1] for (_, m, _), v in res.unalloc_summary.items() if m == month)
        for month in sorted({m for (_, m, _) in res.unalloc_summary})
    }
    res.unalloc_admin = {(unalloc_dept, month): cell for (dept, month), cell in
                         build_admin_rows({
                             (a_key, unalloc_dept, month, model): val
                             for (a_key, month, model), val in res.unalloc_summary.items()
                         }, res.unalloc_models).items()}

    res.reconcile_rows = build_reconcile_table(
        res.allocated, res.unallocated, res.merged_bills, registry, config, issues
    )
    res.missing_rows = build_missing_rows(res.allocated, res.unallocated, res.merged_bills, registry)
    res.internal_rows = check_internal(
        res.allocated, res.unallocated, res.summary_data, res.dept_rows,
        res.finance, res.admin_rows, issues
    )

    res.summary.flow_rows = len(res.flows)
    res.summary.bill_rows = len(res.merged_bills)
    res.summary.models = res.models
    res.summary.periods = sorted({r.period for r in res.flows})
    res.summary.departments = sorted(res.dept_rows.keys())
    res.summary.unallocated_keys = len({r.api_key for r in res.unallocated})
    res.summary.allocated_fee = sum(r.fee for r in res.allocated)
    res.summary.unallocated_fee = sum(r.fee for r in res.unallocated)
    res.summary.bill_paid = sum(b.paid_amount for b in res.merged_bills.values())
    res.summary.issues = issues

    if res.has_blocking_errors:
        logger.error("存在 %d 项阻断错误，未生成输出文件",
                     sum(1 for i in issues if i.level == IssueLevel.ERROR))
        return res

    if write_outputs:
        res.output_paths = generate_workbooks(res, out_dir)
    return res
