import React, { useEffect, useState } from 'react'
import { Save, Play, CheckCircle2 } from 'lucide-react'
import { api } from '../api/client'
import type { StrategyCatalogItem, StrategyConfigs } from '../types'

interface Props {
  activeDate: string | null
  onSavedAndRerun: () => void
}

export const StrategySettingsView: React.FC<Props> = ({ activeDate, onSavedAndRerun }) => {
  const [configs, setConfigs] = useState<StrategyConfigs | null>(null)
  const [catalog, setCatalog] = useState<StrategyCatalogItem[]>([])
  const [saving, setSaving] = useState(false)
  const [savedMsg, setSavedMsg] = useState<string | null>(null)

  useEffect(() => {
    Promise.all([api.getStrategies(), api.getStrategyCatalog()]).then(([cfg, cat]) => {
      setConfigs(cfg)
      setCatalog(cat.items)
    })
  }, [])

  if (!configs) {
    return <div className="py-12 text-center text-xs text-slate-500 dark:text-slate-400">加载策略配置...</div>
  }

  const updateField = (section: keyof StrategyConfigs, field: string, value: any) => {
    setConfigs((prev) =>
      prev
        ? {
            ...prev,
            [section]: { ...prev[section], [field]: value },
          }
        : prev,
    )
  }

  const handleSave = async (rerun: boolean) => {
    setSaving(true)
    setSavedMsg(null)
    try {
      await Promise.all([
        api.updateStrategy('global_filters', configs.global_filters),
        api.updateStrategy('short_term_params', configs.short_term_params),
        api.updateStrategy('swing_params', configs.swing_params),
      ])
      if (rerun) {
        await api.runEngines(activeDate)
        onSavedAndRerun()
        setSavedMsg('策略参数已保存，并已使用新规则重算当日选股池与历史胜率')
      } else {
        setSavedMsg('策略参数已保存')
      }
    } finally {
      setSaving(false)
    }
  }

  const gf = configs.global_filters
  const st = configs.short_term_params
  const sw = configs.swing_params
  const stCatalog = catalog.filter((c) => c.engine === 'short_term')
  const swCatalog = catalog.filter((c) => c.engine === 'swing')

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-terminal-border bg-terminal-panel p-4">
        <div>
          <h2 className="text-sm font-semibold text-slate-900 dark:text-white">策略库管理（{catalog.length || 17} 大选股模型）与风控参数</h2>
          <p className="mt-0.5 text-xs text-slate-500 dark:text-slate-400">
            按你的交易账户权限与实盘复盘反馈随时启停子策略、微调阈值，保存后可立即重算验证胜率变化。
          </p>
        </div>
        <div className="flex items-center gap-2">
          <button
            onClick={() => handleSave(false)}
            disabled={saving}
            className="flex items-center gap-1.5 rounded-lg border border-terminal-border bg-terminal-card px-3.5 py-2 text-xs font-medium text-slate-800 dark:text-slate-200 hover:border-slate-400 dark:hover:border-slate-500 disabled:opacity-50"
          >
            <Save className="h-3.5 w-3.5" />
            <span>仅保存配置</span>
          </button>
          <button
            onClick={() => handleSave(true)}
            disabled={saving}
            className="flex items-center gap-1.5 rounded-lg bg-rose-600 px-3.5 py-2 text-xs font-medium text-white hover:bg-rose-500 disabled:opacity-50"
          >
            <Play className="h-3.5 w-3.5" />
            <span>保存并立即重算选股池</span>
          </button>
        </div>
      </div>

      {savedMsg && (
        <div className="flex items-center gap-2 rounded-lg border border-emerald-300 dark:border-emerald-500/40 bg-emerald-500/15 px-3.5 py-2 text-xs text-emerald-700 dark:text-emerald-300">
          <CheckCircle2 className="h-4 w-4" />
          <span>{savedMsg}</span>
        </div>
      )}

      <div className="grid grid-cols-1 gap-4 lg:grid-cols-3">
        {/* 1. 全局基础池 & 板块权限 */}
        <div className="rounded-xl border border-terminal-border bg-terminal-panel p-4">
          <h3 className="border-b border-terminal-border pb-2 text-xs font-semibold text-slate-800 dark:text-slate-200">
            一、全局板块权限与基础清洗
          </h3>
          <div className="mt-3 space-y-3 text-xs">
            {[
              ['allow_main', '主板（60 / 00，10%涨跌幅）'],
              ['allow_chinext', '创业板（300 / 301，20%涨跌幅）'],
              ['allow_star', '科创板（688，50万门槛）'],
              ['allow_bse', '北交所（8 / 4 / 92，30%涨跌幅）'],
              ['exclude_st', '自动剔除 ST / *ST / 退市警示股'],
            ].map(([field, label]) => (
              <label key={field} className="flex cursor-pointer items-center justify-between">
                <span className="text-slate-700 dark:text-slate-300">{label}</span>
                <input
                  type="checkbox"
                  checked={Boolean(gf[field])}
                  onChange={(e) => updateField('global_filters', field, e.target.checked)}
                  className="h-4 w-4 accent-rose-500"
                />
              </label>
            ))}

            <div className="grid grid-cols-2 gap-2.5 pt-2">
              <div>
                <label className="block text-[11px] text-slate-500 dark:text-slate-400">波段最小流通市值(亿)</label>
                <input
                  type="number"
                  value={gf.min_circ_mv}
                  onChange={(e) => updateField('global_filters', 'min_circ_mv', Number(e.target.value))}
                  className="mt-1 w-full rounded border border-terminal-border bg-terminal-bg px-2.5 py-1.5 text-xs text-slate-900 dark:text-slate-100"
                />
              </div>
              <div>
                <label className="block text-[11px] text-slate-500 dark:text-slate-400">波段最大流通市值(亿)</label>
                <input
                  type="number"
                  value={gf.max_circ_mv}
                  onChange={(e) => updateField('global_filters', 'max_circ_mv', Number(e.target.value))}
                  className="mt-1 w-full rounded border border-terminal-border bg-terminal-bg px-2.5 py-1.5 text-xs text-slate-900 dark:text-slate-100"
                />
              </div>
            </div>
          </div>
        </div>

        {/* 2. 引擎 A：5 大短线题材/连板策略 */}
        <div className="rounded-xl border border-terminal-border bg-terminal-panel p-4">
          <h3 className="border-b border-terminal-border pb-2 text-xs font-semibold text-rose-700 dark:text-rose-300">
            二、引擎 A：短线题材 / 连板（{stCatalog.length || 8} 策略）
          </h3>
          <div className="mt-3 space-y-2.5 text-xs">
            {stCatalog.map((item) => (
              <label
                key={item.code}
                className="flex cursor-pointer items-start justify-between gap-2 rounded-lg border border-terminal-border/70 bg-terminal-card px-2.5 py-2"
              >
                <div>
                  <div className="font-medium text-slate-900 dark:text-slate-100">{item.name}</div>
                  <div className="mt-0.5 text-[11px] leading-snug text-slate-500 dark:text-slate-400">{item.desc}</div>
                </div>
                <input
                  type="checkbox"
                  checked={Boolean(st[item.toggle_key])}
                  onChange={(e) => updateField('short_term_params', item.toggle_key, e.target.checked)}
                  className="mt-0.5 h-4 w-4 shrink-0 accent-rose-500"
                />
              </label>
            ))}

            <div className="grid grid-cols-2 gap-2.5 pt-2">
              <div>
                <label className="block text-[11px] text-slate-500 dark:text-slate-400">主线题材 Top N</label>
                <input
                  type="number"
                  value={st.top_theme_count}
                  onChange={(e) => updateField('short_term_params', 'top_theme_count', Number(e.target.value))}
                  className="mt-1 w-full rounded border border-terminal-border bg-terminal-bg px-2.5 py-1.5 text-xs text-slate-900 dark:text-slate-100"
                />
              </div>
              <div>
                <label className="block text-[11px] text-slate-500 dark:text-slate-400">强首板最小封单(万)</label>
                <input
                  type="number"
                  value={st.min_sealed_wan}
                  onChange={(e) => updateField('short_term_params', 'min_sealed_wan', Number(e.target.value))}
                  className="mt-1 w-full rounded border border-terminal-border bg-terminal-bg px-2.5 py-1.5 text-xs text-slate-900 dark:text-slate-100"
                />
              </div>
              <div>
                <label className="block text-[11px] text-slate-500 dark:text-slate-400">最大允许炸板次数</label>
                <input
                  type="number"
                  value={st.max_open_times}
                  onChange={(e) => updateField('short_term_params', 'max_open_times', Number(e.target.value))}
                  className="mt-1 w-full rounded border border-terminal-border bg-terminal-bg px-2.5 py-1.5 text-xs text-slate-900 dark:text-slate-100"
                />
              </div>
              <div>
                <label className="block text-[11px] text-slate-500 dark:text-slate-400">龙虎榜最小净买(万)</label>
                <input
                  type="number"
                  step="500"
                  value={st.lhb_min_net_wan ?? 3000}
                  onChange={(e) => updateField('short_term_params', 'lhb_min_net_wan', Number(e.target.value))}
                  className="mt-1 w-full rounded border border-terminal-border bg-terminal-bg px-2.5 py-1.5 text-xs text-slate-900 dark:text-slate-100"
                />
              </div>
              <div>
                <label className="block text-[11px] text-slate-500 dark:text-slate-400">断板反包最低涨幅(%)</label>
                <input
                  type="number"
                  step="0.5"
                  value={st.rebound_min_pct ?? -3.0}
                  onChange={(e) => updateField('short_term_params', 'rebound_min_pct', Number(e.target.value))}
                  className="mt-1 w-full rounded border border-terminal-border bg-terminal-bg px-2.5 py-1.5 text-xs text-slate-900 dark:text-slate-100"
                />
              </div>
              <div>
                <label className="block text-[11px] text-slate-500 dark:text-slate-400">断板反包换手上限(%)</label>
                <input
                  type="number"
                  step="1"
                  value={st.rebound_max_turnover ?? 28.0}
                  onChange={(e) => updateField('short_term_params', 'rebound_max_turnover', Number(e.target.value))}
                  className="mt-1 w-full rounded border border-terminal-border bg-terminal-bg px-2.5 py-1.5 text-xs text-slate-900 dark:text-slate-100"
                />
              </div>
              <div>
                <label className="block text-[11px] text-slate-500 dark:text-slate-400">中军最小成交额(亿元)</label>
                <input
                  type="number"
                  step="2"
                  value={st.core_army_min_amount_yi ?? 20.0}
                  onChange={(e) => updateField('short_term_params', 'core_army_min_amount_yi', Number(e.target.value))}
                  className="mt-1 w-full rounded border border-terminal-border bg-terminal-bg px-2.5 py-1.5 text-xs text-slate-900 dark:text-slate-100"
                />
              </div>
              <div>
                <label className="block text-[11px] text-slate-500 dark:text-slate-400">弱转强最小竞价高开(%)</label>
                <input
                  type="number"
                  step="0.5"
                  value={st.wts_min_open_pct ?? 1.0}
                  onChange={(e) => updateField('short_term_params', 'wts_min_open_pct', Number(e.target.value))}
                  className="mt-1 w-full rounded border border-terminal-border bg-terminal-bg px-2.5 py-1.5 text-xs text-slate-900 dark:text-slate-100"
                />
              </div>
              <div>
                <label className="block text-[11px] text-slate-500 dark:text-slate-400">人气最低共振端数</label>
                <input
                  type="number"
                  min="1"
                  max="3"
                  value={st.social_min_platforms ?? 2}
                  onChange={(e) => updateField('short_term_params', 'social_min_platforms', Number(e.target.value))}
                  className="mt-1 w-full rounded border border-terminal-border bg-terminal-bg px-2.5 py-1.5 text-xs text-slate-900 dark:text-slate-100"
                />
              </div>
              <div>
                <label className="block text-[11px] text-slate-500 dark:text-slate-400">人气最低综合分(0-100)</label>
                <input
                  type="number"
                  step="2"
                  value={st.social_min_hot_score ?? 52}
                  onChange={(e) => updateField('short_term_params', 'social_min_hot_score', Number(e.target.value))}
                  className="mt-1 w-full rounded border border-terminal-border bg-terminal-bg px-2.5 py-1.5 text-xs text-slate-900 dark:text-slate-100"
                />
              </div>
              <div>
                <label className="block text-[11px] text-slate-500 dark:text-slate-400">人气防追高5日上限(%)</label>
                <input
                  type="number"
                  step="2"
                  value={st.social_max_ret5_pct ?? 38}
                  onChange={(e) => updateField('short_term_params', 'social_max_ret5_pct', Number(e.target.value))}
                  className="mt-1 w-full rounded border border-terminal-border bg-terminal-bg px-2.5 py-1.5 text-xs text-slate-900 dark:text-slate-100"
                />
              </div>
            </div>
          </div>
        </div>

        {/* 3. 引擎 B：6 大波段趋势突破策略 */}
        <div className="rounded-xl border border-terminal-border bg-terminal-panel p-4">
          <h3 className="border-b border-terminal-border pb-2 text-xs font-semibold text-sky-700 dark:text-sky-300">
            三、引擎 B：波段趋势突破（{swCatalog.length || 9} 策略）
          </h3>
          <div className="mt-3 space-y-2.5 text-xs">
            {swCatalog.map((item) => (
              <label
                key={item.code}
                className="flex cursor-pointer items-start justify-between gap-2 rounded-lg border border-terminal-border/70 bg-terminal-card px-2.5 py-2"
              >
                <div>
                  <div className="font-medium text-slate-900 dark:text-slate-100">{item.name}</div>
                  <div className="mt-0.5 text-[11px] leading-snug text-slate-500 dark:text-slate-400">{item.desc}</div>
                </div>
                <input
                  type="checkbox"
                  checked={Boolean(sw[item.toggle_key])}
                  onChange={(e) => updateField('swing_params', item.toggle_key, e.target.checked)}
                  className="mt-0.5 h-4 w-4 shrink-0 accent-sky-500"
                />
              </label>
            ))}

            <label className="flex cursor-pointer items-center justify-between pt-1">
              <span className="text-slate-700 dark:text-slate-300">强制要求所属行业当日排名前30%</span>
              <input
                type="checkbox"
                checked={Boolean(sw.require_strong_sector)}
                onChange={(e) => updateField('swing_params', 'require_strong_sector', e.target.checked)}
                className="h-4 w-4 accent-sky-500"
              />
            </label>

            <div className="grid grid-cols-2 gap-2.5 pt-1">
              <div>
                <label className="block text-[11px] text-slate-500 dark:text-slate-400">突破周期(日)</label>
                <input
                  type="number"
                  value={sw.breakout_window}
                  onChange={(e) => updateField('swing_params', 'breakout_window', Number(e.target.value))}
                  className="mt-1 w-full rounded border border-terminal-border bg-terminal-bg px-2.5 py-1.5 text-xs text-slate-900 dark:text-slate-100"
                />
              </div>
              <div>
                <label className="block text-[11px] text-slate-500 dark:text-slate-400">最小 RPS50 强度</label>
                <input
                  type="number"
                  value={sw.min_rps_50}
                  onChange={(e) => updateField('swing_params', 'min_rps_50', Number(e.target.value))}
                  className="mt-1 w-full rounded border border-terminal-border bg-terminal-bg px-2.5 py-1.5 text-xs text-slate-900 dark:text-slate-100"
                />
              </div>
              <div>
                <label className="block text-[11px] text-slate-500 dark:text-slate-400">防追高 MA20 乖离上限(%)</label>
                <input
                  type="number"
                  step="1"
                  value={sw.max_dist_ma20_chase ?? 18.0}
                  onChange={(e) => updateField('swing_params', 'max_dist_ma20_chase', Number(e.target.value))}
                  className="mt-1 w-full rounded border border-terminal-border bg-terminal-bg px-2.5 py-1.5 text-xs text-slate-900 dark:text-slate-100"
                />
              </div>
              <div>
                <label className="block text-[11px] text-slate-500 dark:text-slate-400">防天量见顶量比上限</label>
                <input
                  type="number"
                  step="0.2"
                  value={sw.max_volume_ratio ?? 3.2}
                  onChange={(e) => updateField('swing_params', 'max_volume_ratio', Number(e.target.value))}
                  className="mt-1 w-full rounded border border-terminal-border bg-terminal-bg px-2.5 py-1.5 text-xs text-slate-900 dark:text-slate-100"
                />
              </div>
              <div>
                <label className="block text-[11px] text-slate-500 dark:text-slate-400">VCP振幅收敛比上限</label>
                <input
                  type="number"
                  step="0.05"
                  value={sw.vcp_max_amp_ratio ?? 0.75}
                  onChange={(e) => updateField('swing_params', 'vcp_max_amp_ratio', Number(e.target.value))}
                  className="mt-1 w-full rounded border border-terminal-border bg-terminal-bg px-2.5 py-1.5 text-xs text-slate-900 dark:text-slate-100"
                />
              </div>
              <div>
                <label className="block text-[11px] text-slate-500 dark:text-slate-400">均线粘合极差上限(%)</label>
                <input
                  type="number"
                  step="0.5"
                  value={sw.ma_converge_max_spread ?? 6.5}
                  onChange={(e) => updateField('swing_params', 'ma_converge_max_spread', Number(e.target.value))}
                  className="mt-1 w-full rounded border border-terminal-border bg-terminal-bg px-2.5 py-1.5 text-xs text-slate-900 dark:text-slate-100"
                />
              </div>
              <div>
                <label className="block text-[11px] text-slate-500 dark:text-slate-400">OBV 创新高周期(日)</label>
                <input
                  type="number"
                  step="10"
                  value={sw.obv_window ?? 60}
                  onChange={(e) => updateField('swing_params', 'obv_window', Number(e.target.value))}
                  className="mt-1 w-full rounded border border-terminal-border bg-terminal-bg px-2.5 py-1.5 text-xs text-slate-900 dark:text-slate-100"
                />
              </div>
              <div>
                <label className="block text-[11px] text-slate-500 dark:text-slate-400">缩量十字星最大量比</label>
                <input
                  type="number"
                  step="0.05"
                  value={sw.doji_max_vol_ratio ?? 0.78}
                  onChange={(e) => updateField('swing_params', 'doji_max_vol_ratio', Number(e.target.value))}
                  className="mt-1 w-full rounded border border-terminal-border bg-terminal-bg px-2.5 py-1.5 text-xs text-slate-900 dark:text-slate-100"
                />
              </div>
              <div>
                <label className="block text-[11px] text-slate-500 dark:text-slate-400">人气趋势最小成交额(亿)</label>
                <input
                  type="number"
                  step="1"
                  value={sw.social_trend_min_amount_yi ?? 5.0}
                  onChange={(e) => updateField('swing_params', 'social_trend_min_amount_yi', Number(e.target.value))}
                  className="mt-1 w-full rounded border border-terminal-border bg-terminal-bg px-2.5 py-1.5 text-xs text-slate-900 dark:text-slate-100"
                />
              </div>
              <div>
                <label className="block text-[11px] text-slate-500 dark:text-slate-400">人气趋势MA20乖离上限(%)</label>
                <input
                  type="number"
                  step="1"
                  value={sw.social_trend_max_dist_ma20 ?? 16.0}
                  onChange={(e) => updateField('swing_params', 'social_trend_max_dist_ma20', Number(e.target.value))}
                  className="mt-1 w-full rounded border border-terminal-border bg-terminal-bg px-2.5 py-1.5 text-xs text-slate-900 dark:text-slate-100"
                />
              </div>
            </div>
          </div>
        </div>
      </div>
    </div>
  )
}
