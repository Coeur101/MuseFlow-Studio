import type { Edge, Node } from '@xyflow/react'
import type { StudioNodeType } from './types'

export interface PortSpec {
  id: string
  label: string
  dataType: 'video' | 'face' | 'style' | 'prompt' | 'raw_video' | 'qa_report' | 'final_video'
  color: string
  required?: boolean
}

export interface NodeSpec {
  type: StudioNodeType
  title: string
  subtitle: string
  group: 'input' | 'config' | 'ai' | 'qa_output'
  accent: string
  badgeBg: string
  inputs: PortSpec[]
  outputs: PortSpec[]
  defaultData: () => Record<string, any>
}

export const PORT_COLORS: Record<PortSpec['dataType'], string> = {
  video: '#3383DB',
  face: '#7658D6',
  style: '#D88D22',
  prompt: '#9951C9',
  raw_video: '#DF5777',
  qa_report: '#169769',
  final_video: '#159296',
}

export const NODE_SPECS: Record<StudioNodeType, NodeSpec> = {
  viral_source: {
    type: 'viral_source',
    title: '爆款视频源',
    subtitle: '抖音无水印解析 / 本地 MP4',
    group: 'input',
    accent: '#3383DB',
    badgeBg: 'rgba(6,182,212,0.14)',
    inputs: [],
    outputs: [{ id: 'video', label: '参考视频 @Video1', dataType: 'video', color: PORT_COLORS.video }],
    defaultData: () => ({
      label: '爆款视频源',
      candidate_id: '',
      douyin_url: '',
      fps: 2.0,
    }),
  },
  muse_cloud_source: {
    type: 'muse_cloud_source',
    title: '云端与历史成品',
    subtitle: '拉取云端成片送检封装',
    group: 'input',
    accent: '#408AC4',
    badgeBg: 'rgba(14,165,233,0.14)',
    inputs: [],
    outputs: [{ id: 'raw_video', label: '待检成片', dataType: 'raw_video', color: PORT_COLORS.raw_video }],
    defaultData: () => ({
      label: 'Muse 云端/历史成品源',
      cloud_name: '',
      folder: 'workspace/imagine_media',
      local_name: '',
      existing_job_id: '',
    }),
  },
  character_model: {
    type: 'character_model',
    title: '基础人模锁定',
    subtitle: '多表情细节包 · 防网红脸 · 解僵活人感',
    group: 'input',
    accent: '#7658D6',
    badgeBg: 'rgba(99,102,241,0.15)',
    inputs: [],
    outputs: [{ id: 'face', label: '人模+表情锚点', dataType: 'face', color: PORT_COLORS.face }],
    defaultData: () => ({
      label: '基础人模锁定',
      character_id: 'default_base_face',
      layout_type: 'four_panel',
      identity_desc_override: '',
      use_expression_pack: true,
      expression_pick_mode: 'auto',
      selected_tile_ids: [],
      max_expression_refs: 2,
      natural_vivacity: true,
      vivacity_level: 'natural',
    }),
  },
  style_transform: {
    type: 'style_transform',
    title: '造型与表演配置',
    subtitle: '服装 · 背景 · 妆容 · 表情 · 动作库',
    group: 'config',
    accent: '#D88D22',
    badgeBg: 'rgba(245,158,11,0.14)',
    inputs: [],
    outputs: [{ id: 'style', label: '六维造型表演包', dataType: 'style', color: PORT_COLORS.style }],
    defaultData: () => ({
      label: '造型与表演配置',
      generation_mode: 'exact_replica',
      face_only: true,
      outfit_preset_id: 'outfit_1',
      outfit:
        'Change her outfit completely to a sweet-chic K-pop dance look: a fitted cream-white off-shoulder ribbed knit crop top with delicate tie detail, paired with a low-rise light-wash frayed denim mini skirt, a fine layered silver waist chain around her slim waist, and a thin silver pendant necklace.',
      outfit_label: '甜辣女团风',
      background_preset_id: 'bg_korean_bedroom',
      background:
        'Replace the original background completely with a bright minimalist Korean bedroom featuring warm cream walls, sheer white curtains filtering soft afternoon sunlight, and a subtle tidy bed edge softly out of focus in the rear.',
      makeup_preset_id: 'makeup_peach',
      makeup:
        'Keep her exact facial bone structure unchanged while applying a fresh sheer peach-pink blush, natural wispy lashes, and hydrated glossy rose-pink lips.',
      expression_preset_ids: ['expr_sweet_smile'],
      expression:
        'Maintain a warm, bright, natural smiling expression with gently curving eyes, relaxed joyful eye contact with the camera, and subtle playful lip-syncing to the music beat.',
      expression_label: '甜美治愈笑',
      action_preset_ids: ['act_follow_ref'],
      action:
        'Follow the core rhythmic groove and choreography timing cleanly with crisp hand-wrist accents, fluid hip sway, and natural hair bounce.',
      action_label: '贴合原片节奏微调',
      choreography_note: '',
      duration: 10,
      aspect_ratio: '9:16',
    }),
  },
  cli_prompt: {
    type: 'cli_prompt',
    title: 'CLI 写词与预检',
    subtitle: 'agy / 多 CLI 看拼图写词 + 避坑预检',
    group: 'ai',
    accent: '#9951C9',
    badgeBg: 'rgba(139,92,246,0.16)',
    inputs: [
      { id: 'video', label: '参考拼图', dataType: 'video', color: PORT_COLORS.video },
      { id: 'face', label: '基础人模', dataType: 'face', color: PORT_COLORS.face, required: true },
      { id: 'style', label: '三维参数', dataType: 'style', color: PORT_COLORS.style, required: true },
    ],
    outputs: [{ id: 'prompt', label: '七段式提示词', dataType: 'prompt', color: PORT_COLORS.prompt }],
    defaultData: () => ({
      label: '本地 CLI 写词与预检',
      engine: 'cli',
      cli_provider: 'agy',
      cli_bin: '',
      model: '',
      custom_args_template: '',
      manual_prompt: '',
      enforce_preflight: true,
    }),
  },
  muse_generate: {
    type: 'muse_generate',
    title: 'Muse 视频生成',
    subtitle: 'muse2api 视频复刻 / 同类直出',
    group: 'ai',
    accent: '#DF5777',
    badgeBg: 'rgba(244,63,94,0.15)',
    inputs: [
      { id: 'video', label: '参考视频', dataType: 'video', color: PORT_COLORS.video },
      { id: 'face', label: '基础人模', dataType: 'face', color: PORT_COLORS.face, required: true },
      { id: 'prompt', label: '提示词', dataType: 'prompt', color: PORT_COLORS.prompt, required: true },
    ],
    outputs: [{ id: 'raw_video', label: '原始成片', dataType: 'raw_video', color: PORT_COLORS.raw_video }],
    defaultData: () => ({
      label: 'Muse Video 2.0 生成',
      generation_mode: 'exact_replica',
      duration: 10,
      aspect_ratio: '9:16',
      poll_interval: 8,
      max_wait: 700,
      auto_cloud_recover: true,
      dry_run: false,
      reuse_existing_job_id: '',
    }),
  },
  local_model_qa: {
    type: 'local_model_qa',
    title: '本地模型验收',
    subtitle: '禁止人工放行 · 6 关全 PASS 签发凭证',
    group: 'qa_output',
    accent: '#169769',
    badgeBg: 'rgba(16,185,129,0.15)',
    inputs: [
      { id: 'raw_video', label: '待检成片', dataType: 'raw_video', color: PORT_COLORS.raw_video, required: true },
      { id: 'face', label: '基础人模', dataType: 'face', color: PORT_COLORS.face },
      { id: 'video', label: '原片参考', dataType: 'video', color: PORT_COLORS.video },
      { id: 'prompt', label: '所用提示词', dataType: 'prompt', color: PORT_COLORS.prompt },
    ],
    outputs: [{ id: 'qa_report', label: '模型验收凭证', dataType: 'qa_report', color: PORT_COLORS.qa_report }],
    defaultData: () => ({
      label: '本地模型强制验收 QA',
      cli_provider: 'agy',
      cli_bin: '',
      model: '',
      custom_args_template: '',
      fps: 2.0,
      auto_retry_on_fail: 1,
      record_pitfall_on_fail: true,
      strict_all_6_gates: true,
    }),
  },
  metadata_package: {
    type: 'metadata_package',
    title: 'iPhone 封装与清 C2PA',
    subtitle: '元数据写入 · 最后一步清除 C2PA',
    group: 'qa_output',
    accent: '#159296',
    badgeBg: 'rgba(20,184,166,0.15)',
    inputs: [
      { id: 'qa_report', label: '模型验收凭证', dataType: 'qa_report', color: PORT_COLORS.qa_report, required: true },
    ],
    outputs: [{ id: 'final_video', label: '成品入库', dataType: 'final_video', color: PORT_COLORS.final_video }],
    defaultData: () => ({
      label: 'iPhone 18 Pro 封装入库',
      camera_preset_id: 'cam_iphone18pro_indoor',
      ios_version: 'iOS 20.2',
      aperture: 'f/1.78',
      shutter: '1/60 s',
      iso: 125,
      focal_length: '6.765 mm',
      focal_35mm: '24 mm',
      exposure_bias: '0.0 EV',
      white_balance: 'Auto',
      strip_c2pa: true,
      output_prefix: 'replica',
    }),
  },
}

