export interface DbStats {
  stock_count: number
  daily_bar_stocks: number
  daily_bar_rows: number
  latest_bar_date: string | null
  oldest_bar_date: string | null
  sentiment_days: number
}

export interface SentimentInfo {
  trade_date: string
  total_amount: number | null
  up_count: number
  down_count: number
  zt_count: number
  dt_count: number
  zb_count: number
  zb_rate: number
  max_height: number
  max_height_stocks: string
  prev_zt_avg_pct: number | null
  promote_1to2_rate: number | null
  promote_2to3_rate: number | null
  emotion_score: number
  emotion_stage: string
}

export interface ThemeItem {
  name: string
  zt_count: number
  max_limit_days: number
  sector_pct: number | null
  leader_code: string
  leader_name: string
  leader_days: number
  strength: number
}

export interface LadderStock {
  code: string
  name: string
  industry: string
  limit_days: number
  limit_stat: string | null
  first_seal_time: string | null
  sealed_wan: number
  turnover: number | null
  open_times: number
}

export interface LadderGroup {
  days: number
  count: number
  stocks: LadderStock[]
}

export interface ConceptRow {
  name: string
  pct_chg: number | null
  turnover?: number | null
  zt_count?: number
  up_count: number
  down_count: number
  leader_name: string | null
  leader_pct: number | null
}

export interface OverviewResponse {
  active_date: string | null
  available_dates: string[]
  db_stats: DbStats
  sentiment: SentimentInfo | null
  sentiment_history: Array<{
    trade_date: string
    emotion_score: number
    emotion_stage: string
    zt_count: number
    dt_count: number
    zb_rate: number
    max_height: number
    prev_zt_avg_pct: number | null
    total_amount: number | null
  }>
  top_themes: ThemeItem[]
  ladder: LadderGroup[]
  first_board_count: number
  top_concepts: ConceptRow[]
  top_industries: ConceptRow[]
  pool_counts: {
    short_term: number
    swing: number
    by_strategy: Record<string, number>
  }
}

export interface PickPerformance {
  t1_open_pct: number | null
  t1_high_pct: number | null
  t1_close_pct: number | null
  t1_promoted: boolean | null
  t3_close_pct: number | null
  t5_close_pct: number | null
  t10_close_pct: number | null
  max_gain_5d: number | null
  max_drawdown_5d: number | null
}

export interface PoolPickItem {
  id: number
  trade_date: string
  engine: 'short_term' | 'swing'
  strategy_code: string
  strategy_name: string
  code: string
  name: string
  board: string
  industry: string
  close: number | null
  pct_chg: number | null
  score: number
  priority: 'HIGH' | 'MEDIUM' | 'WATCH'
  tags: string[]
  risk_tags: string[]
  reason: string
  metrics: Record<string, any>
  performance: PickPerformance | null
}

export interface KlineBar {
  trade_date: string
  open: number
  high: number
  low: number
  close: number
  pct_chg: number | null
  volume: number
  amount: number
  turnover: number | null
  ma5: number | null
  ma10: number | null
  ma20: number | null
  ma60: number | null
}

export interface StockDetailResponse {
  stock: {
    code: string
    name: string
    board: string
    industry: string
    circ_mv: number | null
    total_mv: number | null
  }
  kline: KlineBar[]
  signals: Array<{
    trade_date: string
    engine: string
    strategy_name: string
    score: number
    reason: string
  }>
  lhb: Array<{
    trade_date: string
    reason: string | null
    buy_wan: number
    sell_wan: number
    net_wan: number
    interpretation: string | null
  }>
  limit_history: Array<{
    trade_date: string
    pool_type: string
    limit_days: number
    first_seal_time: string | null
    sealed_wan: number
    open_times: number
  }>
}

export interface PerfGroupSummary {
  sample_count: number
  t1_open_avg: number | null
  t1_high_avg: number | null
  t1_close_avg: number | null
  t1_win_rate: number | null
  t1_promote_rate: number | null
  t3_close_avg: number | null
  t3_win_rate: number | null
  t5_close_avg: number | null
  t5_win_rate: number | null
  t10_close_avg: number | null
  max_gain_5d_avg: number | null
  max_drawdown_5d_avg: number | null
}

