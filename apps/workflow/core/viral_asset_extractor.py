# -*- coding: utf-8 -*-
"""抖音爆款四维参考素材自动提炼与参考验证引擎。

职责：
1. 对抖音爆款视频（2fps 拼图 + 原片）执行视觉拆解，一键提炼：
   - 服装穿搭（outfits）
   - 妆容氛围（makeups，带不改基础人模五官骨相铁律）
   - 表情管理（expressions）
   - 动作编舞（actions） + 精华真人动作驱动片段（ExpressionMotionStore）
2. 自动用 ffmpeg 截取每个维度的最佳高清参考帧保存至 data/preset_refs/，并幂等写入素材库；
3. 提供全自动参考验证闭环（PresetVerificationManager）：
   使用基础人模 + 提取出的服装/妆容/表情/动作，调用 Muse Video 2.0 或 Google Flow 生成 5 秒参考验证短片，
   执行本地视觉模型 QA-1..QA-6 验收，并自动将验证结论、验证成片与评分回写至素材库卡片与爆款记录。
"""

from __future__ import annotations

import copy
import datetime
import json
import re
import shutil
import subprocess
import tempfile
import threading
import uuid
from pathlib import Path
from typing import Any, Callable

from .flow_safety import is_flow_policy_rejection, sanitize_prompt_for_flow
from .gemini_cli import _extract_json_block, _run_cli_headless, review_video_with_gemini
from .muse_client import MUSE, OMNI
from .preset_store import (
    DEFAULT_BACKGROUND_PRESETS,
    DEFAULT_EXPRESSION_PRESETS,
    DEFAULT_MAKEUP_PRESETS,
    DEFAULT_OUTFIT_PRESETS,
    PresetStore,
)
from .video_ops import make_contact_sheet, probe_video

EXTRACT_KINDS = ("outfits", "makeups", "expressions", "actions")

VIRAL_ASSET_EXTRACT_SCHEMA = {
    "type": "object",
    "properties": {
        "overall_vibe_zh": {"type": "string"},
        "outfit": {
            "type": "object",
            "properties": {
                "tag": {"type": "string"},
                "name": {"type": "string"},
                "summary_zh": {"type": "string"},
                "prompt_en": {"type": "string"},
                "best_frame_sec": {"type": "number"},
            },
            "required": ["tag", "name", "summary_zh", "prompt_en", "best_frame_sec"],
        },
        "makeup": {
            "type": "object",
            "properties": {
                "tag": {"type": "string"},
                "name": {"type": "string"},
                "summary_zh": {"type": "string"},
                "prompt_en": {"type": "string"},
                "best_frame_sec": {"type": "number"},
            },
            "required": ["tag", "name", "summary_zh", "prompt_en", "best_frame_sec"],
        },
        "expression": {
            "type": "object",
            "properties": {
                "tag": {"type": "string"},
                "name": {"type": "string"},
                "summary_zh": {"type": "string"},
                "beat_arc_zh": {"type": "string"},
                "prompt_en": {"type": "string"},
                "best_frame_sec": {"type": "number"},
            },
            "required": ["tag", "name", "summary_zh", "beat_arc_zh", "prompt_en", "best_frame_sec"],
        },
        "action": {
            "type": "object",
            "properties": {
                "tag": {"type": "string"},
                "name": {"type": "string"},
                "summary_zh": {"type": "string"},
                "prompt_en": {"type": "string"},
                "clip_start_sec": {"type": "number"},
                "clip_duration_sec": {"type": "number"},
                "best_frame_sec": {"type": "number"},
            },
            "required": [
                "tag",
                "name",
                "summary_zh",
                "prompt_en",
                "clip_start_sec",
                "clip_duration_sec",
                "best_frame_sec",
            ],
        },
    },
    "required": ["overall_vibe_zh", "outfit", "makeup", "expression", "action"],
}


