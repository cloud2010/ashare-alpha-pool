import React, { useEffect, useRef, useState } from 'react'
import { createChart, ColorType, CrosshairMode, type IChartApi, type SeriesMarker, type Time } from 'lightweight-charts'
import { Loader2, TrendingUp, AlertCircle, Landmark } from 'lucide-react'
import { api } from '../api/client'
import type { StockDetailResponse } from '../types'

interface Props {
  code: string | null
  activeDate?: string | null
}

const BOARD_LABEL: Record<string, string> = {
  MAIN: '主板',
  CHINEXT: '创业板',
  STAR: '科创板',
  BSE: '北交所',
}

export const KlinePanel: React.FC<Props> = ({ code, activeDate }) => {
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

    const container = chartContainerRef.current
    const chart = createChart(container, {
      width: container.clientWidth,
      height: 310,
      layout: {
        background: { type: ColorType.Solid, color: '#0f1522' },
        textColor: '#94a3b8',
        fontSize: 11,
      },
      grid: {
        vertLines: { color: '#1b2436' },
        horzLines: { color: '#1b2436' },
      },
      crosshair: { mode: CrosshairMode.Normal },
      rightPriceScale: { borderColor: '#232e42' },
      timeScale: { borderColor: '#232e42', timeVisible: false },
    })
    chartRef.current = chart

    // A股红涨绿跌K线
    const candleSeries = chart.addCandlestickSeries({
      upColor: '#ef4444',
      downColor: '#10b981',
      borderUpColor: '#ef4444',
      borderDownColor: '#10b981',
      wickUpColor: '#ef4444',
      wickDownColor: '#10b981',
    })

    const candles = detail.kline.map((b) => ({
      time: b.trade_date as Time,
      open: b.open,
      high: b.high,
      low: b.low,
      close: b.close,
    }))
    candleSeries.setData(candles)

    // 均线 MA5 / MA10 / MA20 / MA60
    const maDefs: Array<{ key: 'ma5' | 'ma10' | 'ma20' | 'ma60'; color: string }> = [
      { key: 'ma5', color: '#f8fafc' },
      { key: 'ma10', color: '#f59e0b' },
      { key: 'ma20', color: '#ec4899' },
      { key: 'ma60', color: '#38bdf8' },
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

    // 成交量柱状图（放在底部 22% 区域）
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
        color: b.close >= b.open ? 'rgba(239, 68, 68, 0.45)' : 'rgba(16, 185, 129, 0.45)',
      })),
    )

    // 信号日标记（入选股票池日期）
    const dateSet = new Set(detail.kline.map((b) => b.trade_date))
    const seenDates = new Set<string>()
    const markers: SeriesMarker<Time>[] = []
    for (const sig of [...detail.signals].reverse()) {
      if (dateSet.has(sig.trade_date) && !seenDates.has(sig.trade_date)) {
        seenDates.add(sig.trade_date)
        markers.push({
          time: sig.trade_date as Time,
          position: 'belowBar',
          color: sig.engine === 'short_term' ? '#f43f5e' : '#38bdf8',
          shape: 'arrowUp',
          text: sig.engine === 'short_term' ? '短' : '波',
        })
      }
    }
    if (activeDate && dateSet.has(activeDate) && !seenDates.has(activeDate)) {
      markers.push({
        time: activeDate as Time,
        position: 'aboveBar',
        color: '#f59e0b',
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
  }, [detail, activeDate])

  if (!code) {
    return (
      <div className="flex h-full min-h-[420px] flex-col items-center justify-center rounded-xl border border-terminal-border bg-terminal-panel p-6 text-center">
        <TrendingUp className="h-8 w-8 text-slate-600" />
        <p className="mt-2 text-sm text-slate-400">点击左侧选股池或上方连板天梯中的任意股票</p>
        <p className="mt-1 text-xs text-slate-500">在此查看前复权日K线、均线系统、入选信号标记与龙虎榜明细</p>
      </div>
    )
  }

  const lastBar = detail?.kline[detail.kline.length - 1]

  return (
    <div className="rounded-xl border border-terminal-border bg-terminal-panel p-4">
      {loading ? (
        <div className="flex h-[380px] items-center justify-center gap-2 text-sm text-slate-400">
          <Loader2 className="h-4 w-4 animate-spin text-rose-400" />
          <span>加载 {code} 前复权K线与龙虎榜...</span>
        </div>
      ) : error ? (
        <div className="flex h-[320px] flex-col items-center justify-center gap-2 text-sm text-rose-400">
          <AlertCircle className="h-5 w-5" />
          <span>加载失败：{error}</span>
        </div>
      ) : detail ? (
        <>
          {/* 头部标的概览 */}
          <div className="flex flex-wrap items-center justify-between gap-2 border-b border-terminal-border pb-3">
            <div>
              <div className="flex items-center gap-2">
                <span className="text-base font-bold text-white">{detail.stock.name}</span>
                <span className="font-mono text-xs text-slate-400">{detail.stock.code}</span>
                <span className="rounded bg-slate-800 px-1.5 py-0.5 text-[11px] text-slate-300">
                  {BOARD_LABEL[detail.stock.board] || detail.stock.board}
                </span>
                <span className="rounded bg-indigo-500/15 px-1.5 py-0.5 text-[11px] text-indigo-300">
                  {detail.stock.industry}
                </span>
              </div>
              <div className="mt-1 flex items-center gap-3 text-xs text-slate-400 tabular-nums">
                <span>流通市值: {detail.stock.circ_mv != null ? `${detail.stock.circ_mv}亿` : '--'}</span>
                <span>总市值: {detail.stock.total_mv != null ? `${detail.stock.total_mv}亿` : '--'}</span>
                {lastBar?.turnover != null && <span>最新换手: {lastBar.turnover}%</span>}
              </div>
            </div>
            {lastBar && (
              <div className="text-right tabular-nums">
                <div className={`text-lg font-bold ${(lastBar.pct_chg ?? 0) >= 0 ? 'text-rose-400' : 'text-emerald-400'}`}>
                  {lastBar.close.toFixed(2)}
                </div>
                <div className={`text-xs ${(lastBar.pct_chg ?? 0) >= 0 ? 'text-rose-400' : 'text-emerald-400'}`}>
                  {lastBar.pct_chg != null ? `${lastBar.pct_chg > 0 ? '+' : ''}${lastBar.pct_chg.toFixed(2)}%` : '--'}
                  <span className="ml-1.5 text-slate-500">{lastBar.trade_date}</span>
                </div>
              </div>
            )}
          </div>

          {/* 均线图例 */}
          <div className="mt-2.5 flex items-center justify-between text-[11px]">
            <div className="flex items-center gap-3 tabular-nums">
              <span className="text-slate-100">MA5 {lastBar?.ma5 ?? '--'}</span>
              <span className="text-amber-400">MA10 {lastBar?.ma10 ?? '--'}</span>
              <span className="text-pink-400">MA20 {lastBar?.ma20 ?? '--'}</span>
              <span className="text-sky-400">MA60 {lastBar?.ma60 ?? '--'}</span>
            </div>
            <span className="text-slate-500">前复权 · 日K ({detail.kline.length}根)</span>
          </div>

          {/* K线画布 */}
          {detail.kline.length > 0 ? (
            <div ref={chartContainerRef} className="mt-2 w-full overflow-hidden rounded-lg border border-terminal-border" />
          ) : (
            <div className="mt-2 flex h-[240px] items-center justify-center rounded-lg border border-terminal-border bg-terminal-bg text-xs text-slate-500">
              本地暂无该股历史日线，请在「数据同步中心」执行 Baostock 回补
            </div>
          )}

          {/* 近期入选记录 / 涨停记录 / 龙虎榜 */}
          <div className="mt-3 space-y-2.5">
            {detail.signals.length > 0 && (
              <div className="rounded-lg border border-terminal-border bg-terminal-card p-2.5">
                <div className="mb-1.5 text-xs font-semibold text-slate-300">近期入选策略记录</div>
                <div className="space-y-1.5">
                  {detail.signals.slice(0, 4).map((sig, i) => (
                    <div key={`${sig.trade_date}-${i}`} className="text-xs">
                      <div className="flex items-center justify-between">
                        <span className="font-medium text-slate-200">
                          <span className="mr-1.5 font-mono text-[11px] text-slate-400">{sig.trade_date}</span>
                          {sig.strategy_name}
                        </span>
                        <span className="tabular-nums text-amber-300">评分 {sig.score}</span>
                      </div>
                      <p className="mt-0.5 text-[11px] text-slate-400">{sig.reason}</p>
                    </div>
                  ))}
                </div>
              </div>
            )}

            {detail.lhb.length > 0 && (
              <div className="rounded-lg border border-terminal-border bg-terminal-card p-2.5">
                <div className="mb-1.5 flex items-center gap-1.5 text-xs font-semibold text-slate-300">
                  <Landmark className="h-3.5 w-3.5 text-amber-400" />
                  <span>近期龙虎榜</span>
                </div>
                <div className="space-y-1.5">
                  {detail.lhb.slice(0, 3).map((item) => (
                    <div key={item.trade_date} className="text-xs">
                      <div className="flex items-center justify-between tabular-nums">
                        <span className="font-mono text-[11px] text-slate-400">{item.trade_date}</span>
                        <span className={item.net_wan >= 0 ? 'text-rose-400 font-medium' : 'text-emerald-400 font-medium'}>
                          净买 {item.net_wan >= 0 ? '+' : ''}
                          {item.net_wan}万
                        </span>
                      </div>
                      <div className="mt-0.5 text-[11px] text-slate-400">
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
