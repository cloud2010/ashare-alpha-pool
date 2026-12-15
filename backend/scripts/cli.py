"""命令行数据同步与选股工具，方便脱离 Web 手动执行或定时脚本调用。"""
import argparse
import json
import logging
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(name)s: %(message)s")

from app.db import init_db, session_scope
from app.services.pool_service import evaluate_all_performance, run_all_engines
from app.services.sync_service import sync_manager


def main():
    parser = argparse.ArgumentParser(description="A股选股池 CLI 工具")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_daily = sub.add_parser("daily", help="拉取实时/盘后增量 + 近N日短线情绪/连板/龙虎榜/三端热榜并运行17策略")
    p_daily.add_argument("--date", default=None, help="指定交易日 YYYY-MM-DD（默认最新交易日）")
    p_daily.add_argument("--days", type=int, default=5, help="同步近 N 个交易日涨停情绪池与龙虎榜")
    p_daily.add_argument("--source", choices=["ths", "akshare"], default="ths", help="数据源：ths(同花顺实时API) 或 akshare")

    p_back = sub.add_parser("backfill", help="回补近 N 年前复权日线（默认同花顺批量前复权API）")
    p_back.add_argument("--years", type=float, default=2.0, help="回补年数（默认 2 年）")
    p_back.add_argument("--limit", type=int, default=0, help="限制回补股票数（0 表示全市场）")
    p_back.add_argument("--mode", choices=["ths", "fast", "baostock"], default="ths", help="回补源模式：ths / fast / baostock")
    p_back.add_argument("--no-resume", action="store_true", help="强制全量重拉，不跳过已落库股票")

    p_run = sub.add_parser("run", help="仅使用本地已落库数据重算双引擎选股池与历史胜率")
    p_run.add_argument("--date", default=None, help="指定交易日 YYYY-MM-DD")

    p_hot = sub.add_parser("hot", help="仅同步同花顺×东财×雪球(可选)三端人气热榜并重算选股池")
    p_hot.add_argument("--date", default=None, help="指定交易日 YYYY-MM-DD")
    p_hot.add_argument("--period", choices=["hour", "day"], default="day", help="同花顺热榜周期：hour 或 day")
    p_hot.add_argument("--hist-days", type=int, default=4, help="回补近 N 个历史交易日同花顺热榜(用于连续霸榜判定)")

    args = parser.parse_args()
    init_db()

    if args.cmd == "daily":
        if args.source == "ths" and sync_manager.ths_provider.is_configured():
            res = sync_manager.run_daily_sync_ths(
                trade_date=args.date,
                recent_sentiment_days=args.days,
                run_engines=True,
            )
        else:
            res = sync_manager.run_daily_sync_akshare(
                trade_date=args.date,
                recent_sentiment_days=args.days,
                run_engines=True,
            )
        print(json.dumps(res, ensure_ascii=False, indent=2))
    elif args.cmd == "backfill":
        res = sync_manager.run_backfill_baostock(
            years=args.years,
            limit_stocks=args.limit if args.limit > 0 else None,
            resume=not args.no_resume,
            run_engines_after=True,
            provider_mode=args.mode,
        )
        print(json.dumps(res, ensure_ascii=False, indent=2))
    elif args.cmd == "run":
        with session_scope() as db:
            d = args.date or sync_manager.get_latest_open_trade_date(db)
            res = run_all_engines(db, d)
            perf = evaluate_all_performance(db)
            print(json.dumps({"engines": res, "performance": perf}, ensure_ascii=False, indent=2))
    elif args.cmd == "hot":
        with session_scope() as db:
            d = args.date or sync_manager.get_latest_open_trade_date(db, include_today_before_close=False)
            recent = sync_manager.get_recent_open_dates(db, d, n=max(1, args.hist_days + 1))
            hist_dates = [x for x in recent if x < d]
            hot_res = sync_manager.sync_social_hot(db, d, period=args.period, historical_dates=hist_dates)
            eng_res = run_all_engines(db, d)
            perf = evaluate_all_performance(db)
            print(json.dumps({"social_hot": hot_res, "engines": eng_res, "performance": perf}, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
