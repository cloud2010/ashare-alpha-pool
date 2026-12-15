from collections import defaultdict
import json
from typing import Any, Dict, List, Optional, Set
import pandas as pd
from sqlalchemy import desc, select
from sqlalchemy.orm import Session

from app.models import (
    ConceptDaily,
    DailyBar,
    LhbDaily,
    LimitPoolDaily,
    MarketSentimentDaily,
    SocialHotDaily,
    Stock,
    TradeCalendar,
)
from app.providers.base import classify_board


def _board_allowed(code: str, name: str, filters: Dict[str, Any]) -> bool:
    if filters.get("exclude_st", True):
        if "ST" in (name or "").upper() or "退" in (name or ""):
            return False
    board = classify_board(code)
    if board == "MAIN" and not filters.get("allow_main", True):
        return False
    if board == "CHINEXT" and not filters.get("allow_chinext", True):
        return False
    if board == "STAR" and not filters.get("allow_star", False):
        return False
    if board == "BSE" and not filters.get("allow_bse", False):
        return False
    return board in ("MAIN", "CHINEXT", "STAR", "BSE")


def _time_to_minutes(t: Optional[str]) -> Optional[int]:
    if not t or ":" not in t:
        return None
    parts = t.split(":")
    try:
        return int(parts[0]) * 60 + int(parts[1])
    except ValueError:
        return None


def _load_kline_context(db: Session, codes: List[str], trade_date: str, n_bars: int = 70) -> Dict[str, Dict[str, Any]]:
    """
    为短线标的批量加载本地前复权日线上下文（前60日高点、20日涨幅、前20日均量、MA5/MA20/MA60），
    用于识别“低位启动首板”与“首板放量突破60日平台”。
    """
    if not codes:
        return {}
    cal_dates = db.scalars(
        select(TradeCalendar.trade_date)
        .where(TradeCalendar.is_open == True, TradeCalendar.trade_date <= trade_date)  # noqa: E712
        .order_by(desc(TradeCalendar.trade_date))
        .limit(n_bars)
    ).all()
    start_date = cal_dates[-1] if cal_dates else (pd.Timestamp(trade_date) - pd.Timedelta(days=120)).strftime("%Y-%m-%d")

    rows = db.execute(
        select(
            DailyBar.code,
            DailyBar.trade_date,
            DailyBar.high,
            DailyBar.close,
            DailyBar.volume,
        )
        .where(
            DailyBar.code.in_(codes),
            DailyBar.trade_date >= start_date,
            DailyBar.trade_date <= trade_date,
        )
        .order_by(DailyBar.code, DailyBar.trade_date)
    ).all()
    if not rows:
        return {}

    df = pd.DataFrame(rows, columns=["code", "trade_date", "high", "close", "volume"])
    ctx: Dict[str, Dict[str, Any]] = {}
    for code, grp in df.groupby("code", sort=False):
        if len(grp) < 6 or grp["trade_date"].iloc[-1] != trade_date:
            continue
        closes = grp["close"].values
        highs = grp["high"].values
        vols = grp["volume"].values
        curr_close = float(closes[-1])
        ma5 = float(closes[-5:].mean()) if len(closes) >= 5 else None
        ma20 = float(closes[-20:].mean()) if len(closes) >= 20 else None
        ma60 = float(closes[-60:].mean()) if len(closes) >= 60 else None
        ret_5 = float((curr_close / closes[-6] - 1.0) * 100.0) if len(closes) >= 6 and closes[-6] > 0 else None
        # 前20日涨幅（不含今日）
        pre20_ret = float((closes[-2] / closes[-22] - 1.0) * 100.0) if len(closes) >= 22 and closes[-22] > 0 else None
        # 前60日最高价（不含今日）
        win = min(60, len(highs) - 1)
        prev_high_60 = float(highs[-(win + 1):-1].max()) if win >= 20 else None
        prev_vol_ma20 = float(vols[-21:-1].mean()) if len(vols) >= 21 else None
        vol_ratio = round(float(vols[-1]) / prev_vol_ma20, 2) if prev_vol_ma20 and prev_vol_ma20 > 0 else None
        ctx[code] = {
            "bars_count": len(grp),
            "ma5": round(ma5, 2) if ma5 else None,
            "ma20": round(ma20, 2) if ma20 else None,
            "ma60": round(ma60, 2) if ma60 else None,
            "ret_5": round(ret_5, 2) if ret_5 is not None else None,
            "pre20_ret": round(pre20_ret, 2) if pre20_ret is not None else None,
            "prev_high_60": round(prev_high_60, 2) if prev_high_60 else None,
            "vol_ratio": vol_ratio,
            "breakout_60": bool(prev_high_60 and len(grp) >= 55 and curr_close >= prev_high_60 * 0.995),
            "above_ma60": bool(ma60 and curr_close > ma60),
        }
    return ctx


def compute_sentiment_and_themes(
    db: Session,
    trade_date: str,
    spot_breadth: Optional[Dict[str, Any]] = None,
    official_stats: Optional[Dict[str, Any]] = None,
) -> MarketSentimentDaily:
    """根据当日涨停/炸板/跌停/昨日涨停池与板块表现，计算市场情绪温度、周期阶段与主线题材。"""
    zt_rows = db.scalars(
        select(LimitPoolDaily).where(
            LimitPoolDaily.trade_date == trade_date,
            LimitPoolDaily.pool_type == "zt",
        )
    ).all()
    zb_rows = db.scalars(
        select(LimitPoolDaily).where(
            LimitPoolDaily.trade_date == trade_date,
            LimitPoolDaily.pool_type == "zbgc",
        )
    ).all()
    dt_rows = db.scalars(
        select(LimitPoolDaily).where(
            LimitPoolDaily.trade_date == trade_date,
            LimitPoolDaily.pool_type == "dt",
        )
    ).all()
    prev_zt_rows = db.scalars(
        select(LimitPoolDaily).where(
            LimitPoolDaily.trade_date == trade_date,
            LimitPoolDaily.pool_type == "prev_zt",
        )
    ).all()

    non_st_zt = [r for r in zt_rows if "ST" not in (r.name or "").upper()]
    non_st_dt = [r for r in dt_rows if "ST" not in (r.name or "").upper()]

    zt_count = len(non_st_zt)
    dt_count = len(non_st_dt)
    zb_count = len(zb_rows)
    zb_rate = round(zb_count / (zt_count + zb_count) * 100.0, 2) if (zt_count + zb_count) > 0 else 0.0

    max_height = max((r.limit_days or 1 for r in non_st_zt), default=0)
    max_stocks = [r.name for r in non_st_zt if (r.limit_days or 1) == max_height and max_height >= 2]

    prev_pcts = [r.pct_chg for r in prev_zt_rows if r.pct_chg is not None]
    prev_zt_avg_pct = round(sum(prev_pcts) / len(prev_pcts), 2) if prev_pcts else None

    zt_codes = {r.code for r in non_st_zt}
    prev_1b = [r for r in prev_zt_rows if (r.limit_days or 1) == 1]
    prev_2b = [r for r in prev_zt_rows if (r.limit_days or 0) == 2]
    promote_1to2 = (
        round(sum(1 for r in prev_1b if r.code in zt_codes) / len(prev_1b) * 100.0, 2)
        if prev_1b else None
    )
    promote_2to3 = (
        round(sum(1 for r in prev_2b if r.code in zt_codes) / len(prev_2b) * 100.0, 2)
        if prev_2b else None
    )
    if official_stats:
        if official_stats.get("promote_1to2_rate") is not None:
            promote_1to2 = official_stats["promote_1to2_rate"]
        if official_stats.get("promote_2to3_rate") is not None:
            promote_2to3 = official_stats["promote_2to3_rate"]

    industry_pct_map: Dict[str, float] = {}
    concept_rows = db.scalars(
        select(ConceptDaily).where(ConceptDaily.trade_date == trade_date)
    ).all()
    for c in concept_rows:
        if c.pct_chg is not None:
            industry_pct_map[c.concept_name] = c.pct_chg

    theme_groups: Dict[str, List[LimitPoolDaily]] = defaultdict(list)
    for r in non_st_zt:
        ind = (r.industry or "其他").strip() or "其他"
        theme_groups[ind].append(r)

    top_themes: List[Dict[str, Any]] = []
    for ind, members in theme_groups.items():
        if ind == "其他":
            continue
        members_sorted = sorted(
            members,
            key=lambda x: (x.limit_days or 1, -(_time_to_minutes(x.first_seal_time) or 999), x.sealed_amount or 0.0),
            reverse=True,
        )
        leader = members_sorted[0]
        sector_pct = industry_pct_map.get(ind)
        avg_days = sum(m.limit_days or 1 for m in members) / len(members)
        strength = len(members) * 10 + avg_days * 3 + (sector_pct or 0.0) * 1.5
        top_themes.append({
            "name": ind,
            "zt_count": len(members),
            "max_limit_days": max(m.limit_days or 1 for m in members),
            "sector_pct": round(sector_pct, 2) if sector_pct is not None else None,
            "leader_code": leader.code,
            "leader_name": leader.name,
            "leader_days": leader.limit_days or 1,
            "strength": round(strength, 2),
        })
    top_themes.sort(key=lambda x: x["strength"], reverse=True)

    for c in concept_rows:
        if c.concept_type == "industry" and c.concept_name in theme_groups:
            c.zt_count = len(theme_groups[c.concept_name])

    score = 50.0
    score += min(zt_count, 100) * 0.35 - 12.0
    score -= min(dt_count, 40) * 0.8
    score -= max(zb_rate - 25.0, 0.0) * 0.45
    if prev_zt_avg_pct is not None:
        score += max(min(prev_zt_avg_pct * 3.2, 15.0), -18.0)
    if max_height >= 5:
        score += 8.0
    elif max_height <= 2:
        score -= 8.0
    score = round(max(5.0, min(98.0, score)), 1)

    if score >= 78:
        stage = "高潮"
    elif score >= 64:
        stage = "发酵"
    elif score >= 50:
        stage = "修复" if (prev_zt_avg_pct or 0) >= 1.0 else "分歧"
    elif score >= 35:
        stage = "退潮"
    else:
        stage = "冰点"

    existing = db.get(MarketSentimentDaily, trade_date)
    if not existing:
        existing = MarketSentimentDaily(trade_date=trade_date)
        db.add(existing)

    if spot_breadth:
        existing.total_amount = spot_breadth.get("total_amount", existing.total_amount)
        existing.up_count = spot_breadth.get("up_count", existing.up_count)
        existing.down_count = spot_breadth.get("down_count", existing.down_count)

    existing.zt_count = zt_count
    existing.dt_count = dt_count
    existing.zb_count = zb_count
    existing.zb_rate = zb_rate
    existing.max_height = max_height
    existing.max_height_stocks = ",".join(max_stocks[:5])
    existing.prev_zt_avg_pct = prev_zt_avg_pct
    existing.promote_1to2_rate = promote_1to2
    existing.promote_2to3_rate = promote_2to3
    existing.emotion_score = score
    existing.emotion_stage = stage
    existing.top_themes_json = json.dumps(top_themes[:12], ensure_ascii=False)
    db.flush()
    return existing


