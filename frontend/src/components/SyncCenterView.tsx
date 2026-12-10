import React, { useEffect, useState } from 'react'
import { Database, DownloadCloud, RefreshCw, Loader2, CheckCircle2, AlertTriangle, XCircle } from 'lucide-react'
import { api } from '../api/client'
import type { SyncStatusResponse } from '../types'

interface Props {
  onSyncCompleted: () => void
}

export const SyncCenterView: React.FC<Props> = ({ onSyncCompleted }) => {
  const [status, setStatus] = useState<SyncStatusResponse | null>(null)
  const [recentDays, setRecentDays] = useState(5)
  const [backfillYears, setBackfillYears] = useState(2)
  const [backfillLimit, setBackfillLimit] = useState<number>(300)
  const [providerMode, setProviderMode] = useState<'fast' | 'baostock'>('fast')
  const [resume, setResume] = useState(true)
  const [notice, setNotice] = useState<string | null>(null)
  const [wasRunning, setWasRunning] = useState(false)

  const refresh = async () => {
    const data = await api.getSyncStatus()
    setStatus(data)
    if (wasRunning && !data.live.running) {
      onSyncCompleted()
    }
    setWasRunning(data.live.running)
  }

  useEffect(() => {
    refresh()
    const timer = setInterval(refresh, 2500)
    return () => clearInterval(timer)
  }, [wasRunning])

  const triggerDaily = async () => {
    const res = await api.startDailySync(recentDays)
    setNotice(res.message)
    refresh()
  }

  const triggerBackfill = async () => {
    const limit = backfillLimit === 0 ? null : backfillLimit
    const res = await api.startBackfill(backfillYears, limit, resume, providerMode)
    setNotice(res.message)
    refresh()
  }

  const cov = status?.coverage
  const live = status?.live

  return (
    <div className="space-y-4">
      {/* 本地数据库覆盖概览 */}
      <div className="grid grid-cols-2 gap-3 lg:grid-cols-5">
        <div className="rounded-xl border border-terminal-border bg-terminal-panel p-3.5">
          <div className="text-xs text-slate-400">沪深A股档案</div>
          <div className="mt-1.5 text-xl font-bold text-slate-100 tabular-nums">{cov?.total_stocks ?? 0}</div>
          <div className="mt-1 text-[11px] text-slate-500">含板块分类与行业映射</div>
        </div>
        <div className="rounded-xl border border-terminal-border bg-terminal-panel p-3.5">
          <div className="text-xs text-slate-400">已落库日线股数</div>
          <div className="mt-1.5 text-xl font-bold text-sky-400 tabular-nums">{cov?.stocks_with_bars ?? 0}</div>
          <div className="mt-1 text-[11px] text-slate-500">Baostock 前复权底座</div>
        </div>
        <div className="rounded-xl border border-terminal-border bg-terminal-panel p-3.5">
          <div className="text-xs text-slate-400">本地日线总条数</div>
          <div className="mt-1.5 text-xl font-bold text-slate-100 tabular-nums">
            {(cov?.total_daily_bars ?? 0).toLocaleString()}
          </div>
          <div className="mt-1 text-[11px] text-slate-500">
            {cov?.oldest_bar_date || '--'} ~ {cov?.latest_bar_date || '--'}
          </div>
        </div>
        <div className="rounded-xl border border-terminal-border bg-terminal-panel p-3.5">
          <div className="text-xs text-slate-400">短线情绪覆盖天数</div>
          <div className="mt-1.5 text-xl font-bold text-rose-400 tabular-nums">{cov?.sentiment_days ?? 0} 天</div>
          <div className="mt-1 text-[11px] text-slate-500">涨停/炸板/跌停情绪池</div>
        </div>
        <div className="rounded-xl border border-terminal-border bg-terminal-panel p-3.5">
          <div className="text-xs text-slate-400">自动定时同步</div>
          <div className="mt-1.5 text-base font-bold text-emerald-400">工作日 17:15</div>
          <div className="mt-1 text-[11px] text-slate-500">自动识别交易日历跳节假日</div>
        </div>
      </div>

      {/* 实时任务进度条 */}
      {live?.running && (
        <div className="rounded-xl border border-sky-500/40 bg-sky-500/10 p-4">
          <div className="flex items-center justify-between text-xs">
            <div className="flex items-center gap-2 font-semibold text-sky-200">
              <Loader2 className="h-4 w-4 animate-spin text-sky-400" />
              <span>正在执行：{live.task_type === 'backfill_baostock' ? 'Baostock 历史前复权日线回补' : 'AkShare 盘后增量与情绪同步'}</span>
            </div>
            <span className="font-mono font-bold text-sky-300">{live.progress ?? 0}%</span>
          </div>
          <div className="mt-2.5 h-2 w-full overflow-hidden rounded-full bg-slate-800">
            <div
              className="h-full rounded-full bg-sky-400 transition-all duration-300"
              style={{ width: `${live.progress ?? 5}%` }}
            />
          </div>
          <div className="mt-2 text-xs text-slate-300">{live.message}</div>
        </div>
      )}

      {notice && !live?.running && (
        <div className="rounded-lg border border-terminal-border bg-terminal-card px-3.5 py-2 text-xs text-slate-300">
          {notice}
        </div>
      )}

      {/* 双数据源同步操作卡 */}
      <div className="grid grid-cols-1 gap-4 lg:grid-cols-2">
        {/* Card 1: AkShare 盘后增量 */}
        <div className="rounded-xl border border-terminal-border bg-terminal-panel p-4">
          <div className="flex items-center gap-2 text-sm font-semibold text-white">
            <RefreshCw className="h-4 w-4 text-rose-400" />
            <span>1. AkShare 盘后增量 + 短线情绪/连板/龙虎榜</span>
          </div>
          <p className="mt-1.5 text-xs leading-relaxed text-slate-400">
            单次拉取全市场当日收盘快照（更新市值与当日日线）、近 N 日涨停/昨日涨停/炸板/跌停池、板块概念与龙虎榜，并自动运行双引擎选股与历史收益回填。建议每日收盘后执行（或等待 17:15 自动执行）。
          </p>
          <div className="mt-3.5 flex flex-wrap items-center justify-between gap-3">
            <label className="flex items-center gap-2 text-xs text-slate-300">
              <span>同步近</span>
              <select
                value={recentDays}
                onChange={(e) => setRecentDays(Number(e.target.value))}
                className="rounded border border-terminal-border bg-terminal-bg px-2 py-1 text-xs text-slate-100"
              >
                <option value={1}>1 个交易日</option>
                <option value={3}>3 个交易日</option>
                <option value={5}>5 个交易日（推荐首次）</option>
                <option value={10}>10 个交易日</option>
              </select>
              <span>情绪与龙虎榜</span>
            </label>
            <button
              onClick={triggerDaily}
              disabled={live?.running}
              className="rounded-lg bg-rose-600 px-4 py-2 text-xs font-medium text-white transition hover:bg-rose-500 disabled:opacity-40"
            >
              立即执行盘后增量同步
            </button>
          </div>
        </div>

        {/* Card 2: 历史前复权回补 */}
        <div className="rounded-xl border border-terminal-border bg-terminal-panel p-4">
          <div className="flex items-center gap-2 text-sm font-semibold text-white">
            <DownloadCloud className="h-4 w-4 text-sky-400" />
            <span>2. 历史前复权日线底座回补（腾讯高速 / Baostock 双源）</span>
          </div>
          <p className="mt-1.5 text-xs leading-relaxed text-slate-400">
            稳定不限流，用于给「波段趋势突破引擎」提供均线多头、60/120日新高、RPS 相对强度所需的历史前复权 K 线。支持断点续传（优先回补近期涨停股与高成交额主板/创业板标的）。
          </p>
          <div className="mt-3.5 flex flex-wrap items-center justify-between gap-2.5">
            <div className="flex flex-wrap items-center gap-2.5 text-xs text-slate-300">
              <select
                value={providerMode}
                onChange={(e) => setProviderMode(e.target.value as 'fast' | 'baostock')}
                className="rounded border border-terminal-border bg-terminal-bg px-2 py-1 text-xs text-slate-100"
              >
                <option value="fast">高速双源（腾讯+Baostock回退）</option>
                <option value="baostock">纯 Baostock 源</option>
              </select>
              <select
                value={backfillYears}
                onChange={(e) => setBackfillYears(Number(e.target.value))}
                className="rounded border border-terminal-border bg-terminal-bg px-2 py-1 text-xs text-slate-100"
              >
                <option value={1}>近 1 年</option>
                <option value={2}>近 2 年（推荐）</option>
                <option value={3}>近 3 年</option>
              </select>
              <select
                value={backfillLimit}
                onChange={(e) => setBackfillLimit(Number(e.target.value))}
                className="rounded border border-terminal-border bg-terminal-bg px-2 py-1 text-xs text-slate-100"
              >
                <option value={300}>快速批：300 只（~45秒）</option>
                <option value={1000}>主力批：1000 只（~2.5分钟）</option>
                <option value={0}>全市场（~5000 只，可断点续传）</option>
              </select>
              <label className="flex cursor-pointer items-center gap-1.5">
                <input
                  type="checkbox"
                  checked={resume}
                  onChange={(e) => setResume(e.target.checked)}
                  className="accent-sky-500"
                />
                <span>断点续传</span>
              </label>
            </div>
            <button
              onClick={triggerBackfill}
              disabled={live?.running}
              className="rounded-lg bg-sky-600 px-4 py-2 text-xs font-medium text-white transition hover:bg-sky-500 disabled:opacity-40"
            >
              启动前复权日线回补
            </button>
          </div>
        </div>
      </div>

      {/* 历史任务日志 */}
      <div className="rounded-xl border border-terminal-border bg-terminal-panel p-4">
        <div className="mb-3 flex items-center gap-1.5 text-xs font-semibold text-slate-200">
          <Database className="h-4 w-4 text-slate-400" />
          <span>最近数据同步任务日志</span>
        </div>
        <div className="overflow-x-auto">
          <table className="w-full text-left text-xs">
            <thead className="border-b border-terminal-border text-[11px] text-slate-400">
              <tr>
                <th className="py-2 pr-3">ID</th>
                <th className="px-2 py-2">任务类型</th>
                <th className="px-2 py-2">状态</th>
                <th className="px-2 py-2">开始 / 结束时间</th>
                <th className="px-2 py-2">摘要</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-terminal-border/60">
              {(status?.logs ?? []).length === 0 ? (
                <tr>
                  <td colSpan={5} className="py-8 text-center text-slate-500">
                    暂无任务执行记录
                  </td>
                </tr>
              ) : (
                status!.logs.map((l) => (
                  <tr key={l.id}>
                    <td className="py-2 pr-3 font-mono text-slate-500">#{l.id}</td>
                    <td className="px-2 py-2 font-medium text-slate-200">{l.task_type}</td>
                    <td className="px-2 py-2">
                      {l.status === 'success' ? (
                        <span className="inline-flex items-center gap-1 text-emerald-400">
                          <CheckCircle2 className="h-3.5 w-3.5" /> 成功
                        </span>
                      ) : l.status === 'partial' ? (
                        <span className="inline-flex items-center gap-1 text-amber-400">
                          <AlertTriangle className="h-3.5 w-3.5" /> 部分成功
                        </span>
                      ) : l.status === 'failed' ? (
                        <span className="inline-flex items-center gap-1 text-rose-400">
                          <XCircle className="h-3.5 w-3.5" /> 失败
                        </span>
                      ) : (
                        <span className="inline-flex items-center gap-1 text-sky-400">
                          <Loader2 className="h-3.5 w-3.5 animate-spin" /> 运行中 ({l.progress}%)
                        </span>
                      )}
                    </td>
                    <td className="px-2 py-2 font-mono text-[11px] text-slate-400">
                      {l.started_at || '--'} → {l.finished_at || '--'}
                    </td>
                    <td className="px-2 py-2 text-slate-300">{l.message}</td>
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
