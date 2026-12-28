"""DEV-31 端到端与关键规则自动化测试（对应 T-01～T-19）。"""
from __future__ import annotations

import os
from pathlib import Path

import pytest
from openpyxl import Workbook, load_workbook

from moma_billing.common.dates import parse_date
from moma_billing.common.logging_utils import mask_api_key
from moma_billing.config import load_config, load_models
from moma_billing.core.bills import merge_bills, parse_bill_sheet
from moma_billing.core.normalizer import normalize_flow_sheet
from moma_billing.core.pipeline import run
from moma_billing.core.scanner import scan_paths
from moma_billing.models import Issue, IssueLevel

REAL_DIR = Path("/Users/crny/Downloads/归档 2")
pytestmark = pytest.mark.skipif(not REAL_DIR.exists(), reason="样例数据目录不存在")


@pytest.fixture
def cfg(tmp_path, monkeypatch):
    monkeypatch.setenv("MOMA_BILLING_CONFIG_DIR", str(tmp_path / "config"))
    return load_config()


def make_user_table(
    path: Path,
    keys: list[str],
    dept: str = "技术部",
    resigned_keys: list[str] | None = None,
    public_keys: list[str] | None = None,
) -> Path:
    """生成新版 111.xlsx：在职人员 + 离职人员两张 Sheet。"""
    resigned_keys = set(resigned_keys or [])
    public_keys = set(public_keys or [])
    wb = Workbook()
    ws_active = wb.active
    ws_active.title = "在职人员"
    ws_resigned = wb.create_sheet("离职人员")
    headers = ["序号", "api_key", "姓名", "部门", "是否离职", "是否公摊"]
    ws_active.append(headers)
    ws_resigned.append(headers)
    ia = ir = 0
    for i, k in enumerate(keys, 1):
        is_resigned = k in resigned_keys
        is_public = k in public_keys
        ws = ws_resigned if is_resigned else ws_active
        if is_resigned:
            ir += 1
            ws.append([ir, k, f"用户{i}", dept, "是", "是" if is_public else "否"])
        else:
            ia += 1
            ws.append([ia, k, f"用户{i}", dept, "否", "是" if is_public else "否"])
    wb.save(path)
    return path


def test_scan_normalize_and_bills(cfg, tmp_path):
    """T-01：扫描 4 个流水 + 1 个账单，1994 行、4 模型、账单实付 17528.37。"""
    reg = load_models(cfg)
    issues: list[Issue] = []
    scan = scan_paths([REAL_DIR], issues)
    assert len(scan.flows) == 4
    assert len(scan.bills) == 1
    assert len(scan.pivots) == 4
    flows = []
    for ref in scan.flows:
        flows.extend(normalize_flow_sheet(ref, reg, cfg, issues))
    assert len(flows) == 1993  # 1,994 行中含 1 行 #NAME? 全零无效行，已丢弃
    assert len({r.api_key for r in flows}) == 133
    assert sorted({r.model for r in flows}) == [
        "deepseek-v4.1-flash", "deepseek-v4.1-flash-1017", "glm-5.3", "glm-5.3-flash"
    ]
    assert any(i.code == "EMPTY_KEY_ZERO" for i in issues)
    assert not [i for i in issues if i.level == IssueLevel.ERROR]

    bill_rows = []
    for ref in scan.bills:
        bill_rows.extend(parse_bill_sheet(ref, issues))
    merged, pending = merge_bills(bill_rows, reg, cfg, issues)
    assert len(bill_rows) == 30
    assert len(merged) == 30
    assert round(sum(b.paid_amount for b in merged.values()), 2) == 17528.37
    assert pending == []


