# -*- coding: utf-8 -*-
"""完全独立的「抖音爆款选片与差异化复刻工作台」主服务。

特点：
1. 与 muse2api 和主仓库 Skill 彻底解耦，可整包拷贝到其他 Windows / macOS / Linux 电脑直接运行；
2. 远程或本地任意 muse2api 地址均可在网页右上角配置；
3. 原生集成运行本工作台电脑上的本地 `gemini` CLI，实现：
   - 自动视觉分析参考视频 2fps 拼图 + 基础人模，编写七段式防网红脸+三维差异化+抖音真实手机画质提示词；
   - 自动对比原片拼图、成片拼图与基础人模，执行 QA-1..QA-6 逐帧视觉验收并产出修正提示词；
4. 自动下载抖音无水印原片、强制服装/背景/妆容三维改创、iPhone 18 Pro 元数据无损写入与素材库沉淀。
"""

from __future__ import annotations

import base64
import datetime
import json
import mimetypes
import os
import re
import subprocess
import threading
import time
import urllib.parse
import uuid
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from core.douyin_parser import extract_douyin_links, parse_and_download_douyin, parse_markdown_candidates
from core.gemini_cli import (
    analyze_character_identity_with_gemini,
    build_expression_ref_lock,
    build_natural_vivacity_rule,
    check_gemini_cli,
    compute_file_sha256,
    detect_available_clis,
    get_default_prompt_templates,
    list_agy_models,
    review_video_with_gemini,
    write_muse_prompt_with_gemini,
)
from core.muse_client import Muse2APIClient, OMNI, video_options
from core.pitfall_store import PitfallStore
from core.preset_store import (
    DEFAULT_BACKGROUND_PRESETS as BACKGROUND_PRESETS,
    DEFAULT_MAKEUP_PRESETS as MAKEUP_PRESETS,
    DEFAULT_OUTFIT_PRESETS as OUTFIT_PRESETS,
    PresetStore,
)
from core.video_ops import (
    audit_mp4_c2pa,
    inject_iphone18pro_metadata,
    load_asset_index,
    make_contact_sheet,
    probe_video,
    register_asset,
    slice_expression_grid,
    strip_c2pa_from_mp4,
    summarize_video,
)
from core.chat_director import WorkflowChatDirector
from core.expression_motion_store import ExpressionMotionStore
from core.gacha_engine import GachaBatchEngine
from core.daily_batch import DailyBatch
from core.persona_pack import import_persona_pack_zip
from core.plugin_manager import PluginDisabledError, PluginManager
from core.pose_gallery import PoseGalleryStore
from core.viral_analyzer import valid_analysis
from core.viral_asset_extractor import (
    PresetVerificationManager,
    extract_viral_assets_from_candidate,
)
from core.workflow_engine import WorkflowEngine

BASE_DIR = Path(__file__).resolve().parent
DAILY: DailyBatch | None = None
WEB_DIR = BASE_DIR / "web"
WEB_DIST_DIR = WEB_DIR / "dist"
RESOURCES_DIR = BASE_DIR / "resources"
DATA_DIR = BASE_DIR / "data"
CHARACTERS_DIR = DATA_DIR / "characters"
JOBS_DIR = DATA_DIR / "jobs"
WORKFLOW_RUNS_DIR = DATA_DIR / "workflow_runs"
ANALYSES_DIR = DATA_DIR / "analyses"
EXPRESSION_MOTIONS_DIR = DATA_DIR / "expression_motion_clips"
PRESET_REFS_DIR = DATA_DIR / "preset_refs"
PRESET_VERIFICATIONS_DIR = DATA_DIR / "preset_verifications"
INPUTS_DIR = BASE_DIR / "inputs"
OUTPUTS_DIR = BASE_DIR / "outputs"

STATE_FILE = DATA_DIR / "state.json"
SETTINGS_FILE = DATA_DIR / "settings.json"
CHARACTER_PACKS_FILE = DATA_DIR / "character_packs.json"
MUSE_MEDIA_CACHE_FILE = DATA_DIR / "muse_media_cache.json"
STATE_LOCK = threading.RLock()
MUSE_MEDIA_CACHE_LOCK = threading.RLock()
MUSE_MEDIA_CACHE_SOFT_TTL = 300.0
MUSE_MEDIA_CACHE_MEM: dict | None = None
MUSE_MEDIA_REFRESHING = False
MUSE_MEDIA_LAST_ERROR = ""
PITFALLS = PitfallStore(DATA_DIR)
PRESETS = PresetStore(DATA_DIR)
POSE_GALLERY = PoseGalleryStore(DATA_DIR)
PLUGINS = PluginManager(BASE_DIR / "plugins", DATA_DIR, BASE_DIR)
EXPRESSION_MOTIONS: ExpressionMotionStore | None = None
WORKFLOW_ENGINE: WorkflowEngine | None = None
GACHA_ENGINE: GachaBatchEngine | None = None
CHAT_DIRECTOR: WorkflowChatDirector | None = None
PRESET_VERIFIER: PresetVerificationManager | None = None


def get_expression_motions() -> ExpressionMotionStore:
    global EXPRESSION_MOTIONS
    if EXPRESSION_MOTIONS is None:
        ensure_dirs()
        EXPRESSION_MOTIONS = ExpressionMotionStore(DATA_DIR, path_to_web_url, plugins=PLUGINS)
    return EXPRESSION_MOTIONS


def get_preset_verifier() -> PresetVerificationManager:
    global PRESET_VERIFIER
    if PRESET_VERIFIER is None:
        ensure_dirs()
        PRESET_VERIFIER = PresetVerificationManager(
            data_dir=DATA_DIR,
            presets=PRESETS,
            expression_motions=get_expression_motions(),
            list_characters_fn=list_all_characters,
            load_settings_fn=load_settings,
            load_state_fn=load_state,
            save_state_fn=save_state,
            state_lock=STATE_LOCK,
            make_muse_client_fn=make_muse_client,
            build_rule_prompt_fn=build_rule_prompt,
            path_to_web_url_fn=path_to_web_url,
        )
    return PRESET_VERIFIER


def now_iso() -> str:
    return datetime.datetime.now().astimezone().isoformat(timespec="seconds")


def ensure_dirs() -> None:
    for d in (
        DATA_DIR,
        CHARACTERS_DIR,
        JOBS_DIR,
        WORKFLOW_RUNS_DIR,
        ANALYSES_DIR,
        EXPRESSION_MOTIONS_DIR,
        PRESET_REFS_DIR,
        PRESET_VERIFICATIONS_DIR,
        INPUTS_DIR,
        OUTPUTS_DIR,
    ):
        d.mkdir(parents=True, exist_ok=True)


def get_workflow_engine() -> WorkflowEngine:
    global WORKFLOW_ENGINE
    if WORKFLOW_ENGINE is None:
        ensure_dirs()
        WORKFLOW_ENGINE = WorkflowEngine(
            data_dir=DATA_DIR,
            inputs_dir=INPUTS_DIR,
            outputs_dir=OUTPUTS_DIR,
            jobs_dir=JOBS_DIR,
            resources_dir=RESOURCES_DIR,
            pitfalls=PITFALLS,
            load_settings_fn=load_settings,
            load_state_fn=load_state,
            save_state_fn=save_state,
            state_lock=STATE_LOCK,
            list_characters_fn=list_all_characters,
            make_muse_client_fn=make_muse_client,
            build_rule_prompt_fn=build_rule_prompt,
            path_to_web_url_fn=path_to_web_url,
            fetch_muse_media_fn=_fetch_muse_media_live,
            prepare_remix_fn=_prepare_remix,
            load_muse_media_cache_fn=_load_muse_media_cache,
            plugins=PLUGINS,
            expression_motions=get_expression_motions(),
        )
    return WORKFLOW_ENGINE


def get_gacha_engine() -> GachaBatchEngine:
    global GACHA_ENGINE
    if GACHA_ENGINE is None:
        ensure_dirs()
        GACHA_ENGINE = GachaBatchEngine(
            data_dir=DATA_DIR,
            outputs_dir=OUTPUTS_DIR,
            presets=PRESETS,
            pose_gallery=POSE_GALLERY,
            plugins=PLUGINS,
            expression_motions=get_expression_motions(),
            get_workflow_engine_fn=get_workflow_engine,
            list_characters_fn=list_all_characters,
            load_state_fn=load_state,
            load_settings_fn=load_settings,
            path_to_web_url_fn=path_to_web_url,
        )
    return GACHA_ENGINE


def get_chat_director() -> WorkflowChatDirector:
    global CHAT_DIRECTOR
    if CHAT_DIRECTOR is None:
        ensure_dirs()
        CHAT_DIRECTOR = WorkflowChatDirector(
            data_dir=DATA_DIR,
            pose_gallery=POSE_GALLERY,
            presets=PRESETS,
            expression_motions=get_expression_motions(),
            get_gacha_engine_fn=get_gacha_engine,
            list_characters_fn=list_all_characters,
            load_state_fn=load_state,
            load_settings_fn=load_settings,
        )
    return CHAT_DIRECTOR


def load_settings() -> dict:
    ensure_dirs()
    cfg = {
        "muse2api_base_url": os.environ.get("MUSE2API_BASE_URL", "http://127.0.0.1:18610"),
        "muse2api_key": os.environ.get("MUSE2API_KEY", ""),
        "gemini_cli_bin": os.environ.get("AGY_CLI_BIN", os.environ.get("GEMINI_CLI_BIN", "agy")),
        "gemini_model": os.environ.get("AGY_MODEL", os.environ.get("GEMINI_MODEL", "gemini-4-neon-medium")),
        "auto_extract_viral_assets": True,
        "auto_verify_viral_assets": False,
        "verify_video_model": "muse-video-2.0",
        "default_sync_prompt": (
            "请查找并读取你之前生成保存的抖音爆款视频 Markdown（.md）文档，把文档里所有爆款视频的"
            "完整 Markdown 内容（包含标题、点赞/爆点说明和完整抖音链接 https://v.douyin.com/... 或 "
            "https://www.douyin.com/video/...）原样全部输出给我，不要省略任何链接。"
        ),
    }
    if SETTINGS_FILE.exists():
        try:
            saved = json.loads(SETTINGS_FILE.read_text(encoding="utf-8"))
            if isinstance(saved, dict):
                cfg.update({k: v for k, v in saved.items() if v is not None})
        except Exception:  # noqa: BLE001
            pass
    if os.getenv("MUSEFLOW_MANAGED"):
        cfg.update(muse2api_base_url=os.environ["MUSE2API_BASE_URL"], muse2api_key=os.environ["MUSE2API_KEY"])
    return cfg


