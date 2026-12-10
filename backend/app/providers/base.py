from abc import ABC, abstractmethod
from typing import Any, Dict, List, Optional


def classify_board(code: str) -> str:
    """根据6位A股代码判断板块。"""
    c = code.strip()
    if c.startswith(("688", "689")):
        return "STAR"       # 科创板
    if c.startswith(("300", "301")):
        return "CHINEXT"    # 创业板
    if c.startswith(("8", "4", "92")):
        return "BSE"        # 北交所
    if c.startswith(("60", "00")):
        return "MAIN"       # 主板
    return "OTHER"


def is_valid_ashare_code(code: str) -> bool:
    """过滤非A股正股（剔除指数、ETF、债券等）。"""
    c = code.strip()
    if len(c) != 6 or not c.isdigit():
        return False
    return c.startswith((
        "600", "601", "603", "605", "688", "689",
        "000", "001", "002", "003", "300", "301",
        "8", "4", "92",
    ))


def to_bs_code(code: str) -> Optional[str]:
    c = code.strip()
    if c.startswith(("60", "688", "689")):
        return f"sh.{c}"
    if c.startswith(("00", "300", "301")):
        return f"sz.{c}"
    return None


def safe_float(val: Any, default: Optional[float] = None) -> Optional[float]:
    if val is None:
        return default
    try:
        if isinstance(val, str):
            s = val.strip().replace(",", "").replace("%", "")
            if not s or s in ("-", "--", "nan", "NaN", "None"):
                return default
            val = float(s)
        else:
            val = float(val)
        if val != val:  # NaN check
            return default
        return val
    except (ValueError, TypeError):
        return default


def safe_int(val: Any, default: int = 0) -> int:
    f = safe_float(val, None)
    return int(round(f)) if f is not None else default


def format_seal_time(val: Any) -> Optional[str]:
    if val is None:
        return None
    s = str(val).strip()
    if not s or s in ("-", "--", "nan", "None"):
        return None
    if ":" in s:
        return s[:8]
    digits = "".join(ch for ch in s if ch.isdigit())
    if len(digits) == 5:
        digits = "0" + digits
    if len(digits) >= 6:
        return f"{digits[0:2]}:{digits[2:4]}:{digits[4:6]}"
    return s


class BaseDataProvider(ABC):
    """统一数据源抽象层，方便后续无缝切换至 Tushare Pro 或 QMT。"""

    @abstractmethod
    def fetch_trade_calendar(self, start_date: str, end_date: str) -> List[Dict[str, Any]]:
        ...

    @abstractmethod
    def fetch_stock_list(self) -> List[Dict[str, Any]]:
        ...

    @abstractmethod
    def fetch_daily_bars(self, code: str, start_date: str, end_date: str) -> List[Dict[str, Any]]:
        ...
