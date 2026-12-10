# A股选股池 · 短线题材连板 × 波段趋势突破复盘台

[![License: AGPL v3](https://img.shields.io/badge/License-AGPL_v3-blue.svg)](LICENSE)

面向个人自用的 **中国 A 股量化选股池与复盘 Web 应用**（零成本起步方案）。  
采用 **量化规则硬筛选 + 本地 SQLite 持久化 + 多源容错同步 + 交互式 K 线复盘 + 严格交易日对齐的历史胜率追踪** 架构，内置 **15 大实战选股策略（短线 7 + 波段 8）** 与 **9:25 集合竞价弱转强雷达**，并预留早盘推送与 Tushare Pro / QMT 数据源扩展接口。

> **免责声明**：本项目仅供个人量化研究与复盘辅助，所有数据与筛选信号均不构成任何投资建议。

---

## 一、核心特性

1. **零成本多源容错数据底座（SQLite WAL）**
   - **历史前复权日线**：支持「高速双源（腾讯财经 4 并发前复权 + Baostock 自动兜底）」与「纯 Baostock 源」两种模式，支持断点续传；自动统一单位（成交量统一为**手**、换手率统一为 **%**、并推算补齐流通市值）。
   - **每日盘后增量与短线情绪**：避开东财 `push2` 易限流接口，全市场收盘快照默认优先走**新浪**（~11 秒覆盖全市场 5,500+ 只），行业与概念走**同花顺**（470+ 板块），涨停/昨日涨停/炸板/跌停池与龙虎榜走东财高速接口（0.1~0.5 秒/接口）。
   - **内置 A 股交易日历**：自动跳过周末与法定节假日；服务运行时每个交易日 **17:15** 自动触发盘后同步与选股更新。
2. **双引擎 15 大实战策略 + 多策略共振评分**
   - **引擎 A（短线题材 / 连板，7 策略）** + **引擎 B（波段趋势突破，8 策略）**，全部策略集中注册于 `STRATEGY_CATALOG`，前后端动态同步。
   - 同一标的当日命中多个策略时自动置顶 **`⚡双引擎共振`**（同时命中短线 + 波段）或 **`多策略共振(N)`** 徽章并提升综合评分，支持一键筛选仅看共振股。
3. **9:25 集合竞价弱转强雷达**
   - 基于 T-1 日盘后炸板 / 烂板 / 断板高辨识度种子池，支持三种模式：**盘前观察计划**、**交易日 9:25 一键实时扫描**（拉取开盘价即时标注 `⚡确认弱转强`）、**历史次日复盘验证**。
4. **专业终端风格 Web 复盘台**
   - 市场情绪温度计（0~100 分 + 冰点/修复/发酵/高潮/分歧/退潮周期 + 近 15 日走势）、主线题材自动聚类、连板天梯。
   - 左侧选股池表格 + 右侧 **TradingView Lightweight Charts** 前复权交互式 K 线（红涨绿跌、MA5/10/20/60、成交量、入选信号日箭头标记、近期龙虎榜明细），支持**一键复制自选代码**批量导入通达信/同花顺。
5. **严格交易日对齐的历史胜率追踪**
   - 按 `trade_calendar` 精确对齐每个入选标的的 **T+1 开盘溢价、T+1 最高冲高、T+1 收盘、次日涨停晋级率、T+3 / T+5 / T+10 收益与 5 日最大涨幅/回撤**，按子策略横向对比持续迭代优化。

---

## 二、界面预览

### 1. 复盘主台（短线情绪周期 + 主线题材/连板天梯 + 15 策略选股池 + 前复权 K 线）
![复盘主台与双引擎选股池](docs/screenshots/01-workbench.png)

### 2. 9:25 集合竞价弱转强雷达（支持盘前计划 / 实时扫描 / 次日复盘验证）
![9:25 集合竞价弱转强雷达](docs/screenshots/02-auction-radar.png)

### 3. 历史胜率追踪（按交易日历严格对齐 T+1 / T+3 / T+5 收益与晋级率）
![历史胜率与分策略表现对比](docs/screenshots/03-performance.png)

### 4. 策略参数与账户板块权限（15 大策略独立启停与阈值热调节）
![策略库管理与参数配置](docs/screenshots/04-strategies.png)

### 5. 数据同步中心（多源盘后增量 + 断点续传前复权日线回补）
![数据同步中心与覆盖统计](docs/screenshots/05-sync-center.png)

---

## 三、15 大选股策略一览

### 引擎 A：短线题材 / 连板（7 策略）

| 策略代码 | 策略名称 | 核心筛选逻辑与风控要点 |
| :--- | :--- | :--- |
| `st_main_first_board` | **主线强势首板** | 主线题材 Top N 内早盘强封首板，联合评分封单额 + 封成比 + 低位启动，剔除 14:40 后尾盘弱封偷袭板 |
| `st_relay_ladder` | **连板换手接力** | 2 板及以上连板梯队核心，偏好良性换手（3.5%~24%）分歧转一致；对缩量一字加速与退潮期高标自动提示风险 |
| `st_weak_to_strong` | **弱转强高开反包** | 昨日炸板 / 烂板 / 断板分歧股，今日竞价超预期高开（默认 `>= +1%`）并放量换手转强或直接反包涨停 |
| `st_core_army` | **中军趋势大成交** | 全市场大成交容量核心（默认成交额 `>= 20 亿`）+ 强阳领涨（`>= +4%` 剔除长上影）+ 主线/强行业共振领涨 |
| `st_rebound` | **断板承接反包** | 严控核按钮与爆量派发（跌幅 `>= -3%`、换手 `<= 28%`、剔除龙虎榜大幅净卖），筛选高辨识度抗跌承接股 |
| `st_first_limit_breakout` | **低位首板平台突破** | 趋势 + 涨停共振：前 20 日未透支的低位首板放量突破近 60 日平台新高 |
| `st_lhb_resonance` | **龙虎榜主力净买** | 龙虎榜净买入 `>= 3000 万` 且强势收涨/涨停共振，结合机构/实力游资解读加权 |

### 引擎 B：波段趋势突破（8 策略）

| 策略代码 | 策略名称 | 核心筛选逻辑与风控要点 |
| :--- | :--- | :--- |
| `sw_breakout_60` | **多头放量平台突破** | `MA20 > MA60` 向上 + 放量突破近 N 日（默认 60 日）新高，加入 MA20 乖离防追高安全阀与紧致箱体加分 |
| `sw_trend_pullback` | **强势趋势缩量回踩** | 上升通道中缩量回踩 **MA10（强趋势浅踩）** 或 **MA20（标准回踩）** 止跌企稳，过滤翻倍妖股高位 A 杀 |
| `sw_rps_leader` | **高 RPS 趋势主升** | 全市场高 RPS50/120 动量完美多头排列（MA5>10>20>60），叠加乖离率上限与防天量见顶过滤 |
| `sw_vcp_tight` | **VCP 缩量蓄势潜伏** | 多头右侧高位（距 60 日新高 `<= 10%`）近 5 日振幅与均量同步收敛锁仓，限制中期未翻倍透支 |
| `sw_ma_converge_launch` | **均线粘合放量启动** | `MA5/10/20/60` 四线高度粘合（极差 `<= 6.5%`）后放量（`>= 1.45 倍`）一阳穿四线启动 |
| `sw_macd_zero_golden` | **MACD 零轴上金叉** | 中期多头趋势下 MACD(12, 26, 9) 在零轴上方发生金叉并温和放量，趋势中继加速形态 |
| `sw_bottom_reversal_obv` | **底部放量反转 OBV 新高** | 低位整理后放量阳线有效站上 MA60 生命线，且 **OBV 能量潮率先创 60/120 日新高**（量在价先） |
| `sw_doji_double_bottom` | **缩量十字星 / 双针探底** | 回撤洗盘至 MA20/MA60 核心支撑位出现极致地量/阳下影十字星，或近 6 日双长下影二次探底不破前低（附参考止损价） |

---

## 四、目录结构

```text
ashare-pool/
├── start.cmd                         # 推荐：一键启动脚本（免 PowerShell 权限限制，可直接双击）
├── start.ps1                         # PowerShell 启动脚本
├── LICENSE                           # GNU AGPL-3.0 开源协议
├── .gitignore
├── README.md
├── docs/
│   └── screenshots/                  # Web 运行实拍截图（供 README 展示）
├── backend/
│   ├── requirements.txt              # Python 依赖（FastAPI / SQLAlchemy / AkShare / Baostock / APScheduler）
│   ├── data/                         # 本地 SQLite 数据库目录（ashare_pool.db，已加入 .gitignore）
│   ├── scripts/
│   │   └── cli.py                    # 命令行同步与重算工具
│   └── app/
│       ├── main.py                   # FastAPI 入口、APScheduler 盘后定时任务、静态托管 frontend/dist
│       ├── config.py                 # 15 大策略目录 STRATEGY_CATALOG 与默认参数配置
│       ├── db.py                     # SQLite WAL 引擎与会话管理
│       ├── models.py                 # 11 张核心 ORM 表模型
│       ├── providers/
│       │   ├── base.py               # BaseDataProvider 抽象层（板块分类、通用清洗工具）
│       │   ├── baostock_provider.py  # Baostock 交易日历与前复权日线提供者
│       │   └── akshare_provider.py   # AkShare 多源容错提供者（新浪快照/东财情绪池&龙虎榜/同花顺板块/腾讯前复权）
│       ├── services/
│       │   ├── sync_service.py       # 盘后增量 + 历史前复权回补（断点续传、并发写入、实时进度）
│       │   ├── short_term_engine.py  # 引擎 A：情绪周期、主线聚类、7 短线策略 + 9:25 竞价弱转强雷达
│       │   ├── swing_engine.py       # 引擎 B：向量化 8 波段策略（均线/RPS/VCP/MACD/OBV/形态）
│       │   ├── pool_service.py       # 双引擎调度、多策略共振加权、严格交易日对齐胜率评估
│       │   ├── config_service.py     # 策略与全局板块过滤参数持久化
│       │   └── notifier_stub.py      # 早盘推送预留抽象接口 & Markdown 早报生成器
│       └── api/
│           ├── overview.py           # /api/overview 情绪、主线、连板天梯、板块榜
│           ├── pool.py               # /api/pool 选股池、重算、早报预览、9:25 竞价弱转强雷达
│           ├── stocks.py             # /api/stocks/{code}/kline 日K线、均线、信号标记、龙虎榜
│           ├── strategies.py         # /api/strategies & /catalog 策略库与参数读写
│           ├── performance.py        # /api/performance/* 历史绩效汇总与逐笔明细
│           └── sync.py               # /api/sync/* 异步触发盘后同步/历史回补与实时进度
└── frontend/                         # React 18 + Vite + TypeScript + Tailwind + Lightweight Charts
    ├── package.json
    └── src/
        ├── App.tsx                   # 顶部终端导航与四大工作区
        ├── api/client.ts             # 后端 API 客户端
        ├── types/index.ts            # TypeScript 类型定义
        └── components/
            ├── SentimentBar.tsx      # 市场情绪温度计与 15 日迷你走势
            ├── ThemeLadder.tsx       # 主线题材与连板天梯 / 概念领涨切换
            ├── StockPoolTable.tsx    # 15 策略胶囊过滤、仅看共振开关、一键复制代码
            ├── KlinePanel.tsx        # 交互式前复权日K线、信号标记与龙虎榜
            ├── AuctionRadarModal.tsx # 9:25 集合竞价弱转强雷达弹窗
            ├── BriefModal.tsx        # 早盘 Markdown 简报预览弹窗
            ├── PerformanceView.tsx   # 分策略胜率对比与历史逐笔追踪
            ├── StrategySettingsView.tsx # 15 策略启停、账户板块权限与阈值微调
            └── SyncCenterView.tsx    # 数据覆盖看板、实时同步进度条与任务日志
```

---

## 五、环境安装与启动

### 1. 环境要求
- **Python 3.10+**（项目已使用 Python 3.13 验证通过）
- **Node.js 18+**（仅首次构建或修改前端时需要）

### 2. 首次初始化安装（若在全新机器部署）
```powershell
# 1) 创建 Python 虚拟环境并安装依赖（推荐清华镜像）
python -m venv backend\.venv
backend\.venv\Scripts\pip.exe install -i https://pypi.tuna.tsinghua.edu.cn/simple -r backend\requirements.txt

# 2) 安装前端依赖并构建生产包
npm install --prefix frontend --registry=https://registry.npmmirror.com
npm run --prefix frontend build
```

### 3. 启动 Web 应用（推荐 `.cmd`，免权限提示）
```powershell
# 推荐：直接运行或资源管理器双击 start.cmd（不受 PowerShell 执行策略限制）
D:\workspaces\ashare-pool\start.cmd

# 指定自定义端口
D:\workspaces\ashare-pool\start.cmd 8080

# 前后端热更新开发模式（后端 8000 + 前端 Vite 5173）
D:\workspaces\ashare-pool\start.cmd dev
```
启动后浏览器访问：**`http://127.0.0.1:8000`**

> 若希望直接运行 `start.ps1`，在 PowerShell 执行一次即可为当前用户永久放行本地脚本（无需管理员权限）：
> ```powershell
> Set-ExecutionPolicy -Scope CurrentUser -ExecutionPolicy RemoteSigned
> ```

---

## 六、日常使用与数据同步指南

### 方式 1：Web 端可视化操作（推荐）
打开 `http://127.0.0.1:8000` → 进入 **「数据同步中心」**：
1. **每日盘后增量**：点击「立即执行盘后增量同步」（首次建议选近 5 个交易日），约 30 秒完成全市场快照 + 涨跌停情绪池 + 龙虎榜 + 同花顺板块 + 双引擎重算（若服务常驻运行，工作日 **17:15** 会自动执行）。
2. **扩充波段历史日线底座**：点击「启动前复权日线回补」，默认选择 **高速双源（腾讯+Baostock回退）+ 断点续传**；可先跑 300 只快速体验（~1 分钟），再按需分批扩充到 1,000 只或全市场 ~5,000 只（波段 8 策略在全市场样本下最客观）。
3. **每日复盘与盘前流程**：
   - **盘后复盘**：在「复盘 & 选股池」看情绪周期 → 盯主线题材与连板天梯 → 筛选短线/波段/共振池 → 点击标的看右侧 K 线与龙虎榜 → 点「复制自选代码」粘贴导入通达信/同花顺；
   - **次日 9:25 盘前**：点击顶栏 **「竞价弱转强」→「实时扫描 9:25 竞价」**，即时核验昨日炸板/烂板/断板种子股的高开转强情况；
   - **每周复盘调优**：在「历史胜率追踪」横向对比 15 条策略的 T+1 溢价/胜率/T+5 收益，到「策略参数」微调阈值并即时重算。

### 方式 2：CLI 命令行同步（适合挂 Windows 任务计划程序）
```powershell
# 1. 拉取盘后增量 + 近 5 日情绪池/龙虎榜并运行全部 15 策略
backend\.venv\Scripts\python.exe backend\scripts\cli.py daily --days 5

# 2. 回补近 2 年前复权日线（--limit 0 表示全市场，默认支持断点续传；--mode 可选 fast 或 baostock）
backend\.venv\Scripts\python.exe backend\scripts\cli.py backfill --years 2 --limit 1000 --mode fast

# 3. 仅使用本地库重算双引擎选股池与历史胜率
backend\.venv\Scripts\python.exe backend\scripts\cli.py run
```

---

## 七、核心 REST API 速查

| 方法与路径 | 说明 |
| :--- | :--- |
| `GET /api/overview?trade_date=...` | 市场情绪、近 15 日情绪曲线、主线题材、连板天梯、行业/概念涨幅榜、选股统计 |
| `GET /api/pool?trade_date=&engine=&strategy_code=&search=` | 查询当日/历史选股池（含共振标签、排雷提示、已回填绩效） |
| `POST /api/pool/run?trade_date=...` | 使用当前策略配置立即重算双引擎并回填历史绩效 |
| `GET /api/pool/auction-radar?base_date=&live=false` | 9:25 集合竞价弱转强雷达（`live=true` 时实时拉取当前开盘竞价） |
| `GET /api/pool/brief-preview?trade_date=...` | 预览早盘推送 Markdown 简报与分类自选代码 |
| `GET /api/stocks/{code}/kline?limit=160` | 获取前复权日K线、MA5/10/20/60、入选信号标记与近期龙虎榜（本地不足自动单股补拉） |
| `GET /api/strategies` / `GET /api/strategies/catalog` | 读取全部策略参数配置与 15 策略元数据目录 |
| `PUT /api/strategies/{key}` | 更新 `global_filters` / `short_term_params` / `swing_params` |
| `GET /api/performance/summary` / `records` | 分策略胜率/溢价汇总与逐笔 T+1/T+3/T+5/T+10 追踪明细 |
| `GET /api/sync/status` / `POST /api/sync/daily` / `backfill` | 查询同步进度与日志、异步启动盘后增量或历史回补 |

---

## 八、后续平滑演进指引

- **接入早上开盘前推送（企业微信 / 微信 WxPusher / 飞书 / 钉钉）**：  
  直接继承 [notifier_stub.py](backend/app/services/notifier_stub.py) 中的 `BaseNotifier` 并复用 `format_morning_markdown`，在 `app/main.py` 的 `APScheduler` 中新增一个工作日 `08:30`（或 `09:26` 竞价确认后）定时任务即可。
- **升级至付费/券商正版数据源（Tushare Pro / QMT `xtquant`）**：  
  继承 [base.py](backend/app/providers/base.py) 的 `BaseDataProvider` 新增 Provider 类，无需修改选股引擎、数据库结构或前端页面。

---

## 九、开源协议

本项目基于 [GNU Affero General Public License v3.0 (AGPL-3.0)](LICENSE) 开源。  
若你基于本项目修改并部署为面向他人提供网络访问的 Web 服务，须依据 AGPL-3.0 协议向用户公开相应修改后的完整源代码。

