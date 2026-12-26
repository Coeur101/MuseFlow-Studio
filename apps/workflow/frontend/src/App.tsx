import React, { useCallback, useEffect, useRef, useState } from 'react'
import type { Edge, Node } from '@xyflow/react'
import {
  Activity,
  Film,
  Layers,
  Lock,
  Moon,
  Sun,
  Settings,
  Sparkles,
  Wand2,
  Workflow,
  X,
} from 'lucide-react'
import { api, subscribeRunEvents } from './api'
import { AutoStudioView } from './components/AutoStudioView'
import { IconAction } from './components/IconAction'
import { FinishedLibraryView } from './components/FinishedLibraryView'
import { PresetsAndAssetsView } from './components/PresetsAndAssetsView'
import { RunsAndQaView } from './components/RunsAndQaView'
import { SettingsModal } from './components/SettingsModal'
import { ViralLibraryView } from './components/ViralLibraryView'
import { WorkflowCanvas } from './components/WorkflowCanvas'
import type {
  Candidate,
  CharacterModel,
  CliInfo,
  GachaBatch,
  GachaCard,
  LegacyJob,
  MuseCloudVideo,
  OutputAsset,
  PitfallEntry,
  PromptTemplatesBundle,
  StylePresetsBundle,
  WorkflowPreset,
  WorkflowRun,
} from './types'

type NavTab = 'auto' | 'canvas' | 'viral' | 'finished' | 'presets' | 'runs'

