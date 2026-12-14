import React from 'react'
import { Flame, TrendingUp, Activity, BarChart3, Zap } from 'lucide-react'
import type { OverviewResponse } from '../types'

interface Props {
  overview: OverviewResponse | null
}

function stageBadge(stage: string) {
  switch (stage) {
    case '高潮':
      return 'bg-rose-500/15 text-rose-700 border-rose-300 dark:bg-rose-500/20 dark:text-rose-300 dark:border-rose-500/40'
    case '发酵':
      return 'bg-orange-500/15 text-orange-700 border-orange-300 dark:bg-orange-500/20 dark:text-orange-300 dark:border-orange-500/40'
    case '修复':
      return 'bg-amber-500/15 text-amber-700 border-amber-300 dark:bg-amber-500/20 dark:text-amber-300 dark:border-amber-500/40'
    case '分歧':
      return 'bg-sky-500/15 text-sky-700 border-sky-300 dark:bg-sky-500/20 dark:text-sky-300 dark:border-sky-500/40'
    case '退潮':
      return 'bg-emerald-500/15 text-emerald-700 border-emerald-300 dark:bg-emerald-500/20 dark:text-emerald-300 dark:border-emerald-500/40'
    case '冰点':
      return 'bg-teal-500/15 text-teal-700 border-teal-300 dark:bg-teal-500/20 dark:text-teal-300 dark:border-teal-500/40'
    default:
      return 'bg-slate-100 text-slate-700 border-slate-300 dark:bg-slate-700/50 dark:text-slate-300 dark:border-slate-600'
  }
}

