"""DEV-09 模型自动发现与注册表匹配。"""
from __future__ import annotations

from typing import Dict, Optional

from moma_billing.common.excel_utils import normalize_header
from moma_billing.core.scanner import SheetRef
from moma_billing.models import ModelSpec


def match_by_header(headers, registry: Dict[str, ModelSpec]) -> Optional[ModelSpec]:
    norm_headers = [normalize_header(h) for h in headers if h]
    best = None
    best_score = 0
    for spec in registry.values():
        if not spec.header_keywords:
            continue
        matched = sum(
            1 for kw in spec.header_keywords
            if any(normalize_header(kw) in h for h in norm_headers)
        )
        if matched > best_score:
            best, best_score = spec, matched
    return best


def match_by_filename(filename: str, registry: Dict[str, ModelSpec]) -> Optional[ModelSpec]:
    low = filename.lower()
    best = None
    best_score = (0, 0)
    for spec in registry.values():
        hits = [kw for kw in spec.filename_keywords if kw.lower() in low]
        if not hits:
            continue
        # 关键词命中数优先，其次关键词 specificity（避免短词误命中长词）
        score = (len(hits), max(len(k) for k in hits))
        if score > best_score:
            best, best_score = spec, score
    return best


def match_by_spec(spec_text: str, registry: Dict[str, ModelSpec]) -> Optional[ModelSpec]:
    norm = normalize_header(spec_text)
    if not norm:
        return None
    for spec in registry.values():
        if spec.bill_spec and normalize_header(spec.bill_spec) == norm:
            return spec
    for spec in registry.values():
        if spec.bill_spec and (norm in normalize_header(spec.bill_spec) or normalize_header(spec.bill_spec) in norm):
            return spec
    return None


def resolve_model(
    ref: SheetRef,
    row_model_value: Optional[str],
    registry: Dict[str, ModelSpec],
) -> Optional[ModelSpec]:
    """按优先级确定模型：表内 model 列 → 表头特征 → 文件名关键词 → 兜底。"""
    if row_model_value and str(row_model_value).strip():
        val = str(row_model_value).strip()
        # 表内 model 列是显式声明，新增模型即使未登记注册表也应直接采用其名称
        from moma_billing.models import ModelSpec
        return ModelSpec(model_key=val, display_name=val)
    by_header = match_by_header(ref.headers, registry)
    if by_header:
        return by_header
    by_name = match_by_filename(ref.path.name, registry)
    if by_name:
        return by_name
    return None
