"""DEV-05 文件扫描与 Sheet 分类：按表头特征识别明细页/账单页/用户表/透视页。"""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, Iterable, List

from moma_billing.common.excel_utils import (
    diagnose_xlsx,
    file_sha256,
    first_nonempty_row,
    iter_xlsx_files,
    normalize_header,
    open_readonly,
)
from moma_billing.common.logging_utils import setup_logger
from moma_billing.models import Issue, IssueLevel

logger = setup_logger()

SHEET_FLOW = "flow"
SHEET_BILL = "bill"
SHEET_USER = "user"
SHEET_PIVOT = "pivot"
SHEET_UNKNOWN = "unknown"


@dataclass
class SheetRef:
    path: Path
    sheet_name: str
    header_row: int
    headers: List[str]
    kind: str
    epoch_1904: bool = False
    sha256: str = ""
    header_map: Dict[str, int] = field(default_factory=dict)

    @property
    def label(self) -> str:
        return f"{self.path.name} / {self.sheet_name}"


@dataclass
class ScanResult:
    flows: List[SheetRef] = field(default_factory=list)
    bills: List[SheetRef] = field(default_factory=list)
    users: List[SheetRef] = field(default_factory=list)
    pivots: List[SheetRef] = field(default_factory=list)
    unknowns: List[SheetRef] = field(default_factory=list)


def classify_sheet(headers: List[str]) -> str:
    hs = {normalize_header(h) for h in headers if h}
    joined = " ".join(hs)

    if any("求和项" in h or "计数项" in h for h in hs):
        return SHEET_PIVOT
    if "账期" in hs and ("订购关系id" in hs or "实付金额(元)" in hs):
        return SHEET_BILL
    # 用户信息包中间表：含 api_key + 姓名 + 部门，且不含流水/输出特征列
    if "api_key" in hs and "姓名" in hs and "部门" in hs and "dt" not in hs and "model" not in hs:
        return SHEET_USER
    # 流水明细：含 api_key 与 dt，且含费用或 token 指标
    if "api_key" in hs and "dt" in hs:
        if "费用(元)" in hs or "token" in joined or "输入" in joined or "净输入" in joined:
            return SHEET_FLOW
    if "token用量" in hs and "优惠后单价" in hs:
        return SHEET_PIVOT
    return SHEET_UNKNOWN


def scan_paths(paths: Iterable[Path], issues: List[Issue]) -> ScanResult:
    """扫描全部有效 xlsx 的所有 Sheet，按表头分类；文件 SHA256 去重。"""
    result = ScanResult()
    seen_hash: Dict[str, Path] = {}
    for path in iter_xlsx_files(paths):
        try:
            sha = file_sha256(path)
        except OSError as exc:
            issues.append(Issue(IssueLevel.ERROR, "FILE_READ", f"文件读取失败：{exc}", str(path)))
            continue
        if sha in seen_hash:
            issues.append(
                Issue(
                    IssueLevel.INFO,
                    "FILE_DUPLICATE",
                    f"与 {seen_hash[sha].name} 内容完全相同，已跳过",
                    str(path),
                )
            )
            continue
        seen_hash[sha] = path
        try:
            wb, epoch_1904 = open_readonly(path, data_only=True)
        except Exception as exc:
            hint = diagnose_xlsx(path)
            try:
                size_txt = f"{path.stat().st_size / 1024:.1f}KB"
            except OSError:
                size_txt = "未知大小"
            issues.append(
                Issue(
                    IssueLevel.WARNING,
                    "XLSX_OPEN",
                    f"[{path.name} · {size_txt}] 打开失败已跳过（{hint}）；"
                    f"请确认文件已完整下载/同步，并用 Excel 另存为 .xlsx：{exc}",
                    str(path),
                )
            )
            continue
        try:
            for ws in wb.worksheets:
                header_row, headers = first_nonempty_row(ws)
                if not headers:
                    continue
                kind = classify_sheet(headers)
                ref = SheetRef(
                    path=path,
                    sheet_name=ws.title,
                    header_row=header_row,
                    headers=headers,
                    kind=kind,
                    epoch_1904=epoch_1904,
                    sha256=sha,
                    header_map={normalize_header(h): i for i, h in enumerate(headers) if h},
                )
                if kind == SHEET_FLOW:
                    result.flows.append(ref)
                elif kind == SHEET_BILL:
                    result.bills.append(ref)
                elif kind == SHEET_USER:
                    result.users.append(ref)
                elif kind == SHEET_PIVOT:
                    result.pivots.append(ref)
                else:
                    result.unknowns.append(ref)
                    issues.append(
                        Issue(
                            IssueLevel.WARNING,
                            "SHEET_UNKNOWN",
                            "未识别的 Sheet，已跳过",
                            str(path),
                            ws.title,
                        )
                    )
        finally:
            wb.close()
        logger.info("扫描 %s：流水=%d 账单=%d 用户=%d 透视=%d", path.name,
                    len(result.flows), len(result.bills), len(result.users), len(result.pivots))
    return result
