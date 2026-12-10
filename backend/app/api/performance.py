from collections import defaultdict
from typing import Any, Dict, List, Optional
from fastapi import APIRouter, Depends, Query
from sqlalchemy import desc, select
from sqlalchemy.orm import Session

from app.db import get_db
from app.models import PoolPerformance, PoolPick
from app.services.pool_service import evaluate_all_performance

router = APIRouter(prefix="/api/performance", tags=["performance"])


def _avg(vals: List[float]) -> Optional[float]:
    return round(sum(vals) / len(vals), 2) if vals else None


def _win_rate(vals: List[float]) -> Optional[float]:
    return round(sum(1 for v in vals if v > 0) / len(vals) * 100.0, 1) if vals else None


def _summarize_group(rows: List[PoolPerformance]) -> Dict[str, Any]:
    t1_open = [r.t1_open_pct for r in rows if r.t1_open_pct is not None]
    t1_high = [r.t1_high_pct for r in rows if r.t1_high_pct is not None]
    t1_close = [r.t1_close_pct for r in rows if r.t1_close_pct is not None]
    t1_prom = [r.t1_promoted for r in rows if r.t1_promoted is not None]
    t3 = [r.t3_close_pct for r in rows if r.t3_close_pct is not None]
    t5 = [r.t5_close_pct for r in rows if r.t5_close_pct is not None]
    t10 = [r.t10_close_pct for r in rows if r.t10_close_pct is not None]
    mg5 = [r.max_gain_5d for r in rows if r.max_gain_5d is not None]
    md5 = [r.max_drawdown_5d for r in rows if r.max_drawdown_5d is not None]

    return {
        "sample_count": len(rows),
        "t1_open_avg": _avg(t1_open),
        "t1_high_avg": _avg(t1_high),
        "t1_close_avg": _avg(t1_close),
        "t1_win_rate": _win_rate(t1_close),
        "t1_promote_rate": round(sum(1 for p in t1_prom if p) / len(t1_prom) * 100.0, 1) if t1_prom else None,
        "t3_close_avg": _avg(t3),
        "t3_win_rate": _win_rate(t3),
        "t5_close_avg": _avg(t5),
        "t5_win_rate": _win_rate(t5),
        "t10_close_avg": _avg(t10),
        "max_gain_5d_avg": _avg(mg5),
        "max_drawdown_5d_avg": _avg(md5),
    }


@router.get("/summary")
def get_performance_summary(
    engine: str = Query(default="all"),
    days: int = Query(default=30, ge=1, le=180),
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    recent_dates = db.scalars(
        select(PoolPerformance.trade_date)
        .distinct()
        .order_by(desc(PoolPerformance.trade_date))
        .limit(days)
    ).all()
    if not recent_dates:
        return {"overall": _summarize_group([]), "by_strategy": [], "by_date": []}

    stmt = select(PoolPerformance).where(PoolPerformance.trade_date.in_(recent_dates))
    if engine != "all":
        stmt = stmt.where(PoolPerformance.engine == engine)
    rows = db.scalars(stmt).all()

    # 拉策略中文名映射
    pick_names = dict(
        db.execute(
            select(PoolPick.strategy_code, PoolPick.strategy_name).distinct()
        ).all()
    )

    by_strat_map: Dict[str, List[PoolPerformance]] = defaultdict(list)
    by_date_map: Dict[str, List[PoolPerformance]] = defaultdict(list)
    for r in rows:
        by_strat_map[r.strategy_code].append(r)
        by_date_map[r.trade_date].append(r)

    by_strategy = [
        {
            "strategy_code": sc,
            "strategy_name": pick_names.get(sc, sc),
            "engine": grp[0].engine,
            **_summarize_group(grp),
        }
        for sc, grp in by_strat_map.items()
    ]
    by_strategy.sort(key=lambda x: x["sample_count"], reverse=True)

    by_date = [
        {"trade_date": d, **_summarize_group(by_date_map[d])}
        for d in sorted(by_date_map.keys())
    ]

    return {
        "overall": _summarize_group(rows),
        "by_strategy": by_strategy,
        "by_date": by_date,
    }


@router.get("/records")
def get_performance_records(
    engine: str = Query(default="all"),
    strategy_code: str = Query(default="all"),
    limit: int = Query(default=100, ge=10, le=500),
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    stmt = (
        select(PoolPerformance, PoolPick)
        .join(PoolPick, PoolPerformance.pick_id == PoolPick.id)
        .order_by(desc(PoolPerformance.trade_date), desc(PoolPick.score))
        .limit(limit)
    )
    if engine != "all":
        stmt = stmt.where(PoolPerformance.engine == engine)
    if strategy_code != "all":
        stmt = stmt.where(PoolPerformance.strategy_code == strategy_code)

    pairs = db.execute(stmt).all()
    records = [
        {
            "pick_id": pf.pick_id,
            "trade_date": pf.trade_date,
            "engine": pf.engine,
            "strategy_code": pf.strategy_code,
            "strategy_name": pk.strategy_name,
            "code": pk.code,
            "name": pk.name,
            "industry": pk.industry or "未分类",
            "score": pk.score,
            "entry_close": pf.entry_close,
            "t1_open_pct": pf.t1_open_pct,
            "t1_high_pct": pf.t1_high_pct,
            "t1_close_pct": pf.t1_close_pct,
            "t1_promoted": pf.t1_promoted,
            "t3_close_pct": pf.t3_close_pct,
            "t5_close_pct": pf.t5_close_pct,
            "t10_close_pct": pf.t10_close_pct,
            "max_gain_5d": pf.max_gain_5d,
            "max_drawdown_5d": pf.max_drawdown_5d,
        }
        for pf, pk in pairs
    ]
    return {"total": len(records), "items": records}


@router.post("/recalculate")
def recalculate_performance(db: Session = Depends(get_db)) -> Dict[str, Any]:
    return evaluate_all_performance(db)
