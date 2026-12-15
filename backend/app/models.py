from datetime import datetime
from typing import Optional
from sqlalchemy import (
    Boolean,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.db import Base


class Stock(Base):
    __tablename__ = "stocks"

    code: Mapped[str] = mapped_column(String(12), primary_key=True)
    bs_code: Mapped[Optional[str]] = mapped_column(String(16), index=True)
    name: Mapped[str] = mapped_column(String(64), default="")
    board: Mapped[str] = mapped_column(String(16), default="MAIN", index=True)
    industry: Mapped[Optional[str]] = mapped_column(String(64), index=True)
    list_date: Mapped[Optional[str]] = mapped_column(String(10))
    is_st: Mapped[bool] = mapped_column(Boolean, default=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    total_mv: Mapped[Optional[float]] = mapped_column(Float)      # 亿元
    circ_mv: Mapped[Optional[float]] = mapped_column(Float)       # 亿元
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.now, onupdate=datetime.now)


class TradeCalendar(Base):
    __tablename__ = "trade_calendar"

    trade_date: Mapped[str] = mapped_column(String(10), primary_key=True)
    is_open: Mapped[bool] = mapped_column(Boolean, default=True)


class DailyBar(Base):
    """前复权日线行情。volume 统一为手(100股)，amount 统一为元。"""
    __tablename__ = "daily_bars"
    __table_args__ = (
        Index("ix_daily_bars_date", "trade_date"),
        Index("ix_daily_bars_code_date", "code", "trade_date"),
    )

    code: Mapped[str] = mapped_column(String(12), primary_key=True)
    trade_date: Mapped[str] = mapped_column(String(10), primary_key=True)
    open: Mapped[float] = mapped_column(Float)
    high: Mapped[float] = mapped_column(Float)
    low: Mapped[float] = mapped_column(Float)
    close: Mapped[float] = mapped_column(Float)
    pre_close: Mapped[Optional[float]] = mapped_column(Float)
    pct_chg: Mapped[Optional[float]] = mapped_column(Float)
    volume: Mapped[Optional[float]] = mapped_column(Float)        # 手 (100股)
    amount: Mapped[Optional[float]] = mapped_column(Float)        # 元
    turnover: Mapped[Optional[float]] = mapped_column(Float)      # %
    pe_ttm: Mapped[Optional[float]] = mapped_column(Float)
    pb: Mapped[Optional[float]] = mapped_column(Float)
    source: Mapped[str] = mapped_column(String(16), default="baostock")


class LimitPoolDaily(Base):
    """每日涨停/炸板/跌停/昨日涨停池。"""
    __tablename__ = "limit_pool_daily"
    __table_args__ = (
        Index("ix_limit_pool_date_type", "trade_date", "pool_type"),
    )

    trade_date: Mapped[str] = mapped_column(String(10), primary_key=True)
    pool_type: Mapped[str] = mapped_column(String(16), primary_key=True)  # zt | zbgc | dt | prev_zt
    code: Mapped[str] = mapped_column(String(12), primary_key=True)
    name: Mapped[str] = mapped_column(String(64), default="")
    price: Mapped[Optional[float]] = mapped_column(Float)
    pct_chg: Mapped[Optional[float]] = mapped_column(Float)
    amount: Mapped[Optional[float]] = mapped_column(Float)                # 元
    circ_mv: Mapped[Optional[float]] = mapped_column(Float)               # 亿元
    turnover: Mapped[Optional[float]] = mapped_column(Float)              # %
    sealed_amount: Mapped[Optional[float]] = mapped_column(Float)         # 封单额(元)
    first_seal_time: Mapped[Optional[str]] = mapped_column(String(16))
    last_seal_time: Mapped[Optional[str]] = mapped_column(String(16))
    open_times: Mapped[int] = mapped_column(Integer, default=0)
    limit_days: Mapped[int] = mapped_column(Integer, default=1)
    limit_stat: Mapped[Optional[str]] = mapped_column(String(32))         # 如 "5/4"
    industry: Mapped[Optional[str]] = mapped_column(String(64))
    reason: Mapped[Optional[str]] = mapped_column(String(256))


class MarketSentimentDaily(Base):
    """每日市场情绪周期统计。"""
    __tablename__ = "market_sentiment_daily"

    trade_date: Mapped[str] = mapped_column(String(10), primary_key=True)
    total_amount: Mapped[Optional[float]] = mapped_column(Float)          # 全市场成交额(亿元)
    up_count: Mapped[int] = mapped_column(Integer, default=0)
    down_count: Mapped[int] = mapped_column(Integer, default=0)
    zt_count: Mapped[int] = mapped_column(Integer, default=0)
    dt_count: Mapped[int] = mapped_column(Integer, default=0)
    zb_count: Mapped[int] = mapped_column(Integer, default=0)
    zb_rate: Mapped[float] = mapped_column(Float, default=0.0)            # %
    max_height: Mapped[int] = mapped_column(Integer, default=0)
    max_height_stocks: Mapped[str] = mapped_column(String(256), default="")
    prev_zt_avg_pct: Mapped[Optional[float]] = mapped_column(Float)       # 昨日涨停今日平均涨跌幅(%)
    promote_1to2_rate: Mapped[Optional[float]] = mapped_column(Float)     # %
    promote_2to3_rate: Mapped[Optional[float]] = mapped_column(Float)     # %
    emotion_score: Mapped[float] = mapped_column(Float, default=50.0)     # 0-100
    emotion_stage: Mapped[str] = mapped_column(String(16), default="震荡")
    top_themes_json: Mapped[str] = mapped_column(Text, default="[]")


class ConceptDaily(Base):
    """每日行业与概念板块表现。"""
    __tablename__ = "concept_daily"
    __table_args__ = (
        Index("ix_concept_daily_date_type", "trade_date", "concept_type"),
    )

    trade_date: Mapped[str] = mapped_column(String(10), primary_key=True)
    concept_type: Mapped[str] = mapped_column(String(16), primary_key=True)  # concept | industry
    concept_name: Mapped[str] = mapped_column(String(64), primary_key=True)
    concept_code: Mapped[Optional[str]] = mapped_column(String(32))
    pct_chg: Mapped[Optional[float]] = mapped_column(Float)
    turnover: Mapped[Optional[float]] = mapped_column(Float)
    up_count: Mapped[int] = mapped_column(Integer, default=0)
    down_count: Mapped[int] = mapped_column(Integer, default=0)
    leader_name: Mapped[Optional[str]] = mapped_column(String(64))
    leader_pct: Mapped[Optional[float]] = mapped_column(Float)
    zt_count: Mapped[int] = mapped_column(Integer, default=0)


class LhbDaily(Base):
    """每日龙虎榜汇总。"""
    __tablename__ = "lhb_daily"

    trade_date: Mapped[str] = mapped_column(String(10), primary_key=True)
    code: Mapped[str] = mapped_column(String(12), primary_key=True)
    name: Mapped[str] = mapped_column(String(64), default="")
    close: Mapped[Optional[float]] = mapped_column(Float)
    pct_chg: Mapped[Optional[float]] = mapped_column(Float)
    reason: Mapped[Optional[str]] = mapped_column(String(256))
    buy_amount: Mapped[Optional[float]] = mapped_column(Float)
    sell_amount: Mapped[Optional[float]] = mapped_column(Float)
    net_amount: Mapped[Optional[float]] = mapped_column(Float)
    lhb_amount_ratio: Mapped[Optional[float]] = mapped_column(Float)
    interpretation: Mapped[Optional[str]] = mapped_column(String(256))


class SocialHotDaily(Base):
    """每日三端人气热榜聚合快照（同花顺 × 东方财富 × 雪球本周新增）。"""
    __tablename__ = "social_hot_daily"
    __table_args__ = (
        Index("ix_social_hot_date_score", "trade_date", "hot_score"),
    )

    trade_date: Mapped[str] = mapped_column(String(10), primary_key=True)
    code: Mapped[str] = mapped_column(String(12), primary_key=True)
    name: Mapped[str] = mapped_column(String(64), default="")
    ths_rank: Mapped[Optional[int]] = mapped_column(Integer)
    ths_skyrocket_rank: Mapped[Optional[int]] = mapped_column(Integer)
    ths_rank_chg: Mapped[Optional[int]] = mapped_column(Integer)
    ths_heat: Mapped[Optional[float]] = mapped_column(Float)
    em_rank: Mapped[Optional[int]] = mapped_column(Integer)
    em_up_rank: Mapped[Optional[int]] = mapped_column(Integer)
    em_rank_chg: Mapped[Optional[int]] = mapped_column(Integer)
    xq_follow_rank: Mapped[Optional[int]] = mapped_column(Integer)
    xq_tweet_rank: Mapped[Optional[int]] = mapped_column(Integer)
    xq_deal_rank: Mapped[Optional[int]] = mapped_column(Integer)
    xq_rank: Mapped[Optional[int]] = mapped_column(Integer)
    consensus_count: Mapped[int] = mapped_column(Integer, default=1)
    hot_score: Mapped[float] = mapped_column(Float, default=0.0)
    is_new_surge: Mapped[bool] = mapped_column(Boolean, default=False)
    consecutive_top_days: Mapped[int] = mapped_column(Integer, default=1)
    tags_json: Mapped[str] = mapped_column(Text, default="[]")
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.now, onupdate=datetime.now)


