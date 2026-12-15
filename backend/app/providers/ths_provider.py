"""
同花顺官方实时金融数据 API 提供者（参考 Hithink-Tech-Org/Financial-API / Fuyao 网关）。
Base URL: https://fuyao.aicubes.cn
Header:   X-api-key: <THS_API_KEY>

单位统一规范（与本项目 SQLite 一致）：
  - volume:   手 (100股)  [同花顺接口返回股，入库统一 / 100]
  - amount:   元 (CNY)    [同花顺接口字段名为 turnover]
  - turnover: 换手率 (%)  [同花顺接口字段名为 turnover_ratio_pct]
  - circ_mv:  流通市值(亿元) [同花顺 float_market_cap 为元，入库统一 / 1e8]
"""
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timedelta, timezone
import logging
import time
from typing import Any, Callable, Dict, List, Optional, Tuple

import requests

from app.config import THS_BASE_URL, load_ths_api_key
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
CST = timezone(timedelta(hours=8))


def to_ths_code(code: str) -> Optional[str]:
    """6位数字代码转为同花顺标准 thscode（如 600519.SH / 000001.SZ / 920000.BJ）。"""
    c = code.strip().upper()
    if "." in c:
        return c
    c = c.zfill(6)
    if c.startswith(("60", "688", "689")):
        return f"{c}.SH"
    if c.startswith(("00", "300", "301")):
        return f"{c}.SZ"
    if c.startswith(("8", "4", "92")):
        return f"{c}.BJ"
    return None


def date_str_to_cst_ms(date_str: str, end_of_day: bool = False) -> int:
    dt = datetime.strptime(date_str[:10], "%Y-%m-%d").replace(tzinfo=CST)
    if end_of_day:
        dt = dt.replace(hour=23, minute=59, second=59)
    return int(dt.timestamp() * 1000)


def cst_ms_to_date_str(ms: Any) -> Optional[str]:
    val = safe_float(ms)
    if val is None or val <= 0:
        return None
    return datetime.fromtimestamp(val / 1000.0, tz=CST).strftime("%Y-%m-%d")


