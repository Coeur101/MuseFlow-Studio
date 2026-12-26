import { VideoSettings, OMNI } from './VideoSettings'
import React, { useEffect, useMemo, useRef, useState } from 'react'
import {
  AlertTriangle,
  Bot,
  Check,
  CheckCircle2,
  Film,
  Grid2x2,
  Image as ImageIcon,
  Loader2,
  Lock,
  MessageSquare,
  PersonStanding,
  Play,
  RefreshCw,
  Send,
  ShieldCheck,
  Shirt,
  SlidersHorizontal,
  Smile,
  Sparkles,
  Square,
  Trash2,
  Upload,
  Workflow,
  X,
  XCircle,
} from 'lucide-react'
import { api } from '../api'
import type {
  Candidate,
  CharacterModel,
  CliInfo,
  DirectorMessage,
  ExpressionMotionItem,
  GachaBatch,
  GachaCard,
  PoseGalleryItem,
  StylePresetsBundle,
  WorkflowPreset,
} from '../types'
import { ExpressionMotionPicker } from './ExpressionMotionPicker'
import { PoseGalleryPicker } from './PoseGalleryPicker'

interface Props {
  initialCandidateId: string
  onBrowse: () => void
  candidates: Candidate[]
  characters: CharacterModel[]
  clis: CliInfo[]
  activeAgent: string
  onChangeAgent: (agentId: string) => Promise<void>
  stylePresets: StylePresetsBundle
  batches: GachaBatch[]
  onBatchesChange: (batches: GachaBatch[]) => void
  onWorkflowCreated: (wf: WorkflowPreset) => void
  onOpenWorkflowById: (workflowId: string) => void
  onRefreshWorkflows: () => Promise<void>
  onRefreshCharacters: () => Promise<void>
  onRefreshCandidates: () => Promise<void>
  onRefreshOutputs: () => Promise<void>
  onOpenCardInCanvas: (card: GachaCard, batch: GachaBatch) => void
  onOpenFinishedLibrary: () => void
  onPreviewImage: (url: string, title: string) => void
  onToast: (msg: string, isErr?: boolean) => void
}

const CARD_STAGES = [
  { key: 'downloading', label: '素材解析' },
  { key: 'writing_prompt', label: '本地写词' },
  { key: 'generating_video', label: '视频生成' },
  { key: 'qa_reviewing', label: '模型验收' },
] as const

const QUICK_CHATS = [
  '参考所选视频的节奏，改写开场和收尾',
  '保留人物，换成自然光的街头穿搭',
  '用近景和眼神变化做一条手势舞',
]

function stageOrder(status: GachaCard['status']): number {
  switch (status) {
    case 'queued':
      return -1
    case 'downloading':
      return 0
    case 'writing_prompt':
      return 1
    case 'generating_video':
      return 2
    case 'qa_reviewing':
      return 3
    case 'passed':
    case 'qa_failed':
    case 'dry_run_ok':
      return 4
    default:
      return -1
  }
}