export interface PerfSummaryResponse {
  overall: PerfGroupSummary
  by_strategy: Array<PerfGroupSummary & { strategy_code: string; strategy_name: string; engine: string }>
  by_date: Array<PerfGroupSummary & { trade_date: string }>
}

export interface PerfRecordItem {
  pick_id: number
  trade_date: string
  engine: string
  strategy_code: string
  strategy_name: string
  code: string
  name: string
  industry: string
  score: number
  entry_close: number
  t1_open_pct: number | null
  t1_high_pct: number | null
  t1_close_pct: number | null
  t1_promoted: boolean | null
  t3_close_pct: number | null
  t5_close_pct: number | null
  t10_close_pct: number | null
  max_gain_5d: number | null
  max_drawdown_5d: number | null
}

export interface AuctionRadarItem {
  code: string
  name: string
  industry: string
  in_main_theme: boolean
  weak_type: string
  prev_close: number | null
  prev_pct_chg: number | null
  prev_turnover: number | null
  open_price: number | null
  open_pct: number | null
  curr_pct: number | null
  auction_amount_wan?: number | null
  auction_volume_ratio?: number | null
  auction_yesterday_ratio_pct?: number | null
  status: string
  watch_rule: string
  score: number
}

export interface AuctionRadarResponse {
  base_date: string | null
  next_date?: string | null
  mode: 'live' | 'backtest' | 'plan'
  total: number
  confirmed_count: number
  items: AuctionRadarItem[]
}

export interface SocialHotRadarItem {
  code: string
  name: string
  board: string
  industry: string
  in_main_theme: boolean
  price: number | null
  pct_chg: number | null
  turnover: number | null
  amount_yi: number | null
  ths_rank: number | null
  ths_skyrocket_rank: number | null
  ths_rank_chg: number | null
  em_rank: number | null
  em_up_rank: number | null
  em_rank_chg: number | null
  xq_rank: number | null
  xq_follow_rank: number | null
  xq_tweet_rank: number | null
  xq_deal_rank: number | null
  consensus_count: number
  hot_score: number
  is_new_surge: boolean
  consecutive_top_days: number
  is_zt: boolean
  lhb_net_wan: number | null
  ret_5: number | null
  status: string
  verdict_note: string
  is_warning: boolean
  tags: string[]
}

export interface SocialHotRadarResponse {
  trade_date: string | null
  mode: 'live' | 'snapshot'
  period: 'hour' | 'day'
  fetched_at: string | null
  platforms: {
    ths?: { active: boolean; source?: string; hot_count?: number; skyrocket_count?: number; note?: string | null }
    em?: { active: boolean; source?: string; hot_count?: number; up_count?: number; note?: string | null }
    xq?: { configured?: boolean; active: boolean; source?: string | null; count?: number; note?: string | null }
  }
  total: number
  consensus_count_2plus: number
  surge_count: number
  warning_count: number
  items: SocialHotRadarItem[]
}

export interface StrategyCatalogItem {
  code: string
  name: string
  engine: 'short_term' | 'swing'
  toggle_key: string
  desc: string
  enabled: boolean
}

export interface StrategyConfigs {
  global_filters: Record<string, any>
  short_term_params: Record<string, any>
  swing_params: Record<string, any>
}

export interface SyncStatusResponse {
  live: {
    running: boolean
    task_type?: string
    progress?: number
    done?: number
    total?: number
    message?: string
    started_at?: string
  }
  data_source?: {
    primary: 'ths' | 'akshare'
    ths: {
      configured: boolean
      source: string | null
      base_url: string
    }
    xueqiu?: {
      configured: boolean
      source: string | null
      note?: string
    }
  }
  coverage: {
    total_stocks: number
    stocks_with_bars: number
    total_daily_bars: number
    latest_bar_date: string | null
    oldest_bar_date: string | null
    sentiment_days: number
    limit_pool_rows: number
    social_hot_rows?: number
  }
  logs: Array<{
    id: number
    task_type: string
    status: string
    progress: number
    message: string
    started_at: string | null
    finished_at: string | null
    detail: Record<string, any>
  }>
}
