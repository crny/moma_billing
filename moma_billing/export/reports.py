"""DEV-21 / DEV-22 生成主工作簿、未分配工作簿与独立校验报告。"""
from __future__ import annotations

import re
from datetime import datetime
from pathlib import Path
from typing import Dict, List, Tuple

from moma_billing.common.logging_utils import setup_logger
from moma_billing.export.admin_sheet import build_admin_sheet
from moma_billing.export.sheets import (
    build_department_sheet,
    build_finance_sheet,
    build_summary_detail,
    build_unallocated_summary_detail,
    build_usage_detail,
)
from moma_billing.export.writer import add_sheet, new_workbook, save_workbook
from moma_billing.models import SheetData

logger = setup_logger()

ILLEGAL_SHEET_CHARS = re.compile(r"[\\/?*\[\]:]")


def safe_sheet_name(name: str, used: set[str]) -> str:
    base = ILLEGAL_SHEET_CHARS.sub("", str(name)).strip()[:31] or "未命名"
    candidate, i = base, 1
    while candidate.lower() in used:
        suffix = f"_{i}"
        candidate = base[: 31 - len(suffix)] + suffix
        i += 1
    used.add(candidate.lower())
    return candidate


def period_label(periods: List[str]) -> str:
    if not periods:
        return "全部"
    if len(periods) == 1:
        return periods[0]
    return f"{periods[0]}-{periods[-1]}"


def unique_path(path: Path, overwrite: bool) -> Path:
    if overwrite or not path.exists():
        return path
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    return path.with_name(f"{path.stem}_{stamp}{path.suffix}")


def generate_workbooks(result, out_dir: Path | None = None) -> Dict[str, Path]:
    cfg = result.config
    base = Path(out_dir) if out_dir else Path.cwd() / "output"
    base.mkdir(parents=True, exist_ok=True)
    label = period_label(result.summary.periods)
    overwrite = bool(cfg.get("overwrite_existing", False))

    paths: Dict[str, Path] = {
        "main": unique_path(base / cfg.get("output_filename_pattern", "模型费用分摊_{periods}.xlsx").format(periods=label), overwrite),
        "unallocated": unique_path(base / cfg.get("unallocated_filename_pattern", "未分配_{periods}.xlsx").format(periods=label), overwrite),
        "report": unique_path(base / cfg.get("report_filename_pattern", "校验报告_{periods}.xlsx").format(periods=label), overwrite),
    }

    # 1. 主工作簿
    wb = new_workbook()
    add_sheet(wb, build_usage_detail(result.allocated, cfg), cfg)
    add_sheet(wb, build_summary_detail(result.summary_data, cfg), cfg)
    used: set[str] = {"用量明细", "汇总明细", "发财务", "发行政部"}
    sheet_map: List[List] = []
    for dept in sorted(result.dept_rows.keys()):
        sname = safe_sheet_name(dept, used)
        sheet_map.append([dept, sname])
        add_sheet(wb, build_department_sheet(dept, result.dept_rows[dept], cfg), cfg)
    result.sheet_map = sheet_map
    add_sheet(wb, build_finance_sheet(result.finance, cfg), cfg)
    add_sheet(wb, build_admin_sheet(result.admin_rows, result.models, cfg), cfg)
    save_workbook(wb, paths["main"])

    # 2. 未分配工作簿（沿用 222.xlsx 结构，无部门分表）
    wb_u = new_workbook()
    add_sheet(wb_u, build_usage_detail(result.unallocated, cfg), cfg)
    add_sheet(wb_u, build_unallocated_summary_detail(result.unalloc_summary, cfg), cfg)
    add_sheet(wb_u, build_finance_sheet(result.unalloc_finance, cfg), cfg)
    add_sheet(wb_u, build_admin_sheet(result.unalloc_admin, result.unalloc_models, cfg), cfg)
    save_workbook(wb_u, paths["unallocated"])

    # 3. 独立校验与对账报告
    wb_r = new_workbook()
    s = result.summary
    summary_rows = [
        ["流水文件数", s.flow_files], ["账单份数", s.bill_files],
        ["流水明细行数", s.flow_rows], ["账单计费项行数", s.bill_rows],
        ["模型清单", ", ".join(s.models)],
        ["账期范围", ", ".join(s.periods)],
        ["部门清单", ", ".join(s.departments)],
        ["用户表账户数(在职/离职)", f"{s.user_keys} ({s.active_users} / {s.resigned_users})"],
        ["公摊 api_key 数", s.public_keys],
        ["公摊费用(元)", round(s.public_fee, 2)],
        ["已分配费用(元)", round(s.allocated_fee, 2)],
        ["未分配 api_key 数", s.unallocated_keys],
        ["未分配费用(元)", round(s.unallocated_fee, 2)],
        ["流水费用合计(元)", round(s.allocated_fee + s.unallocated_fee, 2)],
        ["账单实付合计(元)", round(s.bill_paid, 2)],
        ["阻断错误数", sum(1 for i in result.issues if i.level.value == "ERROR")],
        ["警告数", sum(1 for i in result.issues if i.level.value == "WARNING")],
        ["待映射账单规格", ", ".join(result.pending_specs)],
    ]
    add_sheet(wb_r, SheetData("运行摘要", ["项目", "值"], summary_rows), cfg)
    add_sheet(wb_r, SheetData(
        "对账表", ["账期", "模型/规格", "已分配费用", "未分配费用", "流水合计", "账单实付", "差额", "差额率%", "状态"],
        result.reconcile_rows, money_cols=[3, 4, 5, 6, 7],
    ), cfg)
    add_sheet(wb_r, SheetData("缺项表", ["账期", "类型", "模型/规格"], result.missing_rows), cfg)
    add_sheet(wb_r, SheetData(
        "告警明细", ["级别", "代码", "说明", "来源文件", "Sheet", "行号", "api_key"],
        [list(i.as_dict().values()) for i in result.issues],
    ), cfg)
    add_sheet(wb_r, SheetData(
        "勾稽检查", ["检查项", "左侧金额", "右侧金额", "差额", "结果"],
        result.internal_rows, money_cols=[2, 3, 4],
    ), cfg)
    add_sheet(wb_r, SheetData("部门Sheet映射", ["部门", "Sheet名称"], sheet_map), cfg)
    save_workbook(wb_r, paths["report"])

    logger.info("输出完成：主结果=%s，未分配=%s，校验报告=%s",
                paths["main"].name, paths["unallocated"].name, paths["report"].name)
    return paths
