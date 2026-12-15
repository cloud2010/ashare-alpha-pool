import os
from pathlib import Path
from typing import Optional, Tuple

BASE_DIR = Path(__file__).resolve().parent.parent
PROJECT_ROOT = BASE_DIR.parent
DATA_DIR = BASE_DIR / "data"
DATA_DIR.mkdir(parents=True, exist_ok=True)
DB_PATH = DATA_DIR / "ashare_pool.db"
DATABASE_URL = f"sqlite:///{DB_PATH.as_posix()}"

THS_BASE_URL = os.environ.get("THS_BASE_URL", "https://fuyao.aicubes.cn").rstrip("/")


def load_ths_api_key() -> Tuple[Optional[str], Optional[str]]:
    """
    安全读取同花顺实时 API Key（THS_API_KEY / HITHINK_FINANCE_API_KEY）。
    查找顺序：环境变量 -> 项目 .env -> 用户主目录 ~/env / ~/.env（Windows 即 C:\\Users\\<用户名>\\env）。
    返回值：(api_key, source_label)，绝不在日志或接口中回显密钥明文。
    """
    for env_name in ("THS_API_KEY", "HITHINK_FINANCE_API_KEY"):
        val = os.environ.get(env_name, "").strip()
        if val:
            return val, f"env:{env_name}"

    candidates = [
        (PROJECT_ROOT / ".env", ".env"),
        (Path.home() / "env", "~/env"),
        (Path.home() / ".env", "~/.env"),
    ]
    seen = set()
    for p, label in candidates:
        try:
            key_path = str(p.resolve())
        except Exception:
            key_path = str(p)
        if key_path in seen:
            continue
        seen.add(key_path)
        if not p.is_file():
            continue
        try:
            content = p.read_text(encoding="utf-8", errors="ignore")
        except Exception:
            continue
        for raw in content.splitlines():
            line = raw.strip()
            if not line or line.startswith("#"):
                continue
            if line.startswith("export "):
                line = line[7:].strip()
            if "=" not in line:
                continue
            k, v = line.split("=", 1)
            if k.strip() in ("THS_API_KEY", "HITHINK_FINANCE_API_KEY"):
                val = v.strip().strip('"').strip("'")
                if val:
                    return val, label
    return None, None


def load_xueqiu_cookie() -> Tuple[Optional[str], Optional[str]]:
    """
    安全读取可选的雪球登录态 Cookie（XUEQIU_COOKIE / XQ_A_TOKEN）。
    查找顺序：环境变量 -> 项目 .env -> 用户主目录 ~/env / ~/.env。
    返回值：(cookie_header, source_label)，绝不在日志或接口中回显明文。
    """
    for env_name in ("XUEQIU_COOKIE", "XQ_A_TOKEN"):
        val = os.environ.get(env_name, "").strip()
        if val:
            cookie = val if "=" in val else f"xq_a_token={val}"
            return cookie, f"env:{env_name}"

    candidates = [
        (PROJECT_ROOT / ".env", ".env"),
        (Path.home() / "env", "~/env"),
        (Path.home() / ".env", "~/.env"),
    ]
    seen = set()
    for p, label in candidates:
        try:
            key_path = str(p.resolve())
        except Exception:
            key_path = str(p)
        if key_path in seen:
            continue
        seen.add(key_path)
        if not p.is_file():
            continue
        try:
            content = p.read_text(encoding="utf-8", errors="ignore")
        except Exception:
            continue
        for raw in content.splitlines():
            line = raw.strip()
            if not line or line.startswith("#"):
                continue
            if line.startswith("export "):
                line = line[7:].strip()
            if "=" not in line:
                continue
            k, v = line.split("=", 1)
            k_clean = k.strip()
            if k_clean in ("XUEQIU_COOKIE", "XQ_A_TOKEN"):
                val = v.strip().strip('"').strip("'")
                if val:
                    cookie = val if "=" in val else f"xq_a_token={val}"
                    return cookie, label
    return None, None