class PoolPick(Base):
    """每日选股池记录（双引擎共享，同时作为未来早盘推送数据源）。"""
    __tablename__ = "pool_picks"
    __table_args__ = (
        UniqueConstraint("trade_date", "engine", "strategy_code", "code", name="uq_pool_pick"),
        Index("ix_pool_picks_date_engine", "trade_date", "engine"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    trade_date: Mapped[str] = mapped_column(String(10), index=True)
    engine: Mapped[str] = mapped_column(String(16), index=True)            # short_term | swing
    strategy_code: Mapped[str] = mapped_column(String(48), index=True)
    strategy_name: Mapped[str] = mapped_column(String(64))
    code: Mapped[str] = mapped_column(String(12), index=True)
    name: Mapped[str] = mapped_column(String(64), default="")
    board: Mapped[str] = mapped_column(String(16), default="MAIN")
    industry: Mapped[Optional[str]] = mapped_column(String(64))
    close: Mapped[Optional[float]] = mapped_column(Float)
    pct_chg: Mapped[Optional[float]] = mapped_column(Float)
    score: Mapped[float] = mapped_column(Float, default=0.0)
    priority: Mapped[str] = mapped_column(String(16), default="MEDIUM")    # HIGH | MEDIUM | WATCH
    tags_json: Mapped[str] = mapped_column(Text, default="[]")
    risk_tags_json: Mapped[str] = mapped_column(Text, default="[]")
    reason: Mapped[str] = mapped_column(Text, default="")
    metrics_json: Mapped[str] = mapped_column(Text, default="{}")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.now)


class PoolPerformance(Base):
    """历史选股池后续表现追踪。"""
    __tablename__ = "pool_performance"

    pick_id: Mapped[int] = mapped_column(Integer, ForeignKey("pool_picks.id", ondelete="CASCADE"), primary_key=True)
    trade_date: Mapped[str] = mapped_column(String(10), index=True)
    engine: Mapped[str] = mapped_column(String(16), index=True)
    strategy_code: Mapped[str] = mapped_column(String(48), index=True)
    code: Mapped[str] = mapped_column(String(12), index=True)
    entry_close: Mapped[float] = mapped_column(Float)
    t1_open_pct: Mapped[Optional[float]] = mapped_column(Float)
    t1_high_pct: Mapped[Optional[float]] = mapped_column(Float)
    t1_close_pct: Mapped[Optional[float]] = mapped_column(Float)
    t1_promoted: Mapped[Optional[bool]] = mapped_column(Boolean)
    t3_close_pct: Mapped[Optional[float]] = mapped_column(Float)
    t5_close_pct: Mapped[Optional[float]] = mapped_column(Float)
    t10_close_pct: Mapped[Optional[float]] = mapped_column(Float)
    max_gain_5d: Mapped[Optional[float]] = mapped_column(Float)
    max_drawdown_5d: Mapped[Optional[float]] = mapped_column(Float)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.now, onupdate=datetime.now)


class StrategyConfig(Base):
    __tablename__ = "strategy_configs"

    key: Mapped[str] = mapped_column(String(64), primary_key=True)
    value_json: Mapped[str] = mapped_column(Text, default="{}")
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.now, onupdate=datetime.now)


class SyncLog(Base):
    __tablename__ = "sync_logs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    task_type: Mapped[str] = mapped_column(String(32), index=True)
    status: Mapped[str] = mapped_column(String(16), default="running")     # running | success | partial | failed
    started_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.now)
    finished_at: Mapped[Optional[datetime]] = mapped_column(DateTime)
    progress: Mapped[int] = mapped_column(Integer, default=0)
    message: Mapped[str] = mapped_column(Text, default="")
    detail_json: Mapped[str] = mapped_column(Text, default="{}")
