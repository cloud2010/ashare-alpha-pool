from contextlib import contextmanager
from datetime import date, timedelta
import logging
import threading
from typing import Any, Callable, Dict, List, Optional

import baostock as bs

from app.providers.base import (
    BaseDataProvider,
    classify_board,
    is_valid_ashare_code,
    safe_float,
    to_bs_code,
)

logger = logging.getLogger(__name__)


def _is_bs_ashare(bs_code: str) -> bool:
    """严格筛选沪深A股正股，剔除 sh.000xxx 指数与 sz.399xxx 指数。"""
    if not bs_code or "." not in bs_code:
        return False
    market, num = bs_code.split(".", 1)
    if market == "sh":
        return num.startswith(("600", "601", "603", "605", "688", "689"))
    if market == "sz":
        return num.startswith(("000", "001", "002", "003", "300", "301"))
    return False


class BaostockProvider(BaseDataProvider):
    """Baostock 历史前复权日线与股票基础信息提供者（免费、稳定、不限流）。"""

    _lock = threading.Lock()

    @contextmanager
    def session(self):
        with self._lock:
            lg = bs.login()
            if lg.error_code != "0":
                raise RuntimeError(f"Baostock login failed: {lg.error_msg}")
            try:
                yield bs
            finally:
                try:
                    bs.logout()
                except Exception:
                    pass

    def fetch_trade_calendar(self, start_date: str, end_date: str) -> List[Dict[str, Any]]:
        with self.session():
            rs = bs.query_trade_dates(start_date=start_date, end_date=end_date)
            if rs.error_code != "0":
                raise RuntimeError(f"Baostock query_trade_dates failed: {rs.error_msg}")
            rows: List[Dict[str, Any]] = []
            while rs.next():
                r = rs.get_row_data()
                rows.append({
                    "trade_date": r[0],
                    "is_open": str(r[1]) == "1",
                })
            return rows

    def fetch_stock_list(self, ref_date: Optional[str] = None) -> List[Dict[str, Any]]:
        """获取沪深A股列表并附加申万/证监会行业分类。"""
        with self.session():
            # 1. 拉取行业映射（单次调用即可拿到全市场行业）
            industry_map: Dict[str, str] = {}
            rs_ind = bs.query_stock_industry()
            if rs_ind.error_code == "0":
                while rs_ind.next():
                    row = rs_ind.get_row_data()
                    # [updateDate, code, code_name, industry, industryClassification]
                    if len(row) >= 4 and row[1] and row[3]:
                        industry_map[row[1]] = row[3]

            # 2. 找到最近有数据的交易日
            query_days: List[str] = []
            if ref_date:
                query_days.append(ref_date)
            today = date.today()
            for offset in range(0, 15):
                d_str = (today - timedelta(days=offset)).isoformat()
                if d_str not in query_days:
                    query_days.append(d_str)

            stocks: List[Dict[str, Any]] = []
            for d_str in query_days:
                rs = bs.query_all_stock(day=d_str)
                if rs.error_code != "0":
                    continue
                temp: List[Dict[str, Any]] = []
                while rs.next():
                    row = rs.get_row_data()
                    # [code, tradeStatus, code_name]
                    bs_code = row[0]
                    if not _is_bs_ashare(bs_code):
                        continue
                    code = bs_code.split(".", 1)[1]
                    if not is_valid_ashare_code(code):
                        continue
                    name = (row[2] or "").strip()
                    is_st = ("ST" in name.upper()) or ("退" in name)
                    temp.append({
                        "code": code,
                        "bs_code": bs_code,
                        "name": name,
                        "board": classify_board(code),
                        "industry": industry_map.get(bs_code),
                        "is_st": is_st,
                        "is_active": True,
                    })
                if len(temp) > 3000:
                    stocks = temp
                    logger.info("Baostock fetched %d A-share stocks using day=%s", len(stocks), d_str)
                    break

            return stocks

    def fetch_daily_bars(self, code: str, start_date: str, end_date: str) -> List[Dict[str, Any]]:
        bs_code = code if "." in code else to_bs_code(code)
        if not bs_code:
            return []
        with self.session():
            return self._query_single_bars(bs_code, start_date, end_date)

    def fetch_batch_daily_bars(
        self,
        bs_codes: List[str],
        start_date: str,
        end_date: str,
        on_stock_done: Optional[Callable[[str, List[Dict[str, Any]], int, int], None]] = None,
    ) -> Dict[str, Any]:
        """在单次 Baostock 登录会话内批量拉取历史前复权日线，极大减少握手开销。"""
        total = len(bs_codes)
        ok_count = 0
        fail_codes: List[str] = []

        with self.session():
            for idx, bs_code in enumerate(bs_codes, start=1):
                try:
                    bars = self._query_single_bars(bs_code, start_date, end_date)
                    ok_count += 1
                    if on_stock_done:
                        on_stock_done(bs_code, bars, idx, total)
                except Exception as exc:
                    fail_codes.append(bs_code)
                    logger.warning("Baostock fetch failed for %s: %s", bs_code, exc)
                    if on_stock_done:
                        on_stock_done(bs_code, [], idx, total)

        return {"total": total, "ok": ok_count, "failed": len(fail_codes), "fail_codes": fail_codes[:50]}

    @staticmethod
    def _query_single_bars(bs_code: str, start_date: str, end_date: str) -> List[Dict[str, Any]]:
        fields = "date,code,open,high,low,close,preclose,volume,amount,turn,tradestatus,pctChg,peTTM,pbMRQ"
        rs = bs.query_history_k_data_plus(
            bs_code,
            fields,
            start_date=start_date,
            end_date=end_date,
            frequency="d",
            adjustflag="2",  # 2 = 前复权(qfq)
        )
        if rs.error_code != "0":
            raise RuntimeError(f"query_history_k_data_plus error {rs.error_code}: {rs.error_msg}")

        pure_code = bs_code.split(".", 1)[1]
        bars: List[Dict[str, Any]] = []
        while rs.next():
            r = rs.get_row_data()
            # 过滤停牌日
            if r[10] != "1":
                continue
            o = safe_float(r[2])
            h = safe_float(r[3])
            l = safe_float(r[4])
            c = safe_float(r[5])
            vol_shares = safe_float(r[7], 0.0) or 0.0
            if o is None or c is None or vol_shares <= 0:
                continue
            bars.append({
                "code": pure_code,
                "trade_date": r[0],
                "open": o,
                "high": h if h is not None else max(o, c),
                "low": l if l is not None else min(o, c),
                "close": c,
                "pre_close": safe_float(r[6]),
                "volume": round(vol_shares / 100.0, 2),  # 统一转为手(100股)
                "amount": safe_float(r[8], 0.0),         # 元
                "turnover": safe_float(r[9]),            # %
                "pct_chg": safe_float(r[11]),            # %
                "pe_ttm": safe_float(r[12]),
                "pb": safe_float(r[13]),
                "source": "baostock",
            })
        return bars
