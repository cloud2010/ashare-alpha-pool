import React, { useCallback, useEffect, useState } from 'react'
import {
  Activity,
  BarChart2,
  Database,
  FileText,
  Play,
  Sliders,
  Loader2,
  Calendar,
  Zap,
} from 'lucide-react'
import { api } from './api/client'
import type { OverviewResponse, PoolPickItem, StrategyCatalogItem } from './types'
import { SentimentBar } from './components/SentimentBar'
import { ThemeLadder } from './components/ThemeLadder'
import { StockPoolTable } from './components/StockPoolTable'
import { KlinePanel } from './components/KlinePanel'
import { PerformanceView } from './components/PerformanceView'
import { StrategySettingsView } from './components/StrategySettingsView'
import { SyncCenterView } from './components/SyncCenterView'
import { BriefModal } from './components/BriefModal'
import { AuctionRadarModal } from './components/AuctionRadarModal'

type NavTab = 'workbench' | 'performance' | 'strategies' | 'sync'

export default function App() {
  const [nav, setNav] = useState<NavTab>('workbench')
  const [overview, setOverview] = useState<OverviewResponse | null>(null)
  const [activeDate, setActiveDate] = useState<string | null>(null)
  const [poolItems, setPoolItems] = useState<PoolPickItem[]>([])
  const [poolLoading, setPoolLoading] = useState(false)
  const [engineFilter, setEngineFilter] = useState('all')
  const [strategyFilter, setStrategyFilter] = useState('all')
  const [search, setSearch] = useState('')
  const [selectedTheme, setSelectedTheme] = useState<string | null>(null)
  const [selectedCode, setSelectedCode] = useState<string | null>(null)
  const [runningEngines, setRunningEngines] = useState(false)
  const [briefOpen, setBriefOpen] = useState(false)
  const [auctionOpen, setAuctionOpen] = useState(false)
  const [syncLiveRunning, setSyncLiveRunning] = useState(false)
  const [catalog, setCatalog] = useState<StrategyCatalogItem[]>([])

  useEffect(() => {
    api
      .getStrategyCatalog()
      .then((res) => setCatalog(res.items))
      .catch(() => {})
  }, [])

  const loadOverview = useCallback(async (targetDate?: string | null) => {
    const data = await api.getOverview(targetDate)
    setOverview(data)
    if (!targetDate && data.active_date) {
      setActiveDate(data.active_date)
    }
    return data
  }, [])

  const loadPool = useCallback(
    async (dateStr: string | null) => {
      if (!dateStr) {
        setPoolItems([])
        return
      }
      setPoolLoading(true)
      try {
        const res = await api.getPool({
          trade_date: dateStr,
          engine: engineFilter,
          strategy_code: strategyFilter,
          search: selectedTheme || search,
        })
        setPoolItems(res.items)
        setSelectedCode((prev) => {
          if (prev && res.items.some((i) => i.code === prev)) return prev
          return res.items[0]?.code ?? prev
        })
      } finally {
        setPoolLoading(false)
      }
    },
    [engineFilter, strategyFilter, search, selectedTheme],
  )

  useEffect(() => {
    loadOverview(activeDate)
  }, [activeDate, loadOverview])

  useEffect(() => {
    loadPool(activeDate || overview?.active_date || null)
  }, [activeDate, overview?.active_date, loadPool])

  // 轻量轮询后台同步运行状态，在右上角给出小状态指示
  useEffect(() => {
    const check = () => {
      api
        .getSyncStatus()
        .then((s) => setSyncLiveRunning(s.live.running))
        .catch(() => {})
    }
    check()
    const t = setInterval(check, 6000)
    return () => clearInterval(t)
  }, [])

  const handleRerunEngines = async () => {
    setRunningEngines(true)
    try {
      await api.runEngines(activeDate)
      await loadOverview(activeDate)
      await loadPool(activeDate || overview?.active_date || null)
    } finally {
      setRunningEngines(false)
    }
  }

  const handleSelectStockFromPerf = (code: string) => {
    setSelectedCode(code)
    setNav('workbench')
  }

  return (
    <div className="min-h-screen bg-[#0b0f17] text-slate-100">
      {/* 顶部终端导航栏 */}
      <header className="sticky top-0 z-30 border-b border-terminal-border bg-[#0b0f17]/95 backdrop-blur">
        <div className="mx-auto flex max-w-[1600px] flex-wrap items-center justify-between gap-3 px-4 py-2.5">
          <div className="flex items-center gap-5">
            <div className="flex items-center gap-2">
              <div className="flex h-7 w-7 items-center justify-center rounded-lg bg-gradient-to-br from-rose-500 to-amber-500 text-xs font-black text-white shadow">
                A
              </div>
              <div>
                <div className="text-sm font-bold tracking-tight text-white">A股选股池 · 双引擎复盘台</div>
                <div className="text-[10px] text-slate-400">短线题材连板 × 波段趋势突破 · 零成本本地库</div>
              </div>
            </div>

            <nav className="flex items-center gap-1 rounded-lg border border-terminal-border bg-terminal-panel p-0.5 text-xs">
              {[
                { id: 'workbench', label: '复盘 & 选股池', icon: Activity },
                { id: 'performance', label: '历史胜率追踪', icon: BarChart2 },
                { id: 'strategies', label: '策略参数', icon: Sliders },
                { id: 'sync', label: '数据同步中心', icon: Database },
              ].map((item) => {
                const Icon = item.icon
                const active = nav === item.id
                return (
                  <button
                    key={item.id}
                    onClick={() => setNav(item.id as NavTab)}
                    className={`flex items-center gap-1.5 rounded-md px-3 py-1.5 font-medium transition ${
                      active ? 'bg-slate-700/90 text-white' : 'text-slate-400 hover:text-slate-200'
                    }`}
                  >
                    <Icon className="h-3.5 w-3.5" />
                    <span>{item.label}</span>
                    {item.id === 'sync' && syncLiveRunning && (
                      <span className="h-2 w-2 animate-pulse rounded-full bg-sky-400" />
                    )}
                  </button>
                )
              })}
            </nav>
          </div>

          <div className="flex items-center gap-2 text-xs">
            {/* 复盘交易日选择 */}
            <div className="flex items-center gap-1.5 rounded-lg border border-terminal-border bg-terminal-panel px-2.5 py-1.5">
              <Calendar className="h-3.5 w-3.5 text-slate-400" />
              <select
                value={activeDate || overview?.active_date || ''}
                onChange={(e) => setActiveDate(e.target.value || null)}
                className="bg-transparent font-mono text-xs text-slate-100 focus:outline-none"
              >
                {(overview?.available_dates ?? []).length === 0 ? (
                  <option value="" className="bg-terminal-panel">
                    暂无交易日
                  </option>
                ) : (
                  overview!.available_dates.map((d) => (
                    <option key={d} value={d} className="bg-terminal-panel">
                      {d}
                    </option>
                  ))
                )}
              </select>
            </div>

            <button
              onClick={handleRerunEngines}
              disabled={runningEngines || !overview?.active_date}
              className="flex items-center gap-1.5 rounded-lg border border-terminal-border bg-terminal-panel px-3 py-1.5 font-medium text-slate-200 transition hover:border-slate-500 disabled:opacity-40"
              title="按当前策略参数重新计算所选交易日的选股池"
            >
              {runningEngines ? (
                <Loader2 className="h-3.5 w-3.5 animate-spin text-rose-400" />
              ) : (
                <Play className="h-3.5 w-3.5 text-rose-400" />
              )}
              <span>重算选股池</span>
            </button>

            <button
              onClick={() => setAuctionOpen(true)}
              disabled={!overview?.active_date}
              className="flex items-center gap-1.5 rounded-lg border border-amber-500/40 bg-amber-500/10 px-3 py-1.5 font-medium text-amber-200 transition hover:bg-amber-500/20 disabled:opacity-40"
              title="查看昨日炸板/烂板/断板标的的 9:25 集合竞价弱转强确认清单"
            >
              <Zap className="h-3.5 w-3.5 text-amber-400" />
              <span>竞价弱转强</span>
            </button>

            <button
              onClick={() => setBriefOpen(true)}
              disabled={!overview?.active_date}
              className="flex items-center gap-1.5 rounded-lg border border-terminal-border bg-terminal-panel px-3 py-1.5 font-medium text-slate-200 transition hover:border-slate-500 disabled:opacity-40"
            >
              <FileText className="h-3.5 w-3.5 text-amber-400" />
              <span>早报预览</span>
            </button>
          </div>
        </div>
      </header>

      {/* 主体内容区 */}
      <main className="mx-auto max-w-[1600px] px-4 py-4">
        {nav === 'workbench' && (
          <div className="space-y-3.5">
            <SentimentBar overview={overview} />
            <ThemeLadder
              overview={overview}
              selectedTheme={selectedTheme}
              onSelectTheme={(t) => {
                setSelectedTheme(t)
                if (t) setEngineFilter('short_term')
              }}
              onSelectStock={setSelectedCode}
            />

            {/* 核心双栏：左侧选股池 + 右侧交互式K线 */}
            <div className="grid grid-cols-1 items-start gap-3.5 xl:grid-cols-12">
              <div className="xl:col-span-7">
                <StockPoolTable
                  items={poolItems}
                  loading={poolLoading}
                  engine={engineFilter}
                  onEngineChange={setEngineFilter}
                  strategyCode={strategyFilter}
                  onStrategyChange={setStrategyFilter}
                  search={search}
                  onSearchChange={(v) => {
                    setSearch(v)
                    if (selectedTheme) setSelectedTheme(null)
                  }}
                  selectedCode={selectedCode}
                  onSelectStock={setSelectedCode}
                  shortTermCount={overview?.pool_counts.short_term ?? 0}
                  swingCount={overview?.pool_counts.swing ?? 0}
                  catalog={catalog}
                  byStrategyCounts={overview?.pool_counts.by_strategy ?? {}}
                />
              </div>
              <div className="xl:sticky xl:top-16 xl:col-span-5">
                <KlinePanel code={selectedCode} activeDate={activeDate || overview?.active_date} />
              </div>
            </div>
          </div>
        )}

        {nav === 'performance' && <PerformanceView onSelectStock={handleSelectStockFromPerf} />}

        {nav === 'strategies' && (
          <StrategySettingsView
            activeDate={activeDate || overview?.active_date || null}
            onSavedAndRerun={() => {
              loadOverview(activeDate)
              loadPool(activeDate || overview?.active_date || null)
            }}
          />
        )}

        {nav === 'sync' && (
          <SyncCenterView
            onSyncCompleted={() => {
              loadOverview(null)
            }}
          />
        )}
      </main>

      <footer className="mt-6 border-t border-terminal-border/60 py-3 text-center text-[11px] text-slate-500">
        数据来源：Baostock（前复权历史日线）+ AkShare（盘后增量/情绪/连板/龙虎榜）· 仅供个人量化复盘研究，不构成任何投资建议
      </footer>

      <BriefModal
        open={briefOpen}
        tradeDate={activeDate || overview?.active_date || null}
        onClose={() => setBriefOpen(false)}
      />

      <AuctionRadarModal
        open={auctionOpen}
        baseDate={activeDate || overview?.active_date || null}
        onClose={() => setAuctionOpen(false)}
        onSelectStock={(code) => {
          setSelectedCode(code)
          setNav('workbench')
        }}
      />
    </div>
  )
}