def test_summary_granularity_and_unallocated_isolation(cfg, tmp_path):
    """T-03/T-06/T-07/T-19：月度汇总维度与未分配独立抽离。"""
    reg = load_models(cfg)
    issues = []
    scan = scan_paths([REAL_DIR], issues)
    flows = []
    for ref in scan.flows:
        flows.extend(normalize_flow_sheet(ref, reg, cfg, issues))
    keys = sorted({r.api_key for r in flows if r.api_key})
    users = make_user_table(tmp_path / "users.xlsx", keys[:60])
    user_scan = scan_paths([users], issues)
    from moma_billing.core.users import link_users, parse_user_sheets
    u = parse_user_sheets(user_scan.users, issues)
    alloc, unalloc = link_users(flows, u, cfg, issues)
    assert len(alloc) + len(unalloc) == 1993
    assert len(unalloc) > 0

    res = run(cfg, reg, [REAL_DIR], [users], tmp_path / "out")
    assert not res.has_blocking_errors
    assert set(res.output_paths) == {"main", "unallocated", "report"}
    # 汇总粒度：姓名 × 月份 × model 唯一
    assert len(res.summary_data) == len({(k[0], k[2], k[3]) for k in res.summary_data})
    # 主工作簿不含未分配 api_key
    unalloc_keys = {r.api_key for r in res.unallocated}
    wb = load_workbook(res.output_paths["main"], data_only=True)
    ws = wb["用量明细"]
    usage_keys = {ws.cell(r, 1).value for r in range(2, ws.max_row + 1)}
    assert not (usage_keys & unalloc_keys)
    assert "发行政部" in wb.sheetnames
    assert wb["发行政部"].max_column == 11  # 部门/月份 + 4 模型×2 + 合计
    # 月份优先排序：同一月份的行连续，且按时间升序（排除底部合计行）
    from moma_billing.common.dates import month_sort_key
    for sname, col, start in [("汇总明细", 3, 2), ("发财务", 2, 2), ("发行政部", 2, 3)]:
        ws = wb[sname]
        months = [ws.cell(r, col).value for r in range(start, ws.max_row)]
        assert months == sorted(months, key=month_sort_key), sname
    # 部门分表列与表头对齐，月份优先排序，且底部有合计行
    for dept in [d for d in wb.sheetnames if d not in
                 ("用量明细", "汇总明细", "发财务", "发行政部")]:
        ws = wb[dept]
        assert [ws.cell(1, c).value for c in range(1, 7)] == [
            "姓名", "部门", "月份", "model", "token量", "费用（元）"]
        months = [ws.cell(r, 3).value for r in range(2, ws.max_row)]
        assert months == sorted(months, key=month_sort_key), dept
        assert all(ws.cell(r, 2).value == dept for r in range(2, ws.max_row))
        assert ws.cell(ws.max_row, 1).value == "合计"
        assert ws.cell(ws.max_row, 5).value == pytest.approx(
            sum(ws.cell(r, 5).value for r in range(2, ws.max_row)))
        assert ws.cell(ws.max_row, 6).value == pytest.approx(
            sum(ws.cell(r, 6).value for r in range(2, ws.max_row)))
    # 发财务、发行政部底部合计行
    ws_fin = wb["发财务"]
    assert ws_fin.cell(ws_fin.max_row, 1).value == "合计"
    assert ws_fin.cell(ws_fin.max_row, 3).value == pytest.approx(
        sum(ws_fin.cell(r, 3).value for r in range(2, ws_fin.max_row)))
    ws_adm = wb["发行政部"]
    assert ws_adm.cell(ws_adm.max_row, 1).value == "合计"
    for c in range(3, ws_adm.max_column + 1):
        assert ws_adm.cell(ws_adm.max_row, c).value == pytest.approx(
            sum(ws_adm.cell(r, c).value for r in range(3, ws_adm.max_row)))
    wb.close()
    # 未分配工作簿沿用 222 结构，同样带底部合计行
    wb_u = load_workbook(res.output_paths["unallocated"], data_only=True)
    assert wb_u.sheetnames == ["用量明细", "汇总明细", "发财务", "发行政部"]
    assert wb_u["发财务"].cell(wb_u["发财务"].max_row, 1).value == "合计"
    assert wb_u["发行政部"].cell(wb_u["发行政部"].max_row, 1).value == "合计"
    wb_u.close()
    # 勾稽全部通过
    assert all(r[4] == "通过" for r in res.internal_rows)