def run_short_term_engine(
    db: Session,
    trade_date: str,
    global_filters: Dict[str, Any],
    params: Dict[str, Any],
) -> List[Dict[str, Any]]:
    """
    引擎 A：短线题材 / 连板选股池（8 大子策略）
      1) st_main_first_board:     主线强势首板（封成比+低位启动优化）
      2) st_relay_ladder:         连板换手接力（情绪周期+换手良性优化）
      3) st_weak_to_strong:       弱转强高开反包（昨炸板/烂板/断板 -> 今日竞价高开换手转强反包）
      4) st_core_army:            中军趋势大成交（成交额>=20亿 + 主线/强行业领涨容量核心）
      5) st_rebound:              断板承接反包（防核按钮/爆量派发收紧优化）
      6) st_first_limit_breakout: 低位首板平台突破（短线+60日趋势突破共振）
      7) st_lhb_resonance:        龙虎榜主力净买（游资/机构合力）
      8) st_social_consensus:     三端人气新晋共振（雪球×同花顺×东财跨端共识+量价强攻+过热避坑）
    """
    if not params.get("enabled", True):
        return []

    sentiment = db.get(MarketSentimentDaily, trade_date)
    if not sentiment:
        sentiment = compute_sentiment_and_themes(db, trade_date)

    top_themes: List[Dict[str, Any]] = json.loads(sentiment.top_themes_json or "[]")
    top_n = int(params.get("top_theme_count", 5))
    min_theme_zt = int(params.get("min_theme_zt_count", 2))
    main_themes: Set[str] = {
        t["name"] for t in top_themes[:top_n] if t.get("zt_count", 0) >= min_theme_zt
    }
    theme_rank_map = {t["name"]: idx + 1 for idx, t in enumerate(top_themes)}

    zt_rows = db.scalars(
        select(LimitPoolDaily).where(
            LimitPoolDaily.trade_date == trade_date,
            LimitPoolDaily.pool_type == "zt",
        )
    ).all()
    prev_zt_rows = db.scalars(
        select(LimitPoolDaily).where(
            LimitPoolDaily.trade_date == trade_date,
            LimitPoolDaily.pool_type == "prev_zt",
        )
    ).all()
    zb_rows = db.scalars(
        select(LimitPoolDaily).where(
            LimitPoolDaily.trade_date == trade_date,
            LimitPoolDaily.pool_type == "zbgc",
        )
    ).all()

    lhb_rows = db.scalars(select(LhbDaily).where(LhbDaily.trade_date == trade_date)).all()
    lhb_map: Dict[str, LhbDaily] = {r.code: r for r in lhb_rows}
    zt_map: Dict[str, LimitPoolDaily] = {r.code: r for r in zt_rows}
    zb_code_set: Set[str] = {r.code for r in zb_rows}

    involved_codes = list({r.code for r in zt_rows + prev_zt_rows + zb_rows} | set(lhb_map.keys()))
    stock_map: Dict[str, Stock] = {
        s.code: s
        for s in db.scalars(select(Stock).where(Stock.code.in_(involved_codes))).all()
    } if involved_codes else {}

    # 批量加载日线上下文（支撑低位首板判定与首板突破60日平台策略）
    kline_ctx = _load_kline_context(db, involved_codes, trade_date)

    min_sealed_yuan = float(params.get("min_sealed_wan", 1500.0)) * 10000.0
    min_seal_ratio = float(params.get("min_seal_amount_ratio", 0.08))
    max_open_times = int(params.get("max_open_times", 2))
    min_turnover = float(params.get("min_turnover", 3.5))
    max_turnover = float(params.get("max_turnover", 32.0))
    rebound_min_pct = float(params.get("rebound_min_pct", -3.0))
    rebound_max_turn = float(params.get("rebound_max_turnover", 28.0))
    lhb_min_net_yuan = float(params.get("lhb_min_net_wan", 3000.0)) * 10000.0
    wts_min_open_pct = float(params.get("wts_min_open_pct", 1.0))
    wts_min_close_pct = float(params.get("wts_min_close_pct", 4.5))
    core_army_min_yuan = float(params.get("core_army_min_amount_yi", 20.0)) * 1e8
    core_army_min_pct = float(params.get("core_army_min_pct", 4.0))
    max_picks = int(params.get("max_picks_per_strategy", 15))
    weak_market = sentiment.emotion_stage in ("退潮", "冰点") or sentiment.zb_rate >= 35.0

    picks: List[Dict[str, Any]] = []

    # ------------------------------------------------------------------
    # 子策略 1：主线强势首板 (st_main_first_board) —— 封成比 + 低位启动优化
    # ------------------------------------------------------------------
    if params.get("enable_first_board", True):
        cands: List[Dict[str, Any]] = []
        for r in zt_rows:
            if (r.limit_days or 1) != 1:
                continue
            if not _board_allowed(r.code, r.name, global_filters):
                continue
            if (r.open_times or 0) > max_open_times:
                continue

            ind = (r.industry or (stock_map.get(r.code).industry if stock_map.get(r.code) else None) or "未分类")
            in_main = ind in main_themes
            sealed = r.sealed_amount or 0.0
            amount = r.amount or 0.0
            seal_ratio = round(sealed / amount, 3) if amount > 0 else 0.0
            first_min = _time_to_minutes(r.first_seal_time)
            is_early = first_min is not None and first_min <= 10 * 60 + 30

            # 过滤尾盘 14:40 后偷袭且封单不足的弱板
            if first_min is not None and first_min >= 14 * 60 + 40 and sealed < min_sealed_yuan * 2:
                continue
            if not in_main and not (is_early and sealed >= min_sealed_yuan):
                continue

            score = 44.0
            tags: List[str] = ["首板"]
            risks: List[str] = []

            if in_main:
                rank = theme_rank_map.get(ind, 9)
                score += 22.0 if rank <= 2 else 15.0
                tags.append(f"主线#{rank}·{ind}")
            else:
                tags.append(ind)

            if first_min is not None:
                if first_min <= 9 * 60 + 45:
                    score += 18.0
                    tags.append("早盘秒板")
                elif first_min <= 10 * 60 + 30:
                    score += 12.0
                    tags.append("上午强封")
                elif first_min <= 13 * 60 + 30:
                    score += 5.0
                elif first_min >= 14 * 60 + 30:
                    score -= 10.0
                    risks.append("尾盘偷袭板")

            # 封单绝对额 + 封成比联合评分
            if sealed >= 1e8:
                score += 12.0
                tags.append(f"封单{sealed/1e8:.2f}亿")
            elif sealed >= 4e7:
                score += 8.0
                tags.append(f"封单{sealed/1e4:.0f}万")
            elif sealed >= min_sealed_yuan:
                score += 4.0

            if seal_ratio >= 0.30:
                score += 8.0
                tags.append(f"高封成比{seal_ratio:.2f}")
            elif seal_ratio >= min_seal_ratio:
                score += 4.0
            elif sealed < min_sealed_yuan and amount > 5e8:
                score -= 5.0
                risks.append("大成交弱封单")

            if (r.open_times or 0) == 0:
                score += 8.0
                tags.append("零炸板")
            elif (r.open_times or 0) >= 2:
                score -= 7.0
                risks.append(f"盘中炸板{r.open_times}次")

            turn = r.turnover or 0.0
            if 4.0 <= turn <= 18.0:
                score += 7.0
                tags.append("换手良性")
            elif 0 < turn < 2.0:
                risks.append("缩量一字/难买进")
            elif turn > max_turnover:
                score -= 6.0
                risks.append(f"超高换手({turn:.1f}%)")

            kc = kline_ctx.get(r.code)
            if kc:
                if kc.get("pre20_ret") is not None:
                    if kc["pre20_ret"] <= 15.0:
                        score += 6.0
                        tags.append("低位启动")
                    elif kc["pre20_ret"] >= 35.0:
                        score -= 6.0
                        risks.append(f"前期已涨{kc['pre20_ret']:.0f}%")

            lhb = lhb_map.get(r.code)
            if lhb and (lhb.net_amount or 0) > 0:
                score += 7.0
                tags.append(f"龙虎榜净买{lhb.net_amount/1e4:.0f}万")
            elif lhb and (lhb.net_amount or 0) < -3e7:
                risks.append("龙虎榜大幅净卖")

            if weak_market:
                risks.append(f"情绪{sentiment.emotion_stage}控仓")

            score = round(max(10.0, min(98.0, score)), 1)
            priority = "HIGH" if score >= 80 else ("MEDIUM" if score >= 65 else "WATCH")
            reason_extra = f" | 涨停原因：{r.reason}" if r.reason else ""
            reason = (
                f"{ind}方向首板，{r.first_seal_time or '--'}首封，封单{sealed/1e4:.0f}万"
                f"（封成比{seal_ratio:.2f}），炸板{r.open_times or 0}次，换手{turn:.1f}%{reason_extra}"
            )
            cands.append({
                "trade_date": trade_date,
                "engine": "short_term",
                "strategy_code": "st_main_first_board",
                "strategy_name": "主线强势首板",
                "code": r.code,
                "name": r.name,
                "board": classify_board(r.code),
                "industry": ind,
                "close": r.price,
                "pct_chg": r.pct_chg,
                "score": score,
                "priority": priority,
                "tags": tags,
                "risk_tags": risks,
                "reason": reason,
                "metrics": {
                    "limit_days": 1,
                    "first_seal_time": r.first_seal_time,
                    "sealed_wan": round(sealed / 1e4, 1),
                    "seal_ratio": seal_ratio,
                    "open_times": r.open_times or 0,
                    "turnover": round(turn, 2),
                    "circ_mv": r.circ_mv,
                    "amount_yi": round(amount / 1e8, 2),
                    "lhb_net_wan": round(lhb.net_amount / 1e4, 1) if lhb and lhb.net_amount else None,
                },
            })
        cands.sort(key=lambda x: x["score"], reverse=True)
        picks.extend(cands[:max_picks])

    # ------------------------------------------------------------------
    # 子策略 2：连板换手接力 / 梯队核心 (st_relay_ladder)
    # ------------------------------------------------------------------
    if params.get("enable_relay_ladder", True):
        cands = []
        for r in zt_rows:
            days = r.limit_days or 1
            if days < 2:
                continue
            if not _board_allowed(r.code, r.name, global_filters):
                continue

            ind = (r.industry or (stock_map.get(r.code).industry if stock_map.get(r.code) else None) or "未分类")
            in_main = ind in main_themes
            sealed = r.sealed_amount or 0.0
            amount = r.amount or 0.0
            seal_ratio = round(sealed / amount, 3) if amount > 0 else 0.0
            turn = r.turnover or 0.0
            first_min = _time_to_minutes(r.first_seal_time)

            score = 52.0
            tags = [f"{days}连板"]
            risks = []

            if days == sentiment.max_height and days >= 3:
                score += 16.0
                tags.append("市场最高标")
            elif days == 2:
                tags.append("1进2换手")
            elif days == 3:
                tags.append("2进3确认")

            if in_main:
                rank = theme_rank_map.get(ind, 9)
                score += 18.0 if rank <= 2 else 12.0
                tags.append(f"主线#{rank}·{ind}")
            else:
                tags.append(ind)

            if min_turnover <= turn <= 24.0:
                score += 12.0
                tags.append("良性换手")
            elif 0 < turn < min_turnover:
                score -= 6.0
                risks.append("缩量一字加速/防开板核按钮")
            elif turn > max_turnover:
                score -= 9.0
                risks.append(f"高位爆量({turn:.1f}%)")

            if first_min is not None and first_min <= 10 * 60 + 15:
                score += 8.0
            if (r.open_times or 0) == 0:
                score += 6.0
            elif (r.open_times or 0) >= 3:
                score -= 9.0
                risks.append(f"分歧烂板({r.open_times}次)")

            if seal_ratio >= 0.20 or sealed >= 6e7:
                score += 6.0

            lhb = lhb_map.get(r.code)
            if lhb and (lhb.net_amount or 0) > 0:
                score += 6.0
                tags.append(f"龙虎榜净买{lhb.net_amount/1e4:.0f}万")
            elif lhb and (lhb.net_amount or 0) < -3e7:
                score -= 6.0
                risks.append("龙虎榜净卖出")

            if weak_market:
                if days >= 4:
                    score -= 6.0
                    risks.append(f"退潮高标风险")
                else:
                    risks.append(f"情绪{sentiment.emotion_stage}控仓")

            score = round(max(10.0, min(98.0, score)), 1)
            priority = "HIGH" if score >= 80 else ("MEDIUM" if score >= 65 else "WATCH")
            stat_txt = f"（{r.limit_stat}）" if r.limit_stat else ""
            reason_extra = f" | 涨停原因：{r.reason}" if r.reason else ""
            reason = (
                f"{days}连板{stat_txt}，所属{ind}，{r.first_seal_time or '--'}封板，"
                f"换手{turn:.1f}%，封单{sealed/1e4:.0f}万{reason_extra}"
            )
            cands.append({
                "trade_date": trade_date,
                "engine": "short_term",
                "strategy_code": "st_relay_ladder",
                "strategy_name": "连板换手接力",
                "code": r.code,
                "name": r.name,
                "board": classify_board(r.code),
                "industry": ind,
                "close": r.price,
                "pct_chg": r.pct_chg,
                "score": score,
                "priority": priority,
                "tags": tags,
                "risk_tags": risks,
                "reason": reason,
                "metrics": {
                    "limit_days": days,
                    "limit_stat": r.limit_stat,
                    "first_seal_time": r.first_seal_time,
                    "sealed_wan": round(sealed / 1e4, 1),
                    "seal_ratio": seal_ratio,
                    "open_times": r.open_times or 0,
                    "turnover": round(turn, 2),
                    "circ_mv": r.circ_mv,
                    "amount_yi": round(amount / 1e8, 2),
                    "lhb_net_wan": round(lhb.net_amount / 1e4, 1) if lhb and lhb.net_amount else None,
                },
            })
        cands.sort(key=lambda x: (x["metrics"]["limit_days"], x["score"]), reverse=True)
        picks.extend(cands[:max_picks])

    # ------------------------------------------------------------------
    # 子策略 3：断板承接反包 (st_rebound) —— 深度收紧防核按钮与爆量出货
    # ------------------------------------------------------------------
    if params.get("enable_rebound", True):
        cands = []
        for r in prev_zt_rows:
            if r.code in zt_map:
                continue  # 今日已连板，不重复进断板池
            if not _board_allowed(r.code, r.name, global_filters):
                continue
            pct = r.pct_chg
            if pct is None or pct < rebound_min_pct:
                continue  # 严格剔除破位大跌股

            prev_days = r.limit_days or 1
            ind = (r.industry or (stock_map.get(r.code).industry if stock_map.get(r.code) else None) or "未分类")
            in_main = ind in main_themes
            turn = r.turnover or 0.0

            # 核心收紧：必须至少具备「昨日>=2连板」或「主线题材且收红>=+1%」的辨识度
            if prev_days < 2 and not (in_main and pct >= 1.0):
                continue
            # 剔除高位爆量出货型断板（换手过高且涨幅偏弱）
            if turn > rebound_max_turn and pct < 3.0:
                continue
            # 剔除弱势炸板后回落翻绿的套牢盘标（次日极易低开核按钮）
            if r.code in zb_code_set and pct < 1.5:
                continue

            lhb = lhb_map.get(r.code)
            if lhb and (lhb.net_amount or 0) < -4e7:
                continue  # 龙虎榜主力大幅出逃直接一票否决

            score = 52.0
            tags = [f"昨{prev_days}板断板"]
            risks = ["次日需集合竞价弱转强确认"]

            if prev_days >= 3:
                score += 15.0
                tags.append("高辨识度")
            elif prev_days == 2:
                score += 10.0

            if in_main:
                score += 14.0
                tags.append(f"主线·{ind}")
            if pct >= 3.0:
                score += 12.0
                tags.append(f"强阳承接+{pct:.1f}%")
            elif pct >= 0.0:
                score += 8.0
                tags.append(f"红盘抗跌+{pct:.1f}%")
            else:
                score += 3.0
                tags.append("小幅分歧承接")

            if 6.0 <= turn <= 20.0:
                score += 8.0
                tags.append("筹码锁定好")
            elif turn > rebound_max_turn:
                score -= 5.0
                risks.append(f"高换手({turn:.1f}%)")

            kc = kline_ctx.get(r.code)
            if kc and kc.get("ma5") and r.price and r.price >= kc["ma5"]:
                score += 6.0
                tags.append("站稳5日线")

            if lhb and (lhb.net_amount or 0) > 1e7:
                score += 8.0
                tags.append(f"龙虎榜净买{lhb.net_amount/1e4:.0f}万")

            if r.code in zb_code_set:
                risks.append("盘中曾炸板留意抛压")

            score = round(max(10.0, min(95.0, score)), 1)
            priority = "HIGH" if score >= 78 else ("MEDIUM" if score >= 65 else "WATCH")
            reason = (
                f"昨日{prev_days}连板断板后收{pct:+.2f}%承接强韧（换手{turn:.1f}%未爆量派发），"
                f"所属{ind}，重点观察次日竞价弱转强反包"
            )
            cands.append({
                "trade_date": trade_date,
                "engine": "short_term",
                "strategy_code": "st_rebound",
                "strategy_name": "断板承接反包",
                "code": r.code,
                "name": r.name,
                "board": classify_board(r.code),
                "industry": ind,
                "close": r.price,
                "pct_chg": pct,
                "score": score,
                "priority": priority,
                "tags": tags,
                "risk_tags": risks,
                "reason": reason,
                "metrics": {
                    "prev_limit_days": prev_days,
                    "turnover": round(turn, 2),
                    "circ_mv": r.circ_mv,
                    "amount_yi": round((r.amount or 0) / 1e8, 2),
                    "was_zbgc": r.code in zb_code_set,
                },
            })
        cands.sort(key=lambda x: x["score"], reverse=True)
        picks.extend(cands[:max_picks])

    # ------------------------------------------------------------------
    # 子策略 4【新增】：低位首板平台突破 (st_first_limit_breakout)
    # ------------------------------------------------------------------
    if params.get("enable_first_limit_breakout", True):
        cands = []
        for r in zt_rows:
            if (r.limit_days or 1) != 1:
                continue
            if not _board_allowed(r.code, r.name, global_filters):
                continue
            kc = kline_ctx.get(r.code)
            if not kc or not kc.get("breakout_60"):
                continue
            pre20 = kc.get("pre20_ret")
            if pre20 is not None and pre20 > 22.0:
                continue  # 剔除已连续大涨的高位首板

            vol_ratio = kc.get("vol_ratio") or 1.0
            if vol_ratio < 1.3:
                continue

            ind = (r.industry or (stock_map.get(r.code).industry if stock_map.get(r.code) else None) or "未分类")
            sealed = r.sealed_amount or 0.0
            turn = r.turnover or 0.0

            score = 62.0
            tags = ["首板突破60日新高", f"放量{vol_ratio:.1f}倍"]
            risks: List[str] = []

            if pre20 is not None and pre20 <= 12.0:
                score += 12.0
                tags.append("低位平台起爆")
            if ind in main_themes:
                score += 10.0
                tags.append(f"主线·{ind}")
            if (r.open_times or 0) == 0:
                score += 8.0
                tags.append("零炸板")
            elif (r.open_times or 0) >= 2:
                score -= 6.0
                risks.append(f"炸板{r.open_times}次")
            if sealed >= 4e7:
                score += 6.0
            if kc.get("above_ma60"):
                score += 4.0
                tags.append("站上MA60")
            if turn > max_turnover:
                score -= 5.0
                risks.append(f"高换手({turn:.1f}%)")

            score = round(max(10.0, min(97.0, score)), 1)
            priority = "HIGH" if score >= 80 else ("MEDIUM" if score >= 68 else "WATCH")
            reason = (
                f"前20日仅涨{pre20 if pre20 is not None else 0:.1f}%未透支，今日放量({vol_ratio:.1f}倍)首板"
                f"直接突破近60日平台新高，游资与趋势资金共振点火"
            )
            cands.append({
                "trade_date": trade_date,
                "engine": "short_term",
                "strategy_code": "st_first_limit_breakout",
                "strategy_name": "低位首板平台突破",
                "code": r.code,
                "name": r.name,
                "board": classify_board(r.code),
                "industry": ind,
                "close": r.price,
                "pct_chg": r.pct_chg,
                "score": score,
                "priority": priority,
                "tags": tags,
                "risk_tags": risks,
                "reason": reason,
                "metrics": {
                    "vol_ratio": vol_ratio,
                    "pre20_ret": pre20,
                    "prev_high_60": kc.get("prev_high_60"),
                    "sealed_wan": round(sealed / 1e4, 1),
                    "turnover": round(turn, 2),
                    "circ_mv": r.circ_mv,
                },
            })
        cands.sort(key=lambda x: x["score"], reverse=True)
        picks.extend(cands[:max_picks])

    # ------------------------------------------------------------------
    # 子策略 5【新增】：龙虎榜主力净买共振 (st_lhb_resonance)
    # ------------------------------------------------------------------
    if params.get("enable_lhb_resonance", True):
        cands = []
        for lhb in lhb_rows:
            if not _board_allowed(lhb.code, lhb.name, global_filters):
                continue
            net = lhb.net_amount or 0.0
            if net < lhb_min_net_yuan:
                continue
            pct = lhb.pct_chg or 0.0
            if pct < 4.5:
                continue  # 仅抓主力向上抢筹，不碰大跌抄底榜

            st_meta = stock_map.get(lhb.code)
            zt_info = zt_map.get(lhb.code)
            ind = (zt_info.industry if zt_info and zt_info.industry else None) or (st_meta.industry if st_meta else None) or "未分类"
            net_wan = round(net / 1e4, 1)
            buy_wan = round((lhb.buy_amount or 0.0) / 1e4, 1)

            score = 58.0
            tags = [f"龙虎榜净买{net_wan:.0f}万"]
            risks: List[str] = []

            if net >= 1.5e8:
                score += 18.0
                tags.append("超亿级主力抢筹")
            elif net >= 8e7:
                score += 12.0
            elif net >= 5e7:
                score += 7.0

            if zt_info:
                score += 12.0
                tags.append(f"{zt_info.limit_days or 1}连板涨停")
            elif lhb.code in zb_code_set:
                risks.append("盘中炸板留意承接")

            if ind in main_themes:
                score += 10.0
                tags.append(f"主线·{ind}")
            if lhb.interpretation and ("实力游资" in lhb.interpretation or "机构" in lhb.interpretation or "成功率" in lhb.interpretation):
                score += 6.0
                tags.append("机构/实力游资")

            if (lhb.lhb_amount_ratio or 0) > 35:
                risks.append("筹码高度集中留意次日分歧")

            score = round(max(10.0, min(98.0, score)), 1)
            priority = "HIGH" if score >= 80 else ("MEDIUM" if score >= 68 else "WATCH")
            interp_txt = f"（{lhb.interpretation}）" if lhb.interpretation else ""
            reason = (
                f"龙虎榜买入{buy_wan:.0f}万、净买入+{net_wan:.0f}万{interp_txt}，"
                f"收涨{pct:+.2f}%，所属{ind}"
            )
            cands.append({
                "trade_date": trade_date,
                "engine": "short_term",
                "strategy_code": "st_lhb_resonance",
                "strategy_name": "龙虎榜主力净买",
                "code": lhb.code,
                "name": lhb.name,
                "board": classify_board(lhb.code),
                "industry": ind,
                "close": lhb.close,
                "pct_chg": pct,
                "score": score,
                "priority": priority,
                "tags": tags,
                "risk_tags": risks,
                "reason": reason,
                "metrics": {
                    "lhb_net_wan": net_wan,
                    "lhb_buy_wan": buy_wan,
                    "lhb_ratio": lhb.lhb_amount_ratio,
                    "limit_days": zt_info.limit_days if zt_info else 0,
                    "circ_mv": st_meta.circ_mv if st_meta else None,
                },
            })
        cands.sort(key=lambda x: x["score"], reverse=True)
        picks.extend(cands[:max_picks])

    # ------------------------------------------------------------------
    # 子策略 6【新增】：弱转强 / 高开换手反包 (st_weak_to_strong)
    # ------------------------------------------------------------------
    if params.get("enable_weak_to_strong", True):
        prev_trade_date = db.scalar(
            select(TradeCalendar.trade_date)
            .where(TradeCalendar.is_open == True, TradeCalendar.trade_date < trade_date)  # noqa: E712
            .order_by(desc(TradeCalendar.trade_date))
            .limit(1)
        )
        if prev_trade_date:
            prev_pools = db.scalars(
                select(LimitPoolDaily).where(LimitPoolDaily.trade_date == prev_trade_date)
            ).all()
            prev_zt_codes = {r.code for r in prev_pools if r.pool_type == "zt"}

            # 收集 T-1 日具有“弱势/分歧基因”的高辨识度候选：炸板、烂板/尾盘回封、断板分歧
            weak_seeds: Dict[str, Dict[str, Any]] = {}
            for r in prev_pools:
                if not _board_allowed(r.code, r.name, global_filters):
                    continue
                if r.pool_type == "zbgc":
                    weak_seeds[r.code] = {
                        "row": r,
                        "weak_type": "昨炸板",
                        "weak_detail": f"昨日盘中炸板收{r.pct_chg or 0:+.1f}%",
                    }
                elif r.pool_type == "zt":
                    last_min = _time_to_minutes(r.last_seal_time)
                    if (r.open_times or 0) >= 2 or (last_min is not None and last_min >= 14 * 60):
                        weak_seeds[r.code] = {
                            "row": r,
                            "weak_type": "昨烂板分歧",
                            "weak_detail": f"昨日{r.limit_days or 1}板炸板{r.open_times or 0}次/末封{r.last_seal_time or '--'}",
                        }
                elif r.pool_type == "prev_zt" and r.code not in prev_zt_codes:
                    # 前天涨停昨日断板分歧（未跌停）
                    if r.pct_chg is not None and r.pct_chg > -8.5 and r.code not in weak_seeds:
                        weak_seeds[r.code] = {
                            "row": r,
                            "weak_type": "昨断板分歧",
                            "weak_detail": f"昨日断板分歧收{r.pct_chg:+.1f}%",
                        }

            if weak_seeds:
                seed_codes = list(weak_seeds.keys())
                today_bars = {
                    b.code: b
                    for b in db.scalars(
                        select(DailyBar).where(
                            DailyBar.trade_date == trade_date,
                            DailyBar.code.in_(seed_codes),
                        )
                    ).all()
                }
                cands = []
                for code_k, seed in weak_seeds.items():
                    prev_r: LimitPoolDaily = seed["row"]
                    bar = today_bars.get(code_k)
                    zt_today = zt_map.get(code_k)

                    # 拿当日开盘/收盘/涨跌幅/换手
                    pre_close = (bar.pre_close if bar and bar.pre_close and bar.pre_close > 0 else prev_r.price)
                    open_pct: Optional[float] = None
                    if bar and bar.open and pre_close and pre_close > 0:
                        open_pct = round((bar.open / pre_close - 1.0) * 100.0, 2)

                    close_price = zt_today.price if zt_today and zt_today.price else (bar.close if bar else None)
                    close_pct = zt_today.pct_chg if zt_today and zt_today.pct_chg is not None else (bar.pct_chg if bar else None)
                    turn = (
                        zt_today.turnover
                        if zt_today and zt_today.turnover is not None
                        else (bar.turnover if bar and bar.turnover is not None else prev_r.turnover)
                    ) or 0.0

                    if close_pct is None:
                        continue

                    # 弱转强判定双路径：
                    # 路径1：竞价超预期高开(>=wts_min_open_pct) + 当日强势收涨(>=wts_min_close_pct)且未高开低走大阴
                    is_gap_strong = (
                        open_pct is not None
                        and open_pct >= wts_min_open_pct
                        and close_pct >= wts_min_close_pct
                        and (bar is None or bar.close >= bar.open * 0.992)
                    )
                    # 路径2：昨日炸板/断板分歧，今日直接反包涨停（平开高走/高开反包）
                    is_rebound_zt = (
                        zt_today is not None
                        and seed["weak_type"] in ("昨炸板", "昨断板分歧")
                        and (open_pct is None or open_pct >= -1.5)
                    )
                    if not (is_gap_strong or is_rebound_zt):
                        continue

                    st_meta = stock_map.get(code_k) or db.get(Stock, code_k)
                    ind = (
                        (zt_today.industry if zt_today and zt_today.industry else None)
                        or prev_r.industry
                        or (st_meta.industry if st_meta else None)
                        or "未分类"
                    )

                    score = 58.0
                    tags = [seed["weak_type"]]
                    risks: List[str] = []

                    if is_rebound_zt:
                        score += 18.0
                        tags.append("反包涨停")
                    if open_pct is not None:
                        if 2.0 <= open_pct <= 6.5:
                            score += 14.0
                            tags.append(f"竞价高开+{open_pct:.1f}%")
                        elif open_pct >= wts_min_open_pct:
                            score += 9.0
                            tags.append(f"竞价高开+{open_pct:.1f}%")
                        elif open_pct > 7.5:
                            score += 6.0
                            tags.append(f"大幅高开+{open_pct:.1f}%")
                            risks.append("竞价高开过高防兑现")
                        elif open_pct < 0:
                            tags.append(f"水下反包({open_pct:+.1f}%)")

                    if ind in main_themes:
                        score += 12.0
                        tags.append(f"主线·{ind}")
                    if 6.0 <= turn <= 26.0:
                        score += 8.0
                        tags.append("换手充分")
                    elif 0 < turn < 2.5:
                        risks.append("缩量一字难买")
                    elif turn > max_turnover:
                        score -= 6.0
                        risks.append(f"高换手({turn:.1f}%)")

                    lhb = lhb_map.get(code_k)
                    if lhb and (lhb.net_amount or 0) > 0:
                        score += 7.0
                        tags.append(f"龙虎榜净买{lhb.net_amount/1e4:.0f}万")

                    score = round(max(10.0, min(98.0, score)), 1)
                    priority = "HIGH" if score >= 80 else ("MEDIUM" if score >= 68 else "WATCH")
                    open_txt = f"今日竞价高开{open_pct:+.1f}%" if open_pct is not None else "今日开盘转强"
                    reason = (
                        f"{seed['weak_detail']}，{open_txt}后换手({turn:.1f}%)强势转强收{close_pct:+.2f}%"
                        f"{'并成功反包涨停' if is_rebound_zt else ''}，所属{ind}"
                    )
                    cands.append({
                        "trade_date": trade_date,
                        "engine": "short_term",
                        "strategy_code": "st_weak_to_strong",
                        "strategy_name": "弱转强高开反包",
                        "code": code_k,
                        "name": prev_r.name,
                        "board": classify_board(code_k),
                        "industry": ind,
                        "close": close_price,
                        "pct_chg": round(close_pct, 2),
                        "score": score,
                        "priority": priority,
                        "tags": tags,
                        "risk_tags": risks,
                        "reason": reason,
                        "metrics": {
                            "weak_type": seed["weak_type"],
                            "open_pct": open_pct,
                            "turnover": round(turn, 2),
                            "is_rebound_zt": is_rebound_zt,
                            "circ_mv": zt_today.circ_mv if zt_today else prev_r.circ_mv,
                        },
                    })
                cands.sort(key=lambda x: x["score"], reverse=True)
                picks.extend(cands[:max_picks])

    # ------------------------------------------------------------------
    # 子策略 7【新增】：中军趋势大成交 (st_core_army) —— 成交额>=20亿 + 主线领涨
    # ------------------------------------------------------------------
    if params.get("enable_core_army", True):
        # 强行业集合（当日涨幅前30%）
        ind_rows = db.scalars(
            select(ConceptDaily).where(
                ConceptDaily.trade_date == trade_date,
                ConceptDaily.concept_type == "industry",
            )
        ).all()
        valid_ind = sorted([x for x in ind_rows if x.pct_chg is not None], key=lambda x: x.pct_chg or -99, reverse=True)
        strong_industries = {x.concept_name for x in valid_ind[:max(6, int(len(valid_ind) * 0.30))]}

        big_bars = db.scalars(
            select(DailyBar)
            .where(
                DailyBar.trade_date == trade_date,
                DailyBar.amount >= core_army_min_yuan,
                DailyBar.pct_chg >= core_army_min_pct,
            )
            .order_by(desc(DailyBar.amount))
            .limit(80)
        ).all()

        if big_bars:
            big_codes = [b.code for b in big_bars]
            big_stocks = {
                s.code: s for s in db.scalars(select(Stock).where(Stock.code.in_(big_codes))).all()
            }
            big_kctx = _load_kline_context(db, big_codes, trade_date)
            cands = []
            for b in big_bars:
                st_meta = big_stocks.get(b.code)
                name = st_meta.name if st_meta else b.code
                if not _board_allowed(b.code, name, global_filters):
                    continue
                if b.close is None or b.open is None or b.close < b.open:
                    continue
                hl = max((b.high or b.close) - (b.low or b.close), 0.01)
                close_pos = (b.close - (b.low or b.close)) / hl
                if close_pos < 0.55:
                    continue  # 剔除长上影冲高回落大票

                zt_info = zt_map.get(b.code)
                ind = (zt_info.industry if zt_info and zt_info.industry else None) or (st_meta.industry if st_meta else None) or "未分类"
                in_main = ind in main_themes
                in_strong_ind = ind in strong_industries
                amt_yi = round((b.amount or 0.0) / 1e8, 2)
                pct = round(b.pct_chg or 0.0, 2)

                # 若不在主线/强行业中，要求自身为超大成交焦点领涨（>=1.5倍门槛且涨>=5.5%）
                if not (in_main or in_strong_ind):
                    if amt_yi < (core_army_min_yuan / 1e8) * 1.5 or pct < max(5.5, core_army_min_pct + 1.5):
                        continue

                score = 58.0
                tags = [f"成交{amt_yi:.1f}亿"]
                risks: List[str] = []

                if amt_yi >= 80.0:
                    score += 14.0
                    tags.append("超80亿核心中军")
                elif amt_yi >= 40.0:
                    score += 9.0
                    tags.append("大容量核心")

                if in_main:
                    rank = theme_rank_map.get(ind, 9)
                    score += 16.0 if rank <= 3 else 12.0
                    tags.append(f"主线#{rank}·{ind}")
                elif in_strong_ind:
                    score += 10.0
                    tags.append(f"强行业·{ind}")
                else:
                    tags.append("市场焦点领涨")

                if zt_info:
                    score += 10.0
                    tags.append("大票涨停领涨")
                elif pct >= 7.0:
                    score += 7.0
                    tags.append("大阳领涨")

                kc = big_kctx.get(b.code)
                if kc:
                    if kc.get("ma20") and b.close > kc["ma20"]:
                        score += 6.0
                        tags.append("趋势多头")
                    if kc.get("breakout_60"):
                        score += 8.0
                        tags.append("中军破60日新高")
                    if kc.get("vol_ratio") and kc["vol_ratio"] >= 1.5:
                        score += 5.0
                        tags.append(f"放量{kc['vol_ratio']:.1f}倍")
                    if kc.get("pre20_ret") and kc["pre20_ret"] >= 40.0:
                        risks.append(f"前期已涨{kc['pre20_ret']:.0f}%防分歧")

                lhb = lhb_map.get(b.code)
                if lhb and (lhb.net_amount or 0) > 2e7:
                    score += 8.0
                    tags.append(f"龙虎榜净买{lhb.net_amount/1e4:.0f}万")

                score = round(max(10.0, min(98.0, score)), 1)
                priority = "HIGH" if score >= 80 else ("MEDIUM" if score >= 68 else "WATCH")
                reason = (
                    f"全天成交{amt_yi:.1f}亿大资金容量中军，收涨{pct:+.2f}%（收盘强承接），"
                    f"所属{ind}{'领涨主线板块' if in_main else '资金聚焦领涨'}"
                )
                cands.append({
                    "trade_date": trade_date,
                    "engine": "short_term",
                    "strategy_code": "st_core_army",
                    "strategy_name": "中军趋势大成交",
                    "code": b.code,
                    "name": name,
                    "board": classify_board(b.code),
                    "industry": ind,
                    "close": round(b.close, 2),
                    "pct_chg": pct,
                    "score": score,
                    "priority": priority,
                    "tags": tags,
                    "risk_tags": risks,
                    "reason": reason,
                    "metrics": {
                        "amount_yi": amt_yi,
                        "turnover": round(b.turnover, 2) if b.turnover is not None else None,
                        "vol_ratio": kc.get("vol_ratio") if kc else None,
                        "circ_mv": st_meta.circ_mv if st_meta else None,
                        "lhb_net_wan": round(lhb.net_amount / 1e4, 1) if lhb and lhb.net_amount else None,
                    },
                })
            cands.sort(key=lambda x: (x["score"], x["metrics"]["amount_yi"]), reverse=True)
            picks.extend(cands[:max_picks])

    # ------------------------------------------------------------------
    # 子策略 8【新增】：三端人气新晋共振 (st_social_consensus)
    # ------------------------------------------------------------------
    if params.get("enable_social_consensus", True):
        social_rows = db.scalars(
            select(SocialHotDaily)
            .where(SocialHotDaily.trade_date == trade_date)
            .order_by(desc(SocialHotDaily.hot_score))
        ).all()
        if social_rows:
            min_platforms = int(params.get("social_min_platforms", 2))
            min_hot_score = float(params.get("social_min_hot_score", 52.0))
            max_ret5 = float(params.get("social_max_ret5_pct", 38.0))
            # 当日表内实际覆盖的最高平台数（兼容历史回补单端同花顺热榜场景）
            max_day_platforms = max((r.consensus_count or 1) for r in social_rows)
            eff_min_platforms = min(min_platforms, max_day_platforms)

            s_codes = [r.code for r in social_rows]
            s_stocks = {
                s.code: s for s in db.scalars(select(Stock).where(Stock.code.in_(s_codes))).all()
            }
            s_bars = {
                b.code: b
                for b in db.scalars(
                    select(DailyBar).where(
                        DailyBar.trade_date == trade_date,
                        DailyBar.code.in_(s_codes),
                    )
                ).all()
            }
            s_kctx = _load_kline_context(db, s_codes, trade_date)

            cands = []
            for h in social_rows:
                st_meta = s_stocks.get(h.code)
                name = (st_meta.name if st_meta and st_meta.name else h.name) or h.code
                if not _board_allowed(h.code, name, global_filters):
                    continue

                best_rank = min(
                    [r for r in (h.ths_rank, h.em_rank, h.xq_rank, h.ths_skyrocket_rank, h.em_up_rank) if r],
                    default=999,
                )
                # 准入门槛：满足最低跨端共振数，或单端 Top10 + 飙升榜发酵
                pass_consensus = (h.consensus_count >= eff_min_platforms) or (
                    bool(h.is_new_surge) and best_rank <= 10
                )
                if not pass_consensus or (h.hot_score or 0.0) < min_hot_score:
                    continue

                bar = s_bars.get(h.code)
                zt_info = zt_map.get(h.code)
                close_px = zt_info.price if zt_info and zt_info.price else (bar.close if bar else None)
                pct = zt_info.pct_chg if zt_info and zt_info.pct_chg is not None else (bar.pct_chg if bar else None)
                if pct is None:
                    continue

                # 排雷 1：剔除“跌停/大跌骂上热搜”的弱势热度，要求强势收涨>=3%或涨停
                if zt_info is None and pct < 3.0:
                    continue

                # 排雷 2：非涨停标的剔除长上影派发墓碑线与高开低走大阴线
                if zt_info is None and bar is not None and bar.open and bar.close:
                    hl = max((bar.high or bar.close) - (bar.low or bar.close), 0.01)
                    close_pos = (bar.close - (bar.low or bar.close)) / hl
                    if close_pos < 0.45 or bar.close < bar.open * 0.99:
                        continue

                # 排雷 3：龙虎榜主力大额净卖出（>4000万）视为“散户接盘主力出货”反指，一票否决
                lhb = lhb_map.get(h.code)
                if lhb and (lhb.net_amount or 0.0) < -4e7:
                    continue

                turn = (
                    zt_info.turnover
                    if zt_info and zt_info.turnover is not None
                    else (bar.turnover if bar and bar.turnover is not None else None)
                )
                if turn is not None and zt_info is None and (turn < 3.0 or turn > 35.0):
                    continue

                kc = s_kctx.get(h.code) or {}
                ret_5 = kc.get("ret_5")
                if ret_5 is not None and ret_5 > max_ret5:
                    continue  # 剔除短期连续暴涨透支后的情绪接最后一棒

                ind = (
                    (zt_info.industry if zt_info and zt_info.industry else None)
                    or (st_meta.industry if st_meta else None)
                    or "未分类"
                )
                in_main = ind in main_themes

                score = 46.0 + min(24.0, (h.hot_score or 50.0) * 0.24)
                tags: List[str] = []
                risks: List[str] = []

                if h.consensus_count >= 3:
                    score += 14.0
                    tags.append("🔥三端全共振")
                elif h.consensus_count == 2:
                    score += 8.0
                    tags.append("双端人气共振")

                if h.is_new_surge:
                    score += 9.0
                    tags.append("新晋飙升发酵")

                # 展示各平台具体排名徽章
                if h.ths_rank:
                    tags.append(f"同花顺#{h.ths_rank}")
                elif h.ths_skyrocket_rank:
                    tags.append(f"同花顺飙升#{h.ths_skyrocket_rank}")
                if h.em_rank:
                    chg_t = f"↑{h.em_rank_chg}" if (h.em_rank_chg and h.em_rank_chg > 0) else ""
                    tags.append(f"东财#{h.em_rank}{chg_t}")
                elif h.em_up_rank:
                    chg_t = f"↑{h.em_rank_chg}" if (h.em_rank_chg and h.em_rank_chg > 0) else ""
                    tags.append(f"东财飙升#{h.em_up_rank}{chg_t}")
                if h.xq_rank:
                    tags.append(f"雪球新#{h.xq_rank}")

                if zt_info:
                    score += 8.0
                    tags.append(f"{zt_info.limit_days or 1}板涨停")
                elif pct >= 6.0:
                    score += 5.0

                if in_main:
                    rank_t = theme_rank_map.get(ind, 9)
                    score += 9.0
                    tags.append(f"主线#{rank_t}·{ind}")
                if lhb and (lhb.net_amount or 0.0) > 1.5e7:
                    score += 7.0
                    tags.append(f"龙虎榜净买{lhb.net_amount / 1e4:.0f}万")
                elif lhb and (lhb.net_amount or 0.0) < -1.5e7:
                    score -= 6.0
                    risks.append("散户热+龙虎榜小幅净卖")

                if (h.consecutive_top_days or 1) >= 3 and (ret_5 is None or ret_5 >= 20.0):
                    score -= 7.0
                    risks.append(f"连续霸榜过热({h.consecutive_top_days}日)")
                if turn is not None and turn > 28.0 and zt_info is None:
                    score -= 5.0
                    risks.append(f"高换手分歧({turn:.1f}%)")
                if h.code in zb_code_set:
                    score -= 5.0
                    risks.append("盘中曾炸板留意承接")
                if weak_market:
                    risks.append(f"情绪{sentiment.emotion_stage}控仓")

                score = round(max(10.0, min(98.0, score)), 1)
                priority = "HIGH" if score >= 80 else ("MEDIUM" if score >= 68 else "WATCH")
                plat_parts = []
                if h.ths_rank:
                    plat_parts.append(f"同花顺#{h.ths_rank}")
                if h.ths_skyrocket_rank:
                    plat_parts.append(f"同花顺飙升#{h.ths_skyrocket_rank}")
                if h.em_rank:
                    plat_parts.append(f"东财#{h.em_rank}" + (f"(↑{h.em_rank_chg})" if (h.em_rank_chg and h.em_rank_chg > 0) else ""))
                elif h.em_up_rank:
                    plat_parts.append(f"东财飙升#{h.em_up_rank}" + (f"(↑{h.em_rank_chg})" if (h.em_rank_chg and h.em_rank_chg > 0) else ""))
                if h.xq_rank:
                    plat_parts.append(f"雪球本周新增#{h.xq_rank}")

                reason = (
                    f"{'·'.join(plat_parts)}（综合人气{h.hot_score:.1f}分，"
                    f"{'新晋飙升扩散' if h.is_new_surge else f'{h.consensus_count}端共振'}），"
                    f"今日收{pct:+.2f}%量价强承接，所属{ind}"
                )
                cands.append({
                    "trade_date": trade_date,
                    "engine": "short_term",
                    "strategy_code": "st_social_consensus",
                    "strategy_name": "三端人气新晋共振",
                    "code": h.code,
                    "name": name,
                    "board": classify_board(h.code),
                    "industry": ind,
                    "close": round(close_px, 2) if close_px is not None else None,
                    "pct_chg": round(pct, 2),
                    "score": score,
                    "priority": priority,
                    "tags": tags,
                    "risk_tags": risks,
                    "reason": reason,
                    "metrics": {
                        "hot_score": h.hot_score,
                        "consensus_count": h.consensus_count,
                        "is_new_surge": bool(h.is_new_surge),
                        "consecutive_top_days": h.consecutive_top_days,
                        "ths_rank": h.ths_rank,
                        "ths_skyrocket_rank": h.ths_skyrocket_rank,
                        "em_rank": h.em_rank,
                        "em_up_rank": h.em_up_rank,
                        "em_rank_chg": h.em_rank_chg,
                        "xq_rank": h.xq_rank,
                        "turnover": round(turn, 2) if turn is not None else None,
                        "ret_5": ret_5,
                        "circ_mv": st_meta.circ_mv if st_meta else None,
                        "lhb_net_wan": round(lhb.net_amount / 1e4, 1) if lhb and lhb.net_amount else None,
                    },
                })
            cands.sort(key=lambda x: (x["score"], x["metrics"]["hot_score"]), reverse=True)
            picks.extend(cands[:max_picks])

    return picks


