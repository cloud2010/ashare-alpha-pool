import React, { useEffect, useRef, useState } from 'react'
import { createChart, ColorType, CrosshairMode, type IChartApi, type SeriesMarker, type Time } from 'lightweight-charts'
import { Loader2, TrendingUp, AlertCircle, Landmark } from 'lucide-react'
import { api } from '../api/client'
import type { StockDetailResponse } from '../types'

interface Props {
  code: string | null
  activeDate?: string | null
  theme: 'dark' | 'light'
}

const BOARD_LABEL: Record<string, string> = {
  MAIN: '主板',
  CHINEXT: '创业板',
  STAR: '科创板',
  BSE: '北交所',
}

export const KlinePanel: React.FC<Props> = ({ code, activeDate, theme }) => {
  const [detail, setDetail] = useState<StockDetailResponse | null>(null)
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const chartContainerRef = useRef<HTMLDivElement | null>(null)
  const chartRef = useRef<IChartApi | null>(null)

  useEffect(() => {
    if (!code) {
      setDetail(null)
      return
    }
    let cancelled = false
    setLoading(true)
    setError(null)
    api
      .getStockKline(code, 160)
      .then((res) => {
        if (!cancelled) setDetail(res)
      })
      .catch((err) => {
        if (!cancelled) setError(err instanceof Error ? err.message : String(err))
      })
      .finally(() => {
        if (!cancelled) setLoading(false)
      })
    return () => {
      cancelled = true
    }
  }, [code])

  useEffect(() => {
    if (!chartContainerRef.current || !detail || detail.kline.length === 0) return

    if (chartRef.current) {
      chartRef.current.remove()
      chartRef.current = null
    }

    const isDark = theme === 'dark'
    const container = chartContainerRef.current
    const chart = createChart(container, {
      width: container.clientWidth,
      height: 310,
      layout: {
        background: { type: ColorType.Solid, color: isDark ? '#0f1522' : '#ffffff' },
        textColor: isDark ? '#94a3b8' : '#475569',
        fontSize: 11,
      },
      grid: {
        vertLines: { color: isDark ? '#1b2436' : '#eef2f7' },
        horzLines: { color: isDark ? '#1b2436' : '#eef2f7' },
      },
      crosshair: { mode: CrosshairMode.Normal },
      rightPriceScale: { borderColor: isDark ? '#232e42' : '#dbe3ef' },
      timeScale: { borderColor: isDark ? '#232e42' : '#dbe3ef', timeVisible: false },
    })
    chartRef.current = chart

    const upColor = isDark ? '#ef4444' : '#dc2626'
    const downColor = isDark ? '#10b981' : '#059669'

    // A股红涨绿跌K线
    const candleSeries = chart.addCandlestickSeries({
      upColor,
      downColor,
      borderUpColor: upColor,
      borderDownColor: downColor,
      wickUpColor: upColor,
      wickDownColor: downColor,
    })

    const candles = detail.kline.map((b) => ({
      time: b.trade_date as Time,
      open: b.open,
      high: b.high,
      low: b.low,
      close: b.close,
    }))
    candleSeries.setData(candles)

    // 均线 MA5 / MA10 / MA20 / MA60（亮色下 MA5 用深石板色确保清晰可见）
    const maDefs: Array<{ key: 'ma5' | 'ma10' | 'ma20' | 'ma60'; color: string }> = [
      { key: 'ma5', color: isDark ? '#f8fafc' : '#0f172a' },
      { key: 'ma10', color: isDark ? '#f59e0b' : '#d97706' },
      { key: 'ma20', color: isDark ? '#ec4899' : '#db2777' },
      { key: 'ma60', color: isDark ? '#38bdf8' : '#0284c7' },
    ]
    for (const def of maDefs) {
      const lineData = detail.kline
        .filter((b) => b[def.key] != null)
        .map((b) => ({ time: b.trade_date as Time, value: b[def.key] as number }))
      if (lineData.length > 0) {
        const s = chart.addLineSeries({
          color: def.color,
          lineWidth: 1,
          priceLineVisible: false,
          lastValueVisible: false,
        })
        s.setData(lineData)
      }
    }

    // 成交量柱状图
    const volSeries = chart.addHistogramSeries({
      priceFormat: { type: 'volume' },
      priceScaleId: '',
    })
    volSeries.priceScale().applyOptions({
      scaleMargins: { top: 0.78, bottom: 0 },
    })
    volSeries.setData(
      detail.kline.map((b) => ({
        time: b.trade_date as Time,
        value: b.volume,
        color:
          b.close >= b.open
            ? isDark
              ? 'rgba(239, 68, 68, 0.45)'
              : 'rgba(220, 38, 38, 0.38)'
            : isDark
              ? 'rgba(16, 185, 129, 0.45)'
              : 'rgba(5, 150, 105, 0.38)',
      })),
    )

    // 入选信号标记
    const dateSet = new Set(detail.kline.map((b) => b.trade_date))
    const seenDates = new Set<string>()
    const markers: SeriesMarker<Time>[] = []
    for (const sig of [...detail.signals].reverse()) {
      if (dateSet.has(sig.trade_date) && !seenDates.has(sig.trade_date)) {
        seenDates.add(sig.trade_date)
        markers.push({
          time: sig.trade_date as Time,
          position: 'belowBar',
          color: sig.engine === 'short_term' ? '#e11d48' : '#0284c7',
          shape: 'arrowUp',
          text: sig.engine === 'short_term' ? '短' : '波',
        })
      }
    }
    if (activeDate && dateSet.has(activeDate) && !seenDates.has(activeDate)) {
      markers.push({
        time: activeDate as Time,
        position: 'aboveBar',
        color: '#d97706',
        shape: 'circle',
        text: '复盘日',
      })
    }
    if (markers.length > 0) {
      markers.sort((a, b) => String(a.time).localeCompare(String(b.time)))
      candleSeries.setMarkers(markers)
    }

    chart.timeScale().fitContent()

    const ro = new ResizeObserver((entries) => {
      for (const entry of entries) {
        if (entry.contentRect.width > 0) {
          chart.applyOptions({ width: entry.contentRect.width })
        }
      }
    })
    ro.observe(container)

    return () => {
      ro.disconnect()
      chart.remove()
      chartRef.current = null
    }
  }, [detail, activeDate, theme])

  if (!code) {
    return (
      <div className="flex h-full min-h-[420px] flex-col items-center justify-center rounded-xl border border-terminal-border bg-terminal-panel p-6 text-center">
        <TrendingUp className="h-8 w-8 text-slate-400 dark:text-slate-600" />
        <p className="mt-2 text-sm text-slate-600 dark:text-slate-400">点击左侧选股池或上方连板天梯中的任意股票</p>
        <p className="mt-1 text-xs text-slate-500">在此查看同花顺前复权日K线、均线系统、入选信号标记与龙虎榜明细</p>
      </div>
    )
  }

  const lastBar = detail?.kline[detail.kline.length - 1]

  return (
    <div className="rounded-xl border border-terminal-border bg-terminal-panel p-4">
      {loading ? (
        <div className="flex h-[380px] items-center justify-center gap-2 text-sm text-slate-500 dark:text-slate-400">
          <Loader2 className="h-4 w-4 animate-spin text-rose-500 dark:text-rose-400" />
          <span>加载 {code} 前复权K线与龙虎榜...</span>
        </div>
      ) : error ? (
        <div className="flex h-[320px] flex-col items-center justify-center gap-2 text-sm text-rose-600 dark:text-rose-400">
          <AlertCircle className="h-5 w-5" />
          <span>加载失败：{error}</span>
        </div>
      ) : detail ? (
        <>
          {/* 头部标的概览 */}
          <div className="flex flex-wrap items-center justify-between gap-2 border-b border-terminal-border pb-3">
            <div>
              <div className="flex items-center gap-2">
                <span className="text-base font-bold text-slate-900 dark:text-white">{detail.stock.name}</span>
                <span className="font-mono text-xs text-slate-500 dark:text-slate-400">{detail.stock.code}</span>
                <span className="rounded bg-slate-100 px-1.5 py-0.5 text-[11px] text-slate-700 dark:bg-slate-800 dark:text-slate-300">
                  {BOARD_LABEL[detail.stock.board] || detail.stock.board}
                </span>
                <span className="rounded bg-indigo-50 px-1.5 py-0.5 text-[11px] text-indigo-700 dark:bg-indigo-500/15 dark:text-indigo-300">
                  {detail.stock.industry}
                </span>
              </div>
              <div className="mt-1 flex items-center gap-3 text-xs text-slate-500 dark:text-slate-400 tabular-nums">
                <span>流通市值: {detail.stock.circ_mv != null ? `${detail.stock.circ_mv}亿` : '--'}</span>
                <span>总市值: {detail.stock.total_mv != null ? `${detail.stock.total_mv}亿` : '--'}</span>
                {lastBar?.turnover != null && <span>最新换手: {lastBar.turnover}%</span>}
              </div>
            </div>
            {lastBar && (
              <div className="text-right tabular-nums">
                <div
                  className={`text-lg font-bold ${
                    (lastBar.pct_chg ?? 0) >= 0 ? 'text-rose-600 dark:text-rose-400' : 'text-emerald-600 dark:text-emerald-400'
                  }`}
                >
                  {lastBar.close.toFixed(2)}
                </div>
                <div
                  className={`text-xs ${
                    (lastBar.pct_chg ?? 0) >= 0 ? 'text-rose-600 dark:text-rose-400' : 'text-emerald-600 dark:text-emerald-400'
                  }`}
                >
                  {lastBar.pct_chg != null ? `${lastBar.pct_chg > 0 ? '+' : ''}${lastBar.pct_chg.toFixed(2)}%` : '--'}
                  <span className="ml-1.5 text-slate-400 dark:text-slate-500">{lastBar.trade_date}</span>
                </div>
              </div>
            )}
          </div>

          {/* 均线图例 */}
          <div className="mt-2.5 flex items-center justify-between text-[11px]">
            <div className="flex items-center gap-3 font-medium tabular-nums">
              <span className="text-slate-900 dark:text-slate-100">MA5 {lastBar?.ma5 ?? '--'}</span>
              <span className="text-amber-600 dark:text-amber-400">MA10 {lastBar?.ma10 ?? '--'}</span>
              <span className="text-pink-600 dark:text-pink-400">MA20 {lastBar?.ma20 ?? '--'}</span>
              <span className="text-sky-600 dark:text-sky-400">MA60 {lastBar?.ma60 ?? '--'}</span>
            </div>
            <span className="text-slate-500">前复权 · 日K ({detail.kline.length}根)</span>
          </div>

          {/* K线画布 */}
          {detail.kline.length > 0 ? (
            <div ref={chartContainerRef} className="mt-2 w-full overflow-hidden rounded-lg border border-terminal-border" />
          ) : (
            <div className="mt-2 flex h-[240px] items-center justify-center rounded-lg border border-terminal-border bg-terminal-bg text-xs text-slate-500">
              本地暂无该股历史日线，请在「数据同步中心」执行前复权回补
            </div>
          )}

          {/* 近期入选记录 & 龙虎榜 */}
          <div className="mt-3 space-y-2.5">
            {detail.signals.length > 0 && (
              <div className="rounded-lg border border-terminal-border bg-terminal-card p-2.5">
                <div className="mb-1.5 text-xs font-semibold text-slate-700 dark:text-slate-300">近期入选策略记录</div>
                <div className="space-y-1.5">
                  {detail.signals.slice(0, 4).map((sig, i) => (
                    <div key={`${sig.trade_date}-${i}`} className="text-xs">
                      <div className="flex items-center justify-between">
                        <span className="font-medium text-slate-800 dark:text-slate-200">
                          <span className="mr-1.5 font-mono text-[11px] text-slate-500 dark:text-slate-400">{sig.trade_date}</span>
                          {sig.strategy_name}
                        </span>
                        <span className="font-semibold tabular-nums text-amber-600 dark:text-amber-300">评分 {sig.score}</span>
                      </div>
                      <p className="mt-0.5 text-[11px] text-slate-600 dark:text-slate-400">{sig.reason}</p>
                    </div>
                  ))}
                </div>
              </div>
            )}

            {detail.lhb.length > 0 && (
              <div className="rounded-lg border border-terminal-border bg-terminal-card p-2.5">
                <div className="mb-1.5 flex items-center gap-1.5 text-xs font-semibold text-slate-700 dark:text-slate-300">
                  <Landmark className="h-3.5 w-3.5 text-amber-500 dark:text-amber-400" />
                  <span>近期龙虎榜</span>
                </div>
                <div className="space-y-1.5">
                  {detail.lhb.slice(0, 3).map((item) => (
                    <div key={item.trade_date} className="text-xs">
                      <div className="flex items-center justify-between tabular-nums">
                        <span className="font-mono text-[11px] text-slate-500 dark:text-slate-400">{item.trade_date}</span>
                        <span
                          className={
                            item.net_wan >= 0
                              ? 'font-medium text-rose-600 dark:text-rose-400'
                              : 'font-medium text-emerald-600 dark:text-emerald-400'
                          }
                        >
                          净买 {item.net_wan >= 0 ? '+' : ''}
                          {item.net_wan}万
                        </span>
                      </div>
                      <div className="mt-0.5 text-[11px] text-slate-600 dark:text-slate-400">
                        {item.reason || '--'} {item.interpretation ? `· ${item.interpretation}` : ''}
                      </div>
                    </div>
                  ))}
                </div>
              </div>
            )}
          </div>
        </>
      ) : null}
    </div>
  )
}
