import React, { useMemo, useState } from 'react'
import {
  Camera,
  CheckCircle2,
  Cloud,
  Download,
  Loader2,
  Play,
  RefreshCw,
  ShieldCheck,
  Sparkles,
  Workflow,
} from 'lucide-react'
import { api } from '../api'
import type { MuseCloudVideo, OutputAsset } from '../types'

interface Props {
  outputs: OutputAsset[]
  museVideos: MuseCloudVideo[]
  museCategories: { name: string; count: number }[]
  museRefreshing: boolean
  onRefreshOutputs: () => Promise<void>
  onRefreshMuse: (force: boolean) => Promise<void>
  onSendCloudToQaCanvas: (video: MuseCloudVideo) => void
  onToast: (msg: string, isErr?: boolean) => void
}

export function FinishedLibraryView({
  outputs,
  museVideos,
  museCategories,
  museRefreshing,
  onRefreshOutputs,
  onRefreshMuse,
  onSendCloudToQaCanvas,
  onToast,
}: Props) {
  const [subTab, setSubTab] = useState<'local' | 'muse'>('local')
  const [selectedCategory, setSelectedCategory] = useState('ALL')
  const [syncingName, setSyncingName] = useState<string | null>(null)
  const [pullingName, setPullingName] = useState<string | null>(null)
  const [strippingId, setStrippingId] = useState<string | null>(null)

  const handleStripC2pa = async (a: OutputAsset) => {
    setStrippingId(a.id)
    try {
      const res = await api.stripOutputC2pa(a.id)
      onToast(`${a.filename}：${res.c2pa_report?.summary_zh || '已清除 C2PA（0 残留）'}`)
      await onRefreshOutputs()
    } catch (err: any) {
      onToast(err.message || '清除 C2PA 失败', true)
    } finally {
      setStrippingId(null)
    }
  }

  const filteredMuse = useMemo(() => {
    if (selectedCategory === 'ALL') return museVideos
    return museVideos.filter((v) => v.category === selectedCategory)
  }, [museVideos, selectedCategory])

  const handleSyncVideo = async (v: MuseCloudVideo) => {
    setSyncingName(v.name)
    try {
      await api.syncMuseVideo(v.name, v.folder)
      onToast(`已同步到本地缓存：${v.name}`)
      await onRefreshMuse(false)
    } catch (err: any) {
      onToast(err.message || '同步失败', true)
    } finally {
      setSyncingName(null)
    }
  }

  const handleOneClickQa = async (v: MuseCloudVideo) => {
    setPullingName(v.name)
    try {
      await api.pullMuseVideoForQa(v)
      onToast(`已创建本地模型强制验收任务：${v.name}，可在『运行与验收』查看实时进度`)
    } catch (err: any) {
      onToast(err.message || '触发验收失败', true)
    } finally {
      setPullingName(null)
    }
  }

  return (
    <div className="library-view h-full flex flex-col overflow-hidden bg-muted">
      {/* Header */}
      <div className="shrink-0 p-5 border-b border-border bg-card space-y-4">
        <div className="flex items-center justify-between gap-4 flex-wrap">
          <div>
            <h1 className="text-lg font-semibold text-foreground flex items-center gap-2">
              <Sparkles className="w-5 h-5 text-success" />
              成品视频库
            </h1>

          </div>
          <div className="flex items-center gap-2">
            <div className="flex items-center gap-1 bg-background p-1 rounded-xl border border-border">
              <button
                type="button"
                onClick={() => setSubTab('local')}
                className={`cursor-pointer inline-flex items-center gap-1.5 px-3.5 py-1.5 rounded-lg text-xs font-medium transition-colors ${
                  subTab === 'local' ? 'bg-success/8 text-success border border-success/20' : 'text-muted-foreground hover:text-foreground'
                }`}
              >
                <CheckCircle2 className="w-3.5 h-3.5" />
                本机 ({outputs.length})
              </button>
              <button
                type="button"
                onClick={() => setSubTab('muse')}
                className={`cursor-pointer inline-flex items-center gap-1.5 px-3.5 py-1.5 rounded-lg text-xs font-medium transition-colors ${
                  subTab === 'muse' ? 'bg-info/8 text-info border border-info/20' : 'text-muted-foreground hover:text-foreground'
                }`}
              >
                <Cloud className="w-3.5 h-3.5" />
                云端 ({museVideos.length})
              </button>
            </div>
            <button
              type="button"
              title="刷新成品库" onClick={() => (subTab === 'local' ? onRefreshOutputs() : onRefreshMuse(true))}
              className="cursor-pointer inline-flex items-center gap-1.5 px-3 py-2 rounded-lg bg-card hover:bg-accent text-foreground border border-border text-xs"
            >
              <RefreshCw className={`w-3.5 h-3.5 ${museRefreshing && subTab === 'muse' ? 'animate-spin' : ''}`} />
              <span className="sr-only">刷新成品库</span>
            </button>
          </div>
        </div>

        {subTab === 'muse' && museCategories.length > 0 && (
          <div className="flex items-center gap-1.5 flex-wrap">
            <button
              type="button"
              onClick={() => setSelectedCategory('ALL')}
              className={`cursor-pointer px-3 py-1 rounded-full text-xs border transition-colors ${
                selectedCategory === 'ALL'
                  ? 'bg-info/8 text-info border-info/20'
                  : 'bg-background text-muted-foreground border-border hover:text-foreground'
              }`}
            >
              全部分类 ({museVideos.length})
            </button>
            {museCategories.map((cat) => (
              <button
                key={cat.name}
                type="button"
                onClick={() => setSelectedCategory(cat.name)}
                className={`cursor-pointer px-3 py-1 rounded-full text-xs border transition-colors ${
                  selectedCategory === cat.name
                    ? 'bg-info/8 text-info border-info/20'
                    : 'bg-background text-muted-foreground border-border hover:text-foreground'
                }`}
              >
                {cat.name} ({cat.count})
              </button>
            ))}
          </div>
        )}
      </div>

      {/* Content */}
      <div className="flex-1 overflow-y-auto p-5">
        {subTab === 'local' ? (
          outputs.length === 0 ? (
            <div className="h-64 flex flex-col items-center justify-center text-center space-y-2 text-muted-foreground">
              <ShieldCheck className="w-10 h-10 text-success" />
              <div className="text-sm font-medium text-foreground">尚无通过本地模型 QA 的已封装成品</div>
              <div className="text-xs text-muted-foreground max-w-md">
                运行工作流或从云端送检，六项验收通过后自动入库。
              </div>
            </div>
          ) : (
            <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 xl:grid-cols-4 gap-4">
              {outputs.map((a) => (
                <div
                  key={a.id}
                  className="rounded-2xl bg-card border border-success/20 hover:border-success/20 overflow-hidden flex flex-col shadow-xs transition-all"
                >
                  <div className="relative bg-black aspect-[9/12] overflow-hidden">
                    <video
                      src={a.web_url}
                      controls
                      preload="metadata"
                      playsInline
                      className="w-full h-full object-contain"
                    />
                    <div className="absolute top-2 left-2 flex items-center gap-1.5 pointer-events-none">
                      <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded-full bg-emerald-800 text-white border border-white/10 text-[11px] font-medium">
                        <ShieldCheck className="w-3 h-3" />
                        模型验收通过
                      </span>
                      <span className="px-2 py-0.5 rounded-full bg-black/75 text-white font-mono text-[11px]">
                        {a.id}
                      </span>
                    </div>
                  </div>
                  <div className="p-3.5 space-y-2.5 flex-1 flex flex-col justify-between">
                    <div className="space-y-1.5">
                      <div className="text-xs font-semibold text-foreground truncate" title={a.filename}>
                        {a.filename}
                      </div>
                      <div className="flex items-center gap-1.5 flex-wrap text-[11px] font-mono">
                        <span className="px-1.5 py-0.5 rounded bg-muted text-foreground">
                          {a.resolution} · {a.duration}s
                        </span>
                        <span className="px-1.5 py-0.5 rounded bg-muted text-foreground">
                          {(a.size_bytes / 1024 / 1024).toFixed(2)} MB
                        </span>
                      </div>
                      {(a.device_summary || a.notes) && <details className="disclosure">
                        <summary><Camera />拍摄信息</summary>
                      {a.device_summary && (
                        <div className="inline-flex items-center gap-1 px-2 py-1 rounded-lg bg-success/15 border border-success/20 text-[11px] text-success w-full">
                          <Camera className="w-3 h-3 shrink-0" />
                          <span className="truncate">{a.device_summary}</span>
                        </div>
                      )}
                      {a.notes && <div className="text-xs text-muted-foreground ">{a.notes}</div>}
                      </details>}
                    </div>
                    <div className="flex items-center gap-2 pt-2 border-t border-border">
                      <a
                        href={a.web_url}
                        download={a.filename}
                        className="cursor-pointer flex-1 inline-flex items-center justify-center gap-1.5 py-1.5 rounded-lg bg-primary hover:bg-primary/85 text-primary-foreground text-xs font-medium transition-colors"
                      >
                        <Download className="w-3.5 h-3.5" />
                        下载 MP4
                      </a>
                      <button
                        type="button"
                        disabled={strippingId === a.id}
                        onClick={() => handleStripC2pa(a)}
                        title="无损清除 C2PA / JUMBF / XMP / SEI 溯源凭证并回读验证 0 残留"
                        className="cursor-pointer inline-flex items-center justify-center gap-1 px-2.5 py-1.5 rounded-lg border border-border bg-background hover:bg-muted text-foreground text-xs font-medium transition-colors"
                      >
                        {strippingId === a.id ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : <ShieldCheck className="w-3.5 h-3.5 text-success" />}
                        清 C2PA
                      </button>
                    </div>
                  </div>
                </div>
              ))}
            </div>
          )
        ) : (
          <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 xl:grid-cols-4 gap-4">
            {filteredMuse.map((v) => (
              <div
                key={`${v.folder}/${v.name}`}
                className="rounded-2xl bg-card border border-border hover:border-info/20 overflow-hidden flex flex-col shadow-xs transition-all"
              >
                <div className="relative bg-black aspect-[9/12] flex items-center justify-center overflow-hidden">
                  {v.cached && v.proxy_url ? (
                    <video
                      src={v.proxy_url}
                      poster={v.thumb_url || undefined}
                      controls
                      preload="none"
                      playsInline
                      className="w-full h-full object-contain"
                    />
                  ) : (
                    <div className="p-4 text-center space-y-2">
                      <Cloud className="w-8 h-8 text-muted-foreground mx-auto" />
                      <div className="text-xs text-muted-foreground">未缓存到本机</div>
                      <button
                        type="button"
                        disabled={syncingName === v.name}
                        onClick={() => handleSyncVideo(v)}
                        className="cursor-pointer inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-info/15 hover:bg-info/15 text-info border border-info/20 text-xs"
                      >
                        {syncingName === v.name ? (
                          <Loader2 className="w-3.5 h-3.5 animate-spin" />
                        ) : (
                          <Play className="w-3.5 h-3.5" />
                        )}
                        同步并预览
                      </button>
                    </div>
                  )}
                  <div className="absolute top-2 left-2 flex items-center gap-1 pointer-events-none">
                    <span className="px-2 py-0.5 rounded-full bg-black/75 text-white text-[11px] border border-white/10">
                      {v.category}
                    </span>
                    <span className="px-2 py-0.5 rounded-full bg-black/75 text-white font-mono text-[11px]">
                      {v.size_text || `${(v.bytes / 1024 / 1024).toFixed(1)}MB`}
                    </span>
                  </div>
                </div>
                <div className="p-3.5 space-y-2.5 flex-1 flex flex-col justify-between">
                  <div>
                    <div className="text-xs font-medium text-foreground truncate" title={v.name}>
                      {v.name}
                    </div>
                    <div className="text-xs text-muted-foreground mt-0.5">{v.mtime_str || v.folder}</div>
                  </div>
                  <div className="grid grid-cols-2 gap-1.5 pt-2 border-t border-border">
                    <button
                      type="button"
                      onClick={() => onSendCloudToQaCanvas(v)}
                      className="cursor-pointer inline-flex items-center justify-center gap-1 py-1.5 px-2 rounded-lg bg-card hover:bg-accent text-info border border-info/20 text-xs font-medium"
                    >
                      <Workflow className="w-3 h-3" />
                      送入画布验收
                    </button>
                    <button
                      type="button"
                      disabled={pullingName === v.name}
                      onClick={() => handleOneClickQa(v)}
                      className="cursor-pointer inline-flex items-center justify-center gap-1 py-1.5 px-2 rounded-lg bg-success/8 hover:bg-success/15 text-success border border-success/20 text-xs font-medium disabled:opacity-40"
                    >
                      {pullingName === v.name ? (
                        <Loader2 className="w-3 h-3 animate-spin" />
                      ) : (
                        <ShieldCheck className="w-3 h-3" />
                      )}
                      一键模型验收
                    </button>
                  </div>
                </div>
              </div>
            ))}
          </div>
        )}
      </div>
    </div>
  )
}