def build_auction_radar(
    db: Session,
    base_date: str,
    global_filters: Dict[str, Any],
    params: Dict[str, Any],
    live_spot_map: Optional[Dict[str, Dict[str, Any]]] = None,
) -> Dict[str, Any]:
    """
    9:25 集合竞价弱转强雷达：
      - 以 base_date (T-1) 盘后炸板/烂板/断板高辨识度股票作为种子池；
      - 若传入 live_spot_map（盘前9:25实时快照），直接按实盘竞价高开幅度判断是否确认弱转强；
      - 否则若数据库已有下一交易日(T)日线，展示回测验证结果；若尚未开盘，输出明日9:25竞价观察锚点。
    """
    min_open = float(params.get("wts_min_open_pct", 1.0))
    sentiment = db.get(MarketSentimentDaily, base_date)
    top_themes = json.loads(sentiment.top_themes_json or "[]") if sentiment else []
    main_themes = {t["name"] for t in top_themes[:int(params.get("top_theme_count", 5))]}

    pool_rows = db.scalars(
        select(LimitPoolDaily).where(LimitPoolDaily.trade_date == base_date)
    ).all()
    zt_codes = {r.code for r in pool_rows if r.pool_type == "zt"}

    seeds: Dict[str, Dict[str, Any]] = {}
    for r in pool_rows:
        if not _board_allowed(r.code, r.name, global_filters):
            continue
        if r.pool_type == "zbgc":
            seeds[r.code] = {"row": r, "weak_type": "炸板修复", "priority_base": 82}
        elif r.pool_type == "zt":
            last_min = _time_to_minutes(r.last_seal_time)
            if (r.open_times or 0) >= 2 or (last_min is not None and last_min >= 14 * 60):
                seeds[r.code] = {"row": r, "weak_type": "烂板/尾盘板转强", "priority_base": 80}
        elif r.pool_type == "prev_zt" and r.code not in zt_codes:
            if (r.limit_days or 1) >= 2 and (r.pct_chg or -99) >= -4.0 and r.code not in seeds:
                seeds[r.code] = {"row": r, "weak_type": f"昨{r.limit_days}板断板反包", "priority_base": 78}

    # 查看数据库中是否已有 base_date 的下一个交易日实际行情
    next_date = db.scalar(
        select(TradeCalendar.trade_date)
        .where(TradeCalendar.is_open == True, TradeCalendar.trade_date > base_date)  # noqa: E712
        .order_by(TradeCalendar.trade_date)
        .limit(1)
    )
    next_bars: Dict[str, DailyBar] = {}
    if next_date and seeds:
        next_bars = {
            b.code: b
            for b in db.scalars(
                select(DailyBar).where(
                    DailyBar.trade_date == next_date,
                    DailyBar.code.in_(list(seeds.keys())),
                )
            ).all()
        }

    items: List[Dict[str, Any]] = []
    mode = "live" if live_spot_map else ("backtest" if next_bars else "plan")

    for code_k, s in seeds.items():
        r: LimitPoolDaily = s["row"]
        ind = r.industry or "未分类"
        in_main = ind in main_themes
        prev_close = r.price

        open_pct: Optional[float] = None
        curr_pct: Optional[float] = None
        live_open: Optional[float] = None
        status = "待9:25竞价确认"

        auction_amount_wan: Optional[float] = None
        auction_vol_ratio: Optional[float] = None
        auction_yest_ratio: Optional[float] = None
        if live_spot_map and code_k in live_spot_map:
            sp = live_spot_map[code_k]
            pc = sp.get("pre_close") or prev_close
            op = sp.get("open")
            if sp.get("auction_pct") is not None:
                live_open = op
                open_pct = round(float(sp["auction_pct"]), 2)
                curr_pct = sp.get("pct_chg")
            elif op and pc and pc > 0:
                live_open = op
                open_pct = round((op / pc - 1.0) * 100.0, 2)
                curr_pct = sp.get("pct_chg")
            auction_amount_wan = sp.get("auction_amount_wan")
            auction_vol_ratio = sp.get("auction_volume_ratio")
            auction_yest_ratio = sp.get("auction_yesterday_ratio_pct")
        elif code_k in next_bars:
            nb = next_bars[code_k]
            pc = nb.pre_close or prev_close
            if nb.open and pc and pc > 0:
                live_open = nb.open
                open_pct = round((nb.open / pc - 1.0) * 100.0, 2)
                curr_pct = nb.pct_chg

        if open_pct is not None:
            if min_open <= open_pct <= 7.0:
                status = "⚡确认弱转强"
            elif open_pct > 7.0:
                status = "大幅高开防兑现"
            elif open_pct >= -1.0:
                status = "平开观察承接"
            else:
                status = "低开不及预期(放弃)"

        watch_score = s["priority_base"] + (10 if in_main else 0) + (6 if (open_pct is not None and min_open <= open_pct <= 7.0) else 0)
        items.append({
            "code": code_k,
            "name": r.name,
            "industry": ind,
            "in_main_theme": in_main,
            "weak_type": s["weak_type"],
            "prev_close": prev_close,
            "prev_pct_chg": r.pct_chg,
            "prev_turnover": r.turnover,
            "open_price": live_open,
            "open_pct": open_pct,
            "curr_pct": curr_pct,
            "auction_amount_wan": auction_amount_wan,
            "auction_volume_ratio": auction_vol_ratio,
            "auction_yesterday_ratio_pct": auction_yest_ratio,
            "status": status,
            "watch_rule": f"9:25 竞价高开 {min_open:+.1f}% ~ +6.5% 且不缩量核按钮即确认弱转强",
            "score": watch_score,
        })

    items.sort(
        key=lambda x: (
            1 if x["status"] == "⚡确认弱转强" else 0,
            1 if x["in_main_theme"] else 0,
            x["open_pct"] if x["open_pct"] is not None else -99.0,
            x["score"],
        ),
        reverse=True,
    )
    return {
        "base_date": base_date,
        "next_date": next_date,
        "mode": mode,
        "total": len(items),
        "confirmed_count": sum(1 for i in items if i["status"] == "⚡确认弱转强"),
        "items": items[:35],
    }


