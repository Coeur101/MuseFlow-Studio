import React, { useMemo, useRef, useState } from 'react'
import {
  CloudDownload,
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
  Trash2,
  Upload,
  X,
} from 'lucide-react'
import { api } from '../api'
import type { Candidate, MuseCloudDoc } from '../types'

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
  const mdInputRef = useRef<HTMLInputElement | null>(null)
  const mp4InputRef = useRef<HTMLInputElement | null>(null)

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
                      <div className="flex items-center gap-1">
                        {c.sheet_url && (
                          <button
                            type="button"
                            onClick={() => onPreviewImage(c.sheet_url, `${c.title} · 2fps 拼图`)}
                            className="cursor-pointer inline-flex items-center gap-1 px-2 py-1 rounded text-xs text-foreground hover:bg-accent"
                          >
                            <Grid className="w-3 h-3 text-info" />
                            2fps 拼图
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
    </div>
  )
}
