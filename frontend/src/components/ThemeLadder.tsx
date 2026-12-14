import React, { useState } from 'react'
import { Layers, Trophy } from 'lucide-react'
import type { OverviewResponse } from '../types'

interface Props {
  overview: OverviewResponse | null
  selectedTheme: string | null
  onSelectTheme: (theme: string | null) => void
  onSelectStock: (code: string) => void
}

export const ThemeLadder: React.FC<Props> = ({
  overview,
  selectedTheme,
  onSelectTheme,
  onSelectStock,
}) => {
  const [rightTab, setRightTab] = useState<'ladder' | 'concepts'>('ladder')
  const themes = overview?.top_themes ?? []
  const ladder = overview?.ladder ?? []
  const concepts = overview?.top_concepts ?? []

  if (!overview?.active_date) return null

  return (
    <div className="grid grid-cols-1 gap-3 lg:grid-cols-12">
      {/* 左侧：今日主线题材 */}
      <div className="rounded-xl border border-terminal-border bg-terminal-panel p-3.5 lg:col-span-5">
        <div className="mb-2.5 flex items-center justify-between">
          <div className="flex items-center gap-1.5 text-xs font-semibold text-slate-800 dark:text-slate-200">
            <Trophy className="h-3.5 w-3.5 text-amber-500 dark:text-amber-400" />
            <span>今日主线题材（按涨停密度排序）</span>
          </div>
          {selectedTheme && (
            <button
              onClick={() => onSelectTheme(null)}
              className="text-xs font-medium text-sky-600 hover:text-sky-500 dark:text-sky-400 dark:hover:text-sky-300"
            >
              清除题材筛选
            </button>
          )}
        </div>

        {themes.length === 0 ? (
          <div className="py-6 text-center text-xs text-slate-500">暂无主线题材数据</div>
        ) : (
          <div className="grid grid-cols-1 gap-1.5 sm:grid-cols-2">
            {themes.slice(0, 8).map((t, idx) => {
              const active = selectedTheme === t.name
              return (
                <button
                  key={t.name}
                  onClick={() => onSelectTheme(active ? null : t.name)}
                  className={`flex items-center justify-between rounded-lg border px-2.5 py-2 text-left transition ${
                    active
                      ? 'border-rose-500/60 bg-rose-50 dark:bg-rose-500/15'
                      : 'border-terminal-border bg-terminal-card hover:border-slate-400 dark:hover:border-slate-600'
                  }`}
                >
                  <div className="min-w-0">
                    <div className="flex items-center gap-1.5">
                      <span
                        className={`inline-flex h-4 w-4 items-center justify-center rounded text-[10px] font-bold ${
                          idx < 3
                            ? 'bg-rose-100 text-rose-700 dark:bg-rose-500/25 dark:text-rose-300'
                            : 'bg-slate-200 text-slate-700 dark:bg-slate-700 dark:text-slate-300'
                        }`}
                      >
                        {idx + 1}
                      </span>
                      <span className="truncate text-xs font-medium text-slate-900 dark:text-slate-100">{t.name}</span>
                    </div>
                    <div className="mt-1 truncate text-[11px] text-slate-500 dark:text-slate-400">
                      龙: {t.leader_name} ({t.leader_days}板)
                    </div>
                  </div>
                  <div className="ml-2 shrink-0 text-right tabular-nums">
                    <div className="text-xs font-bold text-rose-600 dark:text-rose-400">{t.zt_count} 涨停</div>
                    {t.sector_pct != null && (
                      <div
                        className={`text-[11px] ${
                          t.sector_pct >= 0 ? 'text-rose-500 dark:text-rose-300' : 'text-emerald-600 dark:text-emerald-400'
                        }`}
                      >
                        {t.sector_pct > 0 ? '+' : ''}
                        {t.sector_pct}%
                      </div>
                    )}
                  </div>
                </button>
              )
            })}
          </div>
        )}
      </div>

      {/* 右侧：连板天梯 / 概念涨幅榜切换 */}
      <div className="rounded-xl border border-terminal-border bg-terminal-panel p-3.5 lg:col-span-7">
        <div className="mb-2.5 flex items-center justify-between">
          <div className="flex items-center gap-1.5 text-xs font-semibold text-slate-800 dark:text-slate-200">
            <Layers className="h-3.5 w-3.5 text-rose-500 dark:text-rose-400" />
            <span>{rightTab === 'ladder' ? `连板天梯（首板 ${overview.first_board_count} 家）` : '同花顺概念板块领涨榜'}</span>
          </div>
          <div className="flex rounded-lg border border-terminal-border bg-terminal-bg p-0.5 text-xs">
            <button
              onClick={() => setRightTab('ladder')}
              className={`rounded-md px-2.5 py-0.5 transition ${
                rightTab === 'ladder'
                  ? 'bg-white font-medium text-slate-900 shadow-sm dark:bg-slate-700 dark:text-white'
                  : 'text-slate-500 hover:text-slate-900 dark:text-slate-400 dark:hover:text-slate-200'
              }`}
            >
              连板梯队
            </button>
            <button
              onClick={() => setRightTab('concepts')}
              className={`rounded-md px-2.5 py-0.5 transition ${
                rightTab === 'concepts'
                  ? 'bg-white font-medium text-slate-900 shadow-sm dark:bg-slate-700 dark:text-white'
                  : 'text-slate-500 hover:text-slate-900 dark:text-slate-400 dark:hover:text-slate-200'
              }`}
            >
              概念领涨
            </button>
          </div>
        </div>

        {rightTab === 'ladder' ? (
          ladder.length === 0 ? (
            <div className="py-6 text-center text-xs text-slate-500">当日暂无 2 连板及以上个股</div>
          ) : (
            <div className="max-h-44 space-y-1.5 overflow-y-auto pr-1">
              {ladder.map((grp) => (
                <div
                  key={grp.days}
                  className="flex items-start gap-2.5 rounded-lg border border-terminal-border/80 bg-terminal-card px-2.5 py-1.5"
                >
                  <span
                    className={`mt-0.5 shrink-0 rounded border px-2 py-0.5 text-xs font-bold tabular-nums ${
                      grp.days >= 4
                        ? 'border-rose-300 bg-rose-100 text-rose-700 dark:border-rose-500/40 dark:bg-rose-500/25 dark:text-rose-300'
                        : grp.days === 3
                          ? 'border-orange-300 bg-orange-100 text-orange-700 dark:border-orange-500/30 dark:bg-orange-500/20 dark:text-orange-300'
                          : 'border-amber-300 bg-amber-100 text-amber-800 dark:border-amber-500/25 dark:bg-amber-500/15 dark:text-amber-300'
                    }`}
                  >
                    {grp.days}板 ({grp.count})
                  </span>
                  <div className="flex flex-wrap gap-1.5">
                    {grp.stocks.map((st) => (
                      <button
                        key={st.code}
                        onClick={() => onSelectStock(st.code)}
                        title={`${st.code} ${st.name} | ${st.industry} | 首封 ${st.first_seal_time || '--'} | 封单 ${st.sealed_wan}万 | 换手 ${st.turnover ?? '--'}%`}
                        className="group flex items-center gap-1 rounded border border-slate-200 bg-white px-2 py-0.5 text-xs transition hover:border-rose-400 dark:border-slate-700/80 dark:bg-terminal-bg dark:hover:border-rose-500/60"
                      >
                        <span className="font-medium text-slate-800 group-hover:text-rose-600 dark:text-slate-100 dark:group-hover:text-rose-300">
                          {st.name}
                        </span>
                        <span className="text-[10px] text-slate-500">{st.industry}</span>
                      </button>
                    ))}
                  </div>
                </div>
              ))}
            </div>
          )
        ) : (
          <div className="grid max-h-44 grid-cols-2 gap-1.5 overflow-y-auto pr-1 sm:grid-cols-3">
            {concepts.map((c) => (
              <div
                key={c.name}
                className="rounded-lg border border-terminal-border bg-terminal-card px-2.5 py-1.5 text-xs"
              >
                <div className="flex items-center justify-between gap-1">
                  <span className="truncate font-medium text-slate-900 dark:text-slate-100">{c.name}</span>
                  <span
                    className={`shrink-0 font-semibold tabular-nums ${
                      (c.pct_chg ?? 0) >= 0 ? 'text-rose-600 dark:text-rose-400' : 'text-emerald-600 dark:text-emerald-400'
                    }`}
                  >
                    {c.pct_chg != null ? `${c.pct_chg > 0 ? '+' : ''}${c.pct_chg}%` : '--'}
                  </span>
                </div>
                {c.leader_name && (
                  <div className="mt-0.5 flex items-center justify-between text-[11px] text-slate-500 dark:text-slate-400">
                    <span className="truncate">领: {c.leader_name}</span>
                    <span className="tabular-nums text-rose-500 dark:text-rose-300/90">
                      {c.leader_pct != null ? `${c.leader_pct > 0 ? '+' : ''}${c.leader_pct}%` : ''}
                    </span>
                  </div>
                )}
              </div>
            ))}
          </div>
        )}
      </div>
    </div>
  )
}
