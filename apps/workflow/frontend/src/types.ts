import type { Edge, Node, Viewport } from '@xyflow/react'

export type StudioNodeType =
  | 'viral_source'
  | 'muse_cloud_source'
  | 'character_model'
  | 'style_transform'
  | 'cli_prompt'
  | 'muse_generate'
  | 'local_model_qa'
  | 'metadata_package'

export type NodeRunStatus = 'idle' | 'queued' | 'running' | 'success' | 'failed' | 'retrying' | 'skipped'

export interface WorkflowPreset {
  id: string
  name: string
  description: string
  tags: string[]
  builtin?: boolean
  nodes: Node<Record<string, any>>[]
  edges: Edge[]
  viewport?: Viewport
  created_at?: string
  updated_at?: string
}

export interface NodeState {
  status: NodeRunStatus
  cached?: boolean
  output?: Record<string, any> | null
  logs?: string[]
  error?: string
  duration_sec?: number
  updated_at?: string
}

export interface RunLogEntry {
  time: string
  node_id: string
  level: 'info' | 'warn' | 'error' | 'success'
  text: string
}

export interface WorkflowRun {
  id: string
  workflow_id: string
  workflow_name: string
  mode: string
  status: 'running' | 'completed' | 'failed' | 'cancelled'
  nodes: Node<Record<string, any>>[]
  edges: Edge[]
  exec_order: string[]
  node_states: Record<string, NodeState>
  logs: RunLogEntry[]
  qa_report?: Record<string, any> | null
  final_video?: string
  final_video_url?: string
  error?: string
  created_at: string
  updated_at: string
}

export interface ViralShotRow {
  shot_no: string
  time_range: string
  framing_angle: string
  camera_move_transition: string
  visual_action: string
  caption_or_voiceover: string
  retention_role: string
}

export interface ViralBreakdown {
  skill: string
  analyzed_at: string
  forensics: {
    stream?: Record<string, any>
    scenes?: {
      shot_count?: number
      avg_shot_length_sec?: number
      pacing_style?: string
      cut_timestamps?: number[]
      shot_segments?: Record<string, any>[]
    }
    audio?: {
      peak_timestamps?: number[]
      quiet_timestamps?: number[]
      mean_rms_db?: number
      max_rms_db?: number
    }
  }
  analysis: {
    summary_zh: string
    genre_positioning: {
      track: string
      target_audience: string
      emotional_value: string
      viral_drivers: string[]
    }
    hook_3s: {
      visual_hook: string
      text_hook: string
      audio_hook: string
      stop_scroll_reason: string
    }
    camera_cinematography: {
      shot_size_progression: string
      camera_angles: string
      camera_movements: string
      lighting_and_color: string
      visual_texture: string
    }
    shot_script: ViralShotRow[]
    editing_and_audio_pacing: {
      cut_rhythm_summary: string
      beat_sync_points: string[]
      captions_detected: string
    }
    remix_formula: {
      keep_invariants: string[]
      swap_variables: string[]
      adaptation_ideas: { title: string; angle: string; opening_hook: string; script_outline: string }[]
      director_brief_zh: string
    }
  }
  markdown_report: string
  keyframes_url?: string
  timeline_url?: string
}

export interface PresetVerificationSummary {
  status: 'unverified' | 'running' | 'passed' | 'failed'
  passed?: boolean
  verification_id?: string
  video_model?: string
  summary_zh?: string
  scores?: Record<string, string>
  failed_gates?: string[]
  video_url?: string
  qa_sheet_url?: string
  verified_at?: string
  updated_at?: string
}

export interface PresetVerificationRun {
  id: string
  status: 'running' | 'passed' | 'failed' | 'dry_run_ok'
  stage: string
  candidate_id?: string
  candidate_title?: string
  items: { kind: string; id: string; name?: string; tag?: string }[]
  character_id: string
  character_name: string
  video_model: string
  video_resolution: string
  duration: number
  aspect_ratio: string
  prompt: string
  video_url?: string
  qa_sheet_url?: string
  qa?: Record<string, any> | null
  passed?: boolean | null
  error?: string
  logs: string[]
  created_at: string
  updated_at: string
}

export interface ExtractedViralAssetItem {
  id: string
  kind: 'outfits' | 'makeups' | 'expressions' | 'actions'
  tag: string
  name: string
  summary_zh?: string
  beat_arc_zh?: string
  prompt: string
  ref_image_url?: string
  best_frame_sec?: number
  verification?: PresetVerificationSummary
}

