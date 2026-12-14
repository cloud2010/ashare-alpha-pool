from datetime import date, timedelta
from typing import Any, Dict, List
from fastapi import APIRouter, Depends, Query
import pandas as pd
from sqlalchemy import desc, select
from sqlalchemy.orm import Session

from app.db import get_db
from app.models import DailyBar, LhbDaily, LimitPoolDaily, PoolPick, Stock
from app.providers.base import classify_board, to_bs_code
from app.services.sync_service import sync_manager

router = APIRouter(prefix="/api/stocks", tags=["stocks"])


@router.get("/{code}/kline")
def get_stock_kline(
    code: str,
    limit: int = Query(default=160, ge=30, le=500),
    auto_fetch: bool = Query(default=True),
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    pure_code = code.strip().zfill(6)
    stock = db.get(Stock, pure_code)

    bars = db.scalars(
        select(DailyBar)
        .where(DailyBar.code == pure_code)
        .order_by(desc(DailyBar.trade_date))
        .limit(limit)
    ).all()

    # 若本地尚无足够历史日线，按需单股补拉并写入本地 SQLite（优先同花顺官方前复权 API，回退腾讯/Baostock）
    if auto_fetch and len(bars) < 30:
        end_d = date.today().isoformat()
        start_d = (date.today() - timedelta(days=450)).isoformat()
        fetched: List[Dict[str, Any]] = []
        if sync_manager.ths_provider.is_configured():
            try:
                fetched = sync_manager.ths_provider.fetch_daily_bars(pure_code, start_d, end_d)
            except Exception:
                fetched = []
        if not fetched:
            try:
                fetched = sync_manager.ak_provider.fetch_daily_bars_tx(pure_code, start_d, end_d)
            except Exception:
                fetched = []
        if not fetched and to_bs_code(pure_code):
            try:
                fetched = sync_manager.bs_provider.fetch_daily_bars(pure_code, start_d, end_d)
            except Exception:
                fetched = []
        if fetched:
            sync_manager._upsert_rows(db, DailyBar, fetched, ["code", "trade_date"])
            db.commit()
            bars = db.scalars(
                select(DailyBar)
                .where(DailyBar.code == pure_code)
                .order_by(desc(DailyBar.trade_date))
                .limit(limit)
            ).all()

    bars = list(reversed(bars))
    kline_items: List[Dict[str, Any]] = []
    if bars:
        df = pd.DataFrame([
            {
                "trade_date": b.trade_date,
                "open": b.open,
                "high": b.high,
                "low": b.low,
                "close": b.close,
                "pct_chg": b.pct_chg,
                "volume": b.volume or 0.0,
                "amount": b.amount or 0.0,
                "turnover": b.turnover,
            }
            for b in bars
        ])
        for w in (5, 10, 20, 60):
            df[f"ma{w}"] = df["close"].rolling(w).mean().round(2)

        for row in df.to_dict(orient="records"):
            for w in (5, 10, 20, 60):
                val = row[f"ma{w}"]
                row[f"ma{w}"] = None if pd.isna(val) else float(val)
            kline_items.append(row)

    # 该股近期入选信号标记
    pick_rows = db.scalars(
        select(PoolPick)
        .where(PoolPick.code == pure_code)
        .order_by(desc(PoolPick.trade_date))
        .limit(15)
    ).all()
    signals = [
        {
            "trade_date": p.trade_date,
            "engine": p.engine,
            "strategy_name": p.strategy_name,
            "score": p.score,
            "reason": p.reason,
        }
        for p in pick_rows
    ]

    # 该股近期龙虎榜记录
    lhb_rows = db.scalars(
        select(LhbDaily)
        .where(LhbDaily.code == pure_code)
        .order_by(desc(LhbDaily.trade_date))
        .limit(8)
    ).all()
    lhb_list = [
        {
            "trade_date": r.trade_date,
            "reason": r.reason,
            "buy_wan": round((r.buy_amount or 0) / 1e4, 1),
            "sell_wan": round((r.sell_amount or 0) / 1e4, 1),
            "net_wan": round((r.net_amount or 0) / 1e4, 1),
            "interpretation": r.interpretation,
        }
        for r in lhb_rows
    ]

    # 该股近期涨停/炸板记录
    zt_rows = db.scalars(
        select(LimitPoolDaily)
        .where(LimitPoolDaily.code == pure_code)
        .order_by(desc(LimitPoolDaily.trade_date))
        .limit(10)
    ).all()
    limit_history = [
        {
            "trade_date": z.trade_date,
            "pool_type": z.pool_type,
            "limit_days": z.limit_days,
            "first_seal_time": z.first_seal_time,
            "sealed_wan": round((z.sealed_amount or 0) / 1e4, 1),
            "open_times": z.open_times,
        }
        for z in zt_rows
    ]

    return {
        "stock": {
            "code": pure_code,
            "name": stock.name if stock else (pick_rows[0].name if pick_rows else pure_code),
            "board": stock.board if stock else classify_board(pure_code),
            "industry": stock.industry if stock else (pick_rows[0].industry if pick_rows else "未分类"),
            "circ_mv": stock.circ_mv if stock else None,
            "total_mv": stock.total_mv if stock else None,
        },
        "kline": kline_items,
        "signals": signals,
        "lhb": lhb_list,
        "limit_history": limit_history,
    }
