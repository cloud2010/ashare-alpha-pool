import logging
import time
from typing import Any, Callable, Dict, List, Optional

import akshare as ak
import pandas as pd

from app.providers.base import (
    BaseDataProvider,
    classify_board,
    format_seal_time,
    is_valid_ashare_code,
    safe_float,
    safe_int,
    to_bs_code,
)

logger = logging.getLogger(__name__)


def _pick(row: Dict[str, Any], candidates: List[str], default: Any = None) -> Any:
    for key in candidates:
        if key in row and row[key] is not None:
            val = row[key]
            if isinstance(val, float) and val != val:
                continue
            return val
    return default


def _is_push2_rate_limit(exc: Exception) -> bool:
    name = type(exc).__name__
    msg = str(exc)
    return "Push2RateLimitError" in name or "push2" in msg.lower() or "临时限流" in msg


def _retry_call(fn: Callable[[], Any], retries: int = 2, delay: float = 1.2, name: str = "akshare") -> Any:
    last_exc = None
    for attempt in range(1, retries + 1):
        try:
            return fn()
        except Exception as exc:
            last_exc = exc
            # 遇到东财 push2 限流时绝对不立即重试，避免延长封禁时间，直接上抛走备用源
            if _is_push2_rate_limit(exc):
                logger.warning("%s hit Eastmoney push2 rate limit, skipping retries.", name)
                raise
            logger.warning("%s attempt %d/%d failed: %s", name, attempt, retries, exc)
            if attempt < retries:
                time.sleep(delay * attempt)
    raise last_exc  # type: ignore[misc]


def _normalize_code(raw: Any) -> str:
    s = str(raw or "").strip().lower()
    for prefix in ("sh", "sz", "bj"):
        if s.startswith(prefix) and len(s) >= 8:
            s = s[2:]
            break
    digits = "".join(ch for ch in s if ch.isdigit())
    return digits.zfill(6) if digits else ""


