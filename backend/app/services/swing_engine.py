from typing import Any, Dict, List, Set
import numpy as np
import pandas as pd
from sqlalchemy import desc, select
from sqlalchemy.orm import Session

from app.models import ConceptDaily, DailyBar, LhbDaily, SocialHotDaily, Stock, TradeCalendar
from app.providers.base import classify_board


def _get_lookback_start_date(db: Session, trade_date: str, n_bars: int = 160) -> str:
    dates = db.scalars(
        select(TradeCalendar.trade_date)
        .where(TradeCalendar.is_open == True, TradeCalendar.trade_date <= trade_date)  # noqa: E712
        .order_by(desc(TradeCalendar.trade_date))
        .limit(n_bars)
    ).all()
    if dates:
        return dates[-1]
    ts = pd.Timestamp(trade_date) - pd.Timedelta(days=int(n_bars * 1.6))
    return ts.strftime("%Y-%m-%d")


def _get_strong_industries(db: Session, trade_date: str) -> Set[str]:
    rows = db.scalars(
        select(ConceptDaily).where(
            ConceptDaily.trade_date == trade_date,
            ConceptDaily.concept_type == "industry",
        )
    ).all()
    valid = [r for r in rows if r.pct_chg is not None]
    if not valid:
        return set()
    valid.sort(key=lambda r: r.pct_chg or -99.0, reverse=True)
    cut = max(5, int(len(valid) * 0.30))
    return {r.concept_name for r in valid[:cut]}


