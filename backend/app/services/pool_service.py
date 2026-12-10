from collections import defaultdict
import json
import logging
from typing import Any, Dict, List, Optional
from sqlalchemy import delete, desc, select
from sqlalchemy.orm import Session

from app.models import (
    DailyBar,
    LimitPoolDaily,
    PoolPerformance,
    PoolPick,
    TradeCalendar,
)
from app.services.config_service import get_all_configs
from app.services.short_term_engine import compute_sentiment_and_themes, run_short_term_engine
from app.services.swing_engine import run_swing_engine

logger = logging.getLogger(__name__)


def _apply_resonance_bonus(st_picks: List[Dict[str, Any]], sw_picks: List[Dict[str, Any]]) -> None:
    """
    多策略共振识别：
      - 同一只股在当日同时命中多个子策略时，自动置顶共振标签并提升评分；
      - 若同时命中「短线引擎 + 波段引擎」，额外标注「⚡双引擎共振」。
    """
    all_picks = st_picks + sw_picks
    by_code: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
    for item in all_picks:
        by_code[item["code"]].append(item)

    for _code, grp in by_code.items():
        if len(grp) < 2:
            continue
        engines = {g["engine"] for g in grp}
        strat_names = list(dict.fromkeys(g["strategy_name"] for g in grp))
        is_dual = len(engines) >= 2
        badge = "⚡双引擎共振" if is_dual else f"多策略共振({len(strat_names)})"
        bonus = 6.0 if is_dual else 3.5

        for item in grp:
            tags = item.setdefault("tags", [])
            if badge not in tags:
                tags.insert(0, badge)
            item["score"] = round(min(99.0, float(item.get("score", 60.0)) + bonus), 1)
            if item["score"] >= 80:
                item["priority"] = "HIGH"
            metrics = item.setdefault("metrics", {})
            metrics["resonance_count"] = len(strat_names)
            metrics["resonance_strategies"] = strat_names
            metrics["dual_engine"] = is_dual


def _upsert_picks(db: Session, trade_date: str, engine_name: str, items: List[Dict[str, Any]]) -> int:
    old_ids = db.scalars(
        select(PoolPick.id).where(
            PoolPick.trade_date == trade_date,
            PoolPick.engine == engine_name,
        )
    ).all()
    if old_ids:
        db.execute(delete(PoolPerformance).where(PoolPerformance.pick_id.in_(old_ids)))
        db.execute(delete(PoolPick).where(PoolPick.id.in_(old_ids)))

    for item in items:
        db.add(
            PoolPick(
                trade_date=trade_date,
                engine=item["engine"],
                strategy_code=item["strategy_code"],
                strategy_name=item["strategy_name"],
                code=item["code"],
                name=item["name"],
                board=item["board"],
                industry=item.get("industry"),
                close=item.get("close"),
                pct_chg=item.get("pct_chg"),
                score=item.get("score", 0.0),
                priority=item.get("priority", "MEDIUM"),
                tags_json=json.dumps(item.get("tags", []), ensure_ascii=False),
                risk_tags_json=json.dumps(item.get("risk_tags", []), ensure_ascii=False),
                reason=item.get("reason", ""),
                metrics_json=json.dumps(item.get("metrics", {}), ensure_ascii=False),
            )
        )
    db.flush()
    return len(items)


def run_all_engines(db: Session, trade_date: str) -> Dict[str, Any]:
    """针对指定交易日运行短线题材/连板 + 波段趋势突破双引擎，并计算多策略共振后落库。"""
    configs = get_all_configs(db)
    global_filters = configs["global_filters"]
    st_params = configs["short_term_params"]
    sw_params = configs["swing_params"]

    compute_sentiment_and_themes(db, trade_date)

    st_picks = run_short_term_engine(db, trade_date, global_filters, st_params)
    sw_picks = run_swing_engine(db, trade_date, global_filters, sw_params)

    _apply_resonance_bonus(st_picks, sw_picks)

    st_cnt = _upsert_picks(db, trade_date, "short_term", st_picks)
    sw_cnt = _upsert_picks(db, trade_date, "swing", sw_picks)
    db.commit()

    logger.info("Engines finished for %s: short_term=%d, swing=%d", trade_date, st_cnt, sw_cnt)
    return {
        "trade_date": trade_date,
        "short_term_count": st_cnt,
        "swing_count": sw_cnt,
        "total": st_cnt + sw_cnt,
    }


