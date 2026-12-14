import React, { useEffect, useState } from 'react'
import { X, Copy, Check } from 'lucide-react'
import { api } from '../api/client'

interface Props {
  open: boolean
  tradeDate: string | null
  onClose: () => void
}

export const BriefModal: React.FC<Props> = ({ open, tradeDate, onClose }) => {
  const [markdown, setMarkdown] = useState('')
  const [copied, setCopied] = useState(false)

  useEffect(() => {
    if (!open) return
    api.getBriefPreview(tradeDate).then((res) => setMarkdown(res.markdown))
  }, [open, tradeDate])

  if (!open) return null

  const copyText = async () => {
    await navigator.clipboard.writeText(markdown)
    setCopied(true)
    setTimeout(() => setCopied(false), 1800)
  }

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-slate-900/40 p-4 backdrop-blur-sm dark:bg-black/70">
      <div className="w-full max-w-2xl rounded-2xl border border-terminal-border bg-terminal-panel shadow-2xl">
        <div className="flex items-center justify-between border-b border-terminal-border px-5 py-3.5">
          <div>
            <h3 className="text-sm font-semibold text-slate-900 dark:text-white">早盘推送简报预览（Markdown 模板）</h3>
            <p className="text-[11px] text-slate-500 dark:text-slate-400">后续接入企业微信 / 飞书 / 微信推送时将直接复用此格式</p>
          </div>
          <button
            onClick={onClose}
            className="rounded-lg p-1 text-slate-500 hover:bg-slate-100 hover:text-slate-900 dark:text-slate-400 dark:hover:bg-slate-800 dark:hover:text-white"
          >
            <X className="h-4 w-4" />
          </button>
        </div>
        <div className="p-5">
          <pre className="max-h-[420px] overflow-auto whitespace-pre-wrap rounded-xl border border-terminal-border bg-terminal-bg p-4 font-mono text-xs leading-relaxed text-slate-800 dark:text-slate-200">
            {markdown || '暂无当日选股池内容'}
          </pre>
          <div className="mt-4 flex justify-end gap-2">
            <button
              onClick={copyText}
              className="flex items-center gap-1.5 rounded-lg bg-rose-600 px-3.5 py-2 text-xs font-medium text-white hover:bg-rose-500"
            >
              {copied ? <Check className="h-3.5 w-3.5" /> : <Copy className="h-3.5 w-3.5" />}
              <span>{copied ? '已复制早报内容' : '复制 Markdown 早报'}</span>
            </button>
          </div>
        </div>
      </div>
    </div>
  )
}
