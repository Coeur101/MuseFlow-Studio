import React, { useEffect, useRef, useState } from 'react'
import {
  BookOpen,
  CheckCircle2,
  Copy,
  Film,
  Grid2x2,
  Layers,
  Loader2,
  Lock,
  Palette,
  Play,
  Plug,
  Plus,
  RefreshCw,
  ShieldAlert,
  ShieldCheck,
  Sparkles,
  Trash2,
  Upload,
  UserCheck,
  Wand2,
  Workflow,
  X,
  XCircle,
} from 'lucide-react'
import { NodeIcon } from './StudioNode'
import type { StudioNodeType } from '../types'
import { api } from '../api'
import type {
  CharacterModel,
  PitfallEntry,
  PresetVerificationSummary,
  StylePresetItem,
  StylePresetsBundle,
  VideoPluginInfo,
  WorkflowPreset,
} from '../types'

interface Props {
  workflows: WorkflowPreset[]
  characters: CharacterModel[]
  stylePresets: StylePresetsBundle
  pitfalls: PitfallEntry[]
  onOpenWorkflow: (wf: WorkflowPreset) => void
  onGachaWorkflow?: (wf: WorkflowPreset) => Promise<void>
  onRefreshAll: () => Promise<void>
  onToast: (msg: string, isErr?: boolean) => void
}

