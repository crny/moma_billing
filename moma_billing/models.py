"""公共数据模型：贯穿扫描、标准化、汇总、导出与校验流程。"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from enum import Enum
from typing import Any, Dict, List, Optional


class IssueLevel(str, Enum):
    ERROR = "ERROR"      # 阻断错误
    WARNING = "WARNING"  # 警告，允许继续生成
    INFO = "INFO"        # 提示


@dataclass
class Issue:
    level: IssueLevel
    code: str
    message: str
    source_file: str = ""
    sheet: str = ""
    row: Optional[int] = None
    api_key: str = ""  # 已脱敏

    def as_dict(self) -> Dict[str, Any]:
        return {
            "级别": self.level.value,
            "代码": self.code,
            "说明": self.message,
            "来源文件": self.source_file,
            "Sheet": self.sheet,
            "行号": self.row or "",
            "api_key": self.api_key,
        }


@dataclass
class FlowRow:
    """标准化后的单条流水明细。"""
    api_key: str
    dt: date
    model: str
    gross_input: float = 0.0      # 总输入（含缓存）
    net_input: float = 0.0        # 净输入（不含缓存）
    cache_hit: float = 0.0        # 缓存命中
    output: float = 0.0           # 总输出
    night_gross_input: float = 0.0
    night_output: float = 0.0
    night_cache_hit: float = 0.0
    night_net_input: float = 0.0
    day_gross_input: float = 0.0
    day_output: float = 0.0
    day_cache_hit: float = 0.0
    day_net_input: float = 0.0
    fee: float = 0.0
    period: str = ""              # YYYYMM
    name: str = ""                # 用户信息包带出
    department: str = ""          # 用户信息包带出（属性列）
    is_public: bool = False       # 是否公摊账户（独立成「公摊」部门）
    allocated: bool = True        # 是否能在用户表中找到 api_key
    token_total: float = 0.0
    source_file: str = ""
    source_sheet: str = ""
    source_row: Optional[int] = None

    def __post_init__(self) -> None:
        if not self.period:
            self.period = f"{self.dt.year:04d}{self.dt.month:02d}"


@dataclass
class BillRow:
    """标准化后的单条账单明细。"""
    period: str
    order_id: str
    spec: str
    item: str = ""
    catalog_price: float = 0.0
    discount_amount: float = 0.0
    paid_amount: float = 0.0
    source_file: str = ""
    source_sheet: str = ""
    source_row: Optional[int] = None


@dataclass
class UserRow:
    api_key: str
    name: str = ""
    department: str = ""
    remark: str = ""
    is_public: bool = False       # 是否公摊（是 -> 独立「公摊」部门）
    is_resigned: bool = False     # 是否离职（来自离职人员 Sheet / 是否离职列）
    employment_status: str = ""   # 在职 | 离职
    source_file: str = ""
    source_sheet: str = ""
    source_row: Optional[int] = None


@dataclass
class ModelSpec:
    model_key: str
    display_name: str = ""
    bill_spec: str = ""
    order_id: str = ""
    discount: float = 1.0
    pricing: Dict[str, float] = field(default_factory=dict)
    filename_keywords: List[str] = field(default_factory=list)
    header_keywords: List[str] = field(default_factory=list)
    schema_version: int = 1

    def __post_init__(self) -> None:
        if not self.display_name:
            self.display_name = self.model_key


@dataclass
class SheetData:
    """待写出的单张 Sheet 内容。"""
    name: str
    headers: List[Any] = field(default_factory=list)
    rows: List[List[Any]] = field(default_factory=list)
    merged_ranges: List[str] = field(default_factory=list)
    header_rows: int = 1
    money_cols: List[int] = field(default_factory=list)
    token_cols: List[int] = field(default_factory=list)
    date_cols: List[int] = field(default_factory=list)
    total_row_index: Optional[int] = None


@dataclass
class RunSummary:
    flow_files: int = 0
    bill_files: int = 0
    flow_rows: int = 0
    bill_rows: int = 0
    models: List[str] = field(default_factory=list)
    periods: List[str] = field(default_factory=list)
    departments: List[str] = field(default_factory=list)
    user_keys: int = 0
    active_users: int = 0
    resigned_users: int = 0
    public_keys: int = 0
    public_fee: float = 0.0
    unallocated_keys: int = 0
    allocated_fee: float = 0.0
    unallocated_fee: float = 0.0
    bill_paid: float = 0.0
    issues: List[Issue] = field(default_factory=list)
