"""日期与账期解析：兼容 Excel 序列值与 ISO 文本串。"""
from __future__ import annotations

import re
from datetime import date, datetime, timedelta

EXCEL_EPOCH_1900 = date(1899, 12, 30)  # 含 1900 闰年补偿
EXCEL_EPOCH_1904 = date(1904, 1, 1)

ISO_RE = re.compile(r"^(\d{4})[-/](\d{1,2})[-/](\d{1,2})")
CN_RE = re.compile(r"^(\d{4})年(\d{1,2})月(\d{1,2})日?")


def parse_date(value, epoch_1904: bool = False) -> date | None:
    """把 Excel 序列值、datetime、date、ISO/CN 文本统一解析为 date。"""
    if value is None:
        return None
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        epoch = EXCEL_EPOCH_1904 if epoch_1904 else EXCEL_EPOCH_1900
        try:
            return epoch + timedelta(days=int(value))
        except OverflowError:
            return None
    s = str(value).strip()
    if not s:
        return None
    m = ISO_RE.match(s) or CN_RE.match(s)
    if m:
        try:
            return date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
        except ValueError:
            return None
    # 纯数字字符串按 Excel 序列值处理
    if re.fullmatch(r"\d{4,6}(\.\d+)?", s):
        return parse_date(float(s), epoch_1904)
    for fmt in ("%Y/%m/%d %H:%M", "%Y-%m-%d %H:%M:%S", "%Y%m%d"):
        try:
            return datetime.strptime(s, fmt).date()
        except ValueError:
            continue
    return None


def to_period(d: date) -> str:
    """账期 YYYYMM。"""
    return f"{d.year:04d}{d.month:02d}"


def month_sort_key(month: str):
    """月份显示值的排序键，兼容 YYYYMM / YYYY-MM / CN（如 10月）格式。"""
    nums = [int(x) for x in re.findall(r"\d+", str(month))]
    if len(nums) >= 2:
        return (nums[0], nums[1])
    if nums:
        return (0, nums[0])
    return (0, 0)
