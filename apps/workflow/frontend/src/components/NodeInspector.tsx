import { VideoSettings, OMNI } from './VideoSettings'
import React, { useEffect, useRef, useState } from 'react'
import type { Node } from '@xyflow/react'
import {
  CheckCircle2, FileText, SlidersHorizontal, Shirt, Image, Brush, Smile, PersonStanding,
  ChevronDown,
  ChevronUp,
  Copy,
  Grid2x2,
  Library,
  Loader2,
  Pencil,
  Play,
  ShieldAlert,
  ShieldCheck,
  Shuffle,
  SkipForward,
  Sparkles,
  Trash2,
  Upload,
  X,
  XCircle,
} from 'lucide-react'
import { api } from '../api'
import { NODE_SPECS } from '../nodeCatalog'
import type {
  Candidate,
  CharacterModel,
  CliInfo,
  ExpressionMotionCombo,
  ExpressionMotionItem,
  LegacyJob,
  MuseCloudVideo,
  NodeState,
  PromptTemplatesBundle,
  StudioNodeType,
  StylePresetsBundle,
} from '../types'
import { NodeIcon } from './StudioNode'

interface Props {
  node: Node<Record<string, any>> | null
  nodeState?: NodeState
  candidates: Candidate[]
  characters: CharacterModel[]
  museVideos: MuseCloudVideo[]
  legacyJobs: LegacyJob[]
  stylePresets: StylePresetsBundle
  promptTemplates: PromptTemplatesBundle | null
  models: { id: string; label: string }[]
  clis: CliInfo[]
  isRunning: boolean
  onChangeData: (nodeId: string, patch: Record<string, any>) => void
  onSyncGenerationMode: (mode: 'exact_replica' | 'similar_type') => void
  onDeleteNode: (nodeId: string) => void
  onRunSingle: (nodeId: string) => void
  onRunFrom: (nodeId: string) => void
  onClose: () => void
  onPreviewImage: (url: string, title: string) => void
  onRefreshCharacters: () => Promise<void>
  onToast: (msg: string, isErr?: boolean) => void
}

