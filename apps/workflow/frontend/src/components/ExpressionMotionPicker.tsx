import React, { useEffect, useMemo, useRef, useState } from 'react'
import {
  Check,
  Film,
  Loader2,
  Play,
  Scissors,
  Smile,
  Sparkles,
  Trash2,
  Upload,
  Video,
  X,
} from 'lucide-react'
import { api } from '../api'
import type {
  Candidate,
  ExpressionMotionCombo,
  ExpressionMotionItem,
  ExpressionMotionSynthesis,
} from '../types'

interface Props {
  candidates: Candidate[]
  selectedMotions: ExpressionMotionItem[]
  onSelectedMotionsChange: (items: ExpressionMotionItem[]) => void
  onCreateWorkflowWithMotions: (items: ExpressionMotionItem[], synthesis: ExpressionMotionSynthesis | null) => void
  onToast: (msg: string, isErr?: boolean) => void
}

const ENERGY_LABEL: Record<string, string> = {
  subtle: '柔和',
  natural: '松弛',
  lively: '灵动',
}

export function ExpressionMotionPicker({
  candidates,
  selectedMotions,
  onSelectedMotionsChange,
  onCreateWorkflowWithMotions,
  onToast,
}: Props) {
  const [items, setItems] = useState<ExpressionMotionItem[]>([])
  const [categories, setCategories] = useState<{ name: string; count: number }[]>([])
  const [combos, setCombos] = useState<ExpressionMotionCombo[]>([])
  const [activeCat, setActiveCat] = useState<string>('全部')
  const [loading, setLoading] = useState(true)
  const [synthesis, setSynthesis] = useState<ExpressionMotionSynthesis | null>(null)
  const [synthLoading, setSynthLoading] = useState(false)
  const [targetDuration, setTargetDuration] = useState<number>(10)

  // Upload & Clip states
  const [uploading, setUploading] = useState(false)
  const [clipPanelOpen, setClipPanelOpen] = useState(false)
  const [clipCandId, setClipCandId] = useState('')
  const [clipStart, setClipStart] = useState(0)
  const [clipDur, setClipDur] = useState(6)
  const [clipName, setClipName] = useState('')
  const [clipping, setClipping] = useState(false)
  const [previewVideo, setPreviewVideo] = useState<ExpressionMotionItem | null>(null)

  const fileInputRef = useRef<HTMLInputElement | null>(null)
  const readyCandidates = useMemo(() => candidates.filter((c) => c.status === 'ready'), [candidates])

  const loadLib = async () => {
    setLoading(true)
    try {
      const res = await api.listExpressionMotions()
      setItems(res.items || [])
      setCategories(res.categories || [])
      setCombos(res.combos || [])
    } catch (err: any) {
      onToast(err.message || '加载表情动作库失败', true)
    } finally {
      setLoading(false)
    }
  }

  useEffect(() => {
    loadLib()
  }, []) // eslint-disable-line react-hooks/exhaustive-deps

  useEffect(() => {
    if (!clipCandId && readyCandidates.length > 0) {
      setClipCandId(readyCandidates[0].id)
    }
  }, [readyCandidates, clipCandId])

  // Real-time timeline synthesis whenever ordered sequence or duration changes
  useEffect(() => {
    if (!selectedMotions.length) {
      setSynthesis(null)
      return
    }
    let cancelled = false
    setSynthLoading(true)
    api
      .synthesizeExpressionMotions({
        motion_ids: selectedMotions.map((m) => m.id),
        duration: targetDuration,
        vivacity_level: 'natural',
      })
      .then((res) => {
        if (!cancelled) setSynthesis(res)
      })
      .catch(() => {})
      .finally(() => {
        if (!cancelled) setSynthLoading(false)
      })
    return () => {
      cancelled = true
    }
  }, [selectedMotions, targetDuration])

  const filteredItems = useMemo(() => {
    if (activeCat === '全部') return items
    return items.filter((it) => it.category === activeCat)
  }, [items, activeCat])

  const toggleItem = (it: ExpressionMotionItem) => {
    const exists = selectedMotions.some((x) => x.id === it.id)
    if (exists) {
      onSelectedMotionsChange(selectedMotions.filter((x) => x.id !== it.id))
    } else {
      if (selectedMotions.length >= 4) {
        onToast('单条视频最多串联 4 段表情动作，避免节奏过密', true)
        return
      }
      onSelectedMotionsChange([...selectedMotions, it])
    }
  }

  const applyCombo = (combo: ExpressionMotionCombo) => {
    const byId = new Map(items.map((x) => [x.id, x]))
    const picked = combo.motion_ids.map((id) => byId.get(id)).filter(Boolean) as ExpressionMotionItem[]
    if (!picked.length) return
    onSelectedMotionsChange(picked)
    onToast(`已载入连招套路「${combo.name}」（共 ${picked.length} 段）`)
  }

  const handleUploadMotionVideo = async (file: File) => {
    setUploading(true)
    try {
      const dataUrl: string = await new Promise((resolve, reject) => {
        const r = new FileReader()
        r.onload = () => resolve(String(r.result || ''))
        r.onerror = () => reject(new Error('读取视频失败'))
        r.readAsDataURL(file)
      })
      const res = await api.uploadExpressionMotionVideo({
        name: file.name.replace(/\.[^.]+$/, ''),
        filename: file.name,
        data_url: dataUrl,
      })
      setItems(res.items || [])
      setCategories(res.categories || [])
      onSelectedMotionsChange([res.item, ...selectedMotions.slice(0, 3)])
      onToast(`已入库真人表情驱动视频：${res.item.name}（将直传 @Video1 驱动自然微表情）`)
    } catch (err: any) {
      onToast(err.message || '上传表情驱动视频失败', true)
    } finally {
      setUploading(false)
    }
  }

  const handleClipCandidate = async () => {
    if (!clipCandId) {
      onToast('请先选择一条爆款库视频', true)
      return
    }
    setClipping(true)
    try {
      const res = await api.clipCandidateToExpressionMotion({
        candidate_id: clipCandId,
        name: clipName.trim(),
        start_sec: clipStart,
        duration_sec: clipDur,
      })
      setItems(res.items || [])
      setCategories(res.categories || [])
      onSelectedMotionsChange([res.item, ...selectedMotions.slice(0, 3)])
      setClipPanelOpen(false)
      setClipName('')
      onToast(`已截取真人表情动作片段入库：${res.item.name}`)
    } catch (err: any) {
      onToast(err.message || '截取表情动作片段失败', true)
    } finally {
      setClipping(false)
    }
  }

  const handleDeleteCustom = async (e: React.MouseEvent, id: string) => {
    e.stopPropagation()
    try {
      const res = await api.deleteExpressionMotion(id)
      setItems(res.items || [])
      setCategories(res.categories || [])
      onSelectedMotionsChange(selectedMotions.filter((x) => x.id !== id))
      onToast('已删除自定义表情动作视频')
    } catch (err: any) {
      onToast(err.message || '删除失败', true)
    }
  }

  return (
    <div className="flex flex-col h-full min-h-0">
      {/* Header Toolbar: Upload real driving clip or clip from Viral Library */}
      <div className="p-3 border-b border-border space-y-2 shrink-0 bg-card/60">
        <div className="flex items-center justify-between gap-2">
          <div className="text-xs font-semibold flex items-center gap-1.5 text-foreground">
            <Smile className="size-3.5 text-info" />
            表情动作库（挑选串联合成 · 告别静态僵硬）
          </div>
          <span className="text-[10px] text-muted-foreground font-mono">{items.length} 个动作</span>
        </div>

        <div className="flex items-center gap-1.5">
          <button
            type="button"
            disabled={uploading}
            onClick={() => fileInputRef.current?.click()}
            className="cursor-pointer flex-1 inline-flex items-center justify-center gap-1 py-1.5 px-2 rounded-lg border border-border bg-background hover:bg-muted text-[11px] font-medium"
          >
            {uploading ? <Loader2 className="size-3 animate-spin" /> : <Upload className="size-3" />}
            上传真人表情视频
          </button>
          <input
            ref={fileInputRef}
            type="file"
            accept="video/mp4,video/webm,video/quicktime,video/*"
            className="hidden"
            onChange={(e) => {
              const f = e.target.files?.[0]
              if (f) handleUploadMotionVideo(f)
              e.target.value = ''
            }}
          />
          <button
            type="button"
            onClick={() => setClipPanelOpen((v) => !v)}
            className={`cursor-pointer flex-1 inline-flex items-center justify-center gap-1 py-1.5 px-2 rounded-lg border text-[11px] font-medium ${
              clipPanelOpen ? 'border-foreground bg-foreground text-background' : 'border-border bg-background hover:bg-muted'
            }`}
          >
            <Scissors className="size-3" />
            从爆款库截取片段
          </button>
        </div>

        {/* Inline Clip-From-Viral-Candidate Panel */}
        {clipPanelOpen && (
          <div className="rounded-xl border border-border bg-background p-2.5 space-y-2 text-[11px]">
            <div className="text-muted-foreground">
              截取爆款视频中 3–12 秒自然神态/手势高光片段作为真人驱动视频（仅驱微表情与头肩节奏，人像服装全替换）：
            </div>
            {readyCandidates.length === 0 ? (
              <div className="text-amber-500">爆款库暂无已下载视频，请先上传本地 MP4 或下载抖音爆款。</div>
            ) : (
              <>
                <select
                  value={clipCandId}
                  onChange={(e) => setClipCandId(e.target.value)}
                  className="w-full rounded-lg bg-card border border-border px-2 py-1.5 text-[11px]"
                >
                  {readyCandidates.map((c) => (
                    <option key={c.id} value={c.id}>
                      {c.title.slice(0, 28)} ({c.duration}s)
                    </option>
                  ))}
                </select>
                <div className="grid grid-cols-3 gap-1.5">
                  <input
                    type="text"
                    value={clipName}
                    onChange={(e) => setClipName(e.target.value)}
                    placeholder="动作名（可选）"
                    className="rounded-lg bg-card border border-border px-2 py-1 text-[11px]"
                  />
                  <label className="flex items-center gap-1 bg-card border border-border rounded-lg px-2 py-1">
                    <span className="text-muted-foreground shrink-0">起点s</span>
                    <input
                      type="number"
                      min={0}
                      step={0.5}
                      value={clipStart}
                      onChange={(e) => setClipStart(Number(e.target.value))}
                      className="w-full bg-transparent text-[11px] outline-none"
                    />
                  </label>
                  <label className="flex items-center gap-1 bg-card border border-border rounded-lg px-2 py-1">
                    <span className="text-muted-foreground shrink-0">时长s</span>
                    <input
                      type="number"
                      min={3}
                      max={12}
                      step={0.5}
                      value={clipDur}
                      onChange={(e) => setClipDur(Number(e.target.value))}
                      className="w-full bg-transparent text-[11px] outline-none"
                    />
                  </label>
                </div>
                <button
                  type="button"
                  disabled={clipping}
                  onClick={handleClipCandidate}
                  className="cursor-pointer w-full py-1.5 rounded-lg bg-foreground text-background font-medium inline-flex items-center justify-center gap-1"
                >
                  {clipping ? <Loader2 className="size-3 animate-spin" /> : <Scissors className="size-3" />}
                  立即截取并加入表情动作库
                </button>
              </>
            )}
          </div>
        )}

        {/* One-Click Commercial Combos */}
        <div className="space-y-1">
          <div className="text-[10px] font-medium text-muted-foreground flex items-center gap-1">
            <Sparkles className="size-3" />
            一键套用推荐组合连招：
          </div>
          <div className="flex items-center gap-1 overflow-x-auto pb-0.5">
            {combos.map((cb) => (
              <button
                key={cb.id}
                type="button"
                title={cb.description}
                onClick={() => applyCombo(cb)}
                className="cursor-pointer shrink-0 px-2 py-1 rounded-lg border border-border bg-background hover:bg-muted text-[11px] text-foreground transition-colors"
              >
                {cb.name}
              </button>
            ))}
          </div>
        </div>

        {/* Category Filter Tabs */}
        <div className="flex items-center gap-1 overflow-x-auto">
          {['全部', ...categories.map((c) => c.name)].map((cat) => (
            <button
              key={cat}
              type="button"
              onClick={() => setActiveCat(cat)}
              className={`cursor-pointer shrink-0 px-2 py-0.5 rounded-md text-[11px] border transition-colors ${
                activeCat === cat
                  ? 'bg-foreground text-background border-foreground font-medium'
                  : 'bg-background border-border text-muted-foreground hover:text-foreground'
              }`}
            >
              {cat}
            </button>
          ))}
        </div>
      </div>

      {/* Cards Grid */}
      <div className="flex-1 overflow-y-auto p-3 space-y-2">
        {loading ? (
          <div className="py-10 text-center text-xs text-muted-foreground flex items-center justify-center gap-2">
            <Loader2 className="size-4 animate-spin" />
            加载表情动作库...
          </div>
        ) : (
          <div className="grid grid-cols-1 gap-2">
            {filteredItems.map((it) => {
              const selIdx = selectedMotions.findIndex((x) => x.id === it.id)
              const picked = selIdx >= 0
              const isVid = it.kind === 'motion_video'
              return (
                <div
                  key={it.id}
                  onClick={() => toggleItem(it)}
                  className={`cursor-pointer rounded-xl border p-2.5 transition-all flex items-start gap-2.5 ${
                    picked
                      ? 'border-foreground bg-muted/80 ring-1 ring-foreground/25'
                      : 'border-border bg-background hover:bg-muted/40'
                  }`}
                >
                  {isVid && it.thumb_url ? (
                    <div className="relative w-14 h-16 rounded-lg overflow-hidden bg-black shrink-0 border border-border">
                      <img src={it.thumb_url} alt={it.name} className="w-full h-full object-cover" />
                      <button
                        type="button"
                        onClick={(e) => {
                          e.stopPropagation()
                          setPreviewVideo(it)
                        }}
                        title="预览驱动视频"
                        className="cursor-pointer absolute inset-0 bg-black/35 flex items-center justify-center text-white hover:bg-black/50"
                      >
                        <Play className="size-4 fill-current" />
                      </button>
                    </div>
                  ) : (
                    <div
                      className={`w-8 h-8 rounded-lg flex items-center justify-center shrink-0 text-xs font-bold border ${
                        picked
                          ? 'bg-foreground text-background border-foreground'
                          : 'bg-muted text-muted-foreground border-border'
                      }`}
                    >
                      {picked ? `#${selIdx + 1}` : isVid ? <Video className="size-3.5" /> : <Smile className="size-3.5" />}
                    </div>
                  )}

                  <div className="min-w-0 flex-1 space-y-1">
                    <div className="flex items-center justify-between gap-1.5">
                      <span className="text-xs font-semibold text-foreground truncate">{it.name}</span>
                      <div className="flex items-center gap-1 shrink-0">
                        {isVid && (
                          <span className="px-1.5 py-0.5 rounded bg-info/15 text-info text-[10px] font-medium">
                            真人直驱
                          </span>
                        )}
                        <span className="px-1.5 py-0.5 rounded bg-muted border border-border/70 text-[10px] text-muted-foreground">
                          {ENERGY_LABEL[it.energy] || '松弛'} · {it.duration_sec}s
                        </span>
                        {!it.builtin && (
                          <button
                            type="button"
                            onClick={(e) => handleDeleteCustom(e, it.id)}
                            title="删除"
                            className="cursor-pointer p-0.5 text-muted-foreground hover:text-danger"
                          >
                            <Trash2 className="size-3" />
                          </button>
                        )}
                      </div>
                    </div>
                    <p className="text-[11px] text-muted-foreground leading-snug">{it.beat_arc_zh}</p>
                  </div>

                  {picked && (
                    <span className="w-5 h-5 rounded-full bg-foreground text-background flex items-center justify-center shrink-0 text-[10px] font-bold">
                      {isVid ? selIdx + 1 : <Check className="size-3" />}
                    </span>
                  )}
                </div>
              )
            })}
          </div>
        )}
      </div>

      {/* Bottom Synthesizer Dock: Ordered Sequence + Live Timeline Preview + One-Click Workflow Build */}
      <div className="p-3 border-t border-border bg-card space-y-2 shrink-0">
        <div className="flex items-center justify-between gap-2">
          <span className="text-[11px] font-semibold text-foreground">
            表情动作合成台（已选 {selectedMotions.length}/4 段）
          </span>
          <div className="flex items-center gap-1.5 text-[11px]">
            <select
              value={targetDuration}
              onChange={(e) => setTargetDuration(Number(e.target.value))}
              className="rounded-md bg-background border border-border px-1.5 py-0.5 text-[11px]"
            >
              {[6, 8, 10, 12, 15].map((d) => (
                <option key={d} value={d}>
                  合成 {d}s
                </option>
              ))}
            </select>
            {selectedMotions.length > 0 && (
              <button
                type="button"
                onClick={() => onSelectedMotionsChange([])}
                className="cursor-pointer text-muted-foreground hover:text-danger text-[11px]"
              >
                清空
              </button>
            )}
          </div>
        </div>

        {selectedMotions.length === 0 ? (
          <p className="text-[11px] text-muted-foreground">
            按表演顺序点击上方动作卡片（或直接点推荐连招），系统将自动合成为逐秒去僵微表情时间轴。
          </p>
        ) : (
          <>
            <div className="flex items-center gap-1 flex-wrap">
              {selectedMotions.map((m, i) => (
                <button
                  key={`${m.id}-${i}`}
                  type="button"
                  onClick={() => onSelectedMotionsChange(selectedMotions.filter((_, idx) => idx !== i))}
                  className="cursor-pointer inline-flex items-center gap-1 px-2 py-0.5 rounded-full bg-muted border border-border text-[11px] text-foreground hover:border-danger/60"
                >
                  <span className="font-mono text-[10px] text-muted-foreground">{i + 1}.</span>
                  <span>{m.name}</span>
                  <X className="size-2.5 opacity-70" />
                </button>
              ))}
            </div>

            {synthLoading ? (
              <div className="text-[11px] text-muted-foreground flex items-center gap-1.5 py-1">
                <Loader2 className="size-3 animate-spin" />
                正在合成逐秒微表情时间轴...
              </div>
            ) : (
              synthesis?.timeline_zh && (
                <div className="rounded-lg border border-border bg-background p-2 text-[10px] text-muted-foreground whitespace-pre-wrap leading-relaxed max-h-24 overflow-y-auto font-mono">
                  {synthesis.motion_driver_label && (
                    <div className="text-info font-sans font-medium mb-1 flex items-center gap-1">
                      <Film className="size-3" />
                      已激活真人视频直驱 @Video1：{synthesis.motion_driver_label}
                    </div>
                  )}
                  {synthesis.timeline_zh}
                </div>
              )
            )}

            <button
              type="button"
              onClick={() => onCreateWorkflowWithMotions(selectedMotions, synthesis)}
              className="tool primary w-full !h-9 text-xs font-semibold"
            >
              <Play className="size-3.5 fill-current" />
              用此表情动作合成工作流并一键抽卡
            </button>
          </>
        )}
      </div>

      {/* Inline Video Preview Modal for Real Driving Clips */}
      {previewVideo && previewVideo.video_url && (
        <div
          onClick={() => setPreviewVideo(null)}
          className="fixed inset-0 z-50 bg-black/80 flex items-center justify-center p-6"
        >
          <div
            onClick={(e) => e.stopPropagation()}
            className="w-full max-w-sm rounded-2xl bg-card border border-border overflow-hidden shadow-xl"
          >
            <div className="px-3.5 py-2.5 border-b border-border flex items-center justify-between">
              <span className="text-xs font-semibold truncate">{previewVideo.name}</span>
              <button type="button" onClick={() => setPreviewVideo(null)} className="cursor-pointer p-1 text-muted-foreground">
                <X className="size-4" />
              </button>
            </div>
            <video src={previewVideo.video_url} controls autoPlay loop className="w-full max-h-[65vh] bg-black" />
          </div>
        </div>
      )}
    </div>
  )
}