export function PresetsAndAssetsView({
  workflows,
  characters,
  stylePresets,
  pitfalls,
  onOpenWorkflow,
  onGachaWorkflow,
  onRefreshAll,
  onToast,
}: Props) {
  const [section, setSection] = useState<'workflows' | 'characters' | 'styles' | 'plugins' | 'pitfalls'>('workflows')
  const [plugins, setPlugins] = useState<VideoPluginInfo[]>([])
  const [pluginsDir, setPluginsDir] = useState('')
  const [reloadingPlugins, setReloadingPlugins] = useState(false)

  useEffect(() => {
    api.listPlugins().then((r) => {
      setPlugins(r.plugins || [])
      setPluginsDir(r.plugins_dir || '')
    }).catch(() => {})
  }, [])

  // Upload character form
  const [charName, setCharName] = useState('')
  const [charLayout, setCharLayout] = useState<'single_portrait' | 'four_panel' | 'expression_grid_4x2'>('expression_grid_4x2')
  const [charDesc, setCharDesc] = useState('')
  const charFileRef = useRef<HTMLInputElement | null>(null)
  const [gridTargetCharId, setGridTargetCharId] = useState<string>('')
  const [gridLayoutPreset, setGridLayoutPreset] = useState<'4x2' | '3x2' | '2x2' | '3x3' | '1x1'>('4x2')
  const [busyCharId, setBusyCharId] = useState<string>('')
  const gridUploadRef = useRef<HTMLInputElement | null>(null)

  // Add style preset form
  const [presetKind, setPresetKind] = useState<'outfits' | 'backgrounds' | 'makeups' | 'expressions' | 'actions'>('outfits')
  const [presetTag, setPresetTag] = useState('')
  const [presetName, setPresetName] = useState('')
  const [presetPrompt, setPresetPrompt] = useState('')
  const [styleFilter, setStyleFilter] = useState<'all' | 'outfits' | 'backgrounds' | 'makeups' | 'expressions' | 'actions'>('all')
  const [sourceFilter, setSourceFilter] = useState<'all' | 'douyin_viral' | 'verified'>('all')
  const [verifyModel, setVerifyModel] = useState<'muse-video-2.0' | 'gemini-omni-1.2-flash'>('muse-video-2.0')
  const [verifyingKey, setVerifyingKey] = useState<string>('')
  const [verifyPreview, setVerifyPreview] = useState<{ item: StylePresetItem; kindLabel: string; ver: PresetVerificationSummary } | null>(null)

  // Poll presets automatically if any item has a running verification
  useEffect(() => {
    const allItems = [
      ...(stylePresets.outfits || []),
      ...(stylePresets.makeups || []),
      ...(stylePresets.expressions || []),
      ...(stylePresets.actions || []),
    ]
    const hasRunning = allItems.some((x) => x.verification?.status === 'running')
    if (!hasRunning) return
    const timer = window.setInterval(() => {
      onRefreshAll().catch(() => {})
    }, 4500)
    return () => window.clearInterval(timer)
  }, [stylePresets, onRefreshAll])

  const handleVerifyStyleItem = async (kind: 'outfits' | 'makeups' | 'expressions' | 'actions', item: StylePresetItem) => {
    const key = `${kind}:${item.id}`
    setVerifyingKey(key)
    try {
      await api.verifyPresets({
        items: [{ kind, id: item.id }],
        candidate_id: item.source_candidate_id || '',
        video_model: verifyModel,
        video_resolution: '720p',
        duration: 5,
      })
      onToast(`已提交参考验证（${verifyModel === 'gemini-omni-1.2-flash' ? 'Google Flow' : 'Muse 2.0'}）：${item.name}`)
      await onRefreshAll()
    } catch (err: any) {
      onToast(err.message || '提交参考验证失败', true)
    } finally {
      setVerifyingKey('')
    }
  }

  // Add pitfall form
  const [pfCat, setPfCat] = useState('qa_face')
  const [pfSymptom, setPfSymptom] = useState('')
  const [pfRule, setPfRule] = useState('')
  const [pfGuard, setPfGuard] = useState('')

  const handleUploadChar = async (file: File) => {
    try {
      const dataUrl: string = await new Promise((resolve, reject) => {
        const r = new FileReader()
        r.onload = () => resolve(String(r.result || ''))
        r.onerror = () => reject(new Error('读取图片失败'))
        r.readAsDataURL(file)
      })
      await api.uploadCharacter({
        name: charName.trim() || file.name.replace(/\.[^.]+$/, ''),
        layout_type: charLayout,
        identity_desc: charDesc.trim(),
        data_url: dataUrl,
        ...(charLayout === 'expression_grid_4x2' ? { cols: 4, rows: 2, primary_tile_index: 0 } : {}),
      })
      setCharName('')
      setCharDesc('')
      onToast(
        charLayout === 'expression_grid_4x2'
          ? '已从 8 宫格表情表自动切格建模（第1格做单人主锚点 + 全8格入表情细节包）'
          : '新基础人模已上传优化并入库',
      )
      await onRefreshAll()
    } catch (err: any) {
      onToast(err.message || '上传失败', true)
    }
  }

  const handleUploadCharExpressionGrid = async (charId: string, file: File) => {
    setBusyCharId(charId)
    try {
      const dataUrl: string = await new Promise((resolve, reject) => {
        const r = new FileReader()
        r.onload = () => resolve(String(r.result || ''))
        r.onerror = () => reject(new Error('读取图片失败'))
        r.readAsDataURL(file)
      })
      const [cStr, rStr] = gridLayoutPreset.split('x')
      const cols = Number(cStr) || 4
      const rows = Number(rStr) || 2
      const res = await api.uploadCharacterExpressionGrid(charId, {
        data_url: dataUrl,
        cols,
        rows,
        replace: cols * rows > 1,
      })
      onToast(`已自动无损切格为 ${res.tiles_count} 张独立表情细节图`)
      await onRefreshAll()
    } catch (err: any) {
      onToast(err.message || '上传表情表失败', true)
    } finally {
      setBusyCharId('')
    }
  }

  const handleAnalyzeCharIdentity = async (charId: string) => {
    setBusyCharId(charId)
    try {
      await api.analyzeCharacterIdentity(charId)
      onToast('本地 AI 已完成骨相与多表情指纹提炼并保存')
      await onRefreshAll()
    } catch (err: any) {
      onToast(err.message || '提炼失败', true)
    } finally {
      setBusyCharId('')
    }
  }

  const handleAddStylePreset = async () => {
    if (!presetName.trim() || !presetPrompt.trim()) return
    try {
      await api.addCustomPreset({
        kind: presetKind,
        tag: presetTag.trim() || '自定义',
        name: presetName.trim(),
        prompt: presetPrompt.trim(),
      })
      setPresetTag('')
      setPresetName('')
      setPresetPrompt('')
      onToast('已保存到造型与表演素材库，可直接在画布节点中点选')
      await onRefreshAll()
    } catch (err: any) {
      onToast(err.message || '保存失败', true)
    }
  }

  const handleAddPitfall = async () => {
    if (!pfSymptom.trim() || !pfRule.trim()) return
    try {
      await api.addPitfall({
        category: pfCat,
        symptom: pfSymptom.trim(),
        prevention_rule: pfRule.trim(),
        prompt_guardrail: pfGuard.trim(),
      })
      setPfSymptom('')
      setPfRule('')
      setPfGuard('')
      onToast('已记入永久避坑台账并立即生效于 preflight')
      await onRefreshAll()
    } catch (err: any) {
      onToast(err.message || '写入失败', true)
    }
  }

  return (
    <div className="library-view h-full flex flex-col overflow-hidden bg-muted">
      {/* Header */}
      <div className="shrink-0 p-5 border-b border-border bg-card flex items-center justify-between gap-4 flex-wrap">
        <div>
          <h1 className="text-lg font-semibold text-foreground flex items-center gap-2">
            <Layers className="w-5 h-5 text-foreground" />
            预设与人模
          </h1>

        </div>
        <div className="flex items-center gap-1 bg-background p-1 rounded-xl border border-border">
          {(
            [
              ['workflows', '工作流预设', Workflow],
              ['characters', '基础人模', UserCheck],
              ['styles', '造型素材', Palette],
              ['plugins', '视频插件', Plug],
              ['pitfalls', '避坑台账', ShieldAlert],
            ] as const
          ).map(([k, lbl, Icon]) => (
            <button
              key={k}
              type="button"
              onClick={() => setSection(k)}
              className={`cursor-pointer inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg text-xs font-medium transition-colors ${
                section === k ? 'bg-foreground/8 text-foreground border border-foreground/20' : 'text-muted-foreground hover:text-foreground'
              }`}
            >
              <Icon className="w-3.5 h-3.5" />
              {lbl}
            </button>
          ))}
        </div>
      </div>

      {/* Body */}
      <div className="flex-1 overflow-y-auto p-5">
        {section === 'workflows' && (
          <div className="grid grid-cols-1 md:grid-cols-2 xl:grid-cols-3 gap-4">
            {workflows.map((wf) => (
              <div
                key={wf.id}
                className="rounded-2xl bg-card border border-border hover:border-info/20 p-4 flex flex-col justify-between gap-4 transition-all"
              >
                <div className="space-y-2">
                  <div className="flex items-center justify-between gap-2">
                    <span className="text-sm font-semibold text-foreground truncate">{wf.name}</span>
                    <span
                      className={`px-2 py-0.5 rounded-full text-[11px] shrink-0 ${
                        wf.builtin ? 'bg-info/8 text-info' : 'bg-foreground/8 text-foreground'
                      }`}
                    >
                      {wf.builtin ? '内置模板' : '我的预设'}
                    </span>
                  </div>
                  <div className="preset-strip" role="img" aria-label={wf.nodes.length + ' 个节点，' + wf.edges.length + ' 条连线'}>
                    {wf.nodes.slice(0,8).map(n => (
                      <span key={n.id} title={n.data?.label || n.type}><NodeIcon type={n.type as StudioNodeType} /></span>
                    ))}
                    {wf.nodes.length > 8 && <span>+{wf.nodes.length - 8}</span>}
                  </div>
                  <details className="disclosure">
                    <summary>预设详情</summary>
                    <p>{wf.nodes.length} 个节点 · {wf.edges.length} 条连线</p>
                    <p>{wf.description}</p>
                  </details>
                </div>
                <div className="flex items-center gap-2 pt-3 border-t border-border">
                  {onGachaWorkflow && (
                    <button
                      type="button"
                      onClick={() => onGachaWorkflow(wf)}
                      title="生成并验收两条视频"
                      className="cursor-pointer inline-flex items-center justify-center gap-1.5 flex-1 py-1.5 rounded-lg bg-primary hover:bg-primary/85 text-primary-foreground text-xs font-medium"
                    >
                      <Wand2 className="w-3.5 h-3.5" />
                      生成两条
                    </button>
                  )}
                  <button
                    type="button"
                    onClick={() => onOpenWorkflow(wf)}
                    className="cursor-pointer flex-1 py-1.5 rounded-lg border border-border bg-background hover:bg-muted text-foreground text-xs font-medium"
                  >
                    载入到画布
                  </button>
                  <button
                    type="button"
                    onClick={async () => {
                      await api.duplicateWorkflow(wf.id)
                      onToast(`已复制预设：${wf.name}`)
                      await onRefreshAll()
                    }}
                    title="复制副本"
                    className="cursor-pointer p-2 rounded-lg bg-card hover:bg-accent text-foreground"
                  >
                    <Copy className="w-3.5 h-3.5" />
                  </button>
                  {!wf.builtin && (
                    <button
                      type="button"
                      onClick={async () => {
                        await api.deleteWorkflow(wf.id)
                        onToast('已删除自定义预设')
                        await onRefreshAll()
                      }}
                      title="删除预设"
                      className="cursor-pointer p-2 rounded-lg bg-danger/15 hover:bg-danger/15 text-danger"
                    >
                      <Trash2 className="w-3.5 h-3.5" />
                    </button>
                  )}
                </div>
              </div>
            ))}
          </div>
        )}

        {section === 'characters' && (
          <div className="space-y-5 max-w-6xl">
            <div className="rounded-2xl bg-card border border-border p-4 space-y-3">
              <div className="text-sm font-semibold text-foreground">
                添加人模
              </div>
              <div className="grid grid-cols-1 md:grid-cols-3 gap-3 text-xs">
                <input
                  type="text"
                  placeholder="人模名称"
                  value={charName}
                  onChange={(e) => setCharName(e.target.value)}
                  className="rounded-lg bg-background border border-border px-3 py-2 text-foreground"
                />
                <select
                  value={charLayout}
                  onChange={(e) => setCharLayout(e.target.value as any)}
                  className="rounded-lg bg-background border border-border px-3 py-2 text-foreground"
                >
                  <option value="expression_grid_4x2">4×2 表情八宫格（自动切分）</option>
                  <option value="single_portrait">单人高清正面照</option>
                  <option value="four_panel">四视图设定图（自动加防拼图锁）</option>
                </select>
                <button
                  type="button"
                  onClick={() => charFileRef.current?.click()}
                  className="cursor-pointer inline-flex items-center justify-center gap-1.5 rounded-lg bg-primary hover:bg-primary/85 text-primary-foreground font-medium py-2"
                >
                  <Upload className="w-3.5 h-3.5" />
                  选择图片上传并入库
                </button>
                <input
                  ref={charFileRef}
                  type="file"
                  accept="image/*"
                  className="hidden"
                  onChange={(e) => {
                    const f = e.target.files?.[0]
                    if (f) handleUploadChar(f)
                    e.target.value = ''
                  }}
                />
              </div>
              <textarea
                rows={2}
                placeholder="五官与表情特征（选填）"
                value={charDesc}
                onChange={(e) => setCharDesc(e.target.value)}
                className="w-full rounded-lg bg-background border border-border px-3 py-2 text-xs text-foreground"
              />
            </div>

            <input
              ref={gridUploadRef}
              type="file"
              accept="image/*"
              className="hidden"
              onChange={(e) => {
                const f = e.target.files?.[0]
                if (f && gridTargetCharId) handleUploadCharExpressionGrid(gridTargetCharId, f)
                e.target.value = ''
              }}
            />

            <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
              {characters.map((c) => {
                const tiles = c.expression_tiles || []
                const isBusy = busyCharId === c.id
                return (
                  <div key={c.id} className="rounded-2xl bg-card border border-border overflow-hidden flex flex-col">
                    <div className="flex gap-3.5 p-3.5 border-b border-border">
                      <img
                        src={c.preview_url}
                        alt={c.name}
                        className="w-24 h-28 rounded-xl object-cover bg-black border border-foreground/20 shrink-0"
                      />
                      <div className="min-w-0 flex-1 space-y-1.5">
                        <div className="flex items-center justify-between gap-2">
                          <span className="text-sm font-semibold text-foreground truncate">{c.name}</span>
                          <span className="px-2 py-0.5 rounded bg-foreground/8 text-foreground text-[11px] shrink-0">
                            {c.layout_type === 'four_panel' ? '四视图锁' : '单人高清单锚'}
                          </span>
                        </div>
                        {c.identity_summary_zh && (
                          <p className="text-xs text-foreground leading-relaxed">{c.identity_summary_zh}</p>
                        )}
                        <p className="text-xs text-muted-foreground line-clamp-3 leading-relaxed">
                          {c.identity_desc || '按原图严格锁定五官与微表情'}
                        </p>
                      </div>
                    </div>

                    {/* Multi-Expression Pack Strip */}
                    <div className="p-3.5 space-y-2.5 bg-background flex-1 flex flex-col justify-between">
                      <div className="space-y-2">
                        <div className="flex items-center justify-between gap-2">
                          <span className="text-xs font-semibold text-foreground flex items-center gap-1.5">
                            <Grid2x2 className="w-3.5 h-3.5 text-foreground" />
                            多表情细节包（{tiles.length} 张单人切格图）
                          </span>
                          {tiles.length > 0 && (
                            <button
                              type="button"
                              onClick={async () => {
                                await api.deleteCharacterExpressionTile(c.id, 'all')
                                onToast('已清空该人模的表情细节包')
                                await onRefreshAll()
                              }}
                              className="cursor-pointer text-[11px] text-muted-foreground hover:text-danger"
                            >
                              清空表情包
                            </button>
                          )}
                        </div>
                        {tiles.length > 0 ? (
                          <div className="grid grid-cols-4 gap-1.5">
                            {tiles.map((t) => (
                              <div
                                key={t.id}
                                className="relative group rounded-lg overflow-hidden border border-border bg-black"
                              >
                                <img src={t.preview_url} alt={t.label} className="w-full aspect-[4/5] object-cover" />
                                <div className="px-1 py-0.5 bg-black/80 text-[11px] text-white truncate text-center">
                                  {t.label}
                                </div>
                                <button
                                  type="button"
                                  onClick={async () => {
                                    await api.deleteCharacterExpressionTile(c.id, t.id)
                                    await onRefreshAll()
                                  }}
                                  title="删除该表情图"
                                  className="cursor-pointer opacity-0 group-hover:opacity-100 absolute top-1 right-1 p-0.5 rounded bg-black/75 text-white hover:bg-danger hover:text-foreground transition-opacity"
                                >
                                  <Trash2 className="w-2.5 h-2.5" />
                                </button>
                              </div>
                            ))}
                          </div>
                        ) : (
                          <div className="rounded-lg border border-dashed border-border p-2.5 text-xs text-muted-foreground">
                            上传八宫格，自动切分 8 张表情图。
                          </div>
                        )}
                      </div>

                      <div className="flex items-center gap-2 pt-2 border-t border-border text-xs flex-wrap">
                        <select
                          value={gridLayoutPreset}
                          onChange={(e) => setGridLayoutPreset(e.target.value as any)}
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
                          disabled={isBusy}
                          onClick={() => {
                            setGridTargetCharId(c.id)
                            gridUploadRef.current?.click()
                          }}
                          className="cursor-pointer inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-primary hover:bg-primary/85 disabled:opacity-50 text-primary-foreground text-xs font-medium"
                        >
                          {isBusy ? <Loader2 className="w-3 h-3 animate-spin" /> : <Upload className="w-3 h-3" />}
                          上传表情表自动切格
                        </button>
                        <button
                          type="button"
                          disabled={isBusy}
                          onClick={() => handleAnalyzeCharIdentity(c.id)}
                          className="cursor-pointer inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-card hover:bg-accent border border-foreground/20 disabled:opacity-50 text-foreground text-xs font-medium"
                        >
                          {isBusy ? <Loader2 className="w-3 h-3 animate-spin" /> : <Sparkles className="w-3 h-3" />}
                          提取人物特征
                        </button>
                      </div>
                    </div>
                  </div>
                )
              })}
            </div>
          </div>
        )}

        {section === 'styles' && (() => {
          const categories = [
            { key: 'outfits' as const, title: '服装穿搭库', badge: 'bg-warning/8 text-warning border-warning/20', hint: '单选 · 彻底替换原片服装防相似' },
            { key: 'backgrounds' as const, title: '背景光线库', badge: 'bg-info/8 text-info border-info/20', hint: '单选 · 彻底替换原片场景防判重' },
            { key: 'makeups' as const, title: '妆容', badge: 'bg-danger/8 text-danger border-danger/20', hint: '单选 · 锁定人模五官前提下微调妆感' },
            { key: 'expressions' as const, title: '表情管理库', badge: 'bg-foreground/8 text-foreground border-foreground/20', hint: '画布支持多选叠加（最多 3 个表情组合）' },
            { key: 'actions' as const, title: '动作编舞库', badge: 'bg-success/8 text-success border-success/20', hint: '画布支持多选叠加（最多 3 个动作组合）' },
          ]
          const visibleCategories = styleFilter === 'all' ? categories : categories.filter((c) => c.key === styleFilter)
          const totalCount = categories.reduce((sum, c) => sum + (stylePresets[c.key]?.length || 0), 0)

          return (
            <div className="space-y-5 max-w-6xl">
              <div className="rounded-2xl bg-card border border-border p-4 space-y-3 text-xs">
                <div className="flex items-center justify-between gap-2 flex-wrap">
                  <div className="text-sm font-semibold text-foreground">
                    新增自定义造型 / 表情 / 动作卡片（保存后立即出现在画布『造型与表演配置』点选面板）
                  </div>
                  <span className="text-xs text-muted-foreground font-mono">当前素材库共 {totalCount} 张卡片</span>
                </div>
                <div className="grid grid-cols-1 md:grid-cols-4 gap-2.5">
                  <select
                    value={presetKind}
                    onChange={(e) => setPresetKind(e.target.value as any)}
                    className="rounded-lg bg-background border border-border px-3 py-2 text-foreground"
                  >
                    <option value="outfits">服装穿搭库</option>
                    <option value="backgrounds">背景光线库</option>
                    <option value="makeups">妆容</option>
                    <option value="expressions">表情管理库</option>
                    <option value="actions">动作编舞库</option>
                  </select>
                  <input
                    type="text"
                    placeholder="风格标签，如 甜妹 / 手势舞 / 纯欲"
                    value={presetTag}
                    onChange={(e) => setPresetTag(e.target.value)}
                    className="rounded-lg bg-background border border-border px-3 py-2 text-foreground"
                  />
                  <input
                    type="text"
                    placeholder="中文卡片名称，如 圣诞红丝绒露肩短裙"
                    value={presetName}
                    onChange={(e) => setPresetName(e.target.value)}
                    className="md:col-span-2 rounded-lg bg-background border border-border px-3 py-2 text-foreground"
                  />
                </div>
                <textarea
                  rows={2}
                  placeholder="底层描述词（写中文或英文均可，本地 CLI 写词时会自动融合并润色成高质量英文 Muse 提示词）"
                  value={presetPrompt}
                  onChange={(e) => setPresetPrompt(e.target.value)}
                  className="w-full rounded-lg bg-background border border-border px-3 py-2 text-foreground"
                />
                <button
                  type="button"
                  onClick={handleAddStylePreset}
                  className="cursor-pointer inline-flex items-center gap-1.5 px-4 py-2 rounded-lg bg-primary hover:bg-primary/85 text-primary-foreground font-semibold"
                >
                  <Plus className="w-3.5 h-3.5" />
                  保存到素材库
                </button>
              </div>

              {/* Category filter pills + Source/Verify filter + Model selector */}
              <div className="flex items-center justify-between gap-2 flex-wrap">
                <div className="flex items-center gap-1.5 flex-wrap">
                  <button
                    type="button"
                    onClick={() => setStyleFilter('all')}
                    className={`cursor-pointer px-3 py-1.5 rounded-lg text-xs font-medium border transition-colors ${
                      styleFilter === 'all'
                        ? 'bg-foreground/8 text-foreground border-foreground/20'
                        : 'bg-card text-muted-foreground border-border hover:text-foreground'
                    }`}
                  >
                    全部维度 ({totalCount})
                  </button>
                  {categories.map((cat) => (
                    <button
                      key={cat.key}
                      type="button"
                      onClick={() => setStyleFilter(cat.key)}
                      className={`cursor-pointer px-3 py-1.5 rounded-lg text-xs font-medium border transition-colors ${
                        styleFilter === cat.key
                          ? 'bg-warning/8 text-warning border-warning/20'
                          : 'bg-card text-muted-foreground border-border hover:text-foreground'
                      }`}
                    >
                      {cat.title} ({(stylePresets[cat.key] || []).length})
                    </button>
                  ))}
                </div>
                <div className="flex items-center gap-2 flex-wrap text-xs">
                  <div className="flex items-center gap-1 bg-card p-1 rounded-lg border border-border">
                    {(
                      [
                        ['all', '全部来源'],
                        ['douyin_viral', '抖音爆款提炼'],
                        ['verified', '已参考验证'],
                      ] as const
                    ).map(([k, lbl]) => (
                      <button
                        key={k}
                        type="button"
                        onClick={() => setSourceFilter(k)}
                        className={`cursor-pointer px-2 py-1 rounded text-[11px] transition-colors ${
                          sourceFilter === k ? 'bg-info/10 text-info font-medium' : 'text-muted-foreground hover:text-foreground'
                        }`}
                      >
                        {lbl}
                      </button>
                    ))}
                  </div>
                  <select
                    aria-label="参考验证引擎"
                    value={verifyModel}
                    onChange={(e) => setVerifyModel(e.target.value as any)}
                    className="rounded-lg bg-card border border-border px-2.5 py-1.5 text-xs text-foreground"
                  >
                    <option value="muse-video-2.0">验证引擎：Muse Video 2.0</option>
                    <option value="gemini-omni-1.2-flash">验证引擎：Google Flow</option>
                  </select>
                </div>
              </div>

              {visibleCategories.map((cat) => {
                const rawList = stylePresets[cat.key] || []
                const list = rawList.filter((item) => {
                  if (sourceFilter === 'douyin_viral') return item.source_type === 'douyin_viral'
                  if (sourceFilter === 'verified') return item.verification?.status === 'passed'
                  return true
                })
                const canVerify = cat.key !== 'backgrounds'
                return (
                  <div key={cat.key} className="space-y-2.5">
                    <div className="flex items-center justify-between gap-2 flex-wrap">
                      <div className="flex items-center gap-2">
                        <span className="text-xs font-semibold text-foreground">{cat.title}</span>
                        <span className="text-xs font-mono text-muted-foreground">{list.length} 项</span>
                      </div>
                      <span className="text-xs text-muted-foreground">{cat.hint}</span>
                    </div>
                    {list.length === 0 ? (
                      <div className="rounded-xl border border-dashed border-border bg-card/60 p-4 text-xs text-muted-foreground text-center">
                        当前筛选条件下暂无素材（可在「爆款资料库」导入抖音视频后自动提炼入库）
                      </div>
                    ) : (
                      <div className="grid grid-cols-1 md:grid-cols-2 xl:grid-cols-3 gap-3">
                        {list.map((item) => {
                          const ver = item.verification
                          const isRunning = ver?.status === 'running' || verifyingKey === `${cat.key}:${item.id}`
                          return (
                            <div
                              key={item.id}
                              className="rounded-xl bg-card border border-border hover:border-muted-foreground/50 p-3 flex gap-3 transition-colors"
                            >
                              {item.ref_image_url && (
                                <img
                                  src={item.ref_image_url}
                                  alt={item.name}
                                  className="w-16 h-24 rounded-lg object-cover bg-black border border-border shrink-0"
                                />
                              )}
                              <div className="min-w-0 flex-1 flex flex-col justify-between gap-2">
                                <div className="space-y-1.5">
                                  <div className="flex items-center justify-between gap-2">
                                    <div className="flex items-center gap-1.5 min-w-0 flex-wrap">
                                      {item.tag && (
                                        <span className={`px-1.5 py-0.5 rounded text-[11px] border shrink-0 ${cat.badge}`}>
                                          {item.tag}
                                        </span>
                                      )}
                                      {item.source_type === 'douyin_viral' && (
                                        <span className="px-1.5 py-0.5 rounded text-[10px] bg-info/10 text-info border border-info/25 shrink-0">
                                          爆款提炼
                                        </span>
                                      )}
                                      <span className="text-xs font-medium text-foreground truncate">{item.name}</span>
                                    </div>
                                    <div className="flex items-center gap-1.5 shrink-0">
                                      <span
                                        className={`text-[11px] px-1.5 py-0.5 rounded ${
                                          item.builtin ? 'bg-muted text-muted-foreground' : 'bg-foreground/8 text-foreground'
                                        }`}
                                      >
                                        {item.builtin ? '内置' : '自定义'}
                                      </span>
                                      {!item.builtin && (
                                        <button
                                          type="button"
                                          onClick={async () => {
                                            await api.deleteCustomPreset(cat.key, item.id)
                                            onToast(`已删除预设：${item.name}`)
                                            await onRefreshAll()
                                          }}
                                          title="删除该自定义卡片"
                                          className="cursor-pointer text-muted-foreground hover:text-danger"
                                        >
                                          <Trash2 className="w-3.5 h-3.5" />
                                        </button>
                                      )}
                                    </div>
                                  </div>
                                  {item.summary_zh && (
                                    <p className="text-xs text-foreground leading-relaxed line-clamp-2">{item.summary_zh}</p>
                                  )}
                                  <p className="text-xs text-muted-foreground leading-relaxed line-clamp-2">{item.prompt}</p>
                                </div>

                                {canVerify && (
                                  <div className="flex items-center justify-between gap-2 pt-2 border-t border-border/70 flex-wrap">
                                    <div className="flex items-center gap-1.5">
                                      {isRunning ? (
                                        <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded-full text-[11px] bg-info/10 text-info border border-info/25">
                                          <Loader2 className="w-3 h-3 animate-spin" />
                                          验证中...
                                        </span>
                                      ) : ver?.status === 'passed' ? (
                                        <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded-full text-[11px] bg-success/10 text-success border border-success/25">
                                          <CheckCircle2 className="w-3 h-3" />
                                          已验证通过
                                        </span>
                                      ) : ver?.status === 'failed' ? (
                                        <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded-full text-[11px] bg-danger/10 text-danger border border-danger/25">
                                          <XCircle className="w-3 h-3" />
                                          验证未通过
                                        </span>
                                      ) : (
                                        <span className="text-[11px] text-muted-foreground">未验证</span>
                                      )}
                                    </div>
                                    <div className="flex items-center gap-1.5">
                                      {ver?.video_url && (
                                        <button
                                          type="button"
                                          onClick={() => setVerifyPreview({ item, kindLabel: cat.title, ver })}
                                          className="cursor-pointer inline-flex items-center gap-1 px-2 py-1 rounded-md bg-muted hover:bg-accent text-foreground text-[11px]"
                                        >
                                          <Play className="w-3 h-3 text-info" />
                                          看验证片
                                        </button>
                                      )}
                                      <button
                                        type="button"
                                        disabled={isRunning}
                                        onClick={() => handleVerifyStyleItem(cat.key as any, item)}
                                        className="cursor-pointer inline-flex items-center gap-1 px-2 py-1 rounded-md border border-border bg-background hover:bg-muted text-foreground text-[11px] font-medium disabled:opacity-40"
                                      >
                                        <ShieldCheck className="w-3 h-3 text-success" />
                                        参考验证
                                      </button>
                                    </div>
                                  </div>
                                )}
                              </div>
                            </div>
                          )
                        })}
                      </div>
                    )}
                  </div>
                )
              })}

              {verifyPreview && (
                <div className="fixed inset-0 z-50 bg-black/55 backdrop-blur-sm flex items-center justify-center p-4">
                  <div className="w-full max-w-3xl max-h-[88vh] rounded-2xl bg-card border border-border overflow-hidden shadow-2xl flex flex-col">
                    <div className="px-5 py-3.5 border-b border-border flex items-center justify-between gap-2">
                      <div className="text-sm font-semibold text-foreground flex items-center gap-2 truncate">
                        <Film className="w-4 h-4 text-info shrink-0" />
                        <span className="truncate">
                          {verifyPreview.kindLabel}参考验证结果：{verifyPreview.item.name}
                        </span>
                      </div>
                      <button
                        type="button"
                        onClick={() => setVerifyPreview(null)}
                        className="cursor-pointer p-1 rounded-lg hover:bg-muted text-muted-foreground"
                      >
                        <X className="w-4 h-4" />
                      </button>
                    </div>
                    <div className="flex-1 overflow-y-auto p-5 space-y-4 text-xs">
                      <div className="flex items-center justify-between gap-2 flex-wrap">
                        <span className="font-mono text-muted-foreground">
                          验证引擎：{verifyPreview.ver.video_model || '-'} · 时间：{verifyPreview.ver.verified_at || '-'}
                        </span>
                        <span
                          className={`px-2.5 py-0.5 rounded-full font-medium border ${
                            verifyPreview.ver.status === 'passed'
                              ? 'bg-success/10 text-success border-success/25'
                              : 'bg-danger/10 text-danger border-danger/25'
                          }`}
                        >
                          {verifyPreview.ver.status === 'passed' ? '本地视觉 QA 通过 (PASS)' : '本地视觉 QA 未通过'}
                        </span>
                      </div>
                      {verifyPreview.ver.summary_zh && (
                        <div className="rounded-xl bg-background border border-border p-3 text-foreground leading-relaxed">
                          {verifyPreview.ver.summary_zh}
                        </div>
                      )}
                      {verifyPreview.ver.scores && Object.keys(verifyPreview.ver.scores).length > 0 && (
                        <div className="grid grid-cols-1 md:grid-cols-2 gap-1.5 text-[11px]">
                          {Object.entries(verifyPreview.ver.scores).map(([g, v]) => (
                            <div key={g} className="px-2.5 py-1.5 rounded-lg bg-muted border border-border">
                              <span className="font-mono font-semibold mr-1.5">{g}:</span>
                              <span className={String(v).toUpperCase().startsWith('PASS') ? 'text-success' : 'text-danger'}>{v}</span>
                            </div>
                          ))}
                        </div>
                      )}
                      <div className="flex items-start gap-4 flex-wrap">
                        {verifyPreview.ver.video_url && (
                          <video src={verifyPreview.ver.video_url} controls playsInline className="w-48 rounded-xl bg-black border border-border" />
                        )}
                        {verifyPreview.ver.qa_sheet_url && (
                          <img
                            src={verifyPreview.ver.qa_sheet_url}
                            alt="2fps QA 拼图"
                            className="flex-1 min-w-[240px] max-h-64 object-contain rounded-xl bg-black border border-border"
                          />
                        )}
                      </div>
                    </div>
                  </div>
                </div>
              )}
            </div>
          )
        })()}

        {section === 'pitfalls' && (
          <div className="space-y-5 max-w-6xl">
            <div className="rounded-2xl bg-card border border-border p-4 space-y-3 text-xs">
              <div className="text-sm font-semibold text-foreground flex items-center gap-2">
                <BookOpen className="w-4 h-4 text-warning" />
                手动新增避坑规则（自动注入本地 CLI 写词与 Preflight 护栏）
              </div>
              <div className="grid grid-cols-1 md:grid-cols-3 gap-2.5">
                <select
                  value={pfCat}
                  onChange={(e) => setPfCat(e.target.value)}
                  className="rounded-lg bg-background border border-border px-3 py-2 text-foreground"
                >
                  <option value="qa_face">qa_face (人脸/牙齿/表情)</option>
                  <option value="qa_collage">qa_collage (防拼图分屏)</option>
                  <option value="qa_outfit">qa_outfit (服装穿模)</option>
                  <option value="qa_motion">qa_motion (动作节奏)</option>
                  <option value="qa_text">qa_text (字幕水印)</option>
                  <option value="qa_artifact">qa_artifact (画质畸变)</option>
                  <option value="pipeline">pipeline (流程/API)</option>
                </select>
                <input
                  type="text"
                  placeholder="缺陷症状描述"
                  value={pfSymptom}
                  onChange={(e) => setPfSymptom(e.target.value)}
                  className="md:col-span-2 rounded-lg bg-background border border-border px-3 py-2 text-foreground"
                />
              </div>
              <div className="grid grid-cols-1 md:grid-cols-2 gap-2.5">
                <input
                  type="text"
                  placeholder="避坑铁律（下次生成必守）"
                  value={pfRule}
                  onChange={(e) => setPfRule(e.target.value)}
                  className="rounded-lg bg-background border border-border px-3 py-2 text-foreground"
                />
                <input
                  type="text"
                  placeholder="可选：Preflight 正则护栏（不匹配即自动拦截）"
                  value={pfGuard}
                  onChange={(e) => setPfGuard(e.target.value)}
                  className="rounded-lg bg-background border border-border px-3 py-2 text-foreground font-mono"
                />
              </div>
              <button
                type="button"
                onClick={handleAddPitfall}
                className="cursor-pointer inline-flex items-center gap-1.5 px-4 py-2 rounded-lg bg-primary hover:bg-primary/85 text-primary-foreground font-semibold"
              >
                <Plus className="w-3.5 h-3.5" />
                写入避坑台账
              </button>
            </div>

            <div className="rounded-2xl bg-card border border-border overflow-hidden">
              <table className="w-full text-left text-xs">
                <thead className="bg-card text-muted-foreground border-b border-border">
                  <tr>
                    <th className="py-3 px-4">编号</th>
                    <th className="py-3 px-3">分类</th>
                    <th className="py-3 px-3">症状</th>
                    <th className="py-3 px-3">避坑铁律</th>
                    <th className="py-3 px-3">状态</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-border">
                  {pitfalls.map((p) => (
                    <tr key={p.id} className={p.status === 'archived' ? 'opacity-45' : ''}>
                      <td className="py-3 px-4 font-mono text-warning whitespace-nowrap">
                        {p.id} <span className="text-muted-foreground">x{p.occurrences}</span>
                      </td>
                      <td className="py-3 px-3 font-mono text-foreground whitespace-nowrap">{p.category}</td>
                      <td className="py-3 px-3 text-foreground max-w-xs">{p.symptom}</td>
                      <td className="py-3 px-3 text-foreground max-w-md">
                        <div>{p.prevention_rule}</div>
                        {p.prompt_guardrail && (
                          <div className="mt-1 font-mono text-[11px] text-info break-all">
                            regex: {p.prompt_guardrail}
                          </div>
                        )}
                      </td>
                      <td className="py-3 px-3 whitespace-nowrap">
                        <button
                          type="button"
                          onClick={async () => {
                            await api.togglePitfall(p.id, p.status === 'active' ? 'archived' : 'active')
                            await onRefreshAll()
                          }}
                          className={`cursor-pointer px-2.5 py-1 rounded-full text-[11px] border ${
                            p.status === 'active'
                              ? 'bg-success/8 text-success border-success/20'
                              : 'bg-muted text-muted-foreground border-border'
                          }`}
                        >
                          {p.status === 'active' ? '生效中' : '已归档'}
                        </button>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </div>
        )}

        {section === 'plugins' && (
          <div className="space-y-5 max-w-6xl">
            <div className="rounded-2xl bg-card border border-border p-4 flex items-center justify-between gap-4 flex-wrap">
              <div className="space-y-1">
                <div className="text-sm font-semibold text-foreground flex items-center gap-2">
                  <Plug className="w-4 h-4 text-info" />
                  可热插拔视频处理插件系统（共 {plugins.length} 个插件）
                </div>
                <p className="text-xs text-muted-foreground">
                  所有视频解析、压制、抽帧、爆款拆解、表情切格与元数据封装均已解耦为独立可插拔插件，支持随时开关或向目录放入自定义 `.py` 插件后热重载生效。
                </p>
                {pluginsDir && (
                  <div className="text-[11px] font-mono text-muted-foreground">
                    插件目录：{pluginsDir}
                  </div>
                )}
              </div>
              <button
                type="button"
                disabled={reloadingPlugins}
                onClick={async () => {
                  setReloadingPlugins(true)
                  try {
                    const res = await api.reloadPlugins()
                    setPlugins(res.plugins || [])
                    setPluginsDir(res.plugins_dir || '')
                    onToast(`已热重载插件目录，共发现 ${res.plugins.length} 个视频处理插件`)
                  } catch (err: any) {
                    onToast(err.message || '热重载失败', true)
                  } finally {
                    setReloadingPlugins(false)
                  }
                }}
                className="cursor-pointer inline-flex items-center gap-1.5 px-3.5 py-2 rounded-xl bg-primary hover:bg-primary/85 text-primary-foreground text-xs font-semibold disabled:opacity-50"
              >
                {reloadingPlugins ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : <RefreshCw className="w-3.5 h-3.5" />}
                热重载插件目录
              </button>
            </div>

            <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
              {plugins.map((pl) => (
                <div
                  key={pl.id}
                  className={`rounded-2xl bg-card border p-4 flex flex-col justify-between gap-3 transition-all ${
                    pl.enabled ? 'border-border' : 'border-border/60 opacity-70'
                  }`}
                >
                  <div className="space-y-2">
                    <div className="flex items-start justify-between gap-3">
                      <div className="min-w-0">
                        <div className="flex items-center gap-2 flex-wrap">
                          <span className="text-sm font-semibold text-foreground">{pl.name}</span>
                          <span className="px-2 py-0.5 rounded-full bg-muted border border-border text-[10px] text-muted-foreground">
                            {pl.stage_label}
                          </span>
                          <span className="font-mono text-[10px] text-muted-foreground">v{pl.version}</span>
                        </div>
                        <div className="font-mono text-[11px] text-muted-foreground mt-0.5 truncate">
                          {pl.id} · {pl.filename}
                        </div>
                      </div>

                      {pl.locked_enabled ? (
                        <span
                          title="安全策略锁定：本地模型 QA 门禁不可关闭"
                          className="shrink-0 inline-flex items-center gap-1 px-2.5 py-1 rounded-full bg-success/10 text-success border border-success/25 text-[11px] font-medium"
                        >
                          <Lock className="w-3 h-3" />
                          安全锁定
                        </span>
                      ) : (
                        <button
                          type="button"
                          onClick={async () => {
                            try {
                              const res = await api.updatePlugin(pl.id, { enabled: !pl.enabled })
                              setPlugins(res.plugins || [])
                              onToast(`插件【${pl.name}】已${!pl.enabled ? '插入启用' : '拔出禁用'}`)
                            } catch (err: any) {
                              onToast(err.message || '切换插件状态失败', true)
                            }
                          }}
                          className={`cursor-pointer shrink-0 px-3 py-1 rounded-full text-[11px] font-medium border transition-colors ${
                            pl.enabled
                              ? 'bg-success/10 text-success border-success/30 hover:bg-danger/10 hover:text-danger hover:border-danger/30'
                              : 'bg-muted text-muted-foreground border-border hover:bg-success/10 hover:text-success'
                          }`}
                        >
                          {pl.enabled ? '已启用 · 点击拔出' : '已禁用 · 点击启用'}
                        </button>
                      )}
                    </div>

                    <p className="text-xs text-muted-foreground leading-relaxed">{pl.description}</p>

                    {pl.error && (
                      <div className="rounded-lg bg-danger/10 border border-danger/25 px-2.5 py-1.5 text-[11px] text-danger">
                        {pl.error}
                      </div>
                    )}
                  </div>

                  {Object.keys(pl.config || {}).length > 0 && (
                    <div className="pt-2.5 border-t border-border flex items-center gap-1.5 flex-wrap text-[11px] font-mono text-muted-foreground">
                      {Object.entries(pl.config).map(([k, v]) => (
                        <span key={k} className="px-2 py-0.5 rounded bg-background border border-border">
                          {k}={String(v)}
                        </span>
                      ))}
                    </div>
                  )}
                </div>
              ))}
            </div>
          </div>
        )}
      </div>
    </div>
  )
}
