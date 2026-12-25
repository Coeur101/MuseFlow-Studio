import React, { useCallback, useMemo, useRef, useState } from 'react'
import {
  addEdge,
  Background,
  BackgroundVariant,
  BaseEdge,
  type EdgeProps,
  Controls,
  useViewport,
  MiniMap,
  ReactFlow,
  ReactFlowProvider,
  useReactFlow,
  type Connection,
  type Edge,
  type EdgeChange,
  type Node,
  type NodeChange,
  applyEdgeChanges,
  applyNodeChanges,
} from '@xyflow/react'
import {
  ChevronDown,
  ChevronUp,
  Download,
  FolderPlus,
  LayoutGrid,
  Loader2,
  PanelLeftClose,
  PanelLeftOpen,
  Play,
  Search, CircleHelp, ShieldCheck, Boxes, Cable,
  Save,
  Square,
  Terminal,
  Upload,
  Wand2,
} from 'lucide-react'
import { autoLayoutGraph, NODE_SPECS, PALETTE_GROUPS, PORT_COLORS } from '../nodeCatalog'
import type {
  Candidate,
  CharacterModel,
  CliInfo,
  LegacyJob,
  MuseCloudVideo,
  NodeState,
  PromptTemplatesBundle,
  RunLogEntry,
  StudioNodeType,
  StylePresetsBundle,
  WorkflowPreset,
  WorkflowRun,
} from '../types'
import { IconAction } from './IconAction'
import { NodeInspector } from './NodeInspector'
import { NodeIcon, StudioNode, StudioRuntimeCtx } from './StudioNode'

const motionDuration = (ms: number) => window.matchMedia('(prefers-reduced-motion: reduce)').matches ? 0 : ms

const NODE_TYPES = {
  viral_source: StudioNode,
  muse_cloud_source: StudioNode,
  character_model: StudioNode,
  style_transform: StudioNode,
  cli_prompt: StudioNode,
  muse_generate: StudioNode,
  local_model_qa: StudioNode,
  metadata_package: StudioNode,
}

interface CanvasProps {
  workflows: WorkflowPreset[]
  activeWorkflowId: string
  nodes: Node<Record<string, any>>[]
  edges: Edge[]
  setNodes: React.Dispatch<React.SetStateAction<Node<Record<string, any>>[]>>
  setEdges: React.Dispatch<React.SetStateAction<Edge[]>>
  activeRun: WorkflowRun | null
  candidates: Candidate[]
  characters: CharacterModel[]
  museVideos: MuseCloudVideo[]
  legacyJobs: LegacyJob[]
  stylePresets: StylePresetsBundle
  promptTemplates: PromptTemplatesBundle | null
  models: { id: string; label: string }[]
  clis: CliInfo[]
  onSelectWorkflow: (wf: WorkflowPreset) => void
  onSaveWorkflow: (asNew: boolean, name?: string, description?: string) => Promise<void>
  onRunWorkflow: (opts?: { targetNodeId?: string; fromNodeId?: string }) => Promise<void>
  onGachaWorkflow?: (count?: number) => Promise<void>
  onCancelRun: () => Promise<void>
  onRefreshCharacters: () => Promise<void>
  onPreviewImage: (url: string, title: string) => void
  onToast: (msg: string, isErr?: boolean) => void
}

// 跨列的线沿中间节点的外沿走，避免从卡片背后穿过。
function BypassEdge({ id, sourceX, sourceY, targetX, targetY, data, style }: EdgeProps) {
  const lane = Number(data?.lane)
  const start = sourceX + 25
  const end = targetX - 25
  // 用圆角连接横向与纵向线段。
  const turn = (x: number, y: number, dx: number, dy: number) => ['Q', x, y, x + dx, y + dy]
  const r1 = Math.min(14, Math.abs(sourceY - lane) / 2) * Math.sign(lane - sourceY)
  const r2 = Math.min(14, Math.abs(targetY - lane) / 2) * Math.sign(targetY - lane)
  const d = [
    'M', sourceX, sourceY, 'H', start - 14, ...turn(start, sourceY, 0, r1),
    'V', lane - r1, ...turn(start, lane, 14, 0),
    'H', end - 14, ...turn(end, lane, 0, r2),
    'V', targetY - r2, ...turn(end, targetY, 14, 0), 'H', targetX,
  ].join(' ')
  return <BaseEdge id={id} path={d} style={style} />
}