export function AutoStudioView({
  initialCandidateId,
  onBrowse,
  candidates,
  characters,
  clis,
  activeAgent,
  onChangeAgent,
  stylePresets,
  batches,
  onBatchesChange,
  onWorkflowCreated,
  onOpenWorkflowById,
  onRefreshWorkflows,
  onRefreshCharacters,
  onRefreshCandidates,
  onRefreshOutputs,
  onOpenCardInCanvas,
  onOpenFinishedLibrary,
  onPreviewImage,
  onToast,
}: Props) {
  const readyCandidates = useMemo(
    () => candidates.filter((c) => c.status === 'ready'),
    [candidates],
  )

  const [leftTab, setLeftTab] = useState<'chat' | 'motions' | 'gallery' | 'form'>(initialCandidateId ? 'form' : 'chat')

  // Shared context across chat / motions / gallery / quick form
  const [characterId, setCharacterId] = useState<string>(() => characters[0]?.id || 'default_base_face')
  const [candidateId, setCandidateId] = useState(initialCandidateId)
  const [pinnedCostumes, setPinnedCostumes] = useState<PoseGalleryItem[]>([])
  const [pinnedPoses, setPinnedPoses] = useState<PoseGalleryItem[]>([])
  const [pinnedMotions, setPinnedMotions] = useState<ExpressionMotionItem[]>([])

  // Chat Director state (默认先建工作流供确认，不直接扣额度开跑)
  const [messages, setMessages] = useState<DirectorMessage[]>([])
  const [chatInput, setChatInput] = useState('')
  const [autoLaunch, setAutoLaunch] = useState(false)
  const [useCli, setUseCli] = useState(true)
  const [sendingChat, setSendingChat] = useState(false)
  const [previewCandOpen, setPreviewCandOpen] = useState(false)
  const chatBottomRef = useRef<HTMLDivElement | null>(null)

  // Quick Form state
  const [mode, setMode] = useState<'exact_replica' | 'similar_type'>('similar_type')
  const [faceOnly, setFaceOnly] = useState<boolean>(true)
  const [douyinUrl, setDouyinUrl] = useState<string>('')
  const [idea, setIdea] = useState<string>('')
  const [count, setCount] = useState<number>(2)
  const [videoModel, setVideoModel] = useState<string>('muse-video-2.0')
  const [resolution, setResolution] = useState<string>('720p')
  const [durationChoice, setDurationChoice] = useState<number>(0)
  const [naturalVivacity, setNaturalVivacity] = useState<boolean>(true)
  const [vivacityLevel, setVivacityLevel] = useState<'subtle' | 'natural' | 'lively'>('natural')
  const [pinOutfitId, setPinOutfitId] = useState<string>('')
  const [pinBgId, setPinBgId] = useState<string>('')
  const [pinMakeupId, setPinMakeupId] = useState<string>('')
  const [pinExprId, setPinExprId] = useState<string>('')
  const [pinActionId, setPinActionId] = useState<string>('')

  const [submitting, setSubmitting] = useState(false)
  const [uploadingFace, setUploadingFace] = useState(false)
  const [uploadingVideo, setUploadingVideo] = useState(false)
  const [selectingKey, setSelectingKey] = useState<string>('')
  const [redrawingKey, setRedrawingKey] = useState<string>('')
  const [activeBatchId, setActiveBatchId] = useState(initialCandidateId ? 'preview' : '')

  const faceUploadRef = useRef<HTMLInputElement | null>(null)
  const localVideoRef = useRef<HTMLInputElement | null>(null)

  // Load director chat history & gallery stats on mount
  useEffect(() => {
    api.getDirectorHistory().then((r) => setMessages(r.messages || [])).catch(() => {})
  }, [])

  useEffect(() => {
    if (leftTab === 'chat') {
      const history = chatBottomRef.current?.parentElement
      if (history) history.scrollTop = history.scrollHeight
    }
  }, [messages.length, leftTab])

  const charInitializedRef = useRef(false)
  useEffect(() => {
    if (!characters.length) return
    if (!charInitializedRef.current) {
      charInitializedRef.current = true
      setCharacterId(characters[0].id)
      return
    }
    if (characterId && !characters.some((c) => c.id === characterId)) {
      setCharacterId(characters[0].id)
    }
  }, [characters, characterId])

  useEffect(() => {
    if (candidateId && !readyCandidates.some((c) => c.id === candidateId)) {
      setCandidateId('')
    }
  }, [readyCandidates, candidateId])

  useEffect(() => {
    if (!activeBatchId && batches.length > 0) {
      setActiveBatchId(batches[0].id)
    }
  }, [batches, activeBatchId])

  const activeBatch = useMemo(
    () => activeBatchId === 'preview' ? null : batches.find((b) => b.id === activeBatchId) || batches[0] || null,
    [batches, activeBatchId],
  )

  const hasRunningBatch = useMemo(
    () => batches.some((b) => b.status === 'running'),
    [batches],
  )

  useEffect(() => {
    if (!hasRunningBatch) return
    const timer = window.setInterval(async () => {
      try {
        const res = await api.listGachaBatches()
        onBatchesChange(res.batches || [])
      } catch {
        // silent
      }
    }, 2000)
    return () => window.clearInterval(timer)
  }, [hasRunningBatch, onBatchesChange])

  const selectedChar = characters.find((c) => c.id === characterId)
  const selectedCand = candidates.find((c) => c.id === candidateId)
  const analysis = selectedCand?.breakdown?.analysis
  const references = selectedCand?.extracted_assets?.items

  const toggleCostume = (item: PoseGalleryItem) => {
    setPinnedCostumes((prev) =>
      prev.some((x) => x.id === item.id) ? prev.filter((x) => x.id !== item.id) : [...prev.slice(-2), item],
    )
  }

  const togglePose = (item: PoseGalleryItem) => {
    setPinnedPoses((prev) =>
      prev.some((x) => x.id === item.id) ? prev.filter((x) => x.id !== item.id) : [...prev.slice(-2), item],
    )
  }

  const handleQuickUploadFace = async (file: File) => {
    setUploadingFace(true)
    try {
      const dataUrl: string = await new Promise((resolve, reject) => {
        const r = new FileReader()
        r.onload = () => resolve(String(r.result || ''))
        r.onerror = () => reject(new Error('读取人模图片失败'))
        r.readAsDataURL(file)
      })
      const dims = await new Promise<{ w: number; h: number }>((resolve) => {
        const img = new window.Image()
        img.onload = () => resolve({ w: img.naturalWidth, h: img.naturalHeight })
        img.onerror = () => resolve({ w: 0, h: 0 })
        img.src = dataUrl
      })
      const isWideGrid = dims.w > 0 && dims.h > 0 && dims.w / dims.h >= 1.55
      const res = await api.uploadCharacter({
        name: file.name.replace(/\.[^.]+$/, ''),
        layout_type: isWideGrid ? 'expression_grid_4x2' : 'single_portrait',
        identity_desc: '',
        data_url: dataUrl,
        ...(isWideGrid ? { cols: 4, rows: 2, primary_tile_index: 0 } : {}),
      })
      await onRefreshCharacters()
      setCharacterId(res.character.id)
      onToast(
        isWideGrid
          ? `已自动识别为 4×2 表情八宫格并无损切格建模：${res.character.name}`
          : `已上传并选中新人模：${res.character.name}`,
      )
    } catch (err: any) {
      onToast(err.message || '上传人模失败', true)
    } finally {
      setUploadingFace(false)
    }
  }

  const handleQuickUploadVideo = async (file: File) => {
    setUploadingVideo(true)
    try {
      const dataUrl: string = await new Promise((resolve, reject) => {
        const r = new FileReader()
        r.onload = () => resolve(String(r.result || ''))
        r.onerror = () => reject(new Error('读取本地视频失败'))
        r.readAsDataURL(file)
      })
      const res = await api.uploadLocalVideo(file.name, dataUrl)
      await onRefreshCandidates()
      setCandidateId(res.candidate.id)
      setDouyinUrl('')
      onToast(`已导入本地参考视频：${res.candidate.title}`)
    } catch (err: any) {
      onToast(err.message || '导入本地视频失败', true)
    } finally {
      setUploadingVideo(false)
    }
  }

  const handleSendChat = async (customText?: string, overrideMotionIds?: string[]) => {
    const text = (customText ?? chatInput).trim()
    if (!text || !selectedChar || sendingChat) return
    setSendingChat(true)
    if (!customText) setChatInput('')
    try {
      const res = await api.sendDirectorChat({
        message: text,
        character_id: selectedChar.id,
        candidate_id: candidateId,
        costume_ref_ids: pinnedCostumes.map((x) => x.id),
        pose_ref_ids: pinnedPoses.map((x) => x.id),
        motion_ids: overrideMotionIds ?? pinnedMotions.map((x) => x.id),
        cli_provider: activeAgent || 'agy',
        video_model: videoModel,
        video_resolution: resolution,
        auto_launch: autoLaunch,
        use_cli: useCli,
      })
      setMessages((prev) => [...prev, res.user_message, res.assistant_message])
      if (res.workflow) {
        onWorkflowCreated(res.workflow)
      }
      if (res.batch) {
        onBatchesChange([res.batch, ...batches.filter((b) => b.id !== res.batch!.id)])
        setActiveBatchId(res.batch.id)
        onToast(
          `已启动 ${res.batch.count} 条视频`,
        )
      } else if (res.workflow && !res.launch_error) {
        onToast(`已保存「${res.workflow.name}」`)
      } else if (res.launch_error) {
        onToast(res.launch_error, true)
      }
    } catch (err: any) {
      onToast(err.message || '创建失败', true)
    } finally {
      setSendingChat(false)
    }
  }

  const handleLaunchFromPlan = async (msg: DirectorMessage) => {
    if ((!msg.plan && !msg.workflow_id) || submitting) return
    const p = msg.plan
    setSubmitting(true)
    try {
      const useCostumes = pinnedCostumes.length ? pinnedCostumes : p?.costume_refs || []
      const usePoses = pinnedPoses.length ? pinnedPoses : p?.pose_refs || []
      const useMotionIds = pinnedMotions.length ? pinnedMotions.map((m) => m.id) : p?.motion_ids || []
      let batch: GachaBatch
      if (msg.workflow_id) {
        const res = await api.runWorkflowGacha(msg.workflow_id, {
          count: p?.count || 2,
          costume_refs: useCostumes,
          pose_refs: usePoses,
          motion_ids: useMotionIds.length ? useMotionIds : undefined,
          cli_provider: activeAgent || 'agy',
          video_model: videoModel,
          video_resolution: resolution,
        })
        batch = res.batch
      } else if (p) {
        const res = await api.startGachaBatch({
          mode: p.mode,
          face_only: useCostumes.length > 0 ? false : p.face_only,
          character_id: selectedChar?.id || p.character_id,
          candidate_id: p.candidate_id || candidateId,
          douyin_url: p.douyin_url,
          idea: p.idea,
          count: p.count,
          duration: p.duration,
          aspect_ratio: '9:16',
          natural_vivacity: p.natural_vivacity,
          vivacity_level: p.vivacity_level,
          costume_refs: useCostumes,
          pose_refs: usePoses,
          motion_ids: useMotionIds,
          cli_provider: activeAgent || 'agy',
          video_model: videoModel,
          video_resolution: resolution,
        })
        batch = res.batch
        onRefreshWorkflows().catch(() => {})
      } else {
        return
      }
      onBatchesChange([batch, ...batches.filter((b) => b.id !== batch.id)])
      setActiveBatchId(batch.id)
      onToast(`已启动 ${batch.count} 条视频`)
    } catch (err: any) {
      onToast(err.message || '启动失败', true)
    } finally {
      setSubmitting(false)
    }
  }

  const handleStartGachaForm = async () => {
    if (!selectedChar) {
      onToast('请先选择或上传一个基础人模', true)
      return
    }
    if (mode === 'exact_replica' && !candidateId && !douyinUrl.trim()) {
      onToast('爆款复刻模式请先选一条爆款视频、粘贴抖音链接或上传本地 MP4', true)
      return
    }

    const overrides: Record<string, any> = {}
    const outfitObj = stylePresets.outfits.find((x) => x.id === pinOutfitId)
    const bgObj = stylePresets.backgrounds.find((x) => x.id === pinBgId)
    const makeupObj = stylePresets.makeups.find((x) => x.id === pinMakeupId)
    const exprObj = stylePresets.expressions.find((x) => x.id === pinExprId)
    const actObj = stylePresets.actions.find((x) => x.id === pinActionId)
    if (outfitObj) {
      overrides.outfit = outfitObj.prompt
      overrides.outfit_label = outfitObj.tag || outfitObj.name
    }
    if (bgObj) {
      overrides.background = bgObj.prompt
      overrides.background_label = bgObj.tag || bgObj.name
    }
    if (makeupObj) overrides.makeup = makeupObj.prompt
    if (mode === 'similar_type' && exprObj) {
      overrides.expression = exprObj.prompt
      overrides.expression_label = exprObj.tag || exprObj.name
    }
    if (mode === 'similar_type' && actObj) {
      overrides.action = actObj.prompt
      overrides.action_label = actObj.tag || actObj.name
    }

    for (const [key, item] of Object.entries({
      outfit: outfitObj, background: bgObj, makeup: makeupObj, expression: exprObj, action: actObj,
    })) {
      if (!item || !overrides[key]) continue
      const multi = key === 'expression' || key === 'action'
      overrides[key + '_label'] = item.name
      overrides[key + (multi ? '_preset_ids' : '_preset_id')] = multi ? [item.id] : item.id
      overrides[key + '_source'] = item.source_type === 'douyin_viral' ? 'viral_extract' : 'preset'
    }
    setSubmitting(true)
    try {
      const rawDur =
        durationChoice > 0
          ? durationChoice
          : selectedCand?.duration
            ? Math.round(selectedCand.duration)
            : 10
      const targetDur = videoModel === OMNI ? Math.max(3, Math.min(15, rawDur)) : Math.max(4, Math.min(30, rawDur))
      const res = await api.startGachaBatch({
        mode,
        face_only: mode === 'exact_replica' ? (pinnedCostumes.length > 0 ? false : faceOnly) : false,
        character_id: selectedChar.id,
        candidate_id: douyinUrl.trim() ? '' : candidateId,
        douyin_url: douyinUrl.trim(),
        idea: idea.trim(),
        count,
        duration: targetDur,
        aspect_ratio: '9:16',
        natural_vivacity: naturalVivacity,
        vivacity_level: vivacityLevel,
        overrides,
        costume_refs: outfitObj ? [] : pinnedCostumes,
        pose_refs: mode === 'similar_type' ? pinnedPoses : [],
        motion_ids: pinnedMotions.map((m) => m.id),
        cli_provider: activeAgent || 'agy',
        video_model: videoModel,
        video_resolution: resolution,
      })
      onBatchesChange([res.batch, ...batches.filter((b) => b.id !== res.batch.id)])
      setActiveBatchId(res.batch.id)
      onRefreshWorkflows().catch(() => {})
      onToast(`已启动 ${count} 条视频`)
    } catch (err: any) {
      onToast(err.message || '启动失败', true)
    } finally {
      setSubmitting(false)
    }
  }

  const handleSelectCard = async (batch: GachaBatch, card: GachaCard) => {
    const key = `${batch.id}:${card.id}`
    setSelectingKey(key)
    try {
      const res = await api.selectGachaCard(batch.id, card.id)
      onBatchesChange(batches.map((b) => (b.id === batch.id ? res.batch : b)))
      await onRefreshOutputs()
      onToast(`已选定满意成片并写入 iPhone 18 Pro 元数据入库：${res.asset.filename}`)
    } catch (err: any) {
      onToast(err.message || '选定入库失败', true)
    } finally {
      setSelectingKey('')
    }
  }

  const handleRedrawCard = async (batch: GachaBatch, card: GachaCard) => {
    const key = `${batch.id}:${card.id}`
    setRedrawingKey(key)
    try {
      const res = await api.redrawGachaCard(batch.id, card.id)
      onBatchesChange(batches.map((b) => (b.id === batch.id ? res.batch : b)))
      onToast(`已重新启动 ${card.title}`)
    } catch (err: any) {
      onToast(err.message || '重抽失败', true)
    } finally {
      setRedrawingKey('')
    }
  }

  const handleCancelBatch = async (batchId: string) => {
    await api.cancelGachaBatch(batchId)
    const res = await api.listGachaBatches()
    onBatchesChange(res.batches || [])
    onToast('已停止生成任务')
  }

  return (
    <div className="create-view h-full flex flex-col lg:flex-row overflow-hidden bg-background text-foreground">
      {/* Left Column: AI Chat Director / Pose & Costume Gallery / Quick Form */}
      <aside className="w-full lg:w-[440px] xl:w-[480px] shrink-0 border-b lg:border-b-0 lg:border-r border-border bg-card flex flex-col overflow-hidden">
        {/* Top Mode Switcher */}
        <div className="px-4 py-3 border-b border-border space-y-2.5">
          <div className="grid grid-cols-4 gap-1 bg-background p-1 rounded-xl border border-border text-[11px]">
            {(
              [
                ['chat', '对话', MessageSquare],
                ['motions', '表情动作', Smile],
                ['gallery', '服装姿势', Shirt],
                ['form', '极速表单', SlidersHorizontal],
              ] as const
            ).map(([k, lbl, Icon]) => (
              <button
                key={k}
                type="button"
                aria-pressed={leftTab === k}
                onClick={() => setLeftTab(k)}
                className={`cursor-pointer py-1.5 px-1.5 rounded-lg font-medium inline-flex items-center justify-center gap-1 transition-colors ${
                  leftTab === k ? 'bg-foreground text-background' : 'text-muted-foreground hover:text-foreground'
                }`}
              >
                <Icon className="size-3.5 shrink-0" />
                <span className="truncate">{lbl}</span>
                {k === 'motions' && pinnedMotions.length > 0 && (
                  <span className="px-1 rounded-full bg-info text-white text-[10px] font-mono">
                    {pinnedMotions.length}
                  </span>
                )}
                {k === 'gallery' && (pinnedCostumes.length + pinnedPoses.length) > 0 && (
                  <span className="px-1 rounded-full bg-info text-white text-[10px] font-mono">
                    {pinnedCostumes.length + pinnedPoses.length}
                  </span>
                )}
              </button>
            ))}
          </div>

          {/* Persistent Compact Character + Viral Source Strip */}
          <div className="flex items-center gap-2 text-xs">
            <div className="flex items-center gap-1.5 flex-1 min-w-0">
              {selectedChar?.preview_url && (
                <img
                  src={selectedChar.preview_url}
                  alt={selectedChar.name}
                  className="w-7 h-7 rounded-lg object-cover border border-border shrink-0"
                />
              )}
              <select
                value={selectedChar?.id || ''}
                onChange={(e) => setCharacterId(e.target.value)}
                title="当前基础人模"
                className="flex-1 min-w-0 rounded-lg bg-background border border-border px-2 py-1 text-xs truncate"
              >
                {!selectedChar && <option value="">请选择人物</option>}
                {characters.map((c) => (
                  <option key={c.id} value={c.id}>
                    人模：{c.name} {c.expression_tiles?.length ? `(${c.expression_tiles.length}格)` : ''}
                  </option>
                ))}
              </select>
            </div>
            <button
              type="button"
              disabled={uploadingFace}
              onClick={() => faceUploadRef.current?.click()}
              title="上传新人模或 4x2 表情八宫格"
              className="cursor-pointer shrink-0 inline-flex items-center gap-1 px-2 py-1 rounded-lg border border-border hover:bg-muted text-[11px]"
            >
              {uploadingFace ? <Loader2 className="size-3 animate-spin" /> : <Upload className="size-3" />}
              传人模
            </button>
            <input
              ref={faceUploadRef}
              type="file"
              accept="image/*"
              className="hidden"
              onChange={(e) => {
                const f = e.target.files?.[0]
                if (f) handleQuickUploadFace(f)
                e.target.value = ''
              }}
            />
          </div>

          {/* Persistent Material / Viral Reference Video Selector (Always visible in AI Chat & all tabs) */}
          <div className="flex items-center gap-1.5 text-xs">
            <div className="flex items-center gap-1.5 flex-1 min-w-0">
              <Film className="size-3.5 text-muted-foreground shrink-0" />
              <select
                value={candidateId}
                onChange={(e) => {
                  setCandidateId(e.target.value)
                  setActiveBatchId("preview")
                  if (e.target.value) setDouyinUrl('')
                }}
                title="参考视频"
                className="flex-1 min-w-0 rounded-lg bg-background border border-border px-2 py-1 text-xs truncate"
              >
                <option value="">
                  {readyCandidates.length > 0
                    ? `选择参考视频（${readyCandidates.length}）`
                    : '可上传参考视频'}
                </option>
                {readyCandidates.map((c) => (
                  <option key={c.id} value={c.id}>
                    [{c.duration}s]{c.breakdown?.analysis ? '[已拆解] ' : ' '}
                    {c.title.slice(0, 30)}
                  </option>
                ))}
              </select>
            </div>
            {selectedCand?.video_url && (
              <button
                type="button"
                onClick={() => setPreviewCandOpen(true)}
                title={`预览当前已选素材：${selectedCand.title}`}
                className="cursor-pointer shrink-0 inline-flex items-center gap-1 px-2 py-1 rounded-lg border border-info/40 bg-info/10 text-info hover:bg-info/15 text-[11px] font-medium"
              >
                <Play className="size-3 fill-current" />
                预览
              </button>
            )}
            <button
              type="button"
              disabled={uploadingVideo}
              onClick={() => localVideoRef.current?.click()}
              title="上传本地 MP4 到素材库并立即选中"
              className="cursor-pointer shrink-0 inline-flex items-center gap-1 px-2 py-1 rounded-lg border border-border hover:bg-muted text-[11px]"
            >
              {uploadingVideo ? <Loader2 className="size-3 animate-spin" /> : <Upload className="size-3" />}
              上传视频
            </button>
            <input
              ref={localVideoRef}
              type="file"
              accept="video/mp4,video/*"
              className="hidden"
              onChange={(e) => {
                const f = e.target.files?.[0]
                if (f) handleQuickUploadVideo(f)
                e.target.value = ''
              }}
            />
          </div>

          <VideoSettings
            model={videoModel}
            resolution={resolution}
            change={(m, r) => {
              setVideoModel(m)
              setResolution(r)
            }}
          />

          {/* Local Multi-Agent Engine Switcher (AGY / Claude Code / Codex / Gemini) */}
          {clis.length > 0 && (
            <div className="flex items-center gap-1.5 text-[11px]">
              <span className="text-muted-foreground shrink-0 flex items-center gap-1">
                <Bot className="size-3" />
                分析工具
              </span>
              <div className="flex items-center gap-1 overflow-x-auto flex-1">
                {clis.map((c) => {
                  const selected = activeAgent === c.id
                  const shortName =
                    c.id === 'agy'
                      ? 'AGY'
                      : c.id === 'claude'
                        ? 'Claude'
                        : c.id === 'codex'
                          ? 'Codex'
                          : 'Gemini'
                  return (
                    <button
                      key={c.id}
                      type="button"
                      disabled={!c.installed}
                      title={c.installed ? `${c.label} · ${c.version}\n${c.resolved}` : `${c.label}（本机未检测到）`}
                      onClick={() => onChangeAgent(c.id)}
                      className={`cursor-pointer shrink-0 inline-flex items-center gap-1 px-2 py-0.5 rounded-md border text-[11px] transition-colors ${
                        selected
                          ? 'bg-foreground text-background border-foreground font-medium'
                          : c.installed
                            ? 'bg-background border-border text-foreground hover:bg-muted'
                            : 'bg-background/50 border-border/50 text-muted-foreground/50 cursor-not-allowed'
                      }`}
                    >
                      <span
                        className={`w-1.5 h-1.5 rounded-full ${
                          c.installed ? (selected ? 'bg-emerald-400' : 'bg-emerald-500') : 'bg-muted-foreground/40'
                        }`}
                      />
                      <span>{shortName}</span>
                    </button>
                  )
                })}
              </div>
            </div>
          )}

          {/* Pinned Costume, Pose & Expression-Action Reference Chips */}
          {(pinnedCostumes.length > 0 || pinnedPoses.length > 0 || pinnedMotions.length > 0) && (
            <div className="flex items-center gap-1.5 flex-wrap pt-0.5">
              {pinnedMotions.map((m, i) => (
                <span
                  key={`${m.id}-${i}`}
                  className="inline-flex items-center gap-1 px-1.5 py-0.5 rounded-lg bg-info/10 border border-info/30 text-[11px] text-foreground"
                >
                  <Smile className="size-3 text-info shrink-0" />
                  <span className="truncate max-w-[100px]">
                    {i + 1}.{m.name}
                  </span>
                  <button
                    type="button"
                    onClick={() => setPinnedMotions((prev) => prev.filter((_, idx) => idx !== i))}
                    className="cursor-pointer text-muted-foreground hover:text-danger"
                  >
                    <X className="size-3" />
                  </button>
                </span>
              ))}
              {pinnedCostumes.map((c) => (
                <span
                  key={c.id}
                  className="inline-flex items-center gap-1 pl-1 pr-1.5 py-0.5 rounded-lg bg-background border border-border text-[11px]"
                >
                  <img src={c.thumb_url} alt={c.title} className="w-4 h-4 rounded object-cover" />
                  <span className="truncate max-w-[96px]">衣：{c.title}</span>
                  <button type="button" onClick={() => toggleCostume(c)} className="cursor-pointer text-muted-foreground hover:text-danger">
                    <X className="size-3" />
                  </button>
                </span>
              ))}
              {pinnedPoses.map((p) => (
                <span
                  key={p.id}
                  className="inline-flex items-center gap-1 pl-1 pr-1.5 py-0.5 rounded-lg bg-background border border-border text-[11px]"
                >
                  <img src={p.thumb_url} alt={p.title} className="w-4 h-4 rounded object-cover" />
                  <span className="truncate max-w-[96px]">姿：{p.title}</span>
                  <button type="button" onClick={() => togglePose(p)} className="cursor-pointer text-muted-foreground hover:text-danger">
                    <X className="size-3" />
                  </button>
                </span>
              ))}
            </div>
          )}
        </div>

        {/* TAB 1: Conversational AI Director */}
        {leftTab === 'chat' && (
          <>
            <div className="flex-1 overflow-y-auto p-4 space-y-4">
              {messages.length === 0 ? (
                <div className="space-y-4 py-2">
                  <div className="space-y-2">
                    <h2 className="text-sm font-semibold">创作构思</h2>
                    {QUICK_CHATS.map((q) => (
                      <button
                        key={q}
                        type="button"
                        onClick={() => setChatInput(q)}
                        className="cursor-pointer w-full text-left rounded-xl border border-border bg-background hover:bg-muted px-3 py-2 text-xs text-foreground transition-colors"
                      >
                        {q}
                      </button>
                    ))}
                  </div>
                </div>
              ) : (
                messages.map((m) => (
                  <div key={m.id} className={`flex flex-col gap-2 ${m.role === 'user' ? 'items-end' : 'items-start'}`}>
                    <div
                      className={`max-w-[92%] rounded-2xl px-3.5 py-2.5 text-xs leading-relaxed ${
                        m.role === 'user'
                          ? 'bg-foreground text-background'
                          : 'bg-background border border-border text-foreground space-y-2.5'
                      }`}
                    >
                      {m.role === 'assistant' && (
                        <div className="flex items-center gap-1.5 flex-wrap text-[10px]">
                          {m.ai_picked ? (
                            <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded-full bg-emerald-500/15 text-emerald-600 dark:text-emerald-400 border border-emerald-500/30 font-medium">
                              <Sparkles className="size-2.5" />
                              拆解建议{m.cli_used ? ` · ${m.cli_used}` : ''}
                            </span>
                          ) : (
                            <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded-full bg-muted text-muted-foreground border border-border">
                              本地快速推荐{m.cli_error ? '（CLI 回退）' : ''}
                            </span>
                          )}
                        </div>
                      )}
                      {m.role === 'assistant' && m.video_breakdown_zh && (
                        <div className="rounded-xl bg-info/8 border border-info/25 px-2.5 py-2 text-[11px] text-foreground/90 leading-relaxed">
                          <span className="font-semibold text-info">素材拆解与搭配理由：</span>
                          {m.video_breakdown_zh}
                        </div>
                      )}
                      <div className="whitespace-pre-wrap break-words">{m.text}</div>

                      {/* AI Created Workflow Blueprint Card (Step 1: Workflow Created -> Step 2: One-Click Run) */}
                      {m.role === 'assistant' && (m.workflow_id || m.plan) && (
                        <div className="pt-2 space-y-2 border-t border-border/70">
                          {m.workflow_id && (
                            <div className="rounded-xl border border-border bg-card/80 p-2.5 space-y-1.5">
                              <div className="flex items-center justify-between gap-2">
                                <span className="inline-flex items-center gap-1.5 text-[11px] font-semibold text-foreground min-w-0">
                                  <Workflow className="size-3.5 shrink-0 text-info" />
                                  <span className="truncate">{m.workflow_name || 'AI 自动工作流'}</span>
                                </span>
                                <span className="px-1.5 py-0.5 rounded bg-muted text-[10px] text-muted-foreground shrink-0">
                                  已保存工作流
                                </span>
                              </div>
                              {m.plan && (
                                <div className="flex items-center gap-1.5 flex-wrap text-[10px] text-muted-foreground">
                                  <span className="px-1.5 py-0.5 rounded bg-background border border-border/70 text-foreground">
                                    人模：{m.plan.character_name}
                                  </span>
                                  <span
                                    className={`px-1.5 py-0.5 rounded border truncate max-w-[230px] ${
                                      m.plan.candidate_title || m.plan.douyin_url
                                        ? 'bg-info/10 border-info/30 text-info font-medium'
                                        : 'bg-background border-border/70 text-muted-foreground'
                                    }`}
                                    title={m.plan.candidate_title || m.plan.douyin_url || '无参考视频（纯原创模式）'}
                                  >
                                    参考素材：{m.plan.candidate_title || (m.plan.douyin_url ? '抖音链接' : '未选（纯原创）')}
                                  </span>
                                </div>
                              )}
                              {m.workflow_node_labels && m.workflow_node_labels.length > 0 && (
                                <div className="flex items-center gap-1 flex-wrap text-[10px] text-muted-foreground">
                                  {m.workflow_node_labels.map((lbl, idx) => (
                                    <React.Fragment key={`${lbl}-${idx}`}>
                                      <span className="px-1.5 py-0.5 rounded bg-muted/80 border border-border/60 text-foreground/85">
                                        {lbl}
                                      </span>
                                      {idx < m.workflow_node_labels!.length - 1 && (
                                        <span className="opacity-50">→</span>
                                      )}
                                    </React.Fragment>
                                  ))}
                                </div>
                              )}
                            </div>
                          )}

                          <div className="flex items-center gap-1.5 flex-wrap">
                            {m.plan && (
                              <>
                                <span className="px-2 py-0.5 rounded bg-muted text-[11px] font-medium">
                                  {m.plan.mode === 'similar_type' ? '同类二创' : m.plan.face_only ? '复刻 · 仅换脸' : '复刻 · 换装'}
                                </span>
                                <span className="px-2 py-0.5 rounded bg-muted text-[11px] font-mono">
                                  {m.plan.count} 抽 · {m.plan.duration}s
                                </span>
                              </>
                            )}
                            <div className="ml-auto flex items-center gap-1.5">
                              {m.workflow_id && (
                                <button
                                  type="button"
                                  onClick={() => onOpenWorkflowById(m.workflow_id!)}
                                  className="cursor-pointer inline-flex items-center gap-1 px-2 py-1 rounded-lg border border-border bg-card hover:bg-muted text-[11px] text-foreground"
                                >
                                  <Workflow className="size-3" />
                                  画布查看/微调
                                </button>
                              )}
                              {m.batch_id ? (
                                <>
                                  <button
                                    type="button"
                                    onClick={() => setActiveBatchId(m.batch_id!)}
                                    className="cursor-pointer px-2 py-1 rounded-lg border border-info/40 bg-info/10 text-[11px] text-info hover:bg-info/15 font-medium"
                                  >
                                    查看结果
                                  </button>
                                  <button
                                    type="button"
                                    disabled={submitting}
                                    onClick={() => handleLaunchFromPlan(m)}
                                    className="cursor-pointer inline-flex items-center gap-1 px-2 py-1 rounded-lg bg-foreground text-background text-[11px] font-medium"
                                  >
                                    <Play className="size-3 fill-current" />
                                    再抽一轮
                                  </button>
                                </>
                              ) : (
                                <button
                                  type="button"
                                  disabled={submitting}
                                  onClick={() => handleLaunchFromPlan(m)}
                                  className="cursor-pointer inline-flex items-center gap-1 px-2.5 py-1 rounded-lg bg-foreground text-background text-[11px] font-medium"
                                >
                                  <Play className="size-3 fill-current" />
                                  生成 {m.plan?.count || 2} 条
                                </button>
                              )}
                            </div>
                          </div>
                        </div>
                      )}

                      {/* Recommended Costumes */}
                      {m.role === 'assistant' && m.recommended_costumes && m.recommended_costumes.length > 0 && (
                        <div className="space-y-1.5 pt-1">
                          <div className="flex items-center justify-between text-[11px] text-muted-foreground">
                            <span className="inline-flex items-center gap-1">
                              <Shirt className="size-3" />
                              推荐服装参考图（点击可选中）：
                            </span>
                            <button
                              type="button"
                              onClick={() => setLeftTab('gallery')}
                              className="cursor-pointer text-info hover:underline"
                            >
                              去图库挑更多
                            </button>
                          </div>
                          <div className="grid grid-cols-3 gap-1.5">
                            {m.recommended_costumes.slice(0, 3).map((c) => {
                              const picked = pinnedCostumes.some((x) => x.id === c.id)
                              return (
                                <button
                                  key={c.id}
                                  type="button"
                                  onClick={() => toggleCostume(c)}
                                  title={c.title}
                                  className={`cursor-pointer relative rounded-lg overflow-hidden border text-left ${
                                    picked ? 'border-foreground ring-1 ring-foreground/40' : 'border-border'
                                  }`}
                                >
                                  <img src={c.thumb_url} alt={c.title} className="w-full aspect-[3/4] object-cover bg-muted" />
                                  {picked && (
                                    <span className="absolute top-1 left-1 px-1 py-0.5 rounded bg-foreground text-background text-[9px] font-semibold">
                                      已选
                                    </span>
                                  )}
                                  <div className="px-1 py-0.5 bg-black/70 text-white text-[10px] truncate">
                                    {c.title}
                                  </div>
                                </button>
                              )
                            })}
                          </div>
                        </div>
                      )}

                      {/* Recommended Poses */}
                      {m.role === 'assistant' && m.recommended_poses && m.recommended_poses.length > 0 && (
                        <div className="space-y-1.5 pt-1">
                          <div className="text-[11px] text-muted-foreground inline-flex items-center gap-1">
                            <PersonStanding className="size-3" />
                            推荐姿势与机位参考（点击可选中）：
                          </div>
                          <div className="grid grid-cols-3 gap-1.5">
                            {m.recommended_poses.slice(0, 3).map((p) => {
                              const picked = pinnedPoses.some((x) => x.id === p.id)
                              return (
                                <button
                                  key={p.id}
                                  type="button"
                                  onClick={() => togglePose(p)}
                                  title={p.title}
                                  className={`cursor-pointer relative rounded-lg overflow-hidden border text-left ${
                                    picked ? 'border-foreground ring-1 ring-foreground/40' : 'border-border'
                                  }`}
                                >
                                  <img src={p.thumb_url} alt={p.title} className="w-full aspect-[3/4] object-cover bg-muted" />
                                  {picked && (
                                    <span className="absolute top-1 left-1 px-1 py-0.5 rounded bg-foreground text-background text-[9px] font-semibold">
                                      已选
                                    </span>
                                  )}
                                  <div className="px-1 py-0.5 bg-black/70 text-white text-[10px] truncate">
                                    {p.title}
                                  </div>
                                </button>
                              )
                            })}
                          </div>
                        </div>
                      )}
                    </div>
                  </div>
                ))
              )}
              <div ref={chatBottomRef} />
            </div>

            {/* Chat Composer */}
            <div className="p-3 border-t border-border bg-card space-y-2">
              <div className="flex items-center justify-between gap-2 text-[11px] text-muted-foreground flex-wrap">
                <div className="flex items-center gap-3 flex-wrap">
                  <label className="flex items-center gap-1.5 cursor-pointer select-none" title="默认开启：调用当前选中的本地 Agent CLI 读取素材视频拆解与 2fps 拼图，结合软参考规则智能挑选服装、姿势与自然动作">
                    <input
                      type="checkbox"
                      checked={useCli}
                      onChange={(e) => setUseCli(e.target.checked)}
                    />
                    <span>自动选材</span>
                  </label>
                  <label className="flex items-center gap-1.5 cursor-pointer select-none" title="默认关闭：AI 先建工作流并展示绑定素材与节点，由你确认后再点「一键跑通」">
                    <input
                      type="checkbox"
                      checked={autoLaunch}
                      onChange={(e) => setAutoLaunch(e.target.checked)}
                    />
                    <span>直接生成（耗额度）</span>
                  </label>
                </div>
                <div className="flex items-center gap-2">
                  <button
                    type="button"
                    onClick={() => setLeftTab('gallery')}
                    className="cursor-pointer text-info hover:underline"
                  >
                    挑服装/姿势
                  </button>
                  {messages.length > 0 && (
                    <button
                      type="button"
                      onClick={async () => {
                        await api.clearDirectorHistory()
                        setMessages([])
                      }}
                      title="清空对话记录"
                      className="cursor-pointer hover:text-danger"
                    >
                      <Trash2 className="size-3.5" />
                    </button>
                  )}
                </div>
              </div>
              {sendingChat && useCli && (
                <div className="flex items-center gap-1.5 text-[11px] text-info">
                  <Loader2 className="size-3 animate-spin shrink-0" />
                  <span>正在调用本地 {activeAgent || 'Agent'} 拆解素材视频并挑选参考搭配，请稍候...</span>
                </div>
              )}

              <div className="flex items-end gap-2">
                <textarea
                  rows={2}
                  value={chatInput}
                  onChange={(e) => setChatInput(e.target.value)}
                  onKeyDown={(e) => {
                    if (e.key === 'Enter' && !e.shiftKey && !e.nativeEvent.isComposing) {
                      e.preventDefault()
                      handleSendChat()
                    }
                  }}
                  aria-label="创作需求" placeholder="描述人物动作、场景或节奏…"
                  className="flex-1 rounded-xl bg-background border border-border px-3 py-2 text-xs text-foreground resize-none"
                />
                <button
                  type="button"
                  aria-label="发送创作需求"
                  disabled={sendingChat || !chatInput.trim()}
                  onClick={() => handleSendChat()}
                  className="tool primary !h-10 !px-3.5 shrink-0"
                >
                  {sendingChat ? <Loader2 className="size-4 animate-spin" /> : <Send className="size-4" />}
                </button>
              </div>
            </div>
          </>
        )}

        {/* TAB 2: Commercial Expression-Action Motion Library & Timeline Synthesizer */}
        {leftTab === 'motions' && (
          <ExpressionMotionPicker
            candidates={candidates}
            selectedMotions={pinnedMotions}
            onSelectedMotionsChange={setPinnedMotions}
            onCreateWorkflowWithMotions={(items) => {
              const names = items.map((x) => x.name).join(' → ')
              setLeftTab('chat')
              handleSendChat(
                `按我挑选的动态表情动作连招（${names}）创建同类爆款二创工作流，自然活人去僵，自动抽 2 张`,
                items.map((x) => x.id),
              )
            }}
            onToast={onToast}
          />
        )}

        {/* TAB 3: Visual Pose & Costume Reference Gallery */}
        {leftTab === 'gallery' && (
          <PoseGalleryPicker
            pinnedCostumes={pinnedCostumes}
            pinnedPoses={pinnedPoses}
            onToggleCostume={toggleCostume}
            onTogglePose={togglePose}
            onPreviewImage={onPreviewImage}
          />
        )}

        {/* TAB 3: Quick 3-Step Form */}
        {leftTab === 'form' && (
          <>
            <div className="flex-1 overflow-y-auto p-4 space-y-4 text-sm">
              <div className="grid grid-cols-2 gap-2">
                <button
                  type="button"
                  aria-pressed={mode === 'exact_replica'}
                  onClick={() => {
                    setMode('exact_replica')
                    setFaceOnly(true)
                  }}
                  className={`cursor-pointer text-left rounded-xl border p-3 transition-all ${
                    mode === 'exact_replica'
                      ? 'border-foreground bg-muted shadow-sm'
                      : 'border-border bg-background hover:bg-muted/50'
                  }`}
                >
                  <div className="text-xs font-semibold flex items-center gap-1.5">
                    <Film className="size-3.5" />
                    动作复刻
                  </div>
                  <p className="text-[11px] text-muted-foreground mt-1 leading-relaxed">
                    沿用原片动作
                  </p>
                </button>
                <button
                  type="button"
                  aria-pressed={mode === 'similar_type'}
                  onClick={() => {
                    setMode('similar_type')
                    setFaceOnly(false)
                  }}
                  className={`cursor-pointer text-left rounded-xl border p-3 transition-all ${
                    mode === 'similar_type'
                      ? 'border-foreground bg-muted shadow-sm'
                      : 'border-border bg-background hover:bg-muted/50'
                  }`}
                >
                  <div className="text-xs font-semibold flex items-center gap-1.5">
                    <Sparkles className="size-3.5" />
                    同类爆款二创
                  </div>
                  <p className="text-[11px] text-muted-foreground mt-1 leading-relaxed">
                    重写分镜与动作
                  </p>
                </button>
              </div>

              {!candidateId && (
                <input type="text" aria-label="抖音分享链接" value={douyinUrl}
                  onChange={(event) => setDouyinUrl(event.target.value)}
                  placeholder="粘贴抖音链接"
                  className="w-full rounded-lg bg-background border border-border px-3 py-2 text-sm" />
              )}

              {mode === 'exact_replica' ? (
                <div className="rounded-xl border border-border bg-background p-3 space-y-2 text-xs">
                  <label className="flex items-center gap-2 cursor-pointer text-muted-foreground hover:text-foreground">
                    <input
                      type="checkbox"
                      checked={!faceOnly}
                      onChange={(e) => setFaceOnly(!e.target.checked)}
                    />
                    <span>更换服装、妆容和背景</span>
                  </label>
                </div>
              ) : (
                <div className="space-y-2">
                  <textarea
                    rows={3}
                    value={idea}
                    onChange={(e) => setIdea(e.target.value)}
                    aria-label="二创要求" placeholder="补充节奏、场景或动作要求…"
                    className="w-full rounded-xl bg-background border border-border px-3 py-2 text-xs"
                  />
                  <details className="rounded-xl border border-border bg-background px-3 py-2 text-xs">
                    <summary className="cursor-pointer font-medium text-muted-foreground flex items-center justify-between">
                      <span>指定服装、背景、妆容与表演</span>
                    </summary>
                    <div className="pt-2 space-y-1.5">
                      <select aria-label="服装" value={pinOutfitId} onChange={(e) => setPinOutfitId(e.target.value)} className="w-full rounded-lg bg-card border border-border px-2 py-1.5 text-xs">
                        <option value="">服装：自动搭配</option>
                        {stylePresets.outfits.map((o) => <option key={o.id} value={o.id}>[{o.tag}] {o.name}</option>)}
                      </select>
                      <select aria-label="背景" value={pinBgId} onChange={(e) => setPinBgId(e.target.value)} className="w-full rounded-lg bg-card border border-border px-2 py-1.5 text-xs">
                        <option value="">背景：自动搭配</option>
                        {stylePresets.backgrounds.map((b) => <option key={b.id} value={b.id}>[{b.tag}] {b.name}</option>)}
                      </select>
                      <select aria-label="妆容" value={pinMakeupId} onChange={(e) => setPinMakeupId(e.target.value)} className="w-full rounded-lg bg-card border border-border px-2 py-1.5 text-xs">
                        <option value="">妆容：自动搭配</option>
                        {stylePresets.makeups.map((m) => <option key={m.id} value={m.id}>[{m.tag}] {m.name}</option>)}
                      </select>
                      <select aria-label="表情" value={pinExprId} onChange={(e) => setPinExprId(e.target.value)} className="w-full rounded-lg bg-card border border-border px-2 py-1.5 text-xs">
                        <option value="">表情：自动搭配</option>
                        {stylePresets.expressions.map((x) => <option key={x.id} value={x.id}>[{x.tag}] {x.name}</option>)}
                      </select>
                      <select aria-label="动作" value={pinActionId} onChange={(e) => setPinActionId(e.target.value)} className="w-full rounded-lg bg-card border border-border px-2 py-1.5 text-xs">
                        <option value="">动作：自动搭配</option>
                        {stylePresets.actions.map((a) => <option key={a.id} value={a.id}>[{a.tag}] {a.name}</option>)}
                      </select>
                    </div>
                  </details>
                </div>
              )}

              <div className="rounded-xl border border-border bg-background px-3 py-2.5 flex items-center justify-between gap-2 text-xs">
                <label className="flex items-center gap-2 cursor-pointer font-medium">
                  <input type="checkbox" checked={naturalVivacity} onChange={(e) => setNaturalVivacity(e.target.checked)} />
                  <span>自然神态</span>
                </label>
                {naturalVivacity && (
                  <div className="flex items-center gap-1">
                    {([['subtle', '柔和'], ['natural', '松弛'], ['lively', '灵动']] as const).map(([lvl, lbl]) => (
                      <button
                        key={lvl}
                        type="button"
                        aria-pressed={vivacityLevel === lvl} onClick={() => setVivacityLevel(lvl)}
                        className={`cursor-pointer px-2 py-0.5 rounded text-[11px] border ${
                          vivacityLevel === lvl ? 'bg-foreground text-background border-foreground' : 'border-border text-muted-foreground'
                        }`}
                      >
                        {lbl}
                      </button>
                    ))}
                  </div>
                )}
              </div>

              <div className="grid grid-cols-4 gap-1.5">
                {[1, 2, 3, 4].map((n) => (
                  <button
                    key={n}
                    type="button"
                    aria-pressed={count === n} onClick={() => setCount(n)}
                    className={`cursor-pointer py-2 rounded-xl border text-xs font-medium ${
                      count === n ? 'bg-foreground text-background border-foreground' : 'bg-background border-border text-muted-foreground'
                    }`}
                  >
                    {n} 条
                  </button>
                ))}
              </div>

              <div className="flex items-center gap-1.5 text-xs">
                <span className="text-muted-foreground shrink-0">时长：</span>
                {[[0, '自动'], [6, '6s'], [10, '10s'], [15, '15s']].map(([val, lbl]) => (
                  <button
                    key={val}
                    type="button"
                    aria-pressed={durationChoice === Number(val)} onClick={() => setDurationChoice(Number(val))}
                    className={`cursor-pointer px-2.5 py-1 rounded-lg border text-xs ${
                      durationChoice === Number(val) ? 'bg-muted border-foreground font-medium' : 'bg-background border-border text-muted-foreground'
                    }`}
                  >
                    {lbl}
                  </button>
                ))}
              </div>
            </div>

            <div className="p-4 border-t border-border bg-card">
              <button
                type="button"
                disabled={submitting}
                onClick={handleStartGachaForm}
                className="tool primary w-full !h-11 text-sm font-semibold"
              >
                {submitting ? <Loader2 className="size-4 animate-spin" /> : <Play className="size-4 fill-current" />}
                生成 {count} 条视频
              </button>
            </div>
          </>
        )}
      </aside>

      {/* Right Column: Live Multi-Card Gacha Wall & Selection Stage */}
      <section className="flex-1 min-w-0 flex flex-col overflow-hidden bg-background">
        <div className="shrink-0 px-5 py-3 border-b border-border bg-card/60 flex items-center justify-between gap-3 flex-wrap">
          <div className="flex items-center gap-2 min-w-0 overflow-x-auto">
            <span className="text-xs font-semibold text-muted-foreground shrink-0">生成记录</span>
            {batches.length > 0 && <button className="tool outlined" onClick={() => setActiveBatchId("preview")}>参考片</button>}
            {batches.length === 0 ? (
              <span className="text-xs text-muted-foreground">暂无记录</span>
            ) : (
              batches.slice(0, 8).map((b) => {
                const active = b.id === activeBatch?.id
                const passCnt = b.cards.filter((c) => c.status === 'passed').length
                return (
                  <button
                    key={b.id}
                    type="button"
                    onClick={() => setActiveBatchId(b.id)}
                    className={`cursor-pointer shrink-0 inline-flex items-center gap-1.5 px-2.5 py-1 rounded-lg border text-xs transition-colors ${
                      active
                        ? 'bg-foreground text-background border-foreground font-medium'
                        : 'bg-background border-border text-muted-foreground hover:text-foreground'
                    }`}
                  >
                    {b.status === 'running' && <Loader2 className="size-3 animate-spin" />}
                    <span>{b.mode === 'similar_type' ? '同类二创' : b.face_only ? '纯净换脸' : '复刻换装'}</span>
                    <span className="opacity-75 font-mono text-[11px]">
                      {passCnt}/{b.cards.length}
                    </span>
                  </button>
                )
              })
            )}
          </div>

          {activeBatch?.status === 'running' && (
            <button
              type="button"
              onClick={() => handleCancelBatch(activeBatch.id)}
              className="tool stop !h-8 text-xs shrink-0"
            >
              <Square className="size-3 fill-current" />
              停止生成
            </button>
          )}
        </div>

        <div className="flex-1 overflow-y-auto p-5">
          {!activeBatch ? (
            <div className="reference-stage">
              <div className="flex flex-wrap items-center justify-between gap-3">
                <h2 className="text-lg font-semibold">{selectedCand ? '参考片' : '从一条视频开始'}</h2>
                <button className="tool outlined" onClick={onBrowse}><Film />{selectedCand ? '换片' : '去选片'}</button>
              </div>
              {selectedCand ? (
                <>
                  <div className="reference-detail">
                    <video aria-label="参考片预览" controls preload="metadata" playsInline src={selectedCand.video_url} />
                    <div className="min-w-0 space-y-4">
                      <h3 className="font-semibold text-base break-words">{selectedCand.title}</h3>
                      <p className="text-muted-foreground">{selectedCand.author} · {selectedCand.duration}s · {selectedCand.resolution}</p>
                      {analysis && <p>{analysis.camera_cinematography?.camera_movements} · {analysis.camera_cinematography?.lighting_and_color}</p>}
                      {references && Object.entries(references).map(([key, item]) => item && (
                        <div key={key} className="flex gap-3 items-center">
                          {item.ref_image_url && <img src={item.ref_image_url} alt="" className="w-9 h-11 rounded object-cover" />}
                          <span className="text-muted-foreground shrink-0">{({outfits:'服装', makeups:'妆容', expressions:'表情', actions:'动作'} as Record<string,string>)[key]}</span>
                          <span>{item.name}{item.verification?.status === 'failed' && '（未通过）'}</span>
                        </div>
                      ))}
                    </div>
                  </div>
                  {analysis?.shot_script?.map((shot, i) => (
                    <div className="shot-line" key={i}>
                      <time>{shot.time_range}</time>
                      <div><b>{shot.framing_angle} · {shot.camera_move_transition}</b><p>{shot.visual_action}</p></div>
                    </div>
                  ))}
                </>
              ) : readyCandidates.length ? (
                <div className="grid grid-cols-2 xl:grid-cols-3 gap-4">
                  {readyCandidates.slice(0, 6).map(c => (
                    <button key={c.id} className="text-left min-w-0" onClick={() => {
                      setCandidateId(c.id)
                      setDouyinUrl('')
                      setLeftTab('form')
                      setMode('similar_type')
                    }}>
                      <video muted preload="metadata" src={c.video_url} className="aspect-[4/5] w-full object-cover rounded-lg bg-muted" />
                      <span className="block truncate mt-2">{c.title}</span>
                      <span className="text-muted-foreground">{c.duration}s · {c.breakdown?.analysis ? '已拆解' : '待拆解'}</span>
                    </button>
                  ))}
                </div>
              ) : <p className="text-muted-foreground">导入抖音视频，或直接写下创作想法。</p>}
            </div>
          ) : (
            <div className="space-y-4 max-w-7xl mx-auto">
              <div className="rounded-2xl border border-border bg-card p-4 flex items-center justify-between gap-4 flex-wrap">
                <div className="flex items-center gap-3 min-w-0">
                  {activeBatch.character_preview_url && (
                    <img
                      src={activeBatch.character_preview_url}
                      alt={activeBatch.character_name}
                      className="w-10 h-10 rounded-xl object-cover border border-border shrink-0"
                    />
                  )}
                  <div className="min-w-0">
                    <div className="flex items-center gap-2 flex-wrap">
                      <span className="text-sm font-semibold truncate max-w-md">{activeBatch.source_title}</span>
                      <span className="px-2 py-0.5 rounded-full bg-muted border border-border text-[11px]">
                        {activeBatch.mode === 'similar_type'
                          ? '同类爆款二创'
                          : activeBatch.face_only
                            ? '爆款复刻 · 仅换脸'
                            : '爆款复刻 · 防查重换装'}
                      </span>
                      <span className="text-xs text-muted-foreground font-mono">
                        {activeBatch.duration}s · {activeBatch.aspect_ratio}
                      </span>
                      {activeBatch.workflow_id && (
                        <button
                          type="button"
                          onClick={() => onOpenWorkflowById(activeBatch.workflow_id!)}
                          title="在高级工作流画布中查看或微调此工作流"
                          className="cursor-pointer inline-flex items-center gap-1 px-2 py-0.5 rounded-full border border-info/40 bg-info/10 text-info hover:bg-info/15 text-[11px] font-medium"
                        >
                          <Workflow className="size-3" />
                          <span className="truncate max-w-[200px]">
                            工作流：{activeBatch.workflow_name || activeBatch.workflow_id}
                          </span>
                        </button>
                      )}
                    </div>
                    {activeBatch.idea && (
                      <p className="text-xs text-muted-foreground mt-0.5 truncate max-w-2xl">
                        需求：{activeBatch.idea}
                      </p>
                    )}
                  </div>
                </div>
                <div className="text-xs text-muted-foreground font-mono">
                  共 {activeBatch.cards.length} 抽 ·{' '}
                  <span className="text-success font-semibold">
                    {activeBatch.cards.filter((c) => c.status === 'passed').length} 条已过模型验收
                  </span>
                  {' · '}
                  <span>{activeBatch.cards.filter((c) => c.selected).length} 条已选定入库</span>
                </div>
              </div>

              <div className="grid grid-cols-1 xl:grid-cols-2 gap-4">
                {activeBatch.cards.map((card) => {
                  const isWorking = ['downloading', 'writing_prompt', 'generating_video', 'qa_reviewing'].includes(card.status)
                  const curOrder = stageOrder(card.status)
                  const gateDetails = (card.qa?.gate_details || {}) as Record<string, { passed: boolean; raw?: string }>
                  const isSelecting = selectingKey === `${activeBatch.id}:${card.id}`
                  const isRedrawing = redrawingKey === `${activeBatch.id}:${card.id}`
                  const cosThumb = card.variant?.costume_thumb_url as string | undefined
                  const poseThumb = card.variant?.pose_thumb_url as string | undefined

                  return (
                    <article
                      key={card.id}
                      className={`rounded-2xl border bg-card overflow-hidden flex flex-col transition-all ${
                        card.selected
                          ? 'border-success ring-1 ring-success/30'
                          : card.status === 'passed'
                            ? 'border-foreground/30'
                            : 'border-border'
                      }`}
                    >
                      <div className="px-4 py-3 border-b border-border flex items-start justify-between gap-3">
                        <div className="min-w-0 space-y-1">
                          <div className="text-sm font-semibold truncate">{card.title}</div>
                          <div className="flex items-center gap-1.5 flex-wrap">
                            {(card.summary_tags || []).map((tg, i) => (
                              <span
                                key={`${tg}-${i}`}
                                className="px-2 py-0.5 rounded-md bg-muted border border-border text-[11px] text-muted-foreground"
                              >
                                {tg}
                              </span>
                            ))}
                          </div>
                        </div>
                        <span
                          className={`shrink-0 inline-flex items-center gap-1 px-2.5 py-1 rounded-full text-[11px] font-medium border ${
                            card.selected
                              ? 'bg-success/15 text-success border-success/30'
                              : card.status === 'passed'
                                ? 'bg-success/10 text-success border-success/25'
                                : card.status === 'qa_failed' || card.status === 'failed'
                                  ? 'bg-danger/10 text-danger border-danger/25'
                                  : isWorking
                                    ? 'bg-info/10 text-info border-info/25'
                                    : 'bg-muted text-muted-foreground border-border'
                          }`}
                        >
                          {isWorking && <Loader2 className="size-3 animate-spin" />}
                          {card.selected && <CheckCircle2 className="size-3" />}
                          {!card.selected && card.status === 'passed' && <ShieldCheck className="size-3" />}
                          {(card.status === 'qa_failed' || card.status === 'failed') && <AlertTriangle className="size-3" />}
                          {card.selected ? '已选定入库' : card.stage_label}
                        </span>
                      </div>

                      <div className="p-4 space-y-3 flex-1 flex flex-col">
                        {/* Attached Visual Costume / Pose Reference Strip */}
                        {(cosThumb || poseThumb) && (
                          <div className="flex items-center gap-2 text-[11px] text-muted-foreground">
                            {cosThumb && (
                              <button
                                type="button"
                                onClick={() => onPreviewImage(cosThumb, card.variant?.costume_ref_label || '服装参考')}
                                className="cursor-pointer inline-flex items-center gap-1.5 pr-2 rounded-lg border border-border bg-background overflow-hidden"
                              >
                                <img src={cosThumb} alt="服装参考" className="w-8 h-8 object-cover" />
                                <span className="truncate max-w-[120px]">服装图：{card.variant?.costume_ref_label}</span>
                              </button>
                            )}
                            {poseThumb && (
                              <button
                                type="button"
                                onClick={() => onPreviewImage(poseThumb, card.variant?.pose_ref_label || '姿势参考')}
                                className="cursor-pointer inline-flex items-center gap-1.5 pr-2 rounded-lg border border-border bg-background overflow-hidden"
                              >
                                <img src={poseThumb} alt="姿势参考" className="w-8 h-8 object-cover" />
                                <span className="truncate max-w-[120px]">姿势图：{card.variant?.pose_ref_label}</span>
                              </button>
                            )}
                          </div>
                        )}

                        {card.raw_video_url ? (
                          <div className="rounded-xl overflow-hidden bg-black border border-border">
                            <video
                              src={card.final_video_url || card.raw_video_url}
                              controls
                              playsInline
                              className="w-full max-h-[360px] object-contain mx-auto"
                            />
                          </div>
                        ) : (
                          <div className="rounded-xl border border-border bg-background p-4 space-y-3">
                            <div className="grid grid-cols-4 gap-2">
                              {CARD_STAGES.map((st, idx) => {
                                const done = curOrder > idx
                                const active = curOrder === idx && isWorking
                                return (
                                  <div
                                    key={st.key}
                                    className={`rounded-lg border px-2 py-2 text-center text-[11px] transition-colors ${
                                      done
                                        ? 'border-success/30 bg-success/10 text-success font-medium'
                                        : active
                                          ? 'border-info/40 bg-info/10 text-info font-semibold'
                                          : 'border-border bg-card text-muted-foreground'
                                    }`}
                                  >
                                    <div className="flex items-center justify-center gap-1">
                                      {done && <Check className="size-3" />}
                                      {active && <Loader2 className="size-3 animate-spin" />}
                                      <span>{st.label}</span>
                                    </div>
                                  </div>
                                )
                              })}
                            </div>
                            {card.logs.length > 0 ? (
                              <div className="rounded-lg bg-muted/60 p-2.5 font-mono text-[11px] text-muted-foreground space-y-1 max-h-28 overflow-y-auto">
                                {card.logs.slice(-4).map((line, i) => (
                                  <div key={i} className="truncate">
                                    {line}
                                  </div>
                                ))}
                              </div>
                            ) : (
                              <p className="text-xs text-muted-foreground text-center py-2">
                                {card.status === 'queued'
                                  ? '等待上一条完成'
                                  : card.stage_label}
                              </p>
                            )}
                          </div>
                        )}

                        {card.qa && (
                          <div className="rounded-xl border border-border bg-background p-3 space-y-2">
                            <div className="flex items-center justify-between gap-2 text-xs">
                              <span className="font-semibold flex items-center gap-1.5">
                                <ShieldCheck className={`size-3.5 ${card.status === 'passed' ? 'text-success' : 'text-danger'}`} />
                                画面验收
                              </span>
                              {card.qa_sheet_url && (
                                <button
                                  type="button"
                                  onClick={() => onPreviewImage(card.qa_sheet_url, `${card.title} · 2fps 验收拼图`)}
                                  className="cursor-pointer inline-flex items-center gap-1 text-[11px] text-info hover:underline"
                                >
                                  <ImageIcon className="size-3" />
                                  查看抽帧
                                </button>
                              )}
                            </div>
                            <div className="grid grid-cols-6 gap-1 text-center font-mono text-[11px]">
                              {['QA-1', 'QA-2', 'QA-3', 'QA-4', 'QA-5', 'QA-6'].map((g) => {
                                const gd = gateDetails[g]
                                const ok = gd?.passed === true
                                return (
                                  <span
                                    key={g}
                                    title={gd?.raw || g}
                                    className={`py-1 rounded border ${
                                      ok
                                        ? 'bg-success/10 text-success border-success/30'
                                        : 'bg-danger/10 text-danger border-danger/30'
                                    }`}
                                  >
                                    {['人物', '构图', '妆造', '动作', '画质', '形体'][Number(g.slice(-1)) - 1]}
                                    <span className="sr-only">{ok ? '通过' : '未通过'}</span>
                                  </span>
                                )
                              })}
                            </div>
                            {card.qa.similarity && (
                              <p className="text-xs text-muted-foreground">
                                本地查重 · 对比 {card.qa.similarity.checked} 条
                                {card.qa.similarity.checked > 0 && ' · 最多相近 ' + card.qa.similarity.matched + ' 帧'}
                                {card.qa.similarity.skipped > 0 && ' · 跳过 ' + card.qa.similarity.skipped + ' 条'}
                              </p>
                            )}
                            {card.qa.summary_zh && (
                              <p className="text-xs text-muted-foreground leading-relaxed">{card.qa.summary_zh}</p>
                            )}
                          </div>
                        )}

                        {card.error && !card.qa && (
                          <div className="rounded-xl border border-danger/30 bg-danger/10 px-3 py-2 text-xs text-danger flex items-start gap-2">
                            <XCircle className="size-4 shrink-0 mt-0.5" />
                            <span className="break-all">{card.error}</span>
                          </div>
                        )}

                        {(card.prompt || card.logs.length > 0) && (
                          <details className="rounded-xl border border-border bg-background px-3 py-2 text-xs">
                            <summary className="cursor-pointer text-muted-foreground hover:text-foreground font-medium">
                              提示词与日志
                            </summary>
                            <div className="pt-2 space-y-2">
                              {card.type_breakdown_zh && (
                                <p className="text-xs text-muted-foreground leading-relaxed">
                                  爆款拆解：{card.type_breakdown_zh}
                                </p>
                              )}
                              {card.prompt && (
                                <pre className="p-2.5 rounded-lg bg-muted text-[11px] font-mono whitespace-pre-wrap break-words max-h-40 overflow-y-auto">
                                  {card.prompt}
                                </pre>
                              )}
                              {card.logs.length > 0 && (
                                <div className="p-2 rounded-lg bg-muted/70 text-[11px] font-mono text-muted-foreground max-h-32 overflow-y-auto space-y-0.5">
                                  {card.logs.map((l, idx) => (
                                    <div key={idx}>{l}</div>
                                  ))}
                                </div>
                              )}
                            </div>
                          </details>
                        )}
                      </div>

                      <div className="px-4 py-3 border-t border-border bg-muted/30 flex items-center justify-between gap-2 flex-wrap">
                        {card.selected ? (
                          <div className="flex items-center justify-between w-full gap-2">
                            <span className="text-xs text-success font-medium inline-flex items-center gap-1.5">
                              <CheckCircle2 className="size-4" />
                              已选定并封装 iPhone 18 Pro 元数据 ({card.asset_id})
                            </span>
                            <button
                              type="button"
                              onClick={onOpenFinishedLibrary}
                              className="tool outlined !h-8 text-xs"
                            >
                              前往成品库查看
                            </button>
                          </div>
                        ) : (
                          <>
                            <div className="flex items-center gap-2">
                              {card.status === 'passed' ? (
                                <button
                                  type="button"
                                  disabled={isSelecting}
                                  onClick={() => handleSelectCard(activeBatch, card)}
                                  className="tool primary !h-9 text-xs font-semibold"
                                >
                                  {isSelecting ? <Loader2 className="size-3.5 animate-spin" /> : <CheckCircle2 className="size-3.5" />}
                                  满意 · 选定封装入成品库
                                </button>
                              ) : card.status === 'qa_failed' ? (
                                <span className="inline-flex items-center gap-1.5 text-xs text-danger font-medium">
                                  <Lock className="size-3.5" />
                                  模型未过审，禁止直接入库
                                </span>
                              ) : null}

                              {(card.status === 'passed' || card.status === 'qa_failed' || card.status === 'failed' || card.status === 'cancelled') && (
                                <button
                                  type="button"
                                  disabled={isRedrawing}
                                  onClick={() => handleRedrawCard(activeBatch, card)}
                                  className="tool outlined !h-9 text-xs"
                                >
                                  {isRedrawing ? <Loader2 className="size-3.5 animate-spin" /> : <RefreshCw className="size-3.5" />}
                                  {card.status === 'qa_failed' ? '按模型建议重抽此卡' : '再抽一版'}
                                </button>
                              )}
                            </div>

                            <button
                              type="button"
                              onClick={() => onOpenCardInCanvas(card, activeBatch)}
                              title="在高级节点画布中打开此卡配置进行精细编辑"
                              className="tool !h-8 text-xs text-muted-foreground hover:text-foreground"
                            >
                              <Workflow className="size-3.5" />
                              高级画布
                            </button>
                          </>
                        )}
                      </div>
                    </article>
                  )
                })}
              </div>
            </div>
          )}
        </div>
      </section>

      {/* Inline Preview Modal for Selected Material Reference Video */}
      {previewCandOpen && selectedCand?.video_url && (
        <div
          onClick={() => setPreviewCandOpen(false)}
          className="fixed inset-0 z-50 bg-black/80 backdrop-blur-sm flex items-center justify-center p-6"
        >
          <div
            onClick={(e) => e.stopPropagation()}
            className="w-full max-w-md rounded-2xl bg-card border border-border overflow-hidden shadow-xl"
          >
            <div className="px-4 py-3 border-b border-border flex items-center justify-between gap-3">
              <div className="min-w-0">
                <div className="text-xs font-semibold text-foreground truncate">{selectedCand.title}</div>
                <div className="text-[11px] text-muted-foreground font-mono">
                  {selectedCand.duration}s · {selectedCand.resolution || '9:16'}
                </div>
              </div>
              <button
                type="button"
                onClick={() => setPreviewCandOpen(false)}
                className="cursor-pointer p-1 text-muted-foreground hover:text-foreground"
              >
                <X className="size-4" />
              </button>
            </div>
            <video src={selectedCand.video_url} controls autoPlay loop className="w-full max-h-[70vh] bg-black" />
          </div>
        </div>
      )}
    </div>
  )
}
