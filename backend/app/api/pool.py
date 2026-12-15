import json
from typing import Any, Dict, List, Optional
from fastapi import APIRouter, Depends, Query
from sqlalchemy import desc, select
from sqlalchemy.orm import Session

from app.db import get_db
from app.models import MarketSentimentDaily, PoolPerformance, PoolPick
from app.services.config_service import get_all_configs
from app.services.notifier_stub import format_morning_markdown
from app.services.pool_service import evaluate_all_performance, run_all_engines
from app.services.short_term_engine import build_auction_radar, build_social_hot_radar
from app.services.sync_service import sync_manager

router = APIRouter(prefix="/api/pool", tags=["pool"])


def _serialize_pick(p: PoolPick, perf: Optional[PoolPerformance]) -> Dict[str, Any]:
    return {
        "id": p.id,
        "trade_date": p.trade_date,
        "engine": p.engine,
        "strategy_code": p.strategy_code,
        "strategy_name": p.strategy_name,
        "code": p.code,
        "name": p.name,
        "board": p.board,
        "industry": p.industry or "未分类",
        "close": p.close,
        "pct_chg": p.pct_chg,
        "score": p.score,
        "priority": p.priority,
        "tags": json.loads(p.tags_json or "[]"),
        "risk_tags": json.loads(p.risk_tags_json or "[]"),
        "reason": p.reason,
        "metrics": json.loads(p.metrics_json or "{}"),
        "performance": (
            {
                "t1_open_pct": perf.t1_open_pct,
                "t1_high_pct": perf.t1_high_pct,
                "t1_close_pct": perf.t1_close_pct,
                "t1_promoted": perf.t1_promoted,
                "t3_close_pct": perf.t3_close_pct,
                "t5_close_pct": perf.t5_close_pct,
                "t10_close_pct": perf.t10_close_pct,
                "max_gain_5d": perf.max_gain_5d,
                "max_drawdown_5d": perf.max_drawdown_5d,
            }
            if perf
            else None
        ),
    }