const EDGE_TYPES = { bypass: BypassEdge }

const shortNames: Record<StudioNodeType, string> = {
  viral_source: '参考视频', muse_cloud_source: '云端成品', character_model: '基础人模',
  style_transform: '造型表演', cli_prompt: '提示词', muse_generate: '视频生成',
  local_model_qa: '模型验收', metadata_package: '封装入库',
}

function ZoomLevel() {
  const { zoom } = useViewport()
  const { zoomTo } = useReactFlow()
  return <button className="zoom-level" title="实际大小" onClick={() => zoomTo(1)}>{Math.round(zoom * 100)}%</button>
}

function WorkflowCanvasInner(props: CanvasProps) {
  const {
    workflows,
    activeWorkflowId,
    nodes,
    edges,
    setNodes,
    setEdges,
    activeRun,
    candidates,
    characters,
    museVideos,
    legacyJobs,
    stylePresets,
    promptTemplates,
    models,
    clis,
    onSelectWorkflow,
    onSaveWorkflow,
    onRunWorkflow,
    onGachaWorkflow,
    onCancelRun,
    onPreviewImage,
    onToast,
  } = props

  const { screenToFlowPosition, fitView } = useReactFlow()
  const [selectedNodeId, setSelectedNodeId] = useState<string | null>(null)
  const [paletteOpen, setPaletteOpen] = useState(() => window.innerWidth >= 900)
  const [query, setQuery] = useState('')
  const filteredGroups = PALETTE_GROUPS.map(group => ({
    ...group,
    types: group.types.filter(type => {
      const spec = NODE_SPECS[type]
      return [group.title, shortNames[type], spec.title, spec.subtitle, type].join(' ').toLowerCase().includes(query.trim().toLowerCase())
    }),
  })).filter(group => group.types.length)
  const [consoleOpen, setConsoleOpen] = useState(false)
  const [saveModalOpen, setSaveModalOpen] = useState(false)
  const [newPresetName, setNewPresetName] = useState('')
  const [newPresetDesc, setNewPresetDesc] = useState('')
  const fileInputRef = useRef<HTMLInputElement | null>(null)

  const activeWf = useMemo(
    () => workflows.find((w) => w.id === activeWorkflowId) || null,
    [workflows, activeWorkflowId],
  )
  const isRunning = activeRun?.status === 'running'
  const nodeStates: Record<string, NodeState> = activeRun?.node_states || {}
  const logs: RunLogEntry[] = activeRun?.logs || []

  const selectedNode = useMemo(
    () => nodes.find((n) => n.id === selectedNodeId) || null,
    [nodes, selectedNodeId],
  )

  const onNodesChange = useCallback(
    (changes: NodeChange[]) => setNodes((nds) => applyNodeChanges(changes, nds)),
    [setNodes],
  )

  const onEdgesChange = useCallback(
    (changes: EdgeChange[]) => setEdges((eds) => applyEdgeChanges(changes, eds)),
    [setEdges],
  )

  const onConnect = useCallback(
    (conn: Connection) => {
      const handleColor = PORT_COLORS[(conn.sourceHandle as keyof typeof PORT_COLORS) || 'video'] || '#38BDF8'
      setEdges((eds) =>
        addEdge(
          {
            ...conn,
            type: 'smoothstep',
            animated: false,
            style: { stroke: handleColor, strokeWidth: 2.2 },
          },
          eds,
        ),
      )
    },
    [setEdges],
  )

  const styledEdges = useMemo(() => {
    const byId = new Map(nodes.map(n => [n.id, n]))
    return edges.map((e) => {
      const source = byId.get(e.source)
      const target = byId.get(e.target)
      const left = source ? source.position.x + (source.measured?.width ?? 294) : 0
      const right = target?.position.x ?? 0
      const between = right - left > 340
        ? nodes.filter(n => n.position.x > left && n.position.x < right)
        : []
      let lane: number | undefined
      if (between.length) {
        const gap = 36 + (between.length - 1) * 18
        lane = e.sourceHandle === 'video'
          ? Math.min(...between.map(n => n.position.y)) - gap
          : Math.max(...between.map(n => n.position.y + (n.measured?.height ?? 230))) + gap
      }
      const color = PORT_COLORS[(e.sourceHandle as keyof typeof PORT_COLORS) || 'video'] || '#38BDF8'
      const srcSt = nodeStates[e.source]?.status
      const dstSt = nodeStates[e.target]?.status
      const flowing = srcSt === 'running' || dstSt === 'running' || (isRunning && srcSt === 'success')
      return {
        ...e,
        type: lane == null ? 'default' : 'bypass',
        data: { ...e.data, lane },
        animated: flowing,
        style: {
          stroke: dstSt === 'failed' ? '#F43F5E' : color,
          strokeWidth: flowing ? 3 : 2.4,
          opacity: flowing ? 1 : 0.7,
        },
      }
    })
  }, [edges, nodes, nodeStates, isRunning])

  const addNodeAt = useCallback(
    (type: StudioNodeType, pos?: { x: number; y: number }) => {
      const spec = NODE_SPECS[type]
      const id = `n_${type.slice(0, 4)}_${Math.random().toString(36).slice(2, 6)}`
      const position = pos || {
        x: 160 + (nodes.length % 4) * 280,
        y: 110 + Math.floor(nodes.length / 4) * 200,
      }
      const nextNode: Node<Record<string, any>> = {
        id,
        type,
        position,
        data: spec.defaultData(),
      }
      setNodes((nds) => [...nds, nextNode])
      setSelectedNodeId(id)
    },
    [nodes.length, setNodes],
  )

  const onDragOver = useCallback((e: React.DragEvent) => {
    e.preventDefault()
    e.dataTransfer.dropEffect = 'move'
  }, [])

  const onDrop = useCallback(
    (e: React.DragEvent) => {
      e.preventDefault()
      const type = e.dataTransfer.getData('application/museflow-node') as StudioNodeType
      if (!type || !NODE_SPECS[type]) return
      const pos = screenToFlowPosition({ x: e.clientX, y: e.clientY })
      addNodeAt(type, pos)
    },
    [screenToFlowPosition, addNodeAt],
  )

  const handleChangeNodeData = useCallback(
    (nodeId: string, patch: Record<string, any>) => {
      setNodes((nds) =>
        nds.map((n) => (n.id === nodeId ? { ...n, data: { ...(n.data || {}), ...patch } } : n)),
      )
    },
    [setNodes],
  )

  const handleSyncGenerationMode = useCallback(
    (mode: 'exact_replica' | 'similar_type') => {
      const nextTpl = promptTemplates?.[mode]?.template || ''
      setNodes((nds) =>
        nds.map((n) => {
          if (n.type === 'style_transform') {
            return {
              ...n,
              data: {
                ...(n.data || {}),
                generation_mode: mode,
                label: mode === 'similar_type' ? '同类二创造型配置（防相似原创）' : '三维改创配置',
              },
            }
          }
          if (n.type === 'cli_prompt') {
            return {
              ...n,
              data: {
                ...(n.data || {}),
                generation_mode: mode,
                label: mode === 'similar_type' ? '本地 CLI 拆解类型与原创脚本' : '本地 CLI 写词与预检（动作复刻）',
                ...(nextTpl ? { system_prompt_template: nextTpl } : {}),
              },
            }
          }
          if (n.type === 'muse_generate') {
            return {
              ...n,
              data: {
                ...(n.data || {}),
                generation_mode: mode,
                label: n.data?.video_model === 'gemini-omni-1.2-flash' ? 'Google Flow · Omni Flash 1.2 生成' : mode === 'similar_type' ? 'Muse 图生视频原创直出' : 'Muse Video 2.0 生成',
              },
            }
          }
          return n
        }),
      )
      setEdges((eds) => {
        const viralNode = nodes.find((n) => n.type === 'viral_source')
        const museNode = nodes.find((n) => n.type === 'muse_generate')
        if (!viralNode || !museNode) return eds
        if (mode === 'similar_type') {
          return eds.filter((e) => !(e.source === viralNode.id && e.target === museNode.id))
        }
        const exists = eds.some((e) => e.source === viralNode.id && e.target === museNode.id)
        if (exists) return eds
        return [
          ...eds,
          {
            id: `e_${viralNode.id}_${museNode.id}`,
            source: viralNode.id,
            sourceHandle: 'video',
            target: museNode.id,
            targetHandle: 'video',
            type: 'default',
            style: { stroke: PORT_COLORS.video, strokeWidth: 2.2 },
          },
        ]
      })
      onToast(
        mode === 'similar_type'
          ? '已联动切换为【同类爆款二创】：已替换为原创防相似写词母版，并断开原视频直连 Muse'
          : '已联动切换为【完整动作复刻】：已替换为动作复刻写词母版，并接通原视频 @Video1 连线',
      )
    },
    [nodes, promptTemplates, setNodes, setEdges, onToast],
  )

  const handleDeleteNode = useCallback(
    (nodeId: string) => {
      setNodes((nds) => nds.filter((n) => n.id !== nodeId))
      setEdges((eds) => eds.filter((e) => e.source !== nodeId && e.target !== nodeId))
      if (selectedNodeId === nodeId) setSelectedNodeId(null)
    },
    [selectedNodeId, setNodes, setEdges],
  )

  const handleAutoLayout = useCallback(() => {
    setNodes((nds) => autoLayoutGraph(nds, edges))
    setTimeout(() => fitView({ padding: 0.08, duration: motionDuration(300) }), 40)
  }, [edges, setNodes, fitView])

  const handleExportJson = () => {
    const payload = {
      name: activeWf?.name || 'MuseFlow_Preset',
      description: activeWf?.description || '',
      nodes,
      edges,
    }
    const blob = new Blob([JSON.stringify(payload, null, 2)], { type: 'application/json' })
    const url = URL.createObjectURL(blob)
    const a = document.createElement('a')
    a.href = url
    a.download = `${(payload.name || 'workflow').replace(/\s+/g, '_')}.museflow.json`
    a.click()
    URL.revokeObjectURL(url)
    onToast('已导出当前工作流 JSON 文件')
  }

  const handleImportJson = async (file: File) => {
    try {
      const obj = JSON.parse(await file.text())
      if (!Array.isArray(obj.nodes) || !Array.isArray(obj.edges)) {
        throw new Error('JSON 缺少有效 nodes / edges 字段')
      }
      setNodes(obj.nodes)
      setEdges(obj.edges)
      setTimeout(() => fitView({ padding: 0.08, duration: motionDuration(280) }), 50)
      onToast(`已导入工作流：${obj.name || file.name}（点击『另存预设』可永久保存）`)
    } catch (err: any) {
      onToast(err.message || '导入失败', true)
    }
  }

  const runtimeVal = useMemo(
    () => ({
      nodeStates,
      candidates,
      characters,
      onRunSingle: (nid: string) => {
        setConsoleOpen(true)
        onRunWorkflow({ targetNodeId: nid })
      },
      onRunFrom: (nid: string) => {
        setConsoleOpen(true)
        onRunWorkflow({ fromNodeId: nid })
      },
      isRunning,
    }),
    [nodeStates, candidates, characters, onRunWorkflow, isRunning],
  )

  return (
    <div className="flex flex-col h-full w-full bg-muted overflow-hidden">
      <div className="canvas-toolbar">
        <IconAction onClick={() => setPaletteOpen(v => !v)}
          aria-expanded={paletteOpen} label={paletteOpen ? '收起节点库' : '展开节点库'}>
          {paletteOpen ? <PanelLeftClose /> : <PanelLeftOpen />}
        </IconAction>
        <div className="separator" />
        <div className="relative min-w-0 mr-auto max-w-[min(46vw,420px)]">
          <select aria-label="当前预设" value={activeWorkflowId} title={activeWf?.name}
            className="appearance-none max-w-full rounded-md text-sm font-semibold truncate pl-2 pr-7 h-9 hover:bg-muted"
            onChange={e => {
              const wf = workflows.find(w => w.id === e.target.value)
              if (wf) {
                setSelectedNodeId(null)
                onSelectWorkflow(wf)
                requestAnimationFrame(() => fitView({ padding: 0.08, duration: motionDuration(250) }))
              }
            }}>
            {workflows.map(w => <option key={w.id} value={w.id}>{w.name}{w.builtin ? ' · 模板' : ' · 我的'}</option>)}
          </select>
          <ChevronDown className="absolute right-2 top-2.5 size-4 text-muted-foreground pointer-events-none" />
        </div>
        <div className="canvas-actions">
          <IconAction onClick={handleAutoLayout} label="自动排布">
            <LayoutGrid />
          </IconAction>
          <IconAction onClick={() => fileInputRef.current?.click()} label="导入预设 JSON"><Upload /></IconAction>
          <IconAction onClick={handleExportJson} label="导出预设 JSON"><Download /></IconAction>
          <input ref={fileInputRef} type="file" accept=".json" className="hidden" onChange={e => {
            const f = e.target.files?.[0]
            if (f) handleImportJson(f)
            e.target.value = ''
          }} />
          <div className="separator" />
          <IconAction label="另存预设" onClick={() => {
            setNewPresetName((activeWf?.name || '我的复刻流') + ' - 自定义')
            setNewPresetDesc(activeWf?.description || '')
            setSaveModalOpen(true)
          }}><FolderPlus /></IconAction>
          <IconAction label="保存修改" onClick={() => onSaveWorkflow(false)}>
            <Save />
          </IconAction>
          {onGachaWorkflow && !isRunning && (
            <button
              type="button"
              className="tool outlined"
              title="基于当前工作流一键抽卡（自动生成 2 张并由本地模型 6 关验收）"
              onClick={() => onGachaWorkflow(2)}
            >
              <Wand2 className="size-4" />一键抽卡
            </button>
          )}
          {isRunning ? (
            <button className="tool stop" onClick={onCancelRun} title="停止运行">
              <Loader2 className="animate-spin" />停止<Square className="fill-current" />
            </button>
          ) : (
            <button className="tool primary" title="运行完整流水线" onClick={() => {
              setConsoleOpen(true)
              onRunWorkflow()
            }}>
              <Play className="fill-current" />运行
            </button>
          )}
        </div>
      </div>

      <div className="relative flex-1 flex min-h-0 overflow-hidden">
        {paletteOpen && (
          <aside className="palette">
            <div className="px-4 pt-4 pb-2">
              <h2 className="text-sm font-semibold mb-3">节点库</h2>
              <label className="flex items-center border rounded-lg shadow-xs gap-2 px-2.5 h-9 focus-within:ring-2 ring-border">
                <Search className="size-4 text-muted-foreground" />
                <input type="search" placeholder="搜索节点" aria-label="搜索节点" value={query}
                  onChange={e => setQuery(e.target.value)} className="min-w-0 flex-1 text-[13px]" />
              </label>
            </div>
            <div className="palette-grid">
              {!filteredGroups.length && <p className="text-sm text-muted-foreground text-center mt-6">没有匹配的节点</p>}
              {filteredGroups.map(group => (
                <React.Fragment key={group.key}>
                  {group.types.map(t => {
                    const spec = NODE_SPECS[t]
                    return (
                      <button type="button" key={t} draggable aria-label={shortNames[t]} title={spec.title + " · " + spec.subtitle}
                        onDragStart={e => {
                          e.dataTransfer.setData('application/museflow-node', t)
                          e.dataTransfer.effectAllowed = 'move'
                        }}
                        onClick={() => {
                          addNodeAt(t)
                          if (window.innerWidth < 900) setPaletteOpen(false)
                        }}
                        className="palette-item">
                        <span className="node-icon" style={{ color: spec.accent }}><NodeIcon type={t} /></span>
                        {shortNames[t]}
                      </button>
                    )
                  })}
                </React.Fragment>
              ))}
            </div>
            <details className="border-t px-4 py-3 text-xs text-muted-foreground leading-6">
              <summary><CircleHelp className="size-4" />画布操作</summary>
              <p>点击或拖入节点，拖动端口连线。</p>
              <p>选中后按 Del 删除节点或连线。</p>
            </details>
          </aside>
        )}

        {/* Center Canvas + Bottom Console */}
        <div className="flex-1 flex flex-col min-w-0 overflow-hidden relative">
          <div className="flex-1 min-h-0 relative" onDragOver={onDragOver} onDrop={onDrop}>
            <StudioRuntimeCtx.Provider value={runtimeVal}>
              <ReactFlow
                nodes={nodes}
                edges={styledEdges}
                nodeTypes={NODE_TYPES}
                edgeTypes={EDGE_TYPES}
                onNodesChange={onNodesChange}
                onEdgesChange={onEdgesChange}
                onConnect={onConnect}
                onNodeClick={(_, n) => setSelectedNodeId(n.id)}
                onPaneClick={() => setSelectedNodeId(null)}
                minZoom={0.12}
                fitView
                fitViewOptions={{
                  padding: 0.08,
                  nodes: window.innerWidth < 700 ? nodes.filter(n => n.position.x === nodes[0]?.position.x).slice(0, 3) : undefined,
                  maxZoom: 1,
                }}
                snapToGrid
                snapGrid={[16, 16]}
                deleteKeyCode={['Delete', 'Backspace']}
                proOptions={{ hideAttribution: true }}
              >
                <Background variant={BackgroundVariant.Dots} gap={26} size={1.25} color="var(--dots)" />
                <Controls orientation="horizontal" position="bottom-left" fitViewOptions={{ padding: 0.08 }}>
                  <ZoomLevel />
                </Controls>
                <MiniMap
                  className="hidden lg:block" style={{width: 150, height: 100}}
                  position="bottom-right"
                  pannable
                  zoomable
                  nodeColor={(n) => NODE_SPECS[(n.type as StudioNodeType) || 'viral_source']?.accent || '#475569'}
                  maskColor="var(--accent)" maskStrokeColor="var(--muted-foreground)"
                />
              </ReactFlow>
            </StudioRuntimeCtx.Provider>
          </div>

          {/* Bottom Collapsible Live SSE Console */}
          <div
            className={`shrink-0 bg-background border-t border-border flex flex-col transition-all duration-200 ${
              consoleOpen ? 'h-52 max-h-[55%]' : 'h-10'
            }`}
          >
            <button
              type="button"
              aria-expanded={consoleOpen} onClick={() => setConsoleOpen((v) => !v)}
              className="cursor-pointer h-10 px-4 flex items-center justify-between text-xs text-foreground hover:bg-card transition-colors shrink-0"
            >
              <div className="flex items-center gap-2">
                <Terminal className="w-3.5 h-3.5 text-info" />
                <span className="font-medium">日志 {logs.length || ""}</span>
                {activeRun && (
                  <span
                    className={`px-2 py-0.5 rounded-full text-[11px] font-mono ${
                      activeRun.status === 'running'
                        ? 'bg-info/8 text-info'
                        : activeRun.status === 'completed'
                          ? 'bg-success/8 text-success'
                          : 'bg-danger/8 text-danger'
                    }`}
                  >
                    {({ running: '运行中', completed: '已完成', failed: '失败', cancelled: '已取消' })[activeRun.status]}
                  </span>
                )}
              </div>
              <div className="flex items-center gap-2 text-xs text-muted-foreground">
                <ShieldCheck className="size-4 text-success" aria-label="强制模型验收" />
                <span className="inline-flex items-center gap-1" title="节点"><Boxes className="size-4" />{nodes.length}<span className="sr-only"> 个节点</span></span>
                <span className="inline-flex items-center gap-1" title="连线"><Cable className="size-4" />{edges.length}<span className="sr-only"> 条连线</span></span>
                {consoleOpen ? <ChevronDown className="w-4 h-4" /> : <ChevronUp className="w-4 h-4" />}
              </div>
            </button>
            {consoleOpen && (
              <div className="flex-1 overflow-y-auto px-4 py-2 font-mono text-xs space-y-1 bg-muted">
                {logs.length === 0 ? (
                  <div className="text-muted-foreground">运行工作流或单个节点后，实时日志会显示在这里。</div>
                ) : (
                  logs.map((l, idx) => (
                    <div
                      key={idx}
                      className={`leading-relaxed break-all ${
                        l.level === 'error'
                          ? 'text-danger'
                          : l.level === 'warn'
                            ? 'text-warning'
                            : l.level === 'success'
                              ? 'text-success'
                              : 'text-foreground'
                      }`}
                    >
                      <span className="text-muted-foreground mr-2">{l.time.slice(11, 19)}</span>
                      {l.node_id && <span className="text-info mr-2">[{l.node_id}]</span>}
                      <span>{l.text}</span>
                    </div>
                  ))
                )}
              </div>
            )}
          </div>
        </div>

        {/* Right Node Parameter Inspector */}
        {selectedNode && (
          <NodeInspector
            node={selectedNode}
            nodeState={nodeStates[selectedNode.id]}
            candidates={candidates}
            characters={characters}
            museVideos={museVideos}
            legacyJobs={legacyJobs}
            stylePresets={stylePresets}
            promptTemplates={promptTemplates}
            models={models}
            clis={clis}
            isRunning={isRunning}
            onChangeData={handleChangeNodeData}
            onSyncGenerationMode={handleSyncGenerationMode}
            onDeleteNode={handleDeleteNode}
            onRunSingle={(nid) => {
              setConsoleOpen(true)
              onRunWorkflow({ targetNodeId: nid })
            }}
            onRunFrom={(nid) => {
              setConsoleOpen(true)
              onRunWorkflow({ fromNodeId: nid })
            }}
            onClose={() => setSelectedNodeId(null)}
            onPreviewImage={onPreviewImage}
            onRefreshCharacters={props.onRefreshCharacters}
            onToast={onToast}
          />
        )}
      </div>

      {/* Save As New Preset Modal */}
      {saveModalOpen && (
        <div className="fixed inset-0 z-50 bg-black/45 backdrop-blur-sm flex items-center justify-center p-4">
          <div className="w-full max-w-md rounded-2xl bg-card border border-border p-5 space-y-4 shadow-lg">
            <h3 className="text-base font-semibold text-foreground">另存为我的工作流预设</h3>
            <div className="space-y-3 text-xs">
              <div>
                <label htmlFor="workflowcanvas-name" className="block text-muted-foreground mb-1">预设名称</label>
                <input id="workflowcanvas-name"
                  type="text"
                  value={newPresetName}
                  onChange={(e) => setNewPresetName(e.target.value)}
                  className="w-full rounded-lg bg-background border border-border px-3 py-2 text-foreground focus:border-foreground"
                />
              </div>
              <div>
                <label htmlFor="workflowcanvas-description" className="block text-muted-foreground mb-1">预设说明</label>
                <textarea id="workflowcanvas-description"
                  rows={3}
                  value={newPresetDesc}
                  onChange={(e) => setNewPresetDesc(e.target.value)}
                  className="w-full rounded-lg bg-background border border-border px-3 py-2 text-foreground focus:border-foreground"
                />
              </div>
            </div>
            <div className="flex justify-end gap-2 pt-2">
              <button
                type="button"
                onClick={() => setSaveModalOpen(false)}
                className="cursor-pointer px-3.5 py-2 rounded-lg bg-muted hover:bg-accent text-foreground text-xs"
              >
                取消
              </button>
              <button
                type="button"
                onClick={async () => {
                  await onSaveWorkflow(true, newPresetName, newPresetDesc)
                  setSaveModalOpen(false)
                }}
                className="cursor-pointer px-4 py-2 rounded-lg bg-primary hover:bg-primary/85 text-primary-foreground text-xs font-semibold"
              >
                保存预设
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  )
}

export function WorkflowCanvas(props: CanvasProps) {
  return (
    <ReactFlowProvider>
      <WorkflowCanvasInner {...props} />
    </ReactFlowProvider>
  )
}
