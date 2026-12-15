import type {
  AuctionRadarResponse,
  OverviewResponse,
  PerfRecordItem,
  PerfSummaryResponse,
  PoolPickItem,
  SocialHotRadarResponse,
  StockDetailResponse,
  StrategyCatalogItem,
  StrategyConfigs,
  SyncStatusResponse,
} from '../types'

async function req<T>(url: string, init?: RequestInit): Promise<T> {
  const res = await fetch(url, {
    headers: { 'Content-Type': 'application/json' },
    ...init,
  })
  if (!res.ok) {
    const text = await res.text()
    throw new Error(text || `HTTP ${res.status}`)
  }
  return res.json() as Promise<T>
}

export const api = {
  getOverview(tradeDate?: string | null) {
    const q = tradeDate ? `?trade_date=${encodeURIComponent(tradeDate)}` : ''
    return req<OverviewResponse>(`/api/overview${q}`)
  },

  getPool(params: {
    trade_date?: string | null
    engine?: string
    strategy_code?: string
    priority?: string
    board?: string
    search?: string
  }) {
    const sp = new URLSearchParams()
    if (params.trade_date) sp.set('trade_date', params.trade_date)
    if (params.engine && params.engine !== 'all') sp.set('engine', params.engine)
    if (params.strategy_code && params.strategy_code !== 'all') sp.set('strategy_code', params.strategy_code)
    if (params.priority && params.priority !== 'all') sp.set('priority', params.priority)
    if (params.board && params.board !== 'all') sp.set('board', params.board)
    if (params.search) sp.set('search', params.search)
    return req<{ trade_date: string | null; total: number; items: PoolPickItem[] }>(`/api/pool?${sp.toString()}`)
  },

  runEngines(tradeDate?: string | null) {
    const q = tradeDate ? `?trade_date=${encodeURIComponent(tradeDate)}` : ''
    return req<Record<string, any>>(`/api/pool/run${q}`, { method: 'POST' })
  },

  getBriefPreview(tradeDate?: string | null) {
    const q = tradeDate ? `?trade_date=${encodeURIComponent(tradeDate)}` : ''
    return req<{
      trade_date: string | null
      markdown: string
      codes_short_term: string[]
      codes_swing: string[]
    }>(`/api/pool/brief-preview${q}`)
  },

  getAuctionRadar(baseDate?: string | null, live = false) {
    const sp = new URLSearchParams()
    if (baseDate) sp.set('base_date', baseDate)
    if (live) sp.set('live', 'true')
    return req<AuctionRadarResponse>(`/api/pool/auction-radar?${sp.toString()}`)
  },

  getSocialHotRadar(tradeDate?: string | null, live = false, period: 'hour' | 'day' = 'hour') {
    const sp = new URLSearchParams()
    if (tradeDate) sp.set('trade_date', tradeDate)
    if (live) sp.set('live', 'true')
    sp.set('period', period)
    return req<SocialHotRadarResponse>(`/api/pool/social-hot-radar?${sp.toString()}`)
  },

  getStockKline(code: string, limit = 160) {
    return req<StockDetailResponse>(`/api/stocks/${encodeURIComponent(code)}/kline?limit=${limit}`)
  },

  getStrategies() {
    return req<StrategyConfigs>('/api/strategies')
  },

  getStrategyCatalog() {
    return req<{ total: number; items: StrategyCatalogItem[] }>('/api/strategies/catalog')
  },

  updateStrategy(key: string, payload: Record<string, any>) {
    return req<{ key: string; config: Record<string, any> }>(`/api/strategies/${encodeURIComponent(key)}`, {
      method: 'PUT',
      body: JSON.stringify(payload),
    })
  },

  getPerfSummary(engine = 'all', days = 30) {
    return req<PerfSummaryResponse>(`/api/performance/summary?engine=${engine}&days=${days}`)
  },

  getPerfRecords(engine = 'all', strategyCode = 'all', limit = 120) {
    return req<{ total: number; items: PerfRecordItem[] }>(
      `/api/performance/records?engine=${engine}&strategy_code=${strategyCode}&limit=${limit}`,
    )
  },

  recalcPerformance() {
    return req<{ evaluated: number }>('/api/performance/recalculate', { method: 'POST' })
  },

  getSyncStatus() {
    return req<SyncStatusResponse>('/api/sync/status')
  },

  startDailySync(recentSentimentDays = 5, tradeDate?: string | null, source = 'ths') {
    return req<{ started: boolean; message: string }>('/api/sync/daily', {
      method: 'POST',
      body: JSON.stringify({
        trade_date: tradeDate || null,
        recent_sentiment_days: recentSentimentDays,
        source,
      }),
    })
  },

  startBackfill(years = 2.0, limitStocks: number | null = 300, resume = true, providerMode = 'ths') {
    return req<{ started: boolean; message: string }>('/api/sync/backfill', {
      method: 'POST',
      body: JSON.stringify({
        years,
        limit_stocks: limitStocks,
        resume,
        provider_mode: providerMode,
      }),
    })
  },
}
