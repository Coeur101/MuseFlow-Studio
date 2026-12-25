import React, { useEffect, useState } from 'react'
import { CheckCircle2, Lock, RefreshCw, ShieldCheck, Terminal, X, XCircle } from 'lucide-react'
import { api } from '../api'
import type { CliInfo, SettingsConfig } from '../types'

interface Props {
  open: boolean
  onClose: () => void
  onSaved: () => Promise<void>
  onToast: (msg: string, isErr?: boolean) => void
}

export function SettingsModal({ open, onClose, onSaved, onToast }: Props) {
  const [cfg, setCfg] = useState<SettingsConfig | null>(null)
  const [apiKeyInput, setApiKeyInput] = useState('')
  const [clis, setClis] = useState<CliInfo[]>([])
  const [models, setModels] = useState<{ id: string; label: string }[]>([])
  const [testing, setTesting] = useState(false)
  const [scanning, setScanning] = useState(false)

  const [loadFailed, setLoadFailed] = useState(false)
  useEffect(() => {
    if (!open) return
    let active = true
    setLoadFailed(false)
    setApiKeyInput('')
    setClis([])
    setModels([])
    api.getSettings().then(s => {
      if (active) setCfg(s)
    }).catch(() => {
      if (active) setLoadFailed(true)
    })
    api.detectClis().then(c => {
      if (active) setClis(c.clis || [])
    }).catch(() => { if (active) onToast('CLI 检测失败，可手动填写命令', true) })
    api.listModels().then(m => {
      if (active) setModels(m.models || [])
    }).catch(() => { if (active) onToast('模型列表加载失败，保留当前模型', true) })
    return () => { active = false }
  }, [open, onToast])

  if (!open) return null
  if (!cfg) return (
    <div className="fixed inset-0 z-50 bg-black/45 flex items-center justify-center p-4">
      <div role="dialog" aria-label="设置" className="flex items-center gap-5 bg-card border rounded-xl shadow-lg p-5 text-sm">
        <span role="status">{loadFailed ? '读取设置失败，请检查本地服务。' : '正在读取设置…'}</span>
        <button className="tool outlined" onClick={onClose}>关闭</button>
      </div>
    </div>
  )

  const handleSave = async () => {
    try {
      await api.saveSettings({
        muse2api_base_url: cfg.muse2api_base_url,
        muse2api_key: apiKeyInput.trim(),
        gemini_cli_bin: cfg.gemini_cli_bin,
        gemini_model: cfg.gemini_model,
      })
      onToast('本地配置已保存生效')
      await onSaved()
      onClose()
    } catch (err: any) {
      onToast(err.message || '保存失败', true)
    }
  }

  const handlePickCli = async (c: CliInfo) => {
    const nextBin = c.resolved || c.bin
    setCfg((prev) => (prev ? { ...prev, gemini_cli_bin: nextBin, gemini_model: c.id === 'agy' ? prev.gemini_model : '' } : prev))
    try {
      const m = await api.listModels(nextBin, c.id)
      setModels(m.models || [])
    } catch {
      setModels([])
    }
  }

  const handleRescanClis = async () => {
    setScanning(true)
    try {
      const res = await api.detectClis(true)
      const list = res.clis || []
      setClis(list)
      const readyNames = list.filter((x) => x.installed).map((x) => `${x.id}(${x.version})`)
      onToast(readyNames.length ? `已扫描到 ${readyNames.length} 个本机 Agent：${readyNames.join(' / ')}` : '未扫描到可用本机 CLI', !readyNames.length)
    } catch (err: any) {
      onToast(err.message || '重新扫描失败', true)
    } finally {
      setScanning(false)
    }
  }

  const handleTestCli = async () => {
    setTesting(true)
    try {
      const res = await api.testCli(cfg.gemini_cli_bin)
      if (res.ok) {
        onToast(`本地 CLI 就绪：${res.cli_kind} ${res.version} (${res.resolved})`)
      } else {
        onToast(res.error || 'CLI 检测失败', true)
      }
    } finally {
      setTesting(false)
    }
  }

  return (
    <div role="dialog" aria-label="设置" className="fixed inset-0 z-50 bg-black/45 backdrop-blur-sm flex items-center justify-center p-4">
      <div className="w-full max-w-2xl max-h-[94dvh] flex flex-col rounded-2xl bg-card border border-border overflow-hidden shadow-lg">
        <div className="px-5 py-4 border-b border-border flex items-center justify-between">
          <div>
            <h2 className="text-base font-semibold text-foreground">工作室设置</h2>
          </div>
          <button type="button" aria-label="关闭设置" onClick={onClose} className="cursor-pointer p-1.5 text-muted-foreground hover:text-foreground">
            <X className="w-4 h-4" />
          </button>
        </div>

        <div className="p-5 space-y-5 max-h-[75vh] overflow-y-auto text-xs">
          <div className="flex flex-wrap gap-4 text-muted-foreground">
            <span className="inline-flex gap-1.5 items-center"><Lock className="size-4" />仅本机访问</span>
            <span className="inline-flex gap-1.5 items-center"><ShieldCheck className="size-4 text-success" />六项强制验收</span>
          </div>

          {/* Muse2API */}
          <div className="space-y-2.5">
            <div className="text-xs font-semibold text-foreground">MuseFlow · Muse 与 Google Flow</div>
            <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
              <div>
                <label htmlFor="settingsmodal-url" className="block text-xs text-muted-foreground mb-1">统一服务地址</label>
                <input id="settingsmodal-url" readOnly={cfg.managed}
                  type="text"
                  value={cfg.muse2api_base_url}
                  onChange={(e) => setCfg({ ...cfg, muse2api_base_url: e.target.value })}
                  className="w-full rounded-lg bg-background border border-border px-3 py-2 text-foreground font-mono"
                />
              </div>
              <div>
                <label htmlFor="settingsmodal-key" className="block text-xs text-muted-foreground mb-1">
                  API Key（当前：{cfg.has_api_key ? cfg.masked_key : '未配置'}）
                </label>
                <input id="settingsmodal-key" disabled={cfg.managed}
                  type="password"
                  placeholder={cfg.managed ? '启动器已自动配置' : '留空则保持现有密钥不变'}
                  value={apiKeyInput}
                  onChange={(e) => setApiKeyInput(e.target.value)}
                  className="w-full rounded-lg bg-background border border-border px-3 py-2 text-foreground font-mono"
                />
              </div>
            </div>
          </div>

          {/* Detected Local CLIs */}
          <div className="space-y-2.5">
            <div className="flex items-center justify-between gap-2">
              <div className="text-xs font-semibold text-foreground flex items-center gap-1.5">
                <Terminal className="w-3.5 h-3.5 text-foreground" />
                本地多 Agent CLI（点选即可切换默认写词与 QA 引擎）
              </div>
              <button
                type="button"
                disabled={scanning}
                onClick={handleRescanClis}
                className="cursor-pointer inline-flex items-center gap-1 px-2.5 py-1 rounded-lg border border-border bg-background hover:bg-muted text-[11px] text-foreground"
              >
                <RefreshCw className={`w-3 h-3 ${scanning ? 'animate-spin' : ''}`} />
                重新扫描本机 Agent
              </button>
            </div>
            <div className="grid grid-cols-1 md:grid-cols-2 gap-2">
              {clis.map((c) => {
                const isSelected =
                  cfg.gemini_cli_bin.toLowerCase() === c.id ||
                  cfg.gemini_cli_bin.toLowerCase().includes(c.id)
                return (
                  <button
                    key={c.id}
                    type="button"
                    onClick={() => handlePickCli(c)}
                    className={`cursor-pointer text-left p-2.5 rounded-xl border transition-colors ${
                      isSelected
                        ? 'bg-foreground/8 border-foreground/40 ring-1 ring-foreground/20'
                        : 'bg-background border-border hover:border-muted-foreground/50'
                    }`}
                  >
                    <div className="flex items-center justify-between gap-2">
                      <span className="font-medium text-foreground">{c.label}</span>
                      {c.installed ? (
                        <CheckCircle2 className="w-4 h-4 text-success shrink-0" />
                      ) : (
                        <XCircle className="w-4 h-4 text-muted-foreground shrink-0" />
                      )}
                    </div>
                    <div className="text-[11px] font-mono text-muted-foreground mt-1 truncate" title={c.resolved || c.error}>
                      {c.installed ? `${c.version} · ${c.resolved}` : '本机未检测到（可在下方手动填路径）'}
                    </div>
                  </button>
                )
              })}
            </div>

            <div className="grid grid-cols-1 md:grid-cols-2 gap-3 pt-1">
              <div>
                <label htmlFor="settingsmodal-cli" className="block text-xs text-muted-foreground mb-1">命令或路径</label>
                <div className="flex gap-2">
                  <input id="settingsmodal-cli"
                    type="text"
                    value={cfg.gemini_cli_bin}
                    onChange={(e) => setCfg({ ...cfg, gemini_cli_bin: e.target.value })}
                    className="flex-1 min-w-0 rounded-lg bg-background border border-border px-3 py-2 text-foreground font-mono"
                  />
                  <button
                    type="button"
                    disabled={testing}
                    onClick={handleTestCli}
                    className="cursor-pointer px-3 rounded-lg bg-muted hover:bg-accent text-info border border-border"
                  >
                    {testing ? <RefreshCw className="w-3.5 h-3.5 animate-spin" /> : '检测'}
                  </button>
                </div>
              </div>
              <div>
                <label htmlFor="settingsmodal-model" className="block text-xs text-muted-foreground mb-1">默认模型（留空则跟随所选 Agent 默认模型）</label>
                <select id="settingsmodal-model"
                  value={cfg.gemini_model}
                  onChange={(e) => setCfg({ ...cfg, gemini_model: e.target.value })}
                  className="w-full rounded-lg bg-background border border-border px-3 py-2 text-foreground"
                >
                  {!models.some((m) => m.id === '') && <option value="">跟随所选 Agent 默认模型</option>}
                  {cfg.gemini_model && !models.some((m) => m.id === cfg.gemini_model) && (
                    <option value={cfg.gemini_model}>{cfg.gemini_model}</option>
                  )}
                  {models.map((m) => (
                    <option key={m.id || '__default__'} value={m.id}>
                      {m.id ? `${m.label} (${m.id})` : m.label}
                    </option>
                  ))}
                </select>
              </div>
            </div>
          </div>
        </div>

        <div className="px-5 py-3.5 border-t border-border bg-card flex justify-end gap-2">
          <button
            type="button"
            onClick={onClose}
            aria-label="关闭"
            className="cursor-pointer px-4 py-2 rounded-lg bg-muted hover:bg-accent text-foreground text-xs"
          >
            取消
          </button>
          <button
            type="button"
            onClick={handleSave}
            className="cursor-pointer px-5 py-2 rounded-lg bg-primary hover:bg-primary/85 text-primary-foreground text-xs font-semibold"
          >
            保存配置
          </button>
        </div>
      </div>
    </div>
  )
}