@router.get("")
def list_pool_picks(
    trade_date: Optional[str] = Query(default=None),
    engine: Optional[str] = Query(default=None),
    strategy_code: Optional[str] = Query(default=None),
    priority: Optional[str] = Query(default=None),
    board: Optional[str] = Query(default=None),
    search: Optional[str] = Query(default=None),
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    target_date = trade_date
    if not target_date:
        target_date = db.scalar(select(PoolPick.trade_date).order_by(desc(PoolPick.trade_date)).limit(1))
    if not target_date:
        return {"trade_date": None, "total": 0, "items": []}

    stmt = select(PoolPick).where(PoolPick.trade_date == target_date)
    if engine and engine != "all":
        stmt = stmt.where(PoolPick.engine == engine)
    if strategy_code and strategy_code != "all":
        stmt = stmt.where(PoolPick.strategy_code == strategy_code)
    if priority and priority != "all":
        stmt = stmt.where(PoolPick.priority == priority)
    if board and board != "all":
        stmt = stmt.where(PoolPick.board == board)

    stmt = stmt.order_by(desc(PoolPick.score), PoolPick.code)
    rows = db.scalars(stmt).all()

    if search and search.strip():
        kw = search.strip().lower()
        rows = [
            r for r in rows
            if kw in r.code.lower() or kw in (r.name or "").lower() or kw in (r.industry or "").lower()
        ]

    pick_ids = [r.id for r in rows]
    perf_map: Dict[int, PoolPerformance] = {}
    if pick_ids:
        perf_rows = db.scalars(select(PoolPerformance).where(PoolPerformance.pick_id.in_(pick_ids))).all()
        perf_map = {pf.pick_id: pf for pf in perf_rows}

    items = [_serialize_pick(r, perf_map.get(r.id)) for r in rows]
    return {
        "trade_date": target_date,
        "total": len(items),
        "items": items,
    }


@router.post("/run")
def trigger_run_engines(
    trade_date: Optional[str] = Query(default=None),
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    target = trade_date or sync_manager.get_latest_open_trade_date(db)
    res = run_all_engines(db, target)
    perf = evaluate_all_performance(db)
    return {**res, "perf_eval": perf}


@router.get("/brief-preview")
def preview_morning_brief(
    trade_date: Optional[str] = Query(default=None),
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    """预览未来早盘推送的 Markdown 简报与可导入自选股代码列表。"""
    target = trade_date or db.scalar(select(PoolPick.trade_date).order_by(desc(PoolPick.trade_date)).limit(1))
    if not target:
        return {"trade_date": None, "markdown": "", "codes_short_term": [], "codes_swing": []}

    s_row = db.get(MarketSentimentDaily, target)
    summary = (
        {
            "emotion_stage": s_row.emotion_stage,
            "emotion_score": s_row.emotion_score,
            "zt_count": s_row.zt_count,
            "dt_count": s_row.dt_count,
            "zb_rate": s_row.zb_rate,
        }
        if s_row
        else {}
    )
    rows = db.scalars(
        select(PoolPick).where(PoolPick.trade_date == target).order_by(desc(PoolPick.score))
    ).all()
    picks = [
        {
            "engine": r.engine,
            "code": r.code,
            "name": r.name,
            "strategy_name": r.strategy_name,
            "score": r.score,
            "reason": r.reason,
        }
        for r in rows
    ]
    st_codes = list(dict.fromkeys(r.code for r in rows if r.engine == "short_term"))
    sw_codes = list(dict.fromkeys(r.code for r in rows if r.engine == "swing"))
    return {
        "trade_date": target,
        "markdown": format_morning_markdown(target, summary, picks),
        "codes_short_term": st_codes,
        "codes_swing": sw_codes,
    }


@router.get("/auction-radar")
def get_auction_radar(
    base_date: Optional[str] = Query(default=None, description="作为昨日分歧种子池的交易日(T-1)，默认最新情绪日"),
    live: bool = Query(default=False, description="是否实时调用同花顺官方 9:25 集合竞价快照 API"),
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    """9:25 集合竞价弱转强雷达：优先调用同花顺 /api/a-share/auction/snapshot 实时竞价快照（含竞价金额/量比/竞昨比）。"""
    target = base_date or db.scalar(
        select(MarketSentimentDaily.trade_date).order_by(desc(MarketSentimentDaily.trade_date)).limit(1)
    )
    if not target:
        return {"base_date": None, "mode": "plan", "total": 0, "confirmed_count": 0, "items": []}

    cfgs = get_all_configs(db)
    live_map: Optional[Dict[str, Dict[str, Any]]] = None
    if live:
        if sync_manager.ths_provider.is_configured():
            try:
                # 先取出种子股列表，直接 1 次调用同花顺官方集合竞价快照（~0.3秒）
                plan = build_auction_radar(db, target, cfgs["global_filters"], cfgs["short_term_params"], None)
                seed_codes = [it["code"] for it in plan.get("items", [])]
                if seed_codes:
                    live_map = sync_manager.ths_provider.fetch_auction_snapshot(seed_codes, stage="final")
                    if not live_map:
                        live_map = sync_manager.ths_provider.fetch_auction_snapshot(seed_codes, stage="live")
            except Exception:
                live_map = None
        if not live_map:
            try:
                spot_rows = sync_manager.ak_provider.fetch_spot_snapshot(prefer_sina=True)
                live_map = {s["code"]: s for s in spot_rows}
            except Exception:
                live_map = None

    return build_auction_radar(
        db=db,
        base_date=target,
        global_filters=cfgs["global_filters"],
        params=cfgs["short_term_params"],
        live_spot_map=live_map,
    )


@router.get("/social-hot-radar")
def get_social_hot_radar(
    trade_date: Optional[str] = Query(default=None, description="交易日，默认最新情绪日"),
    live: bool = Query(default=False, description="是否实时拉取同花顺+东财+雪球最新热榜及实时行情"),
    period: str = Query(default="hour", description="同花顺热榜周期：hour(小时实时榜,适合14:45) | day(24h日榜)"),
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    """三端实时人气热榜雷达：支持盘中/14:45 尾盘一键实时扫描（热榜 + 同花顺百股毫秒级实时行情）。"""
    target = trade_date or db.scalar(
        select(MarketSentimentDaily.trade_date).order_by(desc(MarketSentimentDaily.trade_date)).limit(1)
    ) or sync_manager.get_latest_open_trade_date(db)

    cfgs = get_all_configs(db)
    live_bundle: Optional[Dict[str, Any]] = None
    live_spot_map: Optional[Dict[str, Dict[str, Any]]] = None

    # 若指定 live=True，或本地尚无当日落库热榜，则实时抓取三端热榜
    if not live:
        snapshot = build_social_hot_radar(
            db=db,
            trade_date=target,
            global_filters=cfgs["global_filters"],
            params=cfgs["short_term_params"],
            live_bundle=None,
            live_spot_map=None,
        )
        if snapshot["total"] > 0:
            snapshot["platforms"] = {
                "ths": {"active": True, "source": "db_snapshot"},
                "em": {"active": any(it["em_rank"] or it["em_up_rank"] for it in snapshot["items"]), "source": "db_snapshot"},
                "xq": {
                    **sync_manager.social_hot_provider.get_xueqiu_status(),
                    "active": any(it["xq_rank"] for it in snapshot["items"]),
                },
            }
            return snapshot
        live = True

    if live:
        live_bundle = sync_manager.social_hot_provider.fetch_live_hot_bundle(period=period)
        hot_codes = [it["code"] for it in (live_bundle.get("items") or [])[:120]]
        if hot_codes and sync_manager.ths_provider.is_configured():
            try:
                live_spot_map = sync_manager.ths_provider.fetch_spot_by_codes(hot_codes)
            except Exception:
                live_spot_map = None

    return build_social_hot_radar(
        db=db,
        trade_date=target,
        global_filters=cfgs["global_filters"],
        params=cfgs["short_term_params"],
        live_bundle=live_bundle,
        live_spot_map=live_spot_map,
    )