class AkShareProvider(BaseDataProvider):
    """AkShare 多源容错提供者（东财情绪池 + 同花顺板块 + 新浪/东财全市场快照 + 龙虎榜）。"""

    def fetch_trade_calendar(self, start_date: str, end_date: str) -> List[Dict[str, Any]]:
        cal_fn = getattr(ak, "calendar_trade_date_hist_sina", None) or getattr(ak, "tool_trade_date_hist_sina")
        df = _retry_call(cal_fn, name="calendar_trade_date_hist_sina")
        if df is None or df.empty:
            return []
        col = df.columns[0]
        dates = pd.to_datetime(df[col]).dt.strftime("%Y-%m-%d").tolist()
        return [
            {"trade_date": d, "is_open": True}
            for d in dates
            if start_date <= d <= end_date
        ]

    def fetch_stock_list(self) -> List[Dict[str, Any]]:
        """优先从全市场快照拿股票名单（含市值），退回 stock_info_a_code_name。"""
        try:
            spot = self.fetch_spot_snapshot()
            if len(spot) > 3000:
                return [
                    {
                        "code": s["code"],
                        "bs_code": to_bs_code(s["code"]),
                        "name": s["name"],
                        "board": classify_board(s["code"]),
                        "is_st": ("ST" in s["name"].upper()) or ("退" in s["name"]),
                        "is_active": True,
                        "total_mv": s["total_mv"],
                        "circ_mv": s["circ_mv"],
                    }
                    for s in spot
                ]
        except Exception as exc:
            logger.warning("fetch_stock_list via spot failed, fallback to stock_info_a_code_name: %s", exc)

        df = _retry_call(ak.stock_info_a_code_name, name="stock_info_a_code_name")
        if df is None or df.empty:
            return []
        out: List[Dict[str, Any]] = []
        for row in df.to_dict(orient="records"):
            code = _normalize_code(_pick(row, ["code", "代码"]))
            if not is_valid_ashare_code(code):
                continue
            name = str(_pick(row, ["name", "名称"], "")).strip()
            out.append({
                "code": code,
                "bs_code": to_bs_code(code),
                "name": name,
                "board": classify_board(code),
                "is_st": ("ST" in name.upper()) or ("退" in name),
                "is_active": True,
                "total_mv": None,
                "circ_mv": None,
            })
        return out

    def fetch_daily_bars_tx(self, code: str, start_date: str, end_date: str) -> List[Dict[str, Any]]:
        """腾讯财经前复权日线（不触发东财 push2 限流，单股约 0.4s，含成交量/成交额/换手率）。"""
        pure = _normalize_code(code)
        if pure.startswith(("60", "688", "689")):
            sym = f"sh{pure}"
        elif pure.startswith(("00", "300", "301")):
            sym = f"sz{pure}"
        elif pure.startswith(("8", "4", "92")):
            sym = f"bj{pure}"
        else:
            return []

        s_ymd = start_date.replace("-", "")
        e_ymd = end_date.replace("-", "")
        df = _retry_call(
            lambda: ak.stock_zh_a_hist_tx(symbol=sym, start_date=s_ymd, end_date=e_ymd, adjust="qfq"),
            retries=2,
            delay=0.8,
            name=f"stock_zh_a_hist_tx({sym})",
        )
        if df is None or df.empty:
            return []

        df = df.sort_values("date").reset_index(drop=True)
        df["pre_close"] = df["close"].shift(1)
        df["pct_chg"] = ((df["close"] / df["pre_close"] - 1.0) * 100.0).round(2)

        bars: List[Dict[str, Any]] = []
        for row in df.to_dict(orient="records"):
            d = str(row.get("date", ""))[:10]
            o = safe_float(row.get("open"))
            c = safe_float(row.get("close"))
            vol_shares = safe_float(row.get("volume"), 0.0) or 0.0
            if not d or o is None or c is None or vol_shares <= 0:
                continue
            turn_raw = safe_float(row.get("turnover"))
            # 腾讯换手率为小数比例（如 0.0106 = 1.06%），统一转为百分比
            turnover_pct = round(turn_raw * 100.0, 3) if turn_raw is not None else None
            bars.append({
                "code": pure,
                "trade_date": d,
                "open": o,
                "high": safe_float(row.get("high"), max(o, c)),
                "low": safe_float(row.get("low"), min(o, c)),
                "close": c,
                "pre_close": safe_float(row.get("pre_close")),
                "volume": round(vol_shares / 100.0, 2),  # 腾讯为股，统一转为手(100股)
                "amount": safe_float(row.get("amount"), 0.0),
                "turnover": turnover_pct,
                "pct_chg": safe_float(row.get("pct_chg")),
                "pe_ttm": None,
                "pb": None,
                "source": "tencent",
            })
        return bars

    def fetch_daily_bars(self, code: str, start_date: str, end_date: str) -> List[Dict[str, Any]]:
        """单只股票前复权日线：优先腾讯财经（稳且快），失败回退东财接口。"""
        try:
            bars = self.fetch_daily_bars_tx(code, start_date, end_date)
            if bars:
                return bars
        except Exception as exc:
            logger.warning("TX kline failed for %s (%s), fallback to EM.", code, exc)

        s_ymd = start_date.replace("-", "")
        e_ymd = end_date.replace("-", "")
        hist_fn = getattr(ak, "stock_zh_a_hist_em", None) or getattr(ak, "stock_zh_a_hist")
        df = _retry_call(
            lambda: hist_fn(
                symbol=code, period="daily", start_date=s_ymd, end_date=e_ymd, adjust="qfq"
            ),
            retries=1,
            name=f"stock_zh_a_hist_em({code})",
        )
        if df is None or df.empty:
            return []
        bars = []
        for row in df.to_dict(orient="records"):
            d = str(_pick(row, ["日期", "date"], ""))[:10]
            o = safe_float(_pick(row, ["开盘", "open"]))
            c = safe_float(_pick(row, ["收盘", "close"]))
            vol = safe_float(_pick(row, ["成交量", "volume"]), 0.0) or 0.0
            if not d or o is None or c is None or vol <= 0:
                continue
            bars.append({
                "code": code,
                "trade_date": d,
                "open": o,
                "high": safe_float(_pick(row, ["最高", "high"]), max(o, c)),
                "low": safe_float(_pick(row, ["最低", "low"]), min(o, c)),
                "close": c,
                "pre_close": None,
                "volume": vol,  # 东财接口已是手(100股)
                "amount": safe_float(_pick(row, ["成交额", "amount"]), 0.0),
                "turnover": safe_float(_pick(row, ["换手率", "turnover"])),
                "pct_chg": safe_float(_pick(row, ["涨跌幅", "pct_chg"])),
                "pe_ttm": None,
                "pb": None,
                "source": "akshare",
            })
        return bars

    def fetch_spot_snapshot(self, prefer_sina: bool = True) -> List[Dict[str, Any]]:
        """
        拉取全市场当日收盘快照（双源容错）：
        - 新浪 stock_zh_a_spot_sina：约 11 秒，不触发东财 push2 限流，极稳（成交量单位为股，自动转为手）。
        - 东财 stock_zh_a_spot_em：附带流通市值/换手率/PE/PB，但易触发 push2 限流。
        """
        if not prefer_sina:
            try:
                rows = self._fetch_spot_em()
                if len(rows) > 3000:
                    return rows
            except Exception as exc:
                logger.warning("Eastmoney spot failed (%s), switching to Sina spot.", exc)
            return self._fetch_spot_sina()

        # 默认优先新浪确保稳定不踩限流；失败时回退东财
        try:
            rows = self._fetch_spot_sina()
            if len(rows) > 3000:
                return rows
        except Exception as exc:
            logger.warning("Sina spot failed (%s), switching to Eastmoney spot.", exc)
        return self._fetch_spot_em()

    def _fetch_spot_sina(self) -> List[Dict[str, Any]]:
        spot_fn = getattr(ak, "stock_zh_a_spot_sina", None) or getattr(ak, "stock_zh_a_spot")
        df = _retry_call(spot_fn, retries=2, delay=1.5, name="stock_zh_a_spot_sina")
        if df is None or df.empty:
            return []
        items: List[Dict[str, Any]] = []
        for row in df.to_dict(orient="records"):
            code = _normalize_code(_pick(row, ["代码"]))
            if not is_valid_ashare_code(code):
                continue
            name = str(_pick(row, ["名称"], "")).strip()
            vol_shares = safe_float(_pick(row, ["成交量"]), 0.0) or 0.0
            items.append({
                "code": code,
                "name": name,
                "open": safe_float(_pick(row, ["今开"])),
                "high": safe_float(_pick(row, ["最高"])),
                "low": safe_float(_pick(row, ["最低"])),
                "close": safe_float(_pick(row, ["最新价"])),
                "pre_close": safe_float(_pick(row, ["昨收"])),
                "pct_chg": safe_float(_pick(row, ["涨跌幅"])),
                "volume": round(vol_shares / 100.0, 2),  # 新浪成交量单位为股，统一转为手(100股)
                "amount": safe_float(_pick(row, ["成交额"]), 0.0) or 0.0,
                "turnover": None,
                "total_mv": None,
                "circ_mv": None,
                "pe_ttm": None,
                "pb": None,
            })
        return items

    def _fetch_spot_em(self) -> List[Dict[str, Any]]:
        df = _retry_call(ak.stock_zh_a_spot_em, retries=1, name="stock_zh_a_spot_em")
        if df is None or df.empty:
            return []
        items: List[Dict[str, Any]] = []
        for row in df.to_dict(orient="records"):
            code = _normalize_code(_pick(row, ["代码"]))
            if not is_valid_ashare_code(code):
                continue
            name = str(_pick(row, ["名称"], "")).strip()
            total_mv_yuan = safe_float(_pick(row, ["总市值"]))
            circ_mv_yuan = safe_float(_pick(row, ["流通市值"]))
            items.append({
                "code": code,
                "name": name,
                "open": safe_float(_pick(row, ["今开"])),
                "high": safe_float(_pick(row, ["最高"])),
                "low": safe_float(_pick(row, ["最低"])),
                "close": safe_float(_pick(row, ["最新价"])),
                "pre_close": safe_float(_pick(row, ["昨收"])),
                "pct_chg": safe_float(_pick(row, ["涨跌幅"])),
                "volume": safe_float(_pick(row, ["成交量"]), 0.0) or 0.0,  # 东财已是手
                "amount": safe_float(_pick(row, ["成交额"]), 0.0) or 0.0,
                "turnover": safe_float(_pick(row, ["换手率"])),
                "total_mv": round(total_mv_yuan / 1e8, 2) if total_mv_yuan else None,
                "circ_mv": round(circ_mv_yuan / 1e8, 2) if circ_mv_yuan else None,
                "pe_ttm": safe_float(_pick(row, ["市盈率-动态"])),
                "pb": safe_float(_pick(row, ["市净率"])),
            })
        return items

    def fetch_limit_pools(self, trade_date: str) -> Dict[str, List[Dict[str, Any]]]:
        """拉取指定交易日的 涨停池(zt)、昨日涨停池(prev_zt)、炸板池(zbgc)、跌停池(dt)。"""
        yyyymmdd = trade_date.replace("-", "")
        result: Dict[str, List[Dict[str, Any]]] = {"zt": [], "prev_zt": [], "zbgc": [], "dt": []}

        endpoints = [
            ("zt", lambda: ak.stock_zt_pool_em(date=yyyymmdd)),
            ("prev_zt", lambda: ak.stock_zt_pool_previous_em(date=yyyymmdd)),
            ("zbgc", lambda: ak.stock_zt_pool_zbgc_em(date=yyyymmdd)),
            ("dt", lambda: ak.stock_zt_pool_dtgc_em(date=yyyymmdd)),
        ]

        for pool_type, fn in endpoints:
            try:
                df = _retry_call(fn, retries=2, delay=1.0, name=f"limit_pool_{pool_type}_{yyyymmdd}")
                if df is None or df.empty:
                    continue
                parsed: List[Dict[str, Any]] = []
                for row in df.to_dict(orient="records"):
                    code = _normalize_code(_pick(row, ["代码"]))
                    if not is_valid_ashare_code(code):
                        continue
                    circ_yuan = safe_float(_pick(row, ["流通市值"]))
                    parsed.append({
                        "trade_date": trade_date,
                        "pool_type": pool_type,
                        "code": code,
                        "name": str(_pick(row, ["名称"], "")).strip(),
                        "price": safe_float(_pick(row, ["最新价"])),
                        "pct_chg": safe_float(_pick(row, ["涨跌幅"])),
                        "amount": safe_float(_pick(row, ["成交额"])),
                        "circ_mv": round(circ_yuan / 1e8, 2) if circ_yuan and circ_yuan > 1e5 else circ_yuan,
                        "turnover": safe_float(_pick(row, ["换手率"])),
                        "sealed_amount": safe_float(_pick(row, ["封板资金", "板上成交额"])),
                        "first_seal_time": format_seal_time(_pick(row, ["首次封板时间"])),
                        "last_seal_time": format_seal_time(_pick(row, ["最后封板时间"])),
                        "open_times": safe_int(_pick(row, ["炸板次数", "开板次数", "撬板次数"]), 0),
                        "limit_days": safe_int(_pick(row, ["连板数", "昨日连板数", "连续跌停"]), 1 if pool_type == "zt" else 0),
                        "limit_stat": str(_pick(row, ["涨停统计"], "") or "") or None,
                        "industry": str(_pick(row, ["所属行业"], "") or "") or None,
                        "reason": None,
                    })
                result[pool_type] = parsed
            except Exception as exc:
                logger.warning("Fetch limit pool %s for %s failed: %s", pool_type, trade_date, exc)

        return result

    def fetch_concepts_and_industries(self, trade_date: str) -> List[Dict[str, Any]]:
        """
        优先使用同花顺接口（不触发东财 push2 限流，2秒出全）：
          - 行业板块：stock_board_industry_summary_ths
          - 概念板块：stock_fund_flow_concept_ths(symbol="即时")
        失败时回退东财接口。
        """
        rows: List[Dict[str, Any]] = []

        # 1. 行业板块（同花顺优先）
        ind_ok = False
        try:
            df = _retry_call(ak.stock_board_industry_summary_ths, retries=2, name="industry_ths")
            if df is not None and not df.empty:
                for row in df.to_dict(orient="records"):
                    cname = str(_pick(row, ["板块", "板块名称"], "")).strip()
                    if not cname:
                        continue
                    rows.append({
                        "trade_date": trade_date,
                        "concept_type": "industry",
                        "concept_code": None,
                        "concept_name": cname,
                        "pct_chg": safe_float(_pick(row, ["涨跌幅"])),
                        "turnover": None,
                        "up_count": safe_int(_pick(row, ["上涨家数"]), 0),
                        "down_count": safe_int(_pick(row, ["下跌家数"]), 0),
                        "leader_name": str(_pick(row, ["领涨股", "领涨股票"], "") or "") or None,
                        "leader_pct": safe_float(_pick(row, ["领涨股-涨跌幅", "领涨股票-涨跌幅"])),
                        "zt_count": 0,
                    })
                ind_ok = True
        except Exception as exc:
            logger.warning("THS industry summary failed (%s), trying EM fallback.", exc)

        if not ind_ok:
            try:
                df = _retry_call(ak.stock_board_industry_name_em, retries=1, name="industry_em")
                if df is not None and not df.empty:
                    for row in df.to_dict(orient="records"):
                        cname = str(_pick(row, ["板块名称"], "")).strip()
                        if not cname:
                            continue
                        rows.append({
                            "trade_date": trade_date,
                            "concept_type": "industry",
                            "concept_code": str(_pick(row, ["板块代码"], "") or "") or None,
                            "concept_name": cname,
                            "pct_chg": safe_float(_pick(row, ["涨跌幅"])),
                            "turnover": safe_float(_pick(row, ["换手率"])),
                            "up_count": safe_int(_pick(row, ["上涨家数"]), 0),
                            "down_count": safe_int(_pick(row, ["下跌家数"]), 0),
                            "leader_name": str(_pick(row, ["领涨股票"], "") or "") or None,
                            "leader_pct": safe_float(_pick(row, ["领涨股票-涨跌幅"])),
                            "zt_count": 0,
                        })
            except Exception as exc:
                logger.warning("EM industry fallback also failed: %s", exc)

        # 2. 概念板块（同花顺即时资金流概念榜优先，含380+概念涨跌幅与领涨股）
        con_ok = False
        try:
            con_fn = getattr(ak, "stock_fund_flow_concept_ths", None) or getattr(ak, "stock_fund_flow_concept")
            df = _retry_call(lambda: con_fn(symbol="即时"), retries=2, name="concept_ths")
            if df is not None and not df.empty:
                for row in df.to_dict(orient="records"):
                    cname = str(_pick(row, ["行业", "概念", "板块名称"], "")).strip()
                    if not cname:
                        continue
                    rows.append({
                        "trade_date": trade_date,
                        "concept_type": "concept",
                        "concept_code": None,
                        "concept_name": cname,
                        "pct_chg": safe_float(_pick(row, ["行业-涨跌幅", "涨跌幅"])),
                        "turnover": None,
                        "up_count": safe_int(_pick(row, ["公司家数"]), 0),
                        "down_count": 0,
                        "leader_name": str(_pick(row, ["领涨股", "领涨股票"], "") or "") or None,
                        "leader_pct": safe_float(_pick(row, ["领涨股-涨跌幅", "领涨股票-涨跌幅"])),
                        "zt_count": 0,
                    })
                con_ok = True
        except Exception as exc:
            logger.warning("THS concept flow failed (%s), trying EM fallback.", exc)

        if not con_ok:
            try:
                df = _retry_call(ak.stock_board_concept_name_em, retries=1, name="concept_em")
                if df is not None and not df.empty:
                    for row in df.to_dict(orient="records"):
                        cname = str(_pick(row, ["板块名称"], "")).strip()
                        if not cname:
                            continue
                        rows.append({
                            "trade_date": trade_date,
                            "concept_type": "concept",
                            "concept_code": str(_pick(row, ["板块代码"], "") or "") or None,
                            "concept_name": cname,
                            "pct_chg": safe_float(_pick(row, ["涨跌幅"])),
                            "turnover": safe_float(_pick(row, ["换手率"])),
                            "up_count": safe_int(_pick(row, ["上涨家数"]), 0),
                            "down_count": safe_int(_pick(row, ["下跌家数"]), 0),
                            "leader_name": str(_pick(row, ["领涨股票"], "") or "") or None,
                            "leader_pct": safe_float(_pick(row, ["领涨股票-涨跌幅"])),
                            "zt_count": 0,
                        })
            except Exception as exc:
                logger.warning("EM concept fallback also failed: %s", exc)

        return rows

    def fetch_lhb(self, trade_date: str) -> List[Dict[str, Any]]:
        """拉取指定交易日龙虎榜并按股票代码去重聚合。"""
        yyyymmdd = trade_date.replace("-", "")
        try:
            df = _retry_call(
                lambda: ak.stock_lhb_detail_em(start_date=yyyymmdd, end_date=yyyymmdd),
                retries=2,
                delay=1.0,
                name=f"lhb_{yyyymmdd}",
            )
        except Exception as exc:
            logger.warning("Fetch LHB for %s failed: %s", trade_date, exc)
            return []

        if df is None or df.empty:
            return []

        by_code: Dict[str, Dict[str, Any]] = {}
        for row in df.to_dict(orient="records"):
            code = _normalize_code(_pick(row, ["代码"]))
            if not is_valid_ashare_code(code):
                continue
            reason = str(_pick(row, ["上榜原因"], "") or "").strip()
            interp = str(_pick(row, ["解读"], "") or "").strip()
            if code not in by_code:
                by_code[code] = {
                    "trade_date": trade_date,
                    "code": code,
                    "name": str(_pick(row, ["名称"], "")).strip(),
                    "close": safe_float(_pick(row, ["收盘价"])),
                    "pct_chg": safe_float(_pick(row, ["涨跌幅"])),
                    "reason": reason[:240] if reason else None,
                    "buy_amount": safe_float(_pick(row, ["龙虎榜买入额"]), 0.0),
                    "sell_amount": safe_float(_pick(row, ["龙虎榜卖出额"]), 0.0),
                    "net_amount": safe_float(_pick(row, ["龙虎榜净买额"]), 0.0),
                    "lhb_amount_ratio": safe_float(_pick(row, ["龙虎榜成交额占比"])),
                    "interpretation": interp[:240] if interp else None,
                }
            else:
                existing = by_code[code]
                if reason and existing["reason"] and reason not in existing["reason"]:
                    existing["reason"] = f"{existing['reason']}; {reason}"[:240]
        return list(by_code.values())
