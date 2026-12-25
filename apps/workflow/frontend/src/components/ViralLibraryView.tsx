import React, { useMemo, useRef, useState } from 'react'
import {
  Camera,
  CloudDownload,
  Copy,
  ExternalLink,
  FileText,
  Film,
  Grid,
  Heart,
  Link2,
  Loader2,
  RefreshCw,
  Search,
  Send,
  Sparkles,
  Trash2,
  Upload,
  X,
} from 'lucide-react'
import { api } from '../api'
import type { Candidate, MuseCloudDoc, ViralBreakdown } from '../types'

interface Props {
  candidates: Candidate[]
  onRefresh: () => Promise<void>
  onLoadToCanvas: (cand: Candidate, mode: 'exact_replica' | 'similar_type') => void
  onPreviewImage: (url: string, title: string) => void
  onToast: (msg: string, isErr?: boolean) => void
}

export function ViralLibraryView({ candidates, onRefresh, onLoadToCanvas, onPreviewImage, onToast }: Props) {
  const [linkText, setLinkText] = useState('')
  const [submitting, setSubmitting] = useState(false)
  const [filter, setFilter] = useState<'all' | 'pending' | 'selected' | 'done' | 'rejected'>('all')
  const [query, setQuery] = useState('')
  const [sortBy, setSortBy] = useState<'newest' | 'likes' | 'duration'>('newest')
  const [museDocOpen, setMuseDocOpen] = useState(false)
  const [museDocs, setMuseDocs] = useState<MuseCloudDoc[]>([])
  const [loadingDocs, setLoadingDocs] = useState(false)
  const [analyzingId, setAnalyzingId] = useState<string>('')
  const [reportModal, setReportModal] = useState<{ cand: Candidate; bd: ViralBreakdown } | null>(null)
  const mdInputRef = useRef<HTMLInputElement | null>(null)
  const mp4InputRef = useRef<HTMLInputElement | null>(null)

  const handleAnalyzeCandidate = async (cand: Candidate, force = false) => {
    if (!force && cand.breakdown?.analysis) {
      setReportModal({ cand, bd: cand.breakdown })
      return
    }
    setAnalyzingId(cand.id)
    try {
      onToast(`正在调用通用 Skill 深度拆解《${cand.title.slice(0, 18)}》（镜头切点 + 运镜 + 逐秒脚本）...`)
      const res = await api.analyzeCandidate(cand.id, force)
      setReportModal({ cand, bd: res.breakdown })
      await onRefresh()
      onToast('7 维爆款拆解报告已生成并保存')
    } catch (err: any) {
      onToast(err.message || '深度拆解失败', true)
    } finally {
      setAnalyzingId('')
    }
  }

  const filtered = useMemo(() => {
    const q = query.trim().toLowerCase()
    const list = candidates.filter((c) => {
      if (filter !== 'all' && c.selection !== filter) return false
      if (!q) return true
      return (
        c.title.toLowerCase().includes(q) ||
        c.author.toLowerCase().includes(q) ||
        (c.hashtags || []).some((h) => h.toLowerCase().includes(q))
      )
    })
    if (sortBy === 'likes') {
      return [...list].sort((a, b) => (b.likes || 0) - (a.likes || 0))
    }
    if (sortBy === 'duration') {
      return [...list].sort((a, b) => (b.duration || 0) - (a.duration || 0))
    }
    return list
  }, [candidates, filter, query, sortBy])

  const handleSubmitText = async () => {
    if (!linkText.trim()) return
    setSubmitting(true)
    try {
      const isMd = linkText.includes('|') || linkText.includes('###') || linkText.includes('](')
      const res = isMd ? await api.importMarkdown(linkText) : await api.submitLinks(linkText)
      onToast(`已入队 ${res.added_count} 条爆款视频，正在后台自动无水印下载并抽 2fps 拼图`)
      setLinkText('')
      await onRefresh()
    } catch (err: any) {
      onToast(err.message || '解析失败', true)
    } finally {
      setSubmitting(false)
    }
  }

  const handleUploadMd = async (file: File) => {
    try {
      const text = await file.text()
      const res = await api.importMarkdown(text, file.name)
      onToast(`已从 ${file.name} 提取 ${res.links_found} 条链接，新增 ${res.added_count} 条下载任务`)
      await onRefresh()
    } catch (err: any) {
      onToast(err.message || '导入失败', true)
    }
  }

  const handleUploadMp4 = async (file: File) => {
    try {
      onToast(`正在上传并生成 2fps 拆解拼图：${file.name}...`)
      const reader = new FileReader()
      const dataUrl: string = await new Promise((resolve, reject) => {
        reader.onload = () => resolve(String(reader.result || ''))
        reader.onerror = () => reject(new Error('读取文件失败'))
        reader.readAsDataURL(file)
      })
      await api.uploadLocalVideo(file.name, dataUrl)
      onToast(`本地参考视频 ${file.name} 已入库就绪`)
      await onRefresh()
    } catch (err: any) {
      onToast(err.message || '上传失败', true)
    }
  }

  const openMuseDocs = async (refresh = false) => {
    setMuseDocOpen(true)
    setLoadingDocs(true)
    try {
      const res = await api.listMuseDocs(refresh)
      setMuseDocs(res.docs || [])
      if (!res.ok && res.error) onToast(res.error, true)
    } catch (err: any) {
      onToast(err.message || '获取 Muse 云端文档失败', true)
    } finally {
      setLoadingDocs(false)
    }
  }

  const importMuseDoc = async (doc: MuseCloudDoc) => {
    try {
      onToast(`正在读取 Muse 云端文档《${doc.name}》并批量入队下载...`)
      const res = await api.importMuseDoc(doc.name, doc.folder)
      onToast(`《${doc.name}》识别 ${res.links_found} 条链接，新增 ${res.added_count} 条爆款`)
      setMuseDocOpen(false)
      await onRefresh()
    } catch (err: any) {
      onToast(err.message || '导入失败', true)
    }
  }

  return (
    <div className="library-view h-full flex flex-col overflow-hidden bg-muted">
      {/* Top Header & Quick Import */}
      <div className="shrink-0 p-5 border-b border-border bg-card space-y-4">
        <div className="flex items-center justify-between gap-4 flex-wrap">
          <div>
            <h1 className="text-lg font-semibold text-foreground flex items-center gap-2">
              <Film className="w-5 h-5 text-info" />
              爆款资料库
              <span className="text-xs font-mono font-normal px-2 py-0.5 rounded-full bg-info/8 text-info border border-info/20">
                {candidates.length} 条素材
              </span>
            </h1>

          </div>
          <div className="flex items-center gap-2 flex-wrap">
            <button
              type="button"
              onClick={() => openMuseDocs(false)}
              className="cursor-pointer inline-flex items-center gap-1.5 px-3 py-2 rounded-lg bg-foreground/8 hover:bg-foreground/15 text-foreground border border-foreground/20 text-xs font-medium transition-colors"
            >
              <CloudDownload className="w-3.5 h-3.5" />
              云端导入
            </button>
            <button
              type="button"
              onClick={() => mdInputRef.current?.click()}
              className="cursor-pointer inline-flex items-center gap-1.5 px-3 py-2 rounded-lg bg-card hover:bg-accent text-foreground border border-border text-xs transition-colors"
            >
              <FileText className="w-3.5 h-3.5 text-info" />
              导入 MD
            </button>
            <button
              type="button"
              onClick={() => mp4InputRef.current?.click()}
              className="cursor-pointer inline-flex items-center gap-1.5 px-3 py-2 rounded-lg bg-card hover:bg-accent text-foreground border border-border text-xs transition-colors"
            >
              <Upload className="w-3.5 h-3.5 text-success" />
              上传 MP4
            </button>
            <button
              type="button"
              onClick={() => onRefresh()}
              className="cursor-pointer p-2 rounded-lg bg-card hover:bg-accent text-foreground border border-border"
            >
              <RefreshCw className="w-4 h-4" />
            </button>
            <input
              ref={mdInputRef}
              type="file"
              accept=".md,.txt"
              className="hidden"
              onChange={(e) => {
                const f = e.target.files?.[0]
                if (f) handleUploadMd(f)
                e.target.value = ''
              }}
            />
            <input
              ref={mp4InputRef}
              type="file"
              accept="video/mp4"
              className="hidden"
              onChange={(e) => {
                const f = e.target.files?.[0]
                if (f) handleUploadMp4(f)
                e.target.value = ''
              }}
            />
          </div>
        </div>

        {/* Paste Bar */}
        <div className="flex items-stretch gap-2 max-sm:flex-col">
          <div className="relative flex-1">
            <Link2 className="w-4 h-4 text-muted-foreground absolute left-3 top-1/2 -translate-y-1/2" />
            <input
              type="text"
              value={linkText}
              onChange={(e) => setLinkText(e.target.value)}
              onKeyDown={(e) => e.key === 'Enter' && handleSubmitText()}
              placeholder="粘贴抖音链接、口令或 Markdown"
              className="w-full pl-9 pr-3 py-2.5 rounded-xl bg-muted border border-border text-xs text-foreground placeholder:text-muted-foreground focus:border-foreground"
            />
          </div>
          <button
            type="button"
            disabled={submitting || !linkText.trim()}
            onClick={handleSubmitText}
            className="cursor-pointer inline-flex items-center gap-1.5 px-5 min-h-10 rounded-xl bg-primary hover:bg-primary/85 text-primary-foreground text-xs font-semibold disabled:opacity-40 transition-colors"
          >
            {submitting ? <Loader2 className="w-4 h-4 animate-spin" /> : <Send className="w-3.5 h-3.5" />}
            解析下载
          </button>
        </div>

        {/* Filter & Search Row */}
        <div className="flex items-center justify-between gap-3 flex-wrap">
          <div className="flex items-center gap-1.5 bg-background p-1 rounded-lg border border-border">
            {(
              [
                ['all', '全部'],
                ['pending', '待选'],
                ['selected', '已选中'],
                ['done', '已完成'],
                ['rejected', '已淘汰'],
              ] as const
            ).map(([k, lbl]) => (
              <button
                key={k}
                type="button"
                onClick={() => setFilter(k)}
                className={`cursor-pointer px-3 py-1 rounded-md text-xs transition-colors ${
                  filter === k ? 'bg-info/8 text-info font-medium' : 'text-muted-foreground hover:text-foreground'
                }`}
              >
                {lbl}
              </button>
            ))}
          </div>

          <div className="flex items-center gap-2">
            <div className="relative">
              <Search className="w-3.5 h-3.5 text-muted-foreground absolute left-2.5 top-1/2 -translate-y-1/2" />
              <input
                type="text"
                value={query}
                onChange={(e) => setQuery(e.target.value)}
                placeholder="搜索标题、作者、标签..."
                className="pl-8 pr-3 py-1.5 rounded-lg bg-background border border-border text-xs text-foreground w-56 focus:border-foreground"
              />
            </div>
            <select
              value={sortBy}
              onChange={(e) => setSortBy(e.target.value as any)}
              className="rounded-lg bg-background border border-border px-2.5 py-1.5 text-xs text-foreground"
            >
              <option value="newest">最新入库</option>
              <option value="likes">点赞最多</option>
              <option value="duration">时长最长</option>
            </select>
          </div>
        </div>
      </div>

      {/* Cards Grid */}
      <div className="flex-1 overflow-y-auto p-5">
        {filtered.length === 0 ? (
          <div className="h-64 flex flex-col items-center justify-center text-muted-foreground text-sm">
            暂无符合条件的爆款视频，请在上方粘贴抖音链接或导入爆款文档
          </div>
        ) : (
          <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 xl:grid-cols-4 gap-4">
            {filtered.map((c) => (
              <div
                key={c.id}
                className="rounded-2xl bg-card border border-border hover:border-muted-foreground/50 overflow-hidden flex flex-col transition-all duration-150 shadow-lg"
              >
                <div className="relative bg-black aspect-[9/12] flex items-center justify-center overflow-hidden">
                  {c.video_url ? (
                    <video
                      src={c.video_url}
                      controls
                      preload="metadata"
                      playsInline
                      className="w-full h-full object-contain bg-black"
                    />
                  ) : (
                    <div className="text-xs text-muted-foreground flex items-center gap-2">
                      {c.status === 'failed' ? c.error || '下载失败' : '正在解析无水印视频...'}
                    </div>
                  )}
                  <div className="absolute top-2 left-2 flex items-center gap-1.5 pointer-events-none">
                    <span className="px-2 py-0.5 rounded-full bg-black/75 backdrop-blur-sm text-[11px] font-mono text-white border border-white/10">
                      {c.duration ? `${c.duration}s` : '-'} · {c.resolution || '-'}
                    </span>
                    {c.likes != null && (
                      <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded-full bg-black/75 backdrop-blur-sm text-[11px] text-white border border-white/10">
                        <Heart className="w-2.5 h-2.5 fill-current" />
                        {c.likes >= 10000 ? `${(c.likes / 10000).toFixed(1)}w` : c.likes}
                      </span>
                    )}
                  </div>
                </div>

                <div className="p-3.5 flex-1 flex flex-col justify-between gap-3">
                  <div>
                    <div className="flex items-center justify-between gap-2 text-xs text-muted-foreground mb-1">
                      <span className="truncate font-medium text-foreground">{c.author || '抖音作者'}</span>
                      <span
                        className={`px-1.5 py-0.5 rounded text-[11px] ${
                          c.selection === 'done'
                            ? 'bg-success/8 text-success'
                            : c.selection === 'selected'
                              ? 'bg-info/8 text-info'
                              : c.selection === 'rejected'
                                ? 'bg-muted text-muted-foreground'
                                : 'bg-warning/8 text-warning'
                        }`}
                      >
                        {c.selection === 'done'
                          ? '已完成'
                          : c.selection === 'selected'
                            ? '已选中'
                            : c.selection === 'rejected'
                              ? '已淘汰'
                              : '待选'}
                      </span>
                    </div>
                    <div className="text-xs text-foreground font-medium line-clamp-2 leading-relaxed">{c.title}</div>
                  </div>

                  <div className="space-y-1.5">
                    <div className="grid grid-cols-2 gap-1.5">
                      <button
                        type="button"
                        disabled={c.status !== 'ready'}
                        onClick={() => onLoadToCanvas(c, 'exact_replica')}
                        className="cursor-pointer py-1.5 px-2 rounded-lg bg-primary hover:bg-primary/85 text-primary-foreground text-xs font-semibold transition-colors disabled:opacity-40"
                      >
                        画布动作复刻
                      </button>
                      <button
                        type="button"
                        disabled={c.status !== 'ready'}
                        onClick={() => onLoadToCanvas(c, 'similar_type')}
                        className="cursor-pointer py-1.5 px-2 rounded-lg bg-card hover:bg-accent text-foreground border border-foreground/20 text-xs font-medium transition-colors disabled:opacity-40"
                      >
                        同类二创画布
                      </button>
                    </div>
                    <div className="flex items-center justify-between pt-1 border-t border-border">
                      <div className="flex items-center gap-1 flex-wrap">
                        <button
                          type="button"
                          disabled={c.status !== 'ready' || analyzingId === c.id}
                          onClick={() => handleAnalyzeCandidate(c, false)}
                          className={`cursor-pointer inline-flex items-center gap-1 px-2 py-1 rounded text-xs font-medium transition-colors disabled:opacity-40 ${
                            c.breakdown?.analysis
                              ? 'bg-success/10 text-success border border-success/25 hover:bg-success/15'
                              : 'text-foreground hover:bg-accent'
                          }`}
                        >
                          {analyzingId === c.id ? (
                            <Loader2 className="w-3 h-3 animate-spin" />
                          ) : (
                            <Camera className="w-3 h-3 text-info" />
                          )}
                          {c.breakdown?.analysis ? '看拆解报告' : '运镜脚本拆解'}
                        </button>
                        {c.sheet_url && (
                          <button
                            type="button"
                            onClick={() => onPreviewImage(c.sheet_url, `${c.title} · 2fps 拼图`)}
                            className="cursor-pointer inline-flex items-center gap-1 px-2 py-1 rounded text-xs text-muted-foreground hover:text-foreground hover:bg-accent"
                          >
                            <Grid className="w-3 h-3" />
                            拼图
                          </button>
                        )}
                      </div>
                      <div className="flex items-center gap-1">
                        <button
                          type="button"
                          onClick={async () => {
                            await api.updateCandidateSelection(c.id, c.selection === 'rejected' ? 'pending' : 'rejected')
                            await onRefresh()
                          }}
                          className="cursor-pointer px-2 py-1 rounded text-xs text-muted-foreground hover:text-foreground hover:bg-accent"
                        >
                          {c.selection === 'rejected' ? '恢复' : '淘汰'}
                        </button>
                        <button
                          type="button"
                          onClick={async () => {
                            await api.deleteCandidate(c.id)
                            await onRefresh()
                          }}
                          title="删除"
                          className="cursor-pointer p-1 rounded text-muted-foreground hover:text-danger hover:bg-danger/8"
                        >
                          <Trash2 className="w-3.5 h-3.5" />
                        </button>
                      </div>
                    </div>
                  </div>
                </div>
              </div>
            ))}
          </div>
        )}
      </div>

      {/* Muse Cloud Docs Modal */}
      {museDocOpen && (
        <div className="fixed inset-0 z-50 bg-black/45 backdrop-blur-sm flex items-center justify-center p-4">
          <div className="w-full max-w-xl rounded-2xl bg-card border border-border overflow-hidden shadow-lg">
            <div className="px-5 py-3.5 border-b border-border flex items-center justify-between">
              <div className="text-sm font-semibold text-foreground">Muse 云端爆款 Markdown 文档</div>
              <div className="flex items-center gap-2">
                <button
                  type="button"
                  onClick={() => openMuseDocs(true)}
                  className="cursor-pointer px-2.5 py-1 rounded-lg bg-accent text-xs text-foreground hover:bg-border"
                >
                  强制刷新
                </button>
                <button
                  type="button"
                  onClick={() => setMuseDocOpen(false)}
                  className="cursor-pointer p-1 text-muted-foreground hover:text-foreground"
                >
                  <X className="w-4 h-4" />
                </button>
              </div>
            </div>
            <div className="p-4 max-h-[65vh] overflow-y-auto space-y-2">
              {loadingDocs ? (
                <div className="py-12 flex items-center justify-center gap-2 text-xs text-muted-foreground">
                  <Loader2 className="w-4 h-4 animate-spin text-foreground" />
                  正在读取 Muse 云端文档列表...
                </div>
              ) : museDocs.length === 0 ? (
                <div className="py-10 text-center text-xs text-muted-foreground">未发现云端 .md 文档（请检查 Muse2API 连接）</div>
              ) : (
                museDocs.map((doc) => (
                  <div
                    key={`${doc.folder}/${doc.name}`}
                    className="p-3 rounded-xl bg-background border border-border flex items-center justify-between gap-3"
                  >
                    <div className="min-w-0">
                      <div className="text-xs font-medium text-foreground truncate">{doc.name}</div>
                      <div className="text-xs text-muted-foreground mt-0.5">
                        {doc.folder} · {doc.size_text || ''} · {doc.modified || ''}
                      </div>
                    </div>
                    <button
                      type="button"
                      onClick={() => importMuseDoc(doc)}
                      className="cursor-pointer shrink-0 inline-flex items-center gap-1 px-3 py-1.5 rounded-lg bg-primary hover:bg-primary/85 text-primary-foreground text-xs font-medium"
                    >
                      <ExternalLink className="w-3 h-3" />
                      解析导入
                    </button>
                  </div>
                ))
              )}
            </div>
          </div>
        </div>
      )}

      {/* 7-Dimension Viral Breakdown Modal (powered by universal skill viral-video-deconstructor) */}
      {reportModal && (() => {
        const { cand, bd } = reportModal
        const an = bd.analysis
        const sc = bd.forensics?.scenes || {}
        const au = bd.forensics?.audio || {}
        const st = bd.forensics?.stream || {}
        return (
          <div className="fixed inset-0 z-50 bg-black/55 backdrop-blur-sm flex items-center justify-center p-4">
            <div className="w-full max-w-5xl max-h-[90vh] rounded-2xl bg-card border border-border overflow-hidden shadow-2xl flex flex-col">
              {/* Header */}
              <div className="px-5 py-3.5 border-b border-border flex items-center justify-between gap-3 flex-wrap">
                <div className="min-w-0">
                  <div className="text-sm font-semibold text-foreground flex items-center gap-2">
                    <Camera className="w-4 h-4 text-info shrink-0" />
                    <span className="truncate">爆款 7 维拆解（运镜 · 脚本 · 二创公式）：{cand.title}</span>
                  </div>
                  <div className="text-[11px] text-muted-foreground font-mono mt-0.5">
                    通用 Skill: {bd.skill} · {st.duration || cand.duration}s · {st.resolution || cand.resolution} · {sc.shot_count || 1} 镜 (ASL {sc.avg_shot_length_sec || '-'}s · {sc.pacing_style || '-'})
                  </div>
                </div>
                <div className="flex items-center gap-1.5 shrink-0">
                  <button
                    type="button"
                    onClick={() => {
                      navigator.clipboard?.writeText(bd.markdown_report || '')
                      onToast('已复制完整 Markdown 拆解报告')
                    }}
                    className="cursor-pointer inline-flex items-center gap-1 px-2.5 py-1.5 rounded-lg border border-border hover:bg-muted text-xs"
                  >
                    <Copy className="w-3.5 h-3.5" />
                    复制 MD
                  </button>
                  <button
                    type="button"
                    disabled={analyzingId === cand.id}
                    onClick={() => handleAnalyzeCandidate(cand, true)}
                    className="cursor-pointer inline-flex items-center gap-1 px-2.5 py-1.5 rounded-lg border border-border hover:bg-muted text-xs"
                  >
                    {analyzingId === cand.id ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : <RefreshCw className="w-3.5 h-3.5" />}
                    重新拆解
                  </button>
                  <button
                    type="button"
                    onClick={() => {
                      setReportModal(null)
                      onLoadToCanvas(cand, 'similar_type')
                    }}
                    className="cursor-pointer inline-flex items-center gap-1 px-3 py-1.5 rounded-lg bg-primary text-primary-foreground text-xs font-medium"
                  >
                    <Sparkles className="w-3.5 h-3.5" />
                    按此公式去二创
                  </button>
                  <button
                    type="button"
                    onClick={() => setReportModal(null)}
                    className="cursor-pointer p-1.5 rounded-lg hover:bg-muted text-muted-foreground"
                  >
                    <X className="w-4 h-4" />
                  </button>
                </div>
              </div>

              {/* Body */}
              <div className="flex-1 overflow-y-auto p-5 space-y-5 text-xs">
                {/* Summary + Forensics Metrics */}
                <div className="rounded-xl border border-border bg-background p-3.5 space-y-2.5">
                  <p className="text-sm font-medium text-foreground leading-relaxed">{an.summary_zh}</p>
                  <div className="flex items-center gap-2 flex-wrap font-mono text-[11px] text-muted-foreground">
                    <span className="px-2 py-0.5 rounded bg-muted border border-border">赛道：{an.genre_positioning?.track}</span>
                    <span className="px-2 py-0.5 rounded bg-muted border border-border">镜头数：{sc.shot_count || 1} 镜</span>
                    <span className="px-2 py-0.5 rounded bg-muted border border-border">平均镜头时长 ASL：{sc.avg_shot_length_sec || '-'}s</span>
                    <span className="px-2 py-0.5 rounded bg-muted border border-border">
                      音频高潮秒点：{(au.peak_timestamps || []).length ? (au.peak_timestamps || []).map((t) => `${t}s`).join(', ') : '平稳'}
                    </span>
                  </div>
                </div>

                {/* Keyframes Strip */}
                {bd.keyframes_url && (
                  <div className="space-y-1.5">
                    <div className="font-semibold text-foreground">黄金 3 秒与逐镜头关键帧取证（点击放大）</div>
                    <img
                      src={bd.keyframes_url}
                      alt="关键帧取证"
                      onClick={() => onPreviewImage(bd.keyframes_url!, `${cand.title} · 关键帧取证`)}
                      className="cursor-pointer w-full rounded-xl border border-border bg-black max-h-60 object-contain"
                    />
                  </div>
                )}

                {/* 3s Hook + Cinematography Grid */}
                <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
                  <div className="rounded-xl border border-border bg-background p-4 space-y-2">
                    <div className="font-semibold text-foreground">黄金 3 秒钩子拆解（0s - 3s）</div>
                    <div><span className="text-muted-foreground">视觉钩子：</span>{an.hook_3s?.visual_hook}</div>
                    <div><span className="text-muted-foreground">文案/字幕钩子：</span>{an.hook_3s?.text_hook}</div>
                    <div><span className="text-muted-foreground">听觉/节奏钩子：</span>{an.hook_3s?.audio_hook}</div>
                    <div><span className="text-muted-foreground">止滑留存原理：</span>{an.hook_3s?.stop_scroll_reason}</div>
                  </div>
                  <div className="rounded-xl border border-border bg-background p-4 space-y-2">
                    <div className="font-semibold text-foreground">运镜与视听语言分析</div>
                    <div><span className="text-muted-foreground">景别推进：</span>{an.camera_cinematography?.shot_size_progression}</div>
                    <div><span className="text-muted-foreground">机位角度：</span>{an.camera_cinematography?.camera_angles}</div>
                    <div><span className="text-muted-foreground">运镜与转场：</span>{an.camera_cinematography?.camera_movements}</div>
                    <div><span className="text-muted-foreground">光线与色调：</span>{an.camera_cinematography?.lighting_and_color}</div>
                    <div><span className="text-muted-foreground">画面质感：</span>{an.camera_cinematography?.visual_texture}</div>
                  </div>
                </div>

                {/* Shot-by-Shot Script Table */}
                <div className="space-y-2">
                  <div className="font-semibold text-foreground">逐镜头分镜与脚本表</div>
                  <div className="rounded-xl border border-border overflow-x-auto bg-background">
                    <table className="w-full text-left border-collapse text-xs">
                      <thead className="bg-muted text-muted-foreground border-b border-border">
                        <tr>
                          <th className="py-2 px-3 whitespace-nowrap">镜号</th>
                          <th className="py-2 px-3 whitespace-nowrap">时间段</th>
                          <th className="py-2 px-3 whitespace-nowrap">景别/机位</th>
                          <th className="py-2 px-3 whitespace-nowrap">运镜与转场</th>
                          <th className="py-2 px-3">画面主体与动作</th>
                          <th className="py-2 px-3">字幕/口播</th>
                          <th className="py-2 px-3">留存作用</th>
                        </tr>
                      </thead>
                      <tbody className="divide-y divide-border">
                        {(an.shot_script || []).map((row, idx) => (
                          <tr key={`${row.shot_no}-${idx}`}>
                            <td className="py-2 px-3 font-mono font-semibold whitespace-nowrap">{row.shot_no}</td>
                            <td className="py-2 px-3 font-mono whitespace-nowrap">{row.time_range}</td>
                            <td className="py-2 px-3 whitespace-nowrap">{row.framing_angle}</td>
                            <td className="py-2 px-3">{row.camera_move_transition}</td>
                            <td className="py-2 px-3 leading-relaxed">{row.visual_action}</td>
                            <td className="py-2 px-3">{row.caption_or_voiceover}</td>
                            <td className="py-2 px-3 text-muted-foreground">{row.retention_role}</td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                </div>

                {/* Remix Formula & Adaptation Ideas */}
                <div className="rounded-xl border border-border bg-background p-4 space-y-3">
                  <div className="font-semibold text-foreground">可复用「同类爆款二创公式」</div>
                  <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
                    <div>
                      <div className="text-muted-foreground mb-1">必须保留的不变骨架：</div>
                      <div className="flex flex-wrap gap-1.5">
                        {(an.remix_formula?.keep_invariants || []).map((x, i) => (
                          <span key={i} className="px-2 py-0.5 rounded bg-success/10 text-success border border-success/25">{x}</span>
                        ))}
                      </div>
                    </div>
                    <div>
                      <div className="text-muted-foreground mb-1">彻底去重的可替换变量：</div>
                      <div className="flex flex-wrap gap-1.5">
                        {(an.remix_formula?.swap_variables || []).map((x, i) => (
                          <span key={i} className="px-2 py-0.5 rounded bg-info/10 text-info border border-info/25">{x}</span>
                        ))}
                      </div>
                    </div>
                  </div>
                  {an.remix_formula?.director_brief_zh && (
                    <div className="rounded-lg bg-muted p-2.5 text-foreground">
                      <span className="font-semibold">AI 导演一句话二创指令：</span>
                      {an.remix_formula.director_brief_zh}
                    </div>
                  )}
                  <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
                    {(an.remix_formula?.adaptation_ideas || []).map((ad, idx) => (
                      <div key={idx} className="rounded-lg border border-border bg-card p-3 space-y-1">
                        <div className="font-semibold text-foreground">改编方案 {idx + 1}：{ad.title}</div>
                        <div className="text-muted-foreground">切入角度：{ad.angle}</div>
                        <div>前 3 秒钩子：{ad.opening_hook}</div>
                        <div className="text-muted-foreground leading-relaxed">分镜大纲：{ad.script_outline}</div>
                      </div>
                    ))}
                  </div>
                </div>
              </div>
            </div>
          </div>
        )
      })()}
    </div>
  )
}