export const PALETTE_GROUPS: { key: NodeSpec['group']; title: string; types: StudioNodeType[] }[] = [
  { key: 'input', title: '输入', types: ['viral_source', 'muse_cloud_source', 'character_model'] },
  { key: 'config', title: '创意配置', types: ['style_transform'] },
  { key: 'ai', title: '生成', types: ['cli_prompt', 'muse_generate'] },
  { key: 'qa_output', title: '验收与输出', types: ['local_model_qa', 'metadata_package'] },
]

export function autoLayoutGraph(nodes: Node<Record<string, any>>[], edges: Edge[]): Node<Record<string, any>>[] {
  const depthMap = new Map<string, number>()
  const parents = new Map<string, string[]>()
  for (const n of nodes) {
    parents.set(n.id, [])
  }
  for (const e of edges) {
    if (parents.has(e.target)) {
      parents.get(e.target)!.push(e.source)
    }
  }
  const calcDepth = (id: string, stack = new Set<string>()): number => {
    if (depthMap.has(id)) return depthMap.get(id)!
    if (stack.has(id)) return 0
    stack.add(id)
    const ps = parents.get(id) || []
    const d = ps.length === 0 ? 0 : Math.max(...ps.map((p) => calcDepth(p, stack) + 1))
    depthMap.set(id, d)
    return d
  }
  for (const n of nodes) calcDepth(n.id)

  const cols = new Map<number, Node<Record<string, any>>[]>()
  for (const n of nodes) {
    const col = depthMap.get(n.id) || 0
    if (!cols.has(col)) cols.set(col, [])
    cols.get(col)!.push(n)
  }

  const colGap = 355
  const rowGap = 235
  const positioned: Node<Record<string, any>>[] = []
  for (const [col, list] of Array.from(cols.entries()).sort((a, b) => a[0] - b[0])) {
    const startY = Math.max(50, 260 - ((list.length - 1) * rowGap) / 2)
    list.forEach((n, idx) => {
      positioned.push({
        ...n,
        position: { x: 60 + col * colGap, y: Math.round(startY + idx * rowGap) },
      })
    })
  }
  return positioned
}
