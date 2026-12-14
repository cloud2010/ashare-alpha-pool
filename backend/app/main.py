from contextlib import asynccontextmanager
from datetime import date
import logging
from pathlib import Path

from apscheduler.schedulers.background import BackgroundScheduler
from apscheduler.triggers.cron import CronTrigger
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from app.api import overview, performance, pool, stocks, strategies, sync
from app.db import init_db, session_scope
from app.models import TradeCalendar
from app.services.sync_service import sync_manager

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
logger = logging.getLogger(__name__)

scheduler = BackgroundScheduler(timezone="Asia/Shanghai")


def _scheduled_post_market_sync() -> None:
    """交易日盘后自动执行同花顺实时 API 增量 + 短线情绪池 + 15策略选股。"""
    today_str = date.today().isoformat()
    with session_scope() as db:
        cal = db.get(TradeCalendar, today_str)
        if cal and not cal.is_open:
            logger.info("Scheduled sync skipped: %s is non-trading day", today_str)
            return
    src = "ths" if sync_manager.ths_provider.is_configured() else "akshare"
    logger.info("Triggering scheduled post-market sync (%s) for %s", src, today_str)
    sync_manager.start_daily_sync_async(trade_date=None, recent_sentiment_days=2, source=src)


@asynccontextmanager
async def lifespan(_app: FastAPI):
    init_db()
    # 工作日 17:15 自动拉取盘后增量、涨停池、龙虎榜并重算选股池（龙虎榜通常在 16:40~17:10 出全）
    scheduler.add_job(
        _scheduled_post_market_sync,
        CronTrigger(day_of_week="mon-fri", hour=17, minute=15),
        id="post_market_daily_sync",
        replace_existing=True,
    )
    scheduler.start()
    logger.info("AShare Pool API & Scheduler started.")
    try:
        yield
    finally:
        scheduler.shutdown(wait=False)


app = FastAPI(
    title="A股短线连板 & 波段趋势选股池",
    version="0.1.0",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(overview.router)
app.include_router(pool.router)
app.include_router(stocks.router)
app.include_router(strategies.router)
app.include_router(performance.router)
app.include_router(sync.router)


@app.get("/api/health")
def health():
    return {"status": "ok"}


# 若前端已构建至 frontend/dist，则直接同端口托管单页应用
FRONTEND_DIST = Path(__file__).resolve().parent.parent.parent / "frontend" / "dist"
if FRONTEND_DIST.exists():
    assets_dir = FRONTEND_DIST / "assets"
    if assets_dir.exists():
        app.mount("/assets", StaticFiles(directory=str(assets_dir)), name="assets")

    @app.get("/{full_path:path}")
    def serve_spa(full_path: str):
        candidate = FRONTEND_DIST / full_path
        if full_path and candidate.is_file():
            return FileResponse(str(candidate))
        return FileResponse(str(FRONTEND_DIST / "index.html"))