def _now_iso() -> str:
    return datetime.datetime.now().astimezone().isoformat(timespec="seconds")


def extract_reference_frame(video_path: Path, sec: float, out_path: Path, duration: float = 0.0) -> Path:
    """用 ffmpeg 从原片指定秒数截取清晰参考帧（宽<=720 JPEG）。"""
    out_path.parent.mkdir(parents=True, exist_ok=True)
    max_t = max(0.2, (duration - 0.15) if duration > 0.4 else 60.0)
    clamped = max(0.1, min(float(sec or 0.5), max_t))
    subprocess.run(
        [
            "ffmpeg",
            "-y",
            "-ss",
            f"{clamped:.2f}",
            "-i",
            str(video_path),
            "-frames:v",
            "1",
            "-vf",
            "scale='min(720,iw)':-2:flags=lanczos",
            "-q:v",
            "3",
            str(out_path),
        ],
        check=False,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    if not out_path.exists() or out_path.stat().st_size < 1000:
        subprocess.run(
            [
                "ffmpeg",
                "-y",
                "-i",
                str(video_path),
                "-frames:v",
                "1",
                "-vf",
                "scale='min(720,iw)':-2:flags=lanczos",
                "-q:v",
                "3",
                str(out_path),
            ],
            check=False,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
    return out_path


def _safe_clip_window(start: float, dur: float, total_duration: float) -> tuple[float, float]:
    total = max(3.0, float(total_duration or 8.0))
    c_dur = max(3.0, min(8.0, float(dur or 5.0), total))
    c_start = max(0.0, min(float(start or 0.0), max(0.0, total - c_dur)))
    return round(c_start, 2), round(c_dur, 2)


def extract_viral_assets_from_candidate(
    *,
    candidate: dict,
    presets: PresetStore,
    expression_motions,
    refs_dir: Path,
    cli_bin: str,
    model: str,
    include: list[str] | None = None,
    timeout: int = 180,
) -> dict:
    """视觉分析爆款视频 2fps 拼图，提炼服装、妆容、表情、动作四维参考素材并自动入库。"""
    video_path = Path(str(candidate.get("local_video") or ""))
    if not video_path.exists():
        raise FileNotFoundError("爆款视频文件不存在，请先完成无水印下载")

    sheet_raw = str(candidate.get("sheet_path") or "").strip()
    sheet_path = Path(sheet_raw) if sheet_raw else (video_path.parent / f"{video_path.stem}_ref_sheet.jpg")
    duration = float(candidate.get("duration") or 0.0)
    if not sheet_path.is_file():
        sheet_path = video_path.parent / f"{video_path.stem}_ref_sheet.jpg"
        info = make_contact_sheet(video_path, sheet_path, fps=2.0)
        duration = float((info.get("summary") or {}).get("duration") or duration)
    if duration <= 0:
        try:
            duration = float((probe_video(video_path) or {}).get("duration") or 8.0)
        except Exception:  # noqa: BLE001
            duration = 8.0

    wanted = set(include or [*EXTRACT_KINDS, "motion_clip"])
    cid = str(candidate.get("id") or f"cand_{uuid.uuid4().hex[:8]}")
    title = str(candidate.get("title") or video_path.stem).strip()
    source_url = str(candidate.get("url") or "").strip()

    with tempfile.TemporaryDirectory(prefix="agy_extract_assets_", ignore_cleanup_errors=True) as tmp:
        work = Path(tmp)
        dst_sheet = work / "viral_ref_sheet.jpg"
        shutil.copy2(sheet_path, dst_sheet)

        prompt = (
            "You are a senior Douyin short-video visual stylist, makeup artist, facial expression director, and choreographer. "
            "Do NOT modify or create any files.\n"
            f"First, use your file-reading tool to carefully inspect the 2fps timestamped contact sheet of this viral video: `{dst_sheet}`\n"
            f"Video metadata: title=`{title}`, duration={duration:.1f}s.\n\n"
            "Extract FOUR reusable reference assets strictly grounded in what is actually visible across the frames (never invent unseen items):\n"
            "1. `outfit`: Describe the dancer's exact outfit silhouette, colors, fabric textures, headwear/accessories in `prompt_en` "
            "(starting with 'Style her outfit inspired by this viral look: ...' — wearable, accurate, clean English for AI video generation); "
            "pick `best_frame_sec` where the full outfit is clearest.\n"
            "2. `makeup`: Describe the makeup vibe (skin finish, eye makeup/lashes/aegyo-sal, blush tone & placement, lip color/gloss) in `prompt_en` "
            "(MUST begin with 'Keep her exact facial bone structure unchanged while applying ...' so base character identity stays locked); "
            "pick `best_frame_sec` where the face/makeup is clearest.\n"
            "3. `expression`: Describe the dynamic facial expression progression, eye contact, blinks, smiles/winks/lip-bites in `prompt_en` "
            "(strictly locking smile/teeth/facial anatomy to @Image1 while adopting the lively rhythm and emotional arc); "
            "include a crisp Chinese `beat_arc_zh` like '开场甜笑直视 → 俏皮歪头眨眼 → 灿烂收尾'; pick `best_frame_sec` for the signature expression.\n"
            "4. `action`: Describe the choreography, hand gestures, torso/shoulder/hip rhythm, and transitions in `prompt_en` "
            "(grounded in natural human biomechanics); choose the highlight `clip_start_sec` and `clip_duration_sec` (3–7s) for a driving clip, "
            "and `best_frame_sec` for the signature pose.\n\n"
            "Safety & Cross-Platform Wording Guardrail (CRITICAL for Google Flow / Muse 2.0 compatibility): "
            "Always describe the dancer clearly as an 'adult woman' (never use 'girl', 'youthful', or 'innocent'); "
            "use tasteful everyday fashion tailoring terms ('upper neckline', 'pleated holiday skirt', 'lightweight layered fabric', 'fashion knit socks', 'playful gentle smile') "
            "and avoid words that frequently trigger automated safety false positives ('bust', 'cleavage', 'sheer', 'lingerie', 'bikini', 'mini skirt', 'stockings', 'lip-bite', 'sexy', 'bedroom').\n"
            "Naming rules: each `tag` must be 2–5 concise Chinese chars (e.g. '圣诞甜妹', '清透蜜桃', '俏皮眨眼', '手势变装'); "
            "each `name` must be a concise descriptive Chinese card title (8–22 chars); each `summary_zh` is 1 concise Chinese sentence.\n"
            "Return ONLY valid JSON matching the required schema."
        )

        raw_reply, cli_meta = _run_cli_headless(
            cli_bin=cli_bin,
            model=model,
            prompt_text=prompt,
            work_dir=work,
            schema=VIRAL_ASSET_EXTRACT_SCHEMA,
            timeout=timeout,
        )
        parsed = _extract_json_block(raw_reply)
        if not isinstance(parsed, dict) or any(
            not isinstance(parsed.get(key), dict) or not str(parsed[key].get("prompt_en") or "").strip()
            for key in ("outfit", "makeup", "expression", "action")
        ):
            raise RuntimeError(f"本地视觉模型未返回有效的四维素材提炼 JSON: {raw_reply[:400]}")

    refs_dir.mkdir(parents=True, exist_ok=True)
    saved_items: dict[str, dict] = {}
    dim_map = [
        ("outfits", "outfit"),
        ("makeups", "makeup"),
        ("expressions", "expression"),
        ("actions", "action"),
    ]

    motion_clip_rec: dict | None = None
    if "motion_clip" in wanted and expression_motions is not None:
        act_obj = parsed.get("action") or {}
        expr_obj = parsed.get("expression") or {}
        c_start, c_dur = _safe_clip_window(
            act_obj.get("clip_start_sec", 0.0),
            act_obj.get("clip_duration_sec", 5.5),
            duration,
        )
        motion_clip_rec = expression_motions.clip_from_video(
            source_video_path=video_path,
            name=f"{str(expr_obj.get('tag') or '爆款').strip()} · {str(act_obj.get('name') or title[:12]).strip()}"[:32],
            start_sec=c_start,
            duration_sec=c_dur,
            beat_arc_zh=str(expr_obj.get("beat_arc_zh") or expr_obj.get("summary_zh") or "").strip(),
            source_title=title,
            source_candidate_id=cid,
            tags=["爆款提炼", str(expr_obj.get("tag") or "表情").strip(), str(act_obj.get("tag") or "动作").strip()],
            muscle_cue_en=str(expr_obj.get("prompt_en") or "").strip(),
            hand_cue_en=str(act_obj.get("prompt_en") or "").strip(),
            dedupe_by_candidate=True,
        )

    for store_kind, key in dim_map:
        if store_kind not in wanted:
            continue
        obj = parsed.get(key) or {}
        best_sec = float(obj.get("best_frame_sec") or min(1.0, duration * 0.3))
        ref_img = refs_dir / f"{cid}_{store_kind}.jpg"
        extract_reference_frame(video_path, best_sec, ref_img, duration=duration)
        prompt_en = str(obj.get("prompt_en") or "").strip()
        if store_kind == "makeups" and "bone structure" not in prompt_en.lower():
            prompt_en = f"Keep her exact facial bone structure unchanged while applying {prompt_en}"
        item_payload: dict[str, Any] = {
            "tag": str(obj.get("tag") or "爆款提炼").strip()[:12],
            "name": str(obj.get("name") or f"爆款{key} · {title[:10]}").strip(),
            "prompt": prompt_en or f"Inspired by viral reference video {title}",
            "summary_zh": str(obj.get("summary_zh") or "").strip(),
            "source_candidate_id": cid,
            "source_title": title[:80],
            "source_url": source_url,
            "source_type": "douyin_viral",
            "ref_image_path": str(ref_img) if ref_img.exists() else "",
            "verification": {"status": "unverified"},
        }
        if store_kind == "expressions" and obj.get("beat_arc_zh"):
            item_payload["beat_arc_zh"] = str(obj["beat_arc_zh"]).strip()
        if store_kind in ("expressions", "actions") and motion_clip_rec:
            item_payload["motion_clip_id"] = str(motion_clip_rec.get("id") or "")

        saved = presets.add_style_preset(store_kind, item_payload, dedupe_by_candidate=True)
        saved_items[store_kind] = {
            "id": saved["id"],
            "kind": store_kind,
            "tag": saved.get("tag", ""),
            "name": saved.get("name", ""),
            "summary_zh": saved.get("summary_zh", ""),
            "beat_arc_zh": saved.get("beat_arc_zh", ""),
            "prompt": saved.get("prompt", ""),
            "ref_image_path": saved.get("ref_image_path", ""),
            "best_frame_sec": round(best_sec, 2),
        }

    return {
        "extracted_at": _now_iso(),
        "candidate_id": cid,
        "overall_vibe_zh": str(parsed.get("overall_vibe_zh") or "").strip(),
        "items": saved_items,
        "motion_clip": (
            {
                "id": motion_clip_rec["id"],
                "name": motion_clip_rec["name"],
                "duration_sec": motion_clip_rec["duration_sec"],
                "beat_arc_zh": motion_clip_rec["beat_arc_zh"],
                "video_path": motion_clip_rec.get("video_path", ""),
                "thumb_path": motion_clip_rec.get("thumb_path", ""),
            }
            if motion_clip_rec
            else None
        ),
        "cli_meta": cli_meta,
    }


class PresetVerificationManager:
    """管理素材库卡片（单项或整套四维爆款素材）的全自动视频参考验证与本地模型 QA 闭环。"""

    def __init__(
        self,
        *,
        data_dir: Path,
        presets: PresetStore,
        expression_motions,
        list_characters_fn: Callable[[], list[dict]],
        load_settings_fn: Callable[[], dict],
        load_state_fn: Callable[[], dict],
        save_state_fn: Callable[[dict], None],
        state_lock: threading.RLock,
        make_muse_client_fn: Callable[[], Any],
        build_rule_prompt_fn: Callable[..., str],
        path_to_web_url_fn: Callable[[str], str],
    ) -> None:
        self.data_dir = data_dir
        self.work_root = data_dir / "preset_verifications"
        self.store_file = data_dir / "preset_verifications.json"
        self.presets = presets
        self.expression_motions = expression_motions
        self.list_characters = list_characters_fn
        self.load_settings = load_settings_fn
        self.load_state = load_state_fn
        self.save_state = save_state_fn
        self.state_lock = state_lock
        self.make_muse_client = make_muse_client_fn
        self.build_rule_prompt = build_rule_prompt_fn
        self.path_to_web_url = path_to_web_url_fn
        self._lock = threading.RLock()
        self.work_root.mkdir(parents=True, exist_ok=True)
        if not self.store_file.exists():
            self.store_file.write_text("[]\n", encoding="utf-8")

    def _load(self) -> list[dict]:
        with self._lock:
            try:
                raw = json.loads(self.store_file.read_text(encoding="utf-8"))
                return raw if isinstance(raw, list) else []
            except Exception:  # noqa: BLE001
                return []

    def _save(self, rows: list[dict]) -> None:
        with self._lock:
            tmp = self.store_file.with_suffix(".tmp")
            tmp.write_text(json.dumps(rows[:50], ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
            tmp.replace(self.store_file)

    def _hydrate(self, rec: dict) -> dict:
        out = copy.deepcopy(rec)
        out["video_url"] = self.path_to_web_url(out.get("video_path", "")) if out.get("video_path") else ""
        out["qa_sheet_url"] = self.path_to_web_url(out.get("qa_sheet_path", "")) if out.get("qa_sheet_path") else ""
        return out

    def list_verifications(self) -> list[dict]:
        return [self._hydrate(r) for r in self._load()]

    def get_verification(self, vid: str) -> dict | None:
        rec = next((r for r in self._load() if r.get("id") == vid), None)
        return self._hydrate(rec) if rec else None

    def _mutate(self, vid: str, mutator: Callable[[dict], None]) -> dict | None:
        with self._lock:
            rows = self._load()
            target = next((r for r in rows if r.get("id") == vid), None)
            if not target:
                return None
            mutator(target)
            target["updated_at"] = _now_iso()
            self._save(rows)
            return copy.deepcopy(target)

    def _append_log(self, vid: str, msg: str) -> None:
        ts = _now_iso()

        def _m(r: dict) -> None:
            r.setdefault("logs", []).append(f"[{ts}] {msg}")
            r["logs"] = r["logs"][-80:]

        self._mutate(vid, _m)

    def _sync_presets_status(self, items: list[dict], summary: dict, candidate_id: str = "") -> None:
        for ref in items:
            kind, pid = ref.get("kind"), ref.get("id")
            if kind and pid:
                self.presets.update_style_preset(kind, pid, {"verification": copy.deepcopy(summary)})
        if candidate_id:
            with self.state_lock:
                st = self.load_state()
                cand = next((c for c in st.get("candidates", []) if c.get("id") == candidate_id), None)
                if cand and isinstance(cand.get("extracted_assets"), dict):
                    cand["extracted_assets"]["last_verification"] = copy.deepcopy(summary)
                    self.save_state(st)

    def start_verification(
        self,
        *,
        items: list[dict] | None = None,
        candidate_id: str = "",
        character_id: str = "default_base_face",
        video_model: str = "",
        video_resolution: str = "720p",
        duration: int = 5,
        aspect_ratio: str = "9:16",
        use_motion_video: bool = False,
        dry_run: bool = False,
    ) -> dict:
        resolved_items: list[dict] = []
        seen: set[tuple[str, str]] = set()
        for it in (items or []):
            k = str(it.get("kind") or "").strip()
            pid = str(it.get("id") or "").strip()
            if k in EXTRACT_KINDS and pid and (k, pid) not in seen:
                preset = self.presets.get_style_preset(k, pid)
                if preset:
                    resolved_items.append({"kind": k, "id": pid, "name": preset.get("name", ""), "tag": preset.get("tag", "")})
                    seen.add((k, pid))

        cand_obj = None
        if candidate_id:
            cand_obj = next((c for c in self.load_state().get("candidates", []) if c.get("id") == candidate_id), None)
            if not resolved_items and cand_obj and isinstance(cand_obj.get("extracted_assets"), dict):
                ext_items = cand_obj["extracted_assets"].get("items") or {}
                for k in EXTRACT_KINDS:
                    info = ext_items.get(k)
                    if isinstance(info, dict) and info.get("id"):
                        preset = self.presets.get_style_preset(k, info["id"])
                        if preset and (k, info["id"]) not in seen:
                            resolved_items.append({"kind": k, "id": info["id"], "name": preset.get("name", ""), "tag": preset.get("tag", "")})
                            seen.add((k, info["id"]))

        if not resolved_items:
            raise ValueError("请指定至少一条待验证的素材库条目（服装/妆容/表情/动作）")

        chars = self.list_characters()
        char = next((c for c in chars if c.get("id") == character_id), None)
        if not char or not Path(str(char.get("path") or "")).is_file():
            raise ValueError("未找到可用的基础人模，请先上传或检查默认人模")

        s = self.load_settings()
        chosen_model = (video_model or s.get("verify_video_model") or MUSE).strip()
        if chosen_model not in (MUSE, OMNI):
            chosen_model = MUSE
        dur = max(4, min(15, int(duration or 5)))
        res_str = video_resolution if video_resolution in ("360p", "720p") else "720p"
        ratio = aspect_ratio if aspect_ratio in ("9:16", "16:9") else "9:16"

        vid = f"ver_{uuid.uuid4().hex[:10]}"
        now = _now_iso()
        rec = {
            "id": vid,
            "status": "running",
            "stage": "准备参考验证提示词",
            "candidate_id": candidate_id,
            "candidate_title": str((cand_obj or {}).get("title") or ""),
            "items": resolved_items,
            "character_id": char["id"],
            "character_name": char["name"],
            "video_model": chosen_model,
            "video_resolution": res_str,
            "duration": dur,
            "aspect_ratio": ratio,
            "use_motion_video": bool(use_motion_video),
            "dry_run": bool(dry_run),
            "prompt": "",
            "video_path": "",
            "qa_sheet_path": "",
            "qa": None,
            "passed": None,
            "error": "",
            "logs": [f"[{now}] 已创建参考验证任务（模型: {chosen_model} · {dur}s · {res_str} · {len(resolved_items)} 项素材）"],
            "created_at": now,
            "updated_at": now,
        }
        with self._lock:
            rows = self._load()
            rows.insert(0, rec)
            self._save(rows)

        running_badge = {
            "status": "running",
            "verification_id": vid,
            "video_model": chosen_model,
            "updated_at": now,
        }
        if not dry_run:
            self._sync_presets_status(resolved_items, running_badge, candidate_id=candidate_id)

        threading.Thread(
            target=self._run_worker,
            args=(vid, resolved_items, char, cand_obj),
            daemon=True,
            name=f"preset-verify-{vid[-6:]}",
        ).start()
        return self._hydrate(rec)

    def _run_worker(self, vid: str, items: list[dict], char: dict, cand_obj: dict | None) -> None:
        vdir = self.work_root / vid
        vdir.mkdir(parents=True, exist_ok=True)
        rec = self.get_verification(vid) or {}
        chosen_model = rec.get("video_model") or MUSE
        res_str = rec.get("video_resolution") or "720p"
        dur = int(rec.get("duration") or 5)
        ratio = rec.get("aspect_ratio") or "9:16"
        candidate_id = str(rec.get("candidate_id") or "")
        dry_run = bool(rec.get("dry_run"))
        use_motion_video = bool(rec.get("use_motion_video"))

        try:
            by_kind: dict[str, dict] = {}
            for ref in items:
                p = self.presets.get_style_preset(ref["kind"], ref["id"])
                if p:
                    by_kind[ref["kind"]] = p

            outfit_text = (by_kind.get("outfits") or {}).get("prompt") or DEFAULT_OUTFIT_PRESETS[0]["prompt"]
            makeup_text = (by_kind.get("makeups") or {}).get("prompt") or DEFAULT_MAKEUP_PRESETS[0]["prompt"]
            expr_text = (by_kind.get("expressions") or {}).get("prompt") or DEFAULT_EXPRESSION_PRESETS[0]["prompt"]
            action_text = (by_kind.get("actions") or {}).get("prompt") or ""
            bg_text = DEFAULT_BACKGROUND_PRESETS[0]["prompt"]

            choreo_parts = [p for p in (f"Facial Expression Direction: {expr_text}", f"Choreography & Action: {action_text}" if action_text else "") if p]
            prompt_text = self.build_rule_prompt(
                character=char,
                outfit_text=outfit_text,
                background_text=bg_text,
                makeup_text=makeup_text,
                choreography_text=" ".join(choreo_parts),
                duration=dur,
                aspect_ratio=ratio,
                generation_mode="similar_type",
                face_only=False,
                natural_vivacity=True,
                vivacity_level="natural",
            )
            self._mutate(vid, lambda r: r.update({"prompt": prompt_text, "stage": f"调用 {chosen_model} 生成验证短片"}))
            self._append_log(vid, f"已组装参考验证提示词（{len(prompt_text)} 字符），准备提交至 {chosen_model}")

            driving_video: Path | None = None
            if use_motion_video and self.expression_motions is not None:
                m_id = (
                    (by_kind.get("actions") or {}).get("motion_clip_id")
                    or (by_kind.get("expressions") or {}).get("motion_clip_id")
                    or ""
                )
                if m_id:
                    matched = self.expression_motions.get_items_by_ids([m_id])
                    if matched and matched[0].get("video_path") and Path(matched[0]["video_path"]).exists():
                        driving_video = Path(matched[0]["video_path"])

            raw_out = vdir / "verify_raw.mp4"
            if dry_run:
                self._append_log(vid, "预检完成，未生成视频或执行验收")
                self._mutate(vid, lambda r: r.update({"status": "dry_run_ok", "stage": "预检完成", "passed": None}))
                return

            client = self.make_muse_client()
            try:
                client.run_video_edit(
                    video_path=driving_video,
                    face_path=Path(char["path"]),
                    prompt=prompt_text,
                    duration=dur,
                    aspect_ratio=ratio,
                    output_path=raw_out,
                    log_fn=lambda line: self._append_log(vid, line),
                    poll_interval=6,
                    max_wait=540,
                    video_model=chosen_model,
                    video_resolution=res_str,
                )
            except Exception as gen_exc:  # noqa: BLE001
                if chosen_model == OMNI and is_flow_policy_rejection(str(gen_exc)):
                    self._append_log(vid, "[Google Flow 安全自愈] 验证短片触发安全政策拦截，正在自动强降敏改写并重试 1 次...")
                    retry_prompt, retry_notes = sanitize_prompt_for_flow(prompt_text, strict=True)
                    if retry_notes:
                        self._append_log(vid, f"[Google Flow 安全自愈] 强降敏调整项：{'、'.join(retry_notes)}")
                    prompt_text = retry_prompt
                    self._mutate(vid, lambda r: r.update({"prompt": prompt_text}))
                    client.run_video_edit(
                        video_path=driving_video,
                        face_path=Path(char["path"]),
                        prompt=prompt_text,
                        duration=dur,
                        aspect_ratio=ratio,
                        output_path=raw_out,
                        log_fn=lambda line: self._append_log(vid, line),
                        poll_interval=6,
                        max_wait=540,
                        video_model=chosen_model,
                        video_resolution=res_str,
                        flow_strict_safety=True,
                    )
                else:
                    raise

            self._mutate(vid, lambda r: r.update({"video_path": str(raw_out), "stage": "生成 2fps 拼图并运行本地视觉模型 QA 验证"}))
            self._append_log(vid, "验证短片下载完成，正在生成 2fps 验收拼图...")
            qa_sheet = vdir / "qa_sheet.jpg"
            make_contact_sheet(raw_out, qa_sheet, fps=2.0)
            self._mutate(vid, lambda r: r.update({"qa_sheet_path": str(qa_sheet)}))

            s = self.load_settings()
            ref_sheet = Path(str((cand_obj or {}).get("sheet_path") or "")) if cand_obj else None
            if ref_sheet and not ref_sheet.is_file():
                ref_sheet = None

            self._append_log(vid, f"正在调用本地视觉模型 ({s['gemini_cli_bin']}) 逐帧检验服装/妆容/表情/动作参考效果...")
            qa = review_video_with_gemini(
                cli_bin=s["gemini_cli_bin"],
                model=s["gemini_model"],
                ref_sheet_path=ref_sheet,
                qa_sheet_path=qa_sheet,
                face_model_path=Path(char["path"]),
                current_prompt=prompt_text,
                generation_mode="similar_type",
                natural_vivacity=True,
                face_only=False,
                raw_video_path=raw_out,
            )
            passed = qa.get("passed") is True and qa.get("all_gates_passed") is True
            final_status = "passed" if passed else "failed"
            summary = {
                "status": final_status,
                "passed": passed,
                "verification_id": vid,
                "video_model": chosen_model,
                "summary_zh": str(qa.get("summary_zh") or ""),
                "scores": qa.get("scores") or {},
                "failed_gates": qa.get("failed_gates") or [],
                "video_path": str(raw_out),
                "qa_sheet_path": str(qa_sheet),
                "verified_at": _now_iso(),
            }
            self._sync_presets_status(items, summary, candidate_id=candidate_id)
            self._append_log(vid, f"本地视觉 QA 完成：{'全部通过 (PASS)' if passed else '未通过'} — {summary['summary_zh'][:140]}")
            self._mutate(
                vid,
                lambda r: r.update(
                    {
                        "status": final_status,
                        "stage": "参考验证通过（6/6 PASS）" if passed else "参考验证未通过（可查看 QA 细节）",
                        "passed": passed,
                        "qa": qa,
                        "error": "" if passed else str(qa.get("symptom") or qa.get("summary_zh") or ""),
                    }
                ),
            )
        except Exception as exc:  # noqa: BLE001
            err_msg = str(exc)
            self._append_log(vid, f"[验证失败] {err_msg}")
            fail_summary = {
                "status": "failed",
                "passed": False,
                "verification_id": vid,
                "video_model": chosen_model,
                "summary_zh": err_msg[:240],
                "scores": {},
                "video_path": str(vdir / "verify_raw.mp4") if (vdir / "verify_raw.mp4").exists() else "",
                "qa_sheet_path": str(vdir / "qa_sheet.jpg") if (vdir / "qa_sheet.jpg").exists() else "",
                "verified_at": _now_iso(),
            }
            if not dry_run:
                self._sync_presets_status(items, fail_summary, candidate_id=candidate_id)
            self._mutate(vid, lambda r: r.update({"status": "failed", "stage": "参考验证异常", "passed": False, "error": err_msg}))