export interface ExtractedViralAssets {
  extracted_at: string
  candidate_id: string
  overall_vibe_zh?: string
  items: Partial<Record<'outfits' | 'makeups' | 'expressions' | 'actions', ExtractedViralAssetItem>>
  motion_clip?: {
    id: string
    name: string
    duration_sec: number
    beat_arc_zh: string
    video_url?: string
    thumb_url?: string
  } | null
  last_verification?: PresetVerificationSummary | null
}

export interface Candidate {
  id: string
  source: string
  url: string
  aweme_id: string
  author: string
  title: string
  hashtags: string[]
  likes: number | null
  duration: number
  resolution: string
  status: 'queued' | 'downloading' | 'ready' | 'failed'
  selection: 'pending' | 'selected' | 'done' | 'rejected'
  local_video: string
  sheet_path: string
  video_url: string
  sheet_url: string
  breakdown?: ViralBreakdown | null
  extracted_assets?: ExtractedViralAssets | null
  analysis_status?: 'running' | 'done' | 'failed'
  analysis_error?: string
  asset_extract_status?: '' | 'extracting' | 'done' | 'failed'
  asset_extract_error?: string
  error: string
  created_at: string
}

export interface ExpressionTile {
  id: string
  index: number
  row?: number
  col?: number
  label: string
  tags?: string[]
  path: string
  preview_url: string
  width?: number
  height?: number
}

export interface CharacterModel {
  id: string
  name: string
  layout_type: 'four_panel' | 'single_portrait'
  is_default: boolean
  path: string
  preview_url: string
  identity_desc: string
  identity_summary_zh?: string
  expression_sheet?: {
    path: string
    preview_url: string
    cols: number
    rows: number
  } | null
  expression_tiles?: ExpressionTile[]
  created_at?: string
}

export interface MuseCloudVideo {
  name: string
  folder: string
  path: string
  category: string
  source: string
  kind: string
  bytes: number
  size_text: string
  mtime_str: string
  cached: boolean
  local_name: string
  proxy_url: string
  thumb_url: string
  task_id: string
  prompt: string
}

export interface MuseCloudDoc {
  name: string
  folder: string
  size_text?: string
  modified?: string
}

export interface OutputAsset {
  id: string
  role: 'output' | 'reference'
  path: string
  filename: string
  size_bytes: number
  resolution: string
  aspect_ratio: string
  duration: number
  outfit: string
  source_ref: string
  device_summary: string
  notes: string
  updated_at: string
  web_url: string
}

export interface StylePresetItem {
  id: string
  tag?: string
  name: string
  prompt?: string
  summary_zh?: string
  beat_arc_zh?: string
  motion_clip_id?: string
  source_candidate_id?: string
  source_title?: string
  source_url?: string
  source_type?: string
  ref_image_url?: string
  verification?: PresetVerificationSummary
  builtin?: boolean
  ios_version?: string
  aperture?: string
  shutter?: string
  iso?: number
  focal_length?: string
  focal_35mm?: string
  exposure_bias?: string
  white_balance?: string
}

export interface StylePresetsBundle {
  outfits: StylePresetItem[]
  backgrounds: StylePresetItem[]
  makeups: StylePresetItem[]
  expressions: StylePresetItem[]
  actions: StylePresetItem[]
  cameras: StylePresetItem[]
}

export interface PromptTemplateSpec {
  mode: 'exact_replica' | 'similar_type'
  title: string
  upload_video: boolean
  choreography_strategy: string
  anti_similarity_strategy: string
  qa4_rule: string
  template: string
}

export interface PromptTemplatesBundle {
  exact_replica: PromptTemplateSpec
  similar_type: PromptTemplateSpec
}

export interface PitfallEntry {
  id: string
  timestamp: string
  category: string
  symptom: string
  root_cause: string
  fix_applied: string
  prompt_guardrail: string
  prevention_rule: string
  occurrences: number
  status: 'active' | 'archived'
}

export interface SettingsConfig {
  muse2api_base_url: string
  managed?: boolean
  has_api_key: boolean
  masked_key: string
  gemini_cli_bin: string
  gemini_model: string
  auto_extract_viral_assets?: boolean
  auto_verify_viral_assets?: boolean
  verify_video_model?: string
  default_sync_prompt: string
}

export interface CliInfo {
  id: string
  label: string
  bin: string
  installed: boolean
  resolved: string
  version: string
  error: string
}

