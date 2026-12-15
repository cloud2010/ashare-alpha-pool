import json
from typing import Any, Dict, Optional
from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy import desc, func, select
from sqlalchemy.orm import Session

from app.db import get_db
from app.models import DailyBar, LimitPoolDaily, MarketSentimentDaily, SocialHotDaily, Stock, SyncLog
from app.services.sync_service import sync_manager

router = APIRouter(prefix="/api/sync", tags=["sync"])


class DailySyncRequest(BaseModel):
    trade_date: Optional[str] = None
    recent_sentiment_days: int = Field(default=5, ge=1, le=15)
    source: str = Field(default="ths")


class BackfillRequest(BaseModel):
    years: float = Field(default=2.0, ge=0.5, le=5.0)
    limit_stocks: Optional[int] = Field(default=300, ge=10, le=6000)
    resume: bool = True
    provider_mode: str = Field(default="ths")


@router.get("/status")
def get_sync_status(db: Session = Depends(get_db)) -> Dict[str, Any]:
    logs = db.scalars(select(SyncLog).order_by(desc(SyncLog.id)).limit(20)).all()
    log_items = [
        {
            "id": l.id,
            "task_type": l.task_type,
            "status": l.status,
            "progress": l.progress,
            "message": l.message,
            "started_at": l.started_at.isoformat(timespec="seconds") if l.started_at else None,
            "finished_at": l.finished_at.isoformat(timespec="seconds") if l.finished_at else None,
            "detail": json.loads(l.detail_json or "{}"),
        }
        for l in logs
    ]
    coverage = {
        "total_stocks": db.scalar(select(func.count(Stock.code))) or 0,
        "stocks_with_bars": db.scalar(select(func.count(func.distinct(DailyBar.code)))) or 0,
        "total_daily_bars": db.scalar(select(func.count(DailyBar.code))) or 0,
        "latest_bar_date": db.scalar(select(func.max(DailyBar.trade_date))),
        "oldest_bar_date": db.scalar(select(func.min(DailyBar.trade_date))),
        "sentiment_days": db.scalar(select(func.count(MarketSentimentDaily.trade_date))) or 0,
        "limit_pool_rows": db.scalar(select(func.count(LimitPoolDaily.code))) or 0,
        "social_hot_rows": db.scalar(select(func.count(SocialHotDaily.code))) or 0,
    }
    return {
        "live": sync_manager.get_live_status(),
        "data_source": sync_manager.get_source_info(),
        "coverage": coverage,
        "logs": log_items,
    }


@router.post("/daily")
def start_daily_sync(req: DailySyncRequest) -> Dict[str, Any]:
    return sync_manager.start_daily_sync_async(
        trade_date=req.trade_date,
        recent_sentiment_days=req.recent_sentiment_days,
        source=req.source,
    )


@router.post("/backfill")
def start_backfill(req: BackfillRequest) -> Dict[str, Any]:
    return sync_manager.start_backfill_async(
        years=req.years,
        limit_stocks=req.limit_stocks,
        resume=req.resume,
        provider_mode=req.provider_mode,
    )
