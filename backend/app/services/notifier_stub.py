"""
早盘推送预留接口（Phase 4 接入企业微信 / WxPusher / 飞书 / 钉钉时直接实现此模块）。
"""
from abc import ABC, abstractmethod
from typing import Any, Dict, List


class BaseNotifier(ABC):
    @abstractmethod
    def send_morning_pool(self, trade_date: str, summary: Dict[str, Any], picks: List[Dict[str, Any]]) -> bool:
        ...


def format_morning_markdown(trade_date: str, summary: Dict[str, Any], picks: List[Dict[str, Any]]) -> str:
    """生成适合手机阅读的早盘股票池 Markdown 简报（供后续推送直接复用）。"""
    lines = [
        f"## A股选股池早报（基于 {trade_date} 盘后数据）",
        f"- 市场情绪：{summary.get('emotion_stage', '-')}（温度 {summary.get('emotion_score', '-')}）"
        f" | 涨停 {summary.get('zt_count', 0)} / 跌停 {summary.get('dt_count', 0)} / 炸板率 {summary.get('zb_rate', 0)}%",
    ]
    st_picks = [p for p in picks if p.get("engine") == "short_term"][:8]
    sw_picks = [p for p in picks if p.get("engine") == "swing"][:8]
    if st_picks:
        lines.append("\n### 一、短线题材 / 连板池")
        for p in st_picks:
            lines.append(f"- **{p['code']} {p['name']}**（{p['strategy_name']} | 评分 {p['score']}）：{p['reason']}")
    if sw_picks:
        lines.append("\n### 二、波段趋势突破池")
        for p in sw_picks:
            lines.append(f"- **{p['code']} {p['name']}**（{p['strategy_name']} | 评分 {p['score']}）：{p['reason']}")
    lines.append("\n> 数据仅供参考，不构成投资建议。")
    return "\n".join(lines)