# 全量策略注册目录（17 大选股模型：8 短线 + 9 波段，前后端统一动态读取）
STRATEGY_CATALOG = [
    # --- 引擎 A：短线题材 / 连板（8 策略）---
    {
        "code": "st_main_first_board",
        "name": "主线强势首板",
        "engine": "short_term",
        "toggle_key": "enable_first_board",
        "desc": "主线题材内早盘强封、高封成比、换手良性的首板标的，自动剔除尾盘偷袭烂板。",
    },
    {
        "code": "st_relay_ladder",
        "name": "连板换手接力",
        "engine": "short_term",
        "toggle_key": "enable_relay_ladder",
        "desc": "2板及以上连板梯队核心，偏好良性换手分歧转一致，对缩量一字与情绪退潮标注风险。",
    },
    {
        "code": "st_weak_to_strong",
        "name": "弱转强高开反包",
        "engine": "short_term",
        "toggle_key": "enable_weak_to_strong",
        "desc": "昨日炸板/烂板/断板分歧后，今日集合竞价超预期高开并放量换手反包转强（同步支持9:25竞价雷达）。",
    },
    {
        "code": "st_core_army",
        "name": "中军趋势大成交",
        "engine": "short_term",
        "toggle_key": "enable_core_army",
        "desc": "全市场大成交容量核心（默认成交额>=20亿）+ 主线/强行业领涨中军，大资金机构游资共振标的。",
    },
    {
        "code": "st_rebound",
        "name": "断板承接反包",
        "engine": "short_term",
        "toggle_key": "enable_rebound",
        "desc": "严格过滤核按钮与爆量派发，聚焦主线或高辨识度连板断板后抗跌承接、次日弱转强潜伏候选。",
    },
    {
        "code": "st_first_limit_breakout",
        "name": "低位首板平台突破",
        "engine": "short_term",
        "toggle_key": "enable_first_limit_breakout",
        "desc": "趋势+涨停共振：前期未透支的低位首板一举放量突破60日平台新高，游资与趋势资金合力。",
    },
    {
        "code": "st_lhb_resonance",
        "name": "龙虎榜主力净买",
        "engine": "short_term",
        "toggle_key": "enable_lhb_resonance",
        "desc": "当日龙虎榜大额净买入且强趋势/涨停共振标的，追踪游资与机构真金白银合力方向。",
    },
    {
        "code": "st_social_consensus",
        "name": "三端人气新晋共振",
        "engine": "short_term",
        "toggle_key": "enable_social_consensus",
        "desc": "聚合雪球(本周新增)×同花顺(热榜/飙升)×东财(人气/飙升)跨端共识，叠加热度飙升与强阳承接滤网，自动避坑跌势热搜与主力出货反指。",
    },
    # --- 引擎 B：波段趋势突破（9 策略）---
    {
        "code": "sw_breakout_60",
        "name": "多头放量平台突破",
        "engine": "swing",
        "toggle_key": "enable_breakout",
        "desc": "均线多头且放量突破N日平台新高，叠加防追高乖离安全阀与突破前蓄势整理加分。",
    },
    {
        "code": "sw_trend_pullback",
        "name": "强势趋势缩量回踩",
        "engine": "swing",
        "toggle_key": "enable_pullback",
        "desc": "上升通道中缩量回踩 MA10（强趋势浅踩）或 MA20（标准回踩）止跌企稳，高盈亏比低吸点。",
    },
    {
        "code": "sw_rps_leader",
        "name": "高RPS趋势主升",
        "engine": "swing",
        "toggle_key": "enable_rps_leader",
        "desc": "全市场高RPS动量完美多头趋势中军，增加乖离率上限与防天量见顶过滤，拒绝追高接盘。",
    },
    {
        "code": "sw_vcp_tight",
        "name": "VCP缩量蓄势潜伏",
        "engine": "swing",
        "toggle_key": "enable_vcp_tight",
        "desc": "经典波动收缩模型：多头趋势右侧高位振幅与成交量同步收敛锁仓，提前潜伏变盘突破前夜。",
    },
    {
        "code": "sw_ma_converge_launch",
        "name": "均线粘合放量启动",
        "engine": "swing",
        "toggle_key": "enable_ma_converge",
        "desc": "MA5/10/20/60四线高度粘合（筹码充分换手）后放量一阳穿多线启动，捕捉波段第一波。",
    },
    {
        "code": "sw_macd_zero_golden",
        "name": "MACD零轴上金叉",
        "engine": "swing",
        "toggle_key": "enable_macd_golden",
        "desc": "中期多头趋势下 MACD 零轴上方二次金叉放量走强，稳健趋势中继加速形态。",
    },
    {
        "code": "sw_bottom_reversal_obv",
        "name": "底部放量反转OBV新高",
        "engine": "swing",
        "toggle_key": "enable_bottom_obv",
        "desc": "低位充分调整后放量阳线有效站上MA60生命线，且OBV能量潮率先创60日新高（量在价先主力吸筹）。",
    },
    {
        "code": "sw_doji_double_bottom",
        "name": "缩量十字星/双针探底",
        "engine": "swing",
        "toggle_key": "enable_doji_double_pin",
        "desc": "关键均线或前低支撑位出现极致缩量变盘十字星，或近6日内双长下影二次探底不破低点，止损位极清晰。",
    },
    {
        "code": "sw_social_trend_resonance",
        "name": "人气逻辑×趋势共振",
        "engine": "swing",
        "toggle_key": "enable_social_trend",
        "desc": "捕捉跨端高人气（优先雪球本周新增逻辑扩散，未配自动双端归一化）叠加多头趋势(MA20>MA60)、温和乖离与放量收阳的大容量主升标的。",
    },
]