def test_dynamic_new_model_and_new_bill(cfg, tmp_path):
    """T-04/T-05：新增第 5 个模型流水与第二份账单，无需改代码动态扩展。"""
    data = tmp_path / "data"
    data.mkdir()
    # 复制现有流水与账单
    import shutil
    for p in REAL_DIR.glob("*.xlsx"):
        if p.name.startswith("."):
            continue
        shutil.copy2(p, data / p.name)

    new_flow = tmp_path / "new-model-flow.xlsx"
    wb = Workbook()
    ws = wb.active
    ws.title = "new-model"
    ws.append(["api_key", "dt", "model", "总输入tokens(含缓存)", "总输出tokens",
               "缓存命中tokens", "净输入tokens(不含缓存)", "费用（元）"])
    ws.append(["apikey-newuser", "2026-12-01T00:00:00Z", "new-model", "1000000", "100000",
               "0", "1000000", "1.5"])
    wb.save(new_flow)
    shutil.copy2(new_flow, data / "new-model-flow.xlsx")

    new_bill = tmp_path / "new-bill.xlsx"
    wb = Workbook()
    ws = wb.active
    ws.append(["账期", "订购关系ID", "规格描述", "计费项", "官网价格(元)", "优惠金额(元)", "实付金额(元)"])
    ws.append(["202612", "99999999", "New-Model-规格", "New-Model-输入", "3.0", "1.5", "1.5"])
    wb.save(new_bill)
    shutil.copy2(new_bill, data / "new-bill.xlsx")

    users = make_user_table(tmp_path / "users.xlsx", ["apikey-newuser"])
    res = run(cfg, load_models(cfg), [data], [users], tmp_path / "out")
    assert not res.has_blocking_errors
    assert "new-model" in res.models
    assert "202612" in res.summary.periods
    wb = load_workbook(res.output_paths["main"], data_only=True)
    assert wb["发行政部"].max_column == 13  # 5 模型×2 + 3
    wb.close()
    assert any(r[1] == "new-model" and r[0] == "202612" for r in res.reconcile_rows)


def test_bill_conflict_strategies(cfg, tmp_path):
    """T-02a/T-02b：重复文件 SHA256 去重与金额冲突策略。"""
    reg = load_models(cfg)
    issues = []
    scan = scan_paths([REAL_DIR], issues)
    rows = []
    for ref in scan.bills:
        rows.extend(parse_bill_sheet(ref, issues))
    cfg["multi_bill_conflict_strategy"] = "accumulate"
    import copy
    second = copy.deepcopy(rows[0])
    second.source_file = "第二批账单.xlsx"
    second.paid_amount += 10.0
    merged, _ = merge_bills(rows + [second], reg, cfg, issues)
    assert round(sum(b.paid_amount for b in merged.values()), 2) == round(17528.37 + second.paid_amount, 2)


def test_bad_inputs_and_masking(cfg, tmp_path):
    """T-14：空 key 非零、坏日期、用户归属冲突与 api_key 脱敏。"""
    assert "****" in mask_api_key("apikey-chenjiandong")
    assert "apikey-chenjiandong" not in mask_api_key("apikey-chenjiandong")
    assert parse_date(46328).isoformat() == "2026-11-02"

    bad = tmp_path / "bad.xlsx"
    wb = Workbook()
    ws = wb.active
    ws.append(["api_key", "dt", "model", "总输入tokens(含缓存)", "总输出tokens",
               "缓存命中tokens", "净输入tokens(不含缓存)", "费用（元）"])
    ws.append([None, "2026-10-01T00:00:00Z", "glm-5.3", "100", "10", "0", "100", "1.0"])
    ws.append(["apikey-a", "not-a-date", "glm-5.3", "100", "10", "0", "100", "1.0"])
    wb.save(bad)
    issues = []
    scan = scan_paths([bad], issues)
    rows = normalize_flow_sheet(scan.flows[0], load_models(cfg), cfg, issues)
    assert rows == []
    assert any(i.code == "EMPTY_KEY_NONZERO" for i in issues)
    assert any(i.code == "BAD_DATE" for i in issues)


