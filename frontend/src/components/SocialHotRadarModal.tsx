import React, { useEffect, useMemo, useState } from 'react'
import { X, Flame, RefreshCw, Loader2, Copy, Check, AlertTriangle, TrendingUp } from 'lucide-react'
import { api } from '../api/client'
import type { SocialHotRadarResponse } from '../types'

interface Props {
  open: boolean
  tradeDate: string | null
  onClose: () => void
  onSelectStock: (code: string) => void
}

type HotFilter = 'all' | 'consensus' | 'surge' | 'attack' | 'warning'

export const SocialHotRadarModal: React.FC<Props> = ({ open, tradeDate, onClose, onSelectStock }) => {
  const [data, setData] = useState<SocialHotRadarResponse | null>(null)
  const [loading, setLoading] = useState(false)
  const [liveFetching, setLiveFetching] = useState(false)
  const [period, setPeriod] = useState<'hour' | 'day'>('hour')
  const [filter, setFilter] = useState<HotFilter>('all')
  const [copied, setCopied] = useState(false)

  const load = async (live = false, nextPeriod: 'hour' | 'day' = period) => {
    if (live) setLiveFetching(true)
    else setLoading(true)
    try {
      const res = await api.getSocialHotRadar(tradeDate, live, nextPeriod)
      setData(res)
    } finally {
      setLoading(false)
      setLiveFetching(false)
    }
  }

  useEffect(() => {
    if (open) {
      setFilter('all')
      load(false, period)
    }
  }, [open, tradeDate])

  const filteredItems = useMemo(() => {
    const list = data?.items ?? []
    switch (filter) {
      case 'consensus':
        return list.filter((x) => x.consensus_count >= 2)
      case 'surge':
        return list.filter((x) => x.is_new_surge)
      case 'attack':
        return list.filter((x) => !x.is_warning && (x.pct_chg ?? -99) >= 2.5)
      case 'warning':
        return list.filter((x) => x.is_warning)
      default:
        return list
    }
  }, [data, filter])

  const attackCount = useMemo(
    () => (data?.items ?? []).filter((x) => !x.is_warning && (x.pct_chg ?? -99) >= 2.5).length,
    [data],
  )

  if (!open) return null

  const handleCopy = async () => {
    const codes = Array.from(new Set(filteredItems.map((i) => i.code))).join('\n')
    if (!codes) return
    await navigator.clipboard.writeText(codes)
    setCopied(true)
    setTimeout(() => setCopied(false), 1800)
  }

  const thsOk = data?.platforms?.ths?.active ?? false
  const emOk = data?.platforms?.em?.active ?? false
  const xqOk = data?.platforms?.xq?.active ?? false
  const xqNote = data?.platforms?.xq?.note || '可选：在 ~/env 中配置 XQ_A_TOKEN 即自动启用雪球本周新增第三端'

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-slate-900/50 p-4 backdrop-blur-sm dark:bg-black/75">
      <div className="w-full max-w-6xl rounded-2xl border border-terminal-border bg-terminal-panel shadow-2xl">
        {/* 头部标题与操作栏 */}
        <div className="flex flex-wrap items-center justify-between gap-3 border-b border-terminal-border px-5 py-3.5">
          <div className="flex items-start gap-2.5">
            <Flame className="mt-0.5 h-5 w-5 text-orange-500 dark:text-orange-400" />
            <div>
              <div className="flex flex-wrap items-center gap-2">
                <h3 className="text-sm font-semibold text-slate-900 dark:text-white">
                  三端实时人气热榜雷达（同花顺 × 东方财富 × 雪球）
                </h3>
                {data && (
                  <span
                    className={`rounded-full border px-2 py-0.5 text-[11px] font-medium ${
                      data.mode === 'live'
                        ? 'border-orange-300 bg-orange-50 text-orange-700 dark:border-orange-500/40 dark:bg-orange-500/15 dark:text-orange-300'
                        : 'border-sky-300 bg-sky-50 text-sky-700 dark:border-sky-500/40 dark:bg-sky-500/15 dark:text-sky-300'
                    }`}
                  >
                    {data.mode === 'live'
                      ? data.period === 'hour'
                        ? '实时小时榜 · 盘中/14:45'
                        : '实时 24h 日榜'
                      : `落库快照 (${data.trade_date || '--'})`}
                  </span>
                )}
              </div>

              {/* 三平台实时接入状态条 */}
              <div className="mt-1 flex flex-wrap items-center gap-2 text-[11px]">
                <span
                  className={`rounded px-1.5 py-0.5 font-medium ${
                    thsOk
                      ? 'bg-emerald-50 text-emerald-700 dark:bg-emerald-500/15 dark:text-emerald-300'
                      : 'bg-slate-100 text-slate-500 dark:bg-slate-800 dark:text-slate-400'
                  }`}
                >
                  同花顺热榜+飙升 {thsOk ? '✓' : '未就绪'}
                </span>
                <span
                  className={`rounded px-1.5 py-0.5 font-medium ${
                    emOk
                      ? 'bg-emerald-50 text-emerald-700 dark:bg-emerald-500/15 dark:text-emerald-300'
                      : 'bg-slate-100 text-slate-500 dark:bg-slate-800 dark:text-slate-400'
                  }`}
                >
                  东方财富人气+飙升 {emOk ? '✓' : '未就绪'}
                </span>
                <span
                  title={xqNote}
                  className={`cursor-help rounded px-1.5 py-0.5 font-medium ${
                    xqOk
                      ? 'bg-emerald-50 text-emerald-700 dark:bg-emerald-500/15 dark:text-emerald-300'
                      : 'bg-amber-50 text-amber-700 dark:bg-amber-500/15 dark:text-amber-300'
                  }`}
                >
                  {xqOk ? '雪球本周新增 ✓' : '雪球待配 XQ_A_TOKEN（自动双端归一化）'}
                </span>
                {data?.fetched_at && (
                  <span className="font-mono text-[10px] text-slate-400 dark:text-slate-500">
                    更新 {data.fetched_at}
                  </span>
                )}
              </div>
            </div>
          </div>

          <div className="flex flex-wrap items-center gap-2">
            {/* 周期切换：小时实时榜(14:45) vs 24h 日榜 */}
            <div className="flex rounded-lg border border-terminal-border bg-terminal-card p-0.5 text-[11px]">
              {(
                [
                  ['hour', '小时实时'],
                  ['day', '24h日榜'],
                ] as const
              ).map(([p, label]) => (
                <button
                  key={p}
                  onClick={() => {
                    setPeriod(p)
                    load(true, p)
                  }}
                  disabled={liveFetching}
                  className={`rounded-md px-2.5 py-1 font-medium transition ${
                    period === p
                      ? 'bg-slate-900 text-white dark:bg-slate-700'
                      : 'text-slate-500 hover:text-slate-900 dark:text-slate-400 dark:hover:text-slate-200'
                  }`}
                >
                  {label}
                </button>
              ))}
            </div>

            <button
              onClick={() => load(true, period)}
              disabled={liveFetching}
              className="flex items-center gap-1.5 rounded-lg bg-orange-600 px-3 py-1.5 text-xs font-medium text-white hover:bg-orange-500 disabled:opacity-50"
              title="实时拉取同花顺热榜/飙升榜 + 东方财富人气/飙升榜 + 雪球(可选) 及百股毫秒级最新行情"
            >
              {liveFetching ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <RefreshCw className="h-3.5 w-3.5" />}
              <span>{liveFetching ? '实时扫描中...' : '实时刷新三端热榜'}</span>
            </button>

            <button
              onClick={handleCopy}
              disabled={filteredItems.length === 0}
              className="flex items-center gap-1 rounded-lg border border-terminal-border bg-terminal-card px-2.5 py-1.5 text-xs text-slate-700 hover:border-slate-400 disabled:opacity-40 dark:text-slate-200 dark:hover:border-slate-500"
              title="复制当前筛选列表股票代码"
            >
              {copied ? <Check className="h-3.5 w-3.5 text-emerald-500" /> : <Copy className="h-3.5 w-3.5" />}
              <span>{copied ? '已复制' : '复制代码'}</span>
            </button>

            <button
              onClick={onClose}
              className="rounded-lg p-1.5 text-slate-500 hover:bg-slate-100 hover:text-slate-900 dark:text-slate-400 dark:hover:bg-slate-800 dark:hover:text-white"
            >
              <X className="h-4 w-4" />
            </button>
          </div>
        </div>

        {/* 快捷筛选胶囊条 */}
        <div className="flex flex-wrap items-center justify-between gap-2 border-b border-terminal-border bg-terminal-card/60 px-5 py-2 text-xs">
          <div className="flex flex-wrap items-center gap-1.5">
            {(
              [
                ['all', `全部热股 (${data?.total ?? 0})`],
                ['consensus', `🔥多端共振 (${data?.consensus_count_2plus ?? 0})`],
                ['surge', `🚀新晋飙升 (${data?.surge_count ?? 0})`],
                ['attack', `⚡强攻机会 (${attackCount})`],
                ['warning', `⚠️避坑预警 (${data?.warning_count ?? 0})`],
              ] as Array<[HotFilter, string]>
            ).map(([k, label]) => (
              <button
                key={k}
                onClick={() => setFilter(k)}
                className={`rounded-full px-2.5 py-1 text-[11px] font-medium transition ${
                  filter === k
                    ? k === 'warning'
                      ? 'bg-rose-600 text-white'
                      : 'bg-slate-900 text-white dark:bg-orange-500/80 dark:text-white'
                    : 'border border-terminal-border bg-terminal-panel text-slate-600 hover:text-slate-900 dark:text-slate-300 dark:hover:text-white'
                }`}
              >
                {label}
              </button>
            ))}
          </div>
          <span className="text-[11px] text-slate-500 dark:text-slate-400">
            点击任意行直接跳转右侧前复权 K 线复盘
          </span>
        </div>

        {/* 热榜明细表 */}
        <div className="max-h-[540px] overflow-auto p-4">
          {loading ? (
            <div className="py-14 text-center text-xs text-slate-500 dark:text-slate-400">
              正在聚合三端人气榜单与实时量价数据...
            </div>
          ) : filteredItems.length === 0 ? (
            <div className="py-14 text-center text-xs text-slate-500">当前筛选条件下暂无命中标的</div>
          ) : (
            <table className="w-full text-left text-xs">
              <thead className="sticky top-0 bg-terminal-card text-[11px] text-slate-500 dark:text-slate-400">
                <tr className="border-b border-terminal-border">
                  <th className="px-3 py-2">人气分 / 共振</th>
                  <th className="px-2.5 py-2">标的 / 板块</th>
                  <th className="px-2.5 py-2">三端排名明细</th>
                  <th className="px-2.5 py-2 text-right">实时价 / 涨跌</th>
                  <th className="px-2.5 py-2 text-right">成交额 / 换手</th>
                  <th className="px-3 py-2">量价 × 舆情判读</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-terminal-border/70 tabular-nums">
                {filteredItems.map((item) => {
                  const pct = item.pct_chg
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
                          <span className="font-mono text-sm font-bold text-orange-600 dark:text-orange-400">
                            {item.hot_score.toFixed(1)}
                          </span>
                          <span
                            className={`rounded px-1.5 py-0.5 text-[10px] font-semibold ${
                              item.consensus_count >= 3
                                ? 'bg-rose-100 text-rose-700 dark:bg-rose-500/25 dark:text-rose-200'
                                : item.consensus_count === 2
                                  ? 'bg-orange-100 text-orange-700 dark:bg-orange-500/20 dark:text-orange-300'
                                  : 'bg-slate-100 text-slate-500 dark:bg-slate-800 dark:text-slate-400'
                            }`}
                          >
                            {item.consensus_count}端{item.consensus_count >= 2 ? '共振' : ''}
                          </span>
                        </div>
                        <div className="mt-0.5 flex items-center gap-1 text-[10px]">
                          {item.is_new_surge && (
                            <span className="rounded bg-amber-100 px-1 py-px text-amber-800 dark:bg-amber-500/20 dark:text-amber-300">
                              新晋飙升
                            </span>
                          )}
                          {item.consecutive_top_days >= 2 && (
                            <span className="text-slate-400 dark:text-slate-500">连榜{item.consecutive_top_days}日</span>
                          )}
                        </div>
                      </td>

                      <td className="px-2.5 py-2.5">
                        <div className="flex items-center gap-1.5">
                          <span className="font-semibold text-slate-900 dark:text-slate-100">{item.name}</span>
                          <span className="font-mono text-[11px] text-slate-500 dark:text-slate-400">{item.code}</span>
                          {item.in_main_theme && (
                            <span className="rounded bg-rose-100 px-1.5 py-0.5 text-[10px] text-rose-700 dark:bg-rose-500/20 dark:text-rose-300">
                              主线
                            </span>
                          )}
                        </div>
                        <div className="mt-0.5 text-[11px] text-slate-500">{item.industry}</div>
                      </td>

                      <td className="px-2.5 py-2.5">
                        <div className="flex flex-wrap gap-1 text-[11px]">
                          {item.ths_rank != null && (
                            <span className="rounded bg-rose-50 px-1.5 py-0.5 font-medium text-rose-700 dark:bg-rose-500/15 dark:text-rose-300">
                              同花顺#{item.ths_rank}
                            </span>
                          )}
                          {item.ths_skyrocket_rank != null && (
                            <span className="rounded bg-orange-50 px-1.5 py-0.5 font-medium text-orange-700 dark:bg-orange-500/15 dark:text-orange-300">
                              同飙#{item.ths_skyrocket_rank}
                            </span>
                          )}
                          {item.em_rank != null && (
                            <span className="rounded bg-sky-50 px-1.5 py-0.5 font-medium text-sky-700 dark:bg-sky-500/15 dark:text-sky-300">
                              东财#{item.em_rank}
                              {item.em_rank_chg != null && item.em_rank_chg > 0 ? ` ↑${item.em_rank_chg}` : ''}
                            </span>
                          )}
                          {item.em_rank == null && item.em_up_rank != null && (
                            <span className="rounded bg-sky-50 px-1.5 py-0.5 font-medium text-sky-700 dark:bg-sky-500/15 dark:text-sky-300">
                              东飙#{item.em_up_rank}
                              {item.em_rank_chg != null && item.em_rank_chg > 0 ? ` ↑${item.em_rank_chg}` : ''}
                            </span>
                          )}
                          {item.xq_rank != null && (
                            <span className="rounded bg-indigo-50 px-1.5 py-0.5 font-medium text-indigo-700 dark:bg-indigo-500/15 dark:text-indigo-300">
                              雪球新#{item.xq_rank}
                            </span>
                          )}
                        </div>
                      </td>

                      <td className="px-2.5 py-2.5 text-right">
                        <div className="font-medium text-slate-900 dark:text-slate-100">
                          {item.price != null ? item.price.toFixed(2) : '--'}
                        </div>
                        <div
                          className={`text-[11px] font-semibold ${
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

                      <td className="px-2.5 py-2.5 text-right text-[11px]">
                        <div className="text-slate-800 dark:text-slate-200">
                          {item.amount_yi != null ? `${item.amount_yi.toFixed(2)}亿` : '--'}
                        </div>
                        <div className="text-slate-500">
                          {item.turnover != null ? `换 ${item.turnover.toFixed(1)}%` : ''}
                          {item.ret_5 != null ? ` · 5日${item.ret_5 > 0 ? '+' : ''}${item.ret_5.toFixed(0)}%` : ''}
                        </div>
                      </td>

                      <td className="px-3 py-2.5">
                        <div className="flex items-center gap-1.5">
                          <span
                            className={`inline-flex items-center gap-1 rounded px-2 py-0.5 text-[11px] font-medium ${
                              item.is_warning
                                ? 'border border-rose-300 bg-rose-50 text-rose-700 dark:border-rose-500/40 dark:bg-rose-500/15 dark:text-rose-300'
                                : item.status.includes('强攻') || item.status.includes('飙升')
                                  ? 'border border-orange-300 bg-orange-50 text-orange-700 dark:border-orange-500/40 dark:bg-orange-500/20 dark:text-orange-200'
                                  : 'bg-slate-100 text-slate-700 dark:bg-slate-800 dark:text-slate-300'
                            }`}
                          >
                            {item.is_warning ? (
                              <AlertTriangle className="h-3 w-3" />
                            ) : (
                              <TrendingUp className="h-3 w-3" />
                            )}
                            {item.status}
                          </span>
                          {item.lhb_net_wan != null && (
                            <span
                              className={`text-[10px] font-medium ${
                                item.lhb_net_wan >= 0
                                  ? 'text-rose-600 dark:text-rose-400'
                                  : 'text-emerald-600 dark:text-emerald-400'
                              }`}
                            >
                              榜{item.lhb_net_wan >= 0 ? '+' : ''}
                              {item.lhb_net_wan.toFixed(0)}万
                            </span>
                          )}
                        </div>
                        <div className="mt-0.5 text-[10px] text-slate-500">{item.verdict_note}</div>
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
