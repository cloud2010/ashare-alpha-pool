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
    Stock,
    SyncLog,
    TradeCalendar,
)
from app.providers.akshare_provider import AkShareProvider
from app.providers.baostock_provider import BaostockProvider
from app.providers.base import classify_board, to_bs_code
from app.services.pool_service import evaluate_all_performance, run_all_engines
from app.services.short_term_engine import compute_sentiment_and_themes

logger = logging.getLogger(__name__)


class SyncManager:
    """统一管理历史前复权日线回补（腾讯高速/Baostock双引擎）与 AkShare 盘后增量/情绪同步。"""

    def __init__(self) -> None:
        self.bs_provider = BaostockProvider()
        self.ak_provider = AkShareProvider()
        self._task_lock = threading.Lock()
        self._active_task: Optional[Dict[str, Any]] = None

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

    def get_latest_open_trade_date(self, db: Session, include_today_before_close: bool = False) -> str:
        now = datetime.now()
        today_str = now.strftime("%Y-%m-%d")
        cutoff = today_str
        if not include_today_before_close and (now.hour < 15 or (now.hour == 15 and now.minute < 5)):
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
    # 股票基础档案同步（AkShare 秒级获取全市场名单）
    # ------------------------------------------------------------------
    def sync_stock_basics(self, db: Session) -> Dict[str, Any]:
        stocks = self.ak_provider.fetch_stock_list()
        if stocks:
            self._upsert_stock_spot_preserving_industry(db, stocks)
            db.commit()
        return {"stock_count": len(stocks)}

    # ------------------------------------------------------------------
    # 核心任务 1：AkShare 每日增量 + 短线情绪/连板/概念/龙虎榜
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
                "message": "初始化盘后增量同步...",
                "started_at": datetime.now().isoformat(timespec="seconds"),
            }

        log_id: Optional[int] = None
        warnings: List[str] = []
        stats: Dict[str, Any] = {}

        try:
            with session_scope() as db:
                log = SyncLog(task_type="daily_akshare", status="running", progress=5, message="准备同步交易日历...")
                db.add(log)
                db.flush()
                log_id = log.id

                cal_cnt = db.scalar(select(func.count(TradeCalendar.trade_date))) or 0
                if cal_cnt < 100:
                    self.sync_trade_calendar(db)
                target_date = trade_date or self.get_latest_open_trade_date(db)
                stats["trade_date"] = target_date

                # 1. 全市场当日收盘快照（默认优先新浪 11s 稳取全市场，自动避开东财 push2 限流）
                latest_open = self.get_latest_open_trade_date(db, include_today_before_close=True)
                spot_breadth: Optional[Dict[str, Any]] = None
                self._set_live_status(progress=18, message=f"拉取全市场收盘快照 ({target_date})...")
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

                        self._upsert_stock_spot_preserving_industry(db, stock_updates)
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
                    msg = f"全市场快照拉取失败(不影响情绪池): {exc}"
                    logger.warning(msg)
                    warnings.append(msg)

                # 2. 拉取近 N 个交易日涨停/昨日涨停/炸板/跌停池 + 龙虎榜 + 计算每日情绪
                sentiment_dates = self.get_recent_open_dates(db, target_date, n=max(1, recent_sentiment_days))
                if target_date not in sentiment_dates:
                    sentiment_dates.append(target_date)

                total_zt = 0
                total_lhb = 0
                industry_enrich: Dict[str, Dict[str, Any]] = {}
                for idx, d in enumerate(sentiment_dates):
                    pct_prog = 35 + int((idx / max(len(sentiment_dates), 1)) * 35)
                    self._set_live_status(progress=pct_prog, message=f"拉取 {d} 涨停/炸板/跌停情绪池与龙虎榜...")
                    pools = self.ak_provider.fetch_limit_pools(d)
                    all_pool_rows = pools["zt"] + pools["prev_zt"] + pools["zbgc"] + pools["dt"]
                    if all_pool_rows:
                        self._upsert_rows(db, LimitPoolDaily, all_pool_rows, ["trade_date", "pool_type", "code"])
                        total_zt += len(pools["zt"])
                        for pr in all_pool_rows:
                            if pr.get("industry") or pr.get("circ_mv"):
                                industry_enrich[pr["code"]] = {
                                    "industry": pr.get("industry"),
                                    "circ_mv": pr.get("circ_mv"),
                                }

                    lhb_rows = self.ak_provider.fetch_lhb(d)
                    if lhb_rows:
                        self._upsert_rows(db, LhbDaily, lhb_rows, ["trade_date", "code"])
                        total_lhb += len(lhb_rows)

                    if d == target_date:
                        self._set_live_status(progress=72, message=f"拉取 {d} 同花顺行业与概念板块表现...")
                        concept_rows = self.ak_provider.fetch_concepts_and_industries(d)
                        if concept_rows:
                            self._upsert_rows(db, ConceptDaily, concept_rows, ["trade_date", "concept_type", "concept_name"])
                            stats["concepts_count"] = len(concept_rows)

                    compute_sentiment_and_themes(db, d, spot_breadth if d == target_date else None)
                    db.commit()

                # 用情绪池里带有的行业与流通市值回补股票档案
                for code_k, info in industry_enrich.items():
                    st_row = db.get(Stock, code_k)
                    if st_row:
                        if info.get("industry") and not st_row.industry:
                            st_row.industry = info["industry"]
                        if info.get("circ_mv"):
                            st_row.circ_mv = info["circ_mv"]
                db.commit()

                stats["zt_rows"] = total_zt
                stats["lhb_rows"] = total_lhb
                stats["sentiment_dates"] = sentiment_dates

                # 3. 运行双引擎选股 + 回填绩效
                if run_engines:
                    self._set_live_status(progress=85, message="运行短线题材/连板 + 波段趋势突破双引擎...")
                    for d in sentiment_dates:
                        res = run_all_engines(db, d)
                        if d == target_date:
                            stats["engine_result"] = res
                    self._set_live_status(progress=95, message="回填历史选股池胜率与溢价追踪...")
                    stats["perf_eval"] = evaluate_all_performance(db)

                status = "partial" if warnings else "success"
                summary_msg = f"完成 {target_date} 盘后增量与选股池更新（涨停池{total_zt}条，龙虎榜{total_lhb}条）"
                if warnings:
                    summary_msg += f"（{len(warnings)}条警告）"
                stats["warnings"] = warnings

                log_row = db.get(SyncLog, log_id)
                if log_row:
                    log_row.status = status
                    log_row.progress = 100
                    log_row.finished_at = datetime.now()
                    log_row.message = summary_msg
                    log_row.detail_json = json.dumps(stats, ensure_ascii=False)

            return {"status": "success" if not warnings else "partial", **stats}
        except Exception as exc:
            logger.exception("Daily sync failed")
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
    # 核心任务 2：历史前复权日线底座回补（支持高速腾讯/Baostock双源与断点续传）
    # ------------------------------------------------------------------
    def run_backfill_baostock(
        self,
        years: float = 2.0,
        limit_stocks: Optional[int] = None,
        resume: bool = True,
        run_engines_after: bool = True,
        provider_mode: str = "fast",  # "fast"(腾讯4并发+Baostock回退) | "baostock"(纯Baostock)
    ) -> Dict[str, Any]:
        with self._task_lock:
            if self._active_task and self._active_task.get("running"):
                raise RuntimeError(f"已有任务运行中: {self._active_task.get('task_type')}")
            self._active_task = {
                "running": True,
                "task_type": "backfill_baostock",
                "progress": 1,
                "done": 0,
                "total": 0,
                "message": "初始化历史前复权日线回补...",
                "started_at": datetime.now().isoformat(timespec="seconds"),
            }

        log_id: Optional[int] = None
        try:
            with session_scope() as db:
                log = SyncLog(
                    task_type="backfill_baostock",
                    status="running",
                    progress=1,
                    message="准备股票列表与回补队列...",
                )
                db.add(log)
                db.flush()
                log_id = log.id

                cal_cnt = db.scalar(select(func.count(TradeCalendar.trade_date))) or 0
                if cal_cnt < 100:
                    self.sync_trade_calendar(db)

                end_date = self.get_latest_open_trade_date(db)
                start_date = (date.fromisoformat(end_date) - timedelta(days=int(years * 365))).isoformat()

                stock_cnt = db.scalar(select(func.count(Stock.code))) or 0
                if stock_cnt < 100:
                    self._set_live_status(progress=3, message="拉取全市场A股名单...")
                    self.sync_stock_basics(db)

                # 优先回补近期涨停/炸板股 + 当日成交额靠前的活跃非ST主板/创业板股票
                zt_recent_codes = set(
                    db.scalars(select(LimitPoolDaily.code).distinct()).all()
                )
                latest_amt_map = dict(
                    db.execute(
                        select(DailyBar.code, DailyBar.amount).where(DailyBar.trade_date == end_date)
                    ).all()
                )
                all_stocks = db.scalars(
                    select(Stock).where(Stock.bs_code.isnot(None), Stock.is_active == True)  # noqa: E712
                ).all()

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

                candidates = [s for s in all_stocks if s.code not in already_done_codes]
                candidates.sort(key=_priority_key)
                if limit_stocks and limit_stocks > 0:
                    candidates = candidates[:limit_stocks]

                target_stocks = [(s.code, s.bs_code) for s in candidates if s.bs_code]

            total = len(target_stocks)
            mode_label = "高速前复权(腾讯+Baostock回退)" if provider_mode == "fast" else "Baostock标准前复权"
            self._set_live_status(
                total=total,
                done=0,
                progress=5,
                message=f"[{mode_label}] 开始回补 {total} 只股票前复权日线 ({start_date} ~ {end_date})...",
            )

            buffer_bars: List[Dict[str, Any]] = []
            circ_mv_estimates: Dict[str, float] = {}
            bars_written = 0
            ok_count = 0
            fail_codes: List[str] = []
            buf_lock = threading.Lock()

            def _flush_buffer():
                nonlocal bars_written
                with buf_lock:
                    if not buffer_bars:
                        return
                    to_write = list(buffer_bars)
                    mv_copy = dict(circ_mv_estimates)
                    buffer_bars.clear()
                    circ_mv_estimates.clear()

                with session_scope() as wdb:
                    bars_written += self._upsert_rows(wdb, DailyBar, to_write, ["code", "trade_date"], chunk_size=1000)
                    for c_code, mv_val in mv_copy.items():
                        st_obj = wdb.get(Stock, c_code)
                        if st_obj and (not st_obj.circ_mv or st_obj.circ_mv <= 0):
                            st_obj.circ_mv = mv_val

            def _record_bars(pure_code: str, bars: List[Dict[str, Any]], idx: int):
                nonlocal ok_count
                if bars:
                    ok_count += 1
                    last_b = bars[-1]
                    # 由最新一日成交额与换手率推算流通市值(亿元)，补齐波段市值过滤条件
                    amt = last_b.get("amount") or 0.0
                    turn = last_b.get("turnover") or 0.0
                    est_mv = round(amt / (turn / 100.0) / 1e8, 2) if (amt > 0 and turn > 0.01) else None
                    with buf_lock:
                        buffer_bars.extend(bars)
                        if est_mv and 1.0 <= est_mv <= 50000.0:
                            circ_mv_estimates[pure_code] = est_mv
                else:
                    fail_codes.append(pure_code)

                if len(buffer_bars) >= 5000 or idx % 30 == 0 or idx == total:
                    _flush_buffer()
                prog = 5 + int((idx / max(total, 1)) * 88)
                self._set_live_status(
                    done=idx,
                    total=total,
                    progress=prog,
                    message=f"历史日线回补 {idx}/{total} ({pure_code})，已落库 {bars_written} 条前复权K线",
                )
                if log_id and (idx % 60 == 0 or idx == total):
                    with session_scope() as udb:
                        lr = udb.get(SyncLog, log_id)
                        if lr:
                            lr.progress = prog
                            lr.message = f"回补进度 {idx}/{total}，已落库 {bars_written} 条前复权日线"

            if provider_mode == "baostock":
                bs_codes = [bs_c for _, bs_c in target_stocks]
                self.bs_provider.fetch_batch_daily_bars(
                    bs_codes,
                    start_date,
                    end_date,
                    on_stock_done=lambda bc, b, i, _t: _record_bars(bc.split(".", 1)[1], b, i),
                )
            else:
                # 腾讯高速前复权并发拉取（4 线程平衡速度与稳定），失败个股自动转 Baostock 补救
                def _fetch_one(pure_code: str, bs_code: str):
                    try:
                        b = self.ak_provider.fetch_daily_bars_tx(pure_code, start_date, end_date)
                        if b:
                            return pure_code, b
                    except Exception:
                        pass
                    try:
                        b = self.bs_provider.fetch_daily_bars(bs_code, start_date, end_date)
                        return pure_code, b
                    except Exception:
                        return pure_code, []

                done_idx = 0
                with ThreadPoolExecutor(max_workers=4) as pool:
                    futures = [pool.submit(_fetch_one, pc, bc) for pc, bc in target_stocks]
                    for fut in as_completed(futures):
                        done_idx += 1
                        pc, bars = fut.result()
                        _record_bars(pc, bars, done_idx)

            _flush_buffer()

            engine_res = None
            perf_res = None
            if run_engines_after:
                self._set_live_status(progress=95, message="历史日线回补完成，正在重算双引擎选股池与历史胜率...")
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
                "stocks_failed": len(fail_codes),
                "stocks_skipped_resume": len(already_done_codes),
                "bars_written": bars_written,
                "engine_result": engine_res,
                "perf_eval": perf_res,
            }
            if log_id:
                with session_scope() as fdb:
                    lr = fdb.get(SyncLog, log_id)
                    if lr:
                        lr.status = "success" if len(fail_codes) == 0 else "partial"
                        lr.progress = 100
                        lr.finished_at = datetime.now()
                        lr.message = f"回补完成：{ok_count}/{total}只股票，落库 {bars_written} 条前复权日线"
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

    def start_daily_sync_async(self, trade_date: Optional[str] = None, recent_sentiment_days: int = 5) -> Dict[str, Any]:
        status = self.get_live_status()
        if status.get("running"):
            return {"started": False, "message": "已有同步任务正在运行", "status": status}

        t = threading.Thread(
            target=self._safe_run,
            args=(self.run_daily_sync_akshare, trade_date, recent_sentiment_days, True),
            daemon=True,
        )
        t.start()
        return {"started": True, "message": "已启动盘后增量与情绪池同步任务"}

    def start_backfill_async(
        self,
        years: float = 2.0,
        limit_stocks: Optional[int] = None,
        resume: bool = True,
        provider_mode: str = "fast",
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
    def _upsert_stock_spot_preserving_industry(db: Session, rows: List[Dict[str, Any]]) -> None:
        """更新股票基础档案时保留已有 industry 与非空市值。"""
        for i in range(0, len(rows), 500):
            batch = rows[i:i + 500]
            stmt = sqlite_insert(Stock).values(batch)
            stmt = stmt.on_conflict_do_update(
                index_elements=["code"],
                set_={
                    "name": stmt.excluded.name,
                    "board": stmt.excluded.board,
                    "is_st": stmt.excluded.is_st,
                    "is_active": stmt.excluded.is_active,
                    "total_mv": func.coalesce(stmt.excluded.total_mv, Stock.total_mv),
                    "circ_mv": func.coalesce(stmt.excluded.circ_mv, Stock.circ_mv),
                },
            )
            db.execute(stmt)


sync_manager = SyncManager()
