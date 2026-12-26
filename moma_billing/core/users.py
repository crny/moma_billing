"""DEV-11 用户信息包中间表解析、api_key 关联与未分配剥离。

新版 111.xlsx 含「在职人员」「离职人员」两张 Sheet，表头统一为：
序号 / api_key / 姓名 / 部门 / 是否离职 / 是否公摊。

归属规则：
- 两张 Sheet 中任一处出现的 api_key 均为「已分配」；只有两表都不存在才算「未分配」。
- 「是否公摊」为「是」的 api_key 独立归入「公摊」部门（可配置），
  因此自动生成「公摊」部门分表，并出现在发财务、发行政部中；不做比例分摊。
"""
from __future__ import annotations

from typing import Dict, List, Tuple

from openpyxl import load_workbook

from moma_billing.common.excel_utils import iter_rows, normalize_header
from moma_billing.common.logging_utils import mask_api_key, setup_logger
from moma_billing.core.scanner import SheetRef
from moma_billing.models import FlowRow, Issue, IssueLevel, UserRow

logger = setup_logger()

USER_ALIASES = {
    "api_key": "api_key",
    "姓名": "name",
    "部门": "department",
    "备注": "remark",
    "是否离职": "is_resigned",
    "是否公摊": "is_public",
    "公摊": "is_public",
}

TRUE_TOKENS = {"是", "y", "yes", "true", "1", "√", "对", "公摊"}


def _as_bool(value: str) -> bool:
    return normalize_header(value) in TRUE_TOKENS


def _employment_status(sheet_name: str, resigned: bool) -> str:
    if resigned or "离职" in sheet_name:
        return "离职"
    if "在职" in sheet_name:
        return "在职"
    return ""


def parse_user_sheets(refs: List[SheetRef], issues: List[Issue]) -> Dict[str, UserRow]:
    """解析全部用户表 Sheet（在职人员 + 离职人员），返回 api_key -> UserRow。"""
    users: Dict[str, UserRow] = {}
    for ref in refs:
        fields = {USER_ALIASES[h]: idx for h, idx in ref.header_map.items() if h in USER_ALIASES}
        if "api_key" not in fields:
            issues.append(Issue(IssueLevel.ERROR, "USER_NO_KEY", "用户信息表缺少 api_key 列",
                                str(ref.path), ref.sheet_name, ref.header_row))
            continue
        if "is_public" not in fields:
            issues.append(Issue(IssueLevel.WARNING, "USER_NO_PUBLIC_COL",
                                "用户信息表缺少「是否公摊」列，所有账户按非公摊处理",
                                str(ref.path), ref.sheet_name, ref.header_row))
        wb = load_workbook(ref.path, data_only=True, read_only=True)
        try:
            ws = wb[ref.sheet_name]
            for row_idx, values in iter_rows(ws):
                if row_idx <= ref.header_row:
                    continue
                if not any(v is not None and str(v).strip() for v in values):
                    continue

                def get(field: str) -> str:
                    idx = fields.get(field)
                    v = values[idx] if idx is not None and idx < len(values) else None
                    return str(v).strip() if v is not None else ""

                key = get("api_key")
                if not key:
                    continue
                resigned = _as_bool(get("is_resigned"))
                row = UserRow(
                    api_key=key,
                    name=get("name"),
                    department=get("department"),
                    remark=get("remark"),
                    is_public=_as_bool(get("is_public")),
                    is_resigned=resigned,
                    employment_status=_employment_status(ref.sheet_name, resigned),
                    source_file=ref.path.name,
                    source_sheet=ref.sheet_name,
                    source_row=row_idx,
                )
                if key in users:
                    old = users[key]
                    if (old.name, old.department, old.is_public) != (
                        row.name, row.department, row.is_public
                    ):
                        issues.append(
                            Issue(IssueLevel.ERROR, "USER_CONFLICT",
                                  f"api_key {mask_api_key(key)} 归属冲突："
                                  f"{old.name}/{old.department}/公摊={old.is_public} vs "
                                  f"{row.name}/{row.department}/公摊={row.is_public}",
                                  ref.path.name, ref.sheet_name, row_idx)
                        )
                    continue
                users[key] = row
        finally:
            wb.close()
    logger.info("用户信息包中间表：%d 个 api_key（在职 %d / 离职 %d / 公摊 %d）",
                len(users),
                sum(1 for u in users.values() if u.employment_status == "在职"),
                sum(1 for u in users.values() if u.employment_status == "离职"),
                sum(1 for u in users.values() if u.is_public))
    return users


def link_users(
    flows: List[FlowRow],
    users: Dict[str, UserRow],
    config: Dict,
    issues: List[Issue],
) -> Tuple[List[FlowRow], List[FlowRow]]:
    """按 api_key 左连接，返回 (已分配, 未分配)。

    未分配 = 在职人员与离职人员两张表中均找不到的 api_key。
    公摊标记优先于部门列，统一归入独立的「公摊」部门。
    """
    allocated: List[FlowRow] = []
    unallocated: List[FlowRow] = []
    public_dept = config.get("public_department_name", "公摊")
    missing_dept = config.get("missing_department_name", "未指定部门")
    unalloc_dept = config.get("unallocated_department_name", "未分配")
    missing_keys: set[str] = set()
    public_keys: set[str] = set()

    for row in flows:
        user = users.get(row.api_key)
        if user is None:
            row.name = ""
            row.department = unalloc_dept
            row.is_public = False
            row.allocated = False
            unallocated.append(row)
            missing_keys.add(row.api_key)
        elif user.is_public:
            row.name = user.name or public_dept
            row.department = public_dept
            row.is_public = True
            row.allocated = True
            allocated.append(row)
            public_keys.add(row.api_key)
        else:
            row.name = user.name
            row.department = user.department or missing_dept
            row.is_public = False
            row.allocated = True
            allocated.append(row)

    if public_keys:
        issues.append(
            Issue(IssueLevel.INFO, "PUBLIC_ACCOUNTS",
                  f"共 {len(public_keys)} 个 api_key 标记为公摊，已独立归入「{public_dept}」部门")
        )
    for key in sorted(missing_keys):
        issues.append(
            Issue(IssueLevel.WARNING, "UNALLOCATED_KEY",
                  f"在职/离职人员表中均找不到 api_key {mask_api_key(key)}，已独立抽至未分配工作簿",
                  api_key=mask_api_key(key))
        )
    logger.info("用户关联：已分配 %d 行（公摊 %d 行 / %d 个 key），未分配 %d 行（%d 个 api_key）",
                len(allocated), sum(1 for r in allocated if r.is_public), len(public_keys),
                len(unallocated), len(missing_keys))
    return allocated, unallocated
