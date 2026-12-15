import React, { useEffect, useState } from 'react'
import {
  Database,
  DownloadCloud,
  RefreshCw,
  Loader2,
  CheckCircle2,
  AlertTriangle,
  XCircle,
  KeyRound,
  Radio,
} from 'lucide-react'
import { api } from '../api/client'
import type { SyncStatusResponse } from '../types'

interface Props {
  onSyncCompleted: () => void
}

type DailySource = 'ths' | 'akshare'
type ProviderMode = 'ths' | 'fast' | 'baostock'

const TASK_LABELS: Record<string, string> = {
  daily_ths: '同花顺实时 API 盘后增量与情绪同步',
  daily_akshare: 'AkShare 盘后增量与情绪同步（备用源）',
  backfill_ths: '同花顺前复权历史日线回补',
  backfill_baostock: 'Baostock / 腾讯前复权历史日线回补（备用源）',
}

const selectCls =
  'rounded border border-terminal-border bg-terminal-bg px-2 py-1 text-xs text-slate-800 dark:text-slate-100'

export const SyncCenterView: React.FC<Props> = ({ onSyncCompleted }) => {
  const [status, setStatus] = useState<SyncStatusResponse | null>(null)
  const [recentDays, setRecentDays] = useState(5)
  const [dailySource, setDailySource] = useState<DailySource>('ths')
  const [backfillYears, setBackfillYears] = useState(2)
  const [backfillLimit, setBackfillLimit] = useState<number>(300)
  const [providerMode, setProviderMode] = useState<ProviderMode>('ths')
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

  const thsConfigured = status?.data_source?.ths.configured ?? false

  // 若未检测到 THS_API_KEY，则默认降级到备用源，避免用户点击后直接报错
  useEffect(() => {
    if (status && !thsConfigured) {
      setDailySource((v) => (v === 'ths' ? 'akshare' : v))
      setProviderMode((v) => (v === 'ths' ? 'fast' : v))
    }
  }, [status, thsConfigured])

  const triggerDaily = async () => {
    try {
      const res = await api.startDailySync(recentDays, null, dailySource)
      setNotice(res.message)
    } catch (e: any) {
      setNotice(`启动失败：${e?.message ?? e}`)
    }
    refresh()
  }

  const triggerBackfill = async () => {
    const limit = backfillLimit === 0 ? null : backfillLimit
    try {
      const res = await api.startBackfill(backfillYears, limit, resume, providerMode)
      setNotice(res.message)
    } catch (e: any) {
      setNotice(`启动失败：${e?.message ?? e}`)
    }
    refresh()
  }

  const cov = status?.coverage
  const live = status?.live
  const ths = status?.data_source?.ths
  const xq = status?.data_source?.xueqiu

  return (
    <div className="space-y-4">
      {/* 数据源状态横幅 */}
      <div
        className={`flex flex-wrap items-center justify-between gap-3 rounded-xl border p-3.5 ${
          thsConfigured
            ? 'border-emerald-300 bg-emerald-50 dark:border-emerald-500/40 dark:bg-emerald-500/10'
            : 'border-amber-300 bg-amber-50 dark:border-amber-500/40 dark:bg-amber-500/10'
        }`}
      >
        <div className="flex items-center gap-2.5">
          <Radio
            className={`h-4 w-4 ${thsConfigured ? 'text-emerald-600 dark:text-emerald-400' : 'text-amber-600 dark:text-amber-400'}`}
          />
          <div>
            <div className="text-sm font-semibold text-slate-900 dark:text-slate-100">
              当前主数据源：{thsConfigured ? '同花顺官方实时金融数据 API' : 'AkShare / Baostock（备用源）'}
            </div>
            <div className="mt-0.5 text-[11px] text-slate-600 dark:text-slate-400">
              {thsConfigured
                ? `网关 ${ths?.base_url ?? ''} · 行情快照 / 前复权 K 线 / 涨停池 / 龙虎榜 / 行业概念指数 / 集合竞价均走同花顺`
                : '未检测到 THS_API_KEY，请在 C:\\Users\\<你>\\env 或环境变量中配置后重启服务'}
            </div>
          </div>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <div className="flex items-center gap-1.5 rounded-lg border border-terminal-border bg-terminal-panel px-2.5 py-1 text-[11px] text-slate-600 dark:text-slate-300">
            <KeyRound className="h-3.5 w-3.5" />
            <span>THS_API_KEY：{thsConfigured ? `已加载（${ths?.source ?? '环境变量'}）` : '未配置'}</span>
          </div>
          <div
            title={xq?.note || '可选：将雪球 xq_a_token 写入 ~/env 即可启用雪球第三端人气热榜'}
            className="flex cursor-help items-center gap-1.5 rounded-lg border border-terminal-border bg-terminal-panel px-2.5 py-1 text-[11px] text-slate-600 dark:text-slate-300"
          >
            <span>雪球 Cookie：{xq?.configured ? `已加载（${xq.source}）` : '未配置（可选）'}</span>
          </div>
        </div>
      </div>

      {/* 本地数据库覆盖概览 */}
      <div className="grid grid-cols-2 gap-3 lg:grid-cols-5">
        <div className="rounded-xl border border-terminal-border bg-terminal-panel p-3.5">
          <div className="text-xs text-slate-500 dark:text-slate-400">沪深北 A 股档案</div>
          <div className="mt-1.5 text-xl font-bold tabular-nums text-slate-900 dark:text-slate-100">
            {(cov?.total_stocks ?? 0).toLocaleString()}
          </div>
          <div className="mt-1 text-[11px] text-slate-500">含板块分类与行业映射</div>
        </div>
        <div className="rounded-xl border border-terminal-border bg-terminal-panel p-3.5">
          <div className="text-xs text-slate-500 dark:text-slate-400">已落库日线股数</div>
          <div className="mt-1.5 text-xl font-bold tabular-nums text-sky-600 dark:text-sky-400">
            {(cov?.stocks_with_bars ?? 0).toLocaleString()}
          </div>
          <div className="mt-1 text-[11px] text-slate-500">前复权日线底座</div>
        </div>
        <div className="rounded-xl border border-terminal-border bg-terminal-panel p-3.5">
          <div className="text-xs text-slate-500 dark:text-slate-400">本地日线总条数</div>
          <div className="mt-1.5 text-xl font-bold tabular-nums text-slate-900 dark:text-slate-100">
            {(cov?.total_daily_bars ?? 0).toLocaleString()}
          </div>
          <div className="mt-1 text-[11px] text-slate-500">
            {cov?.oldest_bar_date || '--'} ~ {cov?.latest_bar_date || '--'}
          </div>
        </div>
        <div className="rounded-xl border border-terminal-border bg-terminal-panel p-3.5">
          <div className="text-xs text-slate-500 dark:text-slate-400">短线情绪覆盖天数</div>
          <div className="mt-1.5 text-xl font-bold tabular-nums text-rose-600 dark:text-rose-400">
            {cov?.sentiment_days ?? 0} 天
          </div>
          <div className="mt-1 text-[11px] text-slate-500">涨停/炸板/跌停情绪池</div>
        </div>
        <div className="rounded-xl border border-terminal-border bg-terminal-panel p-3.5">
          <div className="text-xs text-slate-500 dark:text-slate-400">自动定时同步</div>
          <div className="mt-1.5 text-base font-bold text-emerald-600 dark:text-emerald-400">工作日 17:15</div>
          <div className="mt-1 text-[11px] text-slate-500">自动识别交易日历跳节假日</div>
        </div>
      </div>

      {/* 实时任务进度条 */}
      {live?.running && (
        <div className="rounded-xl border border-sky-300 bg-sky-50 p-4 dark:border-sky-500/40 dark:bg-sky-500/10">
          <div className="flex items-center justify-between text-xs">
            <div className="flex items-center gap-2 font-semibold text-sky-800 dark:text-sky-200">
              <Loader2 className="h-4 w-4 animate-spin text-sky-500 dark:text-sky-400" />
              <span>正在执行：{TASK_LABELS[live.task_type ?? ''] ?? live.task_type}</span>
            </div>
            <span className="font-mono font-bold text-sky-700 dark:text-sky-300">{live.progress ?? 0}%</span>
          </div>
          <div className="mt-2.5 h-2 w-full overflow-hidden rounded-full bg-sky-100 dark:bg-slate-800">
            <div
              className="h-full rounded-full bg-sky-500 transition-all duration-300 dark:bg-sky-400"
              style={{ width: `${live.progress ?? 5}%` }}
            />
          </div>
          <div className="mt-2 text-xs text-slate-600 dark:text-slate-300">{live.message}</div>
        </div>
      )}

      {notice && !live?.running && (
        <div className="rounded-lg border border-terminal-border bg-terminal-card px-3.5 py-2 text-xs text-slate-700 dark:text-slate-300">
          {notice}
        </div>
      )}

      {/* 同步操作卡 */}
      <div className="grid grid-cols-1 gap-4 lg:grid-cols-2">
        {/* Card 1: 盘后增量 */}
        <div className="rounded-xl border border-terminal-border bg-terminal-panel p-4">
          <div className="flex items-center gap-2 text-sm font-semibold text-slate-900 dark:text-white">
            <RefreshCw className="h-4 w-4 text-rose-500 dark:text-rose-400" />
            <span>1. 盘后增量 + 短线情绪/连板/龙虎榜</span>
          </div>
          <p className="mt-1.5 text-xs leading-relaxed text-slate-600 dark:text-slate-400">
            拉取全市场当日行情快照（更新市值与当日日线）、近 N 日涨停/炸板/跌停池、同花顺行业与概念指数、龙虎榜，并自动运行双引擎选股与历史收益回填。建议每日收盘后执行（或等待 17:15 自动执行）。
          </p>
          <div className="mt-3.5 flex flex-wrap items-center justify-between gap-3">
            <div className="flex flex-wrap items-center gap-2 text-xs text-slate-700 dark:text-slate-300">
              <select
                value={dailySource}
                onChange={(e) => setDailySource(e.target.value as DailySource)}
                className={selectCls}
              >
                <option value="ths" disabled={!thsConfigured}>
                  同花顺实时 API（推荐）
                </option>
                <option value="akshare">AkShare 备用源</option>
              </select>
              <span>同步近</span>
              <select value={recentDays} onChange={(e) => setRecentDays(Number(e.target.value))} className={selectCls}>
                <option value={1}>1 个交易日</option>
                <option value={3}>3 个交易日</option>
                <option value={5}>5 个交易日（推荐首次）</option>
                <option value={10}>10 个交易日</option>
              </select>
              <span>情绪与龙虎榜</span>
            </div>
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
          <div className="flex items-center gap-2 text-sm font-semibold text-slate-900 dark:text-white">
            <DownloadCloud className="h-4 w-4 text-sky-500 dark:text-sky-400" />
            <span>2. 历史前复权日线底座回补</span>
          </div>
          <p className="mt-1.5 text-xs leading-relaxed text-slate-600 dark:text-slate-400">
            为「波段趋势突破引擎」提供均线多头、60/120 日新高、RPS 相对强度所需的前复权 K 线。默认走同花顺批量历史 K 线接口（每批 10 只），支持断点续传，优先回补近期涨停股与高成交额标的。
          </p>
          <div className="mt-3.5 flex flex-wrap items-center justify-between gap-2.5">
            <div className="flex flex-wrap items-center gap-2.5 text-xs text-slate-700 dark:text-slate-300">
              <select
                value={providerMode}
                onChange={(e) => setProviderMode(e.target.value as ProviderMode)}
                className={selectCls}
              >
                <option value="ths" disabled={!thsConfigured}>
                  同花顺实时 API（推荐）
                </option>
                <option value="fast">高速双源（腾讯+Baostock回退）</option>
                <option value="baostock">纯 Baostock 源</option>
              </select>
              <select
                value={backfillYears}
                onChange={(e) => setBackfillYears(Number(e.target.value))}
                className={selectCls}
              >
                <option value={1}>近 1 年</option>
                <option value={2}>近 2 年（推荐）</option>
                <option value={3}>近 3 年</option>
              </select>
              <select
                value={backfillLimit}
                onChange={(e) => setBackfillLimit(Number(e.target.value))}
                className={selectCls}
              >
                <option value={300}>快速批：300 只</option>
                <option value={1000}>主力批：1000 只</option>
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
        <div className="mb-3 flex items-center gap-1.5 text-xs font-semibold text-slate-800 dark:text-slate-200">
          <Database className="h-4 w-4 text-slate-500 dark:text-slate-400" />
          <span>最近数据同步任务日志</span>
        </div>
        <div className="overflow-x-auto">
          <table className="w-full text-left text-xs">
            <thead className="border-b border-terminal-border text-[11px] text-slate-500 dark:text-slate-400">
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
                    <td className="px-2 py-2 font-medium text-slate-800 dark:text-slate-200" title={TASK_LABELS[l.task_type]}>
                      {l.task_type}
                    </td>
                    <td className="px-2 py-2">
                      {l.status === 'success' ? (
                        <span className="inline-flex items-center gap-1 text-emerald-600 dark:text-emerald-400">
                          <CheckCircle2 className="h-3.5 w-3.5" /> 成功
                        </span>
                      ) : l.status === 'partial' ? (
                        <span className="inline-flex items-center gap-1 text-amber-600 dark:text-amber-400">
                          <AlertTriangle className="h-3.5 w-3.5" /> 部分成功
                        </span>
                      ) : l.status === 'failed' ? (
                        <span className="inline-flex items-center gap-1 text-rose-600 dark:text-rose-400">
                          <XCircle className="h-3.5 w-3.5" /> 失败
                        </span>
                      ) : (
                        <span className="inline-flex items-center gap-1 text-sky-600 dark:text-sky-400">
                          <Loader2 className="h-3.5 w-3.5 animate-spin" /> 运行中 ({l.progress}%)
                        </span>
                      )}
                    </td>
                    <td className="px-2 py-2 font-mono text-[11px] text-slate-500 dark:text-slate-400">
                      {l.started_at || '--'} → {l.finished_at || '--'}
                    </td>
                    <td className="px-2 py-2 text-slate-700 dark:text-slate-300">{l.message}</td>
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
