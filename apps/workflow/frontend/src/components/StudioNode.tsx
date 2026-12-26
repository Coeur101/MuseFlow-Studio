import React from 'react'
import { Handle, Position, type NodeProps } from '@xyflow/react'
import {
  AlertTriangle, Aperture, Check, Circle, Clock3, FileCheck2, FileText, FileVideo,
  Image, Ratio, RotateCcw, Shirt, Smartphone, X,
  Camera,
  CheckCircle2,
  Clapperboard,
  Cloud,
  Film,
  Loader2,
  Palette,
  Play,
  RefreshCw,
  ShieldCheck,
  SkipForward,
  Sparkles,
  Terminal,
  UserCheck,
} from 'lucide-react'
import { NODE_SPECS, type PortSpec } from '../nodeCatalog'
import type { Candidate, CharacterModel, NodeState, StudioNodeType } from '../types'

export interface StudioRuntimeContext {
  nodeStates: Record<string, NodeState>
  candidates: Candidate[]
  characters: CharacterModel[]
  onRunSingle: (nodeId: string) => void
  onRunFrom: (nodeId: string) => void
  isRunning: boolean
}

export const StudioRuntimeCtx = React.createContext<StudioRuntimeContext>({
  nodeStates: {},
  candidates: [],
  characters: [],
  onRunSingle: () => {},
  onRunFrom: () => {},
  isRunning: false,
})

export function NodeIcon({ type, className = 'w-4 h-4' }: { type: StudioNodeType; className?: string }) {
  switch (type) {
    case 'viral_source':
      return <Film className={className} />
    case 'muse_cloud_source':
      return <Cloud className={className} />
    case 'character_model':
      return <UserCheck className={className} />
    case 'style_transform':
      return <Palette className={className} />
    case 'cli_prompt':
      return <Terminal className={className} />
    case 'muse_generate':
      return <Clapperboard className={className} />
    case 'local_model_qa':
      return <ShieldCheck className={className} />
    case 'metadata_package':
      return <Camera className={className} />
    default:
      return <Sparkles className={className} />
  }
}

function StatusBadge({ state }: { state?: NodeState }) {
  const st = state?.status || 'idle'
  if (st === 'running') {
    return (
      <span className="inline-flex items-center gap-1 rounded-full bg-info/8 px-2 py-0.5 text-xs font-medium text-info border border-info/20">
        <Loader2 className="w-3 h-3 animate-spin" />
        执行中
      </span>
    )
  }
  if (st === 'retrying') {
    return (
      <span className="inline-flex items-center gap-1 rounded-full bg-warning/8 px-2 py-0.5 text-xs font-medium text-warning border border-warning/20">
        <RefreshCw className="w-3 h-3 animate-spin" />
        自纠重试
      </span>
    )
  }
  if (st === 'queued') {
    return (
      <span className="inline-flex items-center gap-1 rounded-full bg-muted px-2 py-0.5 text-xs text-foreground">
        排队中
      </span>
    )
  }
  if (st === 'success') {
    return (
      <span className="inline-flex items-center gap-1 rounded-full bg-success/8 px-2 py-0.5 text-xs font-medium text-success border border-success/20">
        <CheckCircle2 className="w-3 h-3" />
        {state?.duration_sec ? `${state.duration_sec}s` : '已完成'}
      </span>
    )
  }
  if (st === 'failed') {
    return (
      <span className="inline-flex items-center gap-1 rounded-full bg-danger/8 px-2 py-0.5 text-xs font-medium text-danger border border-danger/20">
        <AlertTriangle className="w-3 h-3" />
        拦截/失败
      </span>
    )
  }
  return null
}

const portIcons = {
  video: Film, face: UserCheck, style: Palette, prompt: FileText,
  raw_video: Clapperboard, qa_report: FileCheck2, final_video: FileVideo,
}

function PortLabel({ port }: { port: PortSpec }) {
  const Icon = portIcons[port.dataType]
  return (
    <span className="port-label" title={port.label}>
      <Icon className="size-4" aria-hidden="true" />
      <span>{port.label}</span>
    </span>
  )
}