export default function App() {
  const [dark, setDark] = useState(() => {
    try { return localStorage.getItem('museflow-theme') === 'dark' }
    catch { return false }
  })
  const [remixId, setRemixId] = useState('')
  const [tab, setTab] = useState<NavTab>(() => location.hash === '#daily' ? 'viral' : 'auto')
  const [workflows, setWorkflows] = useState<WorkflowPreset[]>([])
  const [gachaBatches, setGachaBatches] = useState<GachaBatch[]>([])
  const [activeWorkflowId, setActiveWorkflowId] = useState<string>('')
  const [nodes, setNodes] = useState<Node<Record<string, any>>[]>([])
  const [edges, setEdges] = useState<Edge[]>([])

  const [activeRun, setActiveRun] = useState<WorkflowRun | null>(null)
  const [runs, setRuns] = useState<WorkflowRun[]>([])
  const [legacyJobs, setLegacyJobs] = useState<LegacyJob[]>([])

  const [candidates, setCandidates] = useState<Candidate[]>([])
  const [characters, setCharacters] = useState<CharacterModel[]>([])
  const [outputs, setOutputs] = useState<OutputAsset[]>([])
  const [museVideos, setMuseVideos] = useState<MuseCloudVideo[]>([])
  const [museCategories, setMuseCategories] = useState<{ name: string; count: number }[]>([])
  const [museRefreshing, setMuseRefreshing] = useState(false)
  const [stylePresets, setStylePresets] = useState<StylePresetsBundle>({
    outfits: [],
    backgrounds: [],
    makeups: [],
    expressions: [],
    actions: [],
    cameras: [],
  })
  const [promptTemplates, setPromptTemplates] = useState<PromptTemplatesBundle | null>(null)
  const [pitfalls, setPitfalls] = useState<PitfallEntry[]>([])
  const [models, setModels] = useState<{ id: string; label: string }[]>([])
  const [clis, setClis] = useState<CliInfo[]>([])
  const [activeAgent, setActiveAgent] = useState<string>('agy')

  const [museOk, setMuseOk] = useState<boolean | null>(null)
  const [cliOk, setCliOk] = useState<{ ok: boolean; label: string } | null>(null)
  const [settingsOpen, setSettingsOpen] = useState(false)
  const [lightbox, setLightbox] = useState<{ url: string; title: string } | null>(null)
  const [toast, setToast] = useState<{ msg: string; err: boolean } | null>(null)

  const unsubRef = useRef<(() => void) | null>(null)
  const toastTimerRef = useRef<number | null>(null)

  const showToast = useCallback((msg: string, err = false) => {
    setToast({ msg, err })
    if (toastTimerRef.current) window.clearTimeout(toastTimerRef.current)
    toastTimerRef.current = window.setTimeout(() => setToast(null), 4200)
  }, [])

  const applyWorkflowToCanvas = useCallback((wf: WorkflowPreset) => {
    setActiveWorkflowId(wf.id)
    setNodes(structuredClone(wf.nodes || []))
    setEdges(structuredClone(wf.edges || []))
    setActiveRun(null)
  }, [])

  const refreshCore = useCallback(async () => {
    const [wfRes, candRes, charRes, outRes, presetRes, tplRes, pfRes, runsRes, jobsRes, gachaRes] = await Promise.all([
      api.listWorkflows(),
      api.listCandidates(),
      api.listCharacters(),
      api.listOutputs(),
      api.getStylePresets(),
      api.getPromptTemplates(),
      api.listPitfalls(),
      api.listRuns(),
      api.listJobs(),
      api.listGachaBatches().catch(() => ({ ok: true, batches: [] })),
    ])
    setWorkflows(wfRes.workflows || [])
    setCandidates(candRes.candidates || [])
    setCharacters(charRes.characters || [])
    setOutputs(outRes.outputs || [])
    setStylePresets(presetRes)
    setPromptTemplates(tplRes.templates || null)
    setPitfalls(pfRes.entries || [])
    setRuns(runsRes.runs || [])
    setLegacyJobs(jobsRes.jobs || [])
    setGachaBatches(gachaRes.batches || [])

    if (!activeWorkflowId && wfRes.workflows?.length) {
      const def = wfRes.workflows.find((w) => w.id === 'preset_exact_replica') || wfRes.workflows[0]
      setActiveWorkflowId(def.id)
      const clonedNodes = structuredClone(def.nodes || [])
      setNodes(clonedNodes)
      setEdges(structuredClone(def.edges || []))
    }
  }, [activeWorkflowId])

  const refreshMuseVideos = useCallback(
    async (force = false) => {
      setMuseRefreshing(true)
      try {
        const res = await api.listMuseVideos(force, force)
        setMuseVideos(res.media || [])
        setMuseCategories(res.categories || [])
      } catch (err: any) {
        if (force) showToast(err.message || '刷新 Muse 云端成品失败', true)
      } finally {
        setMuseRefreshing(false)
      }
    },
    [showToast],
  )

  const refreshHealth = useCallback(async () => {
    const [ms, cs, cl, md] = await Promise.allSettled([
      api.museStatus(),
      api.cliStatus(),
      api.detectClis(),
      api.listModels(),
    ])
    if (ms.status === 'fulfilled') setMuseOk(Boolean(ms.value.ok))
    else setMuseOk(false)
    if (cs.status === 'fulfilled') {
      setCliOk({
        ok: Boolean(cs.value.ok),
        label: cs.value.ok ? `${cs.value.cli_kind} ${cs.value.version}` : 'CLI 未就绪',
      })
      if (cs.value.cli_kind) {
        setActiveAgent(cs.value.cli_kind)
      }
    }
    if (cl.status === 'fulfilled') setClis(cl.value.clis || [])
    if (md.status === 'fulfilled') setModels(md.value.models || [])
  }, [])

  const handleChangeAgent = useCallback(
    async (agentId: string) => {
      const target = clis.find((c) => c.id === agentId)
      if (!target || !target.installed) return
      setActiveAgent(agentId)
      try {
        await api.saveSettings({
          gemini_cli_bin: target.resolved || target.bin,
          ...(agentId !== 'agy' ? { gemini_model: '' } : {}),
        })
        await refreshHealth()
        showToast(`已切换本地 Agent：${target.label} (${target.version})`)
      } catch (err: any) {
        showToast(err.message || '切换本地 Agent 失败', true)
      }
    },
    [clis, refreshHealth, showToast],
  )

  useEffect(() => {
    refreshCore().catch(() => showToast('工作台数据加载失败，请检查本地服务后刷新页面', true))
    refreshMuseVideos(false).catch(() => {})
    refreshHealth().catch(() => {})
    return () => {
      unsubRef.current?.()
    }
  }, []) // eslint-disable-line react-hooks/exhaustive-deps

  // Light background poll for downloading candidates
  useEffect(() => {
    const timer = window.setInterval(async () => {
      const hasDownloading = candidates.some((c) => c.status === 'queued' || c.status === 'downloading' || c.asset_extract_status === 'extracting' || c.analysis_status === 'running')
      const hasLegacyActive = legacyJobs.some((j) => ['queued', 'running', 'qa_running'].includes(j.status))
      if (hasDownloading || hasLegacyActive) {
        try {
          const [cRes, jRes, oRes] = await Promise.all([api.listCandidates(), api.listJobs(), api.listOutputs()])
          setCandidates(cRes.candidates || [])
          if (hasDownloading && cRes.candidates.some(c => c.asset_extract_status === 'done')) {
            setStylePresets(await api.getStylePresets())
          }
          setLegacyJobs(jRes.jobs || [])
          setOutputs(oRes.outputs || [])
        } catch {
          // silent
        }
      }
    }, 3500)
    return () => window.clearInterval(timer)
  }, [candidates, legacyJobs])

  const handleSaveWorkflow = async (asNew: boolean, name?: string, description?: string) => {
    try {
      const cur = workflows.find((w) => w.id === activeWorkflowId)
      if (!asNew && cur && !cur.builtin) {
        const res = await api.updateWorkflow(cur.id, { nodes, edges })
        setWorkflows((prev) => prev.map((w) => (w.id === cur.id ? res.workflow : w)))
        showToast(`已保存预设修改：${res.workflow.name}`)
      } else {
        const finalName = name?.trim() || `${cur?.name || '我的工作流'} (${new Date().toLocaleTimeString('zh-CN', { hour12: false })})`
        const res = await api.createWorkflow({
          name: finalName,
          description: description || cur?.description || '',
          tags: ['自定义预设'],
          nodes,
          edges,
        })
        setWorkflows((prev) => [res.workflow, ...prev])
        setActiveWorkflowId(res.workflow.id)
        showToast(`已保存新预设：${res.workflow.name}`)
      }
    } catch (err: any) {
      showToast(err.message || '保存预设失败', true)
    }
  }

  const handleRunWorkflow = async (opts?: { targetNodeId?: string; fromNodeId?: string }) => {
    try {
      const cur = workflows.find((w) => w.id === activeWorkflowId)
      const res = await api.runWorkflow({
        workflow_id: activeWorkflowId,
        workflow_name: cur?.name || '自定义工作流',
        nodes,
        edges,
        target_node_id: opts?.targetNodeId || '',
        from_node_id: opts?.fromNodeId || '',
        base_run_id: opts?.targetNodeId || opts?.fromNodeId ? activeRun?.id || '' : '',
      })
      const run = res.run
      setActiveRun(run)
      setRuns((prev) => [run, ...prev.filter((r) => r.id !== run.id)])

      unsubRef.current?.()
      unsubRef.current = subscribeRunEvents(run.id, (ev) => {
        if (ev.type === 'snapshot' && ev.run) {
          setActiveRun(ev.run)
        } else if (ev.type === 'log') {
          setActiveRun((prev) =>
            prev
              ? {
                  ...prev,
                  logs: [...(prev.logs || []), { time: ev.time, node_id: ev.node_id, level: ev.level, text: ev.text }].slice(-400),
                }
              : prev,
          )
        } else if (ev.type === 'node_state') {
          setActiveRun((prev) => {
            if (!prev) return prev
            const curNs = prev.node_states?.[ev.node_id] || { status: 'idle', logs: [] }
            return {
              ...prev,
              node_states: {
                ...prev.node_states,
                [ev.node_id]: {
                  ...curNs,
                  status: ev.status,
                  output: ev.output !== undefined ? ev.output : curNs.output,
                  error: ev.error ?? curNs.error,
                  duration_sec: ev.duration_sec ?? curNs.duration_sec,
                },
              },
            }
          })
        } else if (ev.type === 'run_done') {
          api.getRun(run.id).then((r) => {
            setActiveRun(r.run)
            setRuns((prev) => [r.run, ...prev.filter((x) => x.id !== r.run.id)])
          })
          api.listOutputs().then((o) => setOutputs(o.outputs || []))
          api.listPitfalls().then((p) => setPitfalls(p.entries || []))
          if (ev.status === 'completed') {
            showToast('工作流执行完成！请查看产出或前往成品库预览')
          } else if (ev.status === 'failed') {
            showToast(ev.error || '工作流执行中止，请查看终端日志', true)
          }
        }
      })
    } catch (err: any) {
      showToast(err.message || '启动工作流失败', true)
    }
  }

  const handleCancelRun = async () => {
    if (!activeRun) return
    await api.cancelRun(activeRun.id)
    showToast('已发送停止运行信号')
  }

  const handleLoadCandidateToCanvas = (cand: Candidate, mode: 'exact_replica' | 'similar_type') => {
    const targetTplId = mode === 'similar_type' ? 'preset_similar_type' : 'preset_exact_replica'
    const tpl = workflows.find((w) => w.id === targetTplId)
    if (!tpl) return showToast('找不到对应的工作流模板', true)
    if (tpl) {
      const nextNodes = structuredClone(tpl.nodes || []).map((n) => {
        if (n.type === 'viral_source') {
          return { ...n, data: { ...n.data, candidate_id: cand.id, douyin_url: '' } }
        }
        if (n.type === 'style_transform' || n.type === 'muse_generate') {
          const dur = Math.max(4, Math.min(30, Math.round(cand.duration || 10)))
          return { ...n, data: { ...n.data, generation_mode: mode, duration: dur } }
        }
        return n
      })
      setActiveWorkflowId(tpl.id)
      setNodes(nextNodes)
      setEdges(structuredClone(tpl.edges || []))
      setActiveRun(null)
    }
    setTab('canvas')
    showToast(`已将《${cand.title.slice(0, 20)}》载入【${mode === 'similar_type' ? '同类二创' : '动作复刻'}】画布`)
  }

  const handleSendCloudVideoToCanvas = (v: MuseCloudVideo) => {
    const tpl = workflows.find((w) => w.id === 'preset_cloud_qa')
    if (tpl) {
      const nextNodes = structuredClone(tpl.nodes || []).map((n) => {
        if (n.type === 'muse_cloud_source') {
          return {
            ...n,
            data: {
              ...n.data,
              existing_job_id: '',
              cloud_name: v.name,
              folder: v.folder,
              local_name: v.local_name,
              category: v.category,
              prompt: v.prompt,
            },
          }
        }
        return n
      })
      setActiveWorkflowId(tpl.id)
      setNodes(nextNodes)
      setEdges(structuredClone(tpl.edges || []))
      setActiveRun(null)
    }
    setTab('canvas')
    showToast(`已将云端成品 ${v.name} 载入【强制本地模型验收】画布`)
  }

  const handleOpenGachaCardInCanvas = (card: GachaCard, batch: GachaBatch) => {
    if (batch.workflow_id) setActiveWorkflowId(batch.workflow_id)
    setNodes(structuredClone(card.nodes || []))
    setEdges(structuredClone(card.edges || []))
    setActiveRun(null)
    setTab('canvas')
    showToast(`已将【${card.title}】的工作流节点载入画布（来源：${batch.workflow_name || batch.id}）`)
  }

  const handleOpenWorkflowById = async (workflowId: string) => {
    let target = workflows.find((w) => w.id === workflowId)
    if (!target) {
      try {
        const res = await api.listWorkflows()
        setWorkflows(res.workflows || [])
        target = (res.workflows || []).find((w) => w.id === workflowId)
      } catch {
        // silent
      }
    }
    if (!target) {
      showToast('未找到对应工作流（可能已被删除）', true)
      return
    }
    applyWorkflowToCanvas(target)
    setTab('canvas')
    showToast(`已打开工作流：${target.name}`)
  }

  const handleGachaCurrentWorkflow = async (count = 2) => {
    try {
      const cur = workflows.find((w) => w.id === activeWorkflowId)
      let wfId = activeWorkflowId
      let wfName = cur?.name || '自定义工作流'
      if (!wfId) {
        const created = await api.createWorkflow({
          name: `画布工作流 (${new Date().toLocaleTimeString('zh-CN', { hour12: false })})`,
          description: '从工作流画布一键抽卡自动保存',
          tags: ['画布抽卡'],
          nodes,
          edges,
        })
        wfId = created.workflow.id
        wfName = created.workflow.name
        setWorkflows((prev) => [created.workflow, ...prev])
        setActiveWorkflowId(wfId)
      }
      const res = await api.runWorkflowGacha(wfId, {
        nodes,
        edges,
        workflow_name: wfName,
        count,
      })
      setGachaBatches((prev) => [res.batch, ...prev.filter((b) => b.id !== res.batch.id)])
      setTab('auto')
      showToast(`已基于工作流「${wfName}」启动 ${res.batch.count} 条视频`)
    } catch (err: any) {
      showToast(err.message || '生成失败', true)
    }
  }

  const navItems: { id: NavTab; label: string; shortLabel: string; icon: React.ComponentType<{ className?: string }>; badge?: number }[] = [
    { id: 'viral', label: '抖音选片与拆解', shortLabel: '选片', icon: Film, badge: candidates.length },
    { id: 'auto', label: '视频创作', shortLabel: '创作', icon: Wand2, badge: gachaBatches.length },
    { id: 'presets', label: '人物与素材', shortLabel: '素材', icon: Layers, badge: workflows.length },
    { id: 'canvas', label: '工作流画布', shortLabel: '画布', icon: Workflow },
    { id: 'runs', label: '运行与验收', shortLabel: '验收', icon: Activity, badge: runs.length + legacyJobs.length },
    { id: 'finished', label: '成片库', shortLabel: '成片', icon: Sparkles, badge: outputs.length },
  ]

  return (
    <div data-theme={dark ? 'dark' : 'light'} className="flex flex-col h-dvh bg-background text-foreground overflow-hidden">
      <header className="studio-header">
        <div className="brand" title="MuseFlow 本地工作室">
          <svg width="32" height="32" viewBox="0 0 32 32" aria-hidden>
            <rect width="32" height="32" rx="9" fill="currentColor" />
            <path d="M6 21 12 10h4l-6 11zm7 0 6-11h4l-6 11zm7 0 4-7 2 7z" fill="var(--background)" />
          </svg>
          <span>MuseFlow</span>
        </div>
        <nav aria-label="工作台">
          {navItems.map(({id, label, shortLabel, icon: Icon, badge}) => (
            <button key={id} type="button" title={badge ? label + ` (${badge})` : label} onClick={() => { if (id !== tab) setRemixId(''); setTab(id) }}
              aria-current={tab === id ? 'page' : undefined}>
              <Icon className="size-4" />
              <span>{shortLabel}</span>
              {!!badge && <span className="sr-only">，{badge} 项</span>}
            </button>
          ))}
        </nav>
        <div className="ml-auto flex items-center gap-1">
          <span className="hidden xl:flex items-center gap-1.5 text-xs text-muted-foreground mr-3" title="仅允许本机访问">
            <Lock className="size-4" /><span className="sr-only">仅本地</span>
          </span>
          <IconAction label={dark ? '切换浅色' : '切换深色'}
            onClick={() => {
              setDark(!dark)
              try { localStorage.setItem('museflow-theme', dark ? 'light' : 'dark') }
              catch { /* 禁止本地存储时仅在本次会话中切换 */ }
            }}>
            {dark ? <Sun /> : <Moon />}
          </IconAction>
          <button type="button" className="tool relative settings-trigger" aria-label="设置" onClick={() => setSettingsOpen(true)}
            title={'设置 · Muse2API ' + (museOk == null ? '检测中' : museOk ? '在线' : '离线') + ' · ' + (cliOk?.label || 'CLI 检测中')}>
            <Settings />
            <span className={'health ' + (museOk === false || cliOk?.ok === false ? 'bg-amber-500' : museOk && cliOk?.ok ? 'bg-emerald-500' : 'bg-muted-foreground')} />
          </button>
        </div>
      </header>
      <main className="flex-1 min-h-0 overflow-hidden">
        {tab === 'auto' && (
          <AutoStudioView
            initialCandidateId={remixId}
            onBrowse={() => setTab('viral')}
            candidates={candidates}
            characters={characters}
            clis={clis}
            activeAgent={activeAgent}
            onChangeAgent={handleChangeAgent}
            stylePresets={stylePresets}
            batches={gachaBatches}
            onBatchesChange={setGachaBatches}
            onWorkflowCreated={(wf) => {
              setWorkflows((prev) => [wf, ...prev.filter((x) => x.id !== wf.id)])
            }}
            onOpenWorkflowById={handleOpenWorkflowById}
            onRefreshWorkflows={async () => {
              const r = await api.listWorkflows()
              setWorkflows(r.workflows || [])
            }}
            onRefreshCharacters={async () => {
              const r = await api.listCharacters()
              setCharacters(r.characters || [])
            }}
            onRefreshCandidates={async () => {
              const r = await api.listCandidates()
              setCandidates(r.candidates || [])
            }}
            onRefreshOutputs={async () => {
              const r = await api.listOutputs()
              setOutputs(r.outputs || [])
            }}
            onOpenCardInCanvas={handleOpenGachaCardInCanvas}
            onOpenFinishedLibrary={() => setTab('finished')}
            onPreviewImage={(url, title) => setLightbox({ url, title })}
            onToast={showToast}
          />
        )}

        {tab === 'canvas' && (
          <WorkflowCanvas
            workflows={workflows}
            activeWorkflowId={activeWorkflowId}
            nodes={nodes}
            edges={edges}
            setNodes={setNodes}
            setEdges={setEdges}
            activeRun={activeRun}
            candidates={candidates}
            characters={characters}
            museVideos={museVideos}
            legacyJobs={legacyJobs}
            stylePresets={stylePresets}
            promptTemplates={promptTemplates}
            models={models}
            clis={clis}
            onSelectWorkflow={applyWorkflowToCanvas}
            onSaveWorkflow={handleSaveWorkflow}
            onRunWorkflow={handleRunWorkflow}
            onGachaWorkflow={handleGachaCurrentWorkflow}
            onCancelRun={handleCancelRun}
            onRefreshCharacters={async () => {
              const r = await api.listCharacters()
              setCharacters(r.characters || [])
            }}
            onPreviewImage={(url, title) => setLightbox({ url, title })}
            onToast={showToast}
          />
        )}

        {tab === 'viral' && (
          <ViralLibraryView
            candidates={candidates}
            onRefresh={async () => {
              const [r, styles] = await Promise.all([api.listCandidates(), api.getStylePresets()])
              setStylePresets(styles)
              setCandidates(r.candidates || [])
            }}
            onRemix={(id) => {
              setRemixId(id)
              setTab('auto')
            }}
            onLoadToCanvas={handleLoadCandidateToCanvas}
            onPreviewImage={(url, title) => setLightbox({ url, title })}
            onToast={showToast}
          />
        )}

        {tab === 'finished' && (
          <FinishedLibraryView
            outputs={outputs}
            museVideos={museVideos}
            museCategories={museCategories}
            museRefreshing={museRefreshing}
            onRefreshOutputs={async () => {
              const r = await api.listOutputs()
              setOutputs(r.outputs || [])
            }}
            onRefreshMuse={refreshMuseVideos}
            onSendCloudToQaCanvas={handleSendCloudVideoToCanvas}
            onToast={showToast}
          />
        )}

        {tab === 'presets' && (
          <PresetsAndAssetsView
            workflows={workflows}
            characters={characters}
            stylePresets={stylePresets}
            pitfalls={pitfalls}
            onOpenWorkflow={(wf) => {
              applyWorkflowToCanvas(wf)
              setTab('canvas')
              showToast(`已载入预设：${wf.name}`)
            }}
            onGachaWorkflow={async (wf) => {
              try {
                const res = await api.runWorkflowGacha(wf.id, { count: 2 })
                setGachaBatches((prev) => [res.batch, ...prev.filter((b) => b.id !== res.batch.id)])
                setTab('auto')
                showToast(`已基于工作流「${wf.name}」启动 ${res.batch.count} 条视频`)
              } catch (err: any) {
                showToast(err.message || '请检查参考视频与节点配置', true)
              }
            }}
            onRefreshAll={refreshCore}
            onToast={showToast}
          />
        )}

        {tab === 'runs' && (
          <RunsAndQaView
            runs={runs}
            legacyJobs={legacyJobs}
            onRefresh={refreshCore}
            onPreviewImage={(url, title) => setLightbox({ url, title })}
            onToast={showToast}
          />
        )}
      </main>

      {/* Settings Modal */}
      {settingsOpen && <SettingsModal
        open={settingsOpen}
        onClose={() => setSettingsOpen(false)}
        onSaved={async () => {
          await refreshHealth()
          await refreshMuseVideos(false)
        }}
        onToast={showToast}
      />}

      {/* Image / Contact Sheet Lightbox */}
      {lightbox && (
        <div
          onClick={() => setLightbox(null)}
          className="fixed inset-0 z-50 bg-black/85 backdrop-blur-sm flex items-center justify-center p-6"
        >
          <div
            onClick={(e) => e.stopPropagation()}
            className="max-w-5xl max-h-[90vh] flex flex-col rounded-2xl bg-card border border-border overflow-hidden shadow-lg"
          >
            <div className="px-4 py-3 border-b border-border flex items-center justify-between gap-4">
              <span className="text-xs font-semibold text-foreground truncate">{lightbox.title}</span>
              <button
                type="button"
                onClick={() => setLightbox(null)}
                className="cursor-pointer p-1 text-muted-foreground hover:text-foreground"
              >
                <X className="w-4 h-4" />
              </button>
            </div>
            <div className="overflow-auto p-3 bg-black">
              <img src={lightbox.url} alt={lightbox.title} className="max-w-full h-auto rounded-lg" />
            </div>
          </div>
        </div>
      )}

      {/* Toast Notification */}
      {toast && (
        <div
          role={toast.err ? "alert" : "status"}
          className={`toast fixed bottom-5 right-5 z-50 max-w-md px-4 py-3 rounded-xl border text-xs font-medium shadow-lg backdrop-blur-md transition-all ${
            toast.err
              ? 'bg-card border-danger/40 text-danger'
              : 'bg-card border-border text-foreground'
          }`}
        >
          {toast.msg}
        </div>
      )}
    </div>
  )
}
