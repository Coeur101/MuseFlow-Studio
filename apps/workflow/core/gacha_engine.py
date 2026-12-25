# -*- coding: utf-8 -*-
"""全流程自动抽卡引擎（零拖拽：选人模 + 选复刻/二创想法 -> 自动写词、生成、本地模型 6 关验收 -> 抽卡选片封装入库）。"""

from __future__ import annotations
from .muse_client import OMNI, video_options

import datetime
import json
import re
import threading
import time
import uuid
from pathlib import Path
from typing import Callable

from .gemini_cli import compute_file_sha256
from .pose_gallery import PoseGalleryStore
from .preset_store import PresetStore
from .video_ops import inject_iphone18pro_metadata, register_asset
from .workflow_engine import WorkflowEngine

MAX_STORED_BATCHES = 40


def _now_iso() -> str:
    return datetime.datetime.now().astimezone().isoformat(timespec="seconds")


class GachaBatchEngine:
    """管理全自动多卡抽卡批次，底层复用 WorkflowEngine 与强制本地模型 6 关 QA。"""

    def __init__(
        self,
        *,
        data_dir: Path,
        outputs_dir: Path,
        presets: PresetStore,
        pose_gallery: PoseGalleryStore | None = None,
        get_workflow_engine_fn: Callable[[], WorkflowEngine],
        list_characters_fn: Callable[[], list[dict]],
        load_state_fn: Callable[[], dict],
        path_to_web_url_fn: Callable[[str], str],
    ) -> None:
        self.data_dir = data_dir
        self.outputs_dir = outputs_dir
        self.presets = presets
        self.pose_gallery = pose_gallery
        self.get_workflow_engine = get_workflow_engine_fn
        self.list_characters = list_characters_fn
        self.load_state = load_state_fn
        self.path_to_web_url = path_to_web_url_fn

        self.batches_file = data_dir / "gacha_batches.json"
        self._lock = threading.RLock()
        self._cancel_flags: dict[str, threading.Event] = {}
        self.data_dir.mkdir(parents=True, exist_ok=True)
        if not self.batches_file.exists():
            self.batches_file.write_text("[]\n", encoding="utf-8")

    def _load_batches(self) -> list[dict]:
        with self._lock:
            if not self.batches_file.exists():
                return []
            try:
                raw = json.loads(self.batches_file.read_text(encoding="utf-8"))
                return raw if isinstance(raw, list) else []
            except Exception:  # noqa: BLE001
                return []

    def _save_batches(self, batches: list[dict]) -> None:
        with self._lock:
            self.batches_file.write_text(
                json.dumps(batches[:MAX_STORED_BATCHES], ensure_ascii=False, indent=2) + "\n",
                encoding="utf-8",
            )

    def list_batches(self, limit: int = 25) -> list[dict]:
        return self._load_batches()[:limit]

    def get_batch(self, batch_id: str) -> dict | None:
        return next((b for b in self._load_batches() if b.get("id") == batch_id), None)

    def _mutate_batch(self, batch_id: str, fn: Callable[[dict], None]) -> dict | None:
        with self._lock:
            batches = self._load_batches()
            target = next((b for b in batches if b.get("id") == batch_id), None)
            if not target:
                return None
            fn(target)
            target["updated_at"] = _now_iso()
            self._save_batches(batches)
            return target

    def _mutate_card(self, batch_id: str, card_id: str, fn: Callable[[dict], None]) -> dict | None:
        def _upd(batch: dict) -> None:
            card = next((c for c in batch.get("cards") or [] if c.get("id") == card_id), None)
            if card:
                fn(card)
                card["updated_at"] = _now_iso()

        return self._mutate_batch(batch_id, _upd)

    def cancel_batch(self, batch_id: str) -> bool:
        ev = self._cancel_flags.get(batch_id)
        if ev:
            ev.set()
        batch = self.get_batch(batch_id)
        if not batch:
            return False
        engine = self.get_workflow_engine()
        for c in batch.get("cards") or []:
            if c.get("run_id") and c.get("status") in ("downloading", "writing_prompt", "generating_video", "qa_reviewing"):
                try:
                    engine.cancel_run(c["run_id"])
                except Exception:  # noqa: BLE001
                    pass

        def _mark(b: dict) -> None:
            if b.get("status") == "running":
                b["status"] = "cancelled"
            for c in b.get("cards") or []:
                if c.get("status") in ("queued", "downloading", "writing_prompt", "generating_video", "qa_reviewing"):
                    c["status"] = "cancelled"
                    c["stage_label"] = "已取消"

        self._mutate_batch(batch_id, _mark)
        return True

    def _build_card_variants(
        self,
        *,
        mode: str,
        face_only: bool,
        count: int,
        char: dict,
        idea: str,
        duration: int,
        aspect_ratio: str,
        overrides: dict,
        vivacity_level: str,
        natural_vivacity: bool,
        costume_refs: list[dict] | None = None,
        pose_refs: list[dict] | None = None,
    ) -> list[dict]:
        """按模式为每张抽卡自动规划差异化配方（复刻模式默认纯净换脸微调活人神态；同类二创自动搭配高转化五维组合）。"""
        bundle = self.presets.get_style_presets()
        outfits = bundle.get("outfits") or []
        bgs = bundle.get("backgrounds") or []
        makeups = bundle.get("makeups") or []
        exprs = bundle.get("expressions") or []
        actions = bundle.get("actions") or []
        tiles = char.get("expression_tiles") or []

        def _pick(arr: list[dict], idx: int) -> dict:
            if not arr:
                return {"id": "", "name": "", "tag": "", "prompt": ""}
            return arr[idx % len(arr)]

        # 复刻模式活人感节奏梯队（让每张抽卡神态自然度各有侧重）
        viv_cycle = [vivacity_level or "natural", "lively", "subtle", "natural"]
        viv_zh = {"natural": "松弛活人感", "lively": "元气灵动感", "subtle": "柔和自然感"}

        # 若人模有 8 宫格切格图，为每张抽卡错开 1-2 张动态表情锚点组合
        tile_pairs: list[list[str]] = []
        if len(tiles) >= 4:
            tile_pairs = [
                [tiles[1]["id"], tiles[3]["id"]],  # 露齿笑 + 眨眼
                [tiles[6]["id"], tiles[1]["id"]] if len(tiles) > 6 else [tiles[0]["id"], tiles[1]["id"]],  # 温柔浅笑 + 露齿笑
                [tiles[2]["id"], tiles[4]["id"]] if len(tiles) > 4 else [tiles[2]["id"], tiles[3]["id"]],  # 俏皮笑 + 甜笑
                [tiles[0]["id"], tiles[3]["id"]],  # 自然放松 + 眨眼
            ]

        # 预先把用户或 AI 导演选中的图库服装/姿势原图转为本地 JPEG（兼容 Muse 上传）
        resolved_costumes: list[dict] = []
        for cref in (costume_refs or []):
            if not isinstance(cref, dict):
                continue
            item = cref
            if self.pose_gallery and cref.get("id") and not cref.get("img_rel"):
                found = self.pose_gallery.get_item(str(cref["id"]))
                if found:
                    item = found
            rel = str(item.get("img_rel") or item.get("thumb_rel") or "")
            local_jpg = ""
            if rel and self.pose_gallery:
                try:
                    local_jpg = str(self.pose_gallery.ensure_jpeg_for_muse(rel))
                except Exception:  # noqa: BLE001
                    local_jpg = ""
            resolved_costumes.append({**item, "local_jpg": local_jpg})

        resolved_poses: list[dict] = []
        for pref in (pose_refs or []):
            if not isinstance(pref, dict):
                continue
            item = pref
            if self.pose_gallery and pref.get("id") and not pref.get("img_rel"):
                found = self.pose_gallery.get_item(str(pref["id"]))
                if found:
                    item = found
            rel = str(item.get("img_rel") or item.get("thumb_rel") or "")
            local_jpg = ""
            if rel and self.pose_gallery:
                try:
                    local_jpg = str(self.pose_gallery.ensure_jpeg_for_muse(rel))
                except Exception:  # noqa: BLE001
                    local_jpg = ""
            resolved_poses.append({**item, "local_jpg": local_jpg})

        variants: list[dict] = []
        for idx in range(count):
            card_num = idx + 1
            v_lvl = viv_cycle[idx % len(viv_cycle)]
            manual_tiles = tile_pairs[idx % len(tile_pairs)] if (tile_pairs and idx > 0) else []
            pick_mode = "manual" if manual_tiles else "auto"
            tile_labels = [
                next((t.get("label", "") for t in tiles if t.get("id") == tid), "")
                for tid in manual_tiles
            ]
            c_ref = resolved_costumes[idx % len(resolved_costumes)] if resolved_costumes else None
            p_ref = resolved_poses[idx % len(resolved_poses)] if resolved_poses else None

            if mode != "similar_type":
                # 爆款复刻模式：默认纯净换脸（绝不强加动作/表情冲突覆盖）
                if face_only:
                    tags = ["纯净换脸", "保留原片服化道", viv_zh.get(v_lvl, "松弛活人感")]
                    if any(tile_labels):
                        tags.append(" + ".join(x for x in tile_labels if x))
                    variants.append(
                        {
                            "title": f"抽卡 #{card_num} · 纯净换脸 ({viv_zh.get(v_lvl, '自然')})",
                            "summary_tags": tags,
                            "face_only": True,
                            "vivacity_level": v_lvl,
                            "natural_vivacity": natural_vivacity,
                            "expression_pick_mode": pick_mode,
                            "selected_tile_ids": manual_tiles,
                            "outfit": "",
                            "outfit_label": "纯净换脸（保留原片服化道）",
                            "background": "",
                            "makeup": "",
                            "expression": "",
                            "expression_label": "",
                            "action": "",
                            "action_label": "",
                            "choreography_note": idea,
                            "duration": duration,
                            "aspect_ratio": aspect_ratio,
                        }
                    )
                else:
                    # 复刻模式开启了可选防查重换装/换背景
                    o = _pick(outfits, idx)
                    b = _pick(bgs, idx)
                    m = _pick(makeups, idx)
                    o_txt = (c_ref.get("prompt_hint") if c_ref else "") or str(overrides.get("outfit") or "").strip() or o.get("prompt", "")
                    o_lbl = (str(c_ref.get("title") or "")[:16] if c_ref else "") or str(overrides.get("outfit_label") or "").strip() or o.get("tag") or o.get("name", "")[:14]
                    b_txt = str(overrides.get("background") or "").strip() or b.get("prompt", "")
                    b_lbl = str(overrides.get("background_label") or "").strip() or b.get("tag") or b.get("name", "")[:12]
                    m_txt = str(overrides.get("makeup") or "").strip() or m.get("prompt", "")
                    variants.append(
                        {
                            "title": f"抽卡 #{card_num} · 防查重换装 ({o_lbl} · {b_lbl})",
                            "summary_tags": ["动作复刻", o_lbl, b_lbl, viv_zh.get(v_lvl, "松弛活人感")],
                            "face_only": False,
                            "vivacity_level": v_lvl,
                            "natural_vivacity": natural_vivacity,
                            "expression_pick_mode": pick_mode,
                            "selected_tile_ids": manual_tiles,
                            "outfit": o_txt,
                            "outfit_label": o_lbl,
                            "background": b_txt,
                            "makeup": m_txt,
                            "expression": "",
                            "expression_label": "",
                            "action": "",
                            "action_label": "",
                            "costume_ref_path": c_ref.get("local_jpg", "") if c_ref else "",
                            "costume_ref_label": c_ref.get("title", "") if c_ref else "",
                            "costume_thumb_url": c_ref.get("thumb_url", "") if c_ref else "",
                            "pose_ref_path": "",
                            "pose_ref_label": "",
                            "pose_thumb_url": "",
                            "choreography_note": idea,
                            "duration": duration,
                            "aspect_ratio": aspect_ratio,
                        }
                    )
            else:
                # 同类爆款二创：每张卡自动生成一套差异化的五维原创方案（优先融合选中的图库服装图 & 姿势参考图）
                o = _pick(outfits, idx)
                b = _pick(bgs, idx)
                m = _pick(makeups, idx)
                e1 = _pick(exprs, idx * 2)
                e2 = _pick(exprs, idx * 2 + 1)
                a1 = _pick(actions, idx * 2)
                a2 = _pick(actions, idx * 2 + 1)

                o_txt = (c_ref.get("prompt_hint") if c_ref else "") or str(overrides.get("outfit") or "").strip() or o.get("prompt", "")
                o_lbl = (str(c_ref.get("title") or "")[:14] if c_ref else "") or str(overrides.get("outfit_label") or "").strip() or o.get("tag") or o.get("name", "")[:14]
                b_txt = str(overrides.get("background") or "").strip() or b.get("prompt", "")
                b_lbl = str(overrides.get("background_label") or "").strip() or b.get("tag") or b.get("name", "")[:12]
                m_txt = str(overrides.get("makeup") or "").strip() or m.get("prompt", "")

                e_txt = str(overrides.get("expression") or "").strip() or " ".join(
                    x for x in (e1.get("prompt", ""), e2.get("prompt", "")) if x
                )
                e_lbl = str(overrides.get("expression_label") or "").strip() or " + ".join(
                    x for x in (e1.get("tag") or e1.get("name", "")[:8], e2.get("tag") or e2.get("name", "")[:8]) if x
                )
                a_txt = str(overrides.get("action") or "").strip() or " ".join(
                    x for x in (a1.get("prompt", ""), a2.get("prompt", "")) if x
                )
                a_lbl = str(overrides.get("action_label") or "").strip() or " + ".join(
                    x for x in (a1.get("tag") or a1.get("name", "")[:8], a2.get("tag") or a2.get("name", "")[:8]) if x
                )
                pose_lbl = str(p_ref.get("title") or "")[:14] if p_ref else ""

                variants.append(
                    {
                        "title": f"抽卡 #{card_num} · {o_lbl} · {pose_lbl or b_lbl}",
                        "summary_tags": [x for x in (o_lbl, b_lbl, pose_lbl, e_lbl, a_lbl) if x][:4],
                        "face_only": False,
                        "vivacity_level": v_lvl,
                        "natural_vivacity": natural_vivacity,
                        "expression_pick_mode": "auto",
                        "selected_tile_ids": [],
                        "outfit": o_txt,
                        "outfit_label": o_lbl,
                        "background": b_txt,
                        "makeup": m_txt,
                        "expression": e_txt,
                        "expression_label": e_lbl,
                        "action": a_txt,
                        "action_label": a_lbl,
                        "costume_ref_path": c_ref.get("local_jpg", "") if c_ref else "",
                        "costume_ref_label": c_ref.get("title", "") if c_ref else "",
                        "costume_thumb_url": c_ref.get("thumb_url", "") if c_ref else "",
                        "pose_ref_path": p_ref.get("local_jpg", "") if p_ref else "",
                        "pose_ref_label": p_ref.get("title", "") if p_ref else "",
                        "pose_thumb_url": p_ref.get("thumb_url", "") if p_ref else "",
                        "choreography_note": idea,
                        "duration": duration,
                        "aspect_ratio": aspect_ratio,
                    }
                )
        return variants

    def _build_card_graph(
        self,
        *,
        mode: str,
        character: dict,
        candidate_id: str,
        douyin_url: str,
        variant: dict,
        engine_mode: str = "cli",
        dry_run: bool = False,
        manual_prompt: str = "",
    ) -> tuple[list[dict], list[dict]]:
        """自动组装零拖拽幕后 DAG（含强制本地模型 QA，停在封装前供用户抽卡选定）。"""
        has_source = bool(candidate_id or douyin_url)
        nodes: list[dict] = []
        edges: list[dict] = []

        if has_source:
            nodes.append(
                {
                    "id": "n_source",
                    "type": "viral_source",
                    "position": {"x": 60, "y": 60},
                    "data": {
                        "label": "爆款视频源",
                        "candidate_id": candidate_id,
                        "douyin_url": douyin_url,
                        "fps": 2.0,
                    },
                }
            )

        nodes.append(
            {
                "id": "n_face",
                "type": "character_model",
                "position": {"x": 60, "y": 290},
                "data": {
                    "label": "基础人模锁定",
                    "character_id": character["id"],
                    "layout_type": character.get("layout_type") or "single_portrait",
                    "identity_desc_override": "",
                    "use_expression_pack": bool(character.get("expression_tiles")),
                    "expression_pick_mode": variant.get("expression_pick_mode") or "auto",
                    "selected_tile_ids": variant.get("selected_tile_ids") or [],
                    "max_expression_refs": 2,
                    "natural_vivacity": bool(variant.get("natural_vivacity", True)),
                    "vivacity_level": variant.get("vivacity_level") or "natural",
                },
            }
        )

        nodes.append(
            {
                "id": "n_style",
                "type": "style_transform",
                "position": {"x": 60, "y": 520},
                "data": {
                    "label": "复刻与创作策略",
                    "generation_mode": mode,
                    "face_only": bool(variant.get("face_only", mode != "similar_type")),
                    "outfit": variant.get("outfit") or "",
                    "outfit_label": variant.get("outfit_label") or "",
                    "background": variant.get("background") or "",
                    "makeup": variant.get("makeup") or "",
                    "expression": variant.get("expression") or "",
                    "expression_label": variant.get("expression_label") or "",
                    "action": variant.get("action") or "",
                    "action_label": variant.get("action_label") or "",
                    "costume_ref_path": variant.get("costume_ref_path") or "",
                    "costume_ref_label": variant.get("costume_ref_label") or "",
                    "pose_ref_path": variant.get("pose_ref_path") or "",
                    "pose_ref_label": variant.get("pose_ref_label") or "",
                    "choreography_note": variant.get("choreography_note") or "",
                    "duration": int(variant.get("duration") or 10),
                    "aspect_ratio": variant.get("aspect_ratio") or "9:16",
                },
            }
        )

        nodes.append(
            {
                "id": "n_prompt",
                "type": "cli_prompt",
                "position": {"x": 420, "y": 280},
                "data": {
                    "label": "本地 CLI 写词与预检",
                    "generation_mode": mode,
                    "engine": "manual" if manual_prompt else (engine_mode or "cli"),
                    "cli_provider": "agy",
                    "manual_prompt": manual_prompt,
                    "enforce_preflight": True,
                },
            }
        )

        nodes.append(
            {
                "id": "n_muse",
                "type": "muse_generate",
                "position": {"x": 780, "y": 280},
                "data": {
                    "label": "Omni Flash 1.2 生成" if variant.get("video_model") == OMNI else "Muse Video 2.0 生成",
                    "video_model": variant.get("video_model", "muse-video-2.0"),
                    "video_resolution": variant.get("video_resolution", "720p"),
                    "generation_mode": mode,
                    "duration": int(variant.get("duration") or 10),
                    "aspect_ratio": variant.get("aspect_ratio") or "9:16",
                    "poll_interval": 8,
                    "max_wait": 700,
                    "auto_cloud_recover": variant.get("video_model") != OMNI,
                    "dry_run": bool(dry_run),
                },
            }
        )

        nodes.append(
            {
                "id": "n_qa",
                "type": "local_model_qa",
                "position": {"x": 1140, "y": 280},
                "data": {
                    "label": "本地模型强制验收 QA",
                    "cli_provider": "agy",
                    "fps": 2.0,
                    "auto_retry_on_fail": 0,
                    "record_pitfall_on_fail": True,
                    "strict_all_6_gates": True,
                },
            }
        )

        # 连线
        if has_source:
            edges.append({"id": "e_src_prompt", "source": "n_source", "sourceHandle": "video", "target": "n_prompt", "targetHandle": "video"})
            edges.append({"id": "e_src_qa", "source": "n_source", "sourceHandle": "video", "target": "n_qa", "targetHandle": "video"})
            if mode != "similar_type":
                edges.append({"id": "e_src_muse", "source": "n_source", "sourceHandle": "video", "target": "n_muse", "targetHandle": "video"})

        edges.extend(
            [
                {"id": "e_face_prompt", "source": "n_face", "sourceHandle": "face", "target": "n_prompt", "targetHandle": "face"},
                {"id": "e_style_prompt", "source": "n_style", "sourceHandle": "style", "target": "n_prompt", "targetHandle": "style"},
                {"id": "e_face_muse", "source": "n_face", "sourceHandle": "face", "target": "n_muse", "targetHandle": "face"},
                {"id": "e_prompt_muse", "source": "n_prompt", "sourceHandle": "prompt", "target": "n_muse", "targetHandle": "prompt"},
                {"id": "e_muse_qa", "source": "n_muse", "sourceHandle": "raw_video", "target": "n_qa", "targetHandle": "raw_video"},
                {"id": "e_face_qa", "source": "n_face", "sourceHandle": "face", "target": "n_qa", "targetHandle": "face"},
                {"id": "e_prompt_qa", "source": "n_prompt", "sourceHandle": "prompt", "target": "n_qa", "targetHandle": "prompt"},
            ]
        )
        return nodes, edges

    def start_batch(self, body: dict) -> dict:
        """创建并启动一个全流程自动抽卡批次。"""
        mode = "similar_type" if str(body.get("mode") or body.get("generation_mode") or "") == "similar_type" else "exact_replica"
        face_only = bool(body.get("face_only", True)) if mode != "similar_type" else False
        count = max(1, min(4, int(body.get("count") or 2)))

        chars = self.list_characters()
        cid = str(body.get("character_id") or "default_base_face").strip()
        char = next((c for c in chars if c["id"] == cid), None) or (chars[0] if chars else None)
        if not char:
            raise ValueError("未找到可用的基础人模，请先上传人模图片。")

        candidate_id = str(body.get("candidate_id") or "").strip()
        douyin_url = str(body.get("douyin_url") or "").strip()
        idea = str(body.get("idea") or "").strip()

        if mode == "exact_replica" and not candidate_id and not douyin_url:
            raise ValueError("爆款复刻模式需要提供参考视频：请选择爆款库视频、粘贴抖音分享链接或上传本地 MP4。")
        if mode == "similar_type" and not candidate_id and not douyin_url and not idea:
            idea = "清纯甜美风格的高转化抖音手势舞，开头两秒自然甜笑加眨眼钩子留人，节奏轻快有活力"

        # 读取候选视频标题与默认时长
        st = self.load_state()
        cand = next((c for c in st.get("candidates", []) if c.get("id") == candidate_id), None) if candidate_id else None
        source_title = (
            (cand.get("title") or cand.get("url") or "爆款参考视频")
            if cand
            else (douyin_url[:48] if douyin_url else (idea[:32] or "同类爆款原创"))
        )
        default_dur = round(float(cand.get("duration") or 10)) if cand else 10
        duration = max(4, min(30, int(body.get("duration") or default_dur)))
        aspect_ratio = str(body.get("aspect_ratio") or "9:16")
        natural_vivacity = bool(body.get("natural_vivacity", True))
        vivacity_level = str(body.get("vivacity_level") or "natural")
        dry_run = bool(body.get("dry_run", False))
        prompt_engine = str(body.get("prompt_engine") or "cli").strip().lower()
        overrides = body.get("overrides") if isinstance(body.get("overrides"), dict) else {}
        costume_refs = body.get("costume_refs") if isinstance(body.get("costume_refs"), list) else []
        pose_refs = body.get("pose_refs") if isinstance(body.get("pose_refs"), list) else []
        if costume_refs and mode != "similar_type":
            # 如果用户在复刻模式显式指定了服装参考图，自动放开 face_only 以便换上所选服装
            face_only = False

        variants = self._build_card_variants(
            mode=mode,
            face_only=face_only,
            count=count,
            char=char,
            idea=idea,
            duration=duration,
            aspect_ratio=aspect_ratio,
            overrides=overrides,
            vivacity_level=vivacity_level,
            natural_vivacity=natural_vivacity,
            costume_refs=costume_refs,
            pose_refs=pose_refs,
        )

        options = video_options(body, duration, aspect_ratio)
        batch_id = f"gacha_{uuid.uuid4().hex[:8]}"
        now = _now_iso()
        cards = []
        for idx, var in enumerate(variants, start=1):
            var.update(options)
            nodes, edges = self._build_card_graph(
                mode=mode,
                character=char,
                candidate_id=candidate_id,
                douyin_url=douyin_url,
                variant=var,
                engine_mode=prompt_engine,
                dry_run=dry_run,
            )
            cards.append(
                {
                    "id": f"card_{idx}",
                    "index": idx,
                    "title": var["title"],
                    "summary_tags": var["summary_tags"],
                    "variant": var,
                    "nodes": nodes,
                    "edges": edges,
                    "run_id": "",
                    "status": "queued",
                    "stage_label": "排队等待自动执行",
                    "prompt": "",
                    "type_breakdown_zh": "",
                    "choreography_zh": "",
                    "raw_video": "",
                    "raw_video_url": "",
                    "qa_sheet": "",
                    "qa_sheet_url": "",
                    "qa": None,
                    "verification": None,
                    "selected": False,
                    "final_video": "",
                    "final_video_url": "",
                    "asset_id": "",
                    "logs": [],
                    "error": "",
                    "updated_at": now,
                }
            )

        batch = {
            "id": batch_id,
            **options,
            "mode": mode,
            "face_only": face_only,
            "character_id": char["id"],
            "character_name": char["name"],
            "character_preview_url": char.get("preview_url") or self.path_to_web_url(char["path"]),
            "candidate_id": candidate_id,
            "douyin_url": douyin_url,
            "source_title": source_title,
            "idea": idea,
            "count": count,
            "duration": duration,
            "aspect_ratio": aspect_ratio,
            "dry_run": dry_run,
            "status": "running",
            "error": "",
            "cards": cards,
            "created_at": now,
            "updated_at": now,
        }

        with self._lock:
            batches = self._load_batches()
            batches.insert(0, batch)
            self._save_batches(batches)
            self._cancel_flags[batch_id] = threading.Event()

        threading.Thread(
            target=self._run_batch_thread,
            args=(batch_id,),
            daemon=True,
            name=f"gacha-{batch_id}",
        ).start()
        return batch

    def _execute_single_card(self, batch_id: str, card_id: str, *, manual_prompt: str = "") -> None:
        batch = self.get_batch(batch_id)
        if not batch:
            return
        card = next((c for c in batch.get("cards") or [] if c.get("id") == card_id), None)
        if not card:
            return

        nodes = json.loads(json.dumps(card["nodes"]))
        edges = json.loads(json.dumps(card["edges"]))
        if manual_prompt:
            for n in nodes:
                if n.get("type") == "cli_prompt":
                    n["data"]["engine"] = "manual"
                    n["data"]["manual_prompt"] = manual_prompt

        dry_run = bool(batch.get("dry_run"))
        target_nid = "n_muse" if dry_run else "n_qa"
        engine = self.get_workflow_engine()
        run = engine.start_run(
            workflow_id=batch_id,
            workflow_name=f"[自动抽卡] {card['title']}",
            nodes=nodes,
            edges=edges,
            target_node_id=target_nid,
        )
        run_id = run["id"]

        self._mutate_card(
            batch_id,
            card_id,
            lambda c: c.update(
                {
                    "run_id": run_id,
                    "status": "downloading" if any(n["id"] == "n_source" for n in nodes) else "writing_prompt",
                    "stage_label": "自动解析素材并启动流水线...",
                    "error": "",
                }
            ),
        )

        # 轮询 WorkflowEngine 运行状态并同步到抽卡卡片
        ev = self._cancel_flags.get(batch_id)
        while True:
            if ev and ev.is_set():
                try:
                    engine.cancel_run(run_id)
                except Exception:  # noqa: BLE001
                    pass
                self._mutate_card(batch_id, card_id, lambda c: c.update({"status": "cancelled", "stage_label": "已取消"}))
                return

            cur_run = engine.get_run(run_id)
            if not cur_run:
                break
            ns = cur_run.get("node_states") or {}
            src_st = (ns.get("n_source") or {}).get("status")
            pr_st = (ns.get("n_prompt") or {}).get("status")
            mu_st = (ns.get("n_muse") or {}).get("status")
            qa_st = (ns.get("n_qa") or {}).get("status")

            stage_status = "writing_prompt"
            stage_label = "本地 CLI 分析写词与预检中..."
            if src_st == "running":
                stage_status = "downloading"
                stage_label = "正在解析下载无水印参考视频与抽帧..."
            elif pr_st == "running":
                stage_status = "writing_prompt"
                stage_label = "本地 CLI 视觉写词与避坑预检中..."
            elif mu_st == "running":
                stage_status = "generating_video"
                stage_label = "正在生成视频，请留意对应平台的提示..."
            elif qa_st in ("running", "retrying"):
                stage_status = "qa_reviewing"
                stage_label = "本地模型强制逐帧 QA-1..QA-6 验收中..."

            pr_out = (ns.get("n_prompt") or {}).get("output") or {}
            mu_out = (ns.get("n_muse") or {}).get("output") or {}
            qa_out = (ns.get("n_qa") or {}).get("output") or cur_run.get("qa_report") or {}
            recent_logs = [f"[{l.get('time', '')[11:19]}] {l.get('text', '')}" for l in (cur_run.get("logs") or [])[-24:]]

            # 如果第一张卡解析出了新的 candidate_id，回写到批次与后续卡片复用（避免重复下载抖音链接）
            src_out = (ns.get("n_source") or {}).get("output") or {}
            if src_out.get("candidate_id"):
                resolved_cid = str(src_out["candidate_id"])
                resolved_title = str(src_out.get("title") or "")

                def _share_source(b: dict) -> None:
                    if not b.get("candidate_id"):
                        b["candidate_id"] = resolved_cid
                    if resolved_title and b.get("source_title", "").startswith("http"):
                        b["source_title"] = resolved_title
                    for other in b.get("cards") or []:
                        if other.get("status") == "queued":
                            for nd in other.get("nodes") or []:
                                if nd.get("type") == "viral_source":
                                    nd["data"]["candidate_id"] = resolved_cid
                                    nd["data"]["douyin_url"] = ""

                self._mutate_batch(batch_id, _share_source)

            def _sync_progress(c: dict) -> None:
                c["logs"] = recent_logs
                if pr_out.get("prompt"):
                    c["prompt"] = pr_out["prompt"]
                    c["type_breakdown_zh"] = pr_out.get("type_breakdown_zh") or ""
                    c["choreography_zh"] = pr_out.get("choreography_zh") or ""
                if mu_out.get("raw_video"):
                    c["raw_video"] = mu_out["raw_video"]
                    c["raw_video_url"] = mu_out.get("raw_video_url") or self.path_to_web_url(mu_out["raw_video"])
                if qa_out.get("qa_sheet"):
                    c["qa_sheet"] = qa_out["qa_sheet"]
                    c["qa_sheet_url"] = qa_out.get("qa_sheet_url") or self.path_to_web_url(qa_out["qa_sheet"])
                if cur_run.get("status") == "running":
                    c["status"] = stage_status
                    c["stage_label"] = stage_label

            self._mutate_card(batch_id, card_id, _sync_progress)

            if cur_run.get("status") in ("completed", "failed", "cancelled"):
                final_run_status = cur_run.get("status")

                def _finalize(c: dict) -> None:
                    if dry_run and final_run_status == "completed":
                        c["status"] = "dry_run_ok"
                        c["stage_label"] = "演练通过（已验证全自动写词与多卡方案）"
                        return
                    if final_run_status == "cancelled":
                        c["status"] = "cancelled"
                        c["stage_label"] = "已取消"
                        return
                    if qa_out and qa_out.get("passed") is True and (qa_out.get("verification") or {}).get("verified_by_local_model") is True:
                        c["status"] = "passed"
                        c["stage_label"] = "本地模型 6 关全 PASS · 待您选定"
                        c["qa"] = qa_out.get("qa")
                        c["verification"] = qa_out.get("verification")
                        c["raw_video"] = qa_out.get("raw_video") or c.get("raw_video", "")
                        c["raw_video_url"] = qa_out.get("raw_video_url") or c.get("raw_video_url", "")
                        c["qa_sheet"] = qa_out.get("qa_sheet") or c.get("qa_sheet", "")
                        c["qa_sheet_url"] = qa_out.get("qa_sheet_url") or c.get("qa_sheet_url", "")
                        c["error"] = ""
                    elif qa_out and qa_out.get("qa"):
                        c["status"] = "qa_failed"
                        failed_gates = ", ".join((qa_out.get("qa") or {}).get("failed_gates") or []) or "未通过"
                        c["stage_label"] = f"本地模型 QA 拦截（{failed_gates}）"
                        c["qa"] = qa_out.get("qa")
                        c["verification"] = None
                        c["error"] = cur_run.get("error") or (qa_out.get("qa") or {}).get("summary_zh") or "未通过本地模型验收"
                    else:
                        c["status"] = "failed"
                        c["stage_label"] = "生成失败"
                        c["error"] = cur_run.get("error") or "执行失败"

                self._mutate_card(batch_id, card_id, _finalize)
                return

            time.sleep(1.2)

    def _recompute_batch_status(self, batch_id: str) -> None:
        def _upd(b: dict) -> None:
            cards = b.get("cards") or []
            statuses = [c.get("status") for c in cards]
            if any(s in ("queued", "downloading", "writing_prompt", "generating_video", "qa_reviewing") for s in statuses):
                b["status"] = "running"
            elif all(s == "cancelled" for s in statuses):
                b["status"] = "cancelled"
            elif any(s in ("passed", "dry_run_ok") for s in statuses):
                b["status"] = "completed"
            else:
                b["status"] = "failed"

        self._mutate_batch(batch_id, _upd)

    def _run_batch_thread(self, batch_id: str) -> None:
        try:
            batch = self.get_batch(batch_id)
            if not batch:
                return
            card_ids = [c["id"] for c in (batch.get("cards") or [])]
            ev = self._cancel_flags.get(batch_id)
            for cid in card_ids:
                if ev and ev.is_set():
                    self._mutate_card(batch_id, cid, lambda c: c.update({"status": "cancelled", "stage_label": "已取消"}))
                    continue
                try:
                    self._execute_single_card(batch_id, cid)
                except Exception as exc:  # noqa: BLE001
                    self._mutate_card(
                        batch_id,
                        cid,
                        lambda c, msg=str(exc): c.update({"status": "failed", "stage_label": "执行异常", "error": msg}),
                    )
        finally:
            self._recompute_batch_status(batch_id)

    def redraw_card(self, batch_id: str, card_id: str) -> dict:
        """单独重抽某一张卡（若上次被本地模型 QA 拦截且有修正提示词，自动带入修正提示词自纠重绘）。"""
        batch = self.get_batch(batch_id)
        if not batch:
            raise ValueError("抽卡批次不存在")
        card = next((c for c in batch.get("cards") or [] if c.get("id") == card_id), None)
        if not card:
            raise ValueError("抽卡卡片不存在")
        if card.get("status") in ("downloading", "writing_prompt", "generating_video", "qa_reviewing"):
            raise ValueError("该抽卡正在运行中，请稍候")

        revised = str(((card.get("qa") or {}).get("revised_prompt")) or "").strip()
        with self._lock:
            self._cancel_flags[batch_id] = threading.Event()
        self._mutate_batch(batch_id, lambda b: b.__setitem__("status", "running"))
        self._mutate_card(
            batch_id,
            card_id,
            lambda c: c.update(
                {
                    "status": "queued",
                    "stage_label": "正在按模型修正建议重抽..." if revised else "正在重新抽卡...",
                    "error": "",
                    "selected": False,
                    "final_video": "",
                    "final_video_url": "",
                    "asset_id": "",
                }
            ),
        )

        def _worker() -> None:
            try:
                self._execute_single_card(batch_id, card_id, manual_prompt=revised)
            except Exception as exc:  # noqa: BLE001
                self._mutate_card(
                    batch_id,
                    card_id,
                    lambda c, msg=str(exc): c.update({"status": "failed", "stage_label": "重抽异常", "error": msg}),
                )
            finally:
                self._recompute_batch_status(batch_id)

        threading.Thread(target=_worker, daemon=True, name=f"redraw-{batch_id}-{card_id}").start()
        return self.get_batch(batch_id) or batch

    def select_card(self, batch_id: str, card_id: str, camera_opts: dict | None = None) -> dict:
        """用户从本地模型验收通过的抽卡中选定满意成片 -> 校验防伪凭证 -> 写入 iPhone 18 Pro 元数据入成品库。"""
        batch = self.get_batch(batch_id)
        if not batch:
            raise ValueError("抽卡批次不存在")
        card = next((c for c in batch.get("cards") or [] if c.get("id") == card_id), None)
        if not card:
            raise ValueError("抽卡卡片不存在")

        ver = card.get("verification") if isinstance(card.get("verification"), dict) else {}
        qa = card.get("qa") if isinstance(card.get("qa"), dict) else {}
        if not (card.get("status") == "passed" and ver.get("verified_by_local_model") is True and qa.get("all_gates_passed") is True):
            raise PermissionError(
                "安全策略拦截：该抽卡尚未通过本地模型 6 关强制 QA 验收，禁止人工绕过直接入库！请点击「重抽此卡」直至模型 6/6 PASS。"
            )

        raw_path = Path(str(card.get("raw_video") or ""))
        qa_sheet_path = Path(str(card.get("qa_sheet") or ""))
        if not raw_path.exists() or not qa_sheet_path.exists():
            raise ValueError("成片文件或验收拼图不存在，无法封装。")
        if ver.get("raw_video_sha256") and compute_file_sha256(raw_path) != ver["raw_video_sha256"]:
            raise PermissionError("安全策略拦截：视频文件 SHA-256 指纹与本地模型验收记录不一致！")
        if ver.get("qa_sheet_sha256") and compute_file_sha256(qa_sheet_path) != ver["qa_sheet_sha256"]:
            raise PermissionError("安全策略拦截：验收拼图 SHA-256 指纹与本地模型验收记录不一致！")

        cam = camera_opts or {}
        prefix = "similar" if batch.get("mode") == "similar_type" else "replica"
        ts_tag = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
        final_out = self.outputs_dir / f"{prefix}_{batch_id}_{card_id}_{ts_tag}_iphone18pro.mp4"
        tags = inject_iphone18pro_metadata(
            raw_path,
            final_out,
            ios_version=str(cam.get("ios_version") or "iOS 20.2"),
            aperture=str(cam.get("aperture") or "f/1.78"),
            shutter=str(cam.get("shutter") or "1/60 s"),
            iso=int(cam.get("iso") or 125),
            focal_length=str(cam.get("focal_length") or "6.765 mm"),
            focal_35mm=str(cam.get("focal_35mm") or "24 mm"),
            exposure_bias=str(cam.get("exposure_bias") or "0.0 EV"),
            white_balance=str(cam.get("white_balance") or "Auto"),
        )
        qa_model = ver.get("model") or "local-cli"
        outfit_lbl = str((card.get("variant") or {}).get("outfit_label") or card.get("title") or "抽卡精选")
        rec = register_asset(
            self.outputs_dir,
            final_out,
            role="output",
            outfit=outfit_lbl,
            source_ref=str(batch.get("source_title") or ""),
            notes=f"人模:{batch.get('character_name', '-')} | 自动抽卡精选({card['title']}) | 本地模型({qa_model}) 6/6 PASS",
        )
        final_url = self.path_to_web_url(str(final_out))

        self._mutate_card(
            batch_id,
            card_id,
            lambda c: c.update(
                {
                    "selected": True,
                    "final_video": str(final_out),
                    "final_video_url": final_url,
                    "asset_id": rec["id"],
                }
            ),
        )
        return {
            "ok": True,
            "batch": self.get_batch(batch_id),
            "asset": rec,
            "tags": tags,
            "final_video": str(final_out),
            "final_video_url": final_url,
        }