def save_settings(updates: dict) -> dict:
    cur = load_settings()
    for key in ("muse2api_base_url", "muse2api_key", "gemini_cli_bin", "gemini_model", "default_sync_prompt", "verify_video_model"):
        if key in updates and isinstance(updates[key], str):
            val = updates[key].strip()
            if key == "muse2api_key" and not val:
                continue
            cur[key] = val
    for bkey in ("auto_extract_viral_assets", "auto_verify_viral_assets"):
        if bkey in updates and isinstance(updates[bkey], bool):
            cur[bkey] = updates[bkey]
    if os.getenv("MUSEFLOW_MANAGED"):
        cur.pop("muse2api_base_url", None)
        cur.pop("muse2api_key", None)
    SETTINGS_FILE.write_text(json.dumps(cur, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return load_settings()


def make_muse_client() -> Muse2APIClient:
    s = load_settings()
    return Muse2APIClient(s["muse2api_base_url"], s["muse2api_key"])


def load_state() -> dict:
    ensure_dirs()
    with STATE_LOCK:
        if not STATE_FILE.exists():
            st = {"candidates": [], "characters": [], "jobs": [], "last_muse_sync": None}
            STATE_FILE.write_text(json.dumps(st, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
            return st
        return json.loads(STATE_FILE.read_text(encoding="utf-8"))


def save_state(state: dict) -> None:
    with STATE_LOCK:
        STATE_FILE.write_text(json.dumps(state, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def load_character_packs() -> dict:
    ensure_dirs()
    with STATE_LOCK:
        if not CHARACTER_PACKS_FILE.exists():
            return {}
        try:
            data = json.loads(CHARACTER_PACKS_FILE.read_text(encoding="utf-8"))
            return data if isinstance(data, dict) else {}
        except Exception:  # noqa: BLE001
            return {}


def save_character_packs(packs: dict) -> None:
    with STATE_LOCK:
        CHARACTER_PACKS_FILE.write_text(json.dumps(packs, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def _hydrate_character_pack(item: dict, packs: dict) -> dict:
    cid = str(item.get("id") or "")
    pack = packs.get(cid) or {}
    merged = dict(item)
    if pack.get("identity_desc"):
        merged["identity_desc"] = str(pack["identity_desc"])
    if pack.get("identity_summary_zh"):
        merged["identity_summary_zh"] = str(pack["identity_summary_zh"])
    sheet = pack.get("expression_sheet")
    if isinstance(sheet, dict) and sheet.get("path") and Path(sheet["path"]).exists():
        merged["expression_sheet"] = {
            **sheet,
            "preview_url": path_to_web_url(sheet["path"]),
        }
    else:
        merged["expression_sheet"] = None
    tiles = []
    for t in (pack.get("expression_tiles") or []):
        tp = str(t.get("path") or "")
        if tp and Path(tp).exists():
            tiles.append({**t, "preview_url": path_to_web_url(tp)})
    merged["expression_tiles"] = tiles
    raw_body_refs = pack.get("body_ref_paths") or merged.get("body_ref_paths") or {}
    if isinstance(raw_body_refs, dict):
        valid_body_refs = {
            str(k): str(v)
            for k, v in raw_body_refs.items()
            if v and Path(str(v)).exists()
        }
        merged["body_ref_paths"] = valid_body_refs
        merged["body_ref_urls"] = {k: path_to_web_url(v) for k, v in valid_body_refs.items()}
    else:
        merged["body_ref_paths"] = {}
        merged["body_ref_urls"] = {}
    return merged


def list_all_characters() -> list[dict]:
    packs = load_character_packs()
    custom_preferred: list[dict] = []
    custom_other: list[dict] = []
    for c in load_state().get("characters", []):
        if Path(c.get("path", "")).exists():
            hydrated = _hydrate_character_pack(c, packs)
            if hydrated.get("is_preferred"):
                custom_preferred.append(hydrated)
            else:
                custom_other.append(hydrated)

    defaults: list[dict] = []
    default_opt = RESOURCES_DIR / "default_face_model_opt.jpg"
    if default_opt.exists():
        defaults.append(
            _hydrate_character_pack(
                {
                    "id": "default_base_face",
                    "name": "内置默认基础脸模（四视图）",
                    "layout_type": "four_panel",
                    "is_default": True,
                    "path": str(default_opt),
                    "preview_url": "/files/resources/default_face_model_opt.jpg",
                    "identity_desc": (
                        "exact oval-V face shape, precise facial proportions, refined straight nose, bright "
                        "almond-round eyes with natural aegyo-sal, center-parted long straight dark brown hair "
                        "with soft face-framing strands, soft pink blush, glossy pink lips, neat natural teeth "
                        "and gentle sweet smile line, and slim physique"
                    ),
                },
                packs,
            )
        )
    return custom_preferred + defaults + custom_other


def build_rule_prompt(
    *,
    character: dict,
    outfit_text: str,
    background_text: str,
    makeup_text: str,
    choreography_text: str,
    duration: int,
    aspect_ratio: str,
    generation_mode: str = "exact_replica",
    face_only: bool = True,
    expression_ref_labels: list[str] | None = None,
    natural_vivacity: bool = True,
    vivacity_level: str = "natural",
) -> str:
    """内置七段式规则兜底组装器（支持完整动作复刻、同类原创、多表情锚点 @Image2/@Image3 与解僵自然活人神态）。"""
    id_desc = character.get("identity_desc") or "exact face shape, facial proportions, hair style, and slim physique"
    anti_collage = (
        f"Output a single continuous full-frame {aspect_ratio} video with no turnaround collage or split-screen from @Image1."
        if character.get("layout_type", "four_panel") == "four_panel"
        else f"Output a single continuous full-frame {aspect_ratio} video with no split-screen or collage."
    )
    expr_lock_block = build_expression_ref_lock(expression_ref_labels, generation_mode=generation_mode)
    vivacity_block = build_natural_vivacity_rule(natural_vivacity, vivacity_level)
    if generation_mode == "similar_type":
        choreo = choreography_text.strip() or (
            "0.0-2.0s: start smoothly into a relaxed opening rhythm with natural direct eye contact (never frozen). "
            "2.0-7.0s: sparse fluid upper-body groove and at most 1 clear hand move per second with natural blinking. "
            "Final 1.5s: settle cleanly into a cover-worthy calm smile and slight head tilt (strictly NO goodbye waving)."
        )
        sections = [
            (
                f"Spec & Framing Lock: {anti_collage} {aspect_ratio}, {duration} seconds, 720p, 1x real-time speed, "
                "fixed steady smartphone tripod shot (no scene cuts, no digital zoom, head and body stably in frame, no deep squats). "
                "Remove all on-screen text, Chinese captions, subtitles, UI overlays, and watermarks completely."
            ),
            (
                f"Identity & Native Hairstyle Lock (@Image1): star the exact adult East Asian woman from @Image1—"
                f"tightly lock her exact face shape, facial features, teeth, smile, facial expressions, and native hairstyle/bangs "
                f"strictly to @Image1 ({id_desc}); never invent a conflicting hairstyle or generic influencer face."
            ),
            expr_lock_block,
            vivacity_block,
            f"Outfit & Scene Anchors: {outfit_text.strip()} | Background: {background_text.strip()} (static lived-in environment) | Makeup: {makeup_text.strip()}",
            f"Sparse Beat Timeline (No Goodbye Waving): {choreo}",
            (
                "Smartphone Imperfection Realism: genuine Douyin smartphone footage with natural shadow grain, faint chroma noise, "
                "slight motion blur on fast hands, subtle focus breathing, visible skin texture/pores, natural stray hairs, "
                "realistic fabric folds, and authentic platform compression—never plastic skin smoothing or sterile HD AI studio rendering."
            ),
            "Audio & Restrictions: upbeat 124 BPM dance track synced to beats (no lyrics/dialogue); no face drift, no outfit/hair change, no extra fingers, no waving goodbye.",
        ]
        return "\n\n".join(s for s in sections if s)

    choreo = choreography_text.strip() or (
        "Preserve the exact dance choreography, hand gestures, hip isolations, timing, body angles, "
        "natural eye contact, and beat-synced transitions of @Video1 frame-for-frame."
    )
    sections = [
        (
            f"Complete Base-Model Face Replacement Lock (@Image1): completely replace the head and face "
            f"of the dancer in @Video1 with the exact same individual from @Image1—strictly lock her "
            f"exact facial features (eyebrows, eye shape, nose, philtrum, lips, cheekbones, jawline), "
            f"teeth shape and dental alignment, smile curvature, and facial expressions to @Image1 "
            f"({id_desc}) across every single frame. Every smile, lip movement, eye-crinkle, and "
            f"micro-expression must strictly belong to @Image1's own facial anatomy and natural smile "
            f"mannerisms—never inherit the facial features, teeth, smile, or expressions of @Video1's "
            f"original dancer, and never over-beautify or drift into a generic influencer face."
        ),
        expr_lock_block,
        vivacity_block,
        anti_collage,
        (
            f"Format: {aspect_ratio}, {duration} seconds, 720p, with synchronized audio track, and "
            "remove all on-screen text, Chinese captions, subtitles, UI overlays, and watermarks completely."
        ),
        (
            "Pure Face-Swap Preservation: faithfully keep the EXACT original outfit, accessories, background "
            "environment, lighting, and camera framing of @Video1 unchanged—ONLY replace the dancer's head, face, "
            "hair identity, teeth, and micro-expressions cleanly blended to @Image1's natural skin tone."
            if face_only
            else f"Outfit Differentiation: {outfit_text.strip()}"
        ),
        "" if face_only else f"Background & Lighting Differentiation: {background_text.strip()}",
        "" if face_only else f"Makeup Nuance: {makeup_text.strip()}",
        f"Choreography & Timing: {choreo}",
        (
            "Authentic Camera Quality Constraint: genuine Douyin beauty-filter front-camera "
            "smartphone video footage with soft natural brightening, fine shadow grain and faint "
            "chroma noise, natural motion smear and brief micro-defocus during fast movement or "
            "proximity changes, subtle focus breathing, slight auto-exposure and white-balance drift, "
            "light mobile noise-reduction smoothing, and authentic Douyin platform compression "
            "texture, naturally preserving the handheld camera feel of @Video1—never a sterile, "
            "overly clean, plastic HD AI render."
        ),
        (
            "Sound: preserve the exact upbeat dance music and punchy bass beats from @Video1 "
            "tightly synchronized to every movement and beat drop."
        ),
    ]
    return "\n\n".join(s for s in sections if s)


def path_to_web_url(local_path: str) -> str:
    if not local_path:
        return ""
    p = Path(local_path).resolve()
    roots = (
        ("inputs", INPUTS_DIR.resolve()),
        ("outputs", OUTPUTS_DIR.resolve()),
        ("characters", CHARACTERS_DIR.resolve()),
        ("jobs", JOBS_DIR.resolve()),
        ("workflow_runs", WORKFLOW_RUNS_DIR.resolve()),
        ("analyses", ANALYSES_DIR.resolve()),
        ("expression_motions", EXPRESSION_MOTIONS_DIR.resolve()),
        ("preset_refs", PRESET_REFS_DIR.resolve()),
        ("preset_verifications", PRESET_VERIFICATIONS_DIR.resolve()),
        ("resources", RESOURCES_DIR.resolve()),
    )
    for prefix, base in roots:
        try:
            rel = p.relative_to(base)
            return f"/files/{prefix}/{urllib.parse.quote(rel.as_posix())}"
        except ValueError:
            continue
    return ""


def _hydrate_verification_badge(ver: dict | None) -> dict | None:
    if not isinstance(ver, dict):
        return ver
    out = dict(ver)
    vp = str(out.get("video_path") or "")
    sp = str(out.get("qa_sheet_path") or "")
    out["video_url"] = path_to_web_url(vp) if vp and Path(vp).exists() else ""
    out["qa_sheet_url"] = path_to_web_url(sp) if sp and Path(sp).exists() else ""
    return out


def _hydrate_style_presets(data: dict) -> dict:
    out = dict(data)
    for kind in ("outfits", "backgrounds", "makeups", "expressions", "actions", "cameras"):
        rows = []
        for item in (out.get(kind) or []):
            if not isinstance(item, dict):
                continue
            row = dict(item)
            rp = str(row.get("ref_image_path") or "")
            row["ref_image_url"] = path_to_web_url(rp) if rp and Path(rp).exists() else ""
            if isinstance(row.get("verification"), dict):
                row["verification"] = _hydrate_verification_badge(row["verification"])
            rows.append(row)
        out[kind] = rows
    return out


def _hydrate_extracted_assets(ext: dict | None) -> dict | None:
    if not isinstance(ext, dict):
        return None
    out = dict(ext)
    items_out: dict = {}
    for k, val in (out.get("items") or {}).items():
        if isinstance(val, dict):
            row = dict(val)
            rp = str(row.get("ref_image_path") or "")
            row["ref_image_url"] = path_to_web_url(rp) if rp and Path(rp).exists() else ""
            # 同步素材库中最新验证状态
            live = PRESETS.get_style_preset(k, str(row.get("id") or ""))
            if live and isinstance(live.get("verification"), dict):
                row["verification"] = _hydrate_verification_badge(live["verification"])
            items_out[k] = row
    out["items"] = items_out
    mc = out.get("motion_clip")
    if isinstance(mc, dict):
        mc_row = dict(mc)
        vp = str(mc_row.get("video_path") or "")
        tp = str(mc_row.get("thumb_path") or "")
        mc_row["video_url"] = path_to_web_url(vp) if vp and Path(vp).exists() else ""
        mc_row["thumb_url"] = path_to_web_url(tp) if tp and Path(tp).exists() else ""
        out["motion_clip"] = mc_row
    if isinstance(out.get("last_verification"), dict):
        out["last_verification"] = _hydrate_verification_badge(out["last_verification"])
    return out


# 同一素材的下载后提炼、手动重试及工作流共享互斥锁，避免重复调用模型。
_PREP_LOCKS = [threading.RLock() for _ in range(64)]


def _prep_lock(cid: str):
    return _PREP_LOCKS[hash(cid) % len(_PREP_LOCKS)]


def _update_candidate(cid: str, **fields) -> None:
    with STATE_LOCK:
        state = load_state()
        item = next((x for x in state["candidates"] if x["id"] == cid), None)
        if item:
            item.update(fields)
            save_state(state)


def _analyze_candidate(cid: str, force: bool = False) -> tuple[dict, bool]:
    with _prep_lock(cid):
        cand = next((x for x in load_state()["candidates"] if x["id"] == cid), None)
        if not cand or not Path(cand.get("local_video") or "").is_file():
            raise FileNotFoundError("参考视频不存在，请重新导入")
        old = cand.get("breakdown") or {}
        if not force and valid_analysis(old.get("analysis")):
            return old, True
        settings = load_settings()
        _update_candidate(cid, analysis_status="running", analysis_error="")
        try:
            report = PLUGINS.invoke("viral_deconstructor", {
                "video_path": cand["local_video"], "out_dir": str(ANALYSES_DIR / cid),
                "title": cand.get("title") or cid, "cli_bin": settings["gemini_cli_bin"],
                "model": settings["gemini_model"],
            })["breakdown"]
            _update_candidate(cid, breakdown=report, analysis_status="done", analysis_error="")
            return report, False
        except Exception as exc:
            _update_candidate(cid, analysis_status="failed", analysis_error=str(exc))
            raise


def _extract_candidate_assets_sync(cand_id: str, **kwargs) -> dict:
    with _prep_lock(cand_id):
        return _extract_candidate_assets_locked(cand_id, **kwargs)


def _extract_candidate_assets_locked(
    cand_id: str,
    *,
    force: bool = False,
    include: list[str] | None = None,
    auto_verify: bool = False,
    verify_model: str = "",
    character_id: str = "default_base_face",
    dry_run: bool = False,
) -> dict:
    st = load_state()
    cand = next((c for c in st.get("candidates", []) if c.get("id") == cand_id), None)
    if not cand or not cand.get("local_video") or not Path(cand["local_video"]).exists():
        raise FileNotFoundError("未找到已下载完成的爆款视频，请先等待解析下载完成")

    cached = False
    required = set(include or ("outfits", "makeups", "expressions", "actions"))
    previous = cand.get("extracted_assets") or {}
    items = previous.get("items") or {}
    complete = all(items.get(k, {}).get("id") and PRESETS.get_style_preset(k, items[k]["id"])
                   for k in required - {"motion_clip"})
    if "motion_clip" in required:
        complete = complete and bool(previous.get("motion_clip"))
    if not force and complete:
        extracted = cand["extracted_assets"]
        cached = True
    else:
        with STATE_LOCK:
            s_mark = load_state()
            t_mark = next((x for x in s_mark.get("candidates", []) if x.get("id") == cand_id), None)
            if t_mark:
                t_mark["asset_extract_status"] = "extracting"
                t_mark["asset_extract_error"] = ""
                save_state(s_mark)
        s = load_settings()
        try:
            extracted = extract_viral_assets_from_candidate(
                candidate=cand,
                presets=PRESETS,
                expression_motions=get_expression_motions(),
                refs_dir=PRESET_REFS_DIR,
                cli_bin=s["gemini_cli_bin"],
                model=s["gemini_model"],
                include=include,
            )
        except Exception as exc:  # noqa: BLE001
            with STATE_LOCK:
                s_err = load_state()
                t_err = next((x for x in s_err.get("candidates", []) if x.get("id") == cand_id), None)
                if t_err:
                    t_err["asset_extract_status"] = "failed"
                    t_err["asset_extract_error"] = str(exc)
                    save_state(s_err)
            raise
        with STATE_LOCK:
            s2 = load_state()
            target = next((x for x in s2.get("candidates", []) if x.get("id") == cand_id), None)
            if target:
                if include:
                    extracted["items"] = {**(previous.get("items") or {}), **extracted["items"]}
                    extracted["motion_clip"] = extracted.get("motion_clip") or previous.get("motion_clip")
                target["extracted_assets"] = extracted
                target["asset_extract_status"] = "done"
                target["asset_extract_error"] = ""
                save_state(s2)

    verification = None
    if auto_verify:
        verification = get_preset_verifier().start_verification(
            candidate_id=cand_id,
            character_id=character_id or "default_base_face",
            video_model=verify_model or load_settings().get("verify_video_model") or "muse-video-2.0",
            dry_run=dry_run,
        )

    return {
        "cached": cached,
        "extracted": _hydrate_extracted_assets(extracted),
        "presets": _hydrate_style_presets(PRESETS.get_style_presets()),
        "expression_motions": get_expression_motions().list_library(),
        "verification": verification,
    }


def _prepare_remix(cid: str) -> tuple[dict, dict]:
    """写词前复用已完成的拆解，尊重用户的自动入库开关。"""
    report, _ = _analyze_candidate(cid)
    if load_settings().get("auto_extract_viral_assets", True):
        assets = _extract_candidate_assets_sync(cid)["extracted"]
    else:
        cand = next((x for x in load_state()["candidates"] if x["id"] == cid), {})
        assets = _hydrate_extracted_assets(cand.get("extracted_assets") or {})
    return report["analysis"], assets.get("items") or {}


def _auto_extract_candidate_bg(cand_id: str) -> None:
    s = load_settings()
    if not s.get("auto_extract_viral_assets", True):
        _update_candidate(cand_id, asset_extract_status="")
        return
    try:
        cli = check_gemini_cli(s["gemini_cli_bin"])
        if not cli.get("ok"):
            raise RuntimeError("视觉模型未就绪，请检查设置")
        _extract_candidate_assets_sync(
            cand_id,
            force=False,
            auto_verify=bool(s.get("auto_verify_viral_assets", False)),
            verify_model=str(s.get("verify_video_model") or "muse-video-2.0"),
        )
    except Exception as exc:
        _update_candidate(cand_id, asset_extract_status="failed", asset_extract_error=str(exc))


def _parse_candidate_worker(cand_id: str) -> None:
    st = load_state()
    cand = next((c for c in st["candidates"] if c["id"] == cand_id), None)
    if not cand:
        return
    _update_candidate(cand_id, status="downloading", error="")

    try:
        res = parse_and_download_douyin(cand["url"], INPUTS_DIR)
        vid_path = Path(res["local_video"])
        sheet_path = INPUTS_DIR / f"{vid_path.stem}_ref_sheet.jpg"
        sheet_info = make_contact_sheet(vid_path, sheet_path, fps=2.0)
        summary = sheet_info["summary"]
        register_asset(
            OUTPUTS_DIR,
            vid_path,
            role="reference",
            source_ref=res["canonical_url"],
            notes=f"抖音作者:{res['author']} | {res['desc'][:60]}",
        )
        with STATE_LOCK:
            s2 = load_state()
            item = next((c for c in s2["candidates"] if c["id"] == cand_id), None)
            if item:
                item["status"] = "ready"
                item["asset_extract_status"] = "extracting" if load_settings().get("auto_extract_viral_assets", True) else ""
                item["aweme_id"] = res["aweme_id"]
                item["author"] = res["author"]
                item["title"] = res["desc"] or item["url"]
                item["hashtags"] = res["hashtags"]
                item["likes"] = res["likes"]
                item["duration"] = summary["duration"] or res["duration"]
                item["aspect_ratio"] = summary["aspect_ratio"]
                item["resolution"] = summary["resolution"]
                item["local_video"] = str(vid_path)
                item["sheet_path"] = str(sheet_path)
                item["error"] = ""
                save_state(s2)
        # 下载完成后按配置全自动提炼表情、动作、服装、妆容入素材库（可选自动发起参考验证）
        _auto_extract_candidate_bg(cand_id)
    except Exception as exc:  # noqa: BLE001
        with STATE_LOCK:
            s2 = load_state()
            item = next((c for c in s2["candidates"] if c["id"] == cand_id), None)
            if item:
                item["status"] = "failed"
                item["error"] = str(exc)
                save_state(s2)


def enqueue_candidates(raw_items: list[dict], source: str = "manual") -> list[dict]:
    created: list[dict] = []
    with STATE_LOCK:
        st = load_state()
        existing = {c.get("url", "").strip() for c in st["candidates"]}
        for entry in raw_items:
            url = str(entry.get("url") or "").strip()
            if not url or url in existing:
                continue
            cand = {
                "id": f"cand_{uuid.uuid4().hex[:10]}",
                "source": source,
                "url": url,
                "aweme_id": "",
                "author": str(entry.get("author") or ""),
                "title": str(entry.get("title") or url),
                "hashtags": entry.get("hashtags") or [],
                "likes": entry.get("likes"),
                "duration": 0.0,
                "resolution": "",
                "status": "queued",
                "selection": "pending",
                "local_video": "",
                "sheet_path": "",
                "error": "",
                "created_at": now_iso(),
            }
            st["candidates"].insert(0, cand)
            existing.add(url)
            created.append(cand)
        save_state(st)

    for c in created:
        threading.Thread(target=_parse_candidate_worker, args=(c["id"],), daemon=True).start()
    return created


def _finalize_approved_job(
    job_id: str,
    *,
    qa_result: dict,
    ios_version: str = "iOS 20.2",
    aperture: str = "f/1.78",
    shutter: str = "1/60 s",
    iso: int = 125,
    log_fn=None,
) -> dict:
    """将已通过本地模型严格 QA 验收的任务成片无损写入 iPhone 18 Pro 元数据并自动登记到 outputs/ASSETS.md。"""
    ver = qa_result.get("verification") if isinstance(qa_result, dict) else None
    if not (
        isinstance(qa_result, dict)
        and qa_result.get("passed") is True
        and qa_result.get("all_gates_passed") is True
        and isinstance(ver, dict)
        and ver.get("verified_by_local_model") is True
    ):
        raise PermissionError("强制本地模型验收策略拦截：仅允许通过本地模型 6 关全 PASS 的成片进入封装入库，禁止人工放行。")

    st = load_state()
    job = next((j for j in st["jobs"] if j["id"] == job_id), None)
    if not job or not job.get("raw_video") or not Path(job["raw_video"]).exists():
        raise RuntimeError("尚无待封装的成片视频文件")

    raw_path = Path(job["raw_video"])
    if ver.get("raw_video_sha256") and compute_file_sha256(raw_path) != ver["raw_video_sha256"]:
        raise PermissionError("待封装成片 SHA-256 指纹与本地模型验收凭证不匹配，拒绝封装。")

    stem = re.sub(r"[^a-zA-Z0-9_-]+", "_", raw_path.stem)[:48] or job_id
    ts_tag = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
    final_out = OUTPUTS_DIR / f"{stem}_{ts_tag}_iphone18pro.mp4"
    if log_fn:
        log_fn(f"[元数据写入] 本地模型验收通过，正在自动无损写入 iPhone 18 Pro 元数据 ({ios_version} / {aperture} / {shutter} / ISO {iso})...")
    tags = inject_iphone18pro_metadata(
        raw_path,
        final_out,
        ios_version=ios_version,
        aperture=aperture,
        shutter=shutter,
        iso=iso,
    )
    c2pa_report = None
    if PLUGINS.is_enabled("c2pa_metadata_stripper"):
        if log_fn:
            log_fn("[最后一步 · 清除 C2PA] 正在无损清除 C2PA/JUMBF/XMP 与 SEI 溯源凭证...")
        c2pa_report = PLUGINS.invoke(
            "c2pa_metadata_stripper",
            {"in_path": str(final_out), "out_path": str(final_out), "preserve_clean_apple_tags": True},
        )
        if log_fn:
            log_fn(f"[C2PA 清除完成] {c2pa_report.get('summary_zh', '0 残留')}")
    qa_model = ver.get("model") or "local-cli"
    c2pa_note = " | C2PA已清除(0残留)" if (c2pa_report and (c2pa_report.get("after") or {}).get("clean")) else ""
    rec = register_asset(
        OUTPUTS_DIR,
        final_out,
        role="output",
        outfit=job.get("outfit_label") or "Muse 成品",
        source_ref=job.get("candidate_title") or "",
        notes=f"人模:{job.get('character_name')} | 本地模型({qa_model}) 6/6 PASS 自动封装 iPhone 18 Pro 元数据{c2pa_note}",
    )
    with STATE_LOCK:
        s2 = load_state()
        jj = next((x for x in s2["jobs"] if x["id"] == job_id), None)
        if jj:
            jj["status"] = "approved"
            jj["final_video"] = str(final_out)
            jj["error"] = ""
            jj["updated_at"] = now_iso()
        cc = next((x for x in s2["candidates"] if x["id"] == job.get("candidate_id")), None)
        if cc:
            cc["selection"] = "done"
        save_state(s2)
    if log_fn:
        log_fn(f"[全部完成] 已保存可直发成品 {rec['id']}: {final_out.name}")
    return {"asset": rec, "tags": tags, "final_video": str(final_out), "final_video_url": path_to_web_url(str(final_out))}


def _run_agy_qa_and_auto_tag(job_id: str, *, log_fn=None) -> dict:
    """统一执行：调用本地 agy 逐帧打分验收；通过则自动写入 iPhone 18 Pro 元数据入库，不通过则自动沉淀避坑。"""
    s = load_settings()
    st = load_state()
    job = next((j for j in st["jobs"] if j["id"] == job_id), None)
    if not job:
        raise RuntimeError("任务不存在")
    if not job.get("qa_sheet") or not Path(job["qa_sheet"]).exists():
        raise RuntimeError("缺少 2fps 验收拼图")

    def _append_job_log(line: str) -> None:
        if log_fn:
            log_fn(line)
            return
        with STATE_LOCK:
            s_log = load_state()
            j_log = next((x for x in s_log["jobs"] if x["id"] == job_id), None)
            if j_log:
                j_log.setdefault("logs", []).append(f"[{now_iso()}] {line}")
                j_log["logs"] = j_log["logs"][-120:]
                save_state(s_log)

    _append_job_log("[agy 验收] 正在调用本地 Antigravity CLI 逐帧检查 QA-1 至 QA-6...")
    with STATE_LOCK:
        s0 = load_state()
        jj0 = next((x for x in s0["jobs"] if x["id"] == job_id), None)
        if jj0:
            jj0["status"] = "qa_running"
            jj0["updated_at"] = now_iso()
            save_state(s0)

    qa_stream_buf: list[str] = []

    def _on_qa_event(evt: dict) -> None:
        et = evt.get("type")
        if et == "init":
            _append_job_log(f"[agy 会话就绪] model={evt.get('model')} | conv={str(evt.get('conversation_id') or '')[:12]}")
        elif et == "step":
            st_type = evt.get("step_type") or ""
            st_state = evt.get("state") or ""
            if st_type and st_type not in ("user_input", "system_message"):
                dur = evt.get("duration_seconds")
                dur_txt = f" ({dur:.1f}s)" if isinstance(dur, (int, float)) and dur > 0 else ""
                _append_job_log(f"[agy 步骤 #{evt.get('step_index')}] {st_type} -> {st_state}{dur_txt}")
        elif et == "delta":
            qa_stream_buf.append(str(evt.get("text") or ""))
            joined = "".join(qa_stream_buf)
            if len(joined) >= 160 or "\n" in joined:
                snippet = joined.replace("\n", " ").strip()[:180]
                if snippet:
                    _append_job_log(f"[agy 返回片段] {snippet}")
                qa_stream_buf.clear()
        elif et == "result":
            usage = evt.get("usage") or {}
            _append_job_log(
                f"[agy 完成] status={evt.get('status')} | 耗时={evt.get('duration_seconds')}s | "
                f"tokens={usage.get('total_tokens', 0)} (out={usage.get('output_tokens', 0)})"
            )

    qa_res = review_video_with_gemini(
        cli_bin=s["gemini_cli_bin"],
        model=s["gemini_model"],
        ref_sheet_path=Path(job["ref_sheet"]) if job.get("ref_sheet") and Path(job["ref_sheet"]).exists() else None,
        qa_sheet_path=Path(job["qa_sheet"]),
        face_model_path=Path(job["character_path"]) if job.get("character_path") else (RESOURCES_DIR / "default_face_model_opt.jpg"),
        current_prompt=job["prompt"],
        generation_mode=str(job.get("generation_mode") or "exact_replica"),
        raw_video_path=Path(job["raw_video"]) if job.get("raw_video") else None,
        on_event=_on_qa_event,
    )
    if qa_stream_buf:
        tail = "".join(qa_stream_buf).replace("\n", " ").strip()[:180]
        if tail:
            _append_job_log(f"[agy 返回尾段] {tail}")

    with STATE_LOCK:
        s2 = load_state()
        jj = next((x for x in s2["jobs"] if x["id"] == job_id), None)
        if jj:
            jj["gemini_qa"] = qa_res
            jj["updated_at"] = now_iso()
            save_state(s2)

    if qa_res.get("passed") and qa_res.get("all_gates_passed"):
        if log_fn:
            log_fn(f"[agy 通过] 评分={qa_res.get('scores')}，自动进入 iPhone 18 Pro 元数据封装...")
        pkg = _finalize_approved_job(job_id, qa_result=qa_res, log_fn=log_fn)
        return {"qa": qa_res, "auto_packaged": True, **pkg}

    # 验收未通过：自动沉淀避坑记录，避免下次踩同样的坑
    symptom = str(qa_res.get("symptom") or qa_res.get("summary_zh") or "agy 逐帧验收未通过").strip()[:200]
    fix = str(qa_res.get("fix") or "按 agy 修正提示词重跑").strip()[:200]
    entry = PITFALLS.record(
        category=str(qa_res.get("defect_category") or "qa_artifact"),
        symptom=symptom,
        root_cause=str(qa_res.get("summary_zh") or "逐帧验收检出瑕疵")[:240],
        fix_applied=fix,
        prevention_rule=fix,
    )
    with STATE_LOCK:
        s3 = load_state()
        jj3 = next((x for x in s3["jobs"] if x["id"] == job_id), None)
        if jj3:
            jj3["status"] = "qa_failed"
            jj3["error"] = f"agy 逐帧验收未通过（已自动记入避坑 {entry['id']}）：{symptom}"
            jj3["updated_at"] = now_iso()
            save_state(s3)
    if log_fn:
        log_fn(f"[agy 未通过] 已自动沉淀避坑 {entry['id']}，请查看评分与修正提示词。")
    return {"qa": qa_res, "auto_packaged": False, "pitfall": entry}


def _pull_muse_and_qa_worker(job_id: str, fname: str, folder: str = "", local_name: str = "") -> None:
    """后台线程：必要时先从 Muse 云端同步到本地缓存 -> 拉取成品 -> 抽 2fps 拼图 -> 本地 agy 逐帧验收 -> 通过即自动写 iPhone 18 Pro 元数据入库。"""
    def log_fn(line: str) -> None:
        with STATE_LOCK:
            s = load_state()
            jj = next((x for x in s["jobs"] if x["id"] == job_id), None)
            if jj:
                jj.setdefault("logs", []).append(f"[{now_iso()}] {line}")
                jj["logs"] = jj["logs"][-100:]
                save_state(s)

    try:
        jdir = JOBS_DIR / job_id
        jdir.mkdir(parents=True, exist_ok=True)
        client = make_muse_client()
        resolved_local = (local_name or "").strip()
        if not resolved_local:
            log_fn(f"[云端同步] 正在通知 muse2api 从 {folder or 'workspace/imagine_media'} 下载 {fname}...")
            sync_res = client.sync_cloud_video(fname, folder=folder or "workspace/imagine_media", timeout=180)
            resolved_local = str(sync_res.get("local_name") or "").strip()
            if not resolved_local:
                raise RuntimeError(f"云端同步未返回本地文件名: {sync_res}")
            log_fn(f"[云端同步完成] 已缓存为 {resolved_local} ({sync_res.get('bytes', 0)} 字节, via={sync_res.get('via', '-')})")

        raw_out = jdir / resolved_local
        qname = urllib.parse.quote(resolved_local, safe="")
        media_url = client.base_url.rstrip("/") + f"/v1/media/{qname}"
        log_fn(f"[拉取] 正在从 muse2api 下载成品 {resolved_local}...")
        size = client.download_url(media_url, raw_out)
        log_fn(f"[拉取完成] {resolved_local} ({size} 字节)，正在生成 2fps 逐帧验收拼图...")
        qa_sheet = jdir / "qa_sheet.jpg"
        info = make_contact_sheet(raw_out, qa_sheet, fps=2.0)
        summary = info["summary"]
        with STATE_LOCK:
            s2 = load_state()
            jj = next((x for x in s2["jobs"] if x["id"] == job_id), None)
            if jj:
                jj["raw_video"] = str(raw_out)
                jj["qa_sheet"] = str(qa_sheet)
                jj["duration"] = int(round(summary["duration"] or 15))
                jj["aspect_ratio"] = summary["aspect_ratio"]
                jj["updated_at"] = now_iso()
                save_state(s2)

        _run_agy_qa_and_auto_tag(job_id, log_fn=log_fn)
    except Exception as exc:  # noqa: BLE001
        log_fn(f"[失败] {exc}")
        with STATE_LOCK:
            s3 = load_state()
            jj3 = next((x for x in s3["jobs"] if x["id"] == job_id), None)
            if jj3:
                jj3["status"] = "failed"
                jj3["error"] = str(exc)
                jj3["updated_at"] = now_iso()
                save_state(s3)


def _make_job_logger(job_id: str):
    def log_fn(line: str) -> None:
        with STATE_LOCK:
            s = load_state()
            jj = next((x for x in s["jobs"] if x["id"] == job_id), None)
            if jj:
                jj.setdefault("logs", []).append(f"[{now_iso()}] {line}")
                jj["logs"] = jj["logs"][-120:]
                save_state(s)
    return log_fn


def _extract_task_id_from_job(job: dict) -> str:
    tid = str(job.get("muse_task_id") or "").strip()
    if tid:
        return tid
    for line in job.get("logs") or []:
        m = re.search(r"task_id=(task_[a-zA-Z0-9_]+)", str(line))
        if m:
            return m.group(1)
    return ""


def _mtime_age_minutes(mtime_str: str) -> float:
    """将 Muse 文件时间文本（如 9m / 45s / 2h / Dec 24）粗估为分钟数用于排序最新成片。"""
    s = str(mtime_str or "").strip().lower()
    if not s or "just" in s or "now" in s or "刚刚" in s:
        return 0.1
    m = re.match(r"^(\d+)\s*(s|sec|秒)$", s)
    if m:
        return int(m.group(1)) / 60.0
    m = re.match(r"^(\d+)\s*(m|min|分钟?)$", s)
    if m:
        return float(m.group(1))
    m = re.match(r"^(\d+)\s*(h|hr|小时)$", s)
    if m:
        return float(m.group(1)) * 60.0
    return 99999.0


def _finish_raw_video_and_qa(job_id: str, raw_out: Path, log_fn, *, auto_qa: bool = True) -> dict:
    """成片落盘后的统一收口：抽 2fps 拼图 -> 切入 qa_pending（前端即可立即预览验收）-> 可选自动触发 agy 验收。"""
    job_dir = JOBS_DIR / job_id
    qa_sheet = job_dir / "qa_sheet.jpg"
    info = make_contact_sheet(raw_out, qa_sheet, fps=2.0)
    summary = info["summary"]
    with STATE_LOCK:
        s2 = load_state()
        jj = next((x for x in s2["jobs"] if x["id"] == job_id), None)
        if jj:
            jj["status"] = "qa_pending"
            jj["raw_video"] = str(raw_out)
            jj["qa_sheet"] = str(qa_sheet)
            if summary.get("duration"):
                jj["duration"] = int(round(summary["duration"]))
            jj["error"] = ""
            jj["updated_at"] = now_iso()
            save_state(s2)
    log_fn(f"[成片就绪] 已拉回成片并生成 2fps 验收拼图 ({summary.get('resolution', '-')}, {summary.get('duration', 0)}s)，页面已可预览验收。")

    if auto_qa:
        cli_check = check_gemini_cli(load_settings()["gemini_cli_bin"])
        if cli_check.get("ok"):
            return _run_agy_qa_and_auto_tag(job_id, log_fn=log_fn)
        log_fn("[提示] 本机未检测到 agy CLI，已停在待人工验收状态。")
    return {"raw_video": str(raw_out), "qa_sheet": str(qa_sheet), "status": "qa_pending"}


def _recover_job_from_muse_cloud(
    job_id: str,
    *,
    cloud_name: str = "",
    folder: str = "",
    log_fn=None,
    auto_qa: bool = False,
) -> dict:
    """从 muse2api 任务或 Muse 云端最新生成项目中自动找回已完成视频并拉回本地供页面验收。"""
    log_fn = log_fn or _make_job_logger(job_id)
    st = load_state()
    job = next((j for j in st["jobs"] if j["id"] == job_id), None)
    if not job:
        raise RuntimeError("任务不存在")
    if job.get("video_model") == OMNI:
        raise RuntimeError("Google Flow 任务不支持从 Muse 云端恢复")

    job_dir = JOBS_DIR / job_id
    job_dir.mkdir(parents=True, exist_ok=True)
    raw_out = job_dir / "raw_output.mp4"
    client = make_muse_client()

    # 路径 1：先核查原 muse_task_id 是否已 succeeded/completed，是则秒下 /content
    task_id = _extract_task_id_from_job(job)
    if task_id and not cloud_name:
        try:
            tk = client.get_video_task(task_id, timeout=20)
            tk_status = str(tk.get("status") or "").lower()
            if tk_status in ("succeeded", "completed"):
                log_fn(f"[云端取回] 检测到任务 {task_id} 已完成，直接下载成片...")
                size = client.download_video_content(task_id, raw_out)
                log_fn(f"[下载完成] {raw_out.name} ({size} 字节)")
                res = _finish_raw_video_and_qa(job_id, raw_out, log_fn, auto_qa=auto_qa)
                return {"via": "task_content", "task_id": task_id, **res}
        except Exception as exc:  # noqa: BLE001
            log_fn(f"[核查任务 {task_id}] 无法直接拉取 /content ({exc})，改查 Muse 云端成品目录...")

    # 路径 2：扫描 Muse 云端最新生成的复刻视频（支持指定文件名、对比提交前快照，或取最新 30 分钟内 video-projects）
    target_name = cloud_name.strip()
    target_folder = folder.strip() or "workspace/imagine_media"
    if not target_name:
        log_fn("[云端取回] 正在扫描 Muse 云端最新生成视频（检查 video-projects 与 imagine_media）...")
        try:
            cloud = _fetch_muse_media_live(refresh=True)
        except Exception:
            cloud = _load_muse_media_cache() or {}
        media = cloud.get("media") or []
        known = set(job.get("known_cloud_names") or [])
        used_names = {
            str(x.get("recovered_cloud_name") or "")
            for x in st.get("jobs", [])
            if x.get("id") != job_id and x.get("recovered_cloud_name")
        }
        candidates_v = [m for m in media if m.get("name") and m["name"] not in used_names]
        # 优先 1：提交任务后新出现的云端视频
        newly_added = [m for m in candidates_v if known and m["name"] not in known]
        pool = newly_added if newly_added else [m for m in candidates_v if m.get("source") == "muse_video_project"]
        if not pool:
            pool = candidates_v
        pool.sort(key=lambda m: (_mtime_age_minutes(m.get("mtime_str", "")), 0 if m.get("source") == "muse_video_project" else 1))
        chosen = pool[0] if pool else None
        # 若没有提交前快照，要求目标必须是在 90 分钟内生成的最新项目，避免误抓几天前的旧视频
        if not chosen or (not newly_added and _mtime_age_minutes(chosen.get("mtime_str", "")) > 90.0):
            raise RuntimeError("Muse 云端暂未发现最近新生成的成片，请确认 Muse 会话已出片或前往 Tab 3 手动选择具体视频。")
        target_name = str(chosen["name"])
        target_folder = str(chosen.get("folder") or "workspace/imagine_media")
        log_fn(f"[命中云端成片] {target_name} ({chosen.get('size_text') or chosen.get('bytes', 0)} · {chosen.get('mtime_str', '-')})")

    log_fn(f"[云端同步] 正在从 Muse 云端下载 {target_name} 到本机...")
    sync_res = client.sync_cloud_video(target_name, folder=target_folder, timeout=180)
    local_name = str(sync_res.get("local_name") or "").strip()
    if not local_name:
        raise RuntimeError(f"云端同步未返回本地文件名: {sync_res}")
    qname = urllib.parse.quote(local_name, safe="")
    media_url = client.base_url.rstrip("/") + f"/v1/media/{qname}"
    size = client.download_url(media_url, raw_out)
    log_fn(f"[取回成功] {target_name} -> {raw_out.name} ({size} 字节, via={sync_res.get('via', '-')})")

    _patch_muse_media_cache_item(
        target_name,
        {
            "cached": True,
            "local_name": local_name,
            "bytes": int(sync_res.get("bytes") or size),
            "proxy_url": f"/api/muse/proxy/media/{qname}",
            "thumb_url": f"/api/muse/proxy/thumb/{qname}",
        },
    )
    with STATE_LOCK:
        s_rec = load_state()
        jj_rec = next((x for x in s_rec["jobs"] if x["id"] == job_id), None)
        if jj_rec:
            jj_rec["recovered_cloud_name"] = target_name
            save_state(s_rec)

    res = _finish_raw_video_and_qa(job_id, raw_out, log_fn, auto_qa=auto_qa)
    return {"via": "muse_cloud_recovery", "cloud_name": target_name, "local_name": local_name, **res}


def _resume_single_job_worker(job_id: str) -> None:
    """服务重启后自动续接之前处于 running 状态但未落盘成片的任务。"""
    log_fn = _make_job_logger(job_id)
    st = load_state()
    job = next((j for j in st["jobs"] if j["id"] == job_id), None)
    if not job or job.get("raw_video"):
        return
    task_id = _extract_task_id_from_job(job)
    job_dir = JOBS_DIR / job_id
    job_dir.mkdir(parents=True, exist_ok=True)
    raw_out = job_dir / "raw_output.mp4"

    try:
        client = make_muse_client()
        if task_id:
            tk = client.get_video_task(task_id, timeout=20)
            tk_status = str(tk.get("status") or "").lower()
            if tk_status in ("queued", "processing", "running"):
                log_fn(f"[断点续接] 检测到 {task_id} 仍在 muse2api 生成中 ({tk_status})，继续轮询...")
                client.poll_video_task(task_id=task_id, output_path=raw_out, log_fn=log_fn)
                _finish_raw_video_and_qa(job_id, raw_out, log_fn, auto_qa=True)
                return
            if tk_status in ("succeeded", "completed"):
                log_fn(f"[断点续接] {task_id} 已完成，直接下载成片...")
                client.download_video_content(task_id, raw_out)
                _finish_raw_video_and_qa(job_id, raw_out, log_fn, auto_qa=True)
                return
        # 若原任务已报超时失败，自动尝试去 Muse 云端找回已完成成片（先停在 qa_pending 供用户立即可见验收）
        log_fn("[断点续接] 尝试从 Muse 云端自动找回该任务已生成的成片...")
        _recover_job_from_muse_cloud(job_id, log_fn=log_fn, auto_qa=False)
    except Exception as exc:  # noqa: BLE001
        log_fn(f"[续接结束] 暂未自动取回成片 ({exc})，可在任务页点击『从 Muse 云端取回成片』手动重试。")
        with STATE_LOCK:
            s2 = load_state()
            jj = next((x for x in s2["jobs"] if x["id"] == job_id), None)
            if jj and jj.get("status") == "running" and not jj.get("raw_video"):
                jj["status"] = "failed"
                jj["error"] = f"生成轮询中断或超时，未自动取回成片：{exc}"
                jj["updated_at"] = now_iso()
                save_state(s2)


def _run_job_worker(job_id: str) -> None:
    log_fn = _make_job_logger(job_id)

    with STATE_LOCK:
        st = load_state()
        job = next((x for x in st["jobs"] if x["id"] == job_id), None)
        if not job:
            return
        gen_mode = str(job.get("generation_mode") or "exact_replica")
        mode_zh = "同类爆款原创生成" if gen_mode == "similar_type" else "完整动作复刻"
        cache_now = _load_muse_media_cache() or {}
        if not job.get("known_cloud_names") and cache_now.get("media"):
            job["known_cloud_names"] = [str(m.get("name") or "") for m in cache_now["media"] if m.get("name")]
        job["status"] = "running"
        job["logs"] = [f"[{now_iso()}] 启动独立 muse2api 任务（{mode_zh}）..."]
        save_state(st)

    def _on_task_created(tid: str) -> None:
        with STATE_LOCK:
            s_t = load_state()
            jj_t = next((x for x in s_t["jobs"] if x["id"] == job_id), None)
            if jj_t:
                jj_t["muse_task_id"] = tid
                jj_t["updated_at"] = now_iso()
                save_state(s_t)

    job_dir = JOBS_DIR / job_id
    job_dir.mkdir(parents=True, exist_ok=True)
    (job_dir / "prompt.txt").write_text(job["prompt"], encoding="utf-8")
    raw_out = job_dir / "raw_output.mp4"

    try:
        client = make_muse_client()
        vid_arg = (
            Path(job["video_path"])
            if gen_mode != "similar_type" and job.get("video_path") and Path(job["video_path"]).exists()
            else None
        )
        client.run_video_edit(
            **video_options(job, job["duration"], job["aspect_ratio"]),
            video_path=vid_arg,
            face_path=Path(job["character_path"]),
            prompt=job["prompt"],
            duration=job["duration"],
            aspect_ratio=job["aspect_ratio"],
            output_path=raw_out,
            log_fn=log_fn,
            generation_mode=gen_mode,
            on_task_created=_on_task_created,
        )
        _finish_raw_video_and_qa(job_id, raw_out, log_fn, auto_qa=True)
    except Exception as exc:  # noqa: BLE001
        err_msg = str(exc)
        log_fn(f"[异常] {err_msg}")
        # 若是 progress>=25 或轮询超时，自动去 Muse 云端找回已出片视频（自动化解 L-002！）
        if job.get("video_model") != OMNI and any(tok in err_msg.lower() for tok in ("超时", "timeout", "progress=40", "progress=25")):
            try:
                log_fn("[自动自愈] 检测到轮询超时但 Muse 网页可能已出片，自动去 Muse 云端取回成片...")
                _recover_job_from_muse_cloud(job_id, log_fn=log_fn, auto_qa=True)
                return
            except Exception as rec_exc:  # noqa: BLE001
                log_fn(f"[自动自愈未命中] {rec_exc}")
        with STATE_LOCK:
            s2 = load_state()
            jj = next((x for x in s2["jobs"] if x["id"] == job_id), None)
            if jj:
                jj["status"] = "failed"
                jj["error"] = err_msg
                jj["updated_at"] = now_iso()
                save_state(s2)


def _load_muse_media_cache() -> dict | None:
    """读取本机磁盘/内存中的 Muse 成品视频目录缓存，保证切换成品库 Tab 毫秒级秒开。"""
    global MUSE_MEDIA_CACHE_MEM
    with MUSE_MEDIA_CACHE_LOCK:
        if isinstance(MUSE_MEDIA_CACHE_MEM, dict):
            return MUSE_MEDIA_CACHE_MEM
        if MUSE_MEDIA_CACHE_FILE.exists():
            try:
                data = json.loads(MUSE_MEDIA_CACHE_FILE.read_text(encoding="utf-8"))
                if isinstance(data, dict) and isinstance(data.get("media"), list):
                    MUSE_MEDIA_CACHE_MEM = data
                    return data
            except Exception:  # noqa: BLE001
                pass
        return None


def _save_muse_media_cache(payload: dict) -> dict:
    """原子写入本机成品视频目录缓存。"""
    global MUSE_MEDIA_CACHE_MEM
    rec = dict(payload)
    rec["cached_ts"] = time.time()
    rec["cached_at"] = now_iso()
    with MUSE_MEDIA_CACHE_LOCK:
        MUSE_MEDIA_CACHE_MEM = rec
        try:
            DATA_DIR.mkdir(parents=True, exist_ok=True)
            tmp = MUSE_MEDIA_CACHE_FILE.with_suffix(".tmp")
            tmp.write_text(json.dumps(rec, ensure_ascii=False), encoding="utf-8")
            os.replace(tmp, MUSE_MEDIA_CACHE_FILE)
        except Exception:  # noqa: BLE001
            pass
    return rec


def _patch_muse_media_cache_item(cloud_name: str, updates: dict) -> None:
    """单条视频云端同步完成后，原地更新本机缓存中的 cached 状态与代理地址。"""
    with MUSE_MEDIA_CACHE_LOCK:
        cache = _load_muse_media_cache()
        if not cache or not isinstance(cache.get("media"), list):
            return
        changed = False
        for item in cache["media"]:
            if item.get("name") == cloud_name:
                item.update(updates)
                changed = True
                break
        if changed:
            _save_muse_media_cache(cache)


def _fetch_muse_media_live(*, refresh: bool = False) -> dict:
    """实际请求 muse2api 获取成品视频列表并回写本机缓存。"""
    global MUSE_MEDIA_LAST_ERROR
    client = make_muse_client()
    try:
        cloud = client.list_cloud_videos(refresh=refresh, timeout=180)
        items = []
        for v in cloud.get("videos") or []:
            name = str(v.get("name") or "")
            local_name = str(v.get("local_name") or "")
            qlocal = urllib.parse.quote(local_name, safe="") if local_name else ""
            items.append(
                {
                    "name": name,
                    "folder": str(v.get("folder") or "workspace/imagine_media"),
                    "path": str(v.get("path") or name),
                    "category": str(v.get("category") or "Muse 生成复刻"),
                    "source": str(v.get("source") or "muse_imagine_media"),
                    "kind": "video",
                    "bytes": int(v.get("bytes") or 0),
                    "size_text": str(v.get("size_text") or ""),
                    "mtime_str": str(v.get("modified") or ""),
                    "cached": bool(v.get("cached") and local_name),
                    "local_name": local_name,
                    "proxy_url": f"/api/muse/proxy/media/{qlocal}" if local_name else "",
                    "thumb_url": f"/api/muse/proxy/thumb/{qlocal}" if local_name else "",
                    "task_id": str(v.get("task_id") or ""),
                    "prompt": str(v.get("prompt") or "")[:360],
                }
            )
        payload = {
            "ok": True,
            "cloud_mode": True,
            "from_cache": bool(cloud.get("from_cache")),
            "categories": cloud.get("categories") or [],
            "media": items,
            "count": len(items),
        }
    except Exception as cloud_exc:  # noqa: BLE001
        if "HTTP 404" not in str(cloud_exc):
            MUSE_MEDIA_LAST_ERROR = str(cloud_exc)
            raise
        # 兼容旧版 muse2api（未启用 /v1/muse/cloud/videos 时降级读取本地 /admin/media）
        media_res = client.list_media()
        items = []
        for m in media_res.get("media") or []:
            name = str(m.get("name") or "")
            if not name or m.get("kind") != "video":
                continue
            qname = urllib.parse.quote(name, safe="")
            mtime = int(m.get("mtime") or 0)
            mtime_str = (
                datetime.datetime.fromtimestamp(mtime).astimezone().strftime("%Y-%m-%d %H:%M:%S")
                if mtime > 0
                else ""
            )
            items.append(
                {
                    "name": name,
                    "folder": "local_media",
                    "path": name,
                    "category": "本地缓存成品",
                    "source": "local_cache",
                    "kind": "video",
                    "bytes": int(m.get("bytes") or 0),
                    "size_text": "",
                    "mtime_str": mtime_str,
                    "cached": True,
                    "local_name": name,
                    "proxy_url": f"/api/muse/proxy/media/{qname}",
                    "thumb_url": f"/api/muse/proxy/thumb/{qname}",
                    "task_id": "",
                    "prompt": "",
                }
            )
        payload = {
            "ok": True,
            "cloud_mode": False,
            "from_cache": False,
            "categories": [{"name": "本地缓存成品", "count": len(items)}] if items else [],
            "media": items,
            "count": len(items),
        }

    MUSE_MEDIA_LAST_ERROR = ""
    prev = _load_muse_media_cache()
    prev_cnt = len((prev or {}).get("media") or [])
    if len(payload["media"]) > 0 or prev_cnt == 0:
        return _save_muse_media_cache(payload)
    return prev


def _set_muse_media_refreshing(flag: bool) -> None:
    global MUSE_MEDIA_REFRESHING
    with MUSE_MEDIA_CACHE_LOCK:
        MUSE_MEDIA_REFRESHING = bool(flag)


def _kick_muse_media_bg_refresh(*, force_remote_refresh: bool = False) -> bool:
    """启动单实例后台线程静默刷新成品视频缓存，避免阻塞切换 Tab。"""
    global MUSE_MEDIA_REFRESHING, MUSE_MEDIA_LAST_ERROR
    with MUSE_MEDIA_CACHE_LOCK:
        if MUSE_MEDIA_REFRESHING:
            return False
        MUSE_MEDIA_REFRESHING = True

    def _worker() -> None:
        global MUSE_MEDIA_REFRESHING, MUSE_MEDIA_LAST_ERROR
        try:
            _fetch_muse_media_live(refresh=force_remote_refresh)
        except Exception as exc:  # noqa: BLE001
            MUSE_MEDIA_LAST_ERROR = str(exc)
        finally:
            with MUSE_MEDIA_CACHE_LOCK:
                MUSE_MEDIA_REFRESHING = False

    threading.Thread(target=_worker, daemon=True, name="workbench-muse-media-refresh").start()
    return True


class StandaloneHandler(BaseHTTPRequestHandler):
    def log_message(self, format: str, *args) -> None:  # noqa: A002
        return

    def _require_local_client(self) -> bool:
        """强制仅限本机环回访问（127.0.0.1 / ::1），拒绝一切局域网或公网连接。"""
        ip = (self.client_address[0] or "").strip()
        if ip not in ("127.0.0.1", "::1", "::ffff:127.0.0.1"):
            self.send_json(
                {"error": "本地安全锁已启用：本工作台仅允许本机 127.0.0.1 访问，禁止上线或局域网外访。"},
                status=403,
            )
            return False
        return True

    def send_json(self, data: object, status: int = 200) -> None:
        body = json.dumps(data, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def read_json(self) -> dict:
        n = int(self.headers.get("Content-Length", "0") or "0")
        raw = self.rfile.read(n) if n > 0 else b"{}"
        return json.loads(raw.decode("utf-8", errors="replace") or "{}")

    def serve_file(self, path: Path) -> None:
        if not path.exists() or not path.is_file():
            self.send_error(HTTPStatus.NOT_FOUND)
            return
        total = path.stat().st_size
        ext = path.suffix.lower()
        explicit_mime = {
            ".js": "application/javascript; charset=utf-8",
            ".mjs": "application/javascript; charset=utf-8",
            ".css": "text/css; charset=utf-8",
            ".html": "text/html; charset=utf-8",
            ".svg": "image/svg+xml",
            ".json": "application/json; charset=utf-8",
            ".woff2": "font/woff2",
            ".png": "image/png",
            ".jpg": "image/jpeg",
            ".jpeg": "image/jpeg",
            ".mp4": "video/mp4",
        }
        ctype = explicit_mime.get(ext) or mimetypes.guess_type(str(path))[0] or "application/octet-stream"
        rng = self.headers.get("Range")
        start, end, status = 0, total - 1, HTTPStatus.OK
        if rng and rng.startswith("bytes="):
            m = re.match(r"bytes=(\d*)-(\d*)", rng)
            if m:
                start = int(m.group(1)) if m.group(1) else 0
                end = min(int(m.group(2)) if m.group(2) else total - 1, total - 1)
                if start <= end:
                    status = HTTPStatus.PARTIAL_CONTENT
        length = end - start + 1
        self.send_response(status)
        self.send_header("Content-Type", ctype)
        self.send_header("Accept-Ranges", "bytes")
        self.send_header("Content-Length", str(length))
        if status == HTTPStatus.PARTIAL_CONTENT:
            self.send_header("Content-Range", f"bytes {start}-{end}/{total}")
        self.end_headers()
        with path.open("rb") as fh:
            fh.seek(start)
            left = length
            while left > 0:
                buf = fh.read(min(1 << 16, left))
                if not buf:
                    break
                self.wfile.write(buf)
                left -= len(buf)

    def resolve_safe_file(self, req_path: str) -> Path | None:
        parts = urllib.parse.unquote(req_path[len("/files/") :]).split("/", 1)
        if len(parts) != 2:
            return None
        root_map = {
            "inputs": INPUTS_DIR.resolve(),
            "outputs": OUTPUTS_DIR.resolve(),
            "characters": CHARACTERS_DIR.resolve(),
            "jobs": JOBS_DIR.resolve(),
            "workflow_runs": WORKFLOW_RUNS_DIR.resolve(),
            "analyses": ANALYSES_DIR.resolve(),
            "expression_motions": EXPRESSION_MOTIONS_DIR.resolve(),
            "preset_refs": PRESET_REFS_DIR.resolve(),
            "preset_verifications": PRESET_VERIFICATIONS_DIR.resolve(),
            "resources": RESOURCES_DIR.resolve(),
        }
        base = root_map.get(parts[0])
        if not base:
            return None
        target = (base / parts[1]).resolve()
        try:
            target.relative_to(base)
        except ValueError:
            return None
        return target

    def _serve_spa_or_static(self, path: str) -> bool:
        """从本地编译产物 web/dist/ 提供现代前端资源（完全离线无外部 CDN）。"""
        if not (WEB_DIST_DIR / "index.html").exists():
            if path in ("/", "/index.html"):
                self.serve_file(WEB_DIR / "index.html")
                return True
            return False
        if path in ("/", "/index.html"):
            self.serve_file(WEB_DIST_DIR / "index.html")
            return True
        rel = urllib.parse.unquote(path.lstrip("/"))
        dist_root = WEB_DIST_DIR.resolve()
        cand = (dist_root / rel).resolve()
        try:
            cand.relative_to(dist_root)
        except ValueError:
            return False
        if cand.exists() and cand.is_file():
            self.serve_file(cand)
            return True
        return False

    def do_GET(self) -> None:
        if not self._require_local_client():
            return
        path = urllib.parse.urlparse(self.path).path
        if not path.startswith("/api/") and not path.startswith("/files/"):
            if self._serve_spa_or_static(path):
                return
            if (WEB_DIST_DIR / "index.html").exists():
                self.serve_file(WEB_DIST_DIR / "index.html")
                return
            self.send_error(HTTPStatus.NOT_FOUND)
            return
        if path.startswith("/files/"):
            fp = self.resolve_safe_file(path)
            if not fp:
                self.send_error(HTTPStatus.FORBIDDEN)
                return
            self.serve_file(fp)
            return
        if path == "/api/daily" and DAILY:
            query = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)
            self.send_json(DAILY.snapshot(query.get("date", [""])[0]))
            return
        if path == "/api/health":
            self.send_json(
                {
                    "ok": True,
                    "mode": "local_studio",
                    "local_only": True,
                    "qa_policy": "mandatory_local_model_only",
                    "time": now_iso(),
                }
            )
            return
        if path == "/api/cli/detect":
            qs = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)
            refresh = str((qs.get("refresh") or ["0"])[0]) in ("1", "true", "yes")
            self.send_json({"ok": True, "clis": detect_available_clis(refresh=refresh)})
            return
        if path == "/api/workflows":
            self.send_json({"ok": True, "workflows": PRESETS.list_workflows()})
            return
        if path == "/api/workflows/runs":
            self.send_json({"ok": True, "runs": get_workflow_engine().list_runs()})
            return
        m_run_stream = re.match(r"^/api/workflows/runs/([^/]+)/stream$", path)
        if m_run_stream:
            run_id = m_run_stream.group(1)
            engine = get_workflow_engine()
            run = engine.get_run(run_id)
            if not run:
                self.send_json({"error": "工作流运行记录不存在"}, status=404)
                return
            self.send_response(HTTPStatus.OK)
            self.send_header("Content-Type", "text/event-stream; charset=utf-8")
            self.send_header("Cache-Control", "no-store, no-cache")
            self.send_header("X-Accel-Buffering", "no")
            self.end_headers()
            q = engine.subscribe(run_id)
            try:
                snap = ("data: " + json.dumps({"type": "snapshot", "run": run}, ensure_ascii=False) + "\n\n").encode("utf-8")
                self.wfile.write(snap)
                self.wfile.flush()
                if run.get("status") in ("completed", "failed", "cancelled"):
                    return
                while True:
                    try:
                        evt = q.get(timeout=15)
                    except Exception:  # noqa: BLE001
                        self.wfile.write(b": keepalive\n\n")
                        self.wfile.flush()
                        cur = engine.get_run(run_id)
                        if not cur or cur.get("status") in ("completed", "failed", "cancelled"):
                            break
                        continue
                    chunk = ("data: " + json.dumps(evt, ensure_ascii=False) + "\n\n").encode("utf-8")
                    self.wfile.write(chunk)
                    self.wfile.flush()
                    if evt.get("type") == "run_done":
                        break
            except Exception:  # noqa: BLE001
                pass
            finally:
                engine.unsubscribe(run_id, q)
            return
        m_run_get = re.match(r"^/api/workflows/runs/([^/]+)$", path)
        if m_run_get:
            run = get_workflow_engine().get_run(m_run_get.group(1))
            if not run:
                self.send_json({"error": "运行记录不存在"}, status=404)
                return
            self.send_json({"ok": True, "run": run})
            return
        if path == "/api/outputs":
            data = load_asset_index(OUTPUTS_DIR)
            outputs_only = []
            for a in data.get("assets", []):
                if a.get("role") == "output" and Path(str(a.get("path") or "")).exists():
                    row = dict(a)
                    row["web_url"] = path_to_web_url(a.get("path", ""))
                    outputs_only.append(row)
            self.send_json({"ok": True, "outputs": outputs_only, "total": len(outputs_only)})
            return
        if path == "/api/activity":
            st = load_state()
            cands = st.get("candidates", [])
            jobs = st.get("jobs", [])
            runs = get_workflow_engine().list_runs()
            parsing_cands = [c for c in cands if c.get("status") in ("queued", "downloading")]
            active_jobs = [
                {
                    "id": j.get("id", ""),
                    "title": str(j.get("candidate_title") or "")[:36],
                    "status": j.get("status", ""),
                    "last_log": (j.get("logs") or [""])[-1],
                }
                for j in jobs
                if j.get("status") in ("queued", "running", "qa_running")
            ]
            active_runs = [
                {
                    "id": r.get("id", ""),
                    "name": r.get("workflow_name", ""),
                    "status": r.get("status", ""),
                    "last_log": ((r.get("logs") or [{}])[-1]).get("text", ""),
                }
                for r in runs
                if r.get("status") == "running"
            ]
            cache = _load_muse_media_cache()
            with MUSE_MEDIA_CACHE_LOCK:
                refreshing = bool(MUSE_MEDIA_REFRESHING)
                last_err = MUSE_MEDIA_LAST_ERROR
            self.send_json(
                {
                    "candidates_parsing": len(parsing_cands),
                    "candidates_ready": sum(1 for c in cands if c.get("status") == "ready"),
                    "candidates_total": len(cands),
                    "parsing_titles": [str(c.get("title") or c.get("url") or "")[:32] for c in parsing_cands[:3]],
                    "jobs_running": sum(1 for j in active_jobs if j["status"] in ("queued", "running")),
                    "jobs_qa_running": sum(1 for j in active_jobs if j["status"] == "qa_running"),
                    "active_jobs": active_jobs[:5],
                    "runs_running": len(active_runs),
                    "active_runs": active_runs[:5],
                    "muse_media_refreshing": refreshing,
                    "muse_media_count": len((cache or {}).get("media") or []),
                    "muse_media_cached_at": (cache or {}).get("cached_at") or "",
                    "muse_media_error": last_err,
                }
            )
            return
        if path == "/api/settings":
            s = load_settings()
            mk = (s["muse2api_key"][:8] + "..." + s["muse2api_key"][-4:]) if len(s["muse2api_key"]) > 14 else ""
            self.send_json(
                {
                    "muse2api_base_url": s["muse2api_base_url"],
                    "managed": bool(os.getenv("MUSEFLOW_MANAGED")),
                    "has_api_key": bool(s["muse2api_key"]),
                    "masked_key": mk,
                    "gemini_cli_bin": s["gemini_cli_bin"],
                    "gemini_model": s["gemini_model"],
                    "auto_extract_viral_assets": bool(s.get("auto_extract_viral_assets", True)),
                    "auto_verify_viral_assets": bool(s.get("auto_verify_viral_assets", False)),
                    "verify_video_model": str(s.get("verify_video_model") or "muse-video-2.0"),
                    "default_sync_prompt": s["default_sync_prompt"],
                }
            )
            return
        if path == "/api/presets":
            self.send_json(_hydrate_style_presets(PRESETS.get_style_presets()))
            return
        if path == "/api/presets/verifications":
            self.send_json({"ok": True, "verifications": get_preset_verifier().list_verifications()})
            return
        m_ver = re.match(r"^/api/presets/verifications/([^/]+)$", path)
        if m_ver:
            ver = get_preset_verifier().get_verification(m_ver.group(1))
            if not ver:
                self.send_json({"error": "验证任务不存在"}, status=404)
                return
            self.send_json({"ok": True, "verification": ver})
            return
        if path == "/api/prompt/templates":
            self.send_json({"ok": True, "templates": get_default_prompt_templates()})
            return
        if path == "/api/gemini/status":
            s = load_settings()
            self.send_json(check_gemini_cli(s["gemini_cli_bin"]))
            return
        if path == "/api/gemini/models":
            qs = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)
            s = load_settings()
            q_bin = str((qs.get("cli_bin") or [""])[0]).strip() or s["gemini_cli_bin"]
            q_prov = str((qs.get("cli_provider") or [""])[0]).strip()
            self.send_json({"models": list_agy_models(q_bin, cli_provider=q_prov)})
            return
        if path == "/api/muse/status":
            try:
                self.send_json(make_muse_client().check_status())
            except Exception as exc:  # noqa: BLE001
                self.send_json({"ok": False, "error": str(exc)})
            return
        if path == "/api/muse/videos":
            qs = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)
            refresh = str((qs.get("refresh") or ["0"])[0]) in ("1", "true", "yes")
            wait_flag = str((qs.get("wait") or ["1"])[0]) not in ("0", "false", "no")
            try:
                if not refresh:
                    cache = _load_muse_media_cache()
                    if cache is not None:
                        age = time.time() - float(cache.get("cached_ts") or 0)
                        stale = age >= MUSE_MEDIA_CACHE_SOFT_TTL
                        if stale:
                            _kick_muse_media_bg_refresh(force_remote_refresh=False)
                        with MUSE_MEDIA_CACHE_LOCK:
                            is_refreshing = bool(MUSE_MEDIA_REFRESHING)
                        resp = dict(cache)
                        resp["from_cache"] = True
                        resp["from_local_cache"] = True
                        resp["stale"] = stale
                        resp["refreshing"] = is_refreshing
                        self.send_json(resp)
                        return
                    if not wait_flag:
                        _kick_muse_media_bg_refresh(force_remote_refresh=False)
                        self.send_json(
                            {
                                "ok": True,
                                "cloud_mode": True,
                                "from_cache": False,
                                "from_local_cache": False,
                                "warming": True,
                                "refreshing": True,
                                "categories": [],
                                "media": [],
                                "count": 0,
                            }
                        )
                        return

                _set_muse_media_refreshing(True)
                try:
                    data = _fetch_muse_media_live(refresh=refresh)
                finally:
                    _set_muse_media_refreshing(False)
                resp = dict(data)
                resp["from_local_cache"] = False
                resp["stale"] = False
                resp["refreshing"] = False
                self.send_json(resp)
            except Exception as exc:  # noqa: BLE001
                self.send_json({"ok": False, "error": str(exc), "media": [], "categories": []})
            return
        if path == "/api/muse/docs":
            qs = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)
            refresh = str((qs.get("refresh") or ["0"])[0]) in ("1", "true", "yes")
            try:
                res = make_muse_client().list_cloud_docs(refresh=refresh, timeout=180)
                self.send_json({"ok": True, "docs": res.get("docs") or [], "total": res.get("total") or 0, "from_cache": bool(res.get("from_cache"))})
            except Exception as exc:  # noqa: BLE001
                self.send_json({"ok": False, "error": str(exc), "docs": []})
            return
        if path.startswith("/api/muse/proxy/media/") or path.startswith("/api/muse/proxy/thumb/"):
            is_thumb = path.startswith("/api/muse/proxy/thumb/")
            prefix = "/api/muse/proxy/thumb/" if is_thumb else "/api/muse/proxy/media/"
            fname = urllib.parse.unquote(path[len(prefix) :]).strip()
            if not fname or "/" in fname or "\\" in fname or ".." in fname:
                self.send_error(HTTPStatus.BAD_REQUEST)
                return
            qname = urllib.parse.quote(fname, safe="")
            upstream_path = f"/v1/media/{qname}/thumbnail" if is_thumb else f"/v1/media/{qname}"
            try:
                rng = None if is_thumb else self.headers.get("Range")
                with make_muse_client().open_media_stream(upstream_path, range_header=rng, timeout=60) as up:
                    self.send_response(up.status)
                    for hdr in ("Content-Type", "Content-Length", "Content-Range", "Accept-Ranges"):
                        val = up.headers.get(hdr)
                        if val:
                            self.send_header(hdr, val)
                    self.send_header("Cache-Control", "public, max-age=300" if is_thumb else "no-store")
                    self.end_headers()
                    while True:
                        buf = up.read(1 << 16)
                        if not buf:
                            break
                        self.wfile.write(buf)
            except Exception as exc:  # noqa: BLE001
                self.send_error(HTTPStatus.BAD_GATEWAY, str(exc))
            return
        if path == "/api/candidates":
            st = load_state()
            items = []
            for c in st.get("candidates", []):
                row = dict(c)
                row["video_url"] = path_to_web_url(c.get("local_video", ""))
                row["sheet_url"] = path_to_web_url(c.get("sheet_path", ""))
                if isinstance(row.get("breakdown"), dict):
                    bd = dict(row["breakdown"])
                    bd["keyframes_url"] = path_to_web_url(bd.get("keyframes_sheet_path", ""))
                    bd["timeline_url"] = path_to_web_url(bd.get("timeline_sheet_path", ""))
                    row["breakdown"] = bd
                if isinstance(row.get("extracted_assets"), dict):
                    row["extracted_assets"] = _hydrate_extracted_assets(row["extracted_assets"])
                items.append(row)
            self.send_json({"candidates": items, "last_muse_sync": st.get("last_muse_sync")})
            return
        if path == "/api/characters":
            self.send_json({"characters": list_all_characters()})
            return
        if path == "/api/gacha/batches":
            self.send_json({"ok": True, "batches": get_gacha_engine().list_batches()})
            return
        m_gacha = re.match(r"^/api/gacha/batches/([^/]+)$", path)
        if m_gacha:
            batch = get_gacha_engine().get_batch(m_gacha.group(1))
            if not batch:
                self.send_json({"error": "抽卡批次不存在"}, status=404)
                return
            self.send_json({"ok": True, "batch": batch})
            return
        if path == "/api/pose-gallery/stats":
            self.send_json({"ok": True, "stats": POSE_GALLERY.stats()})
            return
        if path == "/api/pose-gallery/search":
            qs = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)
            kind = str((qs.get("kind") or ["costume"])[0])
            q = str((qs.get("q") or [""])[0])
            category = str((qs.get("category") or [""])[0])
            page = int((qs.get("page") or ["1"])[0] or 1)
            page_size = int((qs.get("page_size") or ["24"])[0] or 24)
            self.send_json({"ok": True, **POSE_GALLERY.search(kind=kind, q=q, category=category, page=page, page_size=page_size)})
            return
        if path == "/api/pose-gallery/asset":
            qs = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)
            rel = str((qs.get("rel") or [""])[0])
            try:
                fp = POSE_GALLERY.ensure_local_asset(rel)
                self.serve_file(fp)
            except Exception as exc:  # noqa: BLE001
                self.send_error(HTTPStatus.BAD_GATEWAY, str(exc))
            return
        if path == "/api/director/history":
            self.send_json({"ok": True, "messages": get_chat_director().list_history()})
            return
        if path == "/api/plugins":
            self.send_json({"ok": True, "plugins": PLUGINS.list_plugins(), "plugins_dir": str(PLUGINS.plugins_dir)})
            return
        if path == "/api/expression-motions":
            self.send_json({"ok": True, **get_expression_motions().list_library()})
            return
        if path == "/api/jobs":
            st = load_state()
            rows = []
            for j in st.get("jobs", []):
                row = dict(j)
                row["ref_video_url"] = path_to_web_url(j.get("video_path", ""))
                row["raw_video_url"] = path_to_web_url(j.get("raw_video", ""))
                row["qa_sheet_url"] = path_to_web_url(j.get("qa_sheet", ""))
                row["final_video_url"] = path_to_web_url(j.get("final_video", ""))
                rows.append(row)
            self.send_json({"jobs": rows})
            return
        if path == "/api/assets":
            data = load_asset_index(OUTPUTS_DIR)
            for a in data.get("assets", []):
                a["web_url"] = path_to_web_url(a.get("path", ""))
            self.send_json(data)
            return
        if path == "/api/pitfalls":
            self.send_json(PITFALLS.load())
            return
        self.send_error(HTTPStatus.NOT_FOUND)

    def do_POST(self) -> None:
        if not self._require_local_client():
            return
        path = urllib.parse.urlparse(self.path).path
        try:
            body = self.read_json()
        except Exception as exc:  # noqa: BLE001
            self.send_json({"error": f"JSON 解析失败: {exc}"}, status=400)
            return

        if path == "/api/daily/pause" and DAILY:
            if (self.headers.get("X-MuseFlow") != "daily" or type(body.get("paused")) is not bool):
                self.send_json({"error": "无效的队列控制请求"}, status=400)
                return
            DAILY.pause(body["paused"])
            self.send_json({"ok": True})
            return
        if path == "/api/workflows":
            wf = PRESETS.create_workflow(body)
            self.send_json({"ok": True, "workflow": wf})
            return

        m_wf_dup = re.match(r"^/api/workflows/([^/]+)/duplicate$", path)
        if m_wf_dup:
            wf = PRESETS.duplicate_workflow(m_wf_dup.group(1), new_name=str(body.get("name") or ""))
            if not wf:
                self.send_json({"error": "工作流预设不存在"}, status=404)
                return
            self.send_json({"ok": True, "workflow": wf})
            return

        m_wf_gacha = re.match(r"^/api/workflows/([^/]+)/gacha$", path)
        if m_wf_gacha:
            wf_id = m_wf_gacha.group(1)
            try:
                batch = get_gacha_engine().start_batch_from_workflow(
                    wf_id,
                    nodes=body.get("nodes") if isinstance(body.get("nodes"), list) else None,
                    edges=body.get("edges") if isinstance(body.get("edges"), list) else None,
                    workflow_name=str(body.get("workflow_name") or ""),
                    count=max(1, min(4, int(body.get("count") or 2))),
                    costume_refs=body.get("costume_refs") if isinstance(body.get("costume_refs"), list) else None,
                    pose_refs=body.get("pose_refs") if isinstance(body.get("pose_refs"), list) else None,
                    motion_ids=[str(x).strip() for x in (body.get("motion_ids") or []) if str(x).strip()] or None,
                    cli_provider=str(body.get("cli_provider") or "").strip(),
                    dry_run=bool(body["dry_run"]) if "dry_run" in body and body["dry_run"] is not None else None,
                    prompt_engine=str(body.get("prompt_engine") or "").strip().lower(),
                    idea_override=str(body.get("idea") or "").strip(),
                    video_model=str(body.get("video_model") or "").strip(),
                    video_resolution=str(body.get("video_resolution") or "").strip(),
                )
                self.send_json({"ok": True, "batch": batch})
            except Exception as exc:  # noqa: BLE001
                self.send_json({"ok": False, "error": str(exc)}, status=400)
            return

        if path == "/api/workflows/run":
            try:
                wf_id = str(body.get("workflow_id") or "").strip()
                wf_name = str(body.get("workflow_name") or "").strip()
                nodes = body.get("nodes")
                edges = body.get("edges")
                if wf_id and not nodes:
                    saved_wf = PRESETS.get_workflow(wf_id)
                    if not saved_wf:
                        self.send_json({"error": "工作流预设不存在"}, status=404)
                        return
                    nodes = saved_wf.get("nodes") or []
                    edges = saved_wf.get("edges") or []
                    wf_name = wf_name or saved_wf.get("name") or ""
                run = get_workflow_engine().start_run(
                    workflow_id=wf_id,
                    workflow_name=wf_name,
                    nodes=nodes or [],
                    edges=edges or [],
                    target_node_id=str(body.get("target_node_id") or "").strip(),
                    from_node_id=str(body.get("from_node_id") or "").strip(),
                    base_run_id=str(body.get("base_run_id") or "").strip(),
                )
                self.send_json({"ok": True, "run": run})
            except Exception as exc:  # noqa: BLE001
                self.send_json({"ok": False, "error": str(exc)}, status=400)
            return

        m_run_cancel = re.match(r"^/api/workflows/runs/([^/]+)/cancel$", path)
        if m_run_cancel:
            ok = get_workflow_engine().cancel_run(m_run_cancel.group(1))
            self.send_json({"ok": ok})
            return

        if path == "/api/gacha/batches":
            try:
                batch = get_gacha_engine().start_batch(body)
                self.send_json({"ok": True, "batch": batch})
            except Exception as exc:  # noqa: BLE001
                self.send_json({"ok": False, "error": str(exc)}, status=400)
            return

        m_gacha_cancel = re.match(r"^/api/gacha/batches/([^/]+)/cancel$", path)
        if m_gacha_cancel:
            ok = get_gacha_engine().cancel_batch(m_gacha_cancel.group(1))
            self.send_json({"ok": ok})
            return

        m_gacha_select = re.match(r"^/api/gacha/batches/([^/]+)/cards/([^/]+)/select$", path)
        if m_gacha_select:
            try:
                res = get_gacha_engine().select_card(m_gacha_select.group(1), m_gacha_select.group(2), body.get("camera"))
                self.send_json(res)
            except PermissionError as exc:
                self.send_json({"ok": False, "error": str(exc)}, status=403)
            except Exception as exc:  # noqa: BLE001
                self.send_json({"ok": False, "error": str(exc)}, status=400)
            return

        m_gacha_redraw = re.match(r"^/api/gacha/batches/([^/]+)/cards/([^/]+)/redraw$", path)
        if m_gacha_redraw:
            try:
                batch = get_gacha_engine().redraw_card(m_gacha_redraw.group(1), m_gacha_redraw.group(2))
                self.send_json({"ok": True, "batch": batch})
            except Exception as exc:  # noqa: BLE001
                self.send_json({"ok": False, "error": str(exc)}, status=400)
            return

        if path == "/api/director/chat":
            try:
                res = get_chat_director().chat(body)
                self.send_json(res)
            except Exception as exc:  # noqa: BLE001
                self.send_json({"ok": False, "error": str(exc)}, status=400)
            return

        m_cand_extract = re.match(r"^/api/candidates/([^/]+)/extract-assets$", path)
        if m_cand_extract:
            cid = m_cand_extract.group(1)
            try:
                res = _extract_candidate_assets_sync(
                    cid,
                    force=bool(body.get("force", False)),
                    include=body.get("include") if isinstance(body.get("include"), list) else None,
                    auto_verify=bool(body.get("auto_verify", False)),
                    verify_model=str(body.get("verify_model") or "").strip(),
                    character_id=str(body.get("character_id") or "default_base_face").strip(),
                    dry_run=bool(body.get("dry_run", False)),
                )
                self.send_json({"ok": True, **res})
            except FileNotFoundError as exc:
                self.send_json({"ok": False, "error": str(exc)}, status=404)
            except Exception as exc:  # noqa: BLE001
                self.send_json({"ok": False, "error": str(exc)}, status=500)
            return

        if path == "/api/presets/verify":
            try:
                ver = get_preset_verifier().start_verification(
                    items=body.get("items") if isinstance(body.get("items"), list) else None,
                    candidate_id=str(body.get("candidate_id") or "").strip(),
                    character_id=str(body.get("character_id") or "default_base_face").strip(),
                    video_model=str(body.get("video_model") or "").strip(),
                    video_resolution=str(body.get("video_resolution") or "720p").strip(),
                    duration=int(body.get("duration") or 5),
                    aspect_ratio=str(body.get("aspect_ratio") or "9:16").strip(),
                    use_motion_video=bool(body.get("use_motion_video", False)),
                    dry_run=bool(body.get("dry_run", False)),
                )
                self.send_json({"ok": True, "verification": ver, "presets": _hydrate_style_presets(PRESETS.get_style_presets())})
            except Exception as exc:  # noqa: BLE001
                self.send_json({"ok": False, "error": str(exc)}, status=400)
            return

        remix = re.fullmatch(r"/api/candidates/([^/]+)/prepare-remix", path)
        if remix:
            try:
                _prepare_remix(remix.group(1))
                self.send_json({"ok": True})
            except Exception as exc:
                self.send_json({"error": str(exc)}, status=422)
            return

        m_cand_analyze = re.match(r"^/api/candidates/([^/]+)/analyze$", path)
        if m_cand_analyze:
            cid = m_cand_analyze.group(1)
            try:
                bd, cached = _analyze_candidate(cid, bool(body.get("force")))
                bd_out = dict(bd)
                bd_out["keyframes_url"] = path_to_web_url(bd.get("keyframes_sheet_path", ""))
                bd_out["timeline_url"] = path_to_web_url(bd.get("timeline_sheet_path", ""))
                self.send_json({"ok": True, "cached": cached, "breakdown": bd_out})
            except FileNotFoundError as exc:
                self.send_json({"error": str(exc)}, status=404)
            except PluginDisabledError as exc:
                self.send_json({"ok": False, "error": str(exc)}, status=403)
            except Exception as exc:  # noqa: BLE001
                self.send_json({"ok": False, "error": str(exc)}, status=500)
            return

        if path == "/api/plugins/reload":
            plugins = PLUGINS.reload()
            self.send_json({"ok": True, "plugins": plugins, "plugins_dir": str(PLUGINS.plugins_dir)})
            return

        m_out_c2pa = re.match(r"^/api/outputs/([^/]+)/strip-c2pa$", path)
        if m_out_c2pa:
            asset_id = m_out_c2pa.group(1)
            catalog = load_asset_index(OUTPUTS_DIR)
            asset = next((a for a in (catalog.get("assets") or []) if a.get("id") == asset_id), None)
            if not asset or not asset.get("path") or not Path(asset["path"]).exists():
                self.send_json({"ok": False, "error": "成品视频不存在"}, status=404)
                return
            try:
                fp = Path(asset["path"])
                if PLUGINS.is_enabled("c2pa_metadata_stripper"):
                    rep = PLUGINS.invoke(
                        "c2pa_metadata_stripper",
                        {"in_path": str(fp), "out_path": str(fp), "preserve_clean_apple_tags": True},
                    )
                else:
                    rep = strip_c2pa_from_mp4(fp, fp, preserve_clean_apple_tags=True)
                notes = str(asset.get("notes") or "")
                if "C2PA已清除" not in notes:
                    notes = (notes + " | C2PA已清除(0残留)").strip(" |")
                rec = register_asset(
                    OUTPUTS_DIR,
                    fp,
                    role=str(asset.get("role") or "output"),
                    outfit=str(asset.get("outfit") or ""),
                    source_ref=str(asset.get("source_ref") or ""),
                    notes=notes,
                )
                self.send_json({"ok": True, "asset": rec, "c2pa_report": rep})
            except Exception as exc:  # noqa: BLE001
                self.send_json({"ok": False, "error": str(exc)}, status=500)
            return

        if path == "/api/expression-motions/synthesize":
            try:
                m_ids = [str(x).strip() for x in (body.get("motion_ids") or []) if str(x).strip()]
                dur = max(4.0, min(30.0, float(body.get("duration") or 10.0)))
                viv = str(body.get("vivacity_level") or "natural")
                items = get_expression_motions().get_items_by_ids(m_ids)
                if PLUGINS.is_enabled("expression_motion_synthesizer"):
                    syn = PLUGINS.invoke(
                        "expression_motion_synthesizer",
                        {"items": items, "duration": dur, "vivacity_level": viv},
                    )
                else:
                    syn = {"timeline_zh": "表情动作合成插件当前已禁用，请在『视频插件』中开启", "prompt_block_en": "", "segments": []}
                self.send_json({"ok": True, "items": items, **syn})
            except Exception as exc:  # noqa: BLE001
                self.send_json({"ok": False, "error": str(exc)}, status=400)
            return

        if path == "/api/expression-motions/upload":
            try:
                item = get_expression_motions().upload_motion_video(
                    name=str(body.get("name") or "").strip(),
                    data_url=str(body.get("data_url") or ""),
                    filename=str(body.get("filename") or "motion.mp4"),
                    category=str(body.get("category") or "真人驱动视频"),
                    beat_arc_zh=str(body.get("beat_arc_zh") or ""),
                    tags=body.get("tags") if isinstance(body.get("tags"), list) else None,
                )
                self.send_json({"ok": True, "item": item, **get_expression_motions().list_library()})
            except Exception as exc:  # noqa: BLE001
                self.send_json({"ok": False, "error": str(exc)}, status=400)
            return

        if path == "/api/expression-motions/clip-candidate":
            try:
                cid = str(body.get("candidate_id") or "").strip()
                st = load_state()
                cand = next((c for c in st.get("candidates", []) if c.get("id") == cid), None)
                if not cand or not cand.get("local_video") or not Path(cand["local_video"]).exists():
                    self.send_json({"ok": False, "error": "未找到对应的已下载爆款视频"}, status=404)
                    return
                item = get_expression_motions().clip_from_video(
                    source_video_path=Path(cand["local_video"]),
                    name=str(body.get("name") or "").strip(),
                    start_sec=float(body.get("start_sec") or 0.0),
                    duration_sec=float(body.get("duration_sec") or 6.0),
                    beat_arc_zh=str(body.get("beat_arc_zh") or ""),
                    source_title=str(cand.get("title") or cand.get("id") or ""),
                )
                self.send_json({"ok": True, "item": item, **get_expression_motions().list_library()})
            except Exception as exc:  # noqa: BLE001
                self.send_json({"ok": False, "error": str(exc)}, status=400)
            return

        if path == "/api/presets/custom":
            try:
                kind = str(body.get("kind") or "").strip()
                rec = PRESETS.add_style_preset(kind, body)
                self.send_json({"ok": True, "preset": rec, "presets": _hydrate_style_presets(PRESETS.get_style_presets())})
            except Exception as exc:  # noqa: BLE001
                self.send_json({"ok": False, "error": str(exc)}, status=400)
            return

        if path == "/api/pitfalls":
            symptom = str(body.get("symptom") or "").strip()
            if not symptom:
                self.send_json({"error": "请填写缺陷症状描述"}, status=400)
                return
            entry = PITFALLS.record(
                category=str(body.get("category") or "qa_artifact"),
                symptom=symptom,
                root_cause=str(body.get("root_cause") or "用户/模型复盘沉淀"),
                fix_applied=str(body.get("fix_applied") or body.get("fix") or "优化提示词或参数"),
                prevention_rule=str(body.get("prevention_rule") or body.get("prevention") or symptom),
                prompt_guardrail=str(body.get("prompt_guardrail") or body.get("guardrail") or ""),
            )
            self.send_json({"ok": True, "entry": entry})
            return

        if path == "/api/settings":
            s = save_settings(body)
            self.send_json(
                {
                    "ok": True,
                    "muse2api_base_url": s["muse2api_base_url"],
                    "gemini_cli_bin": s["gemini_cli_bin"],
                    "auto_extract_viral_assets": bool(s.get("auto_extract_viral_assets", True)),
                    "auto_verify_viral_assets": bool(s.get("auto_verify_viral_assets", False)),
                    "verify_video_model": str(s.get("verify_video_model") or "muse-video-2.0"),
                }
            )
            return

        if path == "/api/gemini/test":
            cli_bin = str(body.get("gemini_cli_bin") or load_settings()["gemini_cli_bin"])
            self.send_json(check_gemini_cli(cli_bin))
            return

        if path == "/api/candidates":
            source = str(body.get("source") or "upstream_muse")
            items: list[dict] = []
            if isinstance(body.get("urls"), list):
                for u in body["urls"]:
                    for lk in extract_douyin_links(str(u)):
                        items.append({"url": lk})
            elif isinstance(body.get("items"), list):
                for row in body["items"]:
                    if isinstance(row, dict):
                        for lk in extract_douyin_links(str(row.get("url") or row.get("text") or "")):
                            items.append({**row, "url": lk})
                    else:
                        for lk in extract_douyin_links(str(row)):
                            items.append({"url": lk})
            else:
                raw_text = str(body.get("text") or body.get("url") or "")
                for lk in extract_douyin_links(raw_text):
                    items.append({"url": lk, "title": body.get("title") or "", "likes": body.get("likes")})
            if not items:
                self.send_json({"error": "未识别到有效抖音链接"}, status=400)
                return
            created = enqueue_candidates(items, source=source)
            self.send_json({"ok": True, "added_count": len(created), "added": created})
            return

        if path == "/api/candidates/upload-local":
            # 允许在任意电脑直接上传本地参考跳舞 MP4（无需抖音链接也能直接复刻）
            name = re.sub(r"[^a-zA-Z0-9_\u4e00-\u9fff.-]+", "_", str(body.get("filename") or "local_ref.mp4"))
            data_url = str(body.get("data_url") or "")
            if "," not in data_url:
                self.send_json({"error": "请上传有效的 MP4 视频文件"}, status=400)
                return
            cid = f"cand_{uuid.uuid4().hex[:10]}"
            vid_path = INPUTS_DIR / f"{cid}_{name}"
            vid_path.write_bytes(base64.b64decode(data_url.split(",", 1)[1]))
            sheet_path = INPUTS_DIR / f"{vid_path.stem}_ref_sheet.jpg"
            info = make_contact_sheet(vid_path, sheet_path, fps=2.0)
            summary = info["summary"]
            register_asset(OUTPUTS_DIR, vid_path, role="reference", notes=f"本地上传参考视频: {name}")
            cand = {
                "id": cid,
                "source": "local_upload",
                "asset_extract_status": "extracting" if load_settings().get("auto_extract_viral_assets", True) else "",
                "url": str(vid_path),
                "aweme_id": cid,
                "author": "本地上传",
                "title": name,
                "hashtags": [],
                "likes": None,
                "duration": summary["duration"],
                "resolution": summary["resolution"],
                "aspect_ratio": summary["aspect_ratio"],
                "status": "ready",
                "selection": "pending",
                "local_video": str(vid_path),
                "sheet_path": str(sheet_path),
                "error": "",
                "created_at": now_iso(),
            }
            with STATE_LOCK:
                st = load_state()
                st["candidates"].insert(0, cand)
                save_state(st)
            threading.Thread(target=_auto_extract_candidate_bg, args=(cid,), daemon=True).start()
            self.send_json({"ok": True, "candidate": cand})
            return

        if path == "/api/candidates/import-md":
            md_text = str(body.get("markdown") or body.get("text") or "")
            filename = str(body.get("filename") or "muse_viral.md").strip()
            parsed_items = parse_markdown_candidates(md_text)
            if not parsed_items:
                self.send_json({"error": "该 Markdown 文档中未识别到有效的抖音视频链接"}, status=400)
                return
            md_dir = DATA_DIR / "muse_docs"
            md_dir.mkdir(parents=True, exist_ok=True)
            safe_fn = re.sub(r"[^a-zA-Z0-9_\u4e00-\u9fff.-]+", "_", filename)
            (md_dir / f"{datetime.datetime.now().strftime('%Y%m%d_%H%M%S')}_{safe_fn}").write_text(
                md_text, encoding="utf-8"
            )
            created = enqueue_candidates(parsed_items, source=f"muse_md:{filename}")
            self.send_json(
                {
                    "ok": True,
                    "links_found": len(parsed_items),
                    "added_count": len(created),
                    "added": created,
                }
            )
            return

        if path == "/api/candidates/sync-muse":
            s = load_settings()
            doc_name = str(body.get("doc_name") or "").strip()
            prompt = str(body.get("prompt") or s["default_sync_prompt"]).strip()
            if doc_name and doc_name not in prompt:
                prompt = f"重点读取文档《{doc_name}》。\n{prompt}"
            try:
                reply = make_muse_client().chat_completion(prompt)
                parsed_items = parse_markdown_candidates(reply)
                if reply.strip():
                    md_dir = DATA_DIR / "muse_docs"
                    md_dir.mkdir(parents=True, exist_ok=True)
                    (md_dir / f"muse_sync_{datetime.datetime.now().strftime('%Y%m%d_%H%M%S')}.md").write_text(
                        reply, encoding="utf-8"
                    )
                created = enqueue_candidates(parsed_items[:5] if body.get("discovery") else parsed_items, source="muse_md_sync")
                with STATE_LOCK:
                    st = load_state()
                    st["last_muse_sync"] = {
                        "time": now_iso(),
                        "links_found": len(parsed_items),
                        "added_count": len(created),
                    }
                    save_state(st)
                self.send_json(
                    {
                        "ok": True,
                        "links_found": len(parsed_items),
                        "added_count": len(created),
                        "reply_text": reply,
                    }
                )
            except Exception as exc:  # noqa: BLE001
                self.send_json({"ok": False, "error": str(exc)}, status=500)
            return

        if path == "/api/muse/videos/sync":
            fname = str(body.get("name") or "").strip()
            folder = str(body.get("folder") or "workspace/imagine_media").strip()
            if not fname or "/" in fname or "\\" in fname or ".." in fname:
                self.send_json({"error": "非法文件名"}, status=400)
                return
            try:
                res = make_muse_client().sync_cloud_video(fname, folder=folder, timeout=180)
                local_name = str(res.get("local_name") or "")
                qlocal = urllib.parse.quote(local_name, safe="")
                synced_bytes = int(res.get("bytes") or 0)
                proxy_url = f"/api/muse/proxy/media/{qlocal}"
                thumb_url = f"/api/muse/proxy/thumb/{qlocal}"
                _patch_muse_media_cache_item(
                    fname,
                    {
                        "cached": True,
                        "local_name": local_name,
                        "bytes": synced_bytes,
                        "proxy_url": proxy_url,
                        "thumb_url": thumb_url,
                    },
                )
                self.send_json(
                    {
                        "ok": True,
                        "cloud_name": fname,
                        "local_name": local_name,
                        "bytes": synced_bytes,
                        "cached": True,
                        "via": str(res.get("via") or ""),
                        "proxy_url": proxy_url,
                        "thumb_url": thumb_url,
                    }
                )
            except Exception as exc:  # noqa: BLE001
                self.send_json({"ok": False, "error": str(exc)}, status=502)
            return

        if path == "/api/muse/docs/import":
            fname = str(body.get("name") or "").strip()
            folder = str(body.get("folder") or "library_documents").strip()
            if not fname or "/" in fname or "\\" in fname or ".." in fname:
                self.send_json({"error": "非法文档名"}, status=400)
                return
            try:
                doc_res = make_muse_client().read_cloud_doc(fname, folder=folder, timeout=120)
                md_text = str(doc_res.get("content") or "")
                md_dir = DATA_DIR / "muse_docs"
                md_dir.mkdir(parents=True, exist_ok=True)
                safe_fn = re.sub(r"[^a-zA-Z0-9_\u4e00-\u9fff.-]+", "_", fname)
                (md_dir / f"{datetime.datetime.now().strftime('%Y%m%d_%H%M%S')}_{safe_fn}").write_text(
                    md_text, encoding="utf-8"
                )
                parsed_items = parse_markdown_candidates(md_text)
                created = enqueue_candidates(parsed_items, source=f"muse_cloud_md:{fname}") if parsed_items else []
                self.send_json(
                    {
                        "ok": True,
                        "name": fname,
                        "via": doc_res.get("via") or "",
                        "links_found": len(parsed_items),
                        "added_count": len(created),
                        "preview": md_text[:1500],
                    }
                )
            except Exception as exc:  # noqa: BLE001
                self.send_json({"ok": False, "error": str(exc)}, status=502)
            return

        if path == "/api/muse/videos/pull":
            fname = str(body.get("name") or "").strip()
            folder = str(body.get("folder") or "workspace/imagine_media").strip()
            local_name = str(body.get("local_name") or "").strip()
            category = str(body.get("category") or "Muse 成品").strip()
            prompt_text = str(body.get("prompt") or "").strip()
            if not fname or "/" in fname or "\\" in fname or ".." in fname:
                self.send_json({"error": "非法文件名"}, status=400)
                return
            job_id = f"job_muse_{uuid.uuid4().hex[:8]}"
            chars = list_all_characters()
            default_char = chars[0] if chars else {"id": "default_base_face", "name": "默认脸模", "path": str(RESOURCES_DIR / "default_face_model_opt.jpg")}
            job = {
                "id": job_id,
                "candidate_id": "",
                "candidate_title": f"[{category}] {fname}",
                "ref_sheet": "",
                "video_path": "",
                "character_id": default_char["id"],
                "character_name": default_char["name"],
                "character_path": default_char["path"],
                "outfit_label": category,
                "duration": 15,
                "aspect_ratio": "9:16",
                "prompt": prompt_text or f"从 Muse 云端成品库（{category}）拉取并执行 agy 验收与元数据封装: {fname}",
                "status": "qa_running",
                "logs": [f"[{now_iso()}] 已创建一体化任务：云端同步/拉取 {fname} → agy 逐帧验收 → 通过自动写入 iPhone 18 Pro 元数据入库"],
                "raw_video": "",
                "qa_sheet": "",
                "gemini_qa": None,
                "final_video": "",
                "error": "",
                "created_at": now_iso(),
                "updated_at": now_iso(),
            }
            with STATE_LOCK:
                s2 = load_state()
                s2.setdefault("jobs", []).insert(0, job)
                save_state(s2)
            threading.Thread(
                target=_pull_muse_and_qa_worker,
                args=(job_id, fname, folder, local_name),
                daemon=True,
            ).start()
            self.send_json({"ok": True, "job_id": job_id, "job": job})
            return

        if path == "/api/characters/import-pack":
            zip_path_str = str(body.get("zip_path") or "").strip()
            if not zip_path_str:
                self.send_json({"error": "请提供人物包 ZIP 路径"}, status=400)
                return
            try:
                res = import_persona_pack_zip(
                    zip_path=Path(zip_path_str),
                    characters_dir=CHARACTERS_DIR,
                    load_state_fn=load_state,
                    save_state_fn=save_state,
                    load_packs_fn=load_character_packs,
                    save_packs_fn=save_character_packs,
                    path_to_web_url_fn=path_to_web_url,
                    expression_motions=get_expression_motions(),
                    character_id=str(body.get("character_id") or "").strip(),
                    name=str(body.get("name") or "").strip(),
                    identity_desc=str(body.get("identity_desc") or "").strip(),
                    identity_summary_zh=str(body.get("identity_summary_zh") or "").strip(),
                    set_preferred=bool(body.get("set_preferred", True)),
                )
            except Exception as exc:  # noqa: BLE001
                self.send_json({"error": f"导入人物包失败: {exc}"}, status=400)
                return
            cid = res["character"]["id"]
            hydrated = next((c for c in list_all_characters() if c["id"] == cid), res["character"])
            self.send_json({"ok": True, "character": hydrated, "tiles_count": res["tiles_count"], "motion_clip": res["motion_clip"]})
            return

        if path == "/api/characters":
            name = str(body.get("name") or "").strip() or f"人模_{datetime.datetime.now().strftime('%H%M%S')}"
            data_url = str(body.get("data_url") or "")
            layout_type = str(body.get("layout_type") or "single_portrait")
            identity_desc = str(body.get("identity_desc") or "").strip()
            m = re.match(r"data:image/([a-zA-Z0-9+.-]+);base64,(.+)", data_url, re.DOTALL)
            if not m:
                self.send_json({"error": "请上传有效图片"}, status=400)
                return
            cid = f"char_{uuid.uuid4().hex[:8]}"
            raw_f = CHARACTERS_DIR / f"{cid}_raw.bin"
            opt_f = CHARACTERS_DIR / f"{cid}_opt.jpg"
            raw_f.write_bytes(base64.b64decode(m.group(2)))
            expr_tiles: list[dict] = []
            expr_sheet_info: dict | None = None
            try:
                if layout_type == "expression_grid_4x2" or (int(body.get("cols") or 1) > 1 or int(body.get("rows") or 1) > 1):
                    cols = max(1, min(6, int(body.get("cols") or 4)))
                    rows = max(1, min(6, int(body.get("rows") or 2)))
                    sheet_out = CHARACTERS_DIR / f"{cid}_expr_sheet.jpg"
                    subprocess.run(
                        ["ffmpeg", "-y", "-i", str(raw_f), "-vf", "scale='min(1920,iw)':-2:flags=lanczos", "-q:v", "3", str(sheet_out)],
                        check=True,
                        stdout=subprocess.DEVNULL,
                        stderr=subprocess.DEVNULL,
                    )
                    tile_dir = CHARACTERS_DIR / f"{cid}_expr"
                    expr_tiles = PLUGINS.invoke(
                        "expression_grid_slicer",
                        {"src_image_path": str(sheet_out), "out_dir": str(tile_dir), "cols": cols, "rows": rows, "labels": body.get("labels")},
                    )["tiles"]
                    # 主锚点 @Image1 直接选用第 1 格高清干净单人图（彻底避免把 8 宫格直接传给 Muse 引发分屏）
                    primary_idx = max(0, min(len(expr_tiles) - 1, int(body.get("primary_tile_index") or 0)))
                    if expr_tiles:
                        Path(opt_f).write_bytes(Path(expr_tiles[primary_idx]["path"]).read_bytes())
                    else:
                        Path(opt_f).write_bytes(sheet_out.read_bytes())
                    layout_type = "single_portrait"
                    expr_sheet_info = {"path": str(sheet_out), "cols": cols, "rows": rows}
                else:
                    subprocess.run(
                        ["ffmpeg", "-y", "-i", str(raw_f), "-vf", "scale='min(1600,iw)':-2:flags=lanczos", "-q:v", "4", str(opt_f)],
                        check=True,
                        stdout=subprocess.DEVNULL,
                        stderr=subprocess.DEVNULL,
                    )
            finally:
                raw_f.unlink(missing_ok=True)
            rec = {
                "id": cid,
                "name": name,
                "layout_type": layout_type,
                "is_default": False,
                "path": str(opt_f),
                "preview_url": path_to_web_url(str(opt_f)),
                "identity_desc": identity_desc,
                "created_at": now_iso(),
            }
            with STATE_LOCK:
                st = load_state()
                st.setdefault("characters", []).insert(0, rec)
                save_state(st)
                if expr_tiles or expr_sheet_info:
                    packs = load_character_packs()
                    packs[cid] = {
                        "expression_sheet": expr_sheet_info,
                        "expression_tiles": expr_tiles,
                        "updated_at": now_iso(),
                    }
                    save_character_packs(packs)
            hydrated = next((c for c in list_all_characters() if c["id"] == cid), rec)
            self.send_json({"ok": True, "character": hydrated})
            return

        m_char_grid = re.match(r"^/api/characters/([^/]+)/expression-grid$", path)
        if m_char_grid:
            cid = m_char_grid.group(1)
            chars = {c["id"]: c for c in list_all_characters()}
            if cid not in chars:
                self.send_json({"error": "基础人模不存在"}, status=404)
                return
            data_url = str(body.get("data_url") or "")
            m = re.match(r"data:image/([a-zA-Z0-9+.-]+);base64,(.+)", data_url, re.DOTALL)
            if not m:
                self.send_json({"error": "请上传有效表情图"}, status=400)
                return
            cols = max(1, min(6, int(body.get("cols") or 4)))
            rows = max(1, min(6, int(body.get("rows") or 2)))
            replace = bool(body.get("replace", cols * rows > 1))
            raw_f = CHARACTERS_DIR / f"{cid}_grid_raw_{uuid.uuid4().hex[:6]}.bin"
            sheet_out = CHARACTERS_DIR / f"{cid}_expr_sheet.jpg"
            raw_f.write_bytes(base64.b64decode(m.group(2)))
            try:
                tile_dir = CHARACTERS_DIR / f"{cid}_expr"
                if replace and tile_dir.exists():
                    for old in tile_dir.glob("*.jpg"):
                        old.unlink(missing_ok=True)
                target_src = sheet_out if (cols * rows > 1 or replace) else (CHARACTERS_DIR / f"{cid}_expr_single_{uuid.uuid4().hex[:6]}.jpg")
                subprocess.run(
                    ["ffmpeg", "-y", "-i", str(raw_f), "-vf", "scale='min(1920,iw)':-2:flags=lanczos", "-q:v", "3", str(target_src)],
                    check=True,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                )
                new_tiles = PLUGINS.invoke(
                    "expression_grid_slicer",
                    {
                        "src_image_path": str(target_src),
                        "out_dir": str(tile_dir),
                        "cols": cols,
                        "rows": rows,
                        "labels": body.get("labels") if isinstance(body.get("labels"), list) else None,
                    },
                )["tiles"]
                if not replace:
                    # 追加单张表情图时重命名避免覆盖旧文件
                    renamed = []
                    for t in new_tiles:
                        uid = f"expr_custom_{uuid.uuid4().hex[:6]}"
                        dst = tile_dir / f"{uid}.jpg"
                        Path(t["path"]).replace(dst)
                        renamed.append({**t, "id": uid, "path": str(dst)})
                    new_tiles = renamed
            finally:
                raw_f.unlink(missing_ok=True)

            with STATE_LOCK:
                packs = load_character_packs()
                cur = dict(packs.get(cid) or {})
                if replace:
                    cur["expression_tiles"] = new_tiles
                    if cols * rows > 1:
                        cur["expression_sheet"] = {"path": str(sheet_out), "cols": cols, "rows": rows}
                else:
                    existing = [t for t in (cur.get("expression_tiles") or []) if t.get("path") and Path(t["path"]).exists()]
                    cur["expression_tiles"] = existing + new_tiles
                cur["updated_at"] = now_iso()
                packs[cid] = cur
                save_character_packs(packs)

            updated = next((c for c in list_all_characters() if c["id"] == cid), None)
            self.send_json({"ok": True, "character": updated, "tiles_count": len((updated or {}).get("expression_tiles") or [])})
            return

        m_char_analyze = re.match(r"^/api/characters/([^/]+)/analyze-identity$", path)
        if m_char_analyze:
            cid = m_char_analyze.group(1)
            chars = {c["id"]: c for c in list_all_characters()}
            char = chars.get(cid)
            if not char:
                self.send_json({"error": "基础人模不存在"}, status=404)
                return
            s = load_settings()
            sheet = char.get("expression_sheet") or {}
            sheet_p = Path(sheet["path"]) if sheet.get("path") and Path(sheet["path"]).exists() else None
            tiles = char.get("expression_tiles") or []
            try:
                res = analyze_character_identity_with_gemini(
                    cli_bin=s["gemini_cli_bin"],
                    model=s["gemini_model"],
                    face_model_path=Path(char["path"]),
                    expression_sheet_path=sheet_p,
                    tile_count=len(tiles),
                )
                with STATE_LOCK:
                    packs = load_character_packs()
                    cur = dict(packs.get(cid) or {})
                    cur["identity_desc"] = res["identity_desc_en"]
                    cur["identity_summary_zh"] = res.get("summary_zh") or ""
                    ai_labels = res.get("tile_labels_zh") or []
                    if ai_labels and cur.get("expression_tiles"):
                        updated_tiles = []
                        for idx, t in enumerate(cur["expression_tiles"]):
                            if idx < len(ai_labels) and ai_labels[idx]:
                                lbl = ai_labels[idx]
                                tags = list(dict.fromkeys([lbl, *(t.get("tags") or [])]))
                                updated_tiles.append({**t, "label": lbl, "tags": tags})
                            else:
                                updated_tiles.append(t)
                        cur["expression_tiles"] = updated_tiles
                    cur["updated_at"] = now_iso()
                    packs[cid] = cur
                    save_character_packs(packs)
                updated = next((c for c in list_all_characters() if c["id"] == cid), None)
                self.send_json({"ok": True, "character": updated, "analysis": res})
            except Exception as exc:  # noqa: BLE001
                self.send_json({"ok": False, "error": str(exc)}, status=500)
            return

        if path == "/api/prompt/preview":
            chars = {c["id"]: c for c in list_all_characters()}
            char = chars.get(str(body.get("character_id") or "default_base_face"))
            if not char:
                self.send_json({"error": "指定人物不可用，请重新选择"}, status=422)
                return
            gen_mode = "similar_type" if str(body.get("generation_mode") or "") == "similar_type" else "exact_replica"
            prompt = build_rule_prompt(
                character=char,
                outfit_text=str(body.get("outfit") or OUTFIT_PRESETS[0]["prompt"]),
                background_text=str(body.get("background") or BACKGROUND_PRESETS[0]["prompt"]),
                makeup_text=str(body.get("makeup") or MAKEUP_PRESETS[0]["prompt"]),
                choreography_text=str(body.get("choreography") or ""),
                duration=int(body.get("duration") or 15),
                aspect_ratio=str(body.get("aspect_ratio") or "9:16"),
                generation_mode=gen_mode,
            )
            ok, preflight_log, _ = PITFALLS.preflight(prompt, generation_mode=gen_mode)
            self.send_json({"ok": True, "generation_mode": gen_mode, "prompt": prompt, "preflight_ok": ok, "preflight_log": preflight_log})
            return

        if path == "/api/gemini/write-prompt/stream":
            s = load_settings()
            st = load_state()
            cand = next((c for c in st["candidates"] if c["id"] == body.get("candidate_id")), None)
            chars = {c["id"]: c for c in list_all_characters()}
            char = chars.get(str(body.get("character_id") or "default_base_face"))
            if not char:
                self.send_json({"error": "指定人物不可用，请重新选择"}, status=422)
                return
            ref_sheet = Path(cand["sheet_path"]) if (cand and cand.get("sheet_path") and Path(cand["sheet_path"]).exists()) else None
            gen_mode = "similar_type" if str(body.get("generation_mode") or "") == "similar_type" else "exact_replica"
            mode_zh = "复刻类似类型（拆解爆款类型 → 原创脚本）" if gen_mode == "similar_type" else "完整动作复刻"

            self.send_response(HTTPStatus.OK)
            self.send_header("Content-Type", "text/event-stream; charset=utf-8")
            self.send_header("Cache-Control", "no-store, no-cache")
            self.send_header("X-Accel-Buffering", "no")
            self.end_headers()

            sse_lock = threading.Lock()

            def _send_sse(obj: dict) -> None:
                chunk = ("data: " + json.dumps(obj, ensure_ascii=False) + "\n\n").encode("utf-8")
                with sse_lock:
                    try:
                        self.wfile.write(chunk)
                        self.wfile.flush()
                    except Exception:  # noqa: BLE001
                        pass

            try:
                _send_sse(
                    {
                        "type": "info",
                        "text": f"模式={mode_zh} | 准备调用本地 agy CLI（模型: {s['gemini_model'] or '默认'}）读取拼图与基础人模...",
                        "ref_sheet": str(ref_sheet) if ref_sheet else "(未选中参考视频，按文字规则生成)",
                        "face_model": str(char["path"]),
                        "generation_mode": gen_mode,
                    }
                )
                gem = write_muse_prompt_with_gemini(
                    cli_bin=s["gemini_cli_bin"],
                    model=s["gemini_model"],
                    ref_sheet_path=ref_sheet,
                    face_model_path=Path(char["path"]),
                    character_layout=char.get("layout_type", "four_panel"),
                    character_desc=char.get("identity_desc", ""),
                    outfit_text=str(body.get("outfit") or OUTFIT_PRESETS[0]["prompt"]),
                    background_text=str(body.get("background") or BACKGROUND_PRESETS[0]["prompt"]),
                    makeup_text=str(body.get("makeup") or MAKEUP_PRESETS[0]["prompt"]),
                    duration=int(body.get("duration") or 15),
                    aspect_ratio=str(body.get("aspect_ratio") or "9:16"),
                    active_pitfalls=PITFALLS.load().get("entries", []),
                    extra_user_note=str(body.get("choreography") or ""),
                    generation_mode=gen_mode,
                    on_event=_send_sse,
                )
                ok, preflight_log, _ = PITFALLS.preflight(gem["final_prompt"], generation_mode=gen_mode)
                _send_sse(
                    {
                        "type": "done",
                        "ok": True,
                        "generation_mode": gen_mode,
                        "prompt": gem["final_prompt"],
                        "type_breakdown_zh": gem.get("type_breakdown_zh") or "",
                        "choreography_zh": gem["choreography_zh"],
                        "captions_detected": gem["captions_detected"],
                        "raw_reply": gem.get("raw_reply") or "",
                        "cli_meta": gem.get("cli_meta") or {},
                        "preflight_ok": ok,
                        "preflight_log": preflight_log,
                    }
                )
            except Exception as exc:  # noqa: BLE001
                _send_sse({"type": "error", "error": str(exc)})
            return

        if path == "/api/gemini/write-prompt":
            s = load_settings()
            st = load_state()
            cand = next((c for c in st["candidates"] if c["id"] == body.get("candidate_id")), None)
            chars = {c["id"]: c for c in list_all_characters()}
            char = chars.get(str(body.get("character_id") or "default_base_face"))
            if not char:
                self.send_json({"error": "指定人物不可用，请重新选择"}, status=422)
                return
            ref_sheet = Path(cand["sheet_path"]) if (cand and cand.get("sheet_path") and Path(cand["sheet_path"]).exists()) else None
            gen_mode = "similar_type" if str(body.get("generation_mode") or "") == "similar_type" else "exact_replica"
            try:
                gem = write_muse_prompt_with_gemini(
                    cli_bin=s["gemini_cli_bin"],
                    model=s["gemini_model"],
                    ref_sheet_path=ref_sheet,
                    face_model_path=Path(char["path"]),
                    character_layout=char.get("layout_type", "four_panel"),
                    character_desc=char.get("identity_desc", ""),
                    outfit_text=str(body.get("outfit") or OUTFIT_PRESETS[0]["prompt"]),
                    background_text=str(body.get("background") or BACKGROUND_PRESETS[0]["prompt"]),
                    makeup_text=str(body.get("makeup") or MAKEUP_PRESETS[0]["prompt"]),
                    duration=int(body.get("duration") or 15),
                    aspect_ratio=str(body.get("aspect_ratio") or "9:16"),
                    active_pitfalls=PITFALLS.load().get("entries", []),
                    extra_user_note=str(body.get("choreography") or ""),
                    generation_mode=gen_mode,
                )
                ok, preflight_log, _ = PITFALLS.preflight(gem["final_prompt"], generation_mode=gen_mode)
                self.send_json(
                    {
                        "ok": True,
                        "generation_mode": gen_mode,
                        "prompt": gem["final_prompt"],
                        "type_breakdown_zh": gem.get("type_breakdown_zh") or "",
                        "choreography_zh": gem["choreography_zh"],
                        "captions_detected": gem["captions_detected"],
                        "raw_reply": gem.get("raw_reply") or "",
                        "cli_meta": gem.get("cli_meta") or {},
                        "preflight_ok": ok,
                        "preflight_log": preflight_log,
                    }
                )
            except Exception as exc:  # noqa: BLE001
                self.send_json({"ok": False, "error": str(exc)}, status=500)
            return

        if path == "/api/jobs":
            st = load_state()
            gen_mode = "similar_type" if str(body.get("generation_mode") or "") == "similar_type" else "exact_replica"
            cand = next((c for c in st["candidates"] if c["id"] == body.get("candidate_id")), None)
            if gen_mode == "exact_replica" and (not cand or not cand.get("local_video") or not Path(cand["local_video"]).exists()):
                self.send_json({"error": "完整动作复刻模式请先选择已完成下载的爆款参考视频"}, status=400)
                return
            chars = {c["id"]: c for c in list_all_characters()}
            char = chars.get(str(body.get("character_id") or "default_base_face"))
            if not char:
                self.send_json({"error": "未找到所选人模"}, status=400)
                return
            outfit_text = str(body.get("outfit") or "").strip()
            bg_text = str(body.get("background") or "").strip()
            makeup_text = str(body.get("makeup") or "").strip()
            if not outfit_text or not bg_text or not makeup_text:
                self.send_json({"error": "服装、背景、妆容三项均不能为空"}, status=400)
                return
            default_dur = round((cand or {}).get("duration") or 15)
            duration = max(4, min(30, int(body.get("duration") or default_dur)))
            aspect_ratio = str(body.get("aspect_ratio") or "9:16")
            prompt_text = str(body.get("prompt") or "").strip() or build_rule_prompt(
                character=char,
                outfit_text=outfit_text,
                background_text=bg_text,
                makeup_text=makeup_text,
                choreography_text=str(body.get("choreography") or ""),
                duration=duration,
                aspect_ratio=aspect_ratio,
                generation_mode=gen_mode,
            )
            ok, preflight_log, _ = PITFALLS.preflight(prompt_text, generation_mode=gen_mode)
            if not ok:
                self.send_json({"error": "提示词未通过避坑预检", "preflight_log": preflight_log}, status=400)
                return
            job_id = f"job_{uuid.uuid4().hex[:10]}"
            cand_title = (cand.get("title") or cand["url"]) if cand else "同类爆款原创生成"
            if gen_mode == "similar_type":
                cand_title = f"[同类二创] {cand_title}"
            job = {
                "id": job_id,
                "generation_mode": gen_mode,
                "candidate_id": cand["id"] if cand else "",
                "candidate_title": cand_title,
                "ref_sheet": (cand.get("sheet_path") or "") if cand else "",
                "video_path": (cand.get("local_video") or "") if cand else "",
                "character_id": char["id"],
                "character_name": char["name"],
                "character_path": char["path"],
                "outfit_label": str(body.get("outfit_label") or outfit_text[:40]),
                "duration": duration,
                "aspect_ratio": aspect_ratio,
                "video_model": body.get("video_model") or "muse-video-2.0",
                "video_resolution": body.get("video_resolution") or "720p",
                "prompt": prompt_text,
                "muse_task_id": "",
                "status": "queued",
                "logs": [],
                "raw_video": "",
                "qa_sheet": "",
                "gemini_qa": None,
                "final_video": "",
                "error": "",
                "created_at": now_iso(),
                "updated_at": now_iso(),
            }
            with STATE_LOCK:
                s2 = load_state()
                s2.setdefault("jobs", []).insert(0, job)
                if cand:
                    c2 = next((x for x in s2["candidates"] if x["id"] == cand["id"]), None)
                    if c2:
                        c2["selection"] = "selected"
                save_state(s2)
            threading.Thread(target=_run_job_worker, args=(job_id,), daemon=True).start()
            self.send_json({"ok": True, "job": job})
            return

        m_job = re.match(r"^/api/jobs/([^/]+)/(approve|reject|import-raw|gemini-qa|recover-from-muse)$", path)
        if m_job:
            job_id, action = m_job.group(1), m_job.group(2)
            st = load_state()
            job = next((j for j in st["jobs"] if j["id"] == job_id), None)
            if not job:
                self.send_json({"error": "任务不存在"}, status=404)
                return

            if action == "import-raw":
                data_url = str(body.get("data_url") or "")
                if "," not in data_url:
                    self.send_json({"error": "请上传有效 MP4 文件"}, status=400)
                    return
                job_dir = JOBS_DIR / job_id
                job_dir.mkdir(parents=True, exist_ok=True)
                raw_out = job_dir / "raw_output.mp4"
                raw_out.write_bytes(base64.b64decode(data_url.split(",", 1)[1]))
                qa_sheet = job_dir / "qa_sheet.jpg"
                make_contact_sheet(raw_out, qa_sheet, fps=2.0)
                with STATE_LOCK:
                    s2 = load_state()
                    jj = next((x for x in s2["jobs"] if x["id"] == job_id), None)
                    if jj:
                        jj["status"] = "qa_pending"
                        jj["raw_video"] = str(raw_out)
                        jj["qa_sheet"] = str(qa_sheet)
                        jj["error"] = ""
                        jj["updated_at"] = now_iso()
                        save_state(s2)
                self.send_json({"ok": True})
                return

            if action == "recover-from-muse":
                try:
                    res = _recover_job_from_muse_cloud(
                        job_id,
                        cloud_name=str(body.get("cloud_name") or "").strip(),
                        folder=str(body.get("folder") or "").strip(),
                        auto_qa=bool(body.get("auto_qa", False)),
                    )
                    self.send_json({"ok": True, **res})
                except Exception as exc:  # noqa: BLE001
                    self.send_json({"ok": False, "error": str(exc)}, status=502)
                return

            if action == "gemini-qa":
                try:
                    res = _run_agy_qa_and_auto_tag(job_id)
                    self.send_json({"ok": True, **res})
                except Exception as exc:  # noqa: BLE001
                    self.send_json({"ok": False, "error": str(exc)}, status=500)
                return

            if action == "approve":
                self.send_json(
                    {
                        "ok": False,
                        "error": (
                            "强制本地模型验收策略已启用：禁止人工直接验收放行！"
                            "请点击『运行本地模型 QA 验收』，只有本地模型逐帧判定 QA-1..QA-6 全部 PASS 后，系统才会自动封装 iPhone 18 Pro 元数据入库。"
                        ),
                    },
                    status=403,
                )
                return

            if action == "reject":
                symptom = str(body.get("symptom") or "").strip()
                if not symptom:
                    self.send_json({"error": "请填写具体缺陷描述以便写入避坑库"}, status=400)
                    return
                entry = PITFALLS.record(
                    category=str(body.get("category") or "qa_artifact"),
                    symptom=symptom,
                    root_cause=str(body.get("root_cause") or "逐帧验收未达标"),
                    fix_applied=str(body.get("fix") or "调整差异化提示词重跑"),
                    prevention_rule=str(body.get("prevention") or body.get("fix") or symptom),
                    prompt_guardrail=str(body.get("guardrail") or ""),
                )
                with STATE_LOCK:
                    s2 = load_state()
                    jj = next((x for x in s2["jobs"] if x["id"] == job_id), None)
                    if jj:
                        jj["status"] = "rejected"
                        jj["error"] = f"已退回并沉淀避坑 {entry['id']}: {symptom}"
                        jj["updated_at"] = now_iso()
                        save_state(s2)
                self.send_json({"ok": True, "entry": entry})
                return

        self.send_error(HTTPStatus.NOT_FOUND)

    def do_PUT(self) -> None:
        if not self._require_local_client():
            return
        path = urllib.parse.urlparse(self.path).path
        m_wf = re.match(r"^/api/workflows/([^/]+)$", path)
        if not m_wf:
            self.send_error(HTTPStatus.NOT_FOUND)
            return
        try:
            body = self.read_json()
        except Exception as exc:  # noqa: BLE001
            self.send_json({"error": f"JSON 解析失败: {exc}"}, status=400)
            return
        wf = PRESETS.update_workflow(m_wf.group(1), body)
        if not wf:
            self.send_json({"error": "工作流预设不存在"}, status=404)
            return
        self.send_json({"ok": True, "workflow": wf})

    def do_PATCH(self) -> None:
        if not self._require_local_client():
            return
        path = urllib.parse.urlparse(self.path).path
        m_pf = re.match(r"^/api/pitfalls/([^/]+)$", path)
        if m_pf:
            body = self.read_json()
            entry = PITFALLS.set_status(m_pf.group(1), str(body.get("status") or "active"))
            if not entry:
                self.send_json({"error": "避坑记录不存在"}, status=404)
                return
            self.send_json({"ok": True, "entry": entry})
            return

        m_plug = re.match(r"^/api/plugins/([^/]+)$", path)
        if m_plug:
            body = self.read_json()
            try:
                updated = PLUGINS.set_plugin_state(
                    m_plug.group(1),
                    enabled=body["enabled"] if "enabled" in body else None,
                    config=body.get("config") if isinstance(body.get("config"), dict) else None,
                )
                self.send_json({"ok": True, "plugin": updated, "plugins": PLUGINS.list_plugins()})
            except PermissionError as exc:
                self.send_json({"ok": False, "error": str(exc)}, status=403)
            except Exception as exc:  # noqa: BLE001
                self.send_json({"ok": False, "error": str(exc)}, status=400)
            return

        m = re.match(r"^/api/candidates/([^/]+)$", path)
        if not m:
            self.send_error(HTTPStatus.NOT_FOUND)
            return
        body = self.read_json()
        with STATE_LOCK:
            st = load_state()
            c = next((x for x in st["candidates"] if x["id"] == m.group(1)), None)
            if not c:
                self.send_json({"error": "候选不存在"}, status=404)
                return
            if "selection" in body:
                c["selection"] = str(body["selection"])
            save_state(st)
        self.send_json({"ok": True, "candidate": c})

    def do_DELETE(self) -> None:
        if not self._require_local_client():
            return
        path = urllib.parse.urlparse(self.path).path
        if path == "/api/director/history":
            get_chat_director().clear_history()
            self.send_json({"ok": True})
            return

        m_em = re.match(r"^/api/expression-motions/([^/]+)$", path)
        if m_em:
            ok, err = get_expression_motions().delete_item(m_em.group(1))
            if not ok:
                self.send_json({"ok": False, "error": err}, status=400)
                return
            self.send_json({"ok": True, **get_expression_motions().list_library()})
            return

        m_wf = re.match(r"^/api/workflows/([^/]+)$", path)
        if m_wf:
            ok, err = PRESETS.delete_workflow(m_wf.group(1))
            if not ok:
                self.send_json({"ok": False, "error": err}, status=400)
                return
            self.send_json({"ok": True})
            return

        m_preset = re.match(r"^/api/presets/custom/([^/]+)/([^/]+)$", path)
        if m_preset:
            ok, err = PRESETS.delete_style_preset(m_preset.group(1), m_preset.group(2))
            if not ok:
                self.send_json({"ok": False, "error": err}, status=400)
                return
            self.send_json({"ok": True, "presets": _hydrate_style_presets(PRESETS.get_style_presets())})
            return

        m_expr_del = re.match(r"^/api/characters/([^/]+)/expression-tiles/([^/]+)$", path)
        if m_expr_del:
            cid, tid = m_expr_del.group(1), m_expr_del.group(2)
            with STATE_LOCK:
                packs = load_character_packs()
                cur = dict(packs.get(cid) or {})
                old_tiles = cur.get("expression_tiles") or []
                if tid == "all":
                    for t in old_tiles:
                        if t.get("path"):
                            Path(t["path"]).unlink(missing_ok=True)
                    cur["expression_tiles"] = []
                    cur["expression_sheet"] = None
                else:
                    kept = []
                    for t in old_tiles:
                        if str(t.get("id") or "") == tid:
                            if t.get("path"):
                                Path(t["path"]).unlink(missing_ok=True)
                        else:
                            kept.append(t)
                    cur["expression_tiles"] = kept
                cur["updated_at"] = now_iso()
                packs[cid] = cur
                save_character_packs(packs)
            updated = next((c for c in list_all_characters() if c["id"] == cid), None)
            self.send_json({"ok": True, "character": updated})
            return

        m = re.match(r"^/api/candidates/([^/]+)$", path)
        if not m:
            self.send_error(HTTPStatus.NOT_FOUND)
            return
        with STATE_LOCK:
            st = load_state()
            st["candidates"] = [x for x in st["candidates"] if x["id"] != m.group(1)]
            save_state(st)
        self.send_json({"ok": True})


def main() -> None:
    global DAILY
    ensure_dirs()
    st_boot = load_state()
    interrupted = False
    for item in st_boot.get("candidates", []):
        if item.get("analysis_status") == "running":
            item.update(analysis_status="failed", analysis_error="服务已重启，请重新拆解")
            interrupted = True
        if item.get("asset_extract_status") == "extracting":
            item.update(asset_extract_status="failed", asset_extract_error="服务已重启，请重新提炼")
            interrupted = True
    if interrupted:
        save_state(st_boot)
    get_workflow_engine()
    # 启动时后台静默预热 Muse 成品视频缓存（若已配置密钥且缓存为空或已过期）
    try:
        s = load_settings()
        if s.get("muse2api_base_url") and s.get("muse2api_key"):
            cached = _load_muse_media_cache()
            stale = (cached is None) or ((time.time() - float(cached.get("cached_ts") or 0)) >= MUSE_MEDIA_CACHE_SOFT_TTL)
            if stale:
                _kick_muse_media_bg_refresh(force_remote_refresh=False)
            # 断点续接：若上次重启前有任务停留在 running/queued 且尚未取回成片，后台自动续接/从 Muse 云端拉回
            for j in st_boot.get("jobs", []):
                if j.get("status") in ("running", "queued") and not j.get("raw_video"):
                    threading.Thread(target=_resume_single_job_worker, args=(j["id"],), daemon=True).start()
    except Exception:  # noqa: BLE001
        pass
    # 强制仅绑定本机环回地址 127.0.0.1（本地运行不上线）
    host = "127.0.0.1"
    port = int(os.environ.get("WORKBENCH_PORT", "18625"))
    srv = ThreadingHTTPServer((host, port), StandaloneHandler)
    DAILY = DailyBatch(BASE_DIR.parents[1] / "output", get_workflow_engine())
    threading.Thread(target=DAILY.serve, daemon=True, name="daily-batch").start()
    print(f"[MuseFlow 本地工作室已启动] 仅限本机访问 http://127.0.0.1:{port}/ （强制本地模式 · 禁止上线）", flush=True)
    print(f"[安全策略] 强制本地模型 QA 验收已锁定（禁止人工跳过验收）", flush=True)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        print("\n[已停止] MuseFlow 本地工作室已关闭。", flush=True)


if __name__ == "__main__":
    main()
