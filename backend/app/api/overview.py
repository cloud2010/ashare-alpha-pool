from collections import defaultdict
import json
from typing import Any, Dict, List, Optional
from fastapi import APIRouter, Depends, Query
from sqlalchemy import desc, func, select
from sqlalchemy.orm import Session

from app.db import get_db
from app.models import (
    ConceptDaily,
    DailyBar,
    LimitPoolDaily,
    MarketSentimentDaily,
    PoolPick,
    Stock,
)

router = APIRouter(prefix="/api/overview", tags=["overview"])


@router.get("")
def get_overview(
    trade_date: Optional[str] = Query(default=None),
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    # 可用交易日（合并情绪表与选股池表）
    sent_dates = db.scalars(
        select(MarketSentimentDaily.trade_date).order_by(desc(MarketSentimentDaily.trade_date)).limit(30)
    ).all()
    pick_dates = db.scalars(
        select(PoolPick.trade_date).distinct().order_by(desc(PoolPick.trade_date)).limit(30)
    ).all()
    bar_latest = db.scalar(select(func.max(DailyBar.trade_date)))
    bar_oldest = db.scalar(select(func.min(DailyBar.trade_date)))

    available_dates = sorted(set(sent_dates) | set(pick_dates), reverse=True)
    if not available_dates and bar_latest:
        available_dates = [bar_latest]

    active_date = trade_date or (available_dates[0] if available_dates else None)

    # 数据库覆盖概览
    db_stats = {
        "stock_count": db.scalar(select(func.count(Stock.code))) or 0,
        "daily_bar_stocks": db.scalar(select(func.count(func.distinct(DailyBar.code)))) or 0,
        "daily_bar_rows": db.scalar(select(func.count(DailyBar.code))) or 0,
        "latest_bar_date": bar_latest,
        "oldest_bar_date": bar_oldest,
        "sentiment_days": db.scalar(select(func.count(MarketSentimentDaily.trade_date))) or 0,
    }

    sentiment_obj: Optional[Dict[str, Any]] = None
    top_themes: List[Dict[str, Any]] = []
    ladder: List[Dict[str, Any]] = []
    first_board_count = 0
    top_concepts: List[Dict[str, Any]] = []
    top_industries: List[Dict[str, Any]] = []
    pool_counts: Dict[str, Any] = {"short_term": 0, "swing": 0, "by_strategy": {}}

    if active_date:
        s_row = db.get(MarketSentimentDaily, active_date)
        if s_row:
            top_themes = json.loads(s_row.top_themes_json or "[]")
            sentiment_obj = {
                "trade_date": s_row.trade_date,
                "total_amount": s_row.total_amount,
                "up_count": s_row.up_count,
                "down_count": s_row.down_count,
                "zt_count": s_row.zt_count,
                "dt_count": s_row.dt_count,
                "zb_count": s_row.zb_count,
                "zb_rate": s_row.zb_rate,
                "max_height": s_row.max_height,
                "max_height_stocks": s_row.max_height_stocks,
                "prev_zt_avg_pct": s_row.prev_zt_avg_pct,
                "promote_1to2_rate": s_row.promote_1to2_rate,
                "promote_2to3_rate": s_row.promote_2to3_rate,
                "emotion_score": s_row.emotion_score,
                "emotion_stage": s_row.emotion_stage,
            }

        # 连板天梯
        zt_rows = db.scalars(
            select(LimitPoolDaily).where(
                LimitPoolDaily.trade_date == active_date,
                LimitPoolDaily.pool_type == "zt",
            )
        ).all()
        by_days: Dict[int, List[Dict[str, Any]]] = defaultdict(list)
        for r in zt_rows:
            if "ST" in (r.name or "").upper():
                continue
            d = r.limit_days or 1
            if d == 1:
                first_board_count += 1
            else:
                by_days[d].append({
                    "code": r.code,
                    "name": r.name,
                    "industry": r.industry or "其他",
                    "limit_days": d,
                    "limit_stat": r.limit_stat,
                    "first_seal_time": r.first_seal_time,
                    "sealed_wan": round((r.sealed_amount or 0) / 1e4, 1),
                    "turnover": r.turnover,
                    "open_times": r.open_times,
                })
        for d in sorted(by_days.keys(), reverse=True):
            items = sorted(by_days[d], key=lambda x: x["first_seal_time"] or "99:99:99")
            ladder.append({"days": d, "count": len(items), "stocks": items})

        # 行业与概念涨幅榜
        concepts = db.scalars(
            select(ConceptDaily)
            .where(ConceptDaily.trade_date == active_date, ConceptDaily.concept_type == "concept")
            .order_by(desc(ConceptDaily.pct_chg))
            .limit(12)
        ).all()
        top_concepts = [
            {
                "name": c.concept_name,
                "pct_chg": c.pct_chg,
                "turnover": c.turnover,
                "up_count": c.up_count,
                "down_count": c.down_count,
                "leader_name": c.leader_name,
                "leader_pct": c.leader_pct,
            }
            for c in concepts
        ]
        industries = db.scalars(
            select(ConceptDaily)
            .where(ConceptDaily.trade_date == active_date, ConceptDaily.concept_type == "industry")
            .order_by(desc(ConceptDaily.pct_chg))
            .limit(12)
        ).all()
        top_industries = [
            {
                "name": c.concept_name,
                "pct_chg": c.pct_chg,
                "zt_count": c.zt_count,
                "up_count": c.up_count,
                "down_count": c.down_count,
                "leader_name": c.leader_name,
                "leader_pct": c.leader_pct,
            }
            for c in industries
        ]

        # 选股池数量分布
        picks = db.scalars(select(PoolPick).where(PoolPick.trade_date == active_date)).all()
        by_strat: Dict[str, int] = defaultdict(int)
        for p in picks:
            if p.engine == "short_term":
                pool_counts["short_term"] += 1
            elif p.engine == "swing":
                pool_counts["swing"] += 1
            by_strat[p.strategy_code] += 1
        pool_counts["by_strategy"] = dict(by_strat)

    # 近 15 日情绪走势
    hist_rows = db.scalars(
        select(MarketSentimentDaily)
        .order_by(desc(MarketSentimentDaily.trade_date))
        .limit(15)
    ).all()
    sentiment_history = [
        {
            "trade_date": h.trade_date,
            "emotion_score": h.emotion_score,
            "emotion_stage": h.emotion_stage,
            "zt_count": h.zt_count,
            "dt_count": h.dt_count,
            "zb_rate": h.zb_rate,
            "max_height": h.max_height,
            "prev_zt_avg_pct": h.prev_zt_avg_pct,
            "total_amount": h.total_amount,
        }
        for h in reversed(hist_rows)
    ]

    return {
        "active_date": active_date,
        "available_dates": available_dates,
        "db_stats": db_stats,
        "sentiment": sentiment_obj,
        "sentiment_history": sentiment_history,
        "top_themes": top_themes,
        "ladder": ladder,
        "first_board_count": first_board_count,
        "top_concepts": top_concepts,
        "top_industries": top_industries,
        "pool_counts": pool_counts,
    }