export function StudioNode({ id, type, data, selected }: NodeProps) {
  const ctx = React.useContext(StudioRuntimeCtx)
  const ntype = (type || 'viral_source') as StudioNodeType
  const spec = NODE_SPECS[ntype] || NODE_SPECS.viral_source
  const d = (data || {}) as Record<string, any>
  const state = ctx.nodeStates[id]
  const status = state?.status || 'idle'

  const cand = ntype === 'viral_source' ? ctx.candidates.find((c) => c.id === d.candidate_id) : undefined
  const defaultCharId = ctx.characters[0]?.id || 'default_base_face'
  const char =
    ntype === 'character_model'
      ? ctx.characters.find((c) => c.id === (d.character_id || defaultCharId)) || ctx.characters[0]
      : undefined

  const qaScores = state?.output?.qa?.gate_details as Record<string, { passed: boolean }> | undefined

  const similar = d.generation_mode === 'similar_type'
  const tiles = d.use_expression_pack === false ? [] : char?.expression_tiles || []
  const engine = d.engine === 'rule_fallback' ? '离线' : d.engine === 'manual' ? '手动' : (d.cli_provider || 'agy').toUpperCase()
  return (
    <div className="studio-node group" data-status={status} data-selected={selected}>
      <div className="flex items-center gap-2.5 px-4 pt-4">
        <span className="node-icon" style={{ color: spec.accent }}><NodeIcon type={ntype} className="size-5" /></span>
        <div className="truncate font-semibold text-[19px]" title={d.label || spec.title}>{d.label || spec.title}</div>
      </div>
      <div className="node-summary">
        {ntype === 'viral_source' && (
          cand?.sheet_url ? (
            <div className="relative h-20 overflow-hidden rounded-lg bg-muted" title={cand.title}>
              <img src={cand.sheet_url} alt={cand.title} className="size-full object-cover" />
              <span className="absolute bottom-1 right-1 rounded bg-black/75 text-white px-1.5 text-sm">{cand.duration}s</span>
            </div>
          ) : <p className="truncate">{d.douyin_url || '选择视频'}</p>
        )}
        {ntype === 'muse_cloud_source' && (
          <p className="truncate">{d.existing_job_id || d.cloud_name || '选择成品'}</p>
        )}
        {ntype === 'character_model' && (
          <div className="character-strip" title={char?.name}>
            {char?.preview_url && <img src={char.preview_url} alt={char.name} />}
            {tiles.slice(0, 3).map(tile => <img key={tile.preview_url} src={tile.preview_url} alt={tile.label} />)}
            {tiles.length > 3 && <span aria-label={`另有 ${tiles.length - 3} 张表情`}>+{tiles.length - 3}</span>}
            {!tiles.length && <p className="truncate">{char?.name || '默认人模'}</p>}
          </div>
        )}
        {ntype === 'style_transform' && (() => {
          const isSimilar = d.generation_mode === 'similar_type'
          const isFaceOnly = !isSimilar && d.face_only !== false
          const outfitShort = d.costume_ref_label
            ? String(d.costume_ref_label).slice(0, 8)
            : (String(d.outfit_label || '').split(/[（(]/)[0].slice(0, 8) || (d.outfit ? '自定义服' : '未选服装'))
          const bgShort = String(d.background_label || '').split(/[（(]/)[0].slice(0, 8)
          const mkShort = String(d.makeup_label || '').split(/[（(]/)[0].slice(0, 8)
          const hasRefThumbs = !isFaceOnly && (d.costume_thumb_url || (isSimilar && d.pose_thumb_url))
          const motionCount = Array.isArray(d.motion_ids) ? d.motion_ids.length : 0
          return (
            <div className="space-y-1.5">
              <div className="node-facts">
                {d.ai_built && (
                  <span className="text-warning font-medium" title={d.ai_rationale_zh || '由 AI 编排生成'}>
                    <Sparkles />AI审美
                  </span>
                )}
                <span title={isFaceOnly ? '纯净换脸（保留原片服化道）' : (d.costume_ref_label || d.outfit_label || d.outfit || '服装')}>
                  <Shirt />
                  {isFaceOnly ? '仅换脸' : outfitShort}
                </span>
                <span><Clock3 />{d.duration || 10}s</span>
                <span><Ratio />{d.aspect_ratio || '9:16'}</span>
              </div>
              {hasRefThumbs && (
                <div className="character-strip">
                  {d.costume_thumb_url && (
                    <img src={d.costume_thumb_url} alt={d.costume_ref_label || '服装参考图'} title={`服装参考图：${d.costume_ref_label || ''}`} />
                  )}
                  {isSimilar && d.pose_thumb_url && (
                    <img src={d.pose_thumb_url} alt={d.pose_ref_label || '姿势参考图'} title={`姿势参考图：${d.pose_ref_label || ''}`} />
                  )}
                </div>
              )}
              {!isFaceOnly && (bgShort || mkShort || motionCount > 0) && (
                <div className="flex items-center gap-1 flex-wrap text-[11px] text-muted-foreground">
                  {bgShort && <span className="px-1.5 py-0.5 rounded bg-muted/80 truncate max-w-[96px]" title={`背景：${d.background_label}`}>景:{bgShort}</span>}
                  {mkShort && <span className="px-1.5 py-0.5 rounded bg-muted/80 truncate max-w-[96px]" title={`妆容：${d.makeup_label}`}>妆:{mkShort}</span>}
                  {isSimilar && motionCount > 0 && <span className="px-1.5 py-0.5 rounded bg-info/10 text-info">连招×{motionCount}</span>}
                </div>
              )}
            </div>
          )
        })()}
        {ntype === 'cli_prompt' && (
          <div className="node-facts">
            <span>{engine}</span>
            <span>{similar ? '二创' : '复刻'}</span>
            {d.enforce_preflight !== false && <span title="启用预检"><ShieldCheck />预检</span>}
          </div>
        )}
        {ntype === 'muse_generate' && (
          <div className="node-facts">
            <span>{similar ? <Image /> : <Film />}{similar ? '图生视频' : '视频编辑'}</span>
            {d.video_model !== 'gemini-omni-1.2-flash' && d.auto_cloud_recover !== false && <span title="超时自动找回"><RotateCcw /><span className="sr-only">超时自动找回</span></span>}
            {d.dry_run && <span className="text-warning">模拟</span>}
            {d.reuse_existing_job_id && <span>复用</span>}
          </div>
        )}
        {ntype === 'local_model_qa' && (
          <div className="gate-strip" role="group" aria-label="六项强制验收">
            {['QA-1','QA-2','QA-3','QA-4','QA-5','QA-6'].map(g => {
              const passed = qaScores?.[g]?.passed
              const label = g + (passed == null ? ' 待验收' : passed ? ' 通过' : ' 未通过')
              return <span key={g} role="img" aria-label={label} title={label}>
                {passed == null ? <Circle /> : passed ? <Check className="text-success" /> : <X className="text-danger" />}
              </span>
            })}
          </div>
        )}
        {ntype === 'metadata_package' && (
          <>
            <div className="node-facts">
              <span><Smartphone />{d.ios_version || 'iOS 20.2'}</span>
              <span><Aperture />{d.aperture || 'f/1.78'}</span>
            </div>
            {state?.output?.asset?.id && <p className="truncate text-success">已入库 {state.output.asset.filename}</p>}
          </>
        )}
        <StatusBadge state={state} />
        {state?.error && <p className="text-danger line-clamp-2 break-all">{state.error}</p>}
      </div>

      {/* Ports Row */}
      <div className="px-3 py-3 border-t flex items-center justify-between gap-2 text-sm">
        <div className="space-y-1.5">
          {spec.inputs.map((port) => (
            <div key={port.id} className="relative flex items-center gap-1.5 pl-1">
              <Handle
                type="target"
                position={Position.Left}
                id={port.id}
                title={port.label}
                aria-label={port.label}
                style={{ left: -13, backgroundColor: port.color }}
              />
              <PortLabel port={port} />
            </div>
          ))}
        </div>
        <div className="space-y-1.5 text-right ml-auto">
          {spec.outputs.map((port) => (
            <div key={port.id} className="relative flex items-center justify-end gap-1.5 pr-1">
              <PortLabel port={port} />
              <Handle
                type="source"
                position={Position.Right}
                id={port.id}
                title={port.label}
                aria-label={port.label}
                style={{ right: -13, backgroundColor: port.color }}
              />
            </div>
          ))}
        </div>
      </div>

      {/* Inline Hover Quick-Run Bar */}
      <div className="node-quick absolute -top-7 right-2.5 opacity-0 group-hover:opacity-100 group-focus-within:opacity-100 transition-opacity duration-150 flex items-center gap-1 z-10">
        <button
          type="button"
          disabled={ctx.isRunning}
          onClick={(e) => {
            e.stopPropagation()
            ctx.onRunSingle(id)
          }}
          title="仅运行此节点（自动复用上游）"
          className="nodrag inline-flex items-center gap-1 px-2 py-1 rounded-md bg-card hover:bg-muted border text-sm shadow-sm disabled:opacity-40"
        >
          <Play className="w-2.5 h-2.5" />
          单跑
        </button>
        <button
          type="button"
          disabled={ctx.isRunning}
          onClick={(e) => {
            e.stopPropagation()
            ctx.onRunFrom(id)
          }}
          title="从此节点开始向后续跑"
          className="nodrag inline-flex items-center gap-1 px-2 py-1 rounded-md bg-card hover:bg-muted border text-sm shadow-sm disabled:opacity-40"
        >
          <SkipForward className="w-2.5 h-2.5" />
          续跑
        </button>
      </div>
    </div>
  )
}
