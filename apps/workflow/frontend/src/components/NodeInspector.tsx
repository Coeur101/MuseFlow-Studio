import { VideoSettings, OMNI } from './VideoSettings'
import React, { useEffect, useRef, useState } from 'react'
import type { Node } from '@xyflow/react'
import {
  CheckCircle2, FileText, SlidersHorizontal, Shirt, Image, Brush, Smile, PersonStanding,
  ChevronDown,
  ChevronUp,
  Copy,
  Grid2x2,
  Loader2,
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
  const [showRawPrompt, setShowRawPrompt] = useState(false)
  const [gridPreset, setGridPreset] = useState<'4x2' | '3x2' | '2x2' | '3x3' | '1x1'>('4x2')
  const [uploadingGrid, setUploadingGrid] = useState(false)
  const [analyzingId, setAnalyzingId] = useState(false)
  const [motionItems, setMotionItems] = useState<ExpressionMotionItem[]>([])
  const [motionCombos, setMotionCombos] = useState<ExpressionMotionCombo[]>([])
  const exprGridFileRef = useRef<HTMLInputElement | null>(null)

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
  const selectedChar = characters.find((c) => c.id === (d.character_id || 'default_base_face')) || characters[0]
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
                  value={d.character_id || 'default_base_face'}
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

            {/* Mode-Aware Strategy: Pure Face-Swap by default for exact_replica; Full 5-Axis Library for similar_type */}
            {(() => {
              const isSimilar = d.generation_mode === 'similar_type'
              const isFaceOnly = !isSimilar && d.face_only !== false
              const effectiveTab: 'outfits' | 'backgrounds' | 'makeups' | 'expressions' | 'actions' =
                !isSimilar && (styleTab === 'expressions' || styleTab === 'actions') ? 'outfits' : styleTab

              const exprIds: string[] = Array.isArray(d.expression_preset_ids) ? d.expression_preset_ids : []
              const actIds: string[] = Array.isArray(d.action_preset_ids) ? d.action_preset_ids : []
              const outfits = stylePresets.outfits || []
              const bgs = stylePresets.backgrounds || []
              const makeups = stylePresets.makeups || []
              const exprs = stylePresets.expressions || []
              const acts = stylePresets.actions || []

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
                  ...(o ? { outfit_preset_id: o.id, outfit: o.prompt || '', outfit_label: o.name } : {}),
                  ...(b ? { background_preset_id: b.id, background: b.prompt || '', background_label: b.tag || b.name } : {}),
                  ...(m ? { makeup_preset_id: m.id, makeup: m.prompt || '', makeup_label: m.tag || m.name } : {}),
                  ...(isSimilar && e1 ? { expression_preset_ids: [e1.id], expression: e1.prompt || '', expression_label: e1.tag || e1.name } : {}),
                  ...(isSimilar && pickedActs.length
                    ? {
                        action_preset_ids: pickedActs.map((x) => x.id),
                        action: pickedActs.map((x) => x.prompt || '').join(' '),
                        action_label: pickedActs.map((x) => x.tag || x.name).join(' + '),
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
                if (kind === 'expressions') {
                  patch({
                    expression_preset_ids: nextIds,
                    expression: picked.map((x) => x.prompt || '').join(' '),
                    expression_label: picked.map((x) => x.tag || x.name).join(' + '),
                  })
                } else {
                  patch({
                    action_preset_ids: nextIds,
                    action: picked.map((x) => x.prompt || '').join(' '),
                    action_label: picked.map((x) => x.tag || x.name).join(' + '),
                  })
                }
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

              const curOutfitObj = outfits.find((x) => x.id === d.outfit_preset_id)
              const curBgObj = bgs.find((x) => x.id === d.background_preset_id)
              const curMakeupObj = makeups.find((x) => x.id === d.makeup_preset_id)

              if (!isSimilar && isFaceOnly) {
                return (
                  <div className="space-y-2.5 pt-1">
                    <div className="rounded-xl bg-background border border-border p-3 space-y-2">
                      <div className="flex items-center justify-between gap-2">
                        <span className="text-xs font-semibold text-foreground">纯净换脸复刻（默认）</span>
                        <span className="px-1.5 py-0.5 rounded bg-success/10 text-success text-[11px] font-medium">
                          仅换脸
                        </span>
                      </div>
                      <p className="text-xs text-muted-foreground leading-relaxed">
                        100% 保留原视频的服装、背景、光影与逐拍舞蹈动作，仅全量替换为您的基础人模五官与自然微表情，并清除原片文字水印。
                      </p>
                      <label className="flex items-center gap-2 pt-1 cursor-pointer text-xs text-muted-foreground hover:text-foreground">
                        <input
                          type="checkbox"
                          checked={false}
                          onChange={() => patch({ face_only: false })}
                        />
                        <span>防平台查重：需要同时替换原片服装 / 背景 / 妆容</span>
                      </label>
                    </div>
                  </div>
                )
              }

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

              return (
                <div className="space-y-2.5 pt-1">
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

                  <div className="flex items-center justify-between gap-2">
                    <span className="text-xs font-semibold text-warning">
                      {isSimilar ? '同类二创五维搭配' : '防查重服化道替换'}
                    </span>
                    <button
                      type="button"
                      onClick={pickRandom}
                      className="cursor-pointer inline-flex items-center gap-1 px-2.5 py-1 rounded-lg bg-warning/8 hover:bg-warning/15 text-warning border border-warning/20 text-xs font-medium transition-colors"
                    >
                      <Shuffle className="w-3 h-3" />
                      随机搭配
                    </button>
                  </div>

                  <details className="disclosure">
                    <summary><SlidersHorizontal />当前搭配</summary>
                  {/* Current Recipe Chips */}
                  <div className="rounded-xl bg-background border border-border p-2.5 space-y-1 text-xs">
                    <div className="flex items-center gap-1.5 flex-wrap">
                      <span className="px-1.5 py-0.5 rounded bg-warning/8 text-warning border border-warning/20">
                        服装：{curOutfitObj?.tag || d.outfit_label?.slice(0, 10) || '自定义'}
                      </span>
                      <span className="px-1.5 py-0.5 rounded bg-info/8 text-info border border-info/20">
                        背景：{curBgObj?.tag || '自定义'}
                      </span>
                      <span className="px-1.5 py-0.5 rounded bg-danger/8 text-danger border border-danger/20">
                        妆容：{curMakeupObj?.tag || '自定义'}
                      </span>
                    </div>
                    {isSimilar && (
                      <div className="flex items-center gap-1.5 flex-wrap pt-0.5">
                        <span className="px-1.5 py-0.5 rounded bg-foreground/8 text-foreground border border-foreground/20">
                          表情：{d.expression_label || '默认跟随人模'}
                        </span>
                        <span className="px-1.5 py-0.5 rounded bg-info/8 text-info border border-info/20">
                          动作：{d.action_label || '自动原创'}
                        </span>
                      </div>
                    )}
                  </div>

                  </details>

                  {/* Dynamic Expression-Action Library Sequence (Anti-Stiffening Timeline) */}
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
                      {motionCombos.length > 0 && (
                        <div className="flex items-center gap-1 flex-wrap">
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
                          未选连招（可点上方一键套路，或在「自动抽卡 → 表情动作」里上传/截取真人驱动视频）
                        </div>
                      )}
                    </div>
                  )}

                  {/* Category Tabs */}
                  <div className={`grid ${isSimilar ? 'grid-cols-5' : 'grid-cols-3'} gap-1 bg-background p-1 rounded-xl border border-border`}>
                    {tabs.map(([k, lbl, cnt]) => (
                      <button
                        key={k}
                        type="button"
                        aria-pressed={effectiveTab === k} title={lbl + ' · ' + cnt} onClick={() => setStyleTab(k)}
                        className={`cursor-pointer py-1.5 rounded-lg text-xs font-medium transition-colors text-center ${
                          effectiveTab === k
                            ? 'bg-warning/8 text-warning border border-warning/20'
                            : 'text-muted-foreground hover:text-foreground border border-transparent'
                        }`}
                      >
                        {React.createElement({ outfits: Shirt, backgrounds: Image, makeups: Brush, expressions: Smile, actions: PersonStanding }[k], {className: 'size-4 mx-auto mb-1'})}
                        {lbl}
                      </button>
                    ))}
                  </div>

                  {(effectiveTab === 'expressions' || effectiveTab === 'actions') && (
                    <div className="text-[11px] text-muted-foreground flex items-center justify-between">
                      <span>最多选 3 项</span>
                      <button
                        type="button"
                        onClick={() =>
                          effectiveTab === 'expressions'
                            ? patch({ expression_preset_ids: [], expression: '', expression_label: '' })
                            : patch({ action_preset_ids: [], action: '', action_label: '' })
                        }
                        className="cursor-pointer text-muted-foreground hover:text-danger"
                      >
                        清空
                      </button>
                    </div>
                  )}

                  {/* Visual Click-to-Select Cards */}
                  <div className="grid grid-cols-1 gap-1.5 max-h-60 overflow-y-auto pr-0.5">
                    {curList.map((item) => {
                      const active =
                        effectiveTab === 'outfits'
                          ? d.outfit_preset_id === item.id
                          : effectiveTab === 'backgrounds'
                            ? d.background_preset_id === item.id
                            : effectiveTab === 'makeups'
                              ? d.makeup_preset_id === item.id
                              : effectiveTab === 'expressions'
                                ? exprIds.includes(item.id)
                                : actIds.includes(item.id)
                      return (
                        <button
                          key={item.id}
                          type="button"
                          onClick={() => {
                            if (effectiveTab === 'outfits') {
                              patch({ outfit_preset_id: item.id, outfit: item.prompt || '', outfit_label: item.name })
                            } else if (effectiveTab === 'backgrounds') {
                              patch({ background_preset_id: item.id, background: item.prompt || '' })
                            } else if (effectiveTab === 'makeups') {
                              patch({ makeup_preset_id: item.id, makeup: item.prompt || '' })
                            } else {
                              toggleMulti(effectiveTab, item.id)
                            }
                          }}
                          className={`cursor-pointer text-left p-2.5 rounded-xl border transition-all flex items-start justify-between gap-2 ${
                            active
                              ? 'bg-warning/8 border-warning/20 shadow-sm'
                              : 'bg-background border-border hover:border-muted-foreground/50 hover:bg-card'
                          }`}
                        >
                          <div className="min-w-0">
                            <div className="flex items-center gap-1.5">
                              {item.tag && (
                                <span
                                  className={`px-1.5 py-0.5 rounded text-[11px] font-medium shrink-0 ${
                                    active ? 'bg-warning/15 text-warning' : 'bg-card text-info'
                                  }`}
                                >
                                  {item.tag}
                                </span>
                              )}
                              <span className="text-xs font-medium text-foreground leading-snug">{item.name}</span>
                            </div>
                          </div>
                          {active && <CheckCircle2 className="w-4 h-4 text-warning shrink-0 mt-0.5" />}
                        </button>
                      )
                    })}
                  </div>

                  {/* Optional Chinese extra note */}
                  <div>
                    <label htmlFor="nodeinspector-notes" className="block text-xs text-muted-foreground mb-1">补充说明</label>
                    <textarea id="nodeinspector-notes"
                      rows={2}
                      placeholder="选填，如慢动作定格"
                      value={d.choreography_note || ''}
                      onChange={(e) => patch({ choreography_note: e.target.value })}
                      className="w-full rounded-lg bg-background border border-border px-2.5 py-2 text-foreground"
                    />
                  </div>

                  {/* Collapsible Raw English Prompt Editor (For Power Users) */}
                  <div className="border-t border-border pt-2">
                    <button
                      type="button"
                      onClick={() => setShowRawPrompt((v) => !v)}
                      className="cursor-pointer w-full flex items-center justify-between text-xs text-muted-foreground hover:text-foreground py-1"
                    >
                      <span>英文提示词</span>
                      {showRawPrompt ? <ChevronUp className="w-3.5 h-3.5" /> : <ChevronDown className="w-3.5 h-3.5" />}
                    </button>
                    {showRawPrompt && (
                      <div className="space-y-2.5 pt-2">
                        <div>
                          <label htmlFor="nodeinspector-outfit" className="block text-[11px] text-muted-foreground mb-1">服装英文 (Outfit)</label>
                          <textarea id="nodeinspector-outfit"
                            rows={2}
                            value={d.outfit || ''}
                            onChange={(e) => patch({ outfit: e.target.value, outfit_preset_id: '' })}
                            className="w-full rounded-lg bg-muted border border-border px-2 py-1.5 text-xs font-mono text-foreground"
                          />
                        </div>
                        <div>
                          <label htmlFor="nodeinspector-background" className="block text-[11px] text-muted-foreground mb-1">背景英文 (Background)</label>
                          <textarea id="nodeinspector-background"
                            rows={2}
                            value={d.background || ''}
                            onChange={(e) => patch({ background: e.target.value, background_preset_id: '' })}
                            className="w-full rounded-lg bg-muted border border-border px-2 py-1.5 text-xs font-mono text-foreground"
                          />
                        </div>
                        <div>
                          <label htmlFor="nodeinspector-makeup" className="block text-[11px] text-muted-foreground mb-1">妆容英文 (Makeup)</label>
                          <textarea id="nodeinspector-makeup"
                            rows={2}
                            value={d.makeup || ''}
                            onChange={(e) => patch({ makeup: e.target.value, makeup_preset_id: '' })}
                            className="w-full rounded-lg bg-muted border border-border px-2 py-1.5 text-xs font-mono text-foreground"
                          />
                        </div>
                        <div>
                          <label htmlFor="nodeinspector-expression" className="block text-[11px] text-muted-foreground mb-1">表情英文 (Expression)</label>
                          <textarea id="nodeinspector-expression"
                            rows={2}
                            value={d.expression || ''}
                            onChange={(e) => patch({ expression: e.target.value, expression_preset_ids: [] })}
                            className="w-full rounded-lg bg-muted border border-border px-2 py-1.5 text-xs font-mono text-foreground"
                          />
                        </div>
                        <div>
                          <label htmlFor="nodeinspector-action" className="block text-[11px] text-muted-foreground mb-1">动作英文 (Action)</label>
                          <textarea id="nodeinspector-action"
                            rows={2}
                            value={d.action || ''}
                            onChange={(e) => patch({ action: e.target.value, action_preset_ids: [] })}
                            className="w-full rounded-lg bg-muted border border-border px-2 py-1.5 text-xs font-mono text-foreground"
                          />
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