export interface LegacyJob {
  id: string
  generation_mode?: string
  candidate_id: string
  candidate_title: string
  character_id: string
  character_name: string
  outfit_label: string
  duration: number
  aspect_ratio: string
  prompt: string
  muse_task_id?: string
  status: string
  logs: string[]
  raw_video: string
  raw_video_url: string
  ref_video_url: string
  qa_sheet: string
  qa_sheet_url: string
  gemini_qa: Record<string, any> | null
  final_video: string
  final_video_url: string
  error: string
  created_at: string
  updated_at: string
}

export type GachaCardStatus =
  | 'queued'
  | 'downloading'
  | 'writing_prompt'
  | 'generating_video'
  | 'qa_reviewing'
  | 'passed'
  | 'qa_failed'
  | 'failed'
  | 'cancelled'
  | 'dry_run_ok'

export interface GachaCard {
  id: string
  index: number
  title: string
  summary_tags: string[]
  variant: Record<string, any>
  nodes: Node<Record<string, any>>[]
  edges: Edge[]
  run_id: string
  status: GachaCardStatus
  stage_label: string
  prompt: string
  type_breakdown_zh: string
  choreography_zh: string
  raw_video: string
  raw_video_url: string
  qa_sheet: string
  qa_sheet_url: string
  qa: Record<string, any> | null
  verification: Record<string, any> | null
  selected: boolean
  final_video: string
  final_video_url: string
  asset_id: string
  logs: string[]
  error: string
  updated_at: string
}

export interface GachaBatch {
  id: string
  workflow_id?: string
  workflow_name?: string
  workflow_node_labels?: string[]
  mode: 'exact_replica' | 'similar_type'
  face_only: boolean
  character_id: string
  character_name: string
  character_preview_url: string
  candidate_id: string
  douyin_url: string
  source_title: string
  idea: string
  count: number
  duration: number
  aspect_ratio: string
  dry_run?: boolean
  status: 'running' | 'completed' | 'failed' | 'cancelled'
  error: string
  cards: GachaCard[]
  created_at: string
  updated_at: string
}

export interface PoseGalleryItem {
  id: string
  raw_id: string
  kind: 'costume' | 'pose'
  title: string
  category: string
  tags: string[]
  prompt_hint: string
  summary_zh: string
  thumb_rel: string
  img_rel: string
  thumb_url: string
  img_url: string
}

export interface VideoPluginInfo {
  id: string
  name: string
  stage: string
  stage_label: string
  version: string
  description: string
  builtin: boolean
  locked_enabled: boolean
  enabled: boolean
  config: Record<string, any>
  default_config: Record<string, any>
  file: string
  filename: string
  loaded_at?: string
  error?: string
}

export interface ExpressionMotionItem {
  id: string
  kind: 'kinetic_preset' | 'motion_video'
  category: string
  name: string
  duration_sec: number
  energy: 'subtle' | 'natural' | 'lively'
  tags: string[]
  beat_arc_zh: string
  recommended_tile_keywords?: string[]
  video_url?: string
  thumb_url?: string
  sheet_url?: string
  builtin?: boolean
}

export interface ExpressionMotionCombo {
  id: string
  name: string
  description: string
  motion_ids: string[]
}

export interface ExpressionMotionSynthesis {
  timeline_zh: string
  prompt_block_en: string
  segments: {
    id: string
    name: string
    kind: string
    start_sec: number
    end_sec: number
    beat_arc_zh: string
  }[]
  recommended_tile_keywords?: string[]
  motion_driver_label?: string
}

export interface DirectorPlan {
  reply_zh: string
  mode: 'exact_replica' | 'similar_type'
  face_only: boolean
  character_id: string
  character_name: string
  candidate_id: string
  candidate_title?: string
  douyin_url: string
  idea: string
  count: number
  duration: number
  vivacity_level: 'subtle' | 'natural' | 'lively'
  natural_vivacity: boolean
  costume_refs: PoseGalleryItem[]
  pose_refs: PoseGalleryItem[]
  motion_ids?: string[]
  motion_names?: string[]
  should_launch: boolean
  workflow_id?: string
  workflow_name?: string
  workflow_node_labels?: string[]
  video_model?: string
  video_resolution?: string
}

export interface DirectorMessage {
  id: string
  role: 'user' | 'assistant'
  text: string
  video_breakdown_zh?: string
  ai_picked?: boolean
  cli_used?: string
  cli_error?: string
  pinned_costumes?: PoseGalleryItem[]
  pinned_poses?: PoseGalleryItem[]
  plan?: DirectorPlan
  recommended_costumes?: PoseGalleryItem[]
  recommended_poses?: PoseGalleryItem[]
  workflow_id?: string
  workflow_name?: string
  workflow_node_labels?: string[]
  batch_id?: string
  time: string
}