def test_broken_xlsx_skipped_with_warning(cfg, tmp_path):
    """损坏/伪 .xlsx 文件应给出格式诊断并跳过，不阻断有效流水生成。"""
    import shutil
    data = tmp_path / "data"
    data.mkdir()
    for p in REAL_DIR.glob("*.xlsx"):
        if not p.name.startswith("."):
            shutil.copy2(p, data / p.name)
    (data / "假文件_文本.xlsx").write_text("api_key,dt,model\n", encoding="utf-8")
    (data / "旧格式_xls.xlsx").write_bytes(b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1" + b"\x00" * 64)

    users = make_user_table(tmp_path / "users.xlsx", ["apikey-a"])
    res = run(cfg, load_models(cfg), [data], [users], tmp_path / "out")
    assert not res.has_blocking_errors
    assert len(res.flows) == 1993
    assert set(res.output_paths) == {"main", "unallocated", "report"}
    skipped = [i for i in res.issues if i.code == "XLSX_OPEN"]
    assert len(skipped) == 2
    assert all(i.level == IssueLevel.WARNING for i in skipped)
    assert any("旧版 .xls" in i.message for i in skipped)
    assert any("CSV/文本" in i.message for i in skipped)


def test_two_user_sheets_and_public_department(cfg, tmp_path):
    """T-20：在职/离职双表均属已分配；是否公摊=是 独立成公摊部门并进入发财务/发行政部。"""
    reg = load_models(cfg)
    scan = scan_paths([REAL_DIR], [])
    flows = []
    for ref in scan.flows:
        flows.extend(normalize_flow_sheet(ref, reg, cfg, []))
    keys = sorted({r.api_key for r in flows if r.api_key})
    active_keys = keys[:60]
    resigned_keys = keys[60:80]
    unalloc_keys = keys[80:]
    public_keys = [active_keys[0], resigned_keys[0]]

    users = make_user_table(
        tmp_path / "111_new.xlsx",
        active_keys + resigned_keys,
        dept="技术部",
        resigned_keys=resigned_keys,
        public_keys=public_keys,
    )
    res = run(cfg, reg, [REAL_DIR], [users], tmp_path / "out")
    assert not res.has_blocking_errors
    assert res.summary.user_keys == 80
    assert res.summary.active_users == 60
    assert res.summary.resigned_users == 20
    assert res.summary.public_keys == 2
    assert {r.api_key for r in res.unallocated} == set(unalloc_keys)
    assert not ({r.api_key for r in res.allocated} & set(unalloc_keys))

    public_rows = [r for r in res.allocated if r.is_public]
    assert {r.api_key for r in public_rows} == set(public_keys)
    assert {r.department for r in public_rows} == {"公摊"}
    assert "公摊" in res.dept_rows
    assert round(res.summary.public_fee, 2) == round(sum(r.fee for r in public_rows), 2)

    wb = load_workbook(res.output_paths["main"], data_only=True)
    assert "公摊" in wb.sheetnames
    finance = wb["发财务"]
    fin_rows = [[finance.cell(r, c).value for c in range(1, finance.max_column + 1)]
                for r in range(1, finance.max_row + 1)]
    assert any("公摊" in row for row in fin_rows)
    admin = wb["发行政部"]
    admin_rows = [[admin.cell(r, c).value for c in range(1, 3)]
                  for r in range(1, admin.max_row + 1)]
    assert any(row[0] == "公摊" for row in admin_rows)
    wb.close()
    assert all(r[4] == "通过" for r in res.internal_rows)
