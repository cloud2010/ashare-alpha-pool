import React, { useEffect, useState } from 'react'
import { X, Zap, RefreshCw, Loader2 } from 'lucide-react'
import { api } from '../api/client'
import type { AuctionRadarResponse } from '../types'

interface Props {
  open: boolean
  baseDate: string | null
  onClose: () => void
  onSelectStock: (code: string) => void
}

export const AuctionRadarModal: React.FC<Props> = ({ open, baseDate, onClose, onSelectStock }) => {
  const [data, setData] = useState<AuctionRadarResponse | null>(null)
  const [loading, setLoading] = useState(false)
  const [liveFetching, setLiveFetching] = useState(false)

  const load = async (live = false) => {
    if (live) setLiveFetching(true)
    else setLoading(true)
    try {
      const res = await api.getAuctionRadar(baseDate, live)
      setData(res)
    } finally {
      setLoading(false)
      setLiveFetching(false)
    }
  }

  useEffect(() => {
    if (open) load(false)
  }, [open, baseDate])

  if (!open) return null

  const modeBadge =
    data?.mode === 'live'
      ? 'bg-rose-500/20 text-rose-300 border-rose-500/40'
      : data?.mode === 'backtest'
        ? 'bg-sky-500/20 text-sky-300 border-sky-500/40'
        : 'bg-amber-500/20 text-amber-300 border-amber-500/40'

  const modeText =
    data?.mode === 'live'
      ? '实时 9:25 竞价快照'
      : data?.mode === 'backtest'
        ? `次日(${data.next_date})竞价复盘验证`
        : '明日 9:25 竞价观察计划'

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/75 p-4 backdrop-blur-sm">
      <div className="w-full max-w-5xl rounded-2xl border border-terminal-border bg-terminal-panel shadow-2xl">
        <div className="flex flex-wrap items-center justify-between gap-2 border-b border-terminal-border px-5 py-3.5">
          <div className="flex items-center gap-2.5">
            <Zap className="h-4 w-4 text-amber-400" />
            <div>
              <div className="flex items-center gap-2">
                <h3 className="text-sm font-semibold text-white">9:25 集合竞价弱转强雷达</h3>
                {data && (
                  <span className={`rounded-full border px-2 py-0.5 text-[11px] font-medium ${modeBadge}`}>
                    {modeText}
                  </span>
                )}
              </div>
              <p className="text-[11px] text-slate-400">
                基于 {data?.base_date || baseDate || '--'} 盘后炸板 / 烂板 / 高辨识度断板池，结合次日竞价高开幅度即时确认弱转强（点击任意行查看K线）
              </p>
            </div>
          </div>

          <div className="flex items-center gap-2">
            <button
              onClick={() => load(true)}
              disabled={liveFetching}
              className="flex items-center gap-1.5 rounded-lg bg-rose-600 px-3 py-1.5 text-xs font-medium text-white hover:bg-rose-500 disabled:opacity-50"
              title="交易日 9:25~9:29 集合竞价结束后点击，实时拉取全市场开盘竞价涨幅"
            >
              {liveFetching ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <RefreshCw className="h-3.5 w-3.5" />}
              <span>{liveFetching ? '拉取实时竞价中...' : '实时扫描 9:25 竞价'}</span>
            </button>
            <button onClick={onClose} className="rounded-lg p-1.5 text-slate-400 hover:bg-slate-800 hover:text-white">
              <X className="h-4 w-4" />
            </button>
          </div>
        </div>

        <div className="max-h-[540px] overflow-auto p-4">
          {loading ? (
            <div className="py-14 text-center text-xs text-slate-400">正在生成弱转强竞价观察列表...</div>
          ) : !data || data.items.length === 0 ? (
            <div className="py-14 text-center text-xs text-slate-500">当日暂无符合条件的炸板/烂板/断板弱转强种子标的</div>
          ) : (
            <table className="w-full text-left text-xs">
              <thead className="sticky top-0 bg-terminal-card text-[11px] text-slate-400">
                <tr className="border-b border-terminal-border">
                  <th className="px-3 py-2">标的 / 板块</th>
                  <th className="px-2.5 py-2">昨日弱势基因</th>
                  <th className="px-2.5 py-2 text-right">昨收 / 昨涨跌</th>
                  <th className="px-2.5 py-2 text-right">次日竞价开盘</th>
                  <th className="px-2.5 py-2 text-right">当日实盘涨跌</th>
                  <th className="px-3 py-2">弱转强判读</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-terminal-border/60 tabular-nums">
                {data.items.map((item) => {
                  const confirmed = item.status.includes('确认弱转强')
                  const abandon = item.status.includes('放弃')
                  return (
                    <tr
                      key={item.code}
                      onClick={() => {
                        onSelectStock(item.code)
                        onClose()
                      }}
                      className="cursor-pointer hover:bg-terminal-hover/70"
                    >
                      <td className="px-3 py-2.5">
                        <div className="flex items-center gap-1.5">
                          <span className="font-semibold text-slate-100">{item.name}</span>
                          <span className="font-mono text-[11px] text-slate-400">{item.code}</span>
                          {item.in_main_theme && (
                            <span className="rounded bg-rose-500/20 px-1.5 py-0.5 text-[10px] text-rose-300">主线</span>
                          )}
                        </div>
                        <div className="mt-0.5 text-[11px] text-slate-500">{item.industry}</div>
                      </td>
                      <td className="px-2.5 py-2.5 text-slate-300">{item.weak_type}</td>
                      <td className="px-2.5 py-2.5 text-right">
                        <span className="text-slate-200">{item.prev_close?.toFixed(2) ?? '--'}</span>
                        <span
                          className={`ml-1.5 ${(item.prev_pct_chg ?? 0) >= 0 ? 'text-rose-400' : 'text-emerald-400'}`}
                        >
                          {item.prev_pct_chg != null ? `${item.prev_pct_chg > 0 ? '+' : ''}${item.prev_pct_chg.toFixed(1)}%` : ''}
                        </span>
                      </td>
                      <td className="px-2.5 py-2.5 text-right">
                        {item.open_pct != null ? (
                          <span className={`font-semibold ${item.open_pct >= 0 ? 'text-rose-400' : 'text-emerald-400'}`}>
                            {item.open_pct > 0 ? '+' : ''}
                            {item.open_pct.toFixed(2)}%
                          </span>
                        ) : (
                          <span className="text-slate-500">待开盘</span>
                        )}
                      </td>
                      <td className="px-2.5 py-2.5 text-right">
                        {item.curr_pct != null ? (
                          <span className={item.curr_pct >= 0 ? 'text-rose-400' : 'text-emerald-400'}>
                            {item.curr_pct > 0 ? '+' : ''}
                            {item.curr_pct.toFixed(2)}%
                          </span>
                        ) : (
                          <span className="text-slate-500">--</span>
                        )}
                      </td>
                      <td className="px-3 py-2.5">
                        <span
                          className={`inline-block rounded px-2 py-0.5 text-[11px] font-medium ${
                            confirmed
                              ? 'border border-rose-500/50 bg-rose-500/20 text-rose-200'
                              : abandon
                                ? 'bg-slate-800 text-slate-500'
                                : 'bg-amber-500/15 text-amber-300'
                          }`}
                        >
                          {item.status}
                        </span>
                        <div className="mt-0.5 text-[10px] text-slate-500">{item.watch_rule}</div>
                      </td>
                    </tr>
                  )
                })}
              </tbody>
            </table>
          )}
        </div>
      </div>
    </div>
  )
}
