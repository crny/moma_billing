"""DEV-08 多账单解析、主键归并、三级去重与待映射规格识别。"""
from __future__ import annotations

from collections import defaultdict
from typing import Dict, List, Tuple

from openpyxl import load_workbook

from moma_billing.common.excel_utils import iter_rows, normalize_header
from moma_billing.common.logging_utils import setup_logger
from moma_billing.core.scanner import SheetRef
from moma_billing.core.discovery import match_by_spec
from moma_billing.models import BillRow, Issue, IssueLevel, ModelSpec

logger = setup_logger()

BILL_ALIASES = {
    "账期": "period",
    "订购关系id": "order_id",
    "规格描述": "spec",
    "计费项": "item",
    "官网价格(元)": "catalog_price",
    "优惠金额(元)": "discount_amount",
    "实付金额(元)": "paid_amount",
}


def parse_bill_sheet(ref: SheetRef, issues: List[Issue]) -> List[BillRow]:
    wb = load_workbook(ref.path, data_only=True, read_only=True)
    fields = {BILL_ALIASES[h]: idx for h, idx in ref.header_map.items() if h in BILL_ALIASES}
    out: List[BillRow] = []
    try:
        ws = wb[ref.sheet_name]
        for row_idx, values in iter_rows(ws):
            if row_idx <= ref.header_row:
                continue
            if not any(v is not None and str(v).strip() for v in values):
                continue

            def get(field: str):
                idx = fields.get(field)
                return values[idx] if idx is not None and idx < len(values) else None

            period_raw = get("period")
            order_raw = get("order_id")
            if period_raw is None or order_raw is None:
                continue
            period = str(int(period_raw)) if isinstance(period_raw, (int, float)) else str(period_raw).strip()
            order_id = str(int(order_raw)) if isinstance(order_raw, (int, float)) else str(order_raw).strip()
            try:
                catalog = float(get("catalog_price") or 0)
                discount = float(get("discount_amount") or 0)
                paid = float(get("paid_amount") or 0)
            except (TypeError, ValueError) as exc:
                issues.append(Issue(IssueLevel.ERROR, "BILL_BAD_NUMBER", str(exc),
                                    str(ref.path), ref.sheet_name, row_idx))
                continue
            out.append(
                BillRow(
                    period=period, order_id=order_id,
                    spec=str(get("spec") or "").strip(),
                    item=str(get("item") or "").strip(),
                    catalog_price=catalog, discount_amount=discount, paid_amount=paid,
                    source_file=ref.path.name, source_sheet=ref.sheet_name, source_row=row_idx,
                )
            )
    finally:
        wb.close()
    return out


def merge_bills(
    rows: List[BillRow],
    registry: Dict[str, ModelSpec],
    config: Dict,
    issues: List[Issue],
) -> Tuple[Dict[Tuple[str, str], BillRow], List[str]]:
    """返回合并后的 {(账期, 订购关系ID, 计费项): BillRow} 与待映射规格清单。"""
    strategy = config.get("multi_bill_conflict_strategy", "accumulate")
    by_file: Dict[str, List[BillRow]] = defaultdict(list)
    for r in rows:
        by_file[r.source_file].append(r)

    merged: Dict[Tuple[str, str, str], BillRow] = {}

    for fname, frows in by_file.items():
        seen_in_file: set[Tuple[str, str, str]] = set()
        for r in frows:
            # 同一订购关系下含多个计费项，行级主键须包含「计费项」
            key = (r.period, r.order_id, r.item or r.spec)
            if key in seen_in_file:
                issues.append(
                    Issue(IssueLevel.ERROR, "BILL_DUP_IN_FILE",
                          f"同一账单文件内重复主键 {key}",
                          fname, r.source_sheet, r.source_row)
                )
                continue
            seen_in_file.add(key)
            if key not in merged:
                merged[key] = BillRow(**r.__dict__)
            else:
                old = merged[key]
                if abs(old.paid_amount - r.paid_amount) < 1e-6 and old.spec == r.spec:
                    issues.append(
                        Issue(IssueLevel.WARNING, "BILL_CROSS_DUP",
                              f"跨文件重复主键 {key}，金额一致已合并去重",
                              fname, r.source_sheet, r.source_row)
                    )
                    continue
                issues.append(
                    Issue(IssueLevel.WARNING, "BILL_CONFLICT",
                          f"跨文件同主键 {key} 金额不一致（{old.paid_amount:.2f} vs {r.paid_amount:.2f}），策略={strategy}",
                          fname, r.source_sheet, r.source_row)
                )
                if strategy == "replace_whole_file":
                    # 以整份文件为单位覆盖旧文件中同账期数据
                    for k in list(merged.keys()):
                        if k[0] == key[0] and merged[k].source_file == old.source_file:
                            del merged[k]
                    merged[key] = BillRow(**r.__dict__)
                    for other in frows:
                        ok = (other.period, other.order_id, other.item or other.spec)
                        if ok not in merged:
                            merged[ok] = BillRow(**other.__dict__)
                else:
                    old.catalog_price += r.catalog_price
                    old.discount_amount += r.discount_amount
                    old.paid_amount += r.paid_amount
                    old.source_file = f"{old.source_file} + {fname}"

    pending_specs: List[str] = []
    for row in merged.values():
        if not match_by_spec(row.spec, registry) and row.spec and row.spec not in pending_specs:
            pending_specs.append(row.spec)
    logger.info("账单合并：%d 行 -> %d 主键，待映射规格 %d 个", len(rows), len(merged), len(pending_specs))
    return merged, pending_specs