class ThsFuyaoProvider(BaseDataProvider):
    """同花顺 Fuyao 官方实时 API 提供者。"""

    def __init__(self, base_url: str = THS_BASE_URL) -> None:
        self.base_url = base_url.rstrip("/")
        self._session = requests.Session()
        adapter = requests.adapters.HTTPAdapter(pool_connections=16, pool_maxsize=16)
        self._session.mount("https://", adapter)
        self._session.mount("http://", adapter)

    def get_key_status(self) -> Dict[str, Any]:
        key, src = load_ths_api_key()
        return {
            "configured": bool(key),
            "source": src,
            "base_url": self.base_url,
        }

    def is_configured(self) -> bool:
        key, _ = load_ths_api_key()
        return bool(key)

    def _headers(self) -> Dict[str, str]:
        key, _ = load_ths_api_key()
        if not key:
            raise RuntimeError("未检测到 THS_API_KEY，请在环境变量或 用户主目录 ~/env 中配置。")
        return {"X-api-key": key, "Accept": "application/json"}

    def _get(self, path: str, params: Optional[Dict[str, Any]] = None, retries: int = 2, timeout: float = 15.0) -> Any:
        url = f"{self.base_url}{path}"
        last_exc: Optional[Exception] = None
        for attempt in range(1, retries + 1):
            try:
                resp = self._session.get(url, headers=self._headers(), params=params, timeout=timeout)
                resp.raise_for_status()
                payload = resp.json()
                code = payload.get("code")
                if code == 0:
                    return payload.get("data")
                msg = payload.get("message") or payload.get("msg") or f"code={code}"
                # 参数/无数据类业务码不必重试
                if code in (1001, 1002, 1003, 2002, 2004, 404, 4040):
                    raise RuntimeError(f"THS API {path} error ({code}): {msg}")
                last_exc = RuntimeError(f"THS API {path} error ({code}): {msg}")
            except Exception as exc:
                last_exc = exc
                if "error (100" in str(exc) or "error (200" in str(exc) or "error (404" in str(exc):
                    raise
            if attempt < retries:
                time.sleep(0.8 * attempt)
        raise last_exc or RuntimeError(f"THS API {path} failed")

    # ------------------------------------------------------------------
    # 1. 交易日历
    # ------------------------------------------------------------------
    def fetch_trade_calendar(self, start_date: str, end_date: str) -> List[Dict[str, Any]]:
        data = self._get("/api/a-share/calendar/trading-days")
        items = (data or {}).get("item") or []
        rows: List[Dict[str, Any]] = []
        for it in items:
            raw_d = str(it.get("date") or "").strip()
            if len(raw_d) == 8 and raw_d.isdigit():
                d_str = f"{raw_d[0:4]}-{raw_d[4:6]}-{raw_d[6:8]}"
            else:
                d_str = cst_ms_to_date_str(it.get("date_ms")) or ""
            if d_str and start_date <= d_str <= end_date:
                rows.append({"trade_date": d_str, "is_open": True})
        return rows

    # ------------------------------------------------------------------
    # 2. 全市场实时行情快照（分页 500/页 并发，~1.5s 拉全市场 5500+ 只）
    # ------------------------------------------------------------------
    def fetch_spot_snapshot(self, thscodes: Optional[List[str]] = None) -> Tuple[List[Dict[str, Any]], Optional[str]]:
        """返回 (标准化快照列表, 快照对应的交易日 YYYY-MM-DD)。"""
        raw_items: List[Dict[str, Any]] = []
        snap_date: Optional[str] = None

        if thscodes:
            chunks = [thscodes[i:i + 100] for i in range(0, len(thscodes), 100)]
            for ch in chunks:
                data = self._get("/api/a-share/prices/snapshot", {"thscodes": ",".join(ch)})
                if not snap_date and data:
                    snap_date = cst_ms_to_date_str(data.get("timestamp"))
                raw_items.extend((data or {}).get("item") or [])
        else:
            page_size = 500
            first = self._get("/api/a-share/prices/snapshot", {"limit": page_size, "offset": 0})
            if not first:
                return [], None
            snap_date = cst_ms_to_date_str(first.get("timestamp"))
            total = safe_int(first.get("total"), 0)
            raw_items.extend(first.get("item") or [])

            offsets = list(range(page_size, total, page_size))
            if offsets:
                def _fetch_page(off: int):
                    d = self._get("/api/a-share/prices/snapshot", {"limit": page_size, "offset": off})
                    return (d or {}).get("item") or []

                with ThreadPoolExecutor(max_workers=6) as pool:
                    futs = [pool.submit(_fetch_page, off) for off in offsets]
                    for f in as_completed(futs):
                        try:
                            raw_items.extend(f.result())
                        except Exception as exc:
                            logger.warning("THS snapshot page failed: %s", exc)

        parsed: List[Dict[str, Any]] = []
        seen = set()
        for row in raw_items:
            code = str(row.get("ticker") or "").strip().zfill(6)
            if not is_valid_ashare_code(code) or code in seen:
                continue
            seen.add(code)
            vol_shares = safe_float(row.get("volume"), 0.0) or 0.0
            parsed.append({
                "code": code,
                "thscode": row.get("thscode") or to_ths_code(code),
                "name": str(row.get("name") or "").strip() or None,
                "open": safe_float(row.get("open_price")),
                "high": safe_float(row.get("high_price")),
                "low": safe_float(row.get("low_price")),
                "close": safe_float(row.get("last_price")),
                "pre_close": safe_float(row.get("prev_price")),
                "pct_chg": safe_float(row.get("price_change_ratio_pct")),
                "volume": round(vol_shares / 100.0, 2),          # 股 -> 手
                "amount": safe_float(row.get("turnover"), 0.0),  # 同花顺 turnover 为成交额(元)
                "turnover": safe_float(row.get("turnover_ratio_pct")),
                "total_mv": None,
                "circ_mv": None,
                "pe_ttm": None,
                "pb": None,
            })
        return parsed, snap_date

    def fetch_stock_list(self) -> List[Dict[str, Any]]:
        spot, _ = self.fetch_spot_snapshot()
        return [
            {
                "code": s["code"],
                "bs_code": to_bs_code(s["code"]),
                "name": s["name"] or s["code"],
                "board": classify_board(s["code"]),
                "is_st": ("ST" in (s["name"] or "").upper()) or ("退" in (s["name"] or "")),
                "is_active": True,
                "total_mv": None,
                "circ_mv": None,
            }
            for s in spot
        ]

    # ------------------------------------------------------------------
    # 3. 历史前复权日线（单股 + 20股批量并发）
    # ------------------------------------------------------------------
    def _parse_hist_series(self, code: str, raw_bars: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        bars: List[Dict[str, Any]] = []
        raw_sorted = sorted(raw_bars, key=lambda x: x.get("date_ms") or 0)
        prev_c: Optional[float] = None
        for r in raw_sorted:
            d_str = cst_ms_to_date_str(r.get("date_ms"))
            o = safe_float(r.get("open_price"))
            c = safe_float(r.get("close_price"))
            vol_shares = safe_float(r.get("volume"), 0.0) or 0.0
            if not d_str or o is None or c is None or vol_shares <= 0:
                if c is not None:
                    prev_c = c
                continue
            pct = round((c / prev_c - 1.0) * 100.0, 2) if (prev_c and prev_c > 0) else None
            bars.append({
                "code": code,
                "trade_date": d_str,
                "open": o,
                "high": safe_float(r.get("high_price"), max(o, c)),
                "low": safe_float(r.get("low_price"), min(o, c)),
                "close": c,
                "pre_close": prev_c,
                "volume": round(vol_shares / 100.0, 2),          # 股 -> 手
                "amount": safe_float(r.get("turnover"), 0.0),    # 元
                "turnover": safe_float(r.get("turnover_ratio_pct")),
                "pct_chg": pct,
                "pe_ttm": None,
                "pb": None,
                "source": "ths_fuyao",
            })
            prev_c = c
        return bars

    def fetch_daily_bars(self, code: str, start_date: str, end_date: str) -> List[Dict[str, Any]]:
        thscode = to_ths_code(code)
        if not thscode:
            return []
        data = self._get(
            "/api/a-share/prices/historical",
            {
                "thscode": thscode,
                "interval": "1d",
                "start": date_str_to_cst_ms(start_date, False),
                "end": date_str_to_cst_ms(end_date, True),
                "adjust": "forward",
            },
        )
        raw_bars = (data or {}).get("item") or []
        pure_code = thscode.split(".", 1)[0]
        return self._parse_hist_series(pure_code, raw_bars)

    def fetch_batch_daily_bars(
        self,
        codes: List[str],
        start_date: str,
        end_date: str,
        batch_size: int = 10,
        max_workers: int = 4,
        on_batch_done: Optional[Callable[[Dict[str, List[Dict[str, Any]]], int, int], None]] = None,
    ) -> Dict[str, Any]:
        """利用同花顺 /prices/historical-batch 接口并发批量拉取前复权日线（服务端单次上限 10 只）。"""
        batch_size = max(1, min(batch_size, 10))
        ths_list = [t for c in codes if (t := to_ths_code(c))]
        chunks = [ths_list[i:i + batch_size] for i in range(0, len(ths_list), batch_size)]
        start_ms = date_str_to_cst_ms(start_date, False)
        end_ms = date_str_to_cst_ms(end_date, True)

        ok_stocks = 0
        fail_stocks = 0
        processed = 0
        total = len(ths_list)

        def _fetch_chunk(chunk: List[str]) -> Dict[str, List[Dict[str, Any]]]:
            data = self._get(
                "/api/a-share/prices/historical-batch",
                {
                    "thscodes": ",".join(chunk),
                    "interval": "1d",
                    "start": start_ms,
                    "end": end_ms,
                    "adjust": "forward",
                },
                timeout=25.0,
            )
            out: Dict[str, List[Dict[str, Any]]] = {}
            for entry in (data or {}).get("item") or []:
                tc = str(entry.get("thscode") or "")
                pure = tc.split(".", 1)[0].zfill(6)
                out[pure] = self._parse_hist_series(pure, entry.get("item") or [])
            return out

        with ThreadPoolExecutor(max_workers=max_workers) as pool:
            futs = {pool.submit(_fetch_chunk, ch): ch for ch in chunks}
            for fut in as_completed(futs):
                ch = futs[fut]
                batch_res: Dict[str, List[Dict[str, Any]]] = {}
                try:
                    batch_res = fut.result()
                    for tc in ch:
                        pure = tc.split(".", 1)[0].zfill(6)
                        if batch_res.get(pure):
                            ok_stocks += 1
                        else:
                            fail_stocks += 1
                except Exception as exc:
                    logger.warning("THS historical-batch failed for %d stocks: %s", len(ch), exc)
                    fail_stocks += len(ch)
                processed += len(ch)
                if on_batch_done:
                    on_batch_done(batch_res, processed, total)

        return {"total": total, "ok": ok_stocks, "failed": fail_stocks}

    # ------------------------------------------------------------------
    # 4. 实时/历史 涨停池、炸板池、跌停池 + 官方涨停统计
    # ------------------------------------------------------------------
    def _fetch_paginated_pool(self, path: str, trade_date: str, extra_params: Optional[Dict[str, Any]] = None) -> List[Dict[str, Any]]:
        date_ms = date_str_to_cst_ms(trade_date, False)
        items: List[Dict[str, Any]] = []
        page = 1
        while True:
            params: Dict[str, Any] = {"date_ms": date_ms, "page": page, "size": 200}
            if extra_params:
                params.update(extra_params)
            try:
                data = self._get(path, params)
            except Exception as exc:
                logger.warning("THS %s (%s p%d) failed: %s", path, trade_date, page, exc)
                break
            batch = (data or {}).get("item") or []
            items.extend(batch)
            pag = (data or {}).get("pagination") or {}
            pages = safe_int(pag.get("pages"), 1)
            if page >= pages or not batch:
                break
            page += 1
        return items

    def fetch_limit_pools(self, trade_date: str) -> Dict[str, List[Dict[str, Any]]]:
        """拉取同花顺官方涨停池（含精确涨停原因）、炸板池、跌停池。"""
        result: Dict[str, List[Dict[str, Any]]] = {"zt": [], "prev_zt": [], "zbgc": [], "dt": []}

        # 涨停池
        for r in self._fetch_paginated_pool("/api/a-share/special-data/limit-up-pool", trade_date):
            code = str(r.get("ticker") or "").strip().zfill(6)
            if not is_valid_ashare_code(code):
                continue
            reason = str(r.get("limit_up_reason") or "").strip() or None
            # 用涨停原因首段作为高频精准题材标签，若为空留待股票行业补齐
            primary_theme = reason.split("+")[0].strip()[:24] if reason else None
            t_seal = format_seal_time(r.get("limit_up_time"))
            if t_seal and len(t_seal) == 5:
                t_seal = f"{t_seal}:00"
            result["zt"].append({
                "trade_date": trade_date,
                "pool_type": "zt",
                "code": code,
                "name": str(r.get("name") or "").strip(),
                "price": safe_float(r.get("last_price")),
                "pct_chg": safe_float(r.get("price_change_ratio_pct")),
                "amount": safe_float(r.get("turnover")),
                "circ_mv": None,
                "turnover": safe_float(r.get("turnover_ratio_pct")),
                "sealed_amount": safe_float(r.get("seal_money")),
                "first_seal_time": t_seal,
                "last_seal_time": t_seal,
                "open_times": safe_int(r.get("open_times"), 0),
                "limit_days": max(1, safe_int(r.get("continue_day_cnt"), 1)),
                "limit_stat": str(r.get("continue_day_text") or "").strip() or None,
                "industry": primary_theme,
                "reason": reason[:240] if reason else None,
            })

        # 炸板池
        for r in self._fetch_paginated_pool("/api/a-share/special-data/limit-break-pool", trade_date):
            code = str(r.get("ticker") or "").strip().zfill(6)
            if not is_valid_ashare_code(code):
                continue
            f_time = format_seal_time(r.get("first_seal_time"))
            l_time = format_seal_time(r.get("last_seal_time"))
            if f_time and len(f_time) == 5:
                f_time = f"{f_time}:00"
            if l_time and len(l_time) == 5:
                l_time = f"{l_time}:00"
            result["zbgc"].append({
                "trade_date": trade_date,
                "pool_type": "zbgc",
                "code": code,
                "name": str(r.get("name") or "").strip(),
                "price": safe_float(r.get("last_price")),
                "pct_chg": safe_float(r.get("price_change_ratio_pct")),
                "amount": safe_float(r.get("turnover")),
                "circ_mv": None,
                "turnover": safe_float(r.get("turnover_ratio_pct")),
                "sealed_amount": None,
                "first_seal_time": f_time,
                "last_seal_time": l_time,
                "open_times": safe_int(r.get("open_times"), 1),
                "limit_days": 0,
                "limit_stat": None,
                "industry": None,
                "reason": None,
            })

        # 跌停池
        for r in self._fetch_paginated_pool("/api/a-share/special-data/limit-down-pool", trade_date):
            code = str(r.get("ticker") or "").strip().zfill(6)
            if not is_valid_ashare_code(code):
                continue
            result["dt"].append({
                "trade_date": trade_date,
                "pool_type": "dt",
                "code": code,
                "name": str(r.get("name") or "").strip(),
                "price": safe_float(r.get("last_price")),
                "pct_chg": safe_float(r.get("price_change_ratio_pct")),
                "amount": safe_float(r.get("turnover")),
                "circ_mv": None,
                "turnover": safe_float(r.get("turnover_ratio_pct")),
                "sealed_amount": None,
                "first_seal_time": format_seal_time(r.get("first_limit_time")),
                "last_seal_time": format_seal_time(r.get("last_limit_time")),
                "open_times": safe_int(r.get("open_times"), 0),
                "limit_days": 0,
                "limit_stat": None,
                "industry": None,
                "reason": None,
            })

        return result

    def fetch_limit_statistics(self, trade_date: str) -> Optional[Dict[str, Any]]:
        """获取同花顺官方封板率、1进2/2进3晋级率统计。"""
        try:
            data = self._get("/api/a-share/special-data/limit-up-statistics", {"date": trade_date})
            if not data:
                return None
            p12 = None
            p23 = None
            for pb in data.get("page_boards") or []:
                lvl = pb.get("board_level")
                pr = safe_float(pb.get("promotion_rate"))
                if lvl == "two" and pr is not None:
                    p12 = round(pr * 100.0, 2)
                elif lvl == "three" and pr is not None:
                    p23 = round(pr * 100.0, 2)
            return {
                "seal_rate": safe_float(data.get("seal_rate")),
                "limit_up_count": safe_int(data.get("limit_up_stock_count"), 0),
                "open_count": safe_int(data.get("open_stock_count"), 0),
                "promote_1to2_rate": p12,
                "promote_2to3_rate": p23,
            }
        except Exception as exc:
            logger.warning("THS limit-up-statistics (%s) failed: %s", trade_date, exc)
            return None

    # ------------------------------------------------------------------
    # 5. 龙虎榜（含游资净买额与概念标签）
    # ------------------------------------------------------------------
    def fetch_lhb(self, trade_date: str) -> List[Dict[str, Any]]:
        try:
            data = self._get(
                "/api/a-share/special-data/dragon-tiger-list",
                {"board_type": "all", "date": trade_date},
            )
        except Exception as exc:
            logger.warning("THS dragon-tiger-list (%s) unavailable: %s", trade_date, exc)
            return []

        items = (data or {}).get("stock_items") or []
        out: List[Dict[str, Any]] = []
        for r in items:
            code = str(r.get("ticker") or "").strip().zfill(6)
            if not is_valid_ashare_code(code):
                continue
            chg_dec = safe_float(r.get("change"))
            pct_chg = round(chg_dec * 100.0, 2) if chg_dec is not None else None
            net_rate_dec = safe_float(r.get("net_rate"))
            concepts = [c.get("name") for c in (r.get("concept_list") or []) if c.get("name")]
            hm_net = safe_float(r.get("hot_money_net_value"))
            interp_parts = []
            if hm_net is not None and abs(hm_net) >= 1e6:
                interp_parts.append(f"游资净买{hm_net/1e4:+.0f}万")
            if concepts:
                interp_parts.append("题材:" + "/".join(concepts[:3]))
            if r.get("hot_rank"):
                interp_parts.append(f"人气#{r['hot_rank']}")

            out.append({
                "trade_date": trade_date,
                "code": code,
                "name": str(r.get("name") or "").strip(),
                "close": None,
                "pct_chg": pct_chg,
                "reason": "/".join(concepts[:4])[:240] if concepts else "同花顺龙虎榜上榜",
                "buy_amount": safe_float(r.get("buy_value"), 0.0),
                "sell_amount": safe_float(r.get("sell_value"), 0.0),
                "net_amount": safe_float(r.get("net_value"), 0.0),
                "lhb_amount_ratio": round(abs(net_rate_dec) * 100.0, 2) if net_rate_dec is not None else None,
                "interpretation": " · ".join(interp_parts)[:240] if interp_parts else None,
            })
        return out

    # ------------------------------------------------------------------
    # 6. 同花顺官方行业 & 概念指数实时表现
    # ------------------------------------------------------------------
    def fetch_concepts_and_industries(self, trade_date: str) -> List[Dict[str, Any]]:
        rows: List[Dict[str, Any]] = []
        for ctype, tag in (("industry", "industry"), ("concept", "cn_concept")):
            try:
                cat_data = self._get("/api/a-share-index/catalog/ths-index-list", {"tag": tag})
                catalog = (cat_data or {}).get("item") or []
                if not catalog:
                    continue
                name_map = {it["thscode"]: it["name"] for it in catalog if it.get("thscode") and it.get("name")}
                codes = list(name_map.keys())
                chunks = [codes[i:i + 100] for i in range(0, len(codes), 100)]

                def _fetch_idx_chunk(ch: List[str]):
                    d = self._get("/api/a-share-index/prices/snapshot", {"thscodes": ",".join(ch)})
                    return (d or {}).get("item") or []

                snap_items: List[Dict[str, Any]] = []
                with ThreadPoolExecutor(max_workers=4) as pool:
                    for f in as_completed([pool.submit(_fetch_idx_chunk, c) for c in chunks]):
                        try:
                            snap_items.extend(f.result())
                        except Exception:
                            pass

                for it in snap_items:
                    tc = it.get("thscode")
                    cname = name_map.get(tc)
                    if not cname:
                        continue
                    rows.append({
                        "trade_date": trade_date,
                        "concept_type": ctype,
                        "concept_code": tc,
                        "concept_name": cname,
                        "pct_chg": round(safe_float(it.get("price_change_ratio_pct"), 0.0) or 0.0, 2),
                        "turnover": None,
                        "up_count": 0,
                        "down_count": 0,
                        "leader_name": None,
                        "leader_pct": None,
                        "zt_count": 0,
                    })
            except Exception as exc:
                logger.warning("THS index %s snapshot failed: %s", tag, exc)
        return rows

    # ------------------------------------------------------------------
    # 7. 官方 9:25 实时集合竞价快照（含竞价涨幅、竞价金额、竞昨比、量比、流通市值）
    # ------------------------------------------------------------------
    def fetch_auction_snapshot(self, codes: List[str], stage: str = "final") -> Dict[str, Dict[str, Any]]:
        ths_list = [t for c in codes if (t := to_ths_code(c))]
        if not ths_list:
            return {}
        out: Dict[str, Dict[str, Any]] = {}
        for i in range(0, len(ths_list), 100):
            ch = ths_list[i:i + 100]
            try:
                data = self._get("/api/a-share/auction/snapshot", {"thscodes": ",".join(ch), "stage": stage})
            except Exception as exc:
                logger.warning("THS auction snapshot failed: %s", exc)
                continue
            for it in (data or {}).get("item") or []:
                pure = str(it.get("ticker") or "").strip().zfill(6)
                if not pure:
                    continue
                fmc = safe_float(it.get("float_market_cap"))
                last_p = safe_float(it.get("last_price"))
                pre_c = safe_float(it.get("pre_close_price"))
                curr_pct = round((last_p / pre_c - 1.0) * 100.0, 2) if (last_p and pre_c and pre_c > 0) else None
                out[pure] = {
                    "code": pure,
                    "name": it.get("name"),
                    "open": safe_float(it.get("auction_price")) or safe_float(it.get("open_price")),
                    "pre_close": pre_c,
                    "pct_chg": curr_pct,
                    "auction_pct": safe_float(it.get("auction_pct")),
                    "auction_amount_wan": round((safe_float(it.get("auction_amount"), 0.0) or 0.0) / 1e4, 1),
                    "auction_volume_ratio": safe_float(it.get("auction_volume_ratio")),
                    "auction_yesterday_ratio_pct": safe_float(it.get("auction_yesterday_ratio_pct")),
                    "auction_turnover_pct": safe_float(it.get("auction_turnover_pct")),
                    "auction_unmatched": safe_float(it.get("auction_unmatched")),
                    "circ_mv": round(fmc / 1e8, 2) if fmc and fmc > 0 else None,
                    "auction_phase": (data or {}).get("auction_phase"),
                }
        return out

    def fetch_auction_opportunities(self) -> List[Dict[str, Any]]:
        """获取同花顺实时集合竞价异动机会（如竞价抢筹）。"""
        try:
            data = self._get("/api/a-share/special-data/auction-stock-opportunities")
            return (data or {}).get("item") or []
        except Exception as exc:
            logger.warning("THS auction opportunities failed: %s", exc)
            return []

    # ------------------------------------------------------------------
    # 8. 指定代码批量实时快照（用于 14:45 实时热榜等百股级毫秒行情拉取）
    # ------------------------------------------------------------------
    def fetch_spot_by_codes(self, codes: List[str]) -> Dict[str, Dict[str, Any]]:
        ths_list = [t for c in dict.fromkeys(codes) if (t := to_ths_code(c))]
        if not ths_list:
            return {}
        out: Dict[str, Dict[str, Any]] = {}
        for i in range(0, len(ths_list), 100):
            ch = ths_list[i:i + 100]
            try:
                data = self._get("/api/a-share/prices/snapshot", {"thscodes": ",".join(ch)}, timeout=12.0)
            except Exception as exc:
                logger.warning("THS spot by codes failed: %s", exc)
                continue
            for it in (data or {}).get("item") or []:
                pure = str(it.get("ticker") or "").strip().zfill(6)
                if not is_valid_ashare_code(pure):
                    continue
                close_p = safe_float(it.get("last_price"))
                pre_c = safe_float(it.get("pre_close_price"))
                pct = safe_float(it.get("price_change_ratio_pct"))
                if pct is None and close_p and pre_c and pre_c > 0:
                    pct = round((close_p / pre_c - 1.0) * 100.0, 2)
                vol_shares = safe_float(it.get("volume"), 0.0) or 0.0
                amt = safe_float(it.get("turnover"), 0.0) or 0.0
                fmc = safe_float(it.get("float_market_cap"))
                turn = safe_float(it.get("turnover_ratio_pct"))
                if turn is None and amt > 0 and fmc and fmc > 0:
                    turn = round(amt / fmc * 100.0, 2)
                out[pure] = {
                    "code": pure,
                    "name": str(it.get("name") or "").strip(),
                    "open": safe_float(it.get("open_price")),
                    "high": safe_float(it.get("high_price")),
                    "low": safe_float(it.get("low_price")),
                    "close": close_p,
                    "pre_close": pre_c,
                    "pct_chg": round(pct, 2) if pct is not None else None,
                    "volume": round(vol_shares / 100.0, 2),
                    "amount": amt,
                    "amount_yi": round(amt / 1e8, 2),
                    "turnover": round(turn, 2) if turn is not None else None,
                    "circ_mv": round(fmc / 1e8, 2) if fmc and fmc > 0 else None,
                }
        return out

    # ------------------------------------------------------------------
    # 9. 同花顺官方热榜（A股热股榜单 / 飙升榜 / 历史热股排行）
    # ------------------------------------------------------------------
    def fetch_hot_stock_list(self, period: str = "day", limit: int = 100) -> List[Dict[str, Any]]:
        """查询同花顺官方 A 股热股榜单（period: 'day' 24小时榜 | 'hour' 小时实时榜）。"""
        p = "hour" if period == "hour" else "day"
        lim = max(1, min(100, int(limit)))
        data = self._get("/api/a-share/special-data/hot-stock-list", {"period": p, "limit": lim}, timeout=12.0)
        out: List[Dict[str, Any]] = []
        for it in (data or {}).get("item") or []:
            code = str(it.get("ticker") or "").strip().zfill(6)
            if not is_valid_ashare_code(code):
                continue
            out.append({
                "code": code,
                "name": str(it.get("name") or "").strip(),
                "rank": safe_int(it.get("rank"), 0),
                "heat": safe_float(it.get("heat")),
                "rank_change": safe_int(it.get("rank_change")) if it.get("rank_change") is not None else None,
                "rank_trend": it.get("rank_trend"),
            })
        return out

    def fetch_skyrocket_list(self, period: str = "day", limit: int = 100) -> List[Dict[str, Any]]:
        """查询同花顺官方 A 股热度排名飙升榜（period: 'day' | 'hour'）。"""
        p = "hour" if period == "hour" else "day"
        lim = max(1, min(100, int(limit)))
        data = self._get("/api/a-share/special-data/skyrocket-list", {"period": p, "limit": lim}, timeout=12.0)
        out: List[Dict[str, Any]] = []
        for it in (data or {}).get("item") or []:
            code = str(it.get("ticker") or "").strip().zfill(6)
            if not is_valid_ashare_code(code):
                continue
            out.append({
                "code": code,
                "name": str(it.get("name") or "").strip(),
                "rank": safe_int(it.get("rank"), 0),
                "heat": safe_float(it.get("heat")),
                "rank_change": safe_int(it.get("rank_change")) if it.get("rank_change") is not None else None,
                "rank_trend": it.get("rank_trend"),
            })
        return out

    def fetch_hot_stock_history(self, trade_date: str) -> List[Dict[str, Any]]:
        """按自然日返回同花顺官方历史热股榜 Top 30（支持近一年内）。"""
        try:
            data = self._get("/api/a-share/special-data/hot-stock-list-history", {"date": trade_date}, timeout=12.0)
        except Exception as exc:
            logger.warning("THS hot-stock-list-history (%s) unavailable: %s", trade_date, exc)
            return []
        out: List[Dict[str, Any]] = []
        for it in (data or {}).get("item") or []:
            code = str(it.get("ticker") or "").strip().zfill(6)
            if not is_valid_ashare_code(code):
                continue
            out.append({
                "code": code,
                "name": str(it.get("name") or "").strip(),
                "rank": safe_int(it.get("rank"), 0),
            })
        return out
