"""Excel 只读打开、Sheet 遍历、文件哈希与原子写出。"""
from __future__ import annotations

import hashlib
import os
import tempfile
from pathlib import Path
from typing import Iterable, Iterator, Tuple

from openpyxl import load_workbook, Workbook
from openpyxl.worksheet.worksheet import Worksheet

LOCK_PREFIXES = ("~$", ".~")
UTC_TEMP_PREFIXES = (".")


def is_valid_xlsx(path: Path) -> bool:
    if path.suffix.lower() != ".xlsx":
        return False
    name = path.name
    return not (name.startswith("~$") or name.startswith(".~"))


def iter_xlsx_files(paths: Iterable[Path]) -> Iterator[Path]:
    """递归展开目录，返回有效 xlsx（去重、排序、排除锁文件）。"""
    seen: set[Path] = set()
    for p in paths:
        p = Path(p)
        if p.is_dir():
            items = sorted(p.rglob("*.xlsx"))
        elif p.is_file():
            items = [p]
        else:
            continue
        for item in items:
            rp = item.resolve()
            if rp not in seen and is_valid_xlsx(item):
                seen.add(rp)
                yield item


def file_sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def diagnose_xlsx(path: Path) -> str:
    """对无法打开的 .xlsx 给出格式诊断，便于用户定位原因。"""
    try:
        with open(path, "rb") as f:
            head = f.read(512)
    except OSError:
        return "文件不可读"
    if not head:
        return "空文件"
    if head.startswith(b"PK\x03\x04"):
        return "zip 头正常但内部 XML 损坏或加密，请用 Excel 重新另存为 .xlsx"
    if head.startswith(b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"):
        return "实为旧版 .xls（OLE2）格式，请用 Excel 另存为 .xlsx"
    stripped = head.lstrip().lower()
    if stripped.startswith((b"<html", b"<!doctype", b"<table", b"<?xml")):
        return "实为 HTML/XML 网页表格，请用 Excel 另存为 .xlsx"
    if stripped.startswith((b"\xef\xbb\xbf",)) or b"," in head[:200] and b"\n" in head[:200]:
        return "疑似 CSV/文本文件改了 .xlsx 后缀，请用 Excel 另存为 .xlsx"
    return "非标准 xlsx 文件（可能损坏或扩展名不符），请用 Excel 打开后重新另存为 .xlsx"


def open_readonly(path: Path, data_only: bool = True):
    """以只读方式打开工作簿；返回 (workbook, epoch_1904)。"""
    wb = load_workbook(path, data_only=data_only, read_only=True)
    return wb, bool(wb.epoch is not None and wb.epoch.year == 1904)


def iter_rows(ws: Worksheet) -> Iterator[Tuple[int, list]]:
    for idx, row in enumerate(ws.iter_rows(values_only=True), 1):
        yield idx, list(row)


def first_nonempty_row(ws: Worksheet, max_scan: int = 15) -> Tuple[int, list[str]]:
    """返回首个非空行及其字符串化表头。"""
    for idx, row in iter_rows(ws):
        if idx > max_scan:
            break
        cells = [str(c).strip() if c is not None else "" for c in row]
        if any(cells):
            return idx, cells
    return 0, []


def normalize_header(s: str) -> str:
    """归一化括号、空格与常见全半角差异，用于表头识别。"""
    return (
        str(s).strip()
        .replace("（", "(")
        .replace("）", ")")
        .replace(" ", "")
        .replace("\u3000", "")
        .replace("\n", "")
        .lower()
    )


def atomic_save(wb: Workbook, out_path: Path) -> None:
    """先写临时文件再原子替换，避免失败产生半截输出。"""
    out_path = Path(out_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=".moma_", suffix=".xlsx", dir=str(out_path.parent))
    os.close(fd)
    try:
        wb.save(tmp)
        os.replace(tmp, out_path)
    finally:
        if os.path.exists(tmp):
            os.remove(tmp)