def evaluate_all_performance(db: Session, lookback_days: int = 45) -> Dict[str, Any]:
    """
    严格按 A 股交易日历对齐回填历史选股池的 T+1 / T+3 / T+5 / T+10 表现。
    避免因部分股票尚未回补中间交易日而把 T+4 误当成 T+1 的统计失真。
    """
    recent_dates = db.scalars(
        select(PoolPick.trade_date)
        .distinct()
        .order_by(desc(PoolPick.trade_date))
        .limit(lookback_days)
    ).all()
    if not recent_dates:
        return {"evaluated": 0}

    picks = db.scalars(
        select(PoolPick).where(PoolPick.trade_date.in_(recent_dates))
    ).all()
    if not picks:
        return {"evaluated": 0}

    codes = list({p.code for p in picks})
    min_date = min(recent_dates)

    # 加载交易日历，构建精确的交易日序号映射
    open_dates = db.scalars(
        select(TradeCalendar.trade_date)
        .where(TradeCalendar.is_open == True, TradeCalendar.trade_date >= min_date)  # noqa: E712
        .order_by(TradeCalendar.trade_date)
    ).all()
    date_to_idx = {d: i for i, d in enumerate(open_dates)}

    # 一次性拉出相关股票日线并按 (code, trade_date) 建索引
    bar_rows = db.scalars(
        select(DailyBar)
        .where(DailyBar.code.in_(codes), DailyBar.trade_date >= min_date)
        .order_by(DailyBar.code, DailyBar.trade_date)
    ).all()
    bars_by_code_date: Dict[str, Dict[str, DailyBar]] = defaultdict(dict)
    for b in bar_rows:
        bars_by_code_date[b.code][b.trade_date] = b

    zt_pairs = set(
        db.execute(
            select(LimitPoolDaily.trade_date, LimitPoolDaily.code).where(
                LimitPoolDaily.pool_type == "zt",
                LimitPoolDaily.trade_date >= min_date,
            )
        ).all()
    )

    evaluated = 0
    for p in picks:
        idx = date_to_idx.get(p.trade_date)
        if idx is None:
            continue
        code_bars = bars_by_code_date.get(p.code)
        if not code_bars:
            continue

        # 必须存在严格 T+1 交易日的真实K线才纳入追踪（防止跨天错位）
        t1_date = open_dates[idx + 1] if idx + 1 < len(open_dates) else None
        if not t1_date or t1_date not in code_bars:
            # 清理可能残留的旧错位记录
            old_pf = db.get(PoolPerformance, p.id)
            if old_pf:
                db.delete(old_pf)
            continue

        entry_bar = code_bars.get(p.trade_date)
        entry_close: Optional[float] = entry_bar.close if (entry_bar and entry_bar.close and entry_bar.close > 0) else p.close
        if not entry_close or entry_close <= 0:
            continue

        t1 = code_bars[t1_date]
        t1_open_pct = round((t1.open / entry_close - 1.0) * 100.0, 2)
        t1_high_pct = round((t1.high / entry_close - 1.0) * 100.0, 2)
        t1_close_pct = round((t1.close / entry_close - 1.0) * 100.0, 2)

        limit_thresh = 19.5 if p.board in ("CHINEXT", "STAR") else (29.0 if p.board == "BSE" else 9.6)
        t1_promoted = ((t1.trade_date, p.code) in zt_pairs) or ((t1.pct_chg or 0.0) >= limit_thresh)

        def _offset_close_pct(offset: int) -> Optional[float]:
            if idx + offset >= len(open_dates):
                return None
            b = code_bars.get(open_dates[idx + offset])
            if not b or not b.close:
                return None
            return round((b.close / entry_close - 1.0) * 100.0, 2)

        t3_close_pct = _offset_close_pct(3)
        t5_close_pct = _offset_close_pct(5)
        t10_close_pct = _offset_close_pct(10)

        # 5个交易日窗口内已发生的最高/最低极值
        win5_bars: List[DailyBar] = []
        for off in range(1, 6):
            if idx + off < len(open_dates):
                b = code_bars.get(open_dates[idx + off])
                if b:
                    win5_bars.append(b)
        max_gain_5d = round((max(b.high for b in win5_bars) / entry_close - 1.0) * 100.0, 2) if win5_bars else None
        max_drawdown_5d = round((min(b.low for b in win5_bars) / entry_close - 1.0) * 100.0, 2) if win5_bars else None

        perf = db.get(PoolPerformance, p.id)
        if not perf:
            perf = PoolPerformance(
                pick_id=p.id,
                trade_date=p.trade_date,
                engine=p.engine,
                strategy_code=p.strategy_code,
                code=p.code,
                entry_close=entry_close,
            )
            db.add(perf)
        else:
            perf.entry_close = entry_close

        perf.t1_open_pct = t1_open_pct
        perf.t1_high_pct = t1_high_pct
        perf.t1_close_pct = t1_close_pct
        perf.t1_promoted = t1_promoted
        perf.t3_close_pct = t3_close_pct
        perf.t5_close_pct = t5_close_pct
        perf.t10_close_pct = t10_close_pct
        perf.max_gain_5d = max_gain_5d
        perf.max_drawdown_5d = max_drawdown_5d
        evaluated += 1

    db.commit()
    return {"evaluated": evaluated}
