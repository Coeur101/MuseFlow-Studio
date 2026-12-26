import React, { useEffect, useMemo, useRef, useState } from 'react'
import { DailyReview } from './DailyReview'
import {
  Camera,
  CheckCircle2,
  CloudDownload,
  Copy,
  ExternalLink,
  FileText,
  Film,
  Grid,
  Heart,
  Layers,
  Link2,
  Loader2,
  Play,
  RefreshCw,
  Search,
  Send,
  ShieldCheck,
  Sparkles,
  Trash2,
  Upload,
  X,
  XCircle,
} from 'lucide-react'
import { api } from '../api'
import type { Candidate, ExtractedViralAssets, MuseCloudDoc, PresetVerificationRun, ViralBreakdown } from '../types'

interface Props {
  candidates: Candidate[]
  onRemix: (id: string) => void
  onRefresh: () => Promise<void>
  onLoadToCanvas: (cand: Candidate, mode: 'exact_replica' | 'similar_type') => void
  onPreviewImage: (url: string, title: string) => void
  onToast: (msg: string, isErr?: boolean) => void
}

export function ViralLibraryView({ onRemix, candidates, onRefresh, onLoadToCanvas, onPreviewImage, onToast }: Props) {
  const [linkText, setLinkText] = useState('')
  const [daily, setDaily] = useState(location.hash === '#daily')
  const [submitting, setSubmitting] = useState(false)
  const [discover, setDiscover] = useState(false)
  const [topic, setTopic] = useState('')
  const [preparing, setPreparing] = useState('')
  const prepare = async (id: string) => {
    if (preparing) return
    setPreparing(id)
    try {
      await api.prepareRemix(id)
      await onRefresh()
      onRemix(id)
    } catch (error: any) {
      onToast(error.message || '拆解失败，请重试', true)
      await onRefresh()
    } finally {
      setPreparing('')
    }
  }
  const [filter, setFilter] = useState<'all' | 'pending' | 'selected' | 'done' | 'rejected'>('all')
  const [query, setQuery] = useState('')
  const [sortBy, setSortBy] = useState<'newest' | 'likes' | 'duration'>('newest')
  const [museDocOpen, setMuseDocOpen] = useState(false)
  const [museDocs, setMuseDocs] = useState<MuseCloudDoc[]>([])
  const [loadingDocs, setLoadingDocs] = useState(false)
  const [analyzingId, setAnalyzingId] = useState<string>('')
  const [extractingId, setExtractingId] = useState<string>('')
  const [reportModal, setReportModal] = useState<{ cand: Candidate; bd: ViralBreakdown } | null>(null)
  const [assetModal, setAssetModal] = useState<{ cand: Candidate; ext: ExtractedViralAssets } | null>(null)
  const [activeVer, setActiveVer] = useState<PresetVerificationRun | null>(null)
  const [verifyingModel, setVerifyingModel] = useState<string>('')
  const [autoExtract, setAutoExtract] = useState<boolean>(true)
  const [autoVerify, setAutoVerify] = useState<boolean>(false)
  const mdInputRef = useRef<HTMLInputElement | null>(null)
  const mp4InputRef = useRef<HTMLInputElement | null>(null)

  useEffect(() => {
    api.getSettings().then((s) => {
      if (typeof s.auto_extract_viral_assets === 'boolean') setAutoExtract(s.auto_extract_viral_assets)
      if (typeof s.auto_verify_viral_assets === 'boolean') setAutoVerify(s.auto_verify_viral_assets)
    }).catch(() => {})
  }, [])

  useEffect(() => {
    const close = (event: KeyboardEvent) => {
      if (event.key !== 'Escape') return
      if (reportModal) setReportModal(null)
      else if (assetModal) setAssetModal(null)
      else setMuseDocOpen(false)
    }
    window.addEventListener('keydown', close)
    return () => window.removeEventListener('keydown', close)
  }, [reportModal, assetModal])

  // Poll active preset verification run while modal is open
  useEffect(() => {
    if (!activeVer || activeVer.status !== 'running') return
    const timer = window.setInterval(async () => {
      try {
        const res = await api.getPresetVerification(activeVer.id)
        setActiveVer(res.verification)
        if (res.verification.status !== 'running') {
          await onRefresh()
          onToast(
            res.verification.passed
              ? '四维素材参考验证通过（6/6 PASS），已回写至素材库'
              : '参考验证已完成（请查看 QA 评分详情）',
            !res.verification.passed,
          )
        }
      } catch {
        // silent
      }
    }, 3500)
    return () => window.clearInterval(timer)
  }, [activeVer, onRefresh, onToast])

  const handleToggleAutoExtract = async (checked: boolean) => {
    setAutoExtract(checked)
    try {
      await api.saveSettings({ auto_extract_viral_assets: checked })
      onToast(checked ? '已开启：抖音爆款下载后全自动提炼表情/动作/服装/妆容入素材库' : '已关闭自动提炼素材')
    } catch (err: any) {
      setAutoExtract(!checked)
      onToast(err.message || '保存设置失败', true)
    }
  }

  const handleToggleAutoVerify = async (checked: boolean) => {
    setAutoVerify(checked)
    try {
      await api.saveSettings({ auto_verify_viral_assets: checked })
      onToast(checked ? '已开启：提炼入库后自动生成短片并执行参考验证' : '已关闭入库后自动验证')
    } catch (err: any) {
      setAutoVerify(!checked)
      onToast(err.message || '保存设置失败', true)
    }
  }

  const handleExtractAssets = async (cand: Candidate, force = false) => {
    if (!force && cand.extracted_assets?.items && Object.keys(cand.extracted_assets.items).length === 4) {
      setAssetModal({ cand, ext: cand.extracted_assets })
      const vid = cand.extracted_assets.last_verification?.verification_id
      if (vid) {
        api.getPresetVerification(vid).then((r) => setActiveVer(r.verification)).catch(() => setActiveVer(null))
      } else {
        setActiveVer(null)
      }
      return
    }
    setExtractingId(cand.id)
    try {
      onToast(`正在自动提炼《${cand.title.slice(0, 16)}》的表情、动作、服装、妆容并写入素材库...`)
      const res = await api.extractCandidateAssets(cand.id, { force })
      setAssetModal({ cand, ext: res.extracted })
      setActiveVer(res.verification || null)
      await onRefresh()
      onToast('已自动入库表情、动作（含真人驱动片段）、服装、妆容至素材库')
    } catch (err: any) {
      onToast(err.message || '提炼四维素材失败', true)
    } finally {
      setExtractingId('')
    }
  }

  const handleStartVerifySet = async (cand: Candidate, videoModel: string) => {
    setVerifyingModel(videoModel)
    try {
      const res = await api.verifyPresets({
        candidate_id: cand.id,
        video_model: videoModel,
        video_resolution: '720p',
        duration: 5,
      })
      setActiveVer(res.verification)
      onToast(`已启动参考验证（${videoModel === 'gemini-omni-1.2-flash' ? 'Google Flow' : 'Muse Video 2.0'}），将自动生成短片并跑本地模型 QA`)
      await onRefresh()
    } catch (err: any) {
      onToast(err.message || '发起参考验证失败', true)
    } finally {
      setVerifyingModel('')
    }
  }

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
    if (submitting || !(discover ? topic : linkText).trim()) return
    setSubmitting(true)
    try {
      if (discover) {
        const result = await api.discoverCandidates(topic.trim())
        if (!result.links_found) return onToast('未找到作品链接，试试其他主题或直接粘贴链接', true)
        setSortBy('likes')
        setQuery('')
        setFilter('all')
        onToast(result.added_count ? '已加入 ' + result.added_count + ' 条候选，下载后核对点赞量' : '这些视频已在库中')
        await onRefresh()
        return
      }
      const isMd = linkText.includes('|') || linkText.includes('###') || linkText.includes('](')
      const res = isMd ? await api.importMarkdown(linkText) : await api.submitLinks(linkText)
      onToast(`已加入 ${res.added_count} 条视频`)
      if (res.added_count) setLinkText('')
      else onToast('没有新链接，请检查格式或重复项', true)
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

  if (daily) return <DailyReview close={() => setDaily(false)} />
  return (
    <div className="library-view h-full flex flex-col overflow-hidden bg-muted">
      {/* Top Header & Quick Import */}
      <div className="shrink-0 p-5 border-b border-border bg-card space-y-4">
        <div className="flex items-center justify-between gap-4 flex-wrap">
          <div>
            <h1 className="text-lg font-semibold text-foreground flex items-center gap-2">
              <Film className="w-5 h-5 text-info" />
              抖音选片
              <button className="rounded-lg bg-foreground px-3 py-1.5 text-background text-xs cursor-pointer"
                onClick={() => setDaily(true)}>每日审片 · Top 10</button>
              <span className="text-xs font-mono font-normal px-2 py-0.5 rounded-full bg-info/8 text-info border border-info/20">
                {candidates.length} 条素材
              </span>
            </h1>

          </div>
          <div className="flex items-center gap-2 flex-wrap">
            <label className="cursor-pointer inline-flex items-center gap-1.5 px-2.5 py-1.5 rounded-lg bg-muted border border-border text-xs text-foreground">
              <input
                type="checkbox"
                checked={autoExtract}
                onChange={(e) => handleToggleAutoExtract(e.target.checked)}
                className="accent-primary"
              />
              自动提炼素材
            </label>
            <label className="cursor-pointer inline-flex items-center gap-1.5 px-2.5 py-1.5 rounded-lg bg-muted border border-border text-xs text-foreground">
              <input
                type="checkbox"
                checked={autoVerify}
                onChange={(e) => handleToggleAutoVerify(e.target.checked)}
                className="accent-primary"
              />
              生成验证片（耗额度）
            </label>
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
              aria-label="刷新视频列表"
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
          <div className="inline-flex gap-1">
            {['粘贴链接', '搜集爆款'].map((title, i) => (
              <button key={title} type="button" aria-pressed={discover === !!i}
                className={'tool ' + (discover === !!i ? 'outlined bg-muted' : 'text-muted-foreground')}
                onClick={() => setDiscover(!!i)}>{title}</button>
            ))}
          </div>
          <div className="relative flex-1">
            <Link2 className="w-4 h-4 text-muted-foreground absolute left-3 top-1/2 -translate-y-1/2" />
            <input
              type="text"
              aria-label={discover ? '搜集主题' : '抖音分享链接'}
              value={discover ? topic : linkText}
              onChange={(e) => (discover ? setTopic : setLinkText)(e.target.value)}
              onKeyDown={(e) => e.key === 'Enter' && !e.nativeEvent.isComposing && handleSubmitText()}
              placeholder={discover ? '近 7 天高赞视频，例如「街头穿搭」' : '抖音链接、口令或 Markdown'}
              className="w-full pl-9 pr-3 py-2.5 rounded-xl bg-muted border border-border text-xs text-foreground placeholder:text-muted-foreground focus:border-foreground"
            />
          </div>
          <button
            type="button"
            disabled={submitting || !(discover ? topic : linkText).trim()}
            onClick={handleSubmitText}
            className="cursor-pointer inline-flex items-center gap-1.5 px-5 min-h-10 rounded-xl bg-primary hover:bg-primary/85 text-primary-foreground text-xs font-semibold disabled:opacity-40 transition-colors"
          >
            {submitting ? <Loader2 className="w-4 h-4 animate-spin" /> : <Send className="w-3.5 h-3.5" />}
            {submitting ? '处理中…' : discover ? '用 Muse 搜集' : '导入视频'}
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
                aria-pressed={filter === k}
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
                aria-label="搜索素材"
                placeholder="搜索标题、作者、标签..."
                className="pl-8 pr-3 py-1.5 rounded-lg bg-background border border-border text-xs text-foreground w-56 focus:border-foreground"
              />
            </div>
            <select
              aria-label="视频排序"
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
            {candidates.length ? '没有匹配的视频' : '按主题搜集，或粘贴抖音分享链接'}
          </div>
        ) : (
          <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 xl:grid-cols-4 gap-4">
            {filtered.map((c) => (
              <div
                key={c.id}
                className="rounded-2xl bg-card border border-border hover:border-muted-foreground/50 overflow-hidden flex flex-col transition-all duration-150 shadow-sm"
              >
                <div className="relative bg-black aspect-[9/12] max-h-[42vh] flex items-center justify-center overflow-hidden">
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
                      {c.status === 'failed' ? c.error || '下载失败' : '正在下载…'}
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
                        disabled={c.status !== 'ready' || !!preparing}
                        onClick={() => prepare(c.id)}
                        className="cursor-pointer py-1.5 px-2 rounded-lg bg-primary hover:bg-primary/85 text-primary-foreground text-xs font-semibold transition-colors disabled:opacity-40"
                      >
                        {preparing === c.id ? '正在拆解…' : '自动二创'}
                      </button>
                      <button
                        type="button"
                        disabled={c.status !== 'ready'}
                        onClick={() => onLoadToCanvas(c, 'similar_type')}
                        className="cursor-pointer py-1.5 px-2 rounded-lg bg-card hover:bg-accent text-foreground border border-foreground/20 text-xs font-medium transition-colors disabled:opacity-40"
                      >
                        二创画布
                      </button>
                    </div>
                    {(c.asset_extract_status === 'failed' || c.analysis_status === 'failed') && (
                      <div role="status" className="text-xs text-danger break-words">
                        {c.analysis_status === 'failed' ? '拆解失败' : '提炼失败'} · {(c.analysis_error || c.asset_extract_error || '请重试').slice(0, 90)}
                      </div>
                    )}
                    <div className="flex flex-wrap items-center justify-between pt-1 border-t border-border">
                      <div className="flex items-center gap-1 flex-wrap">
                        <button
                          type="button"
                          disabled={c.status !== 'ready' || extractingId === c.id || c.asset_extract_status === 'extracting'}
                          onClick={() => handleExtractAssets(c, false)}
                          className={`cursor-pointer inline-flex items-center gap-1 px-2 py-1 rounded text-xs font-medium transition-colors disabled:opacity-40 ${
                            c.extracted_assets?.items && Object.keys(c.extracted_assets.items).length === 4
                              ? 'bg-info/10 text-info border border-info/25 hover:bg-info/15'
                              : 'bg-warning/10 text-warning border border-warning/25 hover:bg-warning/15'
                          }`}
                        >
                          {extractingId === c.id || c.asset_extract_status === 'extracting' ? (
                            <Loader2 className="w-3 h-3 animate-spin" />
                          ) : (
                            <Layers className="w-3 h-3" />
                          )}
                          {extractingId === c.id || c.asset_extract_status === 'extracting'
                            ? '提炼入库中...'
                            : c.extracted_assets?.items && Object.keys(c.extracted_assets.items).length === 4
                              ? '查看素材'
                              : '提炼素材'}
                        </button>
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
                          {c.breakdown?.analysis ? '查看分镜' : '分镜拆解'}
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
                          onClick={() => onLoadToCanvas(c, 'exact_replica')}
                          disabled={c.status !== 'ready'}
                          className="text-xs text-muted-foreground px-1">复刻</button>
                        <button type="button"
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
                            if (!window.confirm('从选片库删除这条视频？')) return
                            await api.deleteCandidate(c.id)
                            await onRefresh()
                          }}
                          title="删除" aria-label={"删除 " + c.title}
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
          <div className="w-full max-w-xl rounded-2xl bg-card border border-border overflow-hidden shadow-sm">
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

      {/* 4-Dimension Extracted Viral Reference Assets & Verification Modal */}
      {assetModal && (() => {
        const { cand, ext } = assetModal
        const dims: { key: 'outfits' | 'makeups' | 'expressions' | 'actions'; label: string; color: string }[] = [
          { key: 'outfits', label: '服装穿搭', color: 'bg-warning/10 text-warning border-warning/25' },
          { key: 'makeups', label: '妆容氛围', color: 'bg-danger/10 text-danger border-danger/25' },
          { key: 'expressions', label: '表情管理', color: 'bg-info/10 text-info border-info/25' },
          { key: 'actions', label: '动作编舞', color: 'bg-success/10 text-success border-success/25' },
        ]
        const verStatus = activeVer?.status || ext.last_verification?.status || 'unverified'
        const verVideoUrl = activeVer?.video_url || ext.last_verification?.video_url || ''
        const verQaSheetUrl = activeVer?.qa_sheet_url || ext.last_verification?.qa_sheet_url || ''
        const verScores = (activeVer?.qa?.scores || ext.last_verification?.scores || {}) as Record<string, string>
        const verSummary = activeVer?.qa?.summary_zh || ext.last_verification?.summary_zh || ''
        const isVerRunning = verStatus === 'running'
        return (
          <div className="fixed inset-0 z-50 bg-black/55 backdrop-blur-sm flex items-center justify-center p-4">
            <div role="dialog" aria-label="分镜脚本" className="w-full max-w-5xl max-h-[90vh] rounded-2xl bg-card border border-border overflow-hidden shadow-2xl flex flex-col">
              <div className="px-5 py-3.5 border-b border-border flex items-center justify-between gap-3 flex-wrap">
                <div className="min-w-0">
                  <div className="text-sm font-semibold text-foreground flex items-center gap-2">
                    <Layers className="w-4 h-4 text-info shrink-0" />
                    <span className="truncate">爆款四维参考素材已入库：{cand.title}</span>
                  </div>
                  <div className="text-[11px] text-muted-foreground mt-0.5">
                    {ext.overall_vibe_zh || '已自动沉淀至「预设与人模 → 造型素材」及「表情动作库」，可直接发起参考验证'}
                  </div>
                </div>
                <div className="flex items-center gap-1.5 flex-wrap shrink-0">
                  <button
                    type="button"
                    disabled={extractingId === cand.id}
                    onClick={() => handleExtractAssets(cand, true)}
                    className="cursor-pointer inline-flex items-center gap-1 px-2.5 py-1.5 rounded-lg border border-border hover:bg-muted text-xs"
                  >
                    {extractingId === cand.id ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : <RefreshCw className="w-3.5 h-3.5" />}
                    重新提炼
                  </button>
                  <button
                    type="button"
                    disabled={isVerRunning || Boolean(verifyingModel)}
                    onClick={() => handleStartVerifySet(cand, 'muse-video-2.0')}
                    className="cursor-pointer inline-flex items-center gap-1 px-3 py-1.5 rounded-lg bg-primary hover:bg-primary/85 text-primary-foreground text-xs font-medium disabled:opacity-50"
                  >
                    {verifyingModel === 'muse-video-2.0' || isVerRunning ? (
                      <Loader2 className="w-3.5 h-3.5 animate-spin" />
                    ) : (
                      <ShieldCheck className="w-3.5 h-3.5" />
                    )}
                    Muse 2.0 参考验证
                  </button>
                  <button
                    type="button"
                    disabled={isVerRunning || Boolean(verifyingModel)}
                    onClick={() => handleStartVerifySet(cand, 'gemini-omni-1.2-flash')}
                    className="cursor-pointer inline-flex items-center gap-1 px-3 py-1.5 rounded-lg bg-info/15 hover:bg-info/25 text-info border border-info/30 text-xs font-medium disabled:opacity-50"
                  >
                    {verifyingModel === 'gemini-omni-1.2-flash' ? (
                      <Loader2 className="w-3.5 h-3.5 animate-spin" />
                    ) : (
                      <Play className="w-3.5 h-3.5" />
                    )}
                    Google Flow 验证
                  </button>
                  <button
                    type="button"
                    onClick={() => setAssetModal(null)}
                    className="cursor-pointer p-1.5 rounded-lg hover:bg-muted text-muted-foreground"
                  >
                    <X className="w-4 h-4" />
                  </button>
                </div>
              </div>

              <div className="flex-1 overflow-y-auto p-5 space-y-5 text-xs">
                {/* 4-Dimension Cards */}
                <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
                  {dims.map(({ key, label, color }) => {
                    const item = ext.items?.[key]
                    if (!item) return null
                    return (
                      <div key={key} className="rounded-xl border border-border bg-background p-3.5 flex gap-3">
                        {item.ref_image_url && (
                          <img
                            src={item.ref_image_url}
                            alt={item.name}
                            onClick={() => onPreviewImage(item.ref_image_url!, `${label} · ${item.name}`)}
                            className="cursor-pointer w-20 h-28 rounded-lg object-cover bg-black border border-border shrink-0"
                          />
                        )}
                        <div className="min-w-0 flex-1 space-y-1.5">
                          <div className="flex items-center gap-1.5 flex-wrap">
                            <span className={`px-2 py-0.5 rounded text-[11px] border font-medium ${color}`}>{label}</span>
                            {item.tag && <span className="px-1.5 py-0.5 rounded bg-muted text-muted-foreground text-[11px]">{item.tag}</span>}
                            <span className="font-semibold text-foreground truncate">{item.name}</span>
                          </div>
                          {item.summary_zh && <div className="text-foreground leading-relaxed">{item.summary_zh}</div>}
                          {item.beat_arc_zh && <div className="text-info text-[11px]">节奏曲线：{item.beat_arc_zh}</div>}
                          <div className="text-[11px] text-muted-foreground font-mono line-clamp-3">{item.prompt}</div>
                        </div>
                      </div>
                    )
                  })}
                </div>

                {/* Extracted Driving Clip */}
                {ext.motion_clip && (
                  <div className="rounded-xl border border-border bg-background p-3.5 flex items-center justify-between gap-4 flex-wrap">
                    <div className="flex items-center gap-3 min-w-0">
                      {ext.motion_clip.thumb_url && (
                        <img src={ext.motion_clip.thumb_url} alt={ext.motion_clip.name} className="w-14 h-20 rounded-lg object-cover bg-black border border-border shrink-0" />
                      )}
                      <div className="min-w-0 space-y-1">
                        <div className="font-semibold text-foreground">
                          已同步截取真人表情动作驱动片段：{ext.motion_clip.name}（{ext.motion_clip.duration_sec}s）
                        </div>
                        <div className="text-muted-foreground">{ext.motion_clip.beat_arc_zh}</div>
                      </div>
                    </div>
                    {ext.motion_clip.video_url && (
                      <video src={ext.motion_clip.video_url} controls muted playsInline className="w-28 h-36 rounded-lg bg-black object-contain shrink-0" />
                    )}
                  </div>
                )}

                {/* Reference Verification Live Panel */}
                {(activeVer || (ext.last_verification && ext.last_verification.status !== 'unverified')) && (
                  <div className="rounded-xl border border-border bg-background p-4 space-y-3">
                    <div className="flex items-center justify-between gap-2 flex-wrap">
                      <div className="font-semibold text-foreground flex items-center gap-2">
                        {isVerRunning ? (
                          <Loader2 className="w-4 h-4 animate-spin text-info" />
                        ) : verStatus === 'passed' ? (
                          <CheckCircle2 className="w-4 h-4 text-success" />
                        ) : (
                          <XCircle className="w-4 h-4 text-danger" />
                        )}
                        参考验证结果（{activeVer?.video_model || ext.last_verification?.video_model || '-'}）
                      </div>
                      <span
                        className={`px-2.5 py-0.5 rounded-full text-[11px] font-medium border ${
                          isVerRunning
                            ? 'bg-info/10 text-info border-info/25'
                            : verStatus === 'passed'
                              ? 'bg-success/10 text-success border-success/25'
                              : 'bg-danger/10 text-danger border-danger/25'
                        }`}
                      >
                        {isVerRunning ? (activeVer?.stage || '验证生成中...') : verStatus === 'passed' ? '验收通过' : verStatus === 'dry_run_ok' ? '仅预检' : '验证未通过'}
                      </span>
                    </div>

                    {verSummary && <div className="text-foreground leading-relaxed">{verSummary}</div>}

                    {Object.keys(verScores).length > 0 && (
                      <div className="grid grid-cols-1 md:grid-cols-2 gap-1.5 text-[11px]">
                        {Object.entries(verScores).map(([gate, val]) => (
                          <div key={gate} className="px-2.5 py-1.5 rounded-lg bg-muted border border-border">
                            <span className="font-mono font-semibold mr-1.5">{gate}:</span>
                            <span className={String(val).toUpperCase().startsWith('PASS') ? 'text-success' : 'text-danger'}>{val}</span>
                          </div>
                        ))}
                      </div>
                    )}

                    <div className="flex items-start gap-4 flex-wrap">
                      {verVideoUrl && (
                        <video src={verVideoUrl} controls playsInline className="w-44 rounded-xl bg-black border border-border" />
                      )}
                      {verQaSheetUrl && (
                        <img
                          src={verQaSheetUrl}
                          alt="参考验证 2fps 验收拼图"
                          onClick={() => onPreviewImage(verQaSheetUrl, '参考验证 2fps 验收拼图')}
                          className="cursor-pointer flex-1 min-w-[260px] max-h-60 object-contain rounded-xl bg-black border border-border"
                        />
                      )}
                    </div>

                    {activeVer?.logs && activeVer.logs.length > 0 && (
                      <div className="rounded-lg bg-muted p-2.5 font-mono text-[11px] text-muted-foreground max-h-32 overflow-y-auto space-y-0.5">
                        {activeVer.logs.slice(-8).map((line, i) => (
                          <div key={i}>{line}</div>
                        ))}
                      </div>
                    )}
                  </div>
                )}
              </div>
            </div>
          </div>
        )
      })()}

      {/* 7-Dimension Viral Breakdown Modal (powered by universal skill viral-video-deconstructor) */}
      {reportModal && (() => {
        const { cand, bd } = reportModal
        const an = bd.analysis
        const sc = bd.forensics?.scenes || {}
        const au = bd.forensics?.audio || {}
        const st = bd.forensics?.stream || {}
        return (
          <div className="fixed inset-0 z-50 bg-black/55 backdrop-blur-sm flex items-center justify-center p-4">
            <div role="dialog" aria-label="分镜脚本" className="w-full max-w-5xl max-h-[90vh] rounded-2xl bg-card border border-border overflow-hidden shadow-2xl flex flex-col">
              {/* Header */}
              <div className="px-5 py-3.5 border-b border-border flex items-center justify-between gap-3 flex-wrap">
                <div className="min-w-0">
                  <div className="text-sm font-semibold text-foreground flex items-center gap-2">
                    <Camera className="w-4 h-4 text-info shrink-0" />
                    <span className="truncate">分镜脚本 · {cand.title}</span>
                  </div>
                  <div className="text-[11px] text-muted-foreground font-mono mt-0.5">
                    {st.duration || cand.duration}s · {st.resolution || cand.resolution} · {sc.shot_count || 1} 镜 (ASL {sc.avg_shot_length_sec || '-'}s · {sc.pacing_style || '-'})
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
                      prepare(cand.id)
                    }}
                    className="cursor-pointer inline-flex items-center gap-1 px-3 py-1.5 rounded-lg bg-primary text-primary-foreground text-xs font-medium"
                  >
                    <Sparkles className="w-3.5 h-3.5" />
                    自动二创
                  </button>
                  <button
                    type="button"
                    autoFocus aria-label="关闭分镜脚本" onClick={() => setReportModal(null)}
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
                      <span className="font-semibold">二创建议 · </span>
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
