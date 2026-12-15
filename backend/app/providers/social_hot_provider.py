"""
多端人气热榜聚合提供者（同花顺 × 东方财富 × 雪球本周新增）。

设计原则：
1. 同花顺：优先走官方 Fuyao 实时 API（hot-stock-list + skyrocket-list，支持 hour/day 双周期与历史回溯）；
   未配置 Key 时自动回退同花顺公开热榜接口（dq.10jqka.com.cn）。
2. 东方财富：直连 emappdata.eastmoney.com（人气总榜 getAllCurrentList + 飙升榜 getAllHisRcList），
   完全绕开易限流的 push2 行情接口，~0.2 秒拿全量 100+100 条与较昨日飙升位数。
3. 雪球（合规可选）：仅当用户在 ~/env / .env / 环境变量中配置自有登录态 XQ_A_TOKEN 或 XUEQIU_COOKIE 时，
   拉取「本周新增」关注/讨论/交易三榜（剔除茅台/平安等存量僵尸榜）；未配置时自动跳过并按同花顺×东财双端权重归一化，
   绝不尝试绕过任何人机验证。
"""
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
import logging
import math
from typing import Any, Dict, List, Optional
import requests

from app.config import load_xueqiu_cookie
from app.providers.base import is_valid_ashare_code, safe_float, safe_int
from app.providers.ths_provider import ThsFuyaoProvider

logger = logging.getLogger(__name__)

_UA_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
    ),
    "Accept": "application/json, text/plain, */*",
}


def _strip_code_prefix(raw: Any) -> str:
    s = str(raw or "").strip().upper()
    for pfx in ("SH", "SZ", "BJ", "SH.", "SZ.", "BJ."):
        if s.startswith(pfx):
            s = s[len(pfx):]
            break
    if "." in s:
        s = s.split(".", 1)[0]
    return s.zfill(6) if s.isdigit() else ""


def rank_to_score(rank: Optional[int]) -> float:
    """非线性指数衰减排名分：第1名=100，第10名≈77.7，第30名≈44.4，第60名≈19.2，第100名≈6.3。"""
    if rank is None or rank <= 0:
        return 0.0
    return 100.0 * math.exp(-0.028 * (rank - 1))


