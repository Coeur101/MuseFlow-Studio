import type {
  Candidate,
  CharacterModel,
  CliInfo,
  DirectorMessage,
  DirectorPlan,
  ExpressionMotionCombo,
  ExpressionMotionItem,
  ExpressionMotionSynthesis,
  ExtractedViralAssets,
  GachaBatch,
  LegacyJob,
  MuseCloudDoc,
  MuseCloudVideo,
  OutputAsset,
  PitfallEntry,
  PoseGalleryItem,
  PresetVerificationRun,
  PromptTemplatesBundle,
  SettingsConfig,
  StylePresetsBundle,
  VideoPluginInfo,
  ViralBreakdown,
  WorkflowPreset,
  WorkflowRun,
} from './types'

async function req<T>(url: string, init?: RequestInit): Promise<T> {
  const res = await fetch(url, {
    ...init,
    headers: {
      'Content-Type': 'application/json',
      ...(init?.headers || {}),
    },
  })
  const data = await res.json().catch(() => ({}))
  if (!res.ok) {
    throw new Error(data.error || `请求失败 (HTTP ${res.status})`)
  }
  return data as T
}

export const api = {
  health: () => req<{ ok: boolean; mode: string; local_only: boolean; qa_policy: string }>('/api/health'),
  activity: () => req<Record<string, any>>('/api/activity'),

  // Workflows & Presets
  listWorkflows: () => req<{ ok: boolean; workflows: WorkflowPreset[] }>('/api/workflows'),
  createWorkflow: (body: Partial<WorkflowPreset>) =>
    req<{ ok: boolean; workflow: WorkflowPreset }>('/api/workflows', { method: 'POST', body: JSON.stringify(body) }),
  updateWorkflow: (id: string, body: Partial<WorkflowPreset>) =>
    req<{ ok: boolean; workflow: WorkflowPreset }>(`/api/workflows/${encodeURIComponent(id)}`, {
      method: 'PUT',
      body: JSON.stringify(body),
    }),
  duplicateWorkflow: (id: string, name?: string) =>
    req<{ ok: boolean; workflow: WorkflowPreset }>(`/api/workflows/${encodeURIComponent(id)}/duplicate`, {
      method: 'POST',
      body: JSON.stringify({ name: name || '' }),
    }),
  deleteWorkflow: (id: string) =>
    req<{ ok: boolean }>(`/api/workflows/${encodeURIComponent(id)}`, { method: 'DELETE' }),

  // Workflow Execution
  runWorkflow: (body: {
    workflow_id?: string
    workflow_name?: string
    nodes: any[]
    edges: any[]
    target_node_id?: string
    from_node_id?: string
    base_run_id?: string
  }) => req<{ ok: boolean; run: WorkflowRun }>('/api/workflows/run', { method: 'POST', body: JSON.stringify(body) }),
  runWorkflowGacha: (
    workflowId: string,
    body?: {
      nodes?: any[]
      edges?: any[]
      workflow_name?: string
      count?: number
      costume_refs?: PoseGalleryItem[]
      pose_refs?: PoseGalleryItem[]
      motion_ids?: string[]
      cli_provider?: string
      dry_run?: boolean
      prompt_engine?: string
      idea?: string
      video_model?: string
      video_resolution?: string
    },
  ) =>
    req<{ ok: boolean; batch: GachaBatch }>(`/api/workflows/${encodeURIComponent(workflowId)}/gacha`, {
      method: 'POST',
      body: JSON.stringify(body || {}),
    }),
  listRuns: () => req<{ ok: boolean; runs: WorkflowRun[] }>('/api/workflows/runs'),
  getRun: (runId: string) => req<{ ok: boolean; run: WorkflowRun }>(`/api/workflows/runs/${encodeURIComponent(runId)}`),
  cancelRun: (runId: string) =>
    req<{ ok: boolean }>(`/api/workflows/runs/${encodeURIComponent(runId)}/cancel`, { method: 'POST', body: '{}' }),

  // Full-Auto Gacha Batches (Zero-Drag Multi-Card Generation & Selection)
  listGachaBatches: () => req<{ ok: boolean; batches: GachaBatch[] }>('/api/gacha/batches'),
  getGachaBatch: (batchId: string) =>
    req<{ ok: boolean; batch: GachaBatch }>(`/api/gacha/batches/${encodeURIComponent(batchId)}`),
  startGachaBatch: (body: {
    mode: 'exact_replica' | 'similar_type'
    face_only?: boolean
    character_id: string
    candidate_id?: string
    douyin_url?: string
    idea?: string
    count: number
    duration?: number
    aspect_ratio?: string
    natural_vivacity?: boolean
    vivacity_level?: 'subtle' | 'natural' | 'lively'
    overrides?: Record<string, any>
    costume_refs?: PoseGalleryItem[]
    pose_refs?: PoseGalleryItem[]
    motion_ids?: string[]
    cli_provider?: string
    video_model?: string
    video_resolution?: string
  }) => req<{ ok: boolean; batch: GachaBatch }>('/api/gacha/batches', { method: 'POST', body: JSON.stringify(body) }),
  cancelGachaBatch: (batchId: string) =>
    req<{ ok: boolean }>(`/api/gacha/batches/${encodeURIComponent(batchId)}/cancel`, { method: 'POST', body: '{}' }),
  selectGachaCard: (batchId: string, cardId: string, camera?: Record<string, any>) =>
    req<{ ok: boolean; batch: GachaBatch; asset: OutputAsset; final_video_url: string }>(
      `/api/gacha/batches/${encodeURIComponent(batchId)}/cards/${encodeURIComponent(cardId)}/select`,
      { method: 'POST', body: JSON.stringify({ camera: camera || {} }) },
    ),
  redrawGachaCard: (batchId: string, cardId: string) =>
    req<{ ok: boolean; batch: GachaBatch }>(
      `/api/gacha/batches/${encodeURIComponent(batchId)}/cards/${encodeURIComponent(cardId)}/redraw`,
      { method: 'POST', body: '{}' },
    ),

  // Visual Pose & Costume Reference Gallery (SFW only, zero preset character cards)
  poseGalleryStats: () =>
    req<{ ok: boolean; stats: { costume: number; pose: number; local_repo_enabled: boolean } }>(
      '/api/pose-gallery/stats',
    ),
  searchPoseGallery: (params: {
    kind: 'costume' | 'pose'
    q?: string
    category?: string
    page?: number
    page_size?: number
  }) => {
    const qs = new URLSearchParams()
    qs.set('kind', params.kind)
    if (params.q) qs.set('q', params.q)
    if (params.category) qs.set('category', params.category)
    if (params.page) qs.set('page', String(params.page))
    if (params.page_size) qs.set('page_size', String(params.page_size))
    return req<{
      ok: boolean
      kind: 'costume' | 'pose'
      items: PoseGalleryItem[]
      total: number
      page: number
      page_size: number
      categories: { name: string; count: number }[]
    }>(`/api/pose-gallery/search?${qs.toString()}`)
  },

  // Hot-Pluggable Video Processing Plugins
  listPlugins: () => req<{ ok: boolean; plugins: VideoPluginInfo[]; plugins_dir: string }>('/api/plugins'),
  reloadPlugins: () =>
    req<{ ok: boolean; plugins: VideoPluginInfo[]; plugins_dir: string }>('/api/plugins/reload', {
      method: 'POST',
      body: '{}',
    }),
  updatePlugin: (pluginId: string, body: { enabled?: boolean; config?: Record<string, any> }) =>
    req<{ ok: boolean; plugin: VideoPluginInfo; plugins: VideoPluginInfo[] }>(
      `/api/plugins/${encodeURIComponent(pluginId)}`,
      { method: 'PATCH', body: JSON.stringify(body) },
    ),

  // Dynamic Expression-Action Motion Library & Timeline Synthesizer
  listExpressionMotions: () =>
    req<{
      ok: boolean
      items: ExpressionMotionItem[]
      categories: { name: string; count: number }[]
      combos: ExpressionMotionCombo[]
      total: number
    }>('/api/expression-motions'),
  synthesizeExpressionMotions: (body: { motion_ids: string[]; duration?: number; vivacity_level?: string }) =>
    req<{ ok: boolean; items: ExpressionMotionItem[] } & ExpressionMotionSynthesis>(
      '/api/expression-motions/synthesize',
      { method: 'POST', body: JSON.stringify(body) },
    ),
  uploadExpressionMotionVideo: (body: {
    name: string
    filename: string
    data_url: string
    beat_arc_zh?: string
    tags?: string[]
  }) =>
    req<{
      ok: boolean
      item: ExpressionMotionItem
      items: ExpressionMotionItem[]
      categories: { name: string; count: number }[]
      combos: ExpressionMotionCombo[]
    }>('/api/expression-motions/upload', { method: 'POST', body: JSON.stringify(body) }),
  clipCandidateToExpressionMotion: (body: {
    candidate_id: string
    name?: string
    start_sec?: number
    duration_sec?: number
    beat_arc_zh?: string
  }) =>
    req<{
      ok: boolean
      item: ExpressionMotionItem
      items: ExpressionMotionItem[]
      categories: { name: string; count: number }[]
      combos: ExpressionMotionCombo[]
    }>('/api/expression-motions/clip-candidate', { method: 'POST', body: JSON.stringify(body) }),
  deleteExpressionMotion: (id: string) =>
    req<{
      ok: boolean
      items: ExpressionMotionItem[]
      categories: { name: string; count: number }[]
      combos: ExpressionMotionCombo[]
    }>(`/api/expression-motions/${encodeURIComponent(id)}`, { method: 'DELETE' }),

  // Conversational AI Workflow Director
  getDirectorHistory: () => req<{ ok: boolean; messages: DirectorMessage[] }>('/api/director/history'),
  clearDirectorHistory: () => req<{ ok: boolean }>('/api/director/history', { method: 'DELETE' }),
  sendDirectorChat: (body: {
    message: string
    character_id: string
    candidate_id?: string
    costume_ref_ids?: string[]
    pose_ref_ids?: string[]
    motion_ids?: string[]
    cli_provider?: string
    video_model?: string
    video_resolution?: string
    auto_launch?: boolean
    use_cli?: boolean
  }) =>
    req<{
      ok: boolean
      user_message: DirectorMessage
      assistant_message: DirectorMessage
      plan: DirectorPlan
      ai_picked?: boolean
      cli_used?: string
      cli_error?: string
      video_breakdown_zh?: string
      workflow: WorkflowPreset | null
      recommended_costumes: PoseGalleryItem[]
      recommended_poses: PoseGalleryItem[]
      batch: GachaBatch | null
      launch_error?: string
    }>('/api/director/chat', { method: 'POST', body: JSON.stringify(body) }),

  // Style & Camera Presets
  getStylePresets: () => req<StylePresetsBundle>('/api/presets'),
  getPromptTemplates: () => req<{ ok: boolean; templates: PromptTemplatesBundle }>('/api/prompt/templates'),
  addCustomPreset: (body: Record<string, any>) =>
    req<{ ok: boolean; presets: StylePresetsBundle }>('/api/presets/custom', {
      method: 'POST',
      body: JSON.stringify(body),
    }),
  deleteCustomPreset: (kind: string, id: string) =>
    req<{ ok: boolean; presets: StylePresetsBundle }>(
      `/api/presets/custom/${encodeURIComponent(kind)}/${encodeURIComponent(id)}`,
      { method: 'DELETE' },
    ),

  // Viral Reference Library (Candidates)
  prepareRemix: (id: string) => req<{ ok: boolean }>(
    '/api/candidates/' + encodeURIComponent(id) + '/prepare-remix', { method: 'POST', body: '{}' }),
  discoverCandidates: (topic: string) => req<{ links_found: number; added_count: number }>(
    '/api/candidates/sync-muse', { method: 'POST', body: JSON.stringify({
      discovery: true,
      prompt: '请查找近七天抖音高赞视频，主题为「' + topic + '」。按点赞数降序，最多返回 5 条可核实的公开视频。每行列出标题、作者、点赞量和完整抖音作品链接。没有可靠链接就返回空，不编造链接或数据。'
    }) }),
  listCandidates: () => req<{ candidates: Candidate[]; last_muse_sync: any }>('/api/candidates'),
  submitLinks: (text: string) =>
    req<{ ok: boolean; added_count: number }>('/api/candidates', {
      method: 'POST',
      body: JSON.stringify({ text, source: 'manual' }),
    }),
  importMarkdown: (markdown: string, filename = 'viral_import.md') =>
    req<{ ok: boolean; links_found: number; added_count: number }>('/api/candidates/import-md', {
      method: 'POST',
      body: JSON.stringify({ markdown, filename }),
    }),
  uploadLocalVideo: (filename: string, data_url: string) =>
    req<{ ok: boolean; candidate: Candidate }>('/api/candidates/upload-local', {
      method: 'POST',
      body: JSON.stringify({ filename, data_url }),
    }),
  updateCandidateSelection: (id: string, selection: string) =>
    req<{ ok: boolean; candidate: Candidate }>(`/api/candidates/${encodeURIComponent(id)}`, {
      method: 'PATCH',
      body: JSON.stringify({ selection }),
    }),
  deleteCandidate: (id: string) =>
    req<{ ok: boolean }>(`/api/candidates/${encodeURIComponent(id)}`, { method: 'DELETE' }),
  analyzeCandidate: (id: string, force = false) =>
    req<{ ok: boolean; cached: boolean; breakdown: ViralBreakdown }>(
      `/api/candidates/${encodeURIComponent(id)}/analyze`,
      { method: 'POST', body: JSON.stringify({ force }) },
    ),
  extractCandidateAssets: (
    id: string,
    body?: {
      force?: boolean
      include?: string[]
      auto_verify?: boolean
      verify_model?: string
      character_id?: string
      dry_run?: boolean
    },
  ) =>
    req<{
      ok: boolean
      cached: boolean
      extracted: ExtractedViralAssets
      presets: StylePresetsBundle
      verification?: PresetVerificationRun | null
    }>(`/api/candidates/${encodeURIComponent(id)}/extract-assets`, {
      method: 'POST',
      body: JSON.stringify(body || {}),
    }),
  verifyPresets: (body: {
    items?: { kind: string; id: string }[]
    candidate_id?: string
    character_id?: string
    video_model?: string
    video_resolution?: string
    duration?: number
    aspect_ratio?: string
    use_motion_video?: boolean
    dry_run?: boolean
  }) =>
    req<{ ok: boolean; verification: PresetVerificationRun; presets: StylePresetsBundle }>('/api/presets/verify', {
      method: 'POST',
      body: JSON.stringify(body),
    }),
  listPresetVerifications: () =>
    req<{ ok: boolean; verifications: PresetVerificationRun[] }>('/api/presets/verifications'),
  getPresetVerification: (id: string) =>
    req<{ ok: boolean; verification: PresetVerificationRun }>(`/api/presets/verifications/${encodeURIComponent(id)}`),

  // Muse Cloud Docs & Videos
  listMuseDocs: (refresh = false) =>
    req<{ ok: boolean; docs: MuseCloudDoc[]; error?: string }>(`/api/muse/docs?refresh=${refresh ? 1 : 0}`),
  importMuseDoc: (name: string, folder: string) =>
    req<{ ok: boolean; links_found: number; added_count: number; preview: string }>('/api/muse/docs/import', {
      method: 'POST',
      body: JSON.stringify({ name, folder }),
    }),
  listMuseVideos: (refresh = false, wait = false) =>
    req<{
      ok: boolean
      media: MuseCloudVideo[]
      categories: { name: string; count: number }[]
      count: number
      refreshing?: boolean
      error?: string
    }>(`/api/muse/videos?refresh=${refresh ? 1 : 0}&wait=${wait ? 1 : 0}`),
  syncMuseVideo: (name: string, folder: string) =>
    req<{ ok: boolean; local_name: string; proxy_url: string; thumb_url: string }>('/api/muse/videos/sync', {
      method: 'POST',
      body: JSON.stringify({ name, folder }),
    }),
  pullMuseVideoForQa: (v: MuseCloudVideo) =>
    req<{ ok: boolean; job_id: string }>('/api/muse/videos/pull', {
      method: 'POST',
      body: JSON.stringify({
        name: v.name,
        folder: v.folder,
        local_name: v.local_name,
        category: v.category,
        prompt: v.prompt,
      }),
    }),

  // Characters & Multi-Expression Identity Packs
  listCharacters: () => req<{ characters: CharacterModel[] }>('/api/characters'),
  uploadCharacter: (body: {
    name: string
    layout_type: string
    identity_desc: string
    data_url: string
    cols?: number
    rows?: number
    primary_tile_index?: number
  }) =>
    req<{ ok: boolean; character: CharacterModel }>('/api/characters', { method: 'POST', body: JSON.stringify(body) }),
  uploadCharacterExpressionGrid: (
    charId: string,
    body: { data_url: string; cols: number; rows: number; replace?: boolean; labels?: string[] },
  ) =>
    req<{ ok: boolean; character: CharacterModel; tiles_count: number }>(
      `/api/characters/${encodeURIComponent(charId)}/expression-grid`,
      { method: 'POST', body: JSON.stringify(body) },
    ),
  deleteCharacterExpressionTile: (charId: string, tileId: string) =>
    req<{ ok: boolean; character: CharacterModel }>(
      `/api/characters/${encodeURIComponent(charId)}/expression-tiles/${encodeURIComponent(tileId)}`,
      { method: 'DELETE' },
    ),
  analyzeCharacterIdentity: (charId: string) =>
    req<{ ok: boolean; character: CharacterModel; analysis: { identity_desc_en: string; summary_zh: string; tile_labels_zh: string[] } }>(
      `/api/characters/${encodeURIComponent(charId)}/analyze-identity`,
      { method: 'POST', body: '{}' },
    ),

  // Outputs & Assets
  listOutputs: () => req<{ ok: boolean; outputs: OutputAsset[]; total: number }>('/api/outputs'),
  stripOutputC2pa: (assetId: string) =>
    req<{ ok: boolean; asset: OutputAsset; c2pa_report: { summary_zh: string; after?: { clean: boolean } } }>(
      `/api/outputs/${encodeURIComponent(assetId)}/strip-c2pa`,
      { method: 'POST', body: '{}' },
    ),
  listAssets: () => req<{ assets: OutputAsset[]; updated_at: string }>('/api/assets'),

  // Pitfalls
  listPitfalls: () => req<{ entries: PitfallEntry[]; updated_at: string }>('/api/pitfalls'),
  addPitfall: (body: Record<string, any>) =>
    req<{ ok: boolean; entry: PitfallEntry }>('/api/pitfalls', { method: 'POST', body: JSON.stringify(body) }),
  togglePitfall: (id: string, status: 'active' | 'archived') =>
    req<{ ok: boolean; entry: PitfallEntry }>(`/api/pitfalls/${encodeURIComponent(id)}`, {
      method: 'PATCH',
      body: JSON.stringify({ status }),
    }),

  // Settings & Local CLI & Muse Status
  getSettings: () => req<SettingsConfig>('/api/settings'),
  saveSettings: (body: Record<string, any>) =>
    req<{ ok: boolean }>('/api/settings', { method: 'POST', body: JSON.stringify(body) }),
  detectClis: (refresh = false) =>
    req<{ ok: boolean; clis: CliInfo[] }>(`/api/cli/detect?refresh=${refresh ? 1 : 0}`),
  cliStatus: () => req<{ ok: boolean; version: string; resolved: string; cli_kind: string; error?: string }>('/api/gemini/status'),
  testCli: (gemini_cli_bin: string) =>
    req<{ ok: boolean; version: string; resolved: string; cli_kind: string; error?: string }>('/api/gemini/test', {
      method: 'POST',
      body: JSON.stringify({ gemini_cli_bin }),
    }),
  listModels: (cliBin?: string, cliProvider?: string) => {
    const qs = new URLSearchParams()
    if (cliBin) qs.set('cli_bin', cliBin)
    if (cliProvider) qs.set('cli_provider', cliProvider)
    const suffix = qs.toString() ? `?${qs.toString()}` : ''
    return req<{ models: { id: string; label: string }[] }>(`/api/gemini/models${suffix}`)
  },
  museStatus: () => req<{ ok: boolean; accounts?: any[]; stats?: any; error?: string }>('/api/muse/status'),

  // Legacy Jobs (still visible & runnable via local model QA only!)
  listJobs: () => req<{ jobs: LegacyJob[] }>('/api/jobs'),
  runJobQa: (jobId: string) =>
    req<{ ok: boolean; qa: any; auto_packaged: boolean }>(`/api/jobs/${encodeURIComponent(jobId)}/gemini-qa`, {
      method: 'POST',
      body: '{}',
    }),
  recoverJobFromMuse: (jobId: string) =>
    req<{ ok: boolean }>(`/api/jobs/${encodeURIComponent(jobId)}/recover-from-muse`, {
      method: 'POST',
      body: JSON.stringify({ auto_qa: true }),
    }),
}

export function subscribeRunEvents(runId: string, onEvent: (ev: any) => void, onError?: () => void): () => void {
  const es = new EventSource(`/api/workflows/runs/${encodeURIComponent(runId)}/stream`)
  es.onmessage = (msg) => {
    try {
      const parsed = JSON.parse(msg.data)
      onEvent(parsed)
      if (parsed.type === 'run_done') {
        es.close()
      }
    } catch {
      // ignore malformed keepalive
    }
  }
  es.onerror = () => {
    onError?.()
    es.close()
  }
  return () => es.close()
}
