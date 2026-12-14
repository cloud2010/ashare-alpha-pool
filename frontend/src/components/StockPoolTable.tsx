import React, { useState } from 'react'
import { Copy, Check, Search, AlertTriangle, Sparkles } from 'lucide-react'
import type { PoolPickItem, StrategyCatalogItem } from '../types'

interface Props {
  items: PoolPickItem[]
  loading: boolean
  engine: string
  onEngineChange: (v: string) => void
  strategyCode: string
  onStrategyChange: (v: string) => void
  search: string
  onSearchChange: (v: string) => void
  selectedCode: string | null
  onSelectStock: (code: string) => void
  shortTermCount: number
  swingCount: number
  catalog: StrategyCatalogItem[]
  byStrategyCounts: Record<string, number>
}

export const StockPoolTable: React.FC<Props> = ({
  items,
  loading,
  engine,
  onEngineChange,
  strategyCode,
  onStrategyChange,
  search,
  onSearchChange,
  selectedCode,
  onSelectStock,
  shortTermCount,
  swingCount,
  catalog,
  byStrategyCounts,
}) => {
  const [copied, setCopied] = useState(false)
  const [onlyResonance, setOnlyResonance] = useState(false)

  const filteredItems = onlyResonance
    ? items.filter((i) => (i.metrics?.resonance_count ?? 1) >= 2)
    : items

  const handleCopyCodes = async () => {
    const uniqueCodes = Array.from(new Set(filteredItems.map((i) => i.code)))
    if (uniqueCodes.length === 0) return
    await navigator.clipboard.writeText(uniqueCodes.join('\n'))
    setCopied(true)
    setTimeout(() => setCopied(false), 1800)
  }

  const visibleStrategies = catalog.filter(
    (s) => engine === 'all' || s.engine === engine,
  )

  return (
    <div className="rounded-xl border border-terminal-border bg-terminal-panel">
      {/* 顶部过滤栏 */}
      <div className="border-b border-terminal-border p-3.5">
        <div className="flex flex-wrap items-center justify-between gap-2.5">
          {/* 引擎切换 */}
          <div className="flex items-center rounded-lg border border-terminal-border bg-terminal-bg p-0.5 text-xs">
            <button
              onClick={() => {
                onEngineChange('all')
                onStrategyChange('all')
              }}
              className={`rounded-md px-3 py-1.5 font-medium transition ${
                engine === 'all'
                  ? 'bg-white text-slate-900 shadow-sm dark:bg-slate-700 dark:text-white'
                  : 'text-slate-500 hover:text-slate-900 dark:text-slate-400 dark:hover:text-slate-200'
              }`}
            >
              全部 ({shortTermCount + swingCount})
            </button>
            <button
              onClick={() => {
                onEngineChange('short_term')
                onStrategyChange('all')
              }}
              className={`rounded-md px-3 py-1.5 font-medium transition ${
                engine === 'short_term'
                  ? 'bg-rose-50 text-rose-700 shadow-sm dark:bg-rose-500/25 dark:text-rose-200'
                  : 'text-slate-500 hover:text-slate-900 dark:text-slate-400 dark:hover:text-slate-200'
              }`}
            >
              短线题材 / 连板 ({shortTermCount})
            </button>
            <button
              onClick={() => {
                onEngineChange('swing')
                onStrategyChange('all')
              }}
              className={`rounded-md px-3 py-1.5 font-medium transition ${
                engine === 'swing'
                  ? 'bg-sky-50 text-sky-700 shadow-sm dark:bg-sky-500/25 dark:text-sky-200'
                  : 'text-slate-500 hover:text-slate-900 dark:text-slate-400 dark:hover:text-slate-200'
              }`}
            >
              波段趋势突破 ({swingCount})
            </button>
          </div>

          {/* 共振筛选 & 搜索 & 一键复制 */}
          <div className="flex flex-wrap items-center gap-2">
            <button
              onClick={() => setOnlyResonance((v) => !v)}
              className={`flex items-center gap-1 rounded-lg border px-2.5 py-1.5 text-xs font-medium transition ${
                onlyResonance
                  ? 'border-amber-400 bg-amber-50 text-amber-800 dark:border-amber-500/60 dark:bg-amber-500/20 dark:text-amber-200'
                  : 'border-terminal-border bg-terminal-bg text-slate-600 hover:text-slate-900 dark:text-slate-400 dark:hover:text-slate-200'
              }`}
              title="仅看当日同时命中 2 个及以上策略的共振强势股"
            >
              <Sparkles className="h-3.5 w-3.5 text-amber-500 dark:text-amber-400" />
              <span>仅看共振</span>
            </button>

            <div className="relative">
              <Search className="pointer-events-none absolute left-2.5 top-2 h-3.5 w-3.5 text-slate-400 dark:text-slate-500" />
              <input
                value={search}
                onChange={(e) => onSearchChange(e.target.value)}
                placeholder="搜代码 / 名称 / 行业..."
                className="w-40 rounded-lg border border-terminal-border bg-terminal-bg py-1.5 pl-8 pr-2.5 text-xs text-slate-900 placeholder-slate-400 focus:border-sky-500 focus:outline-none dark:text-slate-200 dark:placeholder-slate-500"
              />
            </div>

            <button
              onClick={handleCopyCodes}
              disabled={filteredItems.length === 0}
              className="flex items-center gap-1.5 rounded-lg border border-terminal-border bg-terminal-card px-3 py-1.5 text-xs font-medium text-slate-700 transition hover:border-slate-400 dark:text-slate-200 dark:hover:border-slate-500 disabled:opacity-40"
              title="复制当前列表所有股票代码，可直接批量粘贴导入通达信/同花顺自选股"
            >
              {copied ? <Check className="h-3.5 w-3.5 text-emerald-500 dark:text-emerald-400" /> : <Copy className="h-3.5 w-3.5" />}
              <span>{copied ? '已复制代码' : '复制自选代码'}</span>
            </button>
          </div>
        </div>

        {/* 动态 15 子策略胶囊过滤 */}
        <div className="mt-2.5 flex flex-wrap gap-1.5">
          <button
            onClick={() => onStrategyChange('all')}
            className={`rounded-full border px-2.5 py-0.5 text-[11px] transition ${
              strategyCode === 'all'
                ? 'border-sky-500 bg-sky-50 font-medium text-sky-700 dark:border-sky-500/60 dark:bg-sky-500/20 dark:text-sky-200'
                : 'border-terminal-border bg-terminal-bg text-slate-600 hover:border-slate-400 hover:text-slate-900 dark:text-slate-400 dark:hover:border-slate-600 dark:hover:text-slate-200'
            }`}
          >
            全部子策略
          </button>
          {visibleStrategies.map((st) => {
            const cnt = byStrategyCounts[st.code] ?? 0
            return (
              <button
                key={st.code}
                onClick={() => onStrategyChange(st.code)}
                title={st.desc}
                className={`rounded-full border px-2.5 py-0.5 text-[11px] transition ${
                  strategyCode === st.code
                    ? st.engine === 'short_term'
                      ? 'border-rose-400 bg-rose-50 font-medium text-rose-700 dark:border-rose-500/60 dark:bg-rose-500/20 dark:text-rose-200'
                      : 'border-sky-400 bg-sky-50 font-medium text-sky-700 dark:border-sky-500/60 dark:bg-sky-500/20 dark:text-sky-200'
                    : 'border-terminal-border bg-terminal-bg text-slate-600 hover:border-slate-400 hover:text-slate-900 dark:text-slate-400 dark:hover:border-slate-600 dark:hover:text-slate-200'
                }`}
              >
                {st.name}
                {cnt > 0 && <span className="ml-1 tabular-nums opacity-75">({cnt})</span>}
              </button>
            )
          })}
        </div>
      </div>

      {/* 股票池表格 */}
      <div className="max-h-[640px] overflow-auto">
        {loading ? (
          <div className="py-16 text-center text-xs text-slate-500 dark:text-slate-400">正在加载选股池...</div>
        ) : filteredItems.length === 0 ? (
          <div className="py-16 text-center text-xs text-slate-500">
            当前筛选条件下暂无入选标的（可切换策略或前往「数据同步中心」扩大历史日线覆盖范围）
          </div>
        ) : (
          <table className="w-full border-collapse text-left text-xs">
            <thead className="sticky top-0 z-10 bg-terminal-card text-[11px] text-slate-500 dark:text-slate-400">
              <tr className="border-b border-terminal-border">
                <th className="px-3 py-2.5 font-medium">标的 / 行业</th>
                <th className="px-2.5 py-2.5 font-medium">命中策略</th>
                <th className="px-2.5 py-2.5 text-right font-medium">现价 / 涨幅</th>
                <th className="px-2.5 py-2.5 text-right font-medium">评分</th>
                <th className="px-3 py-2.5 font-medium">核心标签 & 排雷提示</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-terminal-border/70">
              {filteredItems.map((item) => {
                const isSelected = selectedCode === item.code
                const pct = item.pct_chg
                return (
                  <tr
                    key={`${item.id}-${item.code}`}
                    onClick={() => onSelectStock(item.code)}
                    className={`cursor-pointer transition ${
                      isSelected ? 'bg-sky-50/90 dark:bg-sky-500/15' : 'hover:bg-terminal-hover/70'
                    }`}
                  >
                    <td className="px-3 py-2.5 align-top">
                      <div className="flex items-center gap-1.5">
                        <span className="font-semibold text-slate-900 dark:text-slate-100">{item.name}</span>
                        <span className="font-mono text-[11px] text-slate-500 dark:text-slate-400">{item.code}</span>
                      </div>
                      <div className="mt-0.5 flex items-center gap-1.5 text-[11px] text-slate-500">
                        <span>{item.industry}</span>
                        {item.metrics?.circ_mv && <span>· {item.metrics.circ_mv}亿</span>}
                      </div>
                    </td>

                    <td className="px-2.5 py-2.5 align-top">
                      <span
                        className={`inline-block rounded border px-1.5 py-0.5 text-[11px] font-medium ${
                          item.engine === 'short_term'
                            ? 'border-rose-200 bg-rose-50 text-rose-700 dark:border-rose-500/30 dark:bg-rose-500/15 dark:text-rose-300'
                            : 'border-sky-200 bg-sky-50 text-sky-700 dark:border-sky-500/30 dark:bg-sky-500/15 dark:text-sky-300'
                        }`}
                      >
                        {item.strategy_name}
                      </span>
                      {item.performance && item.performance.t1_close_pct != null && (
                        <div className="mt-1 text-[10px] tabular-nums text-slate-500 dark:text-slate-400">
                          次日:{' '}
                          <span
                            className={
                              item.performance.t1_close_pct >= 0
                                ? 'font-medium text-rose-600 dark:text-rose-400'
                                : 'font-medium text-emerald-600 dark:text-emerald-400'
                            }
                          >
                            {item.performance.t1_close_pct > 0 ? '+' : ''}
                            {item.performance.t1_close_pct}%
                          </span>
                          {item.performance.t3_close_pct != null && (
                            <span className="ml-1.5">
                              3日:{' '}
                              <span
                                className={
                                  item.performance.t3_close_pct >= 0
                                    ? 'text-rose-600 dark:text-rose-400'
                                    : 'text-emerald-600 dark:text-emerald-400'
                                }
                              >
                                {item.performance.t3_close_pct > 0 ? '+' : ''}
                                {item.performance.t3_close_pct}%
                              </span>
                            </span>
                          )}
                        </div>
                      )}
                    </td>

                    <td className="px-2.5 py-2.5 text-right align-top tabular-nums">
                      <div className="font-medium text-slate-900 dark:text-slate-100">
                        {item.close != null ? item.close.toFixed(2) : '--'}
                      </div>
                      <div
                        className={`mt-0.5 font-semibold ${
                          pct == null
                            ? 'text-slate-400'
                            : pct >= 0
                              ? 'text-rose-600 dark:text-rose-400'
                              : 'text-emerald-600 dark:text-emerald-400'
                        }`}
                      >
                        {pct != null ? `${pct > 0 ? '+' : ''}${pct.toFixed(2)}%` : '--'}
                      </div>
                    </td>

                    <td className="px-2.5 py-2.5 text-right align-top tabular-nums">
                      <span
                        className={`inline-block rounded-md px-1.5 py-0.5 font-bold ${
                          item.priority === 'HIGH'
                            ? 'bg-amber-100 text-amber-800 dark:bg-amber-500/20 dark:text-amber-300'
                            : item.priority === 'MEDIUM'
                              ? 'bg-slate-200/80 text-slate-700 dark:bg-slate-700/80 dark:text-slate-200'
                              : 'bg-slate-100 text-slate-500 dark:bg-slate-800 dark:text-slate-400'
                        }`}
                      >
                        {item.score}
                      </span>
                    </td>

                    <td className="max-w-[300px] px-3 py-2.5 align-top">
                      <div className="flex flex-wrap gap-1">
                        {item.tags.slice(0, 5).map((t) => {
                          const isDual = t.includes('双引擎共振')
                          const isMulti = t.includes('多策略共振')
                          return (
                            <span
                              key={t}
                              className={`rounded px-1.5 py-0.5 text-[10px] ${
                                isDual
                                  ? 'border border-fuchsia-300 bg-fuchsia-100 font-semibold text-fuchsia-800 dark:border-fuchsia-500/50 dark:bg-fuchsia-500/20 dark:text-fuchsia-200'
                                  : isMulti
                                    ? 'border border-amber-300 bg-amber-100 font-medium text-amber-800 dark:border-amber-500/40 dark:bg-amber-500/15 dark:text-amber-200'
                                    : 'bg-slate-100 text-slate-700 dark:bg-slate-800/90 dark:text-slate-200'
                              }`}
                            >
                              {t}
                            </span>
                          )
                        })}
                        {item.risk_tags.map((r) => (
                          <span
                            key={r}
                            className="inline-flex items-center gap-0.5 rounded bg-amber-50 px-1.5 py-0.5 text-[10px] text-amber-700 dark:bg-amber-500/15 dark:text-amber-300"
                          >
                            <AlertTriangle className="h-2.5 w-2.5" />
                            {r}
                          </span>
                        ))}
                      </div>
                      <p className="mt-1 line-clamp-2 text-[11px] leading-relaxed text-slate-600 dark:text-slate-400">
                        {item.reason}
                      </p>
                    </td>
                  </tr>
                )
              })}
            </tbody>
          </table>
        )}
      </div>
    </div>
  )
}