def build_social_hot_radar(
    db: Session,
    trade_date: str,
    global_filters: Dict[str, Any],
    params: Dict[str, Any],
    live_bundle: Optional[Dict[str, Any]] = None,
    live_spot_map: Optional[Dict[str, Dict[str, Any]]] = None,
) -> Dict[str, Any]:
    """
    三端实时热榜扫描雷达（同花顺热榜+飙升 × 东财人气+飙升 × 雪球本周新增可选）：
      - 适合盘中 / 尾盘 14:45 一键实时扫描，结合同花顺毫秒实时行情、主线题材、龙虎榜净买与连续霸榜天数，
        即时区分「多端共振强攻」「新晋飙升发酵」「趋势人气」「过热防分歧」「散户热+主力出货」「跌势热搜(避坑)」。
    """
    sentiment = db.get(MarketSentimentDaily, trade_date)
    top_themes = json.loads(sentiment.top_themes_json or "[]") if sentiment else []
    main_themes = {t["name"] for t in top_themes[:int(params.get("top_theme_count", 5))]}

    # 历史连续上榜记录（用于过热预警与跨日空降新晋判定）
    prev_dates = db.scalars(
        select(SocialHotDaily.trade_date)
        .where(SocialHotDaily.trade_date < trade_date)
        .distinct()
        .order_by(desc(SocialHotDaily.trade_date))
        .limit(5)
    ).all()
    prev_top15_by_date: Dict[str, set] = {d_p: set() for d_p in prev_dates}
    prev1_top50: set = set()
    if prev_dates:
        prev_rows = db.scalars(
            select(SocialHotDaily).where(SocialHotDaily.trade_date.in_(prev_dates))
        ).all()
        latest_prev = prev_dates[0]
        for pr in prev_rows:
            best_pr = min([r for r in (pr.ths_rank, pr.em_rank, pr.xq_rank) if r], default=999)
            if best_pr <= 15:
                prev_top15_by_date[pr.trade_date].add(pr.code)
            if pr.trade_date == latest_prev and best_pr <= 50:
                prev1_top50.add(pr.code)

    raw_items: List[Dict[str, Any]] = []
    mode = "live" if live_bundle else "snapshot"
    period = (live_bundle or {}).get("period", "day")
    fetched_at = (live_bundle or {}).get("fetched_at")
    platforms = (live_bundle or {}).get("platforms")

    if live_bundle:
        raw_items = list(live_bundle.get("items") or [])
    else:
        db_rows = db.scalars(
            select(SocialHotDaily)
            .where(SocialHotDaily.trade_date == trade_date)
            .order_by(desc(SocialHotDaily.consensus_count), desc(SocialHotDaily.hot_score))
            .limit(120)
        ).all()
        for r in db_rows:
            raw_items.append({
                "code": r.code,
                "name": r.name,
                "ths_rank": r.ths_rank,
                "ths_skyrocket_rank": r.ths_skyrocket_rank,
                "ths_rank_chg": r.ths_rank_chg,
                "ths_heat": r.ths_heat,
                "em_rank": r.em_rank,
                "em_up_rank": r.em_up_rank,
                "em_rank_chg": r.em_rank_chg,
                "xq_follow_rank": r.xq_follow_rank,
                "xq_tweet_rank": r.xq_tweet_rank,
                "xq_deal_rank": r.xq_deal_rank,
                "xq_rank": r.xq_rank,
                "consensus_count": r.consensus_count,
                "hot_score": r.hot_score,
                "is_new_surge": bool(r.is_new_surge),
                "consecutive_top_days": r.consecutive_top_days or 1,
                "tags": json.loads(r.tags_json or "[]"),
            })
        if db_rows:
            fetched_at = db_rows[0].updated_at.isoformat(timespec="seconds") if db_rows[0].updated_at else trade_date

    if not raw_items:
        return {
            "trade_date": trade_date,
            "mode": mode,
            "period": period,
            "fetched_at": fetched_at,
            "platforms": platforms or {},
            "total": 0,
            "consensus_count_2plus": 0,
            "surge_count": 0,
            "warning_count": 0,
            "items": [],
        }

    codes = [it["code"] for it in raw_items[:120]]
    stock_map = {s.code: s for s in db.scalars(select(Stock).where(Stock.code.in_(codes))).all()}
    bar_map = {
        b.code: b
        for b in db.scalars(
            select(DailyBar).where(DailyBar.trade_date == trade_date, DailyBar.code.in_(codes))
        ).all()
    }
    lhb_map = {
        r.code: r
        for r in db.scalars(
            select(LhbDaily).where(LhbDaily.trade_date == trade_date, LhbDaily.code.in_(codes))
        ).all()
    }
    zt_set = set(
        db.scalars(
            select(LimitPoolDaily.code).where(
                LimitPoolDaily.trade_date == trade_date,
                LimitPoolDaily.pool_type == "zt",
                LimitPoolDaily.code.in_(codes),
            )
        ).all()
    )
    kctx = _load_kline_context(db, codes, trade_date)

    out_items: List[Dict[str, Any]] = []
    for it in raw_items[:120]:
        c = it["code"]
        st_meta = stock_map.get(c)
        sp = (live_spot_map or {}).get(c)
        bar = bar_map.get(c)
        lhb = lhb_map.get(c)
        kc = kctx.get(c) or {}

        name = (sp.get("name") if sp and sp.get("name") else None) or (st_meta.name if st_meta and st_meta.name else None) or it.get("name") or c
        if global_filters.get("exclude_st", True) and ("ST" in name.upper() or "退" in name):
            continue

        ind = (st_meta.industry if st_meta and st_meta.industry else None) or "未分类"
        in_main = ind in main_themes
        price = sp.get("close") if sp and sp.get("close") is not None else (bar.close if bar else None)
        pct = sp.get("pct_chg") if sp and sp.get("pct_chg") is not None else (bar.pct_chg if bar else None)
        turnover = sp.get("turnover") if sp and sp.get("turnover") is not None else (bar.turnover if bar else None)
        amount_yi = (
            sp.get("amount_yi")
            if sp and sp.get("amount_yi") is not None
            else (round(bar.amount / 1e8, 2) if bar and bar.amount else None)
        )
        lhb_net_wan = round(lhb.net_amount / 1e4, 1) if lhb and lhb.net_amount is not None else None
        ret_5 = kc.get("ret_5")

        best_today = min([r for r in (it.get("ths_rank"), it.get("em_rank"), it.get("xq_rank")) if r], default=999)
        consec = it.get("consecutive_top_days")
        if consec is None:
            consec = 1 if best_today <= 15 else 0
            if consec:
                for d_p in prev_dates:
                    if c in prev_top15_by_date.get(d_p, set()):
                        consec += 1
                    else:
                        break
            consec = max(1, consec)

        is_surge = bool(it.get("is_new_surge"))
        if prev_dates and best_today <= 30 and c not in prev1_top50:
            is_surge = True

        # 智能量价 × 舆情状态判读（核心防反指）
        consensus = int(it.get("consensus_count") or 1)
        is_warning = False
        if lhb_net_wan is not None and lhb_net_wan <= -4000:
            status = "🚨散户热+主力出货"
            verdict_note = f"高人气但龙虎榜净卖出 {lhb_net_wan:.0f} 万，谨防情绪接盘"
            is_warning = True
        elif pct is not None and pct <= -2.5:
            status = "❄️跌势热搜(避坑)"
            verdict_note = f"大跌 {pct:+.2f}% 引发讨论热度，警惕套牢盘与惯性下杀"
            is_warning = True
        elif consec >= 3 and (ret_5 is not None and ret_5 >= 25.0):
            status = "⚠️连续霸榜过热"
            verdict_note = f"连续 {consec} 日霸榜前15且5日涨 {ret_5:+.1f}%，一致过热防分歧"
            is_warning = True
        elif consensus >= 3 and (pct is not None and pct >= 3.0):
            status = "🔥三端共振强攻"
            verdict_note = "雪球×同花顺×东财全共振且放量走强，市场核心焦点"
        elif consensus >= 2 and (pct is not None and pct >= 3.0):
            status = "⚡双端新晋强攻" if is_surge else "⚡双端人气强攻"
            verdict_note = "跨平台共识叠加强势上攻，短线/波段合力显著"
        elif is_surge and (pct is not None and pct >= 1.5):
            status = "🚀新晋飙升发酵"
            verdict_note = "热度排名快速跃升，处于市场注意力扩散初期"
        elif pct is not None and pct >= 0.0:
            status = "📈趋势人气观察"
            verdict_note = "红盘温和发酵，可结合 K 线位置与均线承接择机跟踪"
        else:
            status = "👀分歧观察"
            verdict_note = "热度居前但走势偏弱分歧，等待放量转强确认"

        out_items.append({
            "code": c,
            "name": name,
            "board": classify_board(c),
            "industry": ind,
            "in_main_theme": in_main,
            "price": round(float(price), 2) if price is not None else None,
            "pct_chg": round(float(pct), 2) if pct is not None else None,
            "turnover": round(float(turnover), 2) if turnover is not None else None,
            "amount_yi": amount_yi,
            "ths_rank": it.get("ths_rank"),
            "ths_skyrocket_rank": it.get("ths_skyrocket_rank"),
            "ths_rank_chg": it.get("ths_rank_chg"),
            "em_rank": it.get("em_rank"),
            "em_up_rank": it.get("em_up_rank"),
            "em_rank_chg": it.get("em_rank_chg"),
            "xq_rank": it.get("xq_rank"),
            "xq_follow_rank": it.get("xq_follow_rank"),
            "xq_tweet_rank": it.get("xq_tweet_rank"),
            "xq_deal_rank": it.get("xq_deal_rank"),
            "consensus_count": consensus,
            "hot_score": round(float(it.get("hot_score") or 0.0), 1),
            "is_new_surge": is_surge,
            "consecutive_top_days": consec,
            "is_zt": c in zt_set or (pct is not None and pct >= 9.8),
            "lhb_net_wan": lhb_net_wan,
            "ret_5": ret_5,
            "status": status,
            "verdict_note": verdict_note,
            "is_warning": is_warning,
            "tags": it.get("tags") or [],
        })

    out_items.sort(
        key=lambda x: (
            x["consensus_count"],
            1 if (not x["is_warning"] and (x["pct_chg"] or -99) >= 2.0) else 0,
            x["hot_score"],
        ),
        reverse=True,
    )

    return {
        "trade_date": trade_date,
        "mode": mode,
        "period": period,
        "fetched_at": fetched_at,
        "platforms": platforms or {},
        "total": len(out_items),
        "consensus_count_2plus": sum(1 for x in out_items if x["consensus_count"] >= 2),
        "surge_count": sum(1 for x in out_items if x["is_new_surge"]),
        "warning_count": sum(1 for x in out_items if x["is_warning"]),
        "items": out_items[:80],
    }