class SocialHotProvider:
    def __init__(self, ths_provider: Optional[ThsFuyaoProvider] = None) -> None:
        self.ths_provider = ths_provider or ThsFuyaoProvider()

    @staticmethod
    def _post_json_fast(
        url: str,
        payload: Dict[str, Any],
        headers: Optional[Dict[str, str]] = None,
        timeout: tuple = (3.5, 5.5),
    ) -> Dict[str, Any]:
        """国内行情接口优先真正直连（trust_env=False 跳过 Windows 系统代理避免绕路超时），异常时回退默认代理。"""
        hdrs = {**_UA_HEADERS, **(headers or {})}
        last_exc: Optional[Exception] = None
        for trust_env in (False, True):
            try:
                with requests.Session() as sess:
                    sess.trust_env = trust_env
                    r = sess.post(url, json=payload, headers=hdrs, timeout=timeout)
                    r.raise_for_status()
                    return r.json()
            except Exception as exc:
                last_exc = exc
        raise last_exc or RuntimeError(f"POST {url} failed")

    @staticmethod
    def _get_fast(
        url: str,
        params: Optional[Dict[str, Any]] = None,
        headers: Optional[Dict[str, str]] = None,
        timeout: tuple = (3.5, 5.5),
    ) -> requests.Response:
        hdrs = {**_UA_HEADERS, **(headers or {})}
        last_exc: Optional[Exception] = None
        for trust_env in (False, True):
            try:
                with requests.Session() as sess:
                    sess.trust_env = trust_env
                    r = sess.get(url, params=params, headers=hdrs, timeout=timeout)
                    r.raise_for_status()
                    return r
            except Exception as exc:
                last_exc = exc
        raise last_exc or RuntimeError(f"GET {url} failed")

    @staticmethod
    def get_xueqiu_status() -> Dict[str, Any]:
        cookie, src = load_xueqiu_cookie()
        return {
            "configured": bool(cookie),
            "source": src,
            "note": (
                f"已加载雪球登录态 ({src})"
                if cookie
                else "未配置 XQ_A_TOKEN / XUEQIU_COOKIE（可选，配置至 ~/env 即启用雪球第三端）"
            ),
        }

    # ------------------------------------------------------------------
    # 1. 同花顺热榜 + 飙升榜（Fuyao 官方优先，公开接口兜底）
    # ------------------------------------------------------------------
    def _fetch_ths(self, period: str = "day") -> Dict[str, Any]:
        p = "hour" if period == "hour" else "day"
        hot_map: Dict[str, Dict[str, Any]] = {}
        sky_map: Dict[str, Dict[str, Any]] = {}
        source = "none"
        error_msg: Optional[str] = None

        if self.ths_provider.is_configured():
            try:
                with ThreadPoolExecutor(max_workers=2) as tp:
                    f1 = tp.submit(self.ths_provider.fetch_hot_stock_list, p, 100)
                    f2 = tp.submit(self.ths_provider.fetch_skyrocket_list, p, 100)
                    hot_list = f1.result()
                    sky_list = f2.result()
                for it in hot_list:
                    hot_map[it["code"]] = it
                for it in sky_list:
                    sky_map[it["code"]] = it
                if hot_map or sky_map:
                    source = "fuyao_api"
            except Exception as exc:
                error_msg = str(exc)
                logger.warning("THS Fuyao hot list (%s) failed, falling back to public list: %s", p, exc)

        # 兜底或未配置 Key 时走同花顺公开热榜接口
        if not hot_map:
            try:
                url = (
                    "https://dq.10jqka.com.cn/fuyao/hot_list_data/out/hot_list/v1/stock"
                    f"?stock_type=a&type={p}&list_type=normal"
                )
                resp = self._get_fast(url, headers={"Referer": "https://eq.10jqka.com.cn/"}, timeout=(3.5, 6.0))
                j = resp.json()
                stock_list = (j.get("data") or {}).get("stock_list") or []
                for idx, it in enumerate(stock_list, start=1):
                    code = _strip_code_prefix(it.get("code"))
                    if not is_valid_ashare_code(code):
                        continue
                    tag_obj = it.get("tag") or {}
                    concepts = tag_obj.get("concept_tag") or []
                    pop_tag = tag_obj.get("popularity_tag")
                    hot_map[code] = {
                        "code": code,
                        "name": str(it.get("name") or "").strip(),
                        "rank": safe_int(it.get("order"), idx),
                        "heat": safe_float(it.get("rate")),
                        "rank_change": safe_int(it.get("hot_rank_chg")) if it.get("hot_rank_chg") is not None else None,
                        "concepts": concepts[:3] if isinstance(concepts, list) else [],
                        "popularity_tag": pop_tag,
                    }
                if hot_map:
                    source = "ths_public"
            except Exception as exc:
                error_msg = str(exc)
                logger.warning("THS public hot list failed: %s", exc)

        return {
            "active": bool(hot_map or sky_map),
            "source": source,
            "hot_count": len(hot_map),
            "skyrocket_count": len(sky_map),
            "hot": hot_map,
            "skyrocket": sky_map,
            "note": error_msg,
        }

    # ------------------------------------------------------------------
    # 2. 东方财富人气总榜 + 飙升榜（直连 emappdata，无 push2 限流）
    # ------------------------------------------------------------------
    def _fetch_eastmoney(self) -> Dict[str, Any]:
        hot_map: Dict[str, Dict[str, Any]] = {}
        up_map: Dict[str, Dict[str, Any]] = {}
        error_msg: Optional[str] = None
        payload = {
            "appId": "appId01",
            "globalId": "786e4c21-70dc-435a-93bb-38",
            "marketType": "",
            "pageNo": 1,
            "pageSize": 100,
        }

        em_headers = {
            "Origin": "https://guba.eastmoney.com",
            "Referer": "https://guba.eastmoney.com/rank/",
        }

        def _get_cur():
            return self._post_json_fast(
                "https://emappdata.eastmoney.com/stockrank/getAllCurrentList",
                payload,
                headers=em_headers,
                timeout=(3.5, 5.5),
            )

        def _get_up():
            return self._post_json_fast(
                "https://emappdata.eastmoney.com/stockrank/getAllHisRcList",
                payload,
                headers=em_headers,
                timeout=(3.5, 5.5),
            )

        with ThreadPoolExecutor(max_workers=2) as ep:
            f_cur = ep.submit(_get_cur)
            f_up = ep.submit(_get_up)
            try:
                for it in (f_cur.result().get("data") or []):
                    code = _strip_code_prefix(it.get("sc"))
                    if not is_valid_ashare_code(code):
                        continue
                    hot_map[code] = {
                        "code": code,
                        "rank": safe_int(it.get("rk"), 0),
                        "rank_change": safe_int(it.get("hisRc")) if it.get("hisRc") is not None else None,
                        "recent_change": safe_int(it.get("rc")) if it.get("rc") is not None else None,
                    }
            except Exception as exc:
                error_msg = str(exc)
                logger.warning("EastMoney current hot rank failed: %s", exc)

            try:
                for it in (f_up.result().get("data") or []):
                    code = _strip_code_prefix(it.get("sc"))
                    if not is_valid_ashare_code(code):
                        continue
                    up_map[code] = {
                        "code": code,
                        "up_rank": safe_int(it.get("hrcrk"), 0),
                        "total_rank": safe_int(it.get("rk"), 0),
                        "rank_change": safe_int(it.get("hrc"), 0),
                    }
            except Exception as exc:
                if not error_msg:
                    error_msg = str(exc)
                logger.warning("EastMoney up hot rank failed: %s", exc)

        return {
            "active": bool(hot_map or up_map),
            "source": "emappdata" if (hot_map or up_map) else "none",
            "hot_count": len(hot_map),
            "up_count": len(up_map),
            "hot": hot_map,
            "up": up_map,
            "note": error_msg,
        }

    # ------------------------------------------------------------------
    # 3. 雪球本周新增三榜（仅在用户自行配置 XQ_A_TOKEN / XUEQIU_COOKIE 时调用）
    # ------------------------------------------------------------------
    def _fetch_xueqiu(self) -> Dict[str, Any]:
        cookie, src = load_xueqiu_cookie()
        if not cookie:
            return {
                "configured": False,
                "active": False,
                "source": None,
                "count": 0,
                "items": {},
                "note": "未配置 XQ_A_TOKEN / XUEQIU_COOKIE（已自动以同花顺×东财双端权重归一化）",
            }

        xq_items: Dict[str, Dict[str, Any]] = {}
        headers = {
            **_UA_HEADERS,
            "Cookie": cookie,
            "Referer": "https://xueqiu.com/hq",
        }
        dims = (
            ("follow7d", "follow_rank"),
            ("tweet7d", "tweet_rank"),
            ("deal7d", "deal_rank"),
        )
        blocked_or_expired = False

        for order_by, field_name in dims:
            try:
                resp = self._get_fast(
                    "https://xueqiu.com/service/v5/stock/screener/screen",
                    params={
                        "category": "CN",
                        "size": "100",
                        "order": "desc",
                        "order_by": order_by,
                        "only_count": "0",
                        "page": "1",
                    },
                    headers=headers,
                    timeout=(4.0, 6.0),
                )
                ct = (resp.headers.get("Content-Type") or "").lower()
                if "json" not in ct and not resp.text.lstrip().startswith("{"):
                    blocked_or_expired = True
                    continue
                payload = resp.json()
                lst = (payload.get("data") or {}).get("list") or []
                for idx, row in enumerate(lst, start=1):
                    code = _strip_code_prefix(row.get("symbol"))
                    if not is_valid_ashare_code(code):
                        continue
                    rec = xq_items.setdefault(code, {"code": code, "name": str(row.get("name") or "").strip()})
                    if not rec["name"] and row.get("name"):
                        rec["name"] = str(row["name"]).strip()
                    rec[field_name] = idx
            except Exception as exc:
                logger.warning("Xueqiu %s fetch failed: %s", order_by, exc)

        active = len(xq_items) > 0
        note = (
            f"雪球本周新增已接入 ({src}，覆盖 {len(xq_items)} 股)"
            if active
            else (
                f"雪球 Cookie ({src}) 已过期或触发验证，请在浏览器重新登录后更新 ~/env 中的 XQ_A_TOKEN"
                if blocked_or_expired
                else f"雪球接口暂未返回数据 ({src})"
            )
        )
        return {
            "configured": True,
            "active": active,
            "source": src,
            "count": len(xq_items),
            "items": xq_items,
            "note": note,
        }

    # ------------------------------------------------------------------
    # 4. 三端聚合、动态权重归一化与综合人气分计算
    # ------------------------------------------------------------------
    def fetch_live_hot_bundle(self, period: str = "hour") -> Dict[str, Any]:
        p = "hour" if period == "hour" else "day"
        with ThreadPoolExecutor(max_workers=3) as pool:
            f_ths = pool.submit(self._fetch_ths, p)
            f_em = pool.submit(self._fetch_eastmoney)
            f_xq = pool.submit(self._fetch_xueqiu)
            ths_res = f_ths.result()
            em_res = f_em.result()
            xq_res = f_xq.result()

        active_weights: Dict[str, float] = {}
        if ths_res["active"]:
            active_weights["ths"] = 0.40
        if em_res["active"]:
            active_weights["em"] = 0.35
        if xq_res["active"]:
            active_weights["xq"] = 0.25

        w_sum = sum(active_weights.values()) or 1.0
        norm_w = {k: v / w_sum for k, v in active_weights.items()}

        all_codes = (
            set(ths_res["hot"].keys())
            | set(ths_res["skyrocket"].keys())
            | set(em_res["hot"].keys())
            | set(em_res["up"].keys())
            | set(xq_res["items"].keys())
        )

        merged: List[Dict[str, Any]] = []
        for code in all_codes:
            t_hot = ths_res["hot"].get(code)
            t_sky = ths_res["skyrocket"].get(code)
            e_hot = em_res["hot"].get(code)
            e_up = em_res["up"].get(code)
            xq = xq_res["items"].get(code)

            ths_rank = t_hot["rank"] if t_hot and t_hot.get("rank") else None
            ths_sky_rank = t_sky["rank"] if t_sky and t_sky.get("rank") else None
            ths_rank_chg = (
                t_hot.get("rank_change")
                if (t_hot and t_hot.get("rank_change") is not None)
                else (t_sky.get("rank_change") if t_sky else None)
            )
            ths_heat = (
                t_hot.get("heat")
                if (t_hot and t_hot.get("heat") is not None)
                else (t_sky.get("heat") if t_sky else None)
            )

            em_rank = e_hot["rank"] if e_hot and e_hot.get("rank") else None
            em_up_rank = e_up["up_rank"] if e_up and e_up.get("up_rank") else None
            em_rank_chg = (
                e_up.get("rank_change")
                if (e_up and e_up.get("rank_change") is not None)
                else (e_hot.get("rank_change") if e_hot else None)
            )

            xq_follow = xq.get("follow_rank") if xq else None
            xq_tweet = xq.get("tweet_rank") if xq else None
            xq_deal = xq.get("deal_rank") if xq else None
            xq_ranks = [r for r in (xq_follow, xq_tweet, xq_deal) if r]
            xq_rank = min(xq_ranks) if xq_ranks else None

            # 分平台子分（0~100）
            ths_score = max(
                rank_to_score(ths_rank),
                0.88 * rank_to_score(ths_sky_rank),
            )
            if ths_rank and ths_sky_rank:
                ths_score = min(100.0, ths_score + 6.0)

            em_score = max(
                rank_to_score(em_rank),
                0.88 * rank_to_score(em_up_rank),
            )
            if em_rank and em_up_rank:
                em_score = min(100.0, em_score + 6.0)

            xq_score = 0.0
            if xq:
                xq_score = min(
                    100.0,
                    0.45 * rank_to_score(xq_follow)
                    + 0.35 * rank_to_score(xq_tweet)
                    + 0.20 * rank_to_score(xq_deal)
                    + (8.0 if len(xq_ranks) >= 2 else 0.0),
                )
                # 若仅命中单一雪球子榜，避免分母过小被严重压低
                if len(xq_ranks) == 1:
                    xq_score = max(xq_score, 0.78 * rank_to_score(xq_ranks[0]))

            has_ths = bool(ths_rank or ths_sky_rank)
            has_em = bool(em_rank or em_up_rank)
            has_xq = bool(xq_rank)
            consensus_count = int(has_ths) + int(has_em) + int(has_xq)

            is_new_surge = bool(
                (ths_sky_rank is not None and ths_sky_rank <= 40)
                or (em_up_rank is not None and em_up_rank <= 40)
                or (em_rank_chg is not None and em_rank_chg >= 30)
                or (ths_rank_chg is not None and ths_rank_chg >= 20)
            )

            base_score = (
                norm_w.get("ths", 0.0) * ths_score
                + norm_w.get("em", 0.0) * em_score
                + norm_w.get("xq", 0.0) * xq_score
            )
            consensus_bonus = 16.0 if consensus_count >= 3 else (9.0 if consensus_count == 2 else 0.0)
            surge_bonus = 6.0 if is_new_surge else 0.0
            hot_score = round(min(99.5, base_score + consensus_bonus + surge_bonus), 1)

            name = (
                (t_hot.get("name") if t_hot else "")
                or (t_sky.get("name") if t_sky else "")
                or (xq.get("name") if xq else "")
                or code
            )

            tags: List[str] = []
            if ths_rank:
                tags.append(f"同花顺#{ths_rank}")
            if ths_sky_rank:
                tags.append(f"同花顺飙升#{ths_sky_rank}")
            if em_rank:
                chg_txt = f"(↑{em_rank_chg})" if (em_rank_chg is not None and em_rank_chg > 0) else ""
                tags.append(f"东财#{em_rank}{chg_txt}")
            elif em_up_rank:
                chg_txt = f"(↑{em_rank_chg})" if (em_rank_chg is not None and em_rank_chg > 0) else ""
                tags.append(f"东财飙升#{em_up_rank}{chg_txt}")
            if xq_rank:
                tags.append(f"雪球新#{xq_rank}")

            merged.append({
                "code": code,
                "name": name,
                "ths_rank": ths_rank,
                "ths_skyrocket_rank": ths_sky_rank,
                "ths_rank_chg": ths_rank_chg,
                "ths_heat": ths_heat,
                "em_rank": em_rank,
                "em_up_rank": em_up_rank,
                "em_rank_chg": em_rank_chg,
                "xq_follow_rank": xq_follow,
                "xq_tweet_rank": xq_tweet,
                "xq_deal_rank": xq_deal,
                "xq_rank": xq_rank,
                "consensus_count": consensus_count,
                "hot_score": hot_score,
                "is_new_surge": is_new_surge,
                "tags": tags,
            })

        merged.sort(key=lambda x: (x["consensus_count"], x["hot_score"]), reverse=True)

        return {
            "fetched_at": datetime.now().isoformat(timespec="seconds"),
            "period": p,
            "active_platform_count": len(active_weights),
            "weights": {k: round(v, 3) for k, v in norm_w.items()},
            "platforms": {
                "ths": {
                    "active": ths_res["active"],
                    "source": ths_res["source"],
                    "hot_count": ths_res["hot_count"],
                    "skyrocket_count": ths_res["skyrocket_count"],
                    "note": ths_res["note"],
                },
                "em": {
                    "active": em_res["active"],
                    "source": em_res["source"],
                    "hot_count": em_res["hot_count"],
                    "up_count": em_res["up_count"],
                    "note": em_res["note"],
                },
                "xq": {
                    "configured": xq_res["configured"],
                    "active": xq_res["active"],
                    "source": xq_res["source"],
                    "count": xq_res["count"],
                    "note": xq_res["note"],
                },
            },
            "items": merged,
        }
