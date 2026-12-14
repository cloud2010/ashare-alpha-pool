import React, { useEffect, useState } from 'react'
import { RefreshCw, Award, TrendingUp } from 'lucide-react'
import { api } from '../api/client'
import type { PerfRecordItem, PerfSummaryResponse } from '../types'

interface Props {
  onSelectStock: (code: string) => void
}

function fmtPct(v: number | null) {
  if (v == null) return '--'
  return `${v > 0 ? '+' : ''}${v.toFixed(2)}%`
}

function pctClass(v: number | null) {
  if (v == null) return 'text-slate-500'
  return v > 0 ? 'text-rose-600 dark:text-rose-400' : v < 0 ? 'text-emerald-600 dark:text-emerald-400' : 'text-slate-700 dark:text-slate-300'
}

export const PerformanceView: React.FC<Props> = ({ onSelectStock }) => {
  const [engine, setEngine] = useState<'all' | 'short_term' | 'swing'>('all')
  const [summary, setSummary] = useState<PerfSummaryResponse | null>(null)
  const [records, setRecords] = useState<PerfRecordItem[]>([])
  const [loading, setLoading] = useState(false)
  const [recalcing, setRecalcing] = useState(false)

  const loadData = async (eng: string) => {
    setLoading(true)
    try {
      const [s, r] = await Promise.all([api.getPerfSummary(eng, 45), api.getPerfRecords(eng, 'all', 120)])
      setSummary(s)
      setRecords(r.items)
    } finally {
      setLoading(false)
    }
  }

  useEffect(() => {
    loadData(engine)
  }, [engine])

  const handleRecalc = async () => {
    setRecalcing(true)
    try {
      await api.recalcPerformance()
      await loadData(engine)
    } finally {
      setRecalcing(false)
    }
  }

  const ov = summary?.overall

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="flex rounded-lg border border-terminal-border bg-terminal-panel p-0.5 text-xs">
          {(['all', 'short_term', 'swing'] as const).map((e) => (
            <button
              key={e}
              onClick={() => setEngine(e)}
              className={`rounded-md px-3.5 py-1.5 font-medium transition ${
                engine === e ? 'bg-slate-200 dark:bg-slate-700 text-slate-900 dark:text-white' : 'text-slate-500 dark:text-slate-400 hover:text-slate-800 dark:hover:text-slate-200'
              }`}
            >
              {e === 'all' ? '全部引擎' : e === 'short_term' ? '短线题材 / 连板' : '波段趋势突破'}
            </button>
          ))}
        </div>

        <button
          onClick={handleRecalc}
          disabled={recalcing}
          className="flex items-center gap-1.5 rounded-lg border border-terminal-border bg-terminal-panel px-3 py-1.5 text-xs font-medium text-slate-800 dark:text-slate-200 hover:border-slate-400 dark:hover:border-slate-500 disabled:opacity-50"
        >
          <RefreshCw className={`h-3.5 w-3.5 ${recalcing ? 'animate-spin' : ''}`} />
          <span>{recalcing ? '正在回填收益...' : '重新回填 T+1/T+5 收益'}</span>
        </button>
      </div>

      {/* 汇总 KPI */}
      <div className="grid grid-cols-2 gap-3 lg:grid-cols-6">
        <div className="rounded-xl border border-terminal-border bg-terminal-panel p-3.5">
          <div className="text-xs text-slate-500 dark:text-slate-400">有效追踪样本</div>
          <div className="mt-1.5 text-xl font-bold text-slate-900 dark:text-slate-100 tabular-nums">{ov?.sample_count ?? 0}</div>
          <div className="mt-1 text-[11px] text-slate-500">已产生次日行情的标的</div>
        </div>

        <div className="rounded-xl border border-terminal-border bg-terminal-panel p-3.5">
          <div className="text-xs text-slate-500 dark:text-slate-400">次日开盘溢价均值</div>
          <div className={`mt-1.5 text-xl font-bold tabular-nums ${pctClass(ov?.t1_open_avg ?? null)}`}>
            {fmtPct(ov?.t1_open_avg ?? null)}
          </div>
          <div className="mt-1 text-[11px] text-slate-500">
            最高冲高 {fmtPct(ov?.t1_high_avg ?? null)}
          </div>
        </div>

        <div className="rounded-xl border border-terminal-border bg-terminal-panel p-3.5">
          <div className="text-xs text-slate-500 dark:text-slate-400">T+1 收盘均值 / 胜率</div>
          <div className={`mt-1.5 text-xl font-bold tabular-nums ${pctClass(ov?.t1_close_avg ?? null)}`}>
            {fmtPct(ov?.t1_close_avg ?? null)}
          </div>
          <div className="mt-1 text-[11px] text-slate-500 dark:text-slate-400 tabular-nums">
            胜率 {ov?.t1_win_rate != null ? `${ov.t1_win_rate}%` : '--'} · 涨停晋级{' '}
            {ov?.t1_promote_rate != null ? `${ov.t1_promote_rate}%` : '--'}
          </div>
        </div>

        <div className="rounded-xl border border-terminal-border bg-terminal-panel p-3.5">
          <div className="text-xs text-slate-500 dark:text-slate-400">T+3 收盘均值</div>
          <div className={`mt-1.5 text-xl font-bold tabular-nums ${pctClass(ov?.t3_close_avg ?? null)}`}>
            {fmtPct(ov?.t3_close_avg ?? null)}
          </div>
          <div className="mt-1 text-[11px] text-slate-500 dark:text-slate-400 tabular-nums">
            胜率 {ov?.t3_win_rate != null ? `${ov.t3_win_rate}%` : '--'}
          </div>
        </div>

        <div className="rounded-xl border border-terminal-border bg-terminal-panel p-3.5">
          <div className="text-xs text-slate-500 dark:text-slate-400">T+5 收盘均值</div>
          <div className={`mt-1.5 text-xl font-bold tabular-nums ${pctClass(ov?.t5_close_avg ?? null)}`}>
            {fmtPct(ov?.t5_close_avg ?? null)}
          </div>
          <div className="mt-1 text-[11px] text-slate-500 dark:text-slate-400 tabular-nums">
            胜率 {ov?.t5_win_rate != null ? `${ov.t5_win_rate}%` : '--'}
          </div>
        </div>

        <div className="rounded-xl border border-terminal-border bg-terminal-panel p-3.5">
          <div className="text-xs text-slate-500 dark:text-slate-400">5日最大涨幅 / 回撤</div>
          <div className="mt-1.5 text-xl font-bold text-rose-600 dark:text-rose-400 tabular-nums">
            {fmtPct(ov?.max_gain_5d_avg ?? null)}
          </div>
          <div className="mt-1 text-[11px] text-emerald-600 dark:text-emerald-400 tabular-nums">
            平均最大回撤 {fmtPct(ov?.max_drawdown_5d_avg ?? null)}
          </div>
        </div>
      </div>

      {/* 分策略对比表 */}
      <div className="rounded-xl border border-terminal-border bg-terminal-panel p-4">
        <div className="mb-3 flex items-center gap-1.5 text-xs font-semibold text-slate-800 dark:text-slate-200">
          <Award className="h-4 w-4 text-amber-600 dark:text-amber-400" />
          <span>各子策略实盘表现对比（验证哪套逻辑最赚钱）</span>
        </div>
        <div className="overflow-x-auto">
          <table className="w-full text-left text-xs">
            <thead className="border-b border-terminal-border text-[11px] text-slate-500 dark:text-slate-400">
              <tr>
                <th className="py-2 pr-3">子策略</th>
                <th className="px-2 py-2 text-right">样本数</th>
                <th className="px-2 py-2 text-right">次日开盘溢价</th>
                <th className="px-2 py-2 text-right">次日最高冲高</th>
                <th className="px-2 py-2 text-right">T+1收盘/胜率</th>
                <th className="px-2 py-2 text-right">次日晋级率</th>
                <th className="px-2 py-2 text-right">T+3收益</th>
                <th className="px-2 py-2 text-right">T+5收益/胜率</th>
                <th className="px-2 py-2 text-right">5日极值(涨/跌)</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-terminal-border/60 tabular-nums">
              {(summary?.by_strategy ?? []).length === 0 ? (
                <tr>
                  <td colSpan={9} className="py-8 text-center text-slate-500">
                    暂无历史追踪数据（需要至少 2 个交易日的日线数据才能自动回填次日表现）
                  </td>
                </tr>
              ) : (
                summary!.by_strategy.map((st) => (
                  <tr key={st.strategy_code} className="hover:bg-terminal-hover/50">
                    <td className="py-2.5 pr-3">
                      <span
                        className={`mr-1.5 inline-block h-2 w-2 rounded-full ${
                          st.engine === 'short_term' ? 'bg-rose-400' : 'bg-sky-400'
                        }`}
                      />
                      <span className="font-medium text-slate-900 dark:text-slate-100">{st.strategy_name}</span>
                    </td>
                    <td className="px-2 py-2.5 text-right text-slate-700 dark:text-slate-300">{st.sample_count}</td>
                    <td className={`px-2 py-2.5 text-right font-medium ${pctClass(st.t1_open_avg)}`}>
                      {fmtPct(st.t1_open_avg)}
                    </td>
                    <td className={`px-2 py-2.5 text-right ${pctClass(st.t1_high_avg)}`}>
                      {fmtPct(st.t1_high_avg)}
                    </td>
                    <td className="px-2 py-2.5 text-right">
                      <span className={`font-medium ${pctClass(st.t1_close_avg)}`}>{fmtPct(st.t1_close_avg)}</span>
                      <span className="ml-1 text-[11px] text-slate-500">
                        ({st.t1_win_rate != null ? `${st.t1_win_rate}%` : '--'})
                      </span>
                    </td>
                    <td className="px-2 py-2.5 text-right text-amber-700 dark:text-amber-300">
                      {st.t1_promote_rate != null ? `${st.t1_promote_rate}%` : '--'}
                    </td>
                    <td className={`px-2 py-2.5 text-right ${pctClass(st.t3_close_avg)}`}>{fmtPct(st.t3_close_avg)}</td>
                    <td className="px-2 py-2.5 text-right">
                      <span className={`font-medium ${pctClass(st.t5_close_avg)}`}>{fmtPct(st.t5_close_avg)}</span>
                      <span className="ml-1 text-[11px] text-slate-500">
                        ({st.t5_win_rate != null ? `${st.t5_win_rate}%` : '--'})
                      </span>
                    </td>
                    <td className="px-2 py-2.5 text-right">
                      <span className="text-rose-600 dark:text-rose-400">{fmtPct(st.max_gain_5d_avg)}</span>
                      <span className="mx-1 text-slate-400 dark:text-slate-600">/</span>
                      <span className="text-emerald-600 dark:text-emerald-400">{fmtPct(st.max_drawdown_5d_avg)}</span>
                    </td>
                  </tr>
                ))
              )}
            </tbody>
          </table>
        </div>
      </div>

      {/* 历史逐笔跟踪明细 */}
      <div className="rounded-xl border border-terminal-border bg-terminal-panel p-4">
        <div className="mb-3 flex items-center gap-1.5 text-xs font-semibold text-slate-800 dark:text-slate-200">
          <TrendingUp className="h-4 w-4 text-sky-600 dark:text-sky-400" />
          <span>历史入选标的收益追踪明细（点击行查看 K 线）</span>
        </div>
        <div className="max-h-[420px] overflow-auto">
          <table className="w-full text-left text-xs">
            <thead className="sticky top-0 bg-terminal-card text-[11px] text-slate-500 dark:text-slate-400">
              <tr className="border-b border-terminal-border">
                <th className="px-2.5 py-2">信号日</th>
                <th className="px-2.5 py-2">标的</th>
                <th className="px-2.5 py-2">命中策略</th>
                <th className="px-2.5 py-2 text-right">基准价</th>
                <th className="px-2.5 py-2 text-right">T+1开盘</th>
                <th className="px-2.5 py-2 text-right">T+1最高</th>
                <th className="px-2.5 py-2 text-right">T+1收盘</th>
                <th className="px-2.5 py-2 text-right">T+3收盘</th>
                <th className="px-2.5 py-2 text-right">T+5收盘</th>
                <th className="px-2.5 py-2 text-right">5日最高/回撤</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-terminal-border/60 tabular-nums">
              {loading ? (
                <tr>
                  <td colSpan={10} className="py-10 text-center text-slate-500 dark:text-slate-400">
                    加载中...
                  </td>
                </tr>
              ) : records.length === 0 ? (
                <tr>
                  <td colSpan={10} className="py-10 text-center text-slate-500">
                    暂无历史明细记录
                  </td>
                </tr>
              ) : (
                records.map((r) => (
                  <tr
                    key={r.pick_id}
                    onClick={() => onSelectStock(r.code)}
                    className="cursor-pointer hover:bg-terminal-hover/70"
                  >
                    <td className="px-2.5 py-2 font-mono text-[11px] text-slate-500 dark:text-slate-400">{r.trade_date}</td>
                    <td className="px-2.5 py-2">
                      <span className="font-medium text-slate-900 dark:text-slate-100">{r.name}</span>
                      <span className="ml-1.5 font-mono text-[11px] text-slate-500">{r.code}</span>
                    </td>
                    <td className="px-2.5 py-2 text-slate-700 dark:text-slate-300">
                      {r.strategy_name}
                      {r.t1_promoted && (
                        <span className="ml-1.5 rounded bg-rose-500/20 px-1 py-0.5 text-[10px] text-rose-700 dark:text-rose-300">
                          次日连板
                        </span>
                      )}
                    </td>
                    <td className="px-2.5 py-2 text-right text-slate-700 dark:text-slate-300">{r.entry_close.toFixed(2)}</td>
                    <td className={`px-2.5 py-2 text-right ${pctClass(r.t1_open_pct)}`}>{fmtPct(r.t1_open_pct)}</td>
                    <td className={`px-2.5 py-2 text-right ${pctClass(r.t1_high_pct)}`}>{fmtPct(r.t1_high_pct)}</td>
                    <td className={`px-2.5 py-2 text-right font-medium ${pctClass(r.t1_close_pct)}`}>
                      {fmtPct(r.t1_close_pct)}
                    </td>
                    <td className={`px-2.5 py-2 text-right ${pctClass(r.t3_close_pct)}`}>{fmtPct(r.t3_close_pct)}</td>
                    <td className={`px-2.5 py-2 text-right ${pctClass(r.t5_close_pct)}`}>{fmtPct(r.t5_close_pct)}</td>
                    <td className="px-2.5 py-2 text-right">
                      <span className="text-rose-600 dark:text-rose-400">{fmtPct(r.max_gain_5d)}</span>
                      <span className="mx-1 text-slate-400 dark:text-slate-600">/</span>
                      <span className="text-emerald-600 dark:text-emerald-400">{fmtPct(r.max_drawdown_5d)}</span>
                    </td>
                  </tr>
                ))
              )}
            </tbody>
          </table>
        </div>
      </div>
    </div>
  )
}
