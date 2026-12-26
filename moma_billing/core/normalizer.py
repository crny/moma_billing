"""DEV-06 / DEV-07 / DEV-10 表头别名、时段映射、日期解析与输入校验。"""
from __future__ import annotations

from datetime import date
from typing import Dict, List, Optional, Tuple

from openpyxl import load_workbook

from moma_billing.common.dates import parse_date
from moma_billing.common.excel_utils import iter_rows, normalize_header
from moma_billing.common.logging_utils import setup_logger
from moma_billing.core.discovery import resolve_model
from moma_billing.core.scanner import SheetRef
from moma_billing.models import FlowRow, Issue, IssueLevel, ModelSpec

logger = setup_logger()

# 归一化后的表头别名 -> 标准字段
HEADER_ALIASES: Dict[str, str] = {
    "api_key": "api_key",
    "dt": "dt",
    "model": "model",
    "费用(元)": "fee",
    # 夜间 / 闲时
    "夜间总输入(含缓存)": "night_gross_input",
    "输入闲时(含缓存)": "night_gross_input",
    "夜间总输出": "night_output",
    "输出闲时": "night_output",
    "夜间缓存命中": "night_cache_hit",
    "缓存命中闲时": "night_cache_hit",
    "夜间净输入(不含缓存)": "night_net_input",
    "净输入闲时": "night_net_input",
    # 白天 / 忙时
    "白天总输入(含缓存)": "day_gross_input",
    "输入忙时(含缓存)": "day_gross_input",
    "白天总输出": "day_output",
    "输出忙时": "day_output",
    "白天缓存命中": "day_cache_hit",
    "缓存命中忙时": "day_cache_hit",
    "白天净输入(不含缓存)": "day_net_input",
    "白天总输入(不含缓存)": "day_net_input",  # 222.xlsx 与 dsflash 的已知笔误
    "净输入忙时": "day_net_input",
    # 无时段拆分（GLM 系列）
    "总输入tokens(含缓存)": "gross_input",
    "总输入token(含缓存)": "gross_input",
    "总输出tokens": "output",
    "总输出token": "output",
    "缓存命中tokens": "cache_hit",
    "缓存命中": "cache_hit",
    "净输入tokens(不含缓存)": "net_input",
    "总净输入(不含缓存)": "net_input",
}

EXCEL_ERRORS = {"#NAME?", "#REF!", "#VALUE!", "#DIV/0!", "#N/A", "#NUM!", "#NULL!", "#SPILL!", "#CALC!"}

NUMERIC_FIELDS = (
    "gross_input", "net_input", "cache_hit", "output", "fee",
    "night_gross_input", "night_output", "night_cache_hit", "night_net_input",
    "day_gross_input", "day_output", "day_cache_hit", "day_net_input",
)


def to_float(value) -> float:
    if value is None or value == "":
        return 0.0
    try:
        return float(str(value).strip().replace(",", ""))
    except (TypeError, ValueError):
        raise ValueError(f"非数值：{value!r}")


def compute_fee(row: FlowRow, spec: Optional[ModelSpec]) -> float:
    """按注册表单价公式计算费用（每 100 万 token）。"""
    if spec is None or not spec.pricing:
        return 0.0
    p = spec.pricing
    total = 0.0
    keys = [
        "night_net_input", "night_cache_hit", "night_output",
        "day_net_input", "day_cache_hit", "day_output",
    ]
    if any(k in row.__dict__ for k in keys) and any(getattr(row, k, 0) for k in keys) and any(
        k.startswith("night_") or k.startswith("day_") for k in p
    ):
        for k in keys:
            if k in p:
                total += getattr(row, k, 0.0) / 1_000_000 * p[k]
        return total
    for k in ("net_input", "cache_hit", "output"):
        if k in p:
            total += getattr(row, k, 0.0) / 1_000_000 * p[k]
    return total


def _field_map(ref: SheetRef) -> Dict[str, int]:
    out: Dict[str, int] = {}
    unknown: List[str] = []
    for h, idx in ref.header_map.items():
        field = HEADER_ALIASES.get(h)
        if field:
            out[field] = idx
        elif h not in ("备注",):
            unknown.append(h)
    return out


