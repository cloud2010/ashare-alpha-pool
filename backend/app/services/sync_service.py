from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import date, datetime, timedelta
import json
import logging
import threading
from typing import Any, Dict, List, Optional

from sqlalchemy import desc, func, select
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.orm import Session

from app.db import session_scope
from app.models import (
    ConceptDaily,
    DailyBar,
    LhbDaily,
    LimitPoolDaily,
    SocialHotDaily,
    Stock,
    SyncLog,
    TradeCalendar,
)
from app.providers.akshare_provider import AkShareProvider
from app.providers.baostock_provider import BaostockProvider
from app.providers.base import classify_board, to_bs_code
from app.providers.social_hot_provider import SocialHotProvider, rank_to_score
from app.providers.ths_provider import ThsFuyaoProvider, to_ths_code
from app.services.pool_service import evaluate_all_performance, run_all_engines
from app.services.short_term_engine import compute_sentiment_and_themes

logger = logging.getLogger(__name__)


class SyncManager:
    """统一管理同花顺实时 API（主源）及 AkShare/Baostock（备用源）的增量与历史前复权回补。"""

    def __init__(self) -> None:
        self.ths_provider = ThsFuyaoProvider()
        self.social_hot_provider = SocialHotProvider(self.ths_provider)
        self.bs_provider = BaostockProvider()
        self.ak_provider = AkShareProvider()
        self._task_lock = threading.Lock()
        self._active_task: Optional[Dict[str, Any]] = None

    def get_source_info(self) -> Dict[str, Any]:
        ths_status = self.ths_provider.get_key_status()
        xq_status = self.social_hot_provider.get_xueqiu_status()
        return {
            "primary": "ths" if ths_status["configured"] else "akshare",
            "ths": ths_status,
            "xueqiu": xq_status,
        }

    def get_live_status(self) -> Dict[str, Any]:
        with self._task_lock:
            return dict(self._active_task) if self._active_task else {"running": False}

    def _set_live_status(self, **kwargs: Any) -> None:
        with self._task_lock:
            if self._active_task is None:
                self._active_task = {"running": True}
            self._active_task.update(kwargs)

    def _clear_live_status(self) -> None:
        with self._task_lock:
            self._active_task = None

    @staticmethod
    def _upsert_rows(db: Session, model: Any, rows: List[Dict[str, Any]], pk_cols: List[str], chunk_size: int = 500) -> int:
        if not rows:
            return 0
        total = 0
        for i in range(0, len(rows), chunk_size):
            batch = rows[i:i + chunk_size]
            stmt = sqlite_insert(model).values(batch)
            update_cols = {
                c: getattr(stmt.excluded, c)
                for c in batch[0].keys()
                if c not in pk_cols
            }
            if update_cols:
                stmt = stmt.on_conflict_do_update(index_elements=pk_cols, set_=update_cols)
            else:
                stmt = stmt.on_conflict_do_nothing(index_elements=pk_cols)
            db.execute(stmt)
            total += len(batch)
        return total

    # ------------------------------------------------------------------
    # 交易日历与最新交易日
    # ------------------------------------------------------------------
    def sync_trade_calendar(self, db: Session, start_year: int = 2023) -> int:
        start_date = f"{start_year}-01-01"
        end_date = f"{date.today().year + 1}-12-31"
        rows: List[Dict[str, Any]] = []
        if self.ths_provider.is_configured():
            try:
                rows = self.ths_provider.fetch_trade_calendar(start_date, end_date)
            except Exception as exc:
                logger.warning("THS calendar failed, fallback to Baostock/AkShare: %s", exc)
        if not rows:
            try:
                rows = self.bs_provider.fetch_trade_calendar(start_date, end_date)
            except Exception as exc:
                logger.warning("Baostock calendar failed, fallback to AkShare Sina: %s", exc)
                rows = self.ak_provider.fetch_trade_calendar(start_date, end_date)
        if not rows:
            return 0
        cnt = self._upsert_rows(db, TradeCalendar, rows, ["trade_date"])
        db.commit()
        return cnt

    def get_latest_open_trade_date(self, db: Session, include_today_before_close: bool = True) -> str:
        now = datetime.now()
        today_str = now.strftime("%Y-%m-%d")
        cutoff = today_str
        # 若早盘9:25之前或显式只看已收盘日，回退至前一个交易日
        if not include_today_before_close and (now.hour < 15 or (now.hour == 15 and now.minute < 5)):
            cutoff = (now.date() - timedelta(days=1)).isoformat()
        elif now.hour < 9 or (now.hour == 9 and now.minute < 25):
            cutoff = (now.date() - timedelta(days=1)).isoformat()

        latest = db.scalar(
            select(TradeCalendar.trade_date)
            .where(TradeCalendar.is_open == True, TradeCalendar.trade_date <= cutoff)  # noqa: E712
            .order_by(desc(TradeCalendar.trade_date))
            .limit(1)
        )
        if latest:
            return latest
        self.sync_trade_calendar(db)
        latest = db.scalar(
            select(TradeCalendar.trade_date)
            .where(TradeCalendar.is_open == True, TradeCalendar.trade_date <= cutoff)  # noqa: E712
            .order_by(desc(TradeCalendar.trade_date))
            .limit(1)
        )
        return latest or cutoff

    def get_recent_open_dates(self, db: Session, end_date: str, n: int = 5) -> List[str]:
        dates = db.scalars(
            select(TradeCalendar.trade_date)
            .where(TradeCalendar.is_open == True, TradeCalendar.trade_date <= end_date)  # noqa: E712
            .order_by(desc(TradeCalendar.trade_date))
            .limit(n)
        ).all()
        return list(reversed(dates))

    # ------------------------------------------------------------------
    # 核心任务 1：同花顺实时 API 同步（盘中实时 / 盘后全量均支持）
    # ------------------------------------------------------------------
    def run_daily_sync_ths(
        self,
        trade_date: Optional[str] = None,
        recent_sentiment_days: int = 5,
        run_engines: bool = True,
    ) -> Dict[str, Any]:
        if not self.ths_provider.is_configured():
            raise RuntimeError("未检测到 THS_API_KEY，无法使用同花顺实时 API")

        with self._task_lock:
            if self._active_task and self._active_task.get("running"):
                raise RuntimeError(f"已有任务运行中: {self._active_task.get('task_type')}")
            self._active_task = {
                "running": True,
                "task_type": "daily_ths",
                "progress": 5,
                "message": "初始化同花顺实时 API 同步...",
                "started_at": datetime.now().isoformat(timespec="seconds"),
            }

        log_id: Optional[int] = None
        warnings: List[str] = []
        stats: Dict[str, Any] = {"source": "ths_fuyao"}

        try:
            with session_scope() as db:
                log = SyncLog(task_type="daily_ths", status="running", progress=5, message="连接同花顺实时 API...")
                db.add(log)
                db.flush()
                log_id = log.id

                # 1. 交易日历（确保涵盖当前日期）
                self.sync_trade_calendar(db)

                # 2. 全市场实时快照（~1.5秒拿全市场 5500+ 只实时价格与成交额）
                self._set_live_status(progress=15, message="拉取同花顺全市场实时行情快照 (5500+只)...")
                spot_rows, snap_date = self.ths_provider.fetch_spot_snapshot()
                target_date = trade_date or snap_date or self.get_latest_open_trade_date(db, include_today_before_close=True)
                stats["trade_date"] = target_date
                stats["spot_count"] = len(spot_rows)

                spot_map: Dict[str, Dict[str, Any]] = {s["code"]: s for s in spot_rows}
                spot_breadth: Optional[Dict[str, Any]] = None

                if spot_rows:
                    existing_names = dict(db.execute(select(Stock.code, Stock.name)).all())
                    stock_updates = []
                    daily_inserts = []
                    up_cnt = 0
                    down_cnt = 0
                    total_amount_yuan = 0.0

                    for s in spot_rows:
                        pct = s["pct_chg"]
                        if pct is not None:
                            if pct > 0:
                                up_cnt += 1
                            elif pct < 0:
                                down_cnt += 1
                        total_amount_yuan += s["amount"] or 0.0

                        name = s["name"] or existing_names.get(s["code"]) or s["code"]
                        stock_updates.append({
                            "code": s["code"],
                            "bs_code": to_bs_code(s["code"]),
                            "name": name,
                            "board": classify_board(s["code"]),
                            "is_st": ("ST" in name.upper()) or ("退" in name),
                            "is_active": True,
                            "total_mv": None,
                            "circ_mv": None,
                        })

                        # 快照归属日期与目标日期一致时，写入当日日线（支持盘中实时刷新！）
                        if (snap_date == target_date or not trade_date) and s["close"] and s["open"] and (s["volume"] or 0) > 0:
                            daily_inserts.append({
                                "code": s["code"],
                                "trade_date": target_date,
                                "open": s["open"],
                                "high": s["high"] or max(s["open"], s["close"]),
                                "low": s["low"] or min(s["open"], s["close"]),
                                "close": s["close"],
                                "pre_close": s["pre_close"],
                                "pct_chg": round(pct, 2) if pct is not None else None,
                                "volume": s["volume"],
                                "amount": s["amount"],
                                "turnover": s["turnover"],
                                "pe_ttm": None,
                                "pb": None,
                                "source": "ths_fuyao",
                            })

                    self._upsert_stock_preserving_meta(db, stock_updates)
                    if daily_inserts:
                        self._upsert_rows(db, DailyBar, daily_inserts, ["code", "trade_date"])
                        stats["daily_bars_upserted"] = len(daily_inserts)
                    spot_breadth = {
                        "total_amount": round(total_amount_yuan / 1e8, 2),
                        "up_count": up_cnt,
                        "down_count": down_cnt,
                    }
                    db.commit()

                # 3. 同步近 N+1 个交易日（多取1天便于合成首日的 prev_zt 昨日涨停表现）
                recent_dates = self.get_recent_open_dates(db, target_date, n=max(2, recent_sentiment_days + 1))
                if target_date not in recent_dates:
                    recent_dates.append(target_date)

                total_zt = 0
                total_lhb = 0
                zt_by_date: Dict[str, List[Dict[str, Any]]] = {}

                for idx, d in enumerate(recent_dates):
                    prog = 28 + int((idx / max(len(recent_dates), 1)) * 40)
                    self._set_live_status(progress=prog, message=f"拉取同花顺 {d} 涨停/炸板/跌停池、统计与龙虎榜...")
                    pools = self.ths_provider.fetch_limit_pools(d)
                    zt_by_date[d] = pools["zt"]

                    # 用同花顺快照/数据库补全涨停股的成交额、行业名称，并在目标日批量拉取竞价快照拿精确流通市值
                    if pools["zt"]:
                        zt_codes = [r["code"] for r in pools["zt"]]
                        bar_map = {
                            b.code: b
                            for b in db.scalars(
                                select(DailyBar).where(DailyBar.trade_date == d, DailyBar.code.in_(zt_codes))
                            ).all()
                        }
                        stock_meta_map = {
                            st.code: st for st in db.scalars(select(Stock).where(Stock.code.in_(zt_codes))).all()
                        }
                        auc_mv_map = self.ths_provider.fetch_auction_snapshot(zt_codes) if d == target_date else {}

                        for r in pools["zt"]:
                            c_code = r["code"]
                            if not r.get("amount"):
                                b = bar_map.get(c_code)
                                sp = spot_map.get(c_code) if d == target_date else None
                                r["amount"] = (b.amount if b and b.amount else (sp["amount"] if sp else None))
                            if not r.get("turnover"):
                                b = bar_map.get(c_code)
                                if b and b.turnover:
                                    r["turnover"] = b.turnover
                            auc_info = auc_mv_map.get(c_code)
                            if auc_info and auc_info.get("circ_mv"):
                                r["circ_mv"] = auc_info["circ_mv"]
                                # 若缺换手率但有成交额和流通市值，精确推算换手率(%)
                                if not r.get("turnover") and r.get("amount"):
                                    r["turnover"] = round(r["amount"] / (auc_info["circ_mv"] * 1e8) * 100.0, 2)
                            elif c_code in stock_meta_map and stock_meta_map[c_code].circ_mv:
                                r["circ_mv"] = stock_meta_map[c_code].circ_mv
                                if not r.get("turnover") and r.get("amount") and r["circ_mv"] > 0:
                                    r["turnover"] = round(r["amount"] / (r["circ_mv"] * 1e8) * 100.0, 2)
                            if not r.get("industry") and c_code in stock_meta_map:
                                r["industry"] = stock_meta_map[c_code].industry

                    # 由前一日(d_prev)的涨停池 + 今日行情合成 prev_zt（昨日涨停今日表现）
                    prev_zt_rows: List[Dict[str, Any]] = []
                    if idx > 0:
                        prev_d = recent_dates[idx - 1]
                        prev_zt_list = zt_by_date.get(prev_d, [])
                        if prev_zt_list:
                            p_codes = [x["code"] for x in prev_zt_list]
                            day_bars = {
                                b.code: b
                                for b in db.scalars(
                                    select(DailyBar).where(DailyBar.trade_date == d, DailyBar.code.in_(p_codes))
                                ).all()
                            }
                            # 若本地尚无某股 d 日线，且 d 为历史日，批量补一笔 2 日历史即可拿精确次日溢价
                            missing_p = [c for c in p_codes if c not in day_bars and d != target_date]
                            if missing_p:
                                fetched_map: Dict[str, List[Dict[str, Any]]] = {}
                                self.ths_provider.fetch_batch_daily_bars(
                                    missing_p,
                                    prev_d,
                                    d,
                                    batch_size=10,
                                    max_workers=4,
                                    on_batch_done=lambda res, _done, _tot: fetched_map.update(res),
                                )
                                flat_bars = [b for bl in fetched_map.values() for b in bl]
                                if flat_bars:
                                    self._upsert_rows(db, DailyBar, flat_bars, ["code", "trade_date"])
                                    db.flush()
                                    for b_dict in flat_bars:
                                        if b_dict["trade_date"] == d:
                                            day_bars[b_dict["code"]] = DailyBar(**b_dict)

                            for pr in prev_zt_list:
                                pc = pr["code"]
                                b_today = day_bars.get(pc)
                                sp_today = spot_map.get(pc) if d == target_date else None
                                price_now = b_today.close if b_today else (sp_today["close"] if sp_today else None)
                                pct_now = b_today.pct_chg if b_today else (sp_today["pct_chg"] if sp_today else None)
                                amt_now = b_today.amount if b_today else (sp_today["amount"] if sp_today else None)
                                turn_now = b_today.turnover if b_today and b_today.turnover else None
                                if turn_now is None and amt_now and pr.get("circ_mv"):
                                    turn_now = round(amt_now / (pr["circ_mv"] * 1e8) * 100.0, 2)
                                if pct_now is None and price_now and pr.get("price") and pr["price"] > 0:
                                    pct_now = round((price_now / pr["price"] - 1.0) * 100.0, 2)
                                if pct_now is not None:
                                    prev_zt_rows.append({
                                        "trade_date": d,
                                        "pool_type": "prev_zt",
                                        "code": pc,
                                        "name": pr["name"],
                                        "price": price_now,
                                        "pct_chg": round(pct_now, 2),
                                        "amount": amt_now,
                                        "circ_mv": pr.get("circ_mv"),
                                        "turnover": turn_now,
                                        "sealed_amount": None,
                                        "first_seal_time": None,
                                        "last_seal_time": None,
                                        "open_times": 0,
                                        "limit_days": pr.get("limit_days", 1),
                                        "limit_stat": pr.get("limit_stat"),
                                        "industry": pr.get("industry"),
                                        "reason": pr.get("reason"),
                                    })

                    all_pool_rows = pools["zt"] + prev_zt_rows + pools["zbgc"] + pools["dt"]
                    if all_pool_rows:
                        self._upsert_rows(db, LimitPoolDaily, all_pool_rows, ["trade_date", "pool_type", "code"])
                        total_zt += len(pools["zt"])

                        # 回补股票名称/流通市值/行业
                        for r in pools["zt"]:
                            st_obj = db.get(Stock, r["code"])
                            if st_obj:
                                if r.get("name"):
                                    st_obj.name = r["name"]
                                if r.get("circ_mv"):
                                    st_obj.circ_mv = r["circ_mv"]
                                if r.get("industry") and not st_obj.industry:
                                    st_obj.industry = r["industry"]

                    # 龙虎榜（盘中可能尚未公布当日，自动忽略空返回）
                    lhb_rows = self.ths_provider.fetch_lhb(d)
                    if lhb_rows:
                        self._upsert_rows(db, LhbDaily, lhb_rows, ["trade_date", "code"])
                        total_lhb += len(lhb_rows)

                    # 当日拉取同花顺官方 320 行业 + 390 概念指数实时表现
                    if d == target_date:
                        self._set_live_status(progress=72, message=f"拉取同花顺官方行业与概念指数实时快照 ({d})...")
                        concept_rows = self.ths_provider.fetch_concepts_and_industries(d)
                        if concept_rows:
                            self._upsert_rows(db, ConceptDaily, concept_rows, ["trade_date", "concept_type", "concept_name"])
                            stats["concepts_count"] = len(concept_rows)

                    # 官方涨停统计（精确晋级率与封板率）
                    official_stats = self.ths_provider.fetch_limit_statistics(d)
                    compute_sentiment_and_themes(
                        db,
                        d,
                        spot_breadth if d == target_date else None,
                        official_stats=official_stats,
                    )
                    db.commit()

                eval_dates = recent_dates[-recent_sentiment_days:]
                stats["zt_rows"] = total_zt
                stats["lhb_rows"] = total_lhb
                stats["sentiment_dates"] = eval_dates

                # 同步多端人气热榜（同花顺热榜+飙升榜 × 东财人气+飙升 × 雪球可选本周新增）
                self._set_live_status(progress=80, message=f"同步多端人气热榜 ({target_date})...")
                try:
                    hist_dates = [d for d in eval_dates if d < target_date]
                    hot_stat = self.sync_social_hot(db, target_date, period="day", historical_dates=hist_dates)
                    stats["social_hot"] = hot_stat
                except Exception as exc:
                    logger.warning("Social hot sync warning: %s", exc)
                    warnings.append(f"多端人气热榜同步异常: {exc}")

                if run_engines:
                    self._set_live_status(progress=86, message="运行 17 大选股策略（短线8 + 波段9 + 双引擎共振）...")
                    for d in eval_dates:
                        res = run_all_engines(db, d)
                        if d == target_date:
                            stats["engine_result"] = res
                    self._set_live_status(progress=95, message="按交易日历严格回填历史胜率...")
                    stats["perf_eval"] = evaluate_all_performance(db)

                summary_msg = f"[同花顺实时API] 完成 {target_date} 同步与选股更新（快照{len(spot_rows)}股，涨停池{total_zt}条，龙虎榜{total_lhb}条）"
                log_row = db.get(SyncLog, log_id)
                if log_row:
                    log_row.status = "success" if not warnings else "partial"
                    log_row.progress = 100
                    log_row.finished_at = datetime.now()
                    log_row.message = summary_msg
                    log_row.detail_json = json.dumps(stats, ensure_ascii=False)

            return {"status": "success", **stats}
        except Exception as exc:
            logger.exception("THS daily sync failed")
            if log_id:
                with session_scope() as db:
                    log_row = db.get(SyncLog, log_id)
                    if log_row:
                        log_row.status = "failed"
                        log_row.finished_at = datetime.now()
                        log_row.message = f"同花顺同步失败: {exc}"
            raise
        finally:
            self._clear_live_status()

    # ------------------------------------------------------------------
    # 核心任务 1B：AkShare 备用增量同步（保留兼容）
    # ------------------------------------------------------------------
    def run_daily_sync_akshare(
        self,
        trade_date: Optional[str] = None,
        recent_sentiment_days: int = 5,
        run_engines: bool = True,
    ) -> Dict[str, Any]:
        with self._task_lock:
            if self._active_task and self._active_task.get("running"):
                raise RuntimeError(f"已有任务运行中: {self._active_task.get('task_type')}")
            self._active_task = {
                "running": True,
                "task_type": "daily_akshare",
                "progress": 5,
                "message": "初始化 AkShare 备用同步...",
                "started_at": datetime.now().isoformat(timespec="seconds"),
            }

        log_id: Optional[int] = None
        warnings: List[str] = []
        stats: Dict[str, Any] = {"source": "akshare"}

        try:
            with session_scope() as db:
                log = SyncLog(task_type="daily_akshare", status="running", progress=5, message="准备同步交易日历...")
                db.add(log)
                db.flush()
                log_id = log.id

                cal_cnt = db.scalar(select(func.count(TradeCalendar.trade_date))) or 0
                if cal_cnt < 100:
                    self.sync_trade_calendar(db)
                target_date = trade_date or self.get_latest_open_trade_date(db, include_today_before_close=False)
                stats["trade_date"] = target_date

                latest_open = self.get_latest_open_trade_date(db, include_today_before_close=True)
                spot_breadth: Optional[Dict[str, Any]] = None
                self._set_live_status(progress=18, message=f"拉取全市场快照 ({target_date})...")
                try:
                    spot_rows = self.ak_provider.fetch_spot_snapshot(prefer_sina=True)
                    stats["spot_count"] = len(spot_rows)
                    if spot_rows:
                        stock_updates = []
                        daily_inserts = []
                        up_cnt = 0
                        down_cnt = 0
                        total_amount_yuan = 0.0
                        for s in spot_rows:
                            pct = s["pct_chg"]
                            if pct is not None:
                                if pct > 0:
                                    up_cnt += 1
                                elif pct < 0:
                                    down_cnt += 1
                            total_amount_yuan += s["amount"] or 0.0
                            stock_updates.append({
                                "code": s["code"],
                                "bs_code": to_bs_code(s["code"]),
                                "name": s["name"],
                                "board": classify_board(s["code"]),
                                "is_st": ("ST" in s["name"].upper()) or ("退" in s["name"]),
                                "is_active": True,
                                "total_mv": s["total_mv"],
                                "circ_mv": s["circ_mv"],
                            })
                            if target_date == latest_open and s["close"] and s["open"] and (s["volume"] or 0) > 0:
                                daily_inserts.append({
                                    "code": s["code"],
                                    "trade_date": target_date,
                                    "open": s["open"],
                                    "high": s["high"] or max(s["open"], s["close"]),
                                    "low": s["low"] or min(s["open"], s["close"]),
                                    "close": s["close"],
                                    "pre_close": s["pre_close"],
                                    "pct_chg": s["pct_chg"],
                                    "volume": s["volume"],
                                    "amount": s["amount"],
                                    "turnover": s["turnover"],
                                    "pe_ttm": s["pe_ttm"],
                                    "pb": s["pb"],
                                    "source": "akshare_spot",
                                })
                        self._upsert_stock_preserving_meta(db, stock_updates)
                        if daily_inserts:
                            self._upsert_rows(db, DailyBar, daily_inserts, ["code", "trade_date"])
                            stats["daily_bars_upserted"] = len(daily_inserts)
                        spot_breadth = {
                            "total_amount": round(total_amount_yuan / 1e8, 2),
                            "up_count": up_cnt,
                            "down_count": down_cnt,
                        }
                        db.commit()
                except Exception as exc:
                    warnings.append(f"全市场快照拉取失败: {exc}")

                sentiment_dates = self.get_recent_open_dates(db, target_date, n=max(1, recent_sentiment_days))
                if target_date not in sentiment_dates:
                    sentiment_dates.append(target_date)

                total_zt = 0
                total_lhb = 0
                for idx, d in enumerate(sentiment_dates):
                    pct_prog = 35 + int((idx / max(len(sentiment_dates), 1)) * 35)
                    self._set_live_status(progress=pct_prog, message=f"拉取 {d} 情绪池与龙虎榜...")
                    pools = self.ak_provider.fetch_limit_pools(d)
                    all_pool_rows = pools["zt"] + pools["prev_zt"] + pools["zbgc"] + pools["dt"]
                    if all_pool_rows:
                        self._upsert_rows(db, LimitPoolDaily, all_pool_rows, ["trade_date", "pool_type", "code"])
                        total_zt += len(pools["zt"])
                    lhb_rows = self.ak_provider.fetch_lhb(d)
                    if lhb_rows:
                        self._upsert_rows(db, LhbDaily, lhb_rows, ["trade_date", "code"])
                        total_lhb += len(lhb_rows)
                    if d == target_date:
                        concept_rows = self.ak_provider.fetch_concepts_and_industries(d)
                        if concept_rows:
                            self._upsert_rows(db, ConceptDaily, concept_rows, ["trade_date", "concept_type", "concept_name"])
                            stats["concepts_count"] = len(concept_rows)
                    compute_sentiment_and_themes(db, d, spot_breadth if d == target_date else None)
                    db.commit()

                stats["zt_rows"] = total_zt
                stats["lhb_rows"] = total_lhb
                stats["sentiment_dates"] = sentiment_dates

                self._set_live_status(progress=80, message=f"同步多端人气热榜 ({target_date})...")
                try:
                    hot_stat = self.sync_social_hot(db, target_date, period="day")
                    stats["social_hot"] = hot_stat
                except Exception as exc:
                    logger.warning("Social hot sync warning: %s", exc)
                    warnings.append(f"多端人气热榜同步异常: {exc}")

                if run_engines:
                    self._set_live_status(progress=86, message="运行 17 大选股策略...")
                    for d in sentiment_dates:
                        res = run_all_engines(db, d)
                        if d == target_date:
                            stats["engine_result"] = res
                    stats["perf_eval"] = evaluate_all_performance(db)

                log_row = db.get(SyncLog, log_id)
                if log_row:
                    log_row.status = "partial" if warnings else "success"
                    log_row.progress = 100
                    log_row.finished_at = datetime.now()
                    log_row.message = f"[AkShare备用] 完成 {target_date} 盘后增量更新（涨停{total_zt}条，龙虎榜{total_lhb}条）"
                    log_row.detail_json = json.dumps(stats, ensure_ascii=False)
            return {"status": "success" if not warnings else "partial", **stats}
        except Exception as exc:
            logger.exception("AkShare daily sync failed")
            if log_id:
                with session_scope() as db:
                    log_row = db.get(SyncLog, log_id)
                    if log_row:
                        log_row.status = "failed"
                        log_row.finished_at = datetime.now()
                        log_row.message = f"同步失败: {exc}"
            raise
        finally:
            self._clear_live_status()

    # ------------------------------------------------------------------
    # 核心任务 2：历史前复权日线底座回补（默认同花顺批量前复权，保留腾讯/Baostock备用）
    # ------------------------------------------------------------------
    def run_backfill_baostock(
        self,
        years: float = 2.0,
        limit_stocks: Optional[int] = None,
        resume: bool = True,
        run_engines_after: bool = True,
        provider_mode: str = "ths",  # "ths"(同花顺官方批量前复权) | "fast"(腾讯+Baostock) | "baostock"
    ) -> Dict[str, Any]:
        if provider_mode == "ths" and not self.ths_provider.is_configured():
            provider_mode = "fast"

        task_type = "backfill_ths" if provider_mode == "ths" else "backfill_baostock"
        with self._task_lock:
            if self._active_task and self._active_task.get("running"):
                raise RuntimeError(f"已有任务运行中: {self._active_task.get('task_type')}")
            self._active_task = {
                "running": True,
                "task_type": task_type,
                "progress": 1,
                "done": 0,
                "total": 0,
                "message": "初始化历史前复权日线回补...",
                "started_at": datetime.now().isoformat(timespec="seconds"),
            }

        log_id: Optional[int] = None
        try:
            with session_scope() as db:
                log = SyncLog(task_type=task_type, status="running", progress=1, message="准备股票列表与回补队列...")
                db.add(log)
                db.flush()
                log_id = log.id

                cal_cnt = db.scalar(select(func.count(TradeCalendar.trade_date))) or 0
                if cal_cnt < 100:
                    self.sync_trade_calendar(db)

                end_date = self.get_latest_open_trade_date(db, include_today_before_close=True)
                start_date = (date.fromisoformat(end_date) - timedelta(days=int(years * 365))).isoformat()

                stock_cnt = db.scalar(select(func.count(Stock.code))) or 0
                if stock_cnt < 100:
                    self._set_live_status(progress=3, message="拉取全市场A股名单...")
                    stocks = self.ths_provider.fetch_stock_list() if self.ths_provider.is_configured() else self.ak_provider.fetch_stock_list()
                    if stocks:
                        self._upsert_stock_preserving_meta(db, stocks)
                        db.commit()

                zt_recent_codes = set(db.scalars(select(LimitPoolDaily.code).distinct()).all())
                latest_amt_map = dict(
                    db.execute(select(DailyBar.code, DailyBar.amount).where(DailyBar.trade_date == end_date)).all()
                )
                all_stocks = db.scalars(select(Stock).where(Stock.is_active == True)).all()  # noqa: E712

                already_done_codes = set()
                if resume:
                    bar_stats = db.execute(
                        select(DailyBar.code, func.count(DailyBar.trade_date), func.max(DailyBar.trade_date))
                        .group_by(DailyBar.code)
                    ).all()
                    min_expected = max(80, int(years * 160))
                    cutoff_recent = (date.fromisoformat(end_date) - timedelta(days=7)).isoformat()
                    for c, cnt, max_d in bar_stats:
                        if cnt >= min_expected and max_d and max_d >= cutoff_recent:
                            already_done_codes.add(c)

                def _priority_key(s: Stock):
                    in_zt = 0 if s.code in zt_recent_codes else 1
                    is_st = 1 if s.is_st else 0
                    board_prio = 0 if s.board in ("MAIN", "CHINEXT") else 1
                    amt = -(latest_amt_map.get(s.code) or 0.0)
                    mv = -(s.circ_mv or 0.0)
                    return (in_zt, is_st, board_prio, amt, mv, s.code)

                candidates = [s for s in all_stocks if s.code not in already_done_codes and to_ths_code(s.code)]
                candidates.sort(key=_priority_key)
                if limit_stocks and limit_stocks > 0:
                    candidates = candidates[:limit_stocks]

                target_codes = [s.code for s in candidates]
                target_pairs = [(s.code, s.bs_code) for s in candidates if s.bs_code]

            total = len(target_codes) if provider_mode == "ths" else len(target_pairs)
            mode_label = {
                "ths": "同花顺官方批量前复权API",
                "fast": "腾讯高速+Baostock回退",
                "baostock": "Baostock标准源",
            }.get(provider_mode, provider_mode)
            self._set_live_status(
                total=total,
                done=0,
                progress=5,
                message=f"[{mode_label}] 开始回补 {total} 只股票前复权日线 ({start_date} ~ {end_date})...",
            )

            buffer_bars: List[Dict[str, Any]] = []
            circ_mv_updates: Dict[str, float] = {}
            bars_written = 0
            ok_count = 0
            fail_count = 0
            buf_lock = threading.Lock()

            def _flush_buffer():
                nonlocal bars_written
                with buf_lock:
                    if not buffer_bars and not circ_mv_updates:
                        return
                    to_write = list(buffer_bars)
                    mv_copy = dict(circ_mv_updates)
                    buffer_bars.clear()
                    circ_mv_updates.clear()
                with session_scope() as wdb:
                    if to_write:
                        bars_written += self._upsert_rows(wdb, DailyBar, to_write, ["code", "trade_date"], chunk_size=1000)
                    for c_code, mv_val in mv_copy.items():
                        st_obj = wdb.get(Stock, c_code)
                        if st_obj and mv_val > 0:
                            st_obj.circ_mv = mv_val

            if provider_mode == "ths":
                # 顺手通过同花顺竞价接口拿官方流通市值（100只/次，极快）
                mv_map = self.ths_provider.fetch_auction_snapshot(target_codes)
                for c_k, info in mv_map.items():
                    if info.get("circ_mv"):
                        circ_mv_updates[c_k] = info["circ_mv"]

                def _on_ths_batch(batch_map: Dict[str, List[Dict[str, Any]]], done_n: int, tot_n: int):
                    nonlocal ok_count, fail_count
                    with buf_lock:
                        for c_k, blist in batch_map.items():
                            if blist:
                                ok_count += 1
                                # 若缺换手率但有官方流通市值，自动补算换手率(%)
                                cmv = mv_map.get(c_k, {}).get("circ_mv")
                                if cmv and cmv > 0:
                                    cmv_yuan = cmv * 1e8
                                    for b in blist:
                                        if b.get("turnover") is None and b.get("amount"):
                                            b["turnover"] = round(b["amount"] / cmv_yuan * 100.0, 2)
                                buffer_bars.extend(blist)
                            else:
                                fail_count += 1
                    if len(buffer_bars) >= 6000 or done_n >= tot_n:
                        _flush_buffer()
                    prog = 5 + int((done_n / max(tot_n, 1)) * 88)
                    self._set_live_status(
                        done=done_n,
                        total=tot_n,
                        progress=prog,
                        message=f"[同花顺批量前复权] 进度 {done_n}/{tot_n}，已落库 {bars_written} 条日线",
                    )

                self.ths_provider.fetch_batch_daily_bars(
                    target_codes,
                    start_date,
                    end_date,
                    batch_size=10,
                    max_workers=4,
                    on_batch_done=_on_ths_batch,
                )
            elif provider_mode == "baostock":
                def _rec_bs(bc: str, bars: List[Dict[str, Any]], idx: int, tot: int):
                    nonlocal ok_count, fail_count
                    if bars:
                        ok_count += 1
                        with buf_lock:
                            buffer_bars.extend(bars)
                    else:
                        fail_count += 1
                    if len(buffer_bars) >= 5000 or idx % 30 == 0 or idx == tot:
                        _flush_buffer()
                    prog = 5 + int((idx / max(tot, 1)) * 88)
                    self._set_live_status(done=idx, total=tot, progress=prog, message=f"Baostock 回补 {idx}/{tot}，已落库 {bars_written} 条")

                self.bs_provider.fetch_batch_daily_bars([bc for _, bc in target_pairs], start_date, end_date, on_stock_done=_rec_bs)
            else:
                def _fetch_one_fast(pc: str, bc: str):
                    try:
                        b = self.ak_provider.fetch_daily_bars_tx(pc, start_date, end_date)
                        if b:
                            return pc, b
                    except Exception:
                        pass
                    try:
                        return pc, self.bs_provider.fetch_daily_bars(bc, start_date, end_date)
                    except Exception:
                        return pc, []

                done_idx = 0
                with ThreadPoolExecutor(max_workers=4) as pool:
                    for fut in as_completed([pool.submit(_fetch_one_fast, pc, bc) for pc, bc in target_pairs]):
                        done_idx += 1
                        pc, bars = fut.result()
                        if bars:
                            ok_count += 1
                            with buf_lock:
                                buffer_bars.extend(bars)
                        else:
                            fail_count += 1
                        if len(buffer_bars) >= 5000 or done_idx % 30 == 0 or done_idx == total:
                            _flush_buffer()
                        prog = 5 + int((done_idx / max(total, 1)) * 88)
                        self._set_live_status(done=done_idx, total=total, progress=prog, message=f"高速双源回补 {done_idx}/{total}，已落库 {bars_written} 条")

            _flush_buffer()

            engine_res = None
            perf_res = None
            if run_engines_after:
                self._set_live_status(progress=95, message="回补完成，重算 15 大选股策略与历史胜率...")
                with session_scope() as edb:
                    recent_dates = self.get_recent_open_dates(edb, end_date, n=5)
                    for d in recent_dates:
                        r = run_all_engines(edb, d)
                        if d == end_date:
                            engine_res = r
                    perf_res = evaluate_all_performance(edb)

            result = {
                "status": "success",
                "provider_mode": provider_mode,
                "start_date": start_date,
                "end_date": end_date,
                "stocks_processed": total,
                "stocks_ok": ok_count,
                "stocks_failed": fail_count,
                "stocks_skipped_resume": len(already_done_codes),
                "bars_written": bars_written,
                "engine_result": engine_res,
                "perf_eval": perf_res,
            }
            if log_id:
                with session_scope() as fdb:
                    lr = fdb.get(SyncLog, log_id)
                    if lr:
                        lr.status = "success" if fail_count == 0 else "partial"
                        lr.progress = 100
                        lr.finished_at = datetime.now()
                        lr.message = f"[{mode_label}] 回补完成：{ok_count}/{total}只股票，落库 {bars_written} 条前复权日线"
                        lr.detail_json = json.dumps(result, ensure_ascii=False)
            return result
        except Exception as exc:
            logger.exception("Backfill failed")
            if log_id:
                with session_scope() as fdb:
                    lr = fdb.get(SyncLog, log_id)
                    if lr:
                        lr.status = "failed"
                        lr.finished_at = datetime.now()
                        lr.message = f"回补失败: {exc}"
            raise
        finally:
            self._clear_live_status()

    # ------------------------------------------------------------------
    # 异步启动封装
    # ------------------------------------------------------------------
    def start_daily_sync_async(
        self,
        trade_date: Optional[str] = None,
        recent_sentiment_days: int = 5,
        source: str = "ths",
    ) -> Dict[str, Any]:
        status = self.get_live_status()
        if status.get("running"):
            return {"started": False, "message": "已有同步任务正在运行", "status": status}

        use_ths = source == "ths" and self.ths_provider.is_configured()
        fn = self.run_daily_sync_ths if use_ths else self.run_daily_sync_akshare
        t = threading.Thread(
            target=self._safe_run,
            args=(fn, trade_date, recent_sentiment_days, True),
            daemon=True,
        )
        t.start()
        label = "同花顺实时 API" if use_ths else "AkShare 备用源"
        return {"started": True, "message": f"已启动 [{label}] 实时/盘后同步任务"}

    def sync_social_hot(
        self,
        db: Session,
        trade_date: str,
        period: str = "day",
        historical_dates: Optional[List[str]] = None,
    ) -> Dict[str, Any]:
        """
        同步三端人气热榜（同花顺热榜+飙升 × 东财人气+飙升 × 雪球本周新增可选）至 social_hot_daily：
          - 可选使用同花顺官方 hot-stock-list-history 补齐最近历史交易日 Top30，支撑连霸天数与新晋飙升判定；
          - 自动计算连续霸榜天数 (consecutive_top_days) 与跨日空降新晋标记 (is_new_surge)。
        """
        hist_written = 0
        if historical_dates and self.ths_provider.is_configured():
            for hd in sorted(historical_dates):
                if hd >= trade_date:
                    continue
                exists_cnt = db.scalar(
                    select(func.count(SocialHotDaily.code)).where(SocialHotDaily.trade_date == hd)
                ) or 0
                if exists_cnt >= 15:
                    continue
                h_list = self.ths_provider.fetch_hot_stock_history(hd)
                if not h_list:
                    continue
                rows_h = []
                for it in h_list:
                    rk = it["rank"]
                    sc = round(min(95.0, rank_to_score(rk)), 1)
                    rows_h.append({
                        "trade_date": hd,
                        "code": it["code"],
                        "name": it["name"],
                        "ths_rank": rk,
                        "ths_skyrocket_rank": None,
                        "ths_rank_chg": None,
                        "ths_heat": None,
                        "em_rank": None,
                        "em_up_rank": None,
                        "em_rank_chg": None,
                        "xq_follow_rank": None,
                        "xq_tweet_rank": None,
                        "xq_deal_rank": None,
                        "xq_rank": None,
                        "consensus_count": 1,
                        "hot_score": sc,
                        "is_new_surge": False,
                        "consecutive_top_days": 1,
                        "tags_json": json.dumps([f"同花顺#{rk}"], ensure_ascii=False),
                    })
                if rows_h:
                    self._upsert_rows(db, SocialHotDaily, rows_h, ["trade_date", "code"])
                    hist_written += len(rows_h)
            if hist_written:
                db.flush()

        bundle = self.social_hot_provider.fetch_live_hot_bundle(period=period)
        items = bundle.get("items") or []
        if not items:
            return {"trade_date": trade_date, "count": 0, "hist_written": hist_written, "platforms": bundle.get("platforms")}

        # 补全东财独有上榜股的中文简称
        codes = [it["code"] for it in items]
        name_map = {
            s.code: s.name
            for s in db.scalars(select(Stock).where(Stock.code.in_(codes))).all()
            if s.name
        }

        # 查询前 5 个交易日热榜历史，计算连续霸榜天数与跨日空降新晋
        prev_dates = db.scalars(
            select(SocialHotDaily.trade_date)
            .where(SocialHotDaily.trade_date < trade_date)
            .distinct()
            .order_by(desc(SocialHotDaily.trade_date))
            .limit(5)
        ).all()

        prev_top15_by_date: Dict[str, set] = {}
        prev1_top50: set = set()
        if prev_dates:
            prev_rows = db.scalars(
                select(SocialHotDaily).where(SocialHotDaily.trade_date.in_(prev_dates))
            ).all()
            for d_p in prev_dates:
                prev_top15_by_date[d_p] = set()
            latest_prev = prev_dates[0]
            for pr in prev_rows:
                best_pr = min(
                    [r for r in (pr.ths_rank, pr.em_rank, pr.xq_rank) if r],
                    default=999,
                )
                if best_pr <= 15:
                    prev_top15_by_date[pr.trade_date].add(pr.code)
                if pr.trade_date == latest_prev and best_pr <= 50:
                    prev1_top50.add(pr.code)

        upsert_rows: List[Dict[str, Any]] = []
        for it in items:
            c = it["code"]
            best_today = min(
                [r for r in (it["ths_rank"], it["em_rank"], it["xq_rank"]) if r],
                default=999,
            )
            consec = 1 if best_today <= 15 else 0
            if consec:
                for d_p in prev_dates:
                    if c in prev_top15_by_date.get(d_p, set()):
                        consec += 1
                    else:
                        break

            is_surge = bool(it["is_new_surge"])
            if prev_dates and best_today <= 30 and c not in prev1_top50:
                is_surge = True

            upsert_rows.append({
                "trade_date": trade_date,
                "code": c,
                "name": name_map.get(c) or it["name"] or c,
                "ths_rank": it["ths_rank"],
                "ths_skyrocket_rank": it["ths_skyrocket_rank"],
                "ths_rank_chg": it["ths_rank_chg"],
                "ths_heat": it["ths_heat"],
                "em_rank": it["em_rank"],
                "em_up_rank": it["em_up_rank"],
                "em_rank_chg": it["em_rank_chg"],
                "xq_follow_rank": it["xq_follow_rank"],
                "xq_tweet_rank": it["xq_tweet_rank"],
                "xq_deal_rank": it["xq_deal_rank"],
                "xq_rank": it["xq_rank"],
                "consensus_count": it["consensus_count"],
                "hot_score": it["hot_score"],
                "is_new_surge": is_surge,
                "consecutive_top_days": max(1, consec),
                "tags_json": json.dumps(it["tags"], ensure_ascii=False),
            })

        self._upsert_rows(db, SocialHotDaily, upsert_rows, ["trade_date", "code"])
        db.commit()
        return {
            "trade_date": trade_date,
            "count": len(upsert_rows),
            "consensus_2plus": sum(1 for r in upsert_rows if r["consensus_count"] >= 2),
            "hist_written": hist_written,
            "platforms": bundle.get("platforms"),
        }

    def start_backfill_async(
        self,
        years: float = 2.0,
        limit_stocks: Optional[int] = None,
        resume: bool = True,
        provider_mode: str = "ths",
    ) -> Dict[str, Any]:
        status = self.get_live_status()
        if status.get("running"):
            return {"started": False, "message": "已有同步任务正在运行", "status": status}

        t = threading.Thread(
            target=self._safe_run,
            args=(self.run_backfill_baostock, years, limit_stocks, resume, True, provider_mode),
            daemon=True,
        )
        t.start()
        return {"started": True, "message": f"已启动前复权日线回补任务（模式={provider_mode}，数量={limit_stocks or '全市场'}）"}

    @staticmethod
    def _safe_run(fn, *args):
        try:
            fn(*args)
        except Exception:
            pass

    @staticmethod
    def _upsert_stock_preserving_meta(db: Session, rows: List[Dict[str, Any]]) -> None:
        """更新股票基础档案时保留已有中文名称、行业与非空市值。"""
        for i in range(0, len(rows), 500):
            batch = rows[i:i + 500]
            stmt = sqlite_insert(Stock).values(batch)
            stmt = stmt.on_conflict_do_update(
                index_elements=["code"],
                set_={
                    "name": func.coalesce(stmt.excluded.name, Stock.name),
                    "board": stmt.excluded.board,
                    "is_st": stmt.excluded.is_st,
                    "is_active": stmt.excluded.is_active,
                    "total_mv": func.coalesce(stmt.excluded.total_mv, Stock.total_mv),
                    "circ_mv": func.coalesce(stmt.excluded.circ_mv, Stock.circ_mv),
                },
            )
            db.execute(stmt)


sync_manager = SyncManager()