DEFAULT_GLOBAL_FILTERS = {
    "allow_main": True,          # 主板 (60/00)
    "allow_chinext": True,       # 创业板 (300/301)
    "allow_star": False,         # 科创板 (688/689) - 默认关闭(50万门槛)
    "allow_bse": False,          # 北交所 (8/4/92) - 默认关闭(50万门槛)
    "exclude_st": True,          # 剔除 ST/*ST/退市
    "min_list_days": 60,         # 剔除上市不足 N 天的次新股(波段生效)
    "min_circ_mv": 20.0,         # 最小流通市值(亿元)
    "max_circ_mv": 1500.0,       # 最大流通市值(亿元)
}

DEFAULT_SHORT_TERM_PARAMS = {
    "enabled": True,
    "top_theme_count": 5,           # 识别主线题材 Top N
    "min_theme_zt_count": 2,        # 题材至少涨停家数
    "min_sealed_wan": 1500.0,       # 强首板最小封单额(万元)
    "min_seal_amount_ratio": 0.08,  # 首板封单/成交额参考比
    "max_open_times": 2,            # 允许最大炸板次数
    "min_turnover": 3.5,            # 换手接力最小换手率(%)
    "max_turnover": 32.0,           # 过热预警换手率(%)
    "rebound_min_pct": -3.0,        # 断板反包最低承接涨跌幅(%)
    "rebound_max_turnover": 28.0,   # 断板反包最大允许换手(%)
    "lhb_min_net_wan": 3000.0,      # 龙虎榜共振最小净买额(万元)
    "wts_min_open_pct": 1.0,        # 弱转强最小竞价高开幅度(%)
    "wts_min_close_pct": 4.5,       # 弱转强当日最小收涨幅度(%)
    "core_army_min_amount_yi": 20.0,# 中军趋势最小成交额(亿元)
    "core_army_min_pct": 4.0,       # 中军领涨最小涨跌幅(%)
    "social_min_platforms": 2,      # 人气共振最低平台数(1-3，单端Top10+飙升自动放行)
    "social_min_hot_score": 52.0,   # 人气共振最低综合人气分(0-100)
    "social_max_ret5_pct": 38.0,    # 人气防追高5日累计涨幅上限(%)
    "enable_first_board": True,          # 策略1: 主线强势首板
    "enable_relay_ladder": True,         # 策略2: 连板换手接力
    "enable_weak_to_strong": True,       # 策略3: 弱转强高开反包
    "enable_core_army": True,            # 策略4: 中军趋势大成交
    "enable_rebound": True,              # 策略5: 断板承接反包
    "enable_first_limit_breakout": True, # 策略6: 低位首板平台突破
    "enable_lhb_resonance": True,        # 策略7: 龙虎榜主力净买
    "enable_social_consensus": True,     # 策略8: 三端人气新晋共振(新增)
    "max_picks_per_strategy": 15,
}

DEFAULT_SWING_PARAMS = {
    "enabled": True,
    "breakout_window": 60,          # 平台突破回看天数(如60日新高)
    "min_volume_ratio": 1.35,       # 突破日最小量比(相对前20日均量)
    "max_volume_ratio": 3.2,        # 趋势主升防天量见顶上限
    "min_rps_50": 68.0,             # 最小50日RPS相对强度(0-100)
    "max_dist_ma20_chase": 18.0,    # 突破/主升防追高乖离上限(%)
    "pullback_max_dist_ma": 3.5,    # 缩量回踩距MA10/MA20最大偏离(%)
    "pullback_max_vol_ratio": 0.90, # 缩量回踩最大量比
    "vcp_max_amp_ratio": 0.75,      # VCP近5日振幅/前20日振幅收缩上限
    "ma_converge_max_spread": 6.5,  # 均线粘合四线最大极差(%)
    "obv_window": 60,               # OBV创新高回看周期(日)
    "doji_max_body_pct": 1.2,       # 十字星最大实体幅度(%)
    "doji_max_vol_ratio": 0.78,     # 缩量十字星最大量比
    "pin_min_lower_shadow_pct": 1.8,# 双针探底最小下影线幅度(%)
    "min_daily_amount_wan": 10000.0,# 最小日成交额(万元，默认1亿)
    "social_trend_min_amount_yi": 5.0,  # 人气趋势共振最小日成交额(亿元)
    "social_trend_max_dist_ma20": 16.0, # 人气趋势共振MA20最大乖离上限(%)
    "require_strong_sector": False, # 是否强制要求所属行业排名前30%
    "enable_breakout": True,        # 策略1: 多头放量平台突破
    "enable_pullback": True,        # 策略2: 强势趋势缩量回踩
    "enable_rps_leader": True,      # 策略3: 高RPS趋势主升
    "enable_vcp_tight": True,       # 策略4: VCP缩量蓄势潜伏
    "enable_ma_converge": True,     # 策略5: 均线粘合放量启动
    "enable_macd_golden": True,     # 策略6: MACD零轴上金叉
    "enable_bottom_obv": True,      # 策略7: 底部放量反转OBV新高
    "enable_doji_double_pin": True, # 策略8: 缩量十字星/双针探底
    "enable_social_trend": True,    # 策略9: 人气逻辑×趋势共振(新增)
    "max_picks_per_strategy": 20,
}