export const SentimentBar: React.FC<Props> = ({ overview }) => {
  const s = overview?.sentiment
  const history = overview?.sentiment_history ?? []

  if (!s) {
    return (
      <div className="rounded-xl border border-terminal-border bg-terminal-panel p-4 text-sm text-slate-600 dark:text-slate-400">
        暂无当日情绪数据，请先前往「数据同步中心」执行一次同花顺实时/盘后同步。
      </div>
    )
  }

  const pctColor = (v: number | null) =>
    v == null
      ? 'text-slate-500 dark:text-slate-400'
      : v > 0
        ? 'text-rose-600 dark:text-rose-400'
        : v < 0
          ? 'text-emerald-600 dark:text-emerald-400'
          : 'text-slate-700 dark:text-slate-300'

  return (
    <div className="grid grid-cols-2 gap-3 lg:grid-cols-6">
      {/* 1. 情绪周期 & 温度 */}
      <div className="col-span-2 rounded-xl border border-terminal-border bg-terminal-panel p-3.5 lg:col-span-2">
        <div className="flex items-center justify-between">
          <div className="flex items-center gap-2 text-xs text-slate-500 dark:text-slate-400">
            <Flame className="h-3.5 w-3.5 text-rose-500 dark:text-rose-400" />
            <span>短线情绪周期</span>
            <span className={`rounded-full border px-2 py-0.5 text-xs font-medium ${stageBadge(s.emotion_stage)}`}>
              {s.emotion_stage}
            </span>
          </div>
          <span className="tabular-nums text-xl font-bold text-slate-900 dark:text-slate-100">
            {s.emotion_score}
            <span className="ml-0.5 text-xs font-normal text-slate-400 dark:text-slate-500">/100</span>
          </span>
        </div>
        <div className="mt-2.5 h-2 w-full overflow-hidden rounded-full bg-slate-200 dark:bg-slate-800">
          <div
            className="h-full rounded-full transition-all duration-500"
            style={{
              width: `${Math.min(100, Math.max(5, s.emotion_score))}%`,
              background:
                s.emotion_score >= 65
                  ? 'linear-gradient(90deg, #f59e0b, #f43f5e)'
                  : s.emotion_score >= 45
                    ? 'linear-gradient(90deg, #38bdf8, #f59e0b)'
                    : 'linear-gradient(90deg, #10b981, #0ea5e9)',
            }}
          />
        </div>
        {history.length > 1 && (
          <div className="mt-2.5 flex h-7 items-end gap-1">
            {history.map((h) => (
              <div
                key={h.trade_date}
                title={`${h.trade_date} 情绪${h.emotion_score}(${h.emotion_stage}) 涨停${h.zt_count} 炸板率${h.zb_rate}%`}
                className="flex-1 rounded-t transition-opacity hover:opacity-100"
                style={{
                  height: `${Math.max(18, h.emotion_score)}%`,
                  backgroundColor:
                    h.trade_date === s.trade_date
                      ? '#e11d48'
                      : h.emotion_score >= 65
                        ? 'rgba(244,63,94,0.48)'
                        : h.emotion_score >= 45
                          ? 'rgba(245,158,11,0.5)'
                          : 'rgba(16,185,129,0.5)',
                }}
              />
            ))}
          </div>
        )}
      </div>

      {/* 2. 涨停 / 跌停 / 炸板率 */}
      <div className="rounded-xl border border-terminal-border bg-terminal-panel p-3.5">
        <div className="flex items-center gap-1.5 text-xs text-slate-500 dark:text-slate-400">
          <Zap className="h-3.5 w-3.5 text-amber-500 dark:text-amber-400" />
          <span>涨跌停 / 炸板</span>
        </div>
        <div className="mt-2 flex items-baseline gap-2 tabular-nums">
          <span className="text-xl font-bold text-rose-600 dark:text-rose-400">{s.zt_count}</span>
          <span className="text-xs text-slate-500">涨停</span>
          <span className="text-base font-semibold text-emerald-600 dark:text-emerald-400">{s.dt_count}</span>
          <span className="text-xs text-slate-500">跌停</span>
        </div>
        <div className="mt-1.5 flex items-center justify-between text-xs text-slate-500 dark:text-slate-400 tabular-nums">
          <span>炸板 {s.zb_count} 家</span>
          <span className={s.zb_rate >= 35 ? 'font-medium text-emerald-600 dark:text-emerald-400' : 'text-slate-700 dark:text-slate-300'}>
            炸板率 {s.zb_rate}%
          </span>
        </div>
      </div>

      {/* 3. 最高连板空间 */}
      <div className="rounded-xl border border-terminal-border bg-terminal-panel p-3.5">
        <div className="flex items-center gap-1.5 text-xs text-slate-500 dark:text-slate-400">
          <TrendingUp className="h-3.5 w-3.5 text-rose-500 dark:text-rose-400" />
          <span>连板空间高度</span>
        </div>
        <div className="mt-2 flex items-baseline gap-1.5 tabular-nums">
          <span className="text-xl font-bold text-amber-600 dark:text-amber-300">{s.max_height}</span>
          <span className="text-xs text-slate-500 dark:text-slate-400">连板</span>
        </div>
        <div className="mt-1.5 truncate text-xs text-slate-700 dark:text-slate-300" title={s.max_height_stocks || '无连板'}>
          {s.max_height_stocks || '暂无连板高标'}
        </div>
      </div>

      {/* 4. 昨日涨停溢价 & 晋级率 */}
      <div className="rounded-xl border border-terminal-border bg-terminal-panel p-3.5">
        <div className="flex items-center gap-1.5 text-xs text-slate-500 dark:text-slate-400">
          <Activity className="h-3.5 w-3.5 text-sky-500 dark:text-sky-400" />
          <span>昨日涨停溢价</span>
        </div>
        <div className={`mt-2 text-xl font-bold tabular-nums ${pctColor(s.prev_zt_avg_pct)}`}>
          {s.prev_zt_avg_pct != null ? `${s.prev_zt_avg_pct > 0 ? '+' : ''}${s.prev_zt_avg_pct}%` : '--'}
        </div>
        <div className="mt-1.5 flex items-center justify-between text-xs text-slate-500 dark:text-slate-400 tabular-nums">
          <span>1进2 {s.promote_1to2_rate != null ? `${s.promote_1to2_rate}%` : '--'}</span>
          <span>2进3 {s.promote_2to3_rate != null ? `${s.promote_2to3_rate}%` : '--'}</span>
        </div>
      </div>

      {/* 5. 成交额 & 涨跌家数 */}
      <div className="rounded-xl border border-terminal-border bg-terminal-panel p-3.5">
        <div className="flex items-center gap-1.5 text-xs text-slate-500 dark:text-slate-400">
          <BarChart3 className="h-3.5 w-3.5 text-indigo-500 dark:text-indigo-400" />
          <span>两市量能 / 广度</span>
        </div>
        <div className="mt-2 text-xl font-bold text-slate-900 dark:text-slate-100 tabular-nums">
          {s.total_amount != null ? `${(s.total_amount / 10000).toFixed(2)}万亿` : '--'}
        </div>
        <div className="mt-1.5 flex items-center gap-2 text-xs tabular-nums">
          <span className="font-medium text-rose-600 dark:text-rose-400">涨 {s.up_count || '--'}</span>
          <span className="text-slate-400 dark:text-slate-600">/</span>
          <span className="font-medium text-emerald-600 dark:text-emerald-400">跌 {s.down_count || '--'}</span>
        </div>
      </div>
    </div>
  )
}