def run_swing_engine(
    db: Session,
    trade_date: str,
    global_filters: Dict[str, Any],
    params: Dict[str, Any],
) -> List[Dict[str, Any]]:
    """
    引擎 B：波段趋势突破选股池（向量化计算，9 大实战子策略）
      1) sw_breakout_60:            多头放量平台突破（防追高乖离 + 蓄势加分优化）
      2) sw_trend_pullback:         强势趋势缩量回踩（MA10强趋势浅踩 + MA20标准回踩双线优化）
      3) sw_rps_leader:             高RPS趋势主升（增加乖离率与防天量见顶安全阀）
      4) sw_vcp_tight:              VCP缩量蓄势潜伏（突破前夜振幅+量能同步收敛）
      5) sw_ma_converge_launch:     均线粘合放量启动（MA5/10/20/60粘合后一阳穿多线）
      6) sw_macd_zero_golden:       MACD零轴上金叉（中期多头趋势中继加速）
      7) sw_bottom_reversal_obv:    底部放量反转OBV新高（站上MA60生命线 + OBV率先创60日新高）
      8) sw_doji_double_bottom:     缩量十字星/双针探底（关键支撑位极致缩量止跌或双长下影筑底）
      9) sw_social_trend_resonance: 人气逻辑×趋势共振（雪球本周新增/三端高人气叠加右侧健康趋势）
    """
    if not params.get("enabled", True):
        return []

    breakout_window = int(params.get("breakout_window", 60))
    min_vol_ratio = float(params.get("min_volume_ratio", 1.35))
    max_vol_ratio = float(params.get("max_volume_ratio", 3.2))
    min_rps_50 = float(params.get("min_rps_50", 68.0))
    max_dist_chase = float(params.get("max_dist_ma20_chase", 18.0))
    max_dist_pb = float(params.get("pullback_max_dist_ma", params.get("pullback_max_dist_ma20", 3.5)))
    max_pb_vol_ratio = float(params.get("pullback_max_vol_ratio", 0.90))
    vcp_max_amp_ratio = float(params.get("vcp_max_amp_ratio", 0.75))
    ma_conv_max_spread = float(params.get("ma_converge_max_spread", 6.5))
    obv_window = int(params.get("obv_window", 60))
    doji_max_body = float(params.get("doji_max_body_pct", 1.2))
    doji_max_vol = float(params.get("doji_max_vol_ratio", 0.78))
    pin_min_shadow = float(params.get("pin_min_lower_shadow_pct", 1.8))
    min_amount_yuan = float(params.get("min_daily_amount_wan", 10000.0)) * 10000.0
    require_strong_sector = bool(params.get("require_strong_sector", False))
    max_picks = int(params.get("max_picks_per_strategy", 20))

    min_circ_mv = float(global_filters.get("min_circ_mv", 20.0))
    max_circ_mv = float(global_filters.get("max_circ_mv", 1500.0))

    # 1. 过滤基础股票档案
    all_stocks = db.scalars(select(Stock).where(Stock.is_active == True)).all()  # noqa: E712
    stock_meta: Dict[str, Stock] = {}
    for s in all_stocks:
        if global_filters.get("exclude_st", True) and (s.is_st or "ST" in (s.name or "").upper() or "退" in (s.name or "")):
            continue
        board = s.board or classify_board(s.code)
        if board == "MAIN" and not global_filters.get("allow_main", True):
            continue
        if board == "CHINEXT" and not global_filters.get("allow_chinext", True):
            continue
        if board == "STAR" and not global_filters.get("allow_star", False):
            continue
        if board == "BSE" and not global_filters.get("allow_bse", False):
            continue
        if board not in ("MAIN", "CHINEXT", "STAR", "BSE"):
            continue
        if s.circ_mv is not None and s.circ_mv > 0:
            if s.circ_mv < min_circ_mv or s.circ_mv > max_circ_mv:
                continue
        stock_meta[s.code] = s

    if not stock_meta:
        return []

    # 2. 一次性读取近 155 个交易日日线
    start_date = _get_lookback_start_date(db, trade_date, n_bars=max(155, breakout_window + 40))
    stmt = (
        select(
            DailyBar.code,
            DailyBar.trade_date,
            DailyBar.open,
            DailyBar.high,
            DailyBar.low,
            DailyBar.close,
            DailyBar.pct_chg,
            DailyBar.volume,
            DailyBar.amount,
            DailyBar.turnover,
        )
        .where(
            DailyBar.trade_date >= start_date,
            DailyBar.trade_date <= trade_date,
        )
        .order_by(DailyBar.code, DailyBar.trade_date)
    )
    rows = db.execute(stmt).all()
    if not rows:
        return []

    df = pd.DataFrame(
        rows,
        columns=["code", "trade_date", "open", "high", "low", "close", "pct_chg", "volume", "amount", "turnover"],
    )
    df = df[df["code"].isin(stock_meta.keys())].copy()
    if df.empty:
        return []

    latest_codes = set(df.loc[df["trade_date"] == trade_date, "code"].unique())
    if not latest_codes:
        return []
    df = df[df["code"].isin(latest_codes)]

    counts = df.groupby("code")["trade_date"].size()
    min_bars_needed = max(62, breakout_window + 2)
    valid_codes = counts[counts >= min_bars_needed].index
    df = df[df["code"].isin(valid_codes)].copy()
    if df.empty:
        return []

    # 3. 向量化计算均线、量能、振幅收缩(VCP)、MACD(12,26,9) 与 RPS 动量
    g = df.groupby("code", sort=False)
    df["ma5"] = g["close"].transform(lambda s: s.rolling(5).mean())
    df["ma10"] = g["close"].transform(lambda s: s.rolling(10).mean())
    df["ma20"] = g["close"].transform(lambda s: s.rolling(20).mean())
    df["ma60"] = g["close"].transform(lambda s: s.rolling(60).mean())
    df["ma120"] = g["close"].transform(lambda s: s.rolling(120, min_periods=100).mean())
    df["ma20_prev5"] = g["ma20"].shift(5)
    df["ma60_prev5"] = g["ma60"].shift(5)

    # 相对前20日均量的量比 & 近5日均量收缩比
    df["vol_ma5"] = g["volume"].transform(lambda s: s.rolling(5).mean())
    df["vol_ma20_prev"] = g["volume"].transform(lambda s: s.shift(1).rolling(20).mean())
    df["vol_ratio"] = df["volume"] / df["vol_ma20_prev"].replace(0, np.nan)
    df["vol_5_vs_20"] = df["vol_ma5"] / df["vol_ma20_prev"].replace(0, np.nan)

    # 日内振幅 & VCP 波动收敛比（近5日平均振幅 / 前20日平均振幅）
    df["amp_pct"] = (df["high"] - df["low"]) / df["close"].replace(0, np.nan) * 100.0
    df["amp_ma5"] = g["amp_pct"].transform(lambda s: s.rolling(5).mean())
    df["amp_ma20_prev"] = g["amp_pct"].transform(lambda s: s.shift(5).rolling(20).mean())
    df["vcp_amp_ratio"] = df["amp_ma5"] / df["amp_ma20_prev"].replace(0, np.nan)

    # 平台前高
    df["prev_high_n"] = g["high"].transform(lambda s: s.shift(1).rolling(breakout_window).max())
    df["high_60"] = g["high"].transform(lambda s: s.rolling(60).max())
    df["prev_close"] = g["close"].shift(1)

    # 区间涨幅
    df["ret_5"] = (df["close"] / g["close"].shift(5) - 1.0) * 100.0
    df["ret_20"] = (df["close"] / g["close"].shift(20) - 1.0) * 100.0
    df["ret_50"] = (df["close"] / g["close"].shift(50) - 1.0) * 100.0
    df["ret_120"] = (df["close"] / g["close"].shift(120) - 1.0) * 100.0

    # MACD(12, 26, 9)
    df["ema12"] = g["close"].transform(lambda s: s.ewm(span=12, adjust=False).mean())
    df["ema26"] = g["close"].transform(lambda s: s.ewm(span=26, adjust=False).mean())
    df["dif"] = df["ema12"] - df["ema26"]
    df["dea"] = df.groupby("code", sort=False)["dif"].transform(lambda s: s.ewm(span=9, adjust=False).mean())
    df["macd_hist"] = (df["dif"] - df["dea"]) * 2.0
    df["dif_prev"] = df.groupby("code", sort=False)["dif"].shift(1)
    df["dea_prev"] = df.groupby("code", sort=False)["dea"].shift(1)

    # OBV 能量潮（量在价先指标，按股票分组累积）
    delta_c = df["close"] - df["prev_close"]
    signed_vol = np.where(delta_c > 0, df["volume"].fillna(0.0), np.where(delta_c < 0, -df["volume"].fillna(0.0), 0.0))
    df["obv"] = pd.Series(signed_vol, index=df.index).groupby(df["code"], sort=False).cumsum()
    df["obv_high_prev"] = df.groupby("code", sort=False)["obv"].transform(lambda s: s.shift(1).rolling(obv_window).max())
    df["obv_high_120_prev"] = df.groupby("code", sort=False)["obv"].transform(lambda s: s.shift(1).rolling(120, min_periods=80).max())
    df["min_close_20_prev"] = g["close"].transform(lambda s: s.shift(1).rolling(20).min())
    df["close_prev5"] = g["close"].shift(5)
    df["ret_60"] = (df["close"] / g["close"].shift(60) - 1.0) * 100.0

    # K线形态几何（缩量十字星 / 双针探底）
    df["body_pct"] = (df["close"] - df["open"]).abs() / df["close"].replace(0, np.nan) * 100.0
    df["lower_shadow_pct"] = (np.minimum(df["open"], df["close"]) - df["low"]) / df["close"].replace(0, np.nan) * 100.0
    df["body_ratio"] = df["body_pct"] / df["amp_pct"].replace(0, np.nan)
    df["lower_shadow_ratio"] = df["lower_shadow_pct"] / df["amp_pct"].replace(0, np.nan)
    df["prev_vol"] = g["volume"].shift(1)
    df["high_10_prev"] = g["high"].transform(lambda s: s.shift(1).rolling(10).max())

    is_pin = (
        (df["lower_shadow_pct"] >= pin_min_shadow)
        & (df["lower_shadow_ratio"] >= 0.42)
        & (df["lower_shadow_pct"] >= df["body_pct"] * 1.3)
    )
    df["is_pin_bar"] = is_pin
    pin_low_series = pd.Series(np.where(is_pin, df["low"], np.nan), index=df.index)
    df["prev_pin_low_6"] = pin_low_series.groupby(df["code"], sort=False).transform(
        lambda s: s.shift(1).rolling(6, min_periods=1).min()
    )

    today_df = df[df["trade_date"] == trade_date].copy()
    if today_df.empty:
        return []

    today_df["rps_50"] = today_df["ret_50"].rank(pct=True) * 100.0
    today_df["rps_120"] = today_df["ret_120"].rank(pct=True) * 100.0
    today_df["dist_ma10_pct"] = (today_df["close"] / today_df["ma10"] - 1.0) * 100.0
    today_df["dist_ma20_pct"] = (today_df["close"] / today_df["ma20"] - 1.0) * 100.0
    today_df["dist_ma60_pct"] = (today_df["close"] / today_df["ma60"] - 1.0) * 100.0
    today_df["dist_high60_pct"] = (1.0 - today_df["close"] / today_df["high_60"]) * 100.0
    today_df["pullback_from_10h"] = (1.0 - today_df["close"] / today_df["high_10_prev"].replace(0, np.nan)) * 100.0

    # 四线粘合极差：(max(MA5,10,20,60) - min(MA5,10,20,60)) / MA60 * 100
    ma_max4 = today_df[["ma5", "ma10", "ma20", "ma60"]].max(axis=1)
    ma_min4 = today_df[["ma5", "ma10", "ma20", "ma60"]].min(axis=1)
    today_df["ma_spread_pct"] = (ma_max4 - ma_min4) / today_df["ma60"].replace(0, np.nan) * 100.0
    today_df["ma_max4"] = ma_max4

    hl_span = (today_df["high"] - today_df["low"]).replace(0, np.nan)
    today_df["close_pos"] = ((today_df["close"] - today_df["low"]) / hl_span).fillna(0.5)

    strong_industries = _get_strong_industries(db, trade_date)

    today_df = today_df[today_df["amount"].fillna(0) >= min_amount_yuan].copy()
    if today_df.empty:
        return []

    picks: List[Dict[str, Any]] = []

    def _build_record(
        row: pd.Series,
        strategy_code: str,
        strategy_name: str,
        score: float,
        tags: List[str],
        risks: List[str],
        reason: str,
        extra_metrics: Dict[str, Any] | None = None,
    ) -> Dict[str, Any]:
        code = row["code"]
        meta = stock_meta[code]
        score = round(max(10.0, min(98.0, score)), 1)
        priority = "HIGH" if score >= 80 else ("MEDIUM" if score >= 66 else "WATCH")
        metrics: Dict[str, Any] = {
            "ma5": round(float(row["ma5"]), 2) if pd.notna(row["ma5"]) else None,
            "ma10": round(float(row["ma10"]), 2) if pd.notna(row["ma10"]) else None,
            "ma20": round(float(row["ma20"]), 2) if pd.notna(row["ma20"]) else None,
            "ma60": round(float(row["ma60"]), 2) if pd.notna(row["ma60"]) else None,
            "vol_ratio": round(float(row["vol_ratio"]), 2) if pd.notna(row["vol_ratio"]) else None,
            "rps_50": round(float(row["rps_50"]), 1) if pd.notna(row["rps_50"]) else None,
            "rps_120": round(float(row["rps_120"]), 1) if pd.notna(row["rps_120"]) else None,
            "ret_5": round(float(row["ret_5"]), 2) if pd.notna(row["ret_5"]) else None,
            "ret_20": round(float(row["ret_20"]), 2) if pd.notna(row["ret_20"]) else None,
            "dist_ma20_pct": round(float(row["dist_ma20_pct"]), 2) if pd.notna(row["dist_ma20_pct"]) else None,
            "turnover": round(float(row["turnover"]), 2) if pd.notna(row["turnover"]) else None,
            "amount_yi": round(float(row["amount"]) / 1e8, 2) if pd.notna(row["amount"]) else None,
            "circ_mv": meta.circ_mv,
        }
        if extra_metrics:
            metrics.update(extra_metrics)
        return {
            "trade_date": trade_date,
            "engine": "swing",
            "strategy_code": strategy_code,
            "strategy_name": strategy_name,
            "code": code,
            "name": meta.name,
            "board": meta.board or classify_board(code),
            "industry": meta.industry or "未分类",
            "close": round(float(row["close"]), 2),
            "pct_chg": round(float(row["pct_chg"]), 2) if pd.notna(row["pct_chg"]) else None,
            "score": score,
            "priority": priority,
            "tags": tags,
            "risk_tags": risks,
            "reason": reason,
            "metrics": metrics,
        }

    # ------------------------------------------------------------------
    # 子策略 1：多头放量平台突破 (sw_breakout_60) —— 增加防追高乖离 + 蓄势加分
    # ------------------------------------------------------------------
    if params.get("enable_breakout", True):
        cond = (
            (today_df["close"] > today_df["ma20"])
            & (today_df["ma20"] > today_df["ma60"])
            & (today_df["ma20"] > today_df["ma20_prev5"])
            & (today_df["close"] >= today_df["prev_high_n"] * 0.995)
            & (today_df["vol_ratio"] >= min_vol_ratio)
            & (today_df["pct_chg"].fillna(0) >= 2.0)
            & (today_df["close"] >= today_df["open"])
            & (today_df["ret_5"].fillna(0) < 22.0)
            & (today_df["dist_ma20_pct"].fillna(0) <= max_dist_chase)
        )
        sub = today_df[cond]
        cands = []
        for _, row in sub.iterrows():
            meta = stock_meta[row["code"]]
            in_strong = bool(meta.industry and meta.industry in strong_industries)
            if require_strong_sector and strong_industries and not in_strong:
                continue

            score = 58.0
            tags = [f"突破{breakout_window}日新高", f"放量{row['vol_ratio']:.2f}倍"]
            risks: List[str] = []

            if pd.notna(row["ma120"]) and row["ma60"] > row["ma120"]:
                score += 8.0
                tags.append("大周期多头")
            if pd.notna(row["rps_50"]) and row["rps_50"] >= 82:
                score += 11.0
                tags.append(f"RPS50={row['rps_50']:.0f}")
            elif pd.notna(row["rps_50"]) and row["rps_50"] >= min_rps_50:
                score += 6.0

            # 突破前波动收敛（紧致箱体突破质量更高）
            if pd.notna(row["vcp_amp_ratio"]) and row["vcp_amp_ratio"] <= 0.85:
                score += 7.0
                tags.append("紧致箱体突破")

            if in_strong:
                score += 9.0
                tags.append(f"强行业·{meta.industry}")
            if row["close_pos"] >= 0.75:
                score += 6.0
                tags.append("光头强阳")
            elif row["close_pos"] < 0.45:
                score -= 5.0
                risks.append("长上影遇阻")

            if pd.notna(row["ret_5"]) and row["ret_5"] >= 16.0:
                score -= 5.0
                risks.append(f"5日已涨{row['ret_5']:.1f}%防短期消化")
            if pd.notna(row["vol_ratio"]) and row["vol_ratio"] > 4.0:
                risks.append("放量过猛防次日分歧")

            reason = (
                f"均线多头且乖离可控({row['dist_ma20_pct']:+.1f}%)，放量({row['vol_ratio']:.2f}倍)突破近"
                f"{breakout_window}日平台新高，收涨{row['pct_chg']:+.2f}%，RPS50={row['rps_50']:.0f}"
            )
            cands.append(_build_record(row, "sw_breakout_60", f"多头放量突破{breakout_window}日新高", score, tags, risks, reason))
        cands.sort(key=lambda x: x["score"], reverse=True)
        picks.extend(cands[:max_picks])

    # ------------------------------------------------------------------
    # 子策略 2：强势趋势缩量回踩 (sw_trend_pullback) —— 支持 MA10 浅踩 + MA20 标准回踩
    # ------------------------------------------------------------------
    if params.get("enable_pullback", True):
        near_ma10 = (today_df["dist_ma10_pct"] >= -1.5) & (today_df["dist_ma10_pct"] <= max_dist_pb) & (today_df["ma10"] > today_df["ma20"])
        near_ma20 = (today_df["dist_ma20_pct"] >= -2.0) & (today_df["dist_ma20_pct"] <= max_dist_pb)
        cond = (
            (today_df["ma20"] > today_df["ma60"])
            & (today_df["ma20"] > today_df["ma20_prev5"])
            & (today_df["close"] >= today_df["ma60"])
            & (today_df["rps_50"] >= max(55.0, min_rps_50 - 8.0))
            & (today_df["ret_50"].fillna(0) <= 65.0)          # 过滤前期暴涨翻倍后的高位A杀回踩
            & (today_df["ret_20"].fillna(0) <= 30.0)
            & (near_ma10 | near_ma20)
            & (today_df["vol_ratio"] <= max_pb_vol_ratio)
            & (today_df["pct_chg"].fillna(0) >= -2.5)
            & (today_df["pct_chg"].fillna(0) <= 3.5)
            & (today_df["close"] >= today_df["open"] * 0.992) # 要求收阳或微阴长下影企稳，不接下跌飞刀
            & (today_df["close_pos"] >= 0.45)
        )
        sub = today_df[cond]
        cands = []
        for _, row in sub.iterrows():
            meta = stock_meta[row["code"]]
            in_strong = bool(meta.industry and meta.industry in strong_industries)
            if require_strong_sector and strong_industries and not in_strong:
                continue

            is_ma20 = (-2.0 <= row["dist_ma20_pct"] <= max_dist_pb)
            line_tag = "回踩MA20" if is_ma20 else "强趋势浅踩MA10"
            dist_val = row["dist_ma20_pct"] if is_ma20 else row["dist_ma10_pct"]

            score = 56.0
            tags = [line_tag, f"缩量{row['vol_ratio']:.2f}倍", f"RPS50={row['rps_50']:.0f}"]
            risks: List[str] = []

            if row["rps_50"] >= 85:
                score += 14.0
            elif row["rps_50"] >= 72:
                score += 8.0

            if row["vol_ratio"] <= 0.65:
                score += 10.0
                tags.append("极致缩量洗盘")
            if abs(dist_val) <= 1.2:
                score += 8.0
                tags.append("精准贴线支撑")
            if row["close"] >= row["open"]:
                score += 6.0
                tags.append("缩量止跌阳")
            if in_strong:
                score += 8.0
                tags.append(f"强行业·{meta.industry}")

            if dist_val < 0:
                risks.append("微破均线待反抽确认")

            reason = (
                f"中期上升趋势(RPS50={row['rps_50']:.0f})，缩量至20日均量{row['vol_ratio']:.2f}倍{line_tag}"
                f"（偏离{dist_val:+.1f}%）止跌企稳，波段低吸盈亏比佳"
            )
            cands.append(_build_record(row, "sw_trend_pullback", "强势趋势缩量回踩", score, tags, risks, reason))
        cands.sort(key=lambda x: x["score"], reverse=True)
        picks.extend(cands[:max_picks])

    # ------------------------------------------------------------------
    # 子策略 3：高 RPS 趋势主升 (sw_rps_leader) —— 增加乖离率与防天量见顶安全阀
    # ------------------------------------------------------------------
    if params.get("enable_rps_leader", True):
        rps_floor = max(80.0, min_rps_50)
        cond = (
            (today_df["rps_50"] >= rps_floor)
            & (today_df["close"] > today_df["ma5"])
            & (today_df["ma5"] > today_df["ma10"])
            & (today_df["ma10"] > today_df["ma20"])
            & (today_df["ma20"] > today_df["ma60"])
            & (today_df["dist_high60_pct"] <= 6.0)
            & (today_df["dist_ma20_pct"] <= max_dist_chase)   # 拒绝乖离过大的加速末端
            & (today_df["ret_5"].fillna(0) < 18.0)            # 拒绝5日暴涨透支接盘
            & (today_df["vol_ratio"] >= 0.85)
            & (today_df["vol_ratio"] <= max_vol_ratio)        # 拒绝天量出货见顶
            & (today_df["turnover"].fillna(5.0) <= 18.0)
        )
        sub = today_df[cond]
        cands = []
        for _, row in sub.iterrows():
            meta = stock_meta[row["code"]]
            in_strong = bool(meta.industry and meta.industry in strong_industries)
            if require_strong_sector and strong_industries and not in_strong:
                continue

            score = 62.0
            tags = ["完美多头排列", f"RPS50={row['rps_50']:.0f}", f"乖离+{row['dist_ma20_pct']:.1f}%"]
            risks: List[str] = []

            if pd.notna(row["rps_120"]) and row["rps_120"] >= 82:
                score += 11.0
                tags.append(f"RPS120={row['rps_120']:.0f}")
            if row["dist_high60_pct"] <= 2.0:
                score += 8.0
                tags.append("紧贴新高")
            if 1.0 <= row["vol_ratio"] <= 2.0:
                score += 8.0
                tags.append("温和放量稳健")
            if in_strong:
                score += 9.0
                tags.append(f"强行业·{meta.industry}")

            if row["dist_ma20_pct"] >= 13.0:
                score -= 5.0
                risks.append(f"乖离偏高(+{row['dist_ma20_pct']:.1f}%)")

            reason = (
                f"前{max(1, int(100 - row['rps_50']))}%高动量主升趋势，MA5/10/20/60多头且乖离温和"
                f"(+{row['dist_ma20_pct']:.1f}%)，未见天量透支，沿趋势稳步上行"
            )
            cands.append(_build_record(row, "sw_rps_leader", "高RPS趋势主升", score, tags, risks, reason))
        cands.sort(key=lambda x: x["score"], reverse=True)
        picks.extend(cands[:max_picks])

    # ------------------------------------------------------------------
    # 子策略 4【新增】：VCP 缩量蓄势潜伏 (sw_vcp_tight) —— 限制前期未翻倍透支，拒绝高位派发横盘
    # ------------------------------------------------------------------
    if params.get("enable_vcp_tight", True):
        cond = (
            (today_df["close"] > today_df["ma20"])
            & (today_df["ma20"] > today_df["ma60"])
            & (today_df["ma20"] >= today_df["ma20_prev5"])
            & (today_df["ma60"] >= today_df["ma60_prev5"] * 0.995)
            & (today_df["rps_50"] >= max(60.0, min_rps_50 - 5.0))
            & (today_df["ret_50"].fillna(0) <= 55.0)          # 排除妖股翻倍后的高位横盘派发
            & (today_df["ret_20"].fillna(0).between(-5.0, 22.0))
            & (today_df["dist_high60_pct"] <= 10.0)
            & (today_df["vcp_amp_ratio"] <= vcp_max_amp_ratio)
            & (today_df["vol_5_vs_20"] <= 0.85)
            & (today_df["pct_chg"].fillna(0).between(-1.8, 3.8))
            & (today_df["close_pos"] >= 0.45)
        )
        sub = today_df[cond]
        cands = []
        for _, row in sub.iterrows():
            meta = stock_meta[row["code"]]
            in_strong = bool(meta.industry and meta.industry in strong_industries)
            if require_strong_sector and strong_industries and not in_strong:
                continue

            score = 60.0
            tags = [
                f"振幅收缩{row['vcp_amp_ratio']:.2f}x",
                f"5日缩量{row['vol_5_vs_20']:.2f}x",
                f"RPS50={row['rps_50']:.0f}",
            ]
            risks: List[str] = ["潜伏形态需等待放量突破确认"]

            if row["vcp_amp_ratio"] <= 0.60:
                score += 12.0
                tags.append("极致窄幅收敛")
            if row["vol_5_vs_20"] <= 0.68:
                score += 10.0
                tags.append("地量锁仓")
            if row["dist_high60_pct"] <= 6.0:
                score += 8.0
                tags.append("紧贴右侧枢轴")
            if in_strong:
                score += 8.0
                tags.append(f"强行业·{meta.industry}")

            reason = (
                f"多头右侧高位蓄势（距60日高点{row['dist_high60_pct']:.1f}%），近5日振幅收敛至前期"
                f"{row['vcp_amp_ratio']:.2f}倍、均量萎缩至{row['vol_5_vs_20']:.2f}倍，筹码高度锁仓待变盘"
            )
            cands.append(
                _build_record(
                    row,
                    "sw_vcp_tight",
                    "VCP缩量蓄势潜伏",
                    score,
                    tags,
                    risks,
                    reason,
                    extra_metrics={
                        "vcp_amp_ratio": round(float(row["vcp_amp_ratio"]), 2),
                        "vol_5_vs_20": round(float(row["vol_5_vs_20"]), 2),
                    },
                )
            )
        cands.sort(key=lambda x: x["score"], reverse=True)
        picks.extend(cands[:max_picks])

    # ------------------------------------------------------------------
    # 子策略 5【新增】：均线粘合放量启动 (sw_ma_converge_launch)
    # ------------------------------------------------------------------
    if params.get("enable_ma_converge", True):
        cond = (
            (today_df["ma_spread_pct"] <= ma_conv_max_spread)
            & (today_df["close"] > today_df["ma_max4"])
            & (today_df["close"] > today_df["open"])
            & (today_df["pct_chg"].fillna(0) >= 3.0)
            & (today_df["vol_ratio"] >= 1.45)
            & (today_df["ret_20"].fillna(0) < 25.0)
        )
        sub = today_df[cond]
        cands = []
        for _, row in sub.iterrows():
            meta = stock_meta[row["code"]]
            in_strong = bool(meta.industry and meta.industry in strong_industries)
            if require_strong_sector and strong_industries and not in_strong:
                continue

            score = 60.0
            tags = [
                f"四线粘合{row['ma_spread_pct']:.1f}%",
                "一阳穿四线",
                f"放量{row['vol_ratio']:.2f}倍",
            ]
            risks: List[str] = []

            if row["ma_spread_pct"] <= 4.0:
                score += 12.0
                tags.append("极致成本趋同")
            if row["close_pos"] >= 0.78:
                score += 8.0
                tags.append("实体强阳")
            if row["vol_ratio"] >= 2.0:
                score += 7.0
            if in_strong:
                score += 9.0
                tags.append(f"强行业·{meta.industry}")
            if pd.notna(row["ma120"]) and row["close"] > row["ma120"]:
                score += 5.0
                tags.append("站上年线")
            if row["close_pos"] < 0.50:
                risks.append("上影偏长留意套牢盘")

            reason = (
                f"MA5/10/20/60高度粘合(极差仅{row['ma_spread_pct']:.1f}%)，今日放量({row['vol_ratio']:.2f}倍)"
                f"收涨{row['pct_chg']:+.2f}%一阳站上全部均线，波段右侧启动信号"
            )
            cands.append(
                _build_record(
                    row,
                    "sw_ma_converge_launch",
                    "均线粘合放量启动",
                    score,
                    tags,
                    risks,
                    reason,
                    extra_metrics={"ma_spread_pct": round(float(row["ma_spread_pct"]), 2)},
                )
            )
        cands.sort(key=lambda x: x["score"], reverse=True)
        picks.extend(cands[:max_picks])

    # ------------------------------------------------------------------
    # 子策略 6【新增】：MACD 零轴上金叉 (sw_macd_zero_golden)
    # ------------------------------------------------------------------
    if params.get("enable_macd_golden", True):
        cond = (
            (today_df["ma20"] > today_df["ma60"])
            & (today_df["close"] > today_df["ma20"])
            & (today_df["dif"] > 0)
            & (today_df["dea"] > 0)
            & (today_df["dif_prev"] <= today_df["dea_prev"])
            & (today_df["dif"] > today_df["dea"])
            & (today_df["vol_ratio"] >= 1.05)
            & (today_df["pct_chg"].fillna(0) >= 1.0)
            & (today_df["ret_5"].fillna(0) < 16.0)
            & (today_df["dist_ma20_pct"].fillna(0) <= max_dist_chase)
        )
        sub = today_df[cond]
        cands = []
        for _, row in sub.iterrows():
            meta = stock_meta[row["code"]]
            in_strong = bool(meta.industry and meta.industry in strong_industries)
            if require_strong_sector and strong_industries and not in_strong:
                continue

            score = 60.0
            tags = ["MACD零轴上金叉", f"放量{row['vol_ratio']:.2f}倍"]
            risks: List[str] = []

            if pd.notna(row["rps_50"]) and row["rps_50"] >= 75:
                score += 11.0
                tags.append(f"RPS50={row['rps_50']:.0f}")
            if row["close"] > row["ma5"] and row["ma5"] > row["ma10"]:
                score += 8.0
                tags.append("短均多头共振")
            if 1.2 <= row["vol_ratio"] <= 2.5:
                score += 8.0
                tags.append("量价配合佳")
            if in_strong:
                score += 9.0
                tags.append(f"强行业·{meta.industry}")
            if row["close"] < row["open"]:
                score -= 5.0
                risks.append("假阴线待次日确认")

            reason = (
                f"中期多头趋势(MA20>MA60)下 MACD 零轴上方金叉(DIF={row['dif']:.2f})，"
                f"放量{row['vol_ratio']:.2f}倍收涨{row['pct_chg']:+.2f}%，趋势中继加速"
            )
            cands.append(
                _build_record(
                    row,
                    "sw_macd_zero_golden",
                    "MACD零轴上金叉",
                    score,
                    tags,
                    risks,
                    reason,
                    extra_metrics={
                        "macd_dif": round(float(row["dif"]), 3),
                        "macd_dea": round(float(row["dea"]), 3),
                    },
                )
            )
        cands.sort(key=lambda x: x["score"], reverse=True)
        picks.extend(cands[:max_picks])

    # ------------------------------------------------------------------
    # 子策略 7【新增】：底部放量反转 OBV 新高 (sw_bottom_reversal_obv)
    # ------------------------------------------------------------------
    if params.get("enable_bottom_obv", True):
        cond = (
            (today_df["close"] > today_df["ma60"])
            & (today_df["close"] > today_df["ma20"])
            & (today_df["min_close_20_prev"] < today_df["ma60"])         # 近20日内曾在MA60下方蓄势整理
            & (today_df["close_prev5"] <= today_df["ma60"] * 1.02)       # 近5日刚从MA60下方反转站上
            & (today_df["obv"] >= today_df["obv_high_prev"])             # OBV能量潮率先创60日新高（量在价先）
            & (today_df["vol_ratio"] >= 1.35)
            & (today_df["close"] > today_df["open"])
            & (today_df["pct_chg"].fillna(0) >= 2.2)
            & (today_df["ret_60"].fillna(0) <= 32.0)                     # 处于底部/低位区间而非高位
            & (today_df["ret_20"].fillna(0) <= 25.0)
        )
        sub = today_df[cond]
        cands = []
        for _, row in sub.iterrows():
            meta = stock_meta[row["code"]]
            in_strong = bool(meta.industry and meta.industry in strong_industries)
            if require_strong_sector and strong_industries and not in_strong:
                continue

            score = 62.0
            tags = ["站上MA60生命线", f"OBV创{obv_window}日新高", f"放量{row['vol_ratio']:.2f}倍"]
            risks: List[str] = []

            if pd.notna(row["obv_high_120_prev"]) and row["obv"] >= row["obv_high_120_prev"]:
                score += 12.0
                tags.append("OBV创120日新高")
            if row["close_pos"] >= 0.75:
                score += 8.0
                tags.append("光头反转阳")
            if row["ma5"] > row["ma10"]:
                score += 6.0
                tags.append("短均多头拐头")
            if in_strong:
                score += 9.0
                tags.append(f"强行业·{meta.industry}")
            if row["close"] < row["prev_high_n"]:
                tags.append("量在价先")  # OBV新高而股价尚未新高，主力底部吸筹特征

            if row["close_pos"] < 0.48:
                score -= 5.0
                risks.append("上影偏长留意上方套牢盘")
            if row["dist_ma60_pct"] >= 12.0:
                risks.append("单日偏离MA60偏大可等回踩")

            reason = (
                f"低位充分整理后今日放量({row['vol_ratio']:.2f}倍)收阳+{row['pct_chg']:.2f}%一举站上MA60生命线，"
                f"且OBV能量潮率先创{obv_window}日新高，呈量在价先底部反转特征"
            )
            cands.append(
                _build_record(
                    row,
                    "sw_bottom_reversal_obv",
                    "底部放量反转OBV新高",
                    score,
                    tags,
                    risks,
                    reason,
                    extra_metrics={
                        "dist_ma60_pct": round(float(row["dist_ma60_pct"]), 2),
                        "obv_new_120": bool(pd.notna(row["obv_high_120_prev"]) and row["obv"] >= row["obv_high_120_prev"]),
                    },
                )
            )
        cands.sort(key=lambda x: x["score"], reverse=True)
        picks.extend(cands[:max_picks])

    # ------------------------------------------------------------------
    # 子策略 8【新增】：缩量十字星 / 双针探底 (sw_doji_double_bottom) —— 严格限定 MA20/MA60 支撑 + 阳星/地量/下影承接
    # ------------------------------------------------------------------
    if params.get("enable_doji_double_pin", True):
        # 拒绝悬在半空的 MA10 下跌中继星，仅认准 MA20 / MA60 核心支撑位且已有 >=6% 充分回撤洗盘
        near_key_support = (
            (today_df["dist_ma20_pct"].between(-3.0, 2.2))
            | (today_df["dist_ma60_pct"].between(-2.5, 2.5))
        )
        base_support = (
            (today_df["close"] >= today_df["ma60"] * 0.965)
            & (today_df["ma20"] >= today_df["ma60"] * 0.96)
            & (today_df["pullback_from_10h"].between(6.0, 22.0))
            & (today_df["ret_50"].fillna(0) <= 65.0)
            & (today_df["pct_chg"].fillna(0) >= -2.0)
        )

        # 形态 A：支撑位缩量企稳十字星（要求“极致地量<=0.58”或“收阳且带下影承接”，过滤普通阴十字中继）
        cond_doji = (
            base_support
            & near_key_support
            & (today_df["body_pct"] <= doji_max_body)
            & (today_df["body_ratio"] <= 0.36)
            & (today_df["amp_pct"] >= 1.3)
            & (today_df["vol_ratio"] <= doji_max_vol)
            & (today_df["volume"] <= today_df["prev_vol"] * 0.90)
            & (
                (today_df["vol_ratio"] <= 0.58)
                | ((today_df["close"] >= today_df["open"]) & (today_df["lower_shadow_ratio"] >= 0.35))
            )
        )

        # 形态 B：双针探底（今日长下影强承接针 + 近6日内前一次长下影低点相近且未跌破 + 量能温和无砸盘）
        pin_diff_pct = (today_df["low"] / today_df["prev_pin_low_6"] - 1.0).abs() * 100.0
        cond_double_pin = (
            base_support
            & today_df["is_pin_bar"]
            & today_df["prev_pin_low_6"].notna()
            & (pin_diff_pct <= 3.5)
            & (today_df["low"] >= today_df["prev_pin_low_6"] * 0.985)
            & (today_df["close_pos"] >= 0.60)
            & (today_df["close"] >= today_df["open"] * 0.995)
            & (today_df["vol_ratio"] <= 1.05)
        )

        sub = today_df[cond_doji | cond_double_pin]
        cands = []
        for idx_r, row in sub.iterrows():
            meta = stock_meta[row["code"]]
            in_strong = bool(meta.industry and meta.industry in strong_industries)
            if require_strong_sector and strong_industries and not in_strong:
                continue

            is_doji_hit = bool(cond_doji.loc[idx_r])
            is_dpin_hit = bool(cond_double_pin.loc[idx_r])

            score = 58.0
            tags: List[str] = []
            risks: List[str] = ["止损锚点清晰：跌破下影最低价离场"]

            if is_dpin_hit and is_doji_hit:
                score += 18.0
                tags.extend(["双针探底", "极致缩量十字星"])
            elif is_dpin_hit:
                score += 14.0
                tags.extend(["双针探底支撑", f"下影{row['lower_shadow_pct']:.1f}%"])
            else:
                score += 10.0
                tags.extend(["缩量变盘十字星", f"缩量{row['vol_ratio']:.2f}倍"])

            if row["ma20"] > row["ma60"] and row["ma20"] > row["ma20_prev5"]:
                score += 9.0
                tags.append("多头回调买点")
            if row["vol_ratio"] <= 0.65:
                score += 8.0
                tags.append("地量抛压枯竭")
            if pd.notna(row["rps_50"]) and row["rps_50"] >= 70:
                score += 6.0
                tags.append(f"RPS50={row['rps_50']:.0f}")
            if in_strong:
                score += 7.0
                tags.append(f"强行业·{meta.industry}")

            support_px = (
                round(min(float(row["low"]), float(row["prev_pin_low_6"])), 2)
                if is_dpin_hit and pd.notna(row["prev_pin_low_6"])
                else round(float(row["low"]), 2)
            )
            pattern_desc = (
                "双针探底叠加缩量十字星"
                if (is_dpin_hit and is_doji_hit)
                else ("近6日二次长下影双针探底不破前低" if is_dpin_hit else f"关键均线支撑位极致缩量({row['vol_ratio']:.2f}倍)十字星")
            )
            reason = (
                f"从近10日高点回撤{row['pullback_from_10h']:.1f}%后出现{pattern_desc}，"
                f"抛压衰竭信号明确，防守止损位参考 {support_px:.2f} 元"
            )
            cands.append(
                _build_record(
                    row,
                    "sw_doji_double_bottom",
                    "缩量十字星/双针探底",
                    score,
                    tags,
                    risks,
                    reason,
                    extra_metrics={
                        "pattern": "double_pin+doji" if (is_dpin_hit and is_doji_hit) else ("double_pin" if is_dpin_hit else "doji"),
                        "support_price": support_px,
                        "lower_shadow_pct": round(float(row["lower_shadow_pct"]), 2),
                        "pullback_from_10h": round(float(row["pullback_from_10h"]), 2),
                    },
                )
            )
        cands.sort(key=lambda x: x["score"], reverse=True)
        picks.extend(cands[:max_picks])

    # ------------------------------------------------------------------
    # 子策略 9【新增】：人气逻辑 × 趋势共振 (sw_social_trend_resonance)
    # ------------------------------------------------------------------
    if params.get("enable_social_trend", True):
        social_rows = db.scalars(
            select(SocialHotDaily).where(SocialHotDaily.trade_date == trade_date)
        ).all()
        if social_rows:
            social_map = {r.code: r for r in social_rows}
            has_xq_today = any(r.xq_rank is not None for r in social_rows)
            max_day_platforms = max((r.consensus_count or 1) for r in social_rows)
            min_amt_yi = float(params.get("social_trend_min_amount_yi", 5.0))
            max_dist_ma20 = float(params.get("social_trend_max_dist_ma20", 16.0))

            lhb_net_map = {
                r.code: (r.net_amount or 0.0)
                for r in db.scalars(select(LhbDaily).where(LhbDaily.trade_date == trade_date)).all()
            }

            sub_df = today_df[today_df["code"].isin(social_map.keys())].copy()
            cands = []
            for _, row in sub_df.iterrows():
                code_k = row["code"]
                h = social_map[code_k]
                # 准入：有雪球数据时优先要求雪球上榜+至少2端共振；未配雪球时要求双端共振或高分新晋飙升
                if has_xq_today:
                    if not (h.xq_rank is not None and h.consensus_count >= 2):
                        continue
                else:
                    if max_day_platforms >= 2:
                        if not (h.consensus_count >= 2 or ((h.hot_score or 0) >= 60.0 and h.is_new_surge)):
                            continue
                    else:
                        if (h.hot_score or 0) < 55.0:
                            continue

                # 右侧趋势与流动性过滤（避免纯小盘妖股/高位暴涨接盘）
                if pd.isna(row["ma20"]) or pd.isna(row["ma60"]):
                    continue
                if not (row["ma20"] > row["ma60"] and row["close"] > row["ma20"]):
                    continue
                if pd.isna(row["dist_ma20_pct"]) or row["dist_ma20_pct"] > max_dist_ma20 or row["dist_ma20_pct"] < -1.5:
                    continue
                if (row["amount"] or 0.0) < min_amt_yi * 1e8:
                    continue
                pct_v = float(row["pct_chg"]) if pd.notna(row["pct_chg"]) else 0.0
                if not (1.5 <= pct_v <= 12.5):
                    continue
                if row["close"] < row["open"] or row["close_pos"] < 0.50:
                    continue
                vol_r = float(row["vol_ratio"]) if pd.notna(row["vol_ratio"]) else 1.0
                if vol_r < 1.15:
                    continue
                ret5_v = float(row["ret_5"]) if pd.notna(row["ret_5"]) else 0.0
                if ret5_v > 25.0:
                    continue
                if lhb_net_map.get(code_k, 0.0) < -4e7:
                    continue  # 剔除散户热+龙虎榜主力大额出货

                meta = stock_meta[code_k]
                in_strong = bool(meta.industry and meta.industry in strong_industries)
                if require_strong_sector and strong_industries and not in_strong:
                    continue

                score = 54.0 + min(18.0, (h.hot_score or 50.0) * 0.18)
                tags: List[str] = []
                risks: List[str] = []

                if h.consensus_count >= 3:
                    score += 12.0
                    tags.append("🔥三端全共振")
                elif h.consensus_count == 2:
                    score += 7.0
                    tags.append("双端人气共振")
                if h.xq_rank:
                    score += 6.0
                    tags.append(f"雪球新#{h.xq_rank}")
                if h.ths_rank:
                    tags.append(f"同花顺#{h.ths_rank}")
                if h.em_rank:
                    tags.append(f"东财#{h.em_rank}")
                if h.is_new_surge:
                    score += 5.0
                    tags.append("热度新晋扩散")

                if row["ma5"] > row["ma10"] and row["ma10"] > row["ma20"]:
                    score += 7.0
                    tags.append("完美多头排列")
                if pd.notna(row["rps_50"]) and row["rps_50"] >= 75:
                    score += 6.0
                    tags.append(f"RPS50={row['rps_50']:.0f}")
                if in_strong:
                    score += 7.0
                    tags.append(f"强行业·{meta.industry}")
                amt_yi_v = float(row["amount"]) / 1e8
                if amt_yi_v >= 15.0:
                    score += 5.0
                    tags.append(f"容量{amt_yi_v:.1f}亿")

                if (h.consecutive_top_days or 1) >= 3:
                    score -= 5.0
                    risks.append(f"连续霸榜({h.consecutive_top_days}日)防一致分歧")
                if row["dist_ma20_pct"] >= 11.0:
                    risks.append(f"距MA20乖离+{row['dist_ma20_pct']:.1f}%宜低吸")

                reason = (
                    f"跨端高人气({h.consensus_count}端·{h.hot_score:.0f}分)叠加多头右侧趋势(MA20>MA60，"
                    f"乖离+{row['dist_ma20_pct']:.1f}%)，今日放量({vol_r:.2f}倍)收阳+{pct_v:.2f}%，"
                    f"成交{amt_yi_v:.1f}亿，逻辑与资金趋势共振"
                )
                cands.append(
                    _build_record(
                        row,
                        "sw_social_trend_resonance",
                        "人气逻辑×趋势共振",
                        score,
                        tags,
                        risks,
                        reason,
                        extra_metrics={
                            "hot_score": h.hot_score,
                            "consensus_count": h.consensus_count,
                            "ths_rank": h.ths_rank,
                            "em_rank": h.em_rank,
                            "xq_rank": h.xq_rank,
                            "em_rank_chg": h.em_rank_chg,
                            "is_new_surge": bool(h.is_new_surge),
                        },
                    )
                )
            cands.sort(key=lambda x: x["score"], reverse=True)
            picks.extend(cands[:max_picks])

    return picks