export function NodeInspector({
  node,
  nodeState,
  candidates,
  characters,
  museVideos,
  legacyJobs,
  stylePresets,
  promptTemplates,
  models,
  clis,
  isRunning,
  onChangeData,
  onSyncGenerationMode,
  onDeleteNode,
  onRunSingle,
  onRunFrom,
  onClose,
  onPreviewImage,
  onRefreshCharacters,
  onToast,
}: Props) {
  const [styleTab, setStyleTab] = useState<'outfits' | 'backgrounds' | 'makeups' | 'expressions' | 'actions'>('outfits')
  const [stylePickerOpen, setStylePickerOpen] = useState(false)
  const [editingDim, setEditingDim] = useState<'outfits' | 'backgrounds' | 'makeups' | 'expressions' | 'actions' | null>(null)
  const [gridPreset, setGridPreset] = useState<'4x2' | '3x2' | '2x2' | '3x3' | '1x1'>('4x2')
  const [uploadingGrid, setUploadingGrid] = useState(false)
  const [analyzingId, setAnalyzingId] = useState(false)
  const [motionItems, setMotionItems] = useState<ExpressionMotionItem[]>([])
  const [motionCombos, setMotionCombos] = useState<ExpressionMotionCombo[]>([])
  const exprGridFileRef = useRef<HTMLInputElement | null>(null)

  // 切换选中节点时自动收起素材库替换抽屉与原地编辑态，避免直接挡住 AI 已选审美配置
  useEffect(() => {
    setStylePickerOpen(false)
    setEditingDim(null)
  }, [node?.id])

  useEffect(() => {
    if (node?.type === 'style_transform' && motionItems.length === 0) {
      api.listExpressionMotions().then((r) => {
        setMotionItems(r.items || [])
        setMotionCombos(r.combos || [])
      }).catch(() => {})
    }
  }, [node?.type, motionItems.length])

  if (!node) return null

  const ntype = (node.type || 'viral_source') as StudioNodeType
  const spec = NODE_SPECS[ntype]
  const d = (node.data || {}) as Record<string, any>
  const patch = (p: Record<string, any>) => onChangeData(node.id, p)

  const selectedCand = candidates.find((c) => c.id === d.candidate_id)
  const defaultCharId = characters[0]?.id || 'default_base_face'
  const selectedChar = characters.find((c) => c.id === (d.character_id || defaultCharId)) || characters[0]
  const out = nodeState?.output
  const providerModelOptions = (() => {
    const p = String(d.cli_provider || 'agy').toLowerCase()
    if (p === 'claude') {
      return [
        { id: 'sonnet', label: 'Claude Sonnet（推荐）' },
        { id: 'opus', label: 'Claude Opus' },
        { id: 'haiku', label: 'Claude Haiku' },
      ]
    }
    if (p === 'codex') {
      return [
        { id: 'gpt-5.4', label: 'GPT-5.4（推荐）' },
        { id: 'gpt-5.3-codex', label: 'GPT-5.3 Codex' },
        { id: 'o3', label: 'OpenAI o3' },
      ]
    }
    if (p === 'gemini') {
      return [
        { id: 'gemini-2.5-pro', label: 'Gemini 2.5 Pro' },
        { id: 'gemini-2.5-flash', label: 'Gemini 2.5 Flash' },
      ]
    }
    return models
  })()

  return (
    <aside className="inspector w-[min(380px,45vw)] max-[700px]:w-full shrink-0 h-full bg-card border-l border-border flex flex-col overflow-hidden">
      {/* Header */}
      <div className="px-4 py-3 border-b border-border flex items-center justify-between gap-2 bg-card">
        <div className="flex items-center gap-2.5 min-w-0">
          <div
            className="w-8 h-8 rounded-lg flex items-center justify-center shrink-0 border"
            style={{ backgroundColor: spec.badgeBg, borderColor: `${spec.accent}44`, color: spec.accent }}
          >
            <NodeIcon type={ntype} className="w-4 h-4" />
          </div>
          <div className="min-w-0">
            <div className="text-sm font-semibold text-foreground truncate">{d.label || spec.title}</div>

          </div>
        </div>
        <div className="flex items-center gap-1">
          <button
            type="button"
            onClick={() => onDeleteNode(node.id)}
            title="删除此节点"
            className="cursor-pointer p-1.5 rounded-lg text-muted-foreground hover:text-danger hover:bg-danger/8 transition-colors"
          >
            <Trash2 className="w-4 h-4" />
          </button>
          <button
            type="button"
            onClick={onClose}
            aria-label="关闭"
            className="cursor-pointer p-1.5 rounded-lg text-muted-foreground hover:text-foreground hover:bg-muted transition-colors"
          >
            <X className="w-4 h-4" />
          </button>
        </div>
      </div>

      {/* Quick Actions */}
      <div className="px-4 py-2.5 border-b border-border flex items-center gap-2 bg-background">
        <button
          type="button"
          disabled={isRunning}
          onClick={() => onRunSingle(node.id)}
          className="cursor-pointer flex-1 inline-flex items-center justify-center gap-1.5 py-1.5 rounded-lg bg-info/8 hover:bg-info/15 text-info border border-info/20 text-xs font-medium transition-colors disabled:opacity-40"
        >
          <Play className="w-3.5 h-3.5" />
          单步运行
        </button>
        <button
          type="button"
          disabled={isRunning}
          onClick={() => onRunFrom(node.id)}
          className="cursor-pointer flex-1 inline-flex items-center justify-center gap-1.5 py-1.5 rounded-lg bg-foreground/8 hover:bg-foreground/15 text-foreground border border-foreground/20 text-xs font-medium transition-colors disabled:opacity-40"
        >
          <SkipForward className="w-3.5 h-3.5" />
          从此续跑
        </button>
      </div>

      {/* Scrollable Parameter Form */}
      <div className="flex-1 overflow-y-auto px-4 py-4 space-y-4 text-xs">
        <div>
          <label htmlFor="nodeinspector-name" className="block text-xs text-muted-foreground mb-1">节点显示名称</label>
          <input id="nodeinspector-name"
            type="text"
            value={d.label || ''}
            onChange={(e) => patch({ label: e.target.value })}
            className="w-full rounded-lg bg-background border border-border px-2.5 py-2 text-foreground focus:border-foreground"
          />
        </div>

        {/* 1. viral_source */}
        {ntype === 'viral_source' && (
          <div className="space-y-3">
            <div>
              <label htmlFor="nodeinspector-ref-video" className="block text-xs text-muted-foreground mb-1">参考视频</label>
              <select id="nodeinspector-ref-video"
                value={d.candidate_id || ''}
                onChange={(e) => patch({ candidate_id: e.target.value })}
                className="w-full rounded-lg bg-background border border-border px-2.5 py-2 text-foreground focus:border-foreground"
              >
                <option value="">自动选择</option>
                {candidates
                  .filter((c) => c.status === 'ready')
                  .map((c) => (
                    <option key={c.id} value={c.id}>
                      [{c.duration}s] {c.author ? `${c.author} · ` : ''}
                      {c.title.slice(0, 32)}
                    </option>
                  ))}
              </select>
            </div>
            <div>
              <label htmlFor="nodeinspector-link" className="block text-xs text-muted-foreground mb-1">或粘贴抖音链接</label>
              <input id="nodeinspector-link"
                type="text"
                placeholder="https://v.douyin.com/..."
                value={d.douyin_url || ''}
                onChange={(e) => patch({ douyin_url: e.target.value })}
                className="w-full rounded-lg bg-background border border-border px-2.5 py-2 text-foreground focus:border-foreground"
              />
            </div>
            <div>
              <label htmlFor="nodeinspector-source-fps" className="block text-xs text-muted-foreground mb-1">抽帧率 (FPS)</label>
              <input id="nodeinspector-source-fps"
                type="number"
                step="0.5"
                min={1}
                max={4}
                value={d.fps ?? 2.0}
                onChange={(e) => patch({ fps: Number(e.target.value) || 2.0 })}
                className="w-full rounded-lg bg-background border border-border px-2.5 py-2 text-foreground"
              />
            </div>
            {selectedCand?.video_url && (
              <div className="space-y-2 pt-1">
                <div className="text-xs text-muted-foreground">参考视频预览</div>
                <video
                  src={selectedCand.video_url}
                  controls
                  playsInline
                  className="w-full max-h-56 rounded-lg bg-black border border-border"
                />
                {selectedCand.sheet_url && (
                  <button
                    type="button"
                    onClick={() => onPreviewImage(selectedCand.sheet_url, `${selectedCand.title} · 2fps 拼图`)}
                    className="cursor-pointer w-full py-1.5 rounded-lg bg-card hover:bg-accent text-info border border-border transition-colors"
                  >
                    查看 2fps 编舞逐帧拼图
                  </button>
                )}
              </div>
            )}
          </div>
        )}

        {/* 2. muse_cloud_source */}
        {ntype === 'muse_cloud_source' && (
          <div className="space-y-3">
            <div>
              <label htmlFor="nodeinspector-history" className="block text-xs text-muted-foreground mb-1">历史待验收任务</label>
              <select id="nodeinspector-history"
                value={d.existing_job_id || ''}
                onChange={(e) => patch({ existing_job_id: e.target.value, cloud_name: '' })}
                className="w-full rounded-lg bg-background border border-border px-2.5 py-2 text-foreground"
              >
                <option value="">使用云端成品</option>
                {legacyJobs
                  .filter((j) => Boolean(j.raw_video))
                  .map((j) => (
                    <option key={j.id} value={j.id}>
                      [{j.status}] {j.id} · {j.candidate_title.slice(0, 26)}
                    </option>
                  ))}
              </select>
            </div>
            <div>
              <label htmlFor="nodeinspector-cloud" className="block text-xs text-muted-foreground mb-1">Muse 云端成品</label>
              <select id="nodeinspector-cloud"
                value={d.cloud_name || ''}
                onChange={(e) => {
                  const mv = museVideos.find((x) => x.name === e.target.value)
                  patch({
                    existing_job_id: '',
                    cloud_name: e.target.value,
                    folder: mv?.folder || 'workspace/imagine_media',
                    local_name: mv?.local_name || '',
                  })
                }}
                className="w-full rounded-lg bg-background border border-border px-2.5 py-2 text-foreground"
              >
                <option value="">-- 选择 Muse 云端成品 --</option>
                {museVideos.map((v) => (
                  <option key={v.name} value={v.name}>
                    [{v.category}] {v.name} ({v.size_text || `${Math.round(v.bytes / 1024 / 1024)}MB`})
                  </option>
                ))}
              </select>
            </div>
          </div>
        )}

        {/* 3. character_model */}
        {ntype === 'character_model' && (() => {
          const tiles = selectedChar?.expression_tiles || []
          const useExprPack = d.use_expression_pack !== false
          const pickMode: 'auto' | 'manual' = d.expression_pick_mode === 'manual' ? 'manual' : 'auto'
          const selectedTileIds: string[] = Array.isArray(d.selected_tile_ids) ? d.selected_tile_ids : []
          const naturalVivacity = d.natural_vivacity !== false
          const vivacityLevel: 'subtle' | 'natural' | 'lively' =
            d.vivacity_level === 'subtle' || d.vivacity_level === 'lively' ? d.vivacity_level : 'natural'

          const toggleManualTile = (tid: string) => {
            if (selectedTileIds.includes(tid)) {
              patch({ expression_pick_mode: 'manual', selected_tile_ids: selectedTileIds.filter((x) => x !== tid) })
            } else {
              const next = [...selectedTileIds, tid].slice(-2)
              patch({ expression_pick_mode: 'manual', selected_tile_ids: next })
            }
          }

          const handleUploadGridFile = async (file: File) => {
            if (!selectedChar) return
            setUploadingGrid(true)
            try {
              const dataUrl: string = await new Promise((resolve, reject) => {
                const r = new FileReader()
                r.onload = () => resolve(String(r.result || ''))
                r.onerror = () => reject(new Error('读取图片失败'))
                r.readAsDataURL(file)
              })
              const [cStr, rStr] = gridPreset.split('x')
              const cols = Number(cStr) || 4
              const rows = Number(rStr) || 2
              const res = await api.uploadCharacterExpressionGrid(selectedChar.id, {
                data_url: dataUrl,
                cols,
                rows,
                replace: cols * rows > 1,
              })
              await onRefreshCharacters()
              patch({ use_expression_pack: true })
              onToast(`已自动无损切格为 ${res.tiles_count} 张独立单人表情细节图（零分屏缝隙）`)
            } catch (err: any) {
              onToast(err.message || '切格上传失败', true)
            } finally {
              setUploadingGrid(false)
            }
          }

          const handleAnalyzeIdentity = async () => {
            if (!selectedChar) return
            setAnalyzingId(true)
            try {
              const res = await api.analyzeCharacterIdentity(selectedChar.id)
              await onRefreshCharacters()
              if (res.analysis?.identity_desc_en) {
                patch({ identity_desc_override: '' })
              }
              onToast('本地 AI 已提炼该人模的骨相与多表情指纹并永久保存')
            } catch (err: any) {
              onToast(err.message || '提炼骨相指纹失败', true)
            } finally {
              setAnalyzingId(false)
            }
          }

          return (
            <div className="space-y-3">
              <div>
                <label htmlFor="nodeinspector-character" className="block text-xs text-muted-foreground mb-1">基础人模</label>
                <select id="nodeinspector-character"
                  value={d.character_id || defaultCharId}
                  onChange={(e) => {
                    const ch = characters.find((c) => c.id === e.target.value)
                    patch({
                      character_id: e.target.value,
                      layout_type: ch?.layout_type || 'single_portrait',
                      selected_tile_ids: [],
                    })
                  }}
                  className="w-full rounded-lg bg-background border border-border px-2.5 py-2 text-foreground"
                >
                  {characters.map((c) => (
                    <option key={c.id} value={c.id}>
                      {c.name} {c.expression_tiles?.length ? `(${c.expression_tiles.length}格表情包)` : ''}
                    </option>
                  ))}
                </select>
              </div>

              {selectedChar?.preview_url && (
                <img
                  src={selectedChar.preview_url}
                  alt={selectedChar.name}
                  onClick={() => onPreviewImage(selectedChar.preview_url, selectedChar.name)}
                  className="cursor-pointer w-full rounded-lg border border-foreground/20 object-cover max-h-40 bg-black"
                />
              )}

              {/* Natural Vivacity / De-Stiffening Card */}
              <div className="rounded-xl bg-success/15 border border-success/20 p-3 space-y-2">
                <div className="flex items-center justify-between gap-2">
                  <label className="flex items-center gap-2 cursor-pointer select-none">
                    <input
                      type="checkbox"
                      checked={naturalVivacity}
                      onChange={(e) => patch({ natural_vivacity: e.target.checked })}
                      className="accent-foreground"
                    />
                    <span className="text-xs font-semibold text-success">
                      自然微表情
                    </span>
                  </label>

                </div>

                {naturalVivacity && (
                  <div className="grid grid-cols-3 gap-1.5 pt-0.5">
                    {(
                      [
                        ['subtle', '柔和自然'],
                        ['natural', '松弛活人(推荐)'],
                        ['lively', '元气灵动'],
                      ] as const
                    ).map(([lvl, lbl]) => (
                      <button
                        key={lvl}
                        type="button"
                        onClick={() => patch({ vivacity_level: lvl })}
                        className={`cursor-pointer py-1.5 px-1.5 rounded-lg text-[11px] font-medium border transition-colors ${
                          vivacityLevel === lvl
                            ? 'bg-primary text-primary-foreground border-success'
                            : 'bg-background text-foreground border-border hover:border-success/20'
                        }`}
                      >
                        {lbl}
                      </button>
                    ))}
                  </div>
                )}
              </div>

              {/* Multi-Expression Detail Pack (8-Grid Auto-Slicer) */}
              <div className="rounded-xl bg-background border border-foreground/20 p-3 space-y-2.5">
                <div className="flex items-center justify-between gap-2">
                  <div className="flex items-center gap-1.5 text-xs font-semibold text-foreground">
                    <Grid2x2 className="w-3.5 h-3.5 text-foreground" />
                    表情参考图
                  </div>
                  <span className="text-[11px] font-mono text-foreground">{tiles.length} 张</span>
                </div>

                <div className="flex items-center gap-1.5">
                  <select
                    value={gridPreset}
                    onChange={(e) => setGridPreset(e.target.value as any)}
                    className="rounded-lg bg-background border border-border px-2 py-1.5 text-xs text-foreground"
                  >
                    <option value="4x2">4×2 八宫格</option>
                    <option value="3x2">3×2 六宫格</option>
                    <option value="2x2">2×2 四宫格</option>
                    <option value="3x3">3×3 九宫格</option>
                    <option value="1x1">单张追加</option>
                  </select>
                  <button
                    type="button"
                    disabled={uploadingGrid || !selectedChar}
                    onClick={() => exprGridFileRef.current?.click()}
                    className="cursor-pointer flex-1 inline-flex items-center justify-center gap-1.5 rounded-lg bg-primary hover:bg-primary/85 disabled:opacity-50 text-primary-foreground py-1.5 px-2.5 text-xs font-medium"
                  >
                    {uploadingGrid ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : <Upload className="w-3.5 h-3.5" />}
                    上传表情图自动切格
                  </button>
                  <input
                    ref={exprGridFileRef}
                    type="file"
                    accept="image/*"
                    className="hidden"
                    onChange={(e) => {
                      const f = e.target.files?.[0]
                      if (f) handleUploadGridFile(f)
                      e.target.value = ''
                    }}
                  />
                </div>

                {tiles.length > 0 ? (
                  <>
                    <div className="flex items-center justify-between gap-2 text-xs">
                      <label className="flex items-center gap-1.5 cursor-pointer select-none text-foreground">
                        <input
                          type="checkbox"
                          checked={useExprPack}
                          onChange={(e) => patch({ use_expression_pack: e.target.checked })}
                          className="accent-foreground"
                        />
                        直传 Muse 锁动态表情
                      </label>
                      {useExprPack && (
                        <div className="flex items-center gap-1 bg-muted p-0.5 rounded-md border border-border text-[11px]">
                          <button
                            type="button"
                            onClick={() => patch({ expression_pick_mode: 'auto' })}
                            className={`cursor-pointer px-2 py-0.5 rounded ${
                              pickMode === 'auto' ? 'bg-primary text-primary-foreground' : 'text-muted-foreground hover:text-foreground'
                            }`}
                          >
                            自动匹配
                          </button>
                          <button
                            type="button"
                            onClick={() => patch({ expression_pick_mode: 'manual' })}
                            className={`cursor-pointer px-2 py-0.5 rounded ${
                              pickMode === 'manual' ? 'bg-primary text-primary-foreground' : 'text-muted-foreground hover:text-foreground'
                            }`}
                          >
                            手动点选(1-2张)
                          </button>
                        </div>
                      )}
                    </div>

                    <div className="grid grid-cols-4 gap-1.5">
                      {tiles.map((t) => {
                        const selIdx = selectedTileIds.indexOf(t.id)
                        const isPicked = pickMode === 'manual' && selIdx !== -1
                        return (
                          <button
                            key={t.id}
                            type="button"
                            onClick={() => (useExprPack ? toggleManualTile(t.id) : onPreviewImage(t.preview_url, t.label))}
                            title={useExprPack ? `点击设为手动锚点 (${t.label})` : t.label}
                            className={`cursor-pointer relative group rounded-lg overflow-hidden border text-left transition-all ${
                              isPicked
                                ? 'border-info ring-1 ring-info'
                                : 'border-border hover:border-foreground/20'
                            }`}
                          >
                            <img src={t.preview_url} alt={t.label} className="w-full aspect-[4/5] object-cover bg-black" />
                            {isPicked && (
                              <span className="absolute top-1 left-1 px-1 py-0.5 rounded bg-primary text-primary-foreground font-mono text-[11px] font-bold">
                                @Image{selIdx + 2}
                              </span>
                            )}
                            <div className="px-1 py-0.5 bg-black/75 text-[11px] text-white truncate text-center">
                              {t.label}
                            </div>
                          </button>
                        )
                      })}
                    </div>
                    <p className="text-[11px] text-muted-foreground leading-relaxed">
                      {pickMode === 'auto'
                        ? '自动匹配 2 张表情图。'
                        : '手动选择 1–2 张表情图。'}
                    </p>
                  </>
                ) : (
                  <p className="text-[11px] text-muted-foreground leading-relaxed">
                    上传八宫格后自动拆分为 8 张单人图。
                  </p>
                )}
              </div>

              <div>
                <label htmlFor="nodeinspector-layout" className="block text-xs text-muted-foreground mb-1">构图防拼图模式</label>
                <select id="nodeinspector-layout"
                  value={d.layout_type || selectedChar?.layout_type || 'single_portrait'}
                  onChange={(e) => patch({ layout_type: e.target.value })}
                  className="w-full rounded-lg bg-background border border-border px-2.5 py-2 text-foreground"
                >
                  <option value="single_portrait">单人正面照</option>
                  <option value="four_panel">四视图</option>
                </select>
              </div>

              <div className="space-y-1.5">
                <div className="flex items-center justify-between gap-2">
                  <label htmlFor="nodeinspector-identity" className="text-xs text-muted-foreground">五官与表情特征</label>
                  <button
                    type="button"
                    disabled={analyzingId || !selectedChar}
                    onClick={handleAnalyzeIdentity}
                    className="cursor-pointer inline-flex items-center gap-1 text-[11px] px-2 py-1 rounded-md bg-foreground/8 hover:bg-foreground/15 text-foreground border border-foreground/20 disabled:opacity-50"
                  >
                    {analyzingId ? <Loader2 className="w-3 h-3 animate-spin" /> : <Sparkles className="w-3 h-3" />}
                    AI 提炼指纹
                  </button>
                </div>
                {selectedChar?.identity_summary_zh && (
                  <div className="rounded-lg bg-foreground/15 border border-foreground/20 px-2.5 py-1.5 text-[11px] text-foreground leading-relaxed">
                    {selectedChar.identity_summary_zh}
                  </div>
                )}
                <textarea id="nodeinspector-identity"
                  rows={4}
                  value={d.identity_desc_override || ''}
                  placeholder={selectedChar?.identity_desc || '锁定脸型、五官比例、牙齿、笑脸与微表情...'}
                  onChange={(e) => patch({ identity_desc_override: e.target.value })}
                  className="w-full rounded-lg bg-background border border-border px-2.5 py-2 text-foreground focus:outline-none focus:border-foreground text-xs"
                />
              </div>
            </div>
          )
        })()}

        {/* 4. style_transform */}
        {ntype === 'style_transform' && (
          <div className="space-y-3">
            <div>
              <label htmlFor="nodeinspector-style-mode" className="block text-xs text-muted-foreground mb-1">生成模式（同步模板与连线）</label>
              <select id="nodeinspector-style-mode"
                value={d.generation_mode || 'exact_replica'}
                onChange={(e) => {
                  const nextMode = e.target.value === 'similar_type' ? 'similar_type' : 'exact_replica'
                  patch({ generation_mode: nextMode })
                  onSyncGenerationMode(nextMode)
                }}
                className="w-full rounded-lg bg-background border border-border px-2.5 py-2 text-foreground"
              >
                <option value="exact_replica">动作复刻</option>
                <option value="similar_type">同类二创</option>
              </select>
              {promptTemplates && (
                <details className="disclosure">
                  <summary><SlidersHorizontal />模式说明</summary>
                  <p>{d.generation_mode === 'similar_type' ? '仅上传人模图' : '上传原视频和人模图'}</p>
                  <p>{promptTemplates[d.generation_mode === 'similar_type' ? 'similar_type' : 'exact_replica'].anti_similarity_strategy}</p>
                </details>
              )}
            </div>

            <div className="grid grid-cols-2 gap-2">
              <div>
                <label htmlFor="nodeinspector-style-duration" className="block text-xs text-muted-foreground mb-1">目标时长 (4-30s)</label>
                <input id="nodeinspector-style-duration"
                  type="number"
                  min={4}
                  max={30}
                  value={d.duration ?? 10}
                  onChange={(e) => patch({ duration: Number(e.target.value) || 10 })}
                  className="w-full rounded-lg bg-background border border-border px-2.5 py-2 text-foreground"
                />
              </div>
              <div>
                <label htmlFor="nodeinspector-style-ratio" className="block text-xs text-muted-foreground mb-1">画幅比例</label>
                <select id="nodeinspector-style-ratio"
                  value={d.aspect_ratio || '9:16'}
                  onChange={(e) => patch({ aspect_ratio: e.target.value })}
                  className="w-full rounded-lg bg-background border border-border px-2.5 py-2 text-foreground"
                >
                  <option value="9:16">9:16 竖屏</option>
                  <option value="16:9">16:9 横屏</option>
                  <option value="3:4">3:4 竖版</option>
                  <option value="1:1">1:1 方形</option>
                </select>
              </div>
            </div>

            {/* AI 审美与防查重透明化视图：先看清 AI 选了什么和用了什么提示词，再按需展开素材库替换 */}
            {(() => {
              const isSimilar = d.generation_mode === 'similar_type'
              const isFaceOnly = !isSimilar && d.face_only !== false
              const effectiveTab: 'outfits' | 'backgrounds' | 'makeups' | 'expressions' | 'actions' =
                !isSimilar && (styleTab === 'expressions' || styleTab === 'actions') ? 'outfits' : styleTab

              const outfits = stylePresets.outfits || []
              const bgs = stylePresets.backgrounds || []
              const makeups = stylePresets.makeups || []
              const exprs = stylePresets.expressions || []
              const acts = stylePresets.actions || []

              type PresetItem = (typeof outfits)[number]
              const norm = (s: unknown) => String(s || '').trim().replace(/\s+/g, ' ')
              const isViralPreset = (item?: PresetItem | null) =>
                !!item && (item.source_type === 'douyin_viral' || String(item.id || '').startsWith('viral_'))

              // 单选维度溯源（优先 preset_id，兼容旧工作流按实际 prompt 精确反查）
              const resolveSingle = (
                list: PresetItem[],
                presetId: unknown,
                promptVal: unknown,
                labelVal: unknown,
                sourceVal: unknown,
                galleryRefLabel?: unknown,
                galleryThumbUrl?: unknown,
              ) => {
                const promptText = String(promptVal || '').trim()
                const pid = String(presetId || '').trim()
                const explicitSrc = String(sourceVal || '').trim()
                const matched =
                  (pid ? list.find((x) => x.id === pid) : undefined) ||
                  (promptText ? list.find((x) => norm(x.prompt) === norm(promptText)) : undefined)

                let sourceKind: 'gallery_ref' | 'viral_extract' | 'preset' | 'custom' | 'empty' = 'empty'
                if (explicitSrc === 'gallery_ref' || (!matched && (galleryRefLabel || galleryThumbUrl))) {
                  sourceKind = 'gallery_ref'
                } else if (matched) {
                  sourceKind = isViralPreset(matched) ? 'viral_extract' : 'preset'
                } else if (promptText) {
                  sourceKind = 'custom'
                }

                const title =
                  sourceKind === 'gallery_ref'
                    ? String(galleryRefLabel || labelVal || '图库参考图')
                    : matched
                      ? matched.name
                      : String(labelVal || (promptText ? '自定义提示词' : '未配置'))

                return {
                  sourceKind,
                  matched,
                  matchedId: matched?.id || '',
                  title,
                  tag: matched?.tag || '',
                  prompt: promptText,
                  refImageUrl: String(galleryThumbUrl || matched?.ref_image_url || '').trim(),
                }
              }

              // 多选维度溯源（表情/动作：优先 ID 数组，旧工作流按子串匹配反查）
              const resolveMulti = (
                list: PresetItem[],
                presetIdsVal: unknown,
                promptVal: unknown,
                labelVal: unknown,
              ) => {
                const promptText = String(promptVal || '').trim()
                const rawIds: string[] = Array.isArray(presetIdsVal) ? presetIdsVal.map(String).filter(Boolean) : []
                let matchedItems = rawIds.map((id) => list.find((x) => x.id === id)).filter(Boolean) as PresetItem[]
                if (!matchedItems.length && promptText) {
                  const pNorm = norm(promptText)
                  matchedItems = list.filter((x) => {
                    const xp = norm(x.prompt)
                    return xp.length >= 12 && pNorm.includes(xp)
                  })
                }
                let sourceKind: 'viral_extract' | 'preset' | 'custom' | 'empty' = 'empty'
                if (matchedItems.length > 0) {
                  sourceKind = matchedItems.some((x) => isViralPreset(x)) ? 'viral_extract' : 'preset'
                } else if (promptText) {
                  sourceKind = 'custom'
                }
                const title =
                  matchedItems.length > 0
                    ? matchedItems.map((x) => x.tag || x.name).join(' + ')
                    : String(labelVal || (promptText ? '自定义提示词' : '未配置'))
                return {
                  sourceKind,
                  matchedItems,
                  matchedIds: matchedItems.map((x) => x.id),
                  title,
                  tag: matchedItems.length > 1 ? `${matchedItems.length}项组合` : (matchedItems[0]?.tag || ''),
                  prompt: promptText,
                  refImageUrl: '',
                }
              }

              const outfitInfo = resolveSingle(
                outfits,
                d.outfit_preset_id,
                d.outfit,
                d.outfit_label,
                d.outfit_source,
                d.costume_ref_label,
                d.costume_thumb_url,
              )
              const bgInfo = resolveSingle(bgs, d.background_preset_id, d.background, d.background_label, d.background_source)
              const makeupInfo = resolveSingle(makeups, d.makeup_preset_id, d.makeup, d.makeup_label, d.makeup_source)
              const exprInfo = resolveMulti(exprs, d.expression_preset_ids, d.expression, d.expression_label)
              const actionInfo = resolveMulti(acts, d.action_preset_ids, d.action, d.action_label)

              const exprIds: string[] = exprInfo.matchedIds
              const actIds: string[] = actionInfo.matchedIds

              const renderSourceBadge = (kind: string) => {
                if (kind === 'gallery_ref') {
                  return (
                    <span className="px-1.5 py-0.5 rounded bg-warning/15 text-warning border border-warning/30 text-[10px] font-medium shrink-0">
                      图库参考图
                    </span>
                  )
                }
                if (kind === 'viral_extract') {
                  return (
                    <span className="px-1.5 py-0.5 rounded bg-success/15 text-success border border-success/30 text-[10px] font-medium shrink-0">
                      抖音爆款提炼
                    </span>
                  )
                }
                if (kind === 'preset') {
                  return (
                    <span className="px-1.5 py-0.5 rounded bg-info/15 text-info border border-info/30 text-[10px] font-medium shrink-0">
                      内置库
                    </span>
                  )
                }
                if (kind === 'custom') {
                  return (
                    <span className="px-1.5 py-0.5 rounded bg-foreground/10 text-foreground border border-foreground/20 text-[10px] font-medium shrink-0">
                      AI / 自定义词
                    </span>
                  )
                }
                return (
                  <span className="px-1.5 py-0.5 rounded bg-muted text-muted-foreground border border-border text-[10px] shrink-0">
                    未设置
                  </span>
                )
              }

              const hasAiCard = Boolean(
                d.ai_built || d.ai_rationale_zh || d.ai_video_breakdown_zh || d.source_user_request,
              )
              const aiDecisionCard = hasAiCard ? (
                <div className="rounded-xl bg-warning/5 border border-warning/25 p-3 space-y-2 text-xs">
                  <div className="flex items-center justify-between gap-2">
                    <span className="font-semibold text-warning inline-flex items-center gap-1.5">
                      <Sparkles className="w-3.5 h-3.5" />
                      AI 审美与防查重决策
                    </span>
                    <span className="px-1.5 py-0.5 rounded bg-background border border-warning/20 text-[10px] text-muted-foreground">
                      {d.ai_picked ? `AI 引擎 · ${String(d.ai_cli_used || 'CLI').toUpperCase()}` : 'AI 规则编排'}
                    </span>
                  </div>
                  {d.source_user_request && (
                    <div className="text-[11px] text-muted-foreground">
                      <span className="font-medium text-foreground">原始需求：</span>
                      <span>{d.source_user_request}</span>
                    </div>
                  )}
                  {d.ai_video_breakdown_zh && (
                    <div className="rounded-lg bg-background/80 border border-border/70 p-2 text-[11px] text-foreground leading-relaxed">
                      <div className="text-[10px] font-semibold text-info mb-0.5">视频审美拆解</div>
                      <div>{d.ai_video_breakdown_zh}</div>
                    </div>
                  )}
                  {d.ai_rationale_zh && (
                    <div className="text-[11px] text-foreground/90 leading-relaxed whitespace-pre-wrap">
                      {d.ai_rationale_zh}
                    </div>
                  )}
                </div>
              ) : null

              const pickRandom = () => {
                const rand = <T,>(arr: T[]) => arr[Math.floor(Math.random() * arr.length)]
                const o = rand(outfits)
                const b = rand(bgs)
                const m = rand(makeups)
                const e1 = rand(exprs)
                const a1 = rand(acts)
                const a2 = acts.length > 1 ? rand(acts.filter((x) => x.id !== a1?.id)) : null
                const pickedActs = [a1, a2].filter(Boolean) as typeof acts
                patch({
                  ...(o
                    ? {
                        outfit_preset_id: o.id,
                        outfit: o.prompt || '',
                        outfit_label: o.name,
                        outfit_source: isViralPreset(o) ? 'viral_extract' : 'preset',
                        costume_ref_path: '',
                        costume_ref_rel: '',
                        costume_ref_label: '',
                        costume_thumb_url: '',
                      }
                    : {}),
                  ...(b
                    ? {
                        background_preset_id: b.id,
                        background: b.prompt || '',
                        background_label: b.name,
                        background_source: isViralPreset(b) ? 'viral_extract' : 'preset',
                      }
                    : {}),
                  ...(m
                    ? {
                        makeup_preset_id: m.id,
                        makeup: m.prompt || '',
                        makeup_label: m.name,
                        makeup_source: isViralPreset(m) ? 'viral_extract' : 'preset',
                      }
                    : {}),
                  ...(isSimilar && e1
                    ? {
                        expression_preset_ids: [e1.id],
                        expression: e1.prompt || '',
                        expression_label: e1.tag || e1.name,
                        expression_source: isViralPreset(e1) ? 'viral_extract' : 'preset',
                      }
                    : {}),
                  ...(isSimilar && pickedActs.length
                    ? {
                        action_preset_ids: pickedActs.map((x) => x.id),
                        action: pickedActs.map((x) => x.prompt || '').join(' '),
                        action_label: pickedActs.map((x) => x.tag || x.name).join(' + '),
                        action_source: pickedActs.some((x) => isViralPreset(x)) ? 'viral_extract' : 'preset',
                      }
                    : {}),
                })
              }

              const toggleMulti = (kind: 'expressions' | 'actions', itemId: string) => {
                const list = kind === 'expressions' ? exprs : acts
                const cur = kind === 'expressions' ? exprIds : actIds
                const exists = cur.includes(itemId)
                const nextIds = exists ? cur.filter((x) => x !== itemId) : [...cur.slice(-2), itemId]
                const picked = nextIds.map((id) => list.find((x) => x.id === id)).filter(Boolean) as typeof list
                const src = picked.some((x) => isViralPreset(x)) ? 'viral_extract' : picked.length ? 'preset' : ''
                if (kind === 'expressions') {
                  patch({
                    expression_preset_ids: nextIds,
                    expression: picked.map((x) => x.prompt || '').join(' '),
                    expression_label: picked.map((x) => x.tag || x.name).join(' + '),
                    expression_source: src,
                  })
                } else {
                  patch({
                    action_preset_ids: nextIds,
                    action: picked.map((x) => x.prompt || '').join(' '),
                    action_label: picked.map((x) => x.tag || x.name).join(' + '),
                    action_source: src,
                  })
                }
              }

              const openPickerFor = (tab: 'outfits' | 'backgrounds' | 'makeups' | 'expressions' | 'actions') => {
                setStyleTab(tab)
                setStylePickerOpen(true)
              }

              if (!isSimilar && isFaceOnly) {
                return (
                  <div className="space-y-2.5 pt-1">
                    {aiDecisionCard}
                    <div className="rounded-xl bg-background border border-border p-3 space-y-2">
                      <div className="flex items-center justify-between gap-2">
                        <span className="text-xs font-semibold text-foreground">当前策略：纯净换脸复刻（未换装）</span>
                        <span className="px-1.5 py-0.5 rounded bg-success/10 text-success text-[11px] font-medium">
                          仅换脸
                        </span>
                      </div>
                      <p className="text-xs text-muted-foreground leading-relaxed">
                        100% 保留原视频的服装、背景、光影与逐拍舞蹈动作，仅替换为您的基础人模五官与自然微表情，并清除原片文字水印。
                      </p>
                      {d.choreography_note && (
                        <div className="rounded-lg bg-muted/60 border border-border px-2.5 py-1.5 text-[11px] text-foreground">
                          <span className="text-muted-foreground">AI 补充方向：</span>
                          {d.choreography_note}
                        </div>
                      )}
                      <label className="flex items-center gap-2 pt-1 cursor-pointer text-xs text-muted-foreground hover:text-foreground">
                        <input
                          type="checkbox"
                          checked={false}
                          onChange={() => patch({ face_only: false })}
                        />
                        <span>开启防平台查重：同时替换原片服装 / 背景 / 妆容</span>
                      </label>
                    </div>
                  </div>
                )
              }

              const curList =
                effectiveTab === 'outfits'
                  ? outfits
                  : effectiveTab === 'backgrounds'
                    ? bgs
                    : effectiveTab === 'makeups'
                      ? makeups
                      : effectiveTab === 'expressions'
                        ? exprs
                        : acts

              const tabs = isSimilar
                ? ([
                    ['outfits', '服装', outfits.length],
                    ['backgrounds', '背景', bgs.length],
                    ['makeups', '妆容', makeups.length],
                    ['expressions', '表情', exprs.length],
                    ['actions', '动作', acts.length],
                  ] as const)
                : ([
                    ['outfits', '服装', outfits.length],
                    ['backgrounds', '背景', bgs.length],
                    ['makeups', '妆容', makeups.length],
                  ] as const)

              const dimCards: Array<{
                key: 'outfits' | 'backgrounds' | 'makeups' | 'expressions' | 'actions'
                label: string
                icon: React.ReactNode
                info: {
                  sourceKind: string
                  title: string
                  tag: string
                  prompt: string
                  refImageUrl: string
                }
                onPromptChange: (val: string) => void
              }> = [
                {
                  key: 'outfits',
                  label: '服装穿搭',
                  icon: <Shirt className="w-3.5 h-3.5 text-warning shrink-0" />,
                  info: outfitInfo,
                  onPromptChange: (val) =>
                    patch({
                      outfit: val,
                      outfit_preset_id: '',
                      outfit_source: val.trim() ? 'custom' : '',
                      outfit_label: val.trim() ? '自定义穿搭' : '',
                    }),
                },
                {
                  key: 'backgrounds',
                  label: '背景与光线',
                  icon: <Image className="w-3.5 h-3.5 text-info shrink-0" />,
                  info: bgInfo,
                  onPromptChange: (val) =>
                    patch({
                      background: val,
                      background_preset_id: '',
                      background_source: val.trim() ? 'custom' : '',
                      background_label: val.trim() ? '自定义背景' : '',
                    }),
                },
                {
                  key: 'makeups',
                  label: '妆容气质',
                  icon: <Brush className="w-3.5 h-3.5 text-danger shrink-0" />,
                  info: makeupInfo,
                  onPromptChange: (val) =>
                    patch({
                      makeup: val,
                      makeup_preset_id: '',
                      makeup_source: val.trim() ? 'custom' : '',
                      makeup_label: val.trim() ? '自定义妆容' : '',
                    }),
                },
                ...(isSimilar
                  ? [
                      {
                        key: 'expressions' as const,
                        label: '表情状态',
                        icon: <Smile className="w-3.5 h-3.5 text-foreground shrink-0" />,
                        info: exprInfo,
                        onPromptChange: (val: string) =>
                          patch({
                            expression: val,
                            expression_preset_ids: [],
                            expression_source: val.trim() ? 'custom' : '',
                            expression_label: val.trim() ? '自定义表情' : '',
                          }),
                      },
                      {
                        key: 'actions' as const,
                        label: '动作编排',
                        icon: <PersonStanding className="w-3.5 h-3.5 text-info shrink-0" />,
                        info: actionInfo,
                        onPromptChange: (val: string) =>
                          patch({
                            action: val,
                            action_preset_ids: [],
                            action_source: val.trim() ? 'custom' : '',
                            action_label: val.trim() ? '自定义动作' : '',
                          }),
                      },
                    ]
                  : []),
              ]

              const hasCostumeRef = Boolean(d.costume_thumb_url || d.costume_ref_label || d.costume_ref_path)
              const hasPoseRef = Boolean(isSimilar && (d.pose_thumb_url || d.pose_ref_label || d.pose_ref_path))

              return (
                <div className="space-y-2.5 pt-1">
                  {aiDecisionCard}

                  {!isSimilar && (
                    <div className="rounded-xl bg-background border border-border px-3 py-2 flex items-center justify-between gap-2 text-xs">
                      <span className="text-muted-foreground">已开启防查重换装（动作仍严格跟随原片）</span>
                      <button
                        type="button"
                        onClick={() => patch({ face_only: true })}
                        className="cursor-pointer text-info hover:underline shrink-0"
                      >
                        切回仅换脸
                      </button>
                    </div>
                  )}

                  {/* AI 选中的视觉参考图（图库服装图 / 姿势图） */}
                  {(hasCostumeRef || hasPoseRef) && (
                    <div className="rounded-xl bg-background border border-warning/30 p-2.5 space-y-2">
                      <div className="text-[11px] font-semibold text-foreground">AI 选中的图库参考图（直接喂给生图/生视频模型）</div>
                      <div className="grid grid-cols-2 gap-2">
                        {hasCostumeRef && (
                          <div className="rounded-lg border border-border bg-card p-1.5 space-y-1">
                            {d.costume_thumb_url ? (
                              <button
                                type="button"
                                onClick={() => onPreviewImage(d.costume_thumb_url, `服装参考图 · ${d.costume_ref_label || ''}`)}
                                className="cursor-pointer block w-full aspect-[3/4] rounded overflow-hidden bg-muted"
                              >
                                <img
                                  src={d.costume_thumb_url}
                                  alt={d.costume_ref_label || '服装参考图'}
                                  className="w-full h-full object-cover"
                                />
                              </button>
                            ) : (
                              <div className="w-full aspect-[3/4] rounded bg-muted flex items-center justify-center text-[11px] text-muted-foreground">
                                无预览图
                              </div>
                            )}
                            <div className="flex items-center justify-between gap-1 text-[11px]">
                              <span className="truncate font-medium text-foreground" title={d.costume_ref_label || '服装参考图'}>
                                服装：{d.costume_ref_label || '已绑定'}
                              </span>
                              <button
                                type="button"
                                title="移除服装参考图"
                                onClick={() =>
                                  patch({
                                    costume_ref_path: '',
                                    costume_ref_rel: '',
                                    costume_ref_label: '',
                                    costume_thumb_url: '',
                                    outfit_source: outfitInfo.matched ? (isViralPreset(outfitInfo.matched) ? 'viral_extract' : 'preset') : (d.outfit ? 'custom' : ''),
                                  })
                                }
                                className="cursor-pointer text-muted-foreground hover:text-danger shrink-0"
                              >
                                <X className="w-3.5 h-3.5" />
                              </button>
                            </div>
                          </div>
                        )}
                        {hasPoseRef && (
                          <div className="rounded-lg border border-border bg-card p-1.5 space-y-1">
                            {d.pose_thumb_url ? (
                              <button
                                type="button"
                                onClick={() => onPreviewImage(d.pose_thumb_url, `姿势参考图 · ${d.pose_ref_label || ''}`)}
                                className="cursor-pointer block w-full aspect-[3/4] rounded overflow-hidden bg-muted"
                              >
                                <img
                                  src={d.pose_thumb_url}
                                  alt={d.pose_ref_label || '姿势参考图'}
                                  className="w-full h-full object-cover"
                                />
                              </button>
                            ) : (
                              <div className="w-full aspect-[3/4] rounded bg-muted flex items-center justify-center text-[11px] text-muted-foreground">
                                无预览图
                              </div>
                            )}
                            <div className="flex items-center justify-between gap-1 text-[11px]">
                              <span className="truncate font-medium text-foreground" title={d.pose_ref_label || '姿势参考图'}>
                                姿势：{d.pose_ref_label || '已绑定'}
                              </span>
                              <button
                                type="button"
                                title="移除姿势参考图"
                                onClick={() =>
                                  patch({
                                    pose_ref_path: '',
                                    pose_ref_rel: '',
                                    pose_ref_label: '',
                                    pose_thumb_url: '',
                                  })
                                }
                                className="cursor-pointer text-muted-foreground hover:text-danger shrink-0"
                              >
                                <X className="w-3.5 h-3.5" />
                              </button>
                            </div>
                          </div>
                        )}
                      </div>
                    </div>
                  )}

                  {/* 当前生效的防查重配置与实际提示词（始终展开，一眼看全） */}
                  <div className="flex items-center justify-between gap-2 pt-0.5">
                    <span className="text-xs font-semibold text-foreground">
                      当前生效配置与实际提示词
                    </span>
                    <button
                      type="button"
                      onClick={pickRandom}
                      className="cursor-pointer inline-flex items-center gap-1 px-2 py-1 rounded-lg bg-warning/8 hover:bg-warning/15 text-warning border border-warning/20 text-[11px] font-medium transition-colors"
                    >
                      <Shuffle className="w-3 h-3" />
                      随机换一套
                    </button>
                  </div>

                  <div className="space-y-2">
                    {dimCards.map((dim) => {
                      const isEditing = editingDim === dim.key
                      return (
                        <div
                          key={dim.key}
                          className="rounded-xl bg-background border border-border p-2.5 space-y-1.5"
                        >
                          <div className="flex items-center justify-between gap-1.5">
                            <div className="flex items-center gap-1.5 min-w-0">
                              {dim.icon}
                              <span className="text-xs font-semibold text-foreground shrink-0">{dim.label}</span>
                              {renderSourceBadge(dim.info.sourceKind)}
                            </div>
                            <div className="flex items-center gap-1 shrink-0">
                              <button
                                type="button"
                                onClick={() => setEditingDim(isEditing ? null : dim.key)}
                                className={`cursor-pointer inline-flex items-center gap-1 px-1.5 py-0.5 rounded border text-[11px] transition-colors ${
                                  isEditing
                                    ? 'bg-info/15 border-info/30 text-info'
                                    : 'bg-card border-border text-muted-foreground hover:text-foreground'
                                }`}
                              >
                                <Pencil className="w-3 h-3" />
                                {isEditing ? '完成' : '编辑词'}
                              </button>
                              <button
                                type="button"
                                onClick={() => openPickerFor(dim.key)}
                                className="cursor-pointer inline-flex items-center gap-1 px-1.5 py-0.5 rounded border border-warning/25 bg-warning/8 hover:bg-warning/15 text-warning text-[11px] transition-colors"
                              >
                                选库替换
                              </button>
                            </div>
                          </div>

                          <div className="flex items-start gap-2">
                            {dim.info.refImageUrl && (
                              <button
                                type="button"
                                onClick={() => onPreviewImage(dim.info.refImageUrl, `${dim.label}参考图 · ${dim.info.title}`)}
                                className="cursor-pointer w-10 h-12 rounded-md overflow-hidden border border-border bg-muted shrink-0"
                              >
                                <img src={dim.info.refImageUrl} alt={dim.info.title} className="w-full h-full object-cover" />
                              </button>
                            )}
                            <div className="min-w-0 flex-1 space-y-1">
                              <div className="flex items-center gap-1.5 flex-wrap text-xs">
                                {dim.info.tag && (
                                  <span className="px-1.5 py-0.5 rounded bg-card border border-border text-[10px] text-muted-foreground">
                                    {dim.info.tag}
                                  </span>
                                )}
                                <span className="font-medium text-foreground break-words">{dim.info.title}</span>
                              </div>
                              {isEditing ? (
                                <textarea
                                  rows={3}
                                  value={dim.info.prompt}
                                  placeholder={`直接输入${dim.label}英文或中文提示词`}
                                  onChange={(e) => dim.onPromptChange(e.target.value)}
                                  className="w-full rounded-lg bg-muted border border-info/40 px-2 py-1.5 text-[11px] font-mono text-foreground leading-relaxed"
                                />
                              ) : dim.info.prompt ? (
                                <div className="rounded-lg bg-muted/60 border border-border/60 px-2 py-1.5 text-[11px] font-mono text-foreground/85 leading-relaxed break-words max-h-24 overflow-y-auto">
                                  {dim.info.prompt}
                                </div>
                              ) : (
                                <div className="text-[11px] text-muted-foreground">
                                  暂无提示词，可点右上角「编辑词」或「选库替换」
                                </div>
                              )}
                            </div>
                          </div>
                        </div>
                      )
                    })}
                  </div>

                  {/* 动态表情动作库连招（去僵时间轴） */}
                  {isSimilar && (
                    <div className="rounded-xl bg-background border border-info/30 p-2.5 space-y-2 text-xs">
                      <div className="flex items-center justify-between gap-2">
                        <span className="font-semibold text-foreground inline-flex items-center gap-1.5">
                          <Smile className="w-3.5 h-3.5 text-info" />
                          表情动作库连招（去僵时间轴）
                        </span>
                        {(d.motion_ids?.length || 0) > 0 && (
                          <button
                            type="button"
                            onClick={() => patch({ motion_ids: [] })}
                            className="cursor-pointer text-[11px] text-muted-foreground hover:text-danger"
                          >
                            清空
                          </button>
                        )}
                      </div>
                      {Array.isArray(d.motion_ids) && d.motion_ids.length > 0 ? (
                        <div className="flex items-center gap-1 flex-wrap">
                          {(d.motion_ids as string[]).map((mid, idx) => {
                            const found = motionItems.find((x) => x.id === mid)
                            return (
                              <button
                                key={`${mid}-${idx}`}
                                type="button"
                                onClick={() =>
                                  patch({
                                    motion_ids: (d.motion_ids as string[]).filter((_, i) => i !== idx),
                                  })
                                }
                                className="cursor-pointer inline-flex items-center gap-1 px-2 py-0.5 rounded-full bg-info/10 border border-info/30 text-[11px] text-foreground"
                              >
                                <span className="font-mono text-[10px] opacity-70">{idx + 1}.</span>
                                <span>{found?.name || mid}</span>
                                <X className="w-2.5 h-2.5 opacity-70" />
                              </button>
                            )
                          })}
                        </div>
                      ) : (
                        <div className="text-[11px] text-muted-foreground">
                          未选连招（可点下方一键套路，或从抖音爆款库自动提炼驱动动作）
                        </div>
                      )}
                      {motionCombos.length > 0 && (
                        <div className="flex items-center gap-1 flex-wrap pt-0.5">
                          {motionCombos.map((cb) => (
                            <button
                              key={cb.id}
                              type="button"
                              title={cb.description}
                              onClick={() => patch({ motion_ids: cb.motion_ids })}
                              className="cursor-pointer px-2 py-0.5 rounded-md border border-border bg-card hover:bg-muted text-[11px] text-foreground"
                            >
                              {cb.name}
                            </button>
                          ))}
                        </div>
                      )}
                    </div>
                  )}

                  {/* AI 创意方向 / 中文补充说明 */}
                  <div>
                    <label htmlFor="nodeinspector-notes" className="block text-xs text-muted-foreground mb-1">
                      AI 创意方向 / 补充说明
                    </label>
                    <textarea
                      id="nodeinspector-notes"
                      rows={2}
                      placeholder="选填，如慢动作定格、光影氛围补充"
                      value={d.choreography_note || ''}
                      onChange={(e) => patch({ choreography_note: e.target.value })}
                      className="w-full rounded-lg bg-background border border-border px-2.5 py-2 text-foreground text-xs"
                    />
                  </div>

                  {/* 按需展开的素材库替换抽屉（默认收起，不再遮挡当前 AI 配置） */}
                  <div className="rounded-xl border border-border bg-background overflow-hidden">
                    <button
                      type="button"
                      onClick={() => setStylePickerOpen((v) => !v)}
                      className="cursor-pointer w-full px-3 py-2.5 flex items-center justify-between gap-2 text-xs font-medium text-foreground hover:bg-card transition-colors"
                    >
                      <span className="inline-flex items-center gap-1.5">
                        <Library className="w-3.5 h-3.5 text-warning" />
                        从素材库替换（内置库 / 抖音爆款提炼）
                      </span>
                      <span className="inline-flex items-center gap-1 text-[11px] text-muted-foreground">
                        {stylePickerOpen ? '收起' : '按需展开'}
                        {stylePickerOpen ? <ChevronUp className="w-3.5 h-3.5" /> : <ChevronDown className="w-3.5 h-3.5" />}
                      </span>
                    </button>

                    {stylePickerOpen && (
                      <div className="p-2.5 pt-1 border-t border-border space-y-2">
                        <div className={`grid ${isSimilar ? 'grid-cols-5' : 'grid-cols-3'} gap-1 bg-card p-1 rounded-xl border border-border`}>
                          {tabs.map(([k, lbl, cnt]) => (
                            <button
                              key={k}
                              type="button"
                              aria-pressed={effectiveTab === k}
                              title={lbl + ' · ' + cnt}
                              onClick={() => setStyleTab(k)}
                              className={`cursor-pointer py-1.5 rounded-lg text-xs font-medium transition-colors text-center ${
                                effectiveTab === k
                                  ? 'bg-warning/10 text-warning border border-warning/25'
                                  : 'text-muted-foreground hover:text-foreground border border-transparent'
                              }`}
                            >
                              {React.createElement(
                                { outfits: Shirt, backgrounds: Image, makeups: Brush, expressions: Smile, actions: PersonStanding }[k],
                                { className: 'size-3.5 mx-auto mb-0.5' },
                              )}
                              {lbl}
                            </button>
                          ))}
                        </div>

                        {(effectiveTab === 'expressions' || effectiveTab === 'actions') && (
                          <div className="text-[11px] text-muted-foreground flex items-center justify-between">
                            <span>多选组合（最多 3 项，当前已选 {effectiveTab === 'expressions' ? exprIds.length : actIds.length} 项）</span>
                            <button
                              type="button"
                              onClick={() =>
                                effectiveTab === 'expressions'
                                  ? patch({ expression_preset_ids: [], expression: '', expression_label: '', expression_source: '' })
                                  : patch({ action_preset_ids: [], action: '', action_label: '', action_source: '' })
                              }
                              className="cursor-pointer text-muted-foreground hover:text-danger"
                            >
                              清空
                            </button>
                          </div>
                        )}

                        <div className="grid grid-cols-1 gap-1.5 max-h-64 overflow-y-auto pr-0.5">
                          {curList.map((item) => {
                            const active =
                              effectiveTab === 'outfits'
                                ? outfitInfo.matchedId === item.id
                                : effectiveTab === 'backgrounds'
                                  ? bgInfo.matchedId === item.id
                                  : effectiveTab === 'makeups'
                                    ? makeupInfo.matchedId === item.id
                                    : effectiveTab === 'expressions'
                                      ? exprIds.includes(item.id)
                                      : actIds.includes(item.id)
                            const viral = isViralPreset(item)
                            return (
                              <button
                                key={item.id}
                                type="button"
                                onClick={() => {
                                  const src = viral ? 'viral_extract' : 'preset'
                                  if (effectiveTab === 'outfits') {
                                    patch({
                                      outfit_preset_id: item.id,
                                      outfit: item.prompt || '',
                                      outfit_label: item.name,
                                      outfit_source: src,
                                      costume_ref_path: '',
                                      costume_ref_rel: '',
                                      costume_ref_label: '',
                                      costume_thumb_url: '',
                                    })
                                  } else if (effectiveTab === 'backgrounds') {
                                    patch({
                                      background_preset_id: item.id,
                                      background: item.prompt || '',
                                      background_label: item.name,
                                      background_source: src,
                                    })
                                  } else if (effectiveTab === 'makeups') {
                                    patch({
                                      makeup_preset_id: item.id,
                                      makeup: item.prompt || '',
                                      makeup_label: item.name,
                                      makeup_source: src,
                                    })
                                  } else {
                                    toggleMulti(effectiveTab, item.id)
                                  }
                                }}
                                className={`cursor-pointer text-left p-2 rounded-xl border transition-all flex items-start justify-between gap-2 ${
                                  active
                                    ? 'bg-warning/10 border-warning/30 shadow-sm'
                                    : 'bg-card border-border hover:border-muted-foreground/50'
                                }`}
                              >
                                <div className="flex items-start gap-2 min-w-0 flex-1">
                                  {item.ref_image_url && (
                                    <img
                                      src={item.ref_image_url}
                                      alt={item.name}
                                      className="w-9 h-11 rounded object-cover border border-border shrink-0"
                                    />
                                  )}
                                  <div className="min-w-0 flex-1 space-y-0.5">
                                    <div className="flex items-center gap-1 flex-wrap">
                                      {viral && (
                                        <span className="px-1.5 py-0.5 rounded bg-success/15 text-success text-[10px] font-medium shrink-0">
                                          爆款提炼
                                        </span>
                                      )}
                                      {item.verification?.status === 'passed' && (
                                        <span className="px-1 py-0.5 rounded bg-success/10 text-success text-[10px] shrink-0">
                                          已验证
                                        </span>
                                      )}
                                      {item.tag && (
                                        <span
                                          className={`px-1.5 py-0.5 rounded text-[10px] font-medium shrink-0 ${
                                            active ? 'bg-warning/20 text-warning' : 'bg-background text-info'
                                          }`}
                                        >
                                          {item.tag}
                                        </span>
                                      )}
                                      <span className="text-xs font-medium text-foreground leading-snug">{item.name}</span>
                                    </div>
                                    {item.prompt && (
                                      <p className="text-[10px] font-mono text-muted-foreground line-clamp-2 break-words">
                                        {item.prompt}
                                      </p>
                                    )}
                                  </div>
                                </div>
                                {active && <CheckCircle2 className="w-4 h-4 text-warning shrink-0 mt-0.5" />}
                              </button>
                            )
                          })}
                        </div>
                      </div>
                    )}
                  </div>
                </div>
              )
            })()}
          </div>
        )}

        {/* 5. cli_prompt */}
        {ntype === 'cli_prompt' && (() => {
          const curMode: 'exact_replica' | 'similar_type' =
            d.generation_mode === 'similar_type' ? 'similar_type' : 'exact_replica'
          const specInfo = promptTemplates?.[curMode]
          const effectiveTpl = String(d.system_prompt_template || specInfo?.template || '')
          return (
            <div className="space-y-3">
              <div className="space-y-2">
                {specInfo && (
                  <details className="disclosure">
                    <summary><SlidersHorizontal />模式与验收规则</summary>
                    <div>
                      <span className="text-muted-foreground">上传素材：</span>
                      {specInfo.upload_video ? '原视频 @Video1 + 基础人模 @Image1' : '仅基础人模 @Image1（严禁引用 @Video1）'}
                    </div>
                    <div>
                      <span className="text-muted-foreground">编舞策略：</span>
                      {specInfo.choreography_strategy}
                    </div>
                    <div>
                      <span className="text-muted-foreground">防相似策略：</span>
                      {specInfo.anti_similarity_strategy}
                    </div>
                    <div>
                      <span className="text-muted-foreground">QA-4 标准：</span>
                      {specInfo.qa4_rule}
                    </div>
                  </details>
                )}
                <div className="grid grid-cols-2 gap-1.5 pt-1">
                  <button
                    type="button"
                    aria-pressed={curMode === 'exact_replica'} onClick={() => onSyncGenerationMode('exact_replica')}
                    className={`cursor-pointer py-1.5 px-2 rounded-lg text-xs font-medium border transition-colors ${
                      curMode === 'exact_replica'
                        ? 'bg-primary text-primary-foreground border-info'
                        : 'bg-card text-foreground border-border hover:border-info/20'
                    }`}
                  >
                    动作复刻
                  </button>
                  <button
                    type="button"
                    aria-pressed={curMode === 'similar_type'} onClick={() => onSyncGenerationMode('similar_type')}
                    className={`cursor-pointer py-1.5 px-2 rounded-lg text-xs font-medium border transition-colors ${
                      curMode === 'similar_type'
                        ? 'bg-primary text-primary-foreground border-success'
                        : 'bg-card text-foreground border-border hover:border-success/20'
                    }`}
                  >
                    同类二创
                  </button>
                </div>
              </div>

              <div>
                <label htmlFor="nodeinspector-engine" className="block text-xs text-muted-foreground mb-1">提示词生成方式</label>
                <select id="nodeinspector-engine"
                  value={d.engine || 'cli'}
                  onChange={(e) => patch({ engine: e.target.value })}
                  className="w-full rounded-lg bg-background border border-border px-2.5 py-2 text-foreground"
                >
                  <option value="cli">本地 CLI</option>
                  <option value="rule_fallback">离线规则</option>
                  <option value="manual">手动输入</option>
                </select>
              </div>
              {(d.engine || 'cli') === 'cli' && (
                <>
                  <div>
                    <label htmlFor="nodeinspector-provider" className="block text-xs text-muted-foreground mb-1">本地 CLI 工具</label>
                    <select id="nodeinspector-provider"
                      value={d.cli_provider || 'agy'}
                      onChange={(e) => patch({ cli_provider: e.target.value, model: '' })}
                      className="w-full rounded-lg bg-background border border-border px-2.5 py-2 text-foreground"
                    >
                      {clis.map((c) => (
                        <option key={c.id} value={c.id}>
                          {c.label} {c.installed ? `(已就绪 ${c.version})` : '(未安装)'}
                        </option>
                      ))}
                      <option value="custom">自定义本地 CLI 命令</option>
                    </select>
                  </div>
                  <div>
                    <label htmlFor="nodeinspector-model" className="block text-xs text-muted-foreground mb-1">模型</label>
                    <select id="nodeinspector-model"
                      value={d.model || ''}
                      onChange={(e) => patch({ model: e.target.value })}
                      className="w-full rounded-lg bg-background border border-border px-2.5 py-2 text-foreground"
                    >
                      <option value="">跟随该 Agent 默认模型</option>
                      {providerModelOptions.map((m) => (
                        <option key={m.id} value={m.id}>
                          {m.label} ({m.id})
                        </option>
                      ))}
                    </select>
                  </div>
                  {d.cli_provider === 'custom' && (
                    <div className="space-y-2">
                      <input
                        type="text"
                        placeholder="可执行路径，如 C:\tools\my-cli.exe"
                        value={d.cli_bin || ''}
                        onChange={(e) => patch({ cli_bin: e.target.value })}
                        className="w-full rounded-lg bg-background border border-border px-2.5 py-2 text-foreground"
                      />
                      <input
                        type="text"
                        placeholder="参数模板，如 -p {prompt_file} --model {model}"
                        value={d.custom_args_template || ''}
                        onChange={(e) => patch({ custom_args_template: e.target.value })}
                        className="w-full rounded-lg bg-background border border-border px-2.5 py-2 text-foreground font-mono text-xs"
                      />
                    </div>
                  )}

                  <details className="disclosure">
                    <summary><FileText />系统提示词模板</summary>
                  <div className="space-y-1.5 pt-1">
                    <div className="flex items-center justify-between gap-2">
                      <label htmlFor="nodeinspector-template" className="text-xs font-semibold text-foreground">
                        模板内容
                      </label>
                      {specInfo && (
                        <button
                          type="button"
                          onClick={() => patch({ system_prompt_template: specInfo.template })}
                          className="cursor-pointer shrink-0 text-[11px] text-info hover:underline"
                        >
                          恢复默认
                        </button>
                      )}
                    </div>
                    <textarea id="nodeinspector-template"
                      rows={12}
                      aria-label="系统提示词模板" value={effectiveTpl}
                      onChange={(e) => patch({ system_prompt_template: e.target.value })}
                      className="w-full rounded-lg bg-muted border border-foreground/20 px-2.5 py-2 text-foreground font-mono text-xs leading-relaxed focus:outline-none focus:border-foreground"
                    />
                    <div className="text-[11px] text-muted-foreground leading-relaxed font-mono">
                      可用变量：{'{outfit}'} {'{background}'} {'{makeup}'} {'{expression}'} {'{action}'} {'{expression_ref_lock}'} {'{natural_vivacity_rule}'} {'{duration}'} {'{aspect_ratio}'} {'{extra_user_note}'} {'{pitfall_lines}'}
                    </div>
                  </div>
                  </details>
                </>
              )}
              {d.engine === 'manual' && (
                <div>
                  <label htmlFor="nodeinspector-manual" className="block text-xs text-muted-foreground mb-1">手动提示词</label>
                  <textarea id="nodeinspector-manual"
                    rows={12}
                    value={d.manual_prompt || ''}
                    onChange={(e) => patch({ manual_prompt: e.target.value })}
                    className="w-full rounded-lg bg-background border border-border px-2.5 py-2 text-foreground font-mono text-xs leading-relaxed"
                  />
                </div>
              )}
              <label className="flex items-center gap-2 cursor-pointer select-none pt-1">
                <input
                  type="checkbox"
                  checked={d.enforce_preflight !== false}
                  onChange={(e) => patch({ enforce_preflight: e.target.checked })}
                  className="accent-foreground"
                />
                <span className="text-foreground">提示词预检</span>
              </label>
            </div>
          )
        })()}

        {/* 6. muse_generate */}
        {ntype === 'muse_generate' && (
          <div className="space-y-3">
            <VideoSettings
              model={d.video_model}
              resolution={d.video_resolution}
              change={(video_model, video_resolution) =>
                patch({
                  video_model,
                  video_resolution,
                  label: video_model === OMNI ? 'Google Flow · Omni Flash 1.2 生成' : 'Muse Video 2.0 生成',
                  auto_cloud_recover: video_model !== OMNI,
                  ...(video_model === OMNI ? { aspect_ratio: d.aspect_ratio === '16:9' ? '16:9' : '9:16' } : {}),
                })
              }
            />
            <div>
              <label htmlFor="nodeinspector-muse-mode" className="block text-xs text-muted-foreground mb-1">视频生成模式</label>
              <select id="nodeinspector-muse-mode"
                value={d.generation_mode || 'exact_replica'}
                onChange={(e) => patch({ generation_mode: e.target.value })}
                className="w-full rounded-lg bg-background border border-border px-2.5 py-2 text-foreground"
              >
                <option value="exact_replica">完整动作复刻 (video_mode=edit · @Video1 + @Image1)</option>
                <option value="similar_type">同类爆款二创 (仅 @Image1 图生视频原创直出)</option>
              </select>
            </div>
            <div className="grid grid-cols-2 gap-2">
              <div>
                <label htmlFor="nodeinspector-duration" className="block text-xs text-muted-foreground mb-1">时长 (s)</label>
                <input id="nodeinspector-duration"
                  type="number"
                  min={d.video_model === OMNI ? 3 : 4}
                  max={d.video_model === OMNI ? 15 : 30}
                  value={d.duration ?? 10}
                  onChange={(e) => patch({ duration: Number(e.target.value) || 10 })}
                  className="w-full rounded-lg bg-background border border-border px-2.5 py-2 text-foreground"
                />
              </div>
              <div>
                <label htmlFor="nodeinspector-ratio" className="block text-xs text-muted-foreground mb-1">画幅</label>
                <select id="nodeinspector-ratio"
                  value={d.aspect_ratio || '9:16'}
                  onChange={(e) => patch({ aspect_ratio: e.target.value })}
                  className="w-full rounded-lg bg-background border border-border px-2.5 py-2 text-foreground"
                >
                  <option value="9:16">9:16</option>
                  <option value="16:9">16:9</option>
                  {d.video_model !== OMNI && (
                    <>
                      <option value="3:4">3:4</option>
                      <option value="1:1">1:1</option>
                    </>
                  )}
                </select>
              </div>
            </div>
            <div className="grid grid-cols-2 gap-2">
              <div>
                <label htmlFor="nodeinspector-interval" className="block text-xs text-muted-foreground mb-1">轮询间隔 (s)</label>
                <input id="nodeinspector-interval"
                  type="number"
                  min={4}
                  max={30}
                  value={d.poll_interval ?? 8}
                  onChange={(e) => patch({ poll_interval: Number(e.target.value) || 8 })}
                  className="w-full rounded-lg bg-background border border-border px-2.5 py-2 text-foreground"
                />
              </div>
              <div>
                <label htmlFor="nodeinspector-timeout" className="block text-xs text-muted-foreground mb-1">最长等待 (s)</label>
                <input id="nodeinspector-timeout"
                  type="number"
                  min={120}
                  max={1200}
                  value={d.max_wait ?? 700}
                  onChange={(e) => patch({ max_wait: Number(e.target.value) || 700 })}
                  className="w-full rounded-lg bg-background border border-border px-2.5 py-2 text-foreground"
                />
              </div>
            </div>
            {d.video_model !== OMNI && (
              <label className="flex items-center gap-2 cursor-pointer">
                <input
                  type="checkbox"
                  checked={d.auto_cloud_recover !== false}
                  onChange={(e) => patch({ auto_cloud_recover: e.target.checked })}
                  className="accent-foreground"
                />
                <span className="text-foreground">超时自动找回成片</span>
              </label>
            )}
            <label className="flex items-center gap-2 cursor-pointer">
              <input
                type="checkbox"
                checked={Boolean(d.dry_run)}
                onChange={(e) => patch({ dry_run: e.target.checked })}
                className="accent-foreground"
              />
              <span className="text-warning">模拟运行（不消耗额度）</span>
            </label>
            <div>
              <label htmlFor="nodeinspector-reused" className="block text-xs text-muted-foreground mb-1">复用已有成片（不消耗额度）</label>
              <select id="nodeinspector-reused"
                value={d.reuse_existing_job_id || ''}
                onChange={(e) => patch({ reuse_existing_job_id: e.target.value })}
                className="w-full rounded-lg bg-background border border-border px-2.5 py-2 text-foreground"
              >
                <option value="">正常调用 muse2api 生成（默认）</option>
                {legacyJobs
                  .filter((j) => Boolean(j.raw_video))
                  .map((j) => (
                    <option key={j.id} value={j.id}>
                      复用 {j.id} · {j.candidate_title.slice(0, 24)}
                    </option>
                  ))}
              </select>
            </div>
          </div>
        )}

        {/* 7. local_model_qa */}
        {ntype === 'local_model_qa' && (
          <div className="space-y-3">
            <div className="rounded-lg bg-success/15 border border-success/20 p-2.5 flex items-start gap-2">
              <ShieldCheck className="w-4 h-4 text-success shrink-0 mt-0.5" />
              <div className="text-xs text-success leading-relaxed">
                六项验收全部通过后自动放行，不支持人工跳过。
              </div>
            </div>
            <div>
              <label htmlFor="nodeinspector-qa-cli" className="block text-xs text-muted-foreground mb-1">本地验收 CLI 引擎</label>
              <select id="nodeinspector-qa-cli"
                value={d.cli_provider || 'agy'}
                onChange={(e) => patch({ cli_provider: e.target.value })}
                className="w-full rounded-lg bg-background border border-border px-2.5 py-2 text-foreground"
              >
                {clis.map((c) => (
                  <option key={c.id} value={c.id}>
                    {c.label} {c.installed ? '(已就绪)' : '(未安装)'}
                  </option>
                ))}
                <option value="custom">自定义本地 CLI</option>
              </select>
            </div>
            <div>
              <label htmlFor="nodeinspector-qa-model" className="block text-xs text-muted-foreground mb-1">验收视觉模型</label>
              <select id="nodeinspector-qa-model"
                value={d.model || ''}
                onChange={(e) => patch({ model: e.target.value })}
                className="w-full rounded-lg bg-background border border-border px-2.5 py-2 text-foreground"
              >
                <option value="">跟随该 Agent 默认模型</option>
                {providerModelOptions.map((m) => (
                  <option key={m.id} value={m.id}>
                    {m.label} ({m.id})
                  </option>
                ))}
              </select>
            </div>
            <div className="grid grid-cols-2 gap-2">
              <div>
                <label htmlFor="nodeinspector-qa-fps" className="block text-xs text-muted-foreground mb-1">抽帧率 (FPS)</label>
                <input id="nodeinspector-qa-fps"
                  type="number"
                  step="0.5"
                  min={1}
                  max={4}
                  value={d.fps ?? 2.0}
                  onChange={(e) => patch({ fps: Number(e.target.value) || 2.0 })}
                  className="w-full rounded-lg bg-background border border-border px-2.5 py-2 text-foreground"
                />
              </div>
              <div>
                <label htmlFor="nodeinspector-retries" className="block text-xs text-muted-foreground mb-1">失败重试 (0–2)</label>
                <input id="nodeinspector-retries"
                  type="number"
                  min={0}
                  max={2}
                  value={d.auto_retry_on_fail ?? 1}
                  onChange={(e) => patch({ auto_retry_on_fail: Number(e.target.value) || 0 })}
                  className="w-full rounded-lg bg-background border border-border px-2.5 py-2 text-foreground"
                />
              </div>
            </div>
            <label className="flex items-center gap-2 cursor-pointer">
              <input
                type="checkbox"
                checked={d.record_pitfall_on_fail !== false}
                onChange={(e) => patch({ record_pitfall_on_fail: e.target.checked })}
                className="accent-foreground"
              />
              <span className="text-foreground">失败时记录到避坑台账</span>
            </label>
          </div>
        )}

        {/* 8. metadata_package */}
        {ntype === 'metadata_package' && (
          <div className="space-y-3">
            <div>
              <label htmlFor="nodeinspector-camera" className="block text-xs text-muted-foreground mb-1">iPhone 18 Pro 拍摄参数预设</label>
              <select id="nodeinspector-camera"
                value={d.camera_preset_id || ''}
                onChange={(e) => {
                  const cp = stylePresets.cameras.find((x) => x.id === e.target.value)
                  if (cp) {
                    patch({
                      camera_preset_id: cp.id,
                      ios_version: cp.ios_version,
                      aperture: cp.aperture,
                      shutter: cp.shutter,
                      iso: cp.iso,
                      focal_length: cp.focal_length,
                      focal_35mm: cp.focal_35mm,
                      exposure_bias: cp.exposure_bias,
                      white_balance: cp.white_balance,
                    })
                  }
                }}
                className="w-full rounded-lg bg-background border border-border px-2.5 py-2 text-foreground"
              >
                <option value="">自定义参数</option>
                {stylePresets.cameras.map((c) => (
                  <option key={c.id} value={c.id}>
                    {c.name}
                  </option>
                ))}
              </select>
            </div>
            <div className="grid grid-cols-2 gap-2">
              <div>
                <label htmlFor="nodeinspector-ios" className="block text-xs text-muted-foreground mb-1">iOS 版本</label>
                <input id="nodeinspector-ios"
                  type="text"
                  value={d.ios_version || 'iOS 20.2'}
                  onChange={(e) => patch({ ios_version: e.target.value })}
                  className="w-full rounded-lg bg-background border border-border px-2.5 py-1.5 text-foreground"
                />
              </div>
              <div>
                <label htmlFor="nodeinspector-aperture" className="block text-xs text-muted-foreground mb-1">光圈</label>
                <input id="nodeinspector-aperture"
                  type="text"
                  value={d.aperture || 'f/1.78'}
                  onChange={(e) => patch({ aperture: e.target.value })}
                  className="w-full rounded-lg bg-background border border-border px-2.5 py-1.5 text-foreground"
                />
              </div>
              <div>
                <label htmlFor="nodeinspector-shutter" className="block text-xs text-muted-foreground mb-1">快门速度</label>
                <input id="nodeinspector-shutter"
                  type="text"
                  value={d.shutter || '1/60 s'}
                  onChange={(e) => patch({ shutter: e.target.value })}
                  className="w-full rounded-lg bg-background border border-border px-2.5 py-1.5 text-foreground"
                />
              </div>
              <div>
                <label htmlFor="nodeinspector-iso" className="block text-xs text-muted-foreground mb-1">ISO 感光度</label>
                <input id="nodeinspector-iso"
                  type="number"
                  value={d.iso ?? 125}
                  onChange={(e) => patch({ iso: Number(e.target.value) || 125 })}
                  className="w-full rounded-lg bg-background border border-border px-2.5 py-1.5 text-foreground"
                />
              </div>
              <div>
                <label htmlFor="nodeinspector-focal" className="block text-xs text-muted-foreground mb-1">物理焦距</label>
                <input id="nodeinspector-focal"
                  type="text"
                  value={d.focal_length || '6.765 mm'}
                  onChange={(e) => patch({ focal_length: e.target.value })}
                  className="w-full rounded-lg bg-background border border-border px-2.5 py-1.5 text-foreground"
                />
              </div>
              <div>
                <label htmlFor="nodeinspector-equivalent" className="block text-xs text-muted-foreground mb-1">等效焦距</label>
                <input id="nodeinspector-equivalent"
                  type="text"
                  value={d.focal_35mm || '24 mm'}
                  onChange={(e) => patch({ focal_35mm: e.target.value })}
                  className="w-full rounded-lg bg-background border border-border px-2.5 py-1.5 text-foreground"
                />
              </div>
            </div>
            <div>
              <label htmlFor="nodeinspector-prefix" className="block text-xs text-muted-foreground mb-1">成品文件名前缀</label>
              <input id="nodeinspector-prefix"
                type="text"
                value={d.output_prefix || 'replica'}
                onChange={(e) => patch({ output_prefix: e.target.value })}
                className="w-full rounded-lg bg-background border border-border px-2.5 py-1.5 text-foreground font-mono"
              />
            </div>
            <div className="rounded-xl bg-background border border-success/30 p-2.5 space-y-1.5">
              <label className="flex items-center gap-2 cursor-pointer text-xs font-medium text-foreground">
                <input
                  type="checkbox"
                  checked={d.strip_c2pa !== false}
                  onChange={(e) => patch({ strip_c2pa: e.target.checked })}
                  className="accent-foreground"
                />
                <span>最后一步自动清除 C2PA 与 AI 溯源凭证</span>
              </label>
              <p className="text-[11px] text-muted-foreground leading-relaxed">
                无损剥离 MP4 中的 C2PA (JUMBF / UUID)、XMP、非音视频数据轨与 H.264/HEVC SEI 溯源包，保留纯净 iPhone 18 Pro 拍摄参数并回读验证 0 残留。
              </p>
              {out?.c2pa_report?.summary_zh && (
                <div className="text-[11px] text-success font-medium pt-0.5">
                  {out.c2pa_report.summary_zh}
                </div>
              )}
            </div>
          </div>
        )}

        {/* Live Node Output Section */}
        {out && (
          <div className="pt-3 border-t border-border space-y-2.5">
            <div className="text-xs font-semibold text-info uppercase tracking-wider">节点运行产出</div>

            {out.prompt && (
              <div className="space-y-1">
                <div className="flex items-center justify-between gap-2">
                  <span className="text-muted-foreground">生成的七段式提示词</span>
                  <div className="flex items-center gap-2.5">
                    {ntype === 'cli_prompt' && (
                      <button
                        type="button"
                        onClick={() => patch({ engine: 'manual', manual_prompt: out.prompt })}
                        className="cursor-pointer text-[11px] text-foreground hover:underline font-medium"
                      >
                        转入手动微调
                      </button>
                    )}
                    <button
                      type="button"
                      onClick={() => navigator.clipboard?.writeText(out.prompt)}
                      className="cursor-pointer inline-flex items-center gap-1 text-[11px] text-info hover:underline"
                    >
                      <Copy className="w-3 h-3" /> 复制
                    </button>
                  </div>
                </div>
                <pre className="rounded-lg bg-muted border border-border p-2.5 text-xs text-foreground max-h-48 overflow-y-auto whitespace-pre-wrap break-words font-mono">
                  {out.prompt}
                </pre>
              </div>
            )}

            {out.qa && (
              <div className="space-y-2">
                <div
                  className={`rounded-lg p-2.5 border flex items-center gap-2 ${
                    out.passed
                      ? 'bg-success/15 border-success/20 text-success'
                      : 'bg-danger/15 border-danger/20 text-danger'
                  }`}
                >
                  {out.passed ? <CheckCircle2 className="w-4 h-4 shrink-0" /> : <ShieldAlert className="w-4 h-4 shrink-0" />}
                  <span className="font-medium">
                    {out.passed ? '本地模型 6 关全 PASS · 已签发放行凭证' : '本地模型拦截 · 禁止进入封装入库'}
                  </span>
                </div>
                {out.qa.gate_details && (
                  <div className="space-y-1">
                    {Object.entries(out.qa.gate_details as Record<string, { passed: boolean; raw: string }>).map(
                      ([gate, info]) => (
                        <div
                          key={gate}
                          className="rounded-md bg-background border border-border px-2.5 py-1.5 flex items-start gap-2"
                        >
                          {info.passed ? (
                            <CheckCircle2 className="w-3.5 h-3.5 text-success shrink-0 mt-0.5" />
                          ) : (
                            <XCircle className="w-3.5 h-3.5 text-danger shrink-0 mt-0.5" />
                          )}
                          <div className="min-w-0">
                            <span className="font-mono font-semibold text-foreground mr-1.5">{gate}</span>
                            <span className="text-muted-foreground break-words">{info.raw}</span>
                          </div>
                        </div>
                      ),
                    )}
                  </div>
                )}
                {out.qa_sheet_url && (
                  <button
                    type="button"
                    onClick={() => onPreviewImage(out.qa_sheet_url, '本地模型逐帧验收拼图')}
                    className="cursor-pointer w-full py-1.5 rounded-lg bg-card hover:bg-accent text-success border border-border"
                  >
                    查看 2fps 验收拼图
                  </button>
                )}
              </div>
            )}

            {(out.final_video_url || out.raw_video_url) && (
              <div className="space-y-1.5">
                <div className="text-muted-foreground">{out.final_video_url ? '最终封装成品预览' : '原始生成视频预览'}</div>
                <video
                  src={out.final_video_url || out.raw_video_url}
                  controls
                  playsInline
                  className="w-full max-h-60 rounded-lg bg-black border border-border"
                />
              </div>
            )}
          </div>
        )}
      </div>
    </aside>
  )
}