def normalize_flow_sheet(
    ref: SheetRef,
    registry: Dict[str, ModelSpec],
    config: Dict,
    issues: List[Issue],
) -> List[FlowRow]:
    """把一个流水明细页标准化为 FlowRow 列表。"""
    fields = _field_map(ref)
    for required in ("api_key", "dt", "fee"):
        if required not in fields and required != "fee":
            issues.append(
                Issue(IssueLevel.ERROR, "MISSING_COLUMN", f"缺少必需列：{required}",
                      str(ref.path), ref.sheet_name, ref.header_row)
            )
            return []
    if "fee" not in fields:
        issues.append(
            Issue(IssueLevel.WARNING, "MISSING_FEE", "缺少费用列，将按注册表单价重算",
                  str(ref.path), ref.sheet_name, ref.header_row)
        )

    wb = load_workbook(ref.path, data_only=True, read_only=True)
    out: List[FlowRow] = []
    seen_keys: set[Tuple[str, date, str]] = set()
    try:
        ws = wb[ref.sheet_name]
        model_cache: Dict[str, Optional[ModelSpec]] = {}
        for row_idx, values in iter_rows(ws):
            if row_idx <= ref.header_row:
                continue
            if not any(v is not None and str(v).strip() for v in values):
                continue

            def get(field: str):
                idx = fields.get(field)
                return values[idx] if idx is not None and idx < len(values) else None

            raw_key = get("api_key")
            api_key = str(raw_key).strip() if raw_key is not None else ""
            dt_val = parse_date(get("dt"), ref.epoch_1904)
            if dt_val is None:
                issues.append(
                    Issue(IssueLevel.ERROR, "BAD_DATE", f"日期无法解析：{get('dt')!r}",
                          str(ref.path), ref.sheet_name, row_idx)
                )
                continue

            raw_model = get("model")
            model_token = str(raw_model).strip() if raw_model is not None else ""
            if model_token not in model_cache:
                model_cache[model_token] = resolve_model(ref, model_token, registry)
            spec = model_cache[model_token]
            model_name = spec.display_name if spec else (model_token or ref.path.stem)

            nums: Dict[str, float] = {}
            bad_num = False
            for f in NUMERIC_FIELDS:
                try:
                    nums[f] = to_float(get(f))
                except ValueError as exc:
                    issues.append(
                        Issue(IssueLevel.ERROR, "BAD_NUMBER", str(exc),
                              str(ref.path), ref.sheet_name, row_idx)
                    )
                    bad_num = True
            if bad_num:
                continue

            row = FlowRow(
                api_key=api_key,
                dt=dt_val,
                model=model_name,
                source_file=ref.path.name,
                source_sheet=ref.sheet_name,
                source_row=row_idx,
            )
            has_slot = any(k in fields for k in ("night_gross_input", "day_gross_input",
                                                 "night_output", "day_output"))
            if has_slot:
                for k in ("night_gross_input", "night_output", "night_cache_hit", "night_net_input",
                          "day_gross_input", "day_output", "day_cache_hit", "day_net_input"):
                    setattr(row, k, nums[k])
                row.gross_input = row.night_gross_input + row.day_gross_input
                row.output = row.night_output + row.day_output
                row.cache_hit = row.night_cache_hit + row.day_cache_hit
                row.net_input = row.night_net_input + row.day_net_input
                _check_gross(row, ref, row_idx, "夜间", issues, row.night_gross_input, row.night_net_input, row.night_cache_hit)
                _check_gross(row, ref, row_idx, "白天", issues, row.day_gross_input, row.day_net_input, row.day_cache_hit)
            else:
                row.gross_input = nums["gross_input"]
                row.net_input = nums["net_input"]
                row.cache_hit = nums["cache_hit"]
                row.output = nums["output"]
                target = config.get("glm_no_time_slot_target", "night")
                prefix = "night_" if target == "night" else "day_"
                for canonical, dest in (("gross_input", "gross_input"), ("net_input", "net_input"),
                                        ("cache_hit", "cache_hit"), ("output", "output")):
                    setattr(row, prefix + dest, getattr(row, canonical))
                _check_gross(row, ref, row_idx, "合计", issues, row.gross_input, row.net_input, row.cache_hit)

            raw_fee = get("fee")
            if raw_fee is None or str(raw_fee).strip() == "":
                row.fee = compute_fee(row, spec)
                issues.append(
                    Issue(IssueLevel.INFO, "FEE_RECALC", "费用为空，按注册表单价重算",
                          str(ref.path), ref.sheet_name, row_idx)
                )
            else:
                row.fee = nums["fee"]

            # 空 api_key / Excel 错误值规则
            if not api_key or api_key.upper() in EXCEL_ERRORS:
                if row.fee == 0 and row.gross_input == 0 and row.output == 0:
                    issues.append(
                        Issue(IssueLevel.WARNING, "EMPTY_KEY_ZERO",
                              f"空或无效 api_key（{api_key or '空'}）且各项均为 0，已丢弃",
                              str(ref.path), ref.sheet_name, row_idx)
                    )
                    continue
                issues.append(
                    Issue(IssueLevel.ERROR, "EMPTY_KEY_NONZERO",
                          f"空或无效 api_key（{api_key or '空'}）但存在非零消耗，无法归属",
                          str(ref.path), ref.sheet_name, row_idx)
                )
                continue

            key = (api_key, dt_val, model_name)
            if key in seen_keys:
                issues.append(
                    Issue(IssueLevel.ERROR, "DUP_FLOW_KEY",
                          f"重复明细键 ({api_key[:4]}****, {dt_val}, {model_name})",
                          str(ref.path), ref.sheet_name, row_idx)
                )
                continue
            seen_keys.add(key)

            basis = config.get("token_total_basis", "gross_input_plus_output")
            row.token_total = (
                row.gross_input + row.output if basis == "gross_input_plus_output"
                else row.net_input + row.output
            )
            out.append(row)
    finally:
        wb.close()
    logger.info("标准化 %s：%d 行，模型=%s", ref.label, len(out),
                ",".join(sorted({r.model for r in out})))
    return out


def _check_gross(
    row: FlowRow, ref: SheetRef, row_idx: int, label: str, issues: List[Issue],
    gross: float, net: float, cache: float,
) -> None:
    if abs(gross - (net + cache)) > 1e-4:
        issues.append(
            Issue(IssueLevel.WARNING, "GROSS_MISMATCH",
                  f"{label}总输入 {gross} != 净输入 {net} + 缓存命中 {cache}",
                  str(ref.path), ref.sheet_name, row_idx)
        )
