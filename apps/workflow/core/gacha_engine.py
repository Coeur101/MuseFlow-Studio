# -*- coding: utf-8 -*-
"""全流程自动抽卡引擎（零拖拽：选人模 + 选复刻/二创想法 -> 自动写词、生成、本地模型 6 关验收 -> 抽卡选片封装入库）。"""

from __future__ import annotations

import copy
import datetime
import json
import re
import threading
import time
import uuid
from pathlib import Path
from typing import Callable

from .gemini_cli import compute_file_sha256, detect_cli_kind, get_default_prompt_templates
from .muse_client import OMNI, video_options
from .pose_gallery import PoseGalleryStore
from .preset_store import PresetStore
from .video_ops import inject_iphone18pro_metadata, register_asset, strip_c2pa_from_mp4
from .workflow_engine import WorkflowEngine

MAX_STORED_BATCHES = 40

NODE_TYPE_ORDER = [
    "viral_source",
    "muse_cloud_source",
    "character_model",
    "style_transform",
    "cli_prompt",
    "muse_generate",
    "local_model_qa",
    "metadata_package",
]

NODE_TYPE_SHORT_ZH = {
    "viral_source": "爆款视频源",
    "muse_cloud_source": "云端素材源",
    "character_model": "人模锁定",
    "style_transform": "复刻与创作策略",
    "cli_prompt": "本地CLI写词",
    "muse_generate": "Muse生成",
    "local_model_qa": "本地模型6关QA",
    "metadata_package": "iPhone封装入库",
}


def _find_node(nodes: list[dict], node_type: str) -> dict | None:
    return next((n for n in (nodes or []) if n.get("type") == node_type), None)


def _summarize_workflow_nodes(nodes: list[dict]) -> list[str]:
    ordered = sorted(
        (n for n in (nodes or []) if isinstance(n, dict)),
        key=lambda n: (
            NODE_TYPE_ORDER.index(n.get("type")) if n.get("type") in NODE_TYPE_ORDER else 99,
            (n.get("position") or {}).get("x", 0),
        ),
    )
    labels: list[str] = []
    for n in ordered:
        lbl = str((n.get("data") or {}).get("label") or "").strip()
        short = NODE_TYPE_SHORT_ZH.get(str(n.get("type") or ""), "")
        labels.append(lbl or short or str(n.get("type") or "节点"))
    return labels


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
        plugins=None,
        expression_motions=None,
        get_workflow_engine_fn: Callable[[], WorkflowEngine],
        list_characters_fn: Callable[[], list[dict]],
        load_state_fn: Callable[[], dict],
        load_settings_fn: Callable[[], dict] | None = None,
        path_to_web_url_fn: Callable[[str], str],
    ) -> None:
        self.data_dir = data_dir
        self.outputs_dir = outputs_dir
        self.presets = presets
        self.pose_gallery = pose_gallery
        self.plugins = plugins
        self.expression_motions = expression_motions
        self.get_workflow_engine = get_workflow_engine_fn
        self.list_characters = list_characters_fn
        self.load_state = load_state_fn
        self.load_settings = load_settings_fn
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
        candidate_id: str = "",
    ) -> list[dict]:
        """按模式为每张抽卡自动规划差异化配方（优先贴合已选参考视频，不让旧视频预设劫持其他选题）。"""
        def _eligible_preset(item: dict) -> bool:
            if (item.get("verification") or {}).get("status") == "failed":
                return False
            src_type = str(item.get("source_type") or item.get("source") or "")
            src_cid = str(item.get("source_candidate_id") or "").strip()
            # 从其他爆款视频提取的专属服化道（如圣诞兔女郎）绝不跨视频自动套用到无关选题，除非用户文案明确点名
            if src_type == "douyin_viral" and src_cid and src_cid != candidate_id:
                explicitly_named = any(item.get(k) and str(item[k]) in idea for k in ("name", "tag"))
                if not explicitly_named:
                    return False
            return True

        bundle = {kind: [item for item in rows if _eligible_preset(item)]
                  for kind, rows in self.presets.get_style_presets().items()
                  if kind in ("outfits", "backgrounds", "makeups", "expressions", "actions")}
        # 仅按当前视频匹配度与文本相关度排序，避免单一旧验证条目霸占全部推荐
        def relevance(item: dict) -> tuple[bool, bool, bool]:
            same_video = bool(candidate_id and str(item.get("source_candidate_id") or "").strip() == candidate_id)
            matches = any(item.get(k) and item[k] in idea for k in ("name", "tag"))
            verified = (item.get("verification") or {}).get("status") == "passed"
            return same_video, matches, verified

        if mode == "similar_type":
            for rows in bundle.values():
                rows.sort(key=relevance, reverse=True)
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

        # 仅解析元数据与已缓存在本地的 JPEG（绝不阻塞对话建流 / 启动抽卡 HTTP 请求；未缓存图在后台抽卡线程中按需拉取）
        def _resolve_cached_jpg(rel: str) -> str:
            if not rel or not self.pose_gallery:
                return ""
            try:
                safe = re.sub(r"[^a-zA-Z0-9._-]+", "_", rel.strip("/"))
                cand = self.pose_gallery.muse_jpg_dir / f"{safe}.jpg"
                return str(cand) if cand.exists() and cand.stat().st_size > 100 else ""
            except Exception:  # noqa: BLE001
                return ""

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
            resolved_costumes.append({**item, "ref_rel": rel, "local_jpg": _resolve_cached_jpg(rel)})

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
            resolved_poses.append({**item, "ref_rel": rel, "local_jpg": _resolve_cached_jpg(rel)})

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

                    def _preset_src(item: dict) -> str:
                        st_val = str(item.get("source_type") or item.get("source") or "")
                        if st_val == "douyin_viral" or str(item.get("id") or "").startswith("viral_"):
                            return "viral_extract"
                        return "preset"

                    ov_o = str(overrides.get("outfit") or "").strip()
                    ov_b = str(overrides.get("background") or "").strip()
                    ov_m = str(overrides.get("makeup") or "").strip()
                    c_hint = str(c_ref.get("prompt_hint") or "").strip() if c_ref else ""

                    if c_ref and c_hint:
                        o_txt = c_hint
                        o_lbl = str(c_ref.get("title") or "")[:18] or "图库服装参考"
                        o_pid = ""
                        o_src = "gallery_ref"
                    elif ov_o:
                        o_txt = ov_o
                        o_lbl = str(overrides.get("outfit_label") or "").strip() or "自定义穿搭"
                        o_pid = str(overrides.get("outfit_preset_id") or "").strip()
                        o_src = str(overrides.get("outfit_source") or "").strip() or ("preset" if o_pid else "custom")
                    else:
                        o_txt = o.get("prompt", "")
                        o_lbl = o.get("name") or o.get("tag") or "内置穿搭"
                        o_pid = str(o.get("id") or "")
                        o_src = _preset_src(o)

                    if ov_b:
                        b_txt = ov_b
                        b_lbl = str(overrides.get("background_label") or "").strip() or "自定义背景"
                        b_pid = str(overrides.get("background_preset_id") or "").strip()
                        b_src = str(overrides.get("background_source") or "").strip() or ("preset" if b_pid else "custom")
                    else:
                        b_txt = b.get("prompt", "")
                        b_lbl = b.get("name") or b.get("tag") or "内置背景"
                        b_pid = str(b.get("id") or "")
                        b_src = _preset_src(b)

                    if ov_m:
                        m_txt = ov_m
                        m_lbl = str(overrides.get("makeup_label") or "").strip() or "自定义妆容"
                        m_pid = str(overrides.get("makeup_preset_id") or "").strip()
                        m_src = str(overrides.get("makeup_source") or "").strip() or ("preset" if m_pid else "custom")
                    else:
                        m_txt = m.get("prompt", "")
                        m_lbl = m.get("name") or m.get("tag") or "内置妆容"
                        m_pid = str(m.get("id") or "")
                        m_src = _preset_src(m)

                    short_o = o_lbl[:12]
                    short_b = b_lbl[:10]
                    variants.append(
                        {
                            "title": f"抽卡 #{card_num} · 防查重换装 ({short_o} · {short_b})",
                            "summary_tags": ["动作复刻", short_o, short_b, viv_zh.get(v_lvl, "松弛活人感")],
                            "face_only": False,
                            "vivacity_level": v_lvl,
                            "natural_vivacity": natural_vivacity,
                            "expression_pick_mode": pick_mode,
                            "selected_tile_ids": manual_tiles,
                            "outfit": o_txt,
                            "outfit_label": o_lbl,
                            "outfit_preset_id": o_pid,
                            "outfit_source": o_src,
                            "background": b_txt,
                            "background_label": b_lbl,
                            "background_preset_id": b_pid,
                            "background_source": b_src,
                            "makeup": m_txt,
                            "makeup_label": m_lbl,
                            "makeup_preset_id": m_pid,
                            "makeup_source": m_src,
                            "expression": "",
                            "expression_label": "",
                            "expression_preset_ids": [],
                            "expression_source": "",
                            "action": "",
                            "action_label": "",
                            "action_preset_ids": [],
                            "action_source": "",
                            "costume_ref_path": c_ref.get("local_jpg", "") if c_ref else "",
                            "costume_ref_rel": c_ref.get("ref_rel", "") if c_ref else "",
                            "costume_ref_label": c_ref.get("title", "") if c_ref else "",
                            "costume_thumb_url": c_ref.get("thumb_url", "") if c_ref else "",
                            "pose_ref_path": "",
                            "pose_ref_rel": "",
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

                def _preset_src_sim(item: dict) -> str:
                    st_val = str(item.get("source_type") or item.get("source") or "")
                    if st_val == "douyin_viral" or str(item.get("id") or "").startswith("viral_"):
                        return "viral_extract"
                    return "preset"

                ov_o = str(overrides.get("outfit") or "").strip()
                ov_b = str(overrides.get("background") or "").strip()
                ov_m = str(overrides.get("makeup") or "").strip()
                ov_e = str(overrides.get("expression") or "").strip()
                ov_a = str(overrides.get("action") or "").strip()
                c_hint = str(c_ref.get("prompt_hint") or "").strip() if c_ref else ""

                if c_ref and c_hint:
                    o_txt = c_hint
                    o_lbl = str(c_ref.get("title") or "")[:18] or "图库服装参考"
                    o_pid = ""
                    o_src = "gallery_ref"
                elif ov_o:
                    o_txt = ov_o
                    o_lbl = str(overrides.get("outfit_label") or "").strip() or "自定义穿搭"
                    o_pid = str(overrides.get("outfit_preset_id") or "").strip()
                    o_src = str(overrides.get("outfit_source") or "").strip() or ("preset" if o_pid else "custom")
                elif candidate_id:
                    o_txt = (
                        "Match the everyday wearable outfit silhouette, color harmony, and natural fabric drape "
                        "observed in the reference video (adapted naturally to @Image1's real proportions, zero logos/brands)."
                    )
                    o_lbl = "贴合原片实景穿搭"
                    o_pid = ""
                    o_src = "video_matched"
                else:
                    o_txt = o.get("prompt", "")
                    o_lbl = o.get("name") or o.get("tag") or "内置穿搭"
                    o_pid = str(o.get("id") or "")
                    o_src = _preset_src_sim(o)

                if ov_b:
                    b_txt = ov_b
                    b_lbl = str(overrides.get("background_label") or "").strip() or "自定义背景"
                    b_pid = str(overrides.get("background_preset_id") or "").strip()
                    b_src = str(overrides.get("background_source") or "").strip() or ("preset" if b_pid else "custom")
                elif candidate_id:
                    b_txt = (
                        "Match the authentic real-world environment type, camera distance, and natural everyday lighting "
                        "atmosphere observed in the reference video (subtle lived-in details, zero studio gloss, static background)."
                    )
                    b_lbl = "贴合原片实景氛围"
                    b_pid = ""
                    b_src = "video_matched"
                else:
                    b_txt = b.get("prompt", "")
                    b_lbl = b.get("name") or b.get("tag") or "内置背景"
                    b_pid = str(b.get("id") or "")
                    b_src = _preset_src_sim(b)

                if ov_m:
                    m_txt = ov_m
                    m_lbl = str(overrides.get("makeup_label") or "").strip() or "自定义妆容"
                    m_pid = str(overrides.get("makeup_preset_id") or "").strip()
                    m_src = str(overrides.get("makeup_source") or "").strip() or ("preset" if m_pid else "custom")
                elif candidate_id:
                    m_txt = (
                        "Keep @Image1's exact facial bone structure, natural hairstyle/bangs, and signature clean daily "
                        "makeup finish unchanged; harmonize skin lighting naturally with the scene."
                    )
                    m_lbl = "锁定人模原生妆发"
                    m_pid = ""
                    m_src = "video_matched"
                else:
                    m_txt = m.get("prompt", "")
                    m_lbl = m.get("name") or m.get("tag") or "内置妆容"
                    m_pid = str(m.get("id") or "")
                    m_src = _preset_src_sim(m)

                if ov_e:
                    e_txt = ov_e
                    e_lbl = str(overrides.get("expression_label") or "").strip() or "自定义表情"
                    e_pids = list(overrides.get("expression_preset_ids") or [])
                    e_src = str(overrides.get("expression_source") or "").strip() or ("preset" if e_pids else "custom")
                elif candidate_id:
                    e_txt = (
                        "Natural relaxed eye contact, spontaneous blinking, and gentle unforced smiles strictly matching "
                        "@Image1's authentic smile and teeth; end on a calm cover-worthy gaze without stiff waving."
                    )
                    e_lbl = "原片自然神态"
                    e_pids = []
                    e_src = "video_matched"
                else:
                    picked_e = [x for x in (e1, e2) if x and x.get("prompt")]
                    e_txt = " ".join(x.get("prompt", "") for x in picked_e)
                    e_lbl = " + ".join(x.get("tag") or x.get("name", "")[:8] for x in picked_e)
                    e_pids = [str(x.get("id") or "") for x in picked_e if x.get("id")]
                    e_src = "viral_extract" if any(_preset_src_sim(x) == "viral_extract" for x in picked_e) else "preset"

                if ov_a:
                    a_txt = ov_a
                    a_lbl = str(overrides.get("action_label") or "").strip() or "自定义动作"
                    a_pids = list(overrides.get("action_preset_ids") or [])
                    a_src = str(overrides.get("action_source") or "").strip() or ("preset" if a_pids else "custom")
                elif candidate_id:
                    a_txt = (
                        "Follow the sparse natural rhythm and core signature moves of the reference video (at most 1 clear "
                        "hand move per second, fluid human biomechanics, cover-worthy natural ending pause with NO waving goodbye)."
                    )
                    a_lbl = "原片稀疏节奏"
                    a_pids = []
                    a_src = "video_matched"
                else:
                    picked_a = [x for x in (a1, a2) if x and x.get("prompt")]
                    a_txt = " ".join(x.get("prompt", "") for x in picked_a)
                    a_lbl = " + ".join(x.get("tag") or x.get("name", "")[:8] for x in picked_a)
                    a_pids = [str(x.get("id") or "") for x in picked_a if x.get("id")]
                    a_src = "viral_extract" if any(_preset_src_sim(x) == "viral_extract" for x in picked_a) else "preset"

                pose_lbl = str(p_ref.get("title") or "")[:14] if p_ref else ""
                short_o = o_lbl[:12]
                short_b = b_lbl[:10]

                variants.append(
                    {
                        "title": f"抽卡 #{card_num} · {short_o} · {pose_lbl or short_b}",
                        "summary_tags": [x for x in (short_o, short_b, pose_lbl, e_lbl, a_lbl) if x][:4],
                        "face_only": False,
                        "vivacity_level": v_lvl,
                        "natural_vivacity": natural_vivacity,
                        "expression_pick_mode": "auto",
                        "selected_tile_ids": [],
                        "outfit": o_txt,
                        "outfit_label": o_lbl,
                        "outfit_preset_id": o_pid,
                        "outfit_source": o_src,
                        "background": b_txt,
                        "background_label": b_lbl,
                        "background_preset_id": b_pid,
                        "background_source": b_src,
                        "makeup": m_txt,
                        "makeup_label": m_lbl,
                        "makeup_preset_id": m_pid,
                        "makeup_source": m_src,
                        "expression": e_txt,
                        "expression_label": e_lbl,
                        "expression_preset_ids": e_pids,
                        "expression_source": e_src,
                        "action": a_txt,
                        "action_label": a_lbl,
                        "action_preset_ids": a_pids,
                        "action_source": a_src,
                        "costume_ref_path": c_ref.get("local_jpg", "") if c_ref else "",
                        "costume_ref_rel": c_ref.get("ref_rel", "") if c_ref else "",
                        "costume_ref_label": c_ref.get("title", "") if c_ref else "",
                        "costume_thumb_url": c_ref.get("thumb_url", "") if c_ref else "",
                        "pose_ref_path": p_ref.get("local_jpg", "") if p_ref else "",
                        "pose_ref_rel": p_ref.get("ref_rel", "") if p_ref else "",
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
        cli_provider: str = "agy",
        dry_run: bool = False,
        manual_prompt: str = "",
        include_package_node: bool = True,
    ) -> tuple[list[dict], list[dict]]:
        """组装完整可执行工作流 DAG（含人模锁、策略、CLI 写词、Muse 生成、本地模型 6 关 QA 与 iPhone 18 Pro 封装入库）。"""
        has_source = bool(candidate_id or douyin_url)
        face_only = bool(variant.get("face_only", mode != "similar_type"))
        tpls = get_default_prompt_templates()
        if mode == "similar_type":
            sys_tpl = tpls.get("similar_type", "")
        elif face_only:
            sys_tpl = tpls.get("exact_replica_face_only", tpls.get("exact_replica", ""))
        else:
            sys_tpl = tpls.get("exact_replica", "")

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
                    "label": "同类二创造型策略" if mode == "similar_type" else ("爆款复刻（纯净换脸）" if face_only else "爆款复刻（换装防查重）"),
                    "generation_mode": mode,
                    "face_only": face_only,
                    "outfit": variant.get("outfit") or "",
                    "outfit_label": variant.get("outfit_label") or "",
                    "outfit_preset_id": variant.get("outfit_preset_id") or "",
                    "outfit_source": variant.get("outfit_source") or "",
                    "background": variant.get("background") or "",
                    "background_label": variant.get("background_label") or "",
                    "background_preset_id": variant.get("background_preset_id") or "",
                    "background_source": variant.get("background_source") or "",
                    "makeup": variant.get("makeup") or "",
                    "makeup_label": variant.get("makeup_label") or "",
                    "makeup_preset_id": variant.get("makeup_preset_id") or "",
                    "makeup_source": variant.get("makeup_source") or "",
                    "expression": variant.get("expression") or "",
                    "expression_label": variant.get("expression_label") or "",
                    "expression_preset_ids": list(variant.get("expression_preset_ids") or []),
                    "expression_source": variant.get("expression_source") or "",
                    "action": variant.get("action") or "",
                    "action_label": variant.get("action_label") or "",
                    "action_preset_ids": list(variant.get("action_preset_ids") or []),
                    "action_source": variant.get("action_source") or "",
                    "costume_ref_path": variant.get("costume_ref_path") or "",
                    "costume_ref_rel": variant.get("costume_ref_rel") or "",
                    "costume_ref_label": variant.get("costume_ref_label") or "",
                    "costume_thumb_url": variant.get("costume_thumb_url") or "",
                    "pose_ref_path": variant.get("pose_ref_path") or "",
                    "pose_ref_rel": variant.get("pose_ref_rel") or "",
                    "pose_ref_label": variant.get("pose_ref_label") or "",
                    "pose_thumb_url": variant.get("pose_thumb_url") or "",
                    "motion_ids": list(variant.get("motion_ids") or []),
                    "choreography_note": variant.get("choreography_note") or "",
                    "duration": int(variant.get("duration") or 10),
                    "aspect_ratio": variant.get("aspect_ratio") or "9:16",
                    "ai_built": bool(variant.get("ai_built", False)),
                    "ai_picked": bool(variant.get("ai_picked", False)),
                    "ai_cli_used": str(variant.get("ai_cli_used") or ""),
                    "ai_rationale_zh": str(variant.get("ai_rationale_zh") or ""),
                    "ai_video_breakdown_zh": str(variant.get("ai_video_breakdown_zh") or ""),
                    "source_user_request": str(variant.get("source_user_request") or ""),
                },
            }
        )

        nodes.append(
            {
                "id": "n_prompt",
                "type": "cli_prompt",
                "position": {"x": 420, "y": 280},
                "data": {
                    "label": "本地 CLI 拆解与写词" if mode == "similar_type" else "本地 CLI 写词与预检",
                    "generation_mode": mode,
                    "engine": "manual" if manual_prompt else (engine_mode or "cli"),
                    "cli_provider": cli_provider or "agy",
                    "cli_bin": "",
                    "model": "",
                    "custom_args_template": "",
                    "system_prompt_template": sys_tpl,
                    "manual_prompt": manual_prompt,
                    "enforce_preflight": True,
                },
            }
        )

        v_model = str(variant.get("video_model") or "muse-video-2.0")
        v_res = str(variant.get("video_resolution") or "720p")
        nodes.append(
            {
                "id": "n_muse",
                "type": "muse_generate",
                "position": {"x": 780, "y": 280},
                "data": {
                    "label": (
                        "Google Flow · Omni Flash 1.2 生成"
                        if v_model == OMNI
                        else ("Muse 图生视频原创直出" if mode == "similar_type" else "Muse Video 2.0 复刻生成")
                    ),
                    "generation_mode": mode,
                    "video_model": v_model,
                    "video_resolution": v_res,
                    "duration": int(variant.get("duration") or 10),
                    "aspect_ratio": variant.get("aspect_ratio") or "9:16",
                    "poll_interval": 8,
                    "max_wait": 700,
                    "auto_cloud_recover": v_model != OMNI,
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
                    "label": "本地模型强制 6 关 QA",
                    "cli_provider": cli_provider or "agy",
                    "cli_bin": "",
                    "model": "",
                    "custom_args_template": "",
                    "fps": 2.0,
                    "auto_retry_on_fail": 0,
                    "record_pitfall_on_fail": True,
                    "strict_all_6_gates": True,
                },
            }
        )

        if include_package_node:
            nodes.append(
                {
                    "id": "n_pkg",
                    "type": "metadata_package",
                    "position": {"x": 1500, "y": 280},
                    "data": {
                        "label": "iPhone 18 Pro 封装入库",
                        "camera_preset_id": "cam_iphone18pro_indoor",
                        "ios_version": "iOS 20.2",
                        "aperture": "f/1.78",
                        "shutter": "1/60 s",
                        "iso": 125,
                        "focal_length": "6.765 mm",
                        "focal_35mm": "24 mm",
                        "exposure_bias": "0.0 EV",
                        "white_balance": "Auto",
                        "strip_c2pa": True,
                        "output_prefix": "similar" if mode == "similar_type" else "replica",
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
        if include_package_node:
            edges.append({"id": "e_qa_pkg", "source": "n_qa", "sourceHandle": "qa_report", "target": "n_pkg", "targetHandle": "qa_report"})
        return nodes, edges

    def create_workflow_from_spec(self, body: dict) -> dict:
        """先根据需求创建并持久化一个完整的一等工作流（WorkflowPreset），供画布编辑与一键抽卡跑通复用。"""
        mode = "similar_type" if str(body.get("mode") or body.get("generation_mode") or "") == "similar_type" else "exact_replica"
        face_only = bool(body.get("face_only", True)) if mode != "similar_type" else False
        chars = self.list_characters()
        default_cid = chars[0]["id"] if chars else "default_base_face"
        cid = str(body.get("character_id") or default_cid).strip()
        char = next((c for c in chars if c["id"] == cid), None)
        if not char:
            raise ValueError("未找到可用的基础人模，请先上传人模图片。")

        candidate_id = str(body.get("candidate_id") or "").strip()
        douyin_url = str(body.get("douyin_url") or "").strip()
        idea = str(body.get("idea") or "").strip()
        if mode == "similar_type" and not candidate_id and not douyin_url and not idea:
            idea = "清纯甜美风格的高转化抖音手势舞，开头两秒自然甜笑加眨眼钩子留人，节奏轻快有活力"

        st = self.load_state()
        cand = next((c for c in st.get("candidates", []) if c.get("id") == candidate_id), None) if candidate_id else None
        if candidate_id and (not cand or cand.get("status") != "ready"):
            raise ValueError("指定视频不可用，请重新选择")
        source_title = (
            (cand.get("title") or cand.get("url") or "爆款参考视频")
            if cand
            else (douyin_url[:36] if douyin_url else (idea.splitlines()[0][:24] if idea else "同类爆款原创"))
        )
        video_model = str(body.get("video_model") or "muse-video-2.0").strip() or "muse-video-2.0"
        video_resolution = str(body.get("video_resolution") or "720p").strip() or "720p"
        default_dur = round(float(cand.get("duration") or 10)) if cand else 10
        raw_dur = int(body.get("duration") or default_dur)
        duration = max(3, min(15, raw_dur)) if video_model == OMNI else max(4, min(30, raw_dur))
        aspect_ratio = str(body.get("aspect_ratio") or "9:16")
        if video_model == OMNI and aspect_ratio not in ("9:16", "16:9"):
            aspect_ratio = "9:16"
        v_opts = video_options({"video_model": video_model, "video_resolution": video_resolution}, duration, aspect_ratio)
        natural_vivacity = bool(body.get("natural_vivacity", True))
        vivacity_level = str(body.get("vivacity_level") or "natural")
        dry_run = bool(body.get("dry_run", False))
        prompt_engine = str(body.get("prompt_engine") or "cli").strip().lower()
        cli_provider = str(body.get("cli_provider") or "").strip().lower()
        if not cli_provider and self.load_settings:
            try:
                cli_provider = detect_cli_kind(str(self.load_settings().get("gemini_cli_bin") or "agy"))
            except Exception:  # noqa: BLE001
                cli_provider = "agy"
        cli_provider = cli_provider or "agy"
        overrides = body.get("overrides") if isinstance(body.get("overrides"), dict) else {}
        costume_refs = body.get("costume_refs") if isinstance(body.get("costume_refs"), list) else []
        pose_refs = body.get("pose_refs") if isinstance(body.get("pose_refs"), list) else []
        motion_ids = [str(x).strip() for x in (body.get("motion_ids") or []) if str(x).strip()]
        if mode == "similar_type" and cand:
            overrides = dict(overrides)
            for kind, field in (("outfits", "outfit"), ("makeups", "makeup"),
                                ("expressions", "expression"), ("actions", "action")):
                item = ((cand.get("extracted_assets") or {}).get("items") or {}).get(kind)
                if not item or overrides.get(field) or (field == "outfit" and costume_refs):
                    continue
                live = self.presets.get_style_preset(kind, item["id"])
                if not live or (live.get("verification") or {}).get("status") == "failed":
                    continue
                overrides[field] = "Reinterpret this styling or movement cue with original details: " + live["prompt"]
                overrides[field + "_label"] = live["name"]
                overrides[field + "_source"] = "viral_extract"
                if field in ("expression", "action"):
                    overrides[field + "_preset_ids"] = [live["id"]]
                else:
                    overrides[field + "_preset_id"] = live["id"]
        if costume_refs and mode != "similar_type":
            face_only = False

        base_variant = self._build_card_variants(
            mode=mode,
            face_only=face_only,
            count=1,
            char=char,
            idea=idea,
            duration=duration,
            aspect_ratio=aspect_ratio,
            overrides=overrides,
            vivacity_level=vivacity_level,
            natural_vivacity=natural_vivacity,
            costume_refs=costume_refs,
            pose_refs=pose_refs,
            candidate_id=candidate_id,
        )[0]
        base_variant["motion_ids"] = motion_ids
        base_variant["video_model"] = v_opts["video_model"]
        base_variant["video_resolution"] = v_opts["video_resolution"]
        base_variant["ai_built"] = bool(body.get("ai_built", False))
        base_variant["ai_picked"] = bool(body.get("ai_picked", False))
        base_variant["ai_cli_used"] = str(body.get("ai_cli_used") or "")
        base_variant["ai_rationale_zh"] = str(body.get("ai_rationale_zh") or "")
        base_variant["ai_video_breakdown_zh"] = str(body.get("ai_video_breakdown_zh") or "")
        base_variant["source_user_request"] = str(body.get("source_user_request") or "")

        nodes, edges = self._build_card_graph(
            mode=mode,
            character=char,
            candidate_id=candidate_id,
            douyin_url=douyin_url,
            variant=base_variant,
            engine_mode=prompt_engine,
            cli_provider=cli_provider,
            dry_run=dry_run,
            include_package_node=True,
        )

        mode_tag = "同类二创" if mode == "similar_type" else ("爆款复刻·仅换脸" if face_only else "爆款复刻·换装")
        short_subject = re.sub(r"\s+", " ", source_title).strip()[:18] or mode_tag
        wf_name = str(body.get("workflow_name") or "").strip() or f"{mode_tag} · {short_subject}"
        wf_desc = str(body.get("workflow_description") or "").strip() or (
            f"{char['name']} · {mode_tag} · {duration}s"
        )
        raw_tags = body.get("tags") if isinstance(body.get("tags"), list) else ["AI建流", mode_tag]
        wf = self.presets.create_workflow(
            {
                "name": wf_name,
                "description": wf_desc,
                "tags": raw_tags,
                "nodes": nodes,
                "edges": edges,
                "viewport": {"x": 0, "y": 0, "zoom": 0.78},
            }
        )
        return wf

    def start_batch_from_workflow(
        self,
        workflow_id: str,
        *,
        nodes: list[dict] | None = None,
        edges: list[dict] | None = None,
        workflow_name: str = "",
        count: int = 2,
        costume_refs: list[dict] | None = None,
        pose_refs: list[dict] | None = None,
        motion_ids: list[str] | None = None,
        cli_provider: str = "",
        dry_run: bool | None = None,
        prompt_engine: str = "",
        idea_override: str = "",
        video_model: str = "",
        video_resolution: str = "",
    ) -> dict:
        """严格基于一个已创建/保存的工作流（WorkflowPreset）一键跑通多卡抽卡，完整保留其节点、连线、模板与封装配置。"""
        saved_wf = self.presets.get_workflow(workflow_id) if workflow_id else None
        if workflow_id and not saved_wf and not nodes:
            raise ValueError(f"工作流不存在：{workflow_id}")

        wf_nodes = copy.deepcopy(nodes if isinstance(nodes, list) and nodes else (saved_wf or {}).get("nodes") or [])
        wf_edges = copy.deepcopy(edges if isinstance(edges, list) and edges else (saved_wf or {}).get("edges") or [])
        if not wf_nodes:
            raise ValueError("当前工作流没有任何节点，无法启动抽卡。")
        if not _find_node(wf_nodes, "muse_generate") or not _find_node(wf_nodes, "local_model_qa"):
            raise ValueError("该工作流缺少 Muse 生成节点或本地模型 QA 节点，无法一键抽卡跑通。")

        resolved_wf_id = (saved_wf or {}).get("id") or workflow_id or ""
        resolved_wf_name = str(workflow_name or (saved_wf or {}).get("name") or "未命名工作流").strip()
        wf_node_labels = _summarize_workflow_nodes(wf_nodes)
        count = max(1, min(4, int(count or 2)))

        # 从真实工作流节点提取基础配置（完全忠于工作流画布参数）
        n_src = _find_node(wf_nodes, "viral_source")
        n_face = _find_node(wf_nodes, "character_model")
        n_style = _find_node(wf_nodes, "style_transform")
        n_prompt = _find_node(wf_nodes, "cli_prompt")
        n_muse = _find_node(wf_nodes, "muse_generate")
        n_pkg = _find_node(wf_nodes, "metadata_package")

        src_d = (n_src or {}).get("data") or {}
        face_d = (n_face or {}).get("data") or {}
        style_d = (n_style or {}).get("data") or {}
        prompt_d = (n_prompt or {}).get("data") or {}
        muse_d = (n_muse or {}).get("data") or {}
        pkg_d = (n_pkg or {}).get("data") or {}

        mode_raw = str(style_d.get("generation_mode") or prompt_d.get("generation_mode") or muse_d.get("generation_mode") or "exact_replica")
        mode = "similar_type" if mode_raw == "similar_type" else "exact_replica"
        face_only = bool(style_d.get("face_only", mode != "similar_type")) if mode != "similar_type" else False

        chars = self.list_characters()
        default_cid = chars[0]["id"] if chars else "default_base_face"
        cid = str(face_d.get("character_id") or default_cid).strip()
        char = next((c for c in chars if c["id"] == cid), None)
        if not char:
            raise ValueError("未找到可用的基础人模，请先上传人模图片。")

        candidate_id = str(src_d.get("candidate_id") or "").strip()
        douyin_url = str(src_d.get("douyin_url") or "").strip()
        idea = str(idea_override or style_d.get("choreography_note") or "").strip()

        if mode == "exact_replica" and not candidate_id and not douyin_url:
            raise ValueError("该爆款复刻工作流尚未绑定参考视频，请先在爆款视频源节点选择视频或提供抖音链接。")

        st = self.load_state()
        cand = next((c for c in st.get("candidates", []) if c.get("id") == candidate_id), None) if candidate_id else None
        if candidate_id and (not cand or cand.get("status") != "ready"):
            raise ValueError("指定视频不可用，请重新选择")
        source_title = (
            (cand.get("title") or cand.get("url") or "爆款参考视频")
            if cand
            else (douyin_url[:48] if douyin_url else (idea.splitlines()[0][:32] if idea else resolved_wf_name))
        )
        resolved_model = str(video_model or muse_d.get("video_model") or "muse-video-2.0").strip() or "muse-video-2.0"
        resolved_res = str(video_resolution or muse_d.get("video_resolution") or "720p").strip() or "720p"
        default_dur = round(float(cand.get("duration") or 10)) if cand else 10
        raw_dur = int(style_d.get("duration") or muse_d.get("duration") or default_dur)
        duration = max(3, min(15, raw_dur)) if resolved_model == OMNI else max(4, min(30, raw_dur))
        aspect_ratio = str(style_d.get("aspect_ratio") or muse_d.get("aspect_ratio") or "9:16")
        if resolved_model == OMNI and aspect_ratio not in ("9:16", "16:9"):
            aspect_ratio = "9:16"
        v_opts = video_options({"video_model": resolved_model, "video_resolution": resolved_res}, duration, aspect_ratio)
        resolved_model = v_opts["video_model"]
        resolved_res = v_opts["video_resolution"]
        natural_vivacity = bool(face_d.get("natural_vivacity", True))
        vivacity_level = str(face_d.get("vivacity_level") or "natural")
        effective_dry_run = bool(muse_d.get("dry_run", False)) if dry_run is None else bool(dry_run)

        c_refs = list(costume_refs or [])
        p_refs = list(pose_refs or [])
        if c_refs and mode != "similar_type":
            face_only = False

        # 若工作流本身已经在 style_transform 写了自定义服装/背景/妆容/表情/动作，让抽卡变体继承并以此为卡 #1 基准
        wf_overrides = {
            "outfit": str(style_d.get("outfit") or "").strip(),
            "outfit_label": str(style_d.get("outfit_label") or "").strip(),
            "outfit_preset_id": str(style_d.get("outfit_preset_id") or "").strip(),
            "outfit_source": str(style_d.get("outfit_source") or "").strip(),
            "background": str(style_d.get("background") or "").strip(),
            "background_label": str(style_d.get("background_label") or "").strip(),
            "background_preset_id": str(style_d.get("background_preset_id") or "").strip(),
            "background_source": str(style_d.get("background_source") or "").strip(),
            "makeup": str(style_d.get("makeup") or "").strip(),
            "makeup_label": str(style_d.get("makeup_label") or "").strip(),
            "makeup_preset_id": str(style_d.get("makeup_preset_id") or "").strip(),
            "makeup_source": str(style_d.get("makeup_source") or "").strip(),
            "expression": str(style_d.get("expression") or "").strip(),
            "expression_label": str(style_d.get("expression_label") or "").strip(),
            "expression_preset_ids": list(style_d.get("expression_preset_ids") or []),
            "expression_source": str(style_d.get("expression_source") or "").strip(),
            "action": str(style_d.get("action") or "").strip(),
            "action_label": str(style_d.get("action_label") or "").strip(),
            "action_preset_ids": list(style_d.get("action_preset_ids") or []),
            "action_source": str(style_d.get("action_source") or "").strip(),
        }

        variants = self._build_card_variants(
            mode=mode,
            face_only=face_only,
            count=count,
            char=char,
            idea=idea,
            duration=duration,
            aspect_ratio=aspect_ratio,
            overrides=wf_overrides,
            vivacity_level=vivacity_level,
            natural_vivacity=natural_vivacity,
            costume_refs=c_refs,
            pose_refs=p_refs,
            candidate_id=candidate_id,
        )

        # 若工作流自带 costume_ref_path / costume_ref_rel / pose_ref_path / pose_ref_rel，确保保留在变体中
        if style_d.get("costume_ref_path") or style_d.get("costume_ref_rel"):
            for v in variants:
                if not v.get("costume_ref_path") and not v.get("costume_ref_rel"):
                    v["costume_ref_path"] = str(style_d.get("costume_ref_path") or "")
                    v["costume_ref_rel"] = str(style_d.get("costume_ref_rel") or "")
                    v["costume_ref_label"] = str(style_d.get("costume_ref_label") or "")
                    v["costume_thumb_url"] = str(style_d.get("costume_thumb_url") or "")
        if style_d.get("pose_ref_path") or style_d.get("pose_ref_rel"):
            for v in variants:
                if not v.get("pose_ref_path") and not v.get("pose_ref_rel"):
                    v["pose_ref_path"] = str(style_d.get("pose_ref_path") or "")
                    v["pose_ref_rel"] = str(style_d.get("pose_ref_rel") or "")
                    v["pose_ref_label"] = str(style_d.get("pose_ref_label") or "")
                    v["pose_thumb_url"] = str(style_d.get("pose_thumb_url") or "")

        effective_motion_ids = [
            str(x).strip()
            for x in (motion_ids if motion_ids is not None and len(motion_ids) > 0 else (style_d.get("motion_ids") or []))
            if str(x).strip()
        ]
        motion_names = (
            [m["name"] for m in self.expression_motions.get_items_by_ids(effective_motion_ids)]
            if (effective_motion_ids and self.expression_motions)
            else []
        )
        for v in variants:
            v["motion_ids"] = list(effective_motion_ids)
            if motion_names:
                v["motion_labels"] = motion_names
                v["summary_tags"] = list(dict.fromkeys([*(v.get("summary_tags") or []), f"表情连招({len(motion_names)}段)"]))[:5]

        camera_opts = {
            "ios_version": str(pkg_d.get("ios_version") or "iOS 20.2"),
            "aperture": str(pkg_d.get("aperture") or "f/1.78"),
            "shutter": str(pkg_d.get("shutter") or "1/60 s"),
            "iso": int(pkg_d.get("iso") or 125),
            "focal_length": str(pkg_d.get("focal_length") or "6.765 mm"),
            "focal_35mm": str(pkg_d.get("focal_35mm") or "24 mm"),
            "exposure_bias": str(pkg_d.get("exposure_bias") or "0.0 EV"),
            "white_balance": str(pkg_d.get("white_balance") or "Auto"),
            "strip_c2pa": bool(pkg_d.get("strip_c2pa", True)),
        }

        batch_id = f"gacha_{uuid.uuid4().hex[:8]}"
        now = _now_iso()
        cards = []
        for idx, var in enumerate(variants, start=1):
            card_nodes = copy.deepcopy(wf_nodes)
            card_edges = copy.deepcopy(wf_edges)

            # 仅覆写每张抽卡的差异化参数，100% 保留工作流原有自定义节点、系统提示词模板、CLI 模型与 QA 设置
            cf = _find_node(card_nodes, "character_model")
            if cf is not None:
                cfd = cf.setdefault("data", {})
                cfd["character_id"] = char["id"]
                cfd["use_expression_pack"] = bool(char.get("expression_tiles"))
                cfd["natural_vivacity"] = bool(var.get("natural_vivacity", True))
                cfd["vivacity_level"] = var.get("vivacity_level") or vivacity_level
                if idx > 1 or not cfd.get("selected_tile_ids"):
                    cfd["expression_pick_mode"] = var.get("expression_pick_mode") or "auto"
                    cfd["selected_tile_ids"] = var.get("selected_tile_ids") or []

            cs = _find_node(card_nodes, "style_transform")
            if cs is not None:
                csd = cs.setdefault("data", {})
                csd["generation_mode"] = mode
                csd["variant_index"] = idx - 1
                csd["face_only"] = bool(var.get("face_only", face_only))
                csd["outfit"] = var.get("outfit") or ""
                csd["outfit_label"] = var.get("outfit_label") or ""
                csd["background"] = var.get("background") or ""
                csd["makeup"] = var.get("makeup") or ""
                csd["expression"] = var.get("expression") or ""
                csd["expression_label"] = var.get("expression_label") or ""
                csd["action"] = var.get("action") or ""
                csd["action_label"] = var.get("action_label") or ""
                csd["costume_ref_path"] = var.get("costume_ref_path") or ""
                csd["costume_ref_rel"] = var.get("costume_ref_rel") or ""
                csd["costume_ref_label"] = var.get("costume_ref_label") or ""
                csd["pose_ref_path"] = var.get("pose_ref_path") or ""
                csd["pose_ref_rel"] = var.get("pose_ref_rel") or ""
                csd["pose_ref_label"] = var.get("pose_ref_label") or ""
                csd["motion_ids"] = list(var.get("motion_ids") or [])
                csd["choreography_note"] = var.get("choreography_note") or idea
                if mode == "similar_type" and len(variants) > 1:
                    angles = ("动作细节切入，缓慢拉远", "环境远景切入，跟拍后推近",
                              "侧面中景切入，借遮挡转场", "固定机位，人物出入画")
                    csd["choreography_note"] += f"\n本版镜头设计：{angles[idx - 1]}，保留已选人物与造型。"
                csd["duration"] = int(var.get("duration") or duration)
                csd["aspect_ratio"] = var.get("aspect_ratio") or aspect_ratio

            cp = _find_node(card_nodes, "cli_prompt")
            if cp is not None:
                cpd = cp.setdefault("data", {})
                cpd["generation_mode"] = mode
                if prompt_engine:
                    cpd["engine"] = prompt_engine
                if cli_provider:
                    cpd["cli_provider"] = cli_provider

            cqa = _find_node(card_nodes, "local_model_qa")
            if cqa is not None and cli_provider:
                cqa.setdefault("data", {})["cli_provider"] = cli_provider

            cm = _find_node(card_nodes, "muse_generate")
            if cm is not None:
                cmd = cm.setdefault("data", {})
                cmd["generation_mode"] = mode
                cmd["video_model"] = resolved_model
                cmd["video_resolution"] = resolved_res
                cmd["label"] = (
                    "Google Flow · Omni Flash 1.2 生成"
                    if resolved_model == OMNI
                    else ("Muse 图生视频原创直出" if mode == "similar_type" else "Muse Video 2.0 复刻生成")
                )
                cmd["auto_cloud_recover"] = resolved_model != OMNI
                cmd["duration"] = int(var.get("duration") or duration)
                cmd["aspect_ratio"] = var.get("aspect_ratio") or aspect_ratio
                cmd["dry_run"] = effective_dry_run

            cards.append(
                {
                    "id": f"card_{idx}",
                    "index": idx,
                    "title": var["title"],
                    "summary_tags": var["summary_tags"],
                    "variant": var,
                    "nodes": card_nodes,
                    "edges": card_edges,
                    "run_id": "",
                    "status": "queued",
                    "stage_label": "排队等待按工作流自动执行",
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
            "workflow_id": resolved_wf_id,
            "workflow_name": resolved_wf_name,
            "workflow_node_labels": wf_node_labels,
            "camera_opts": camera_opts,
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
            "video_model": resolved_model,
            "video_resolution": resolved_res,
            "dry_run": effective_dry_run,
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

    def start_batch(self, body: dict) -> dict:
        """统一入口：一切抽卡均基于真实工作流创建并跑通（已有 workflow_id 直接跑；否则先自动创建工作流再一键跑通）。"""
        wf_id = str(body.get("workflow_id") or "").strip()
        count = max(1, min(4, int(body.get("count") or 2)))
        costume_refs = body.get("costume_refs") if isinstance(body.get("costume_refs"), list) else []
        pose_refs = body.get("pose_refs") if isinstance(body.get("pose_refs"), list) else []
        motion_ids = [str(x).strip() for x in (body.get("motion_ids") or []) if str(x).strip()]
        dry_run = body.get("dry_run")
        prompt_engine = str(body.get("prompt_engine") or "").strip().lower()
        cli_provider = str(body.get("cli_provider") or "").strip().lower()
        video_model = str(body.get("video_model") or "").strip()
        video_resolution = str(body.get("video_resolution") or "").strip()

        if wf_id:
            return self.start_batch_from_workflow(
                wf_id,
                nodes=body.get("nodes") if isinstance(body.get("nodes"), list) else None,
                edges=body.get("edges") if isinstance(body.get("edges"), list) else None,
                workflow_name=str(body.get("workflow_name") or ""),
                count=count,
                costume_refs=costume_refs,
                pose_refs=pose_refs,
                motion_ids=motion_ids or None,
                cli_provider=cli_provider,
                dry_run=bool(dry_run) if dry_run is not None else None,
                prompt_engine=prompt_engine,
                idea_override=str(body.get("idea") or "").strip(),
                video_model=video_model,
                video_resolution=video_resolution,
            )

        # 未指定工作流时，严格先创建并持久化真实工作流，再基于该工作流启动抽卡！
        wf = self.create_workflow_from_spec(body)
        return self.start_batch_from_workflow(
            wf["id"],
            count=count,
            costume_refs=costume_refs,
            pose_refs=pose_refs,
            motion_ids=motion_ids or None,
            cli_provider=cli_provider,
            dry_run=bool(dry_run) if dry_run is not None else False,
            prompt_engine=prompt_engine,
            video_model=video_model,
            video_resolution=video_resolution,
        )

    def _execute_single_card(self, batch_id: str, card_id: str, *, manual_prompt: str = "") -> None:
        batch = self.get_batch(batch_id)
        if not batch:
            return
        card = next((c for c in batch.get("cards") or [] if c.get("id") == card_id), None)
        if not card:
            return

        nodes = json.loads(json.dumps(card["nodes"]))
        edges = json.loads(json.dumps(card["edges"]))
        dry_run = bool(batch.get("dry_run"))
        if manual_prompt:
            for n in nodes:
                if n.get("type") == "cli_prompt":
                    n["data"]["engine"] = "manual"
                    n["data"]["manual_prompt"] = manual_prompt

        # 在后台抽卡线程内按需拉取并转码图库服装/姿势参考图为本地 JPEG（避免阻塞建流/启动接口）
        if not dry_run and self.pose_gallery:
            st_node = _find_node(nodes, "style_transform")
            if st_node is not None:
                std = st_node.setdefault("data", {})
                if not std.get("costume_ref_path") and std.get("costume_ref_rel"):
                    try:
                        std["costume_ref_path"] = str(self.pose_gallery.ensure_jpeg_for_muse(str(std["costume_ref_rel"])))
                    except Exception:  # noqa: BLE001
                        pass
                if not std.get("pose_ref_path") and std.get("pose_ref_rel"):
                    try:
                        std["pose_ref_path"] = str(self.pose_gallery.ensure_jpeg_for_muse(str(std["pose_ref_rel"])))
                    except Exception:  # noqa: BLE001
                        pass

        src_node = _find_node(nodes, "viral_source")
        prompt_node = _find_node(nodes, "cli_prompt")
        muse_node = _find_node(nodes, "muse_generate")
        qa_node = _find_node(nodes, "local_model_qa")
        src_id = src_node["id"] if src_node else ""
        prompt_id = prompt_node["id"] if prompt_node else ""
        muse_id = muse_node["id"] if muse_node else ""
        qa_id = qa_node["id"] if qa_node else ""

        target_nid = (muse_id or prompt_id) if dry_run else (qa_id or muse_id)
        engine = self.get_workflow_engine()
        run = engine.start_run(
            workflow_id=batch.get("workflow_id") or batch_id,
            workflow_name=f"[{batch.get('workflow_name') or '工作流抽卡'}] {card['title']}",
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
                    "status": "downloading" if src_id else "writing_prompt",
                    "stage_label": "按工作流解析素材并启动流水线...",
                    "error": "",
                }
            ),
        )

        # 轮询 WorkflowEngine 运行状态并同步到抽卡卡片（按节点类型动态定位，兼容任意自定义画布工作流）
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
            src_st = (ns.get(src_id) or {}).get("status") if src_id else None
            pr_st = (ns.get(prompt_id) or {}).get("status") if prompt_id else None
            mu_st = (ns.get(muse_id) or {}).get("status") if muse_id else None
            qa_st = (ns.get(qa_id) or {}).get("status") if qa_id else None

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
                stage_label = "Muse Video 2.0 正在生成视频..."
            elif qa_st in ("running", "retrying"):
                stage_status = "qa_reviewing"
                stage_label = "本地模型强制逐帧 QA-1..QA-6 验收中..."

            pr_out = (ns.get(prompt_id) or {}).get("output") or {} if prompt_id else {}
            mu_out = (ns.get(muse_id) or {}).get("output") or {} if muse_id else {}
            qa_out = ((ns.get(qa_id) or {}).get("output") if qa_id else None) or cur_run.get("qa_report") or {}
            recent_logs = [f"[{l.get('time', '')[11:19]}] {l.get('text', '')}" for l in (cur_run.get("logs") or [])[-24:]]

            # 如果第一张卡解析出了新的 candidate_id，回写到批次与后续卡片复用（避免重复下载抖音链接）
            src_out = (ns.get(src_id) or {}).get("output") or {} if src_id else {}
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
                    if (final_run_status == "completed" and qa_out.get("passed") is True
                            and (qa_out.get("qa") or {}).get("all_gates_passed") is True
                            and (qa_out.get("verification") or {}).get("verified_by_local_model") is True):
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

        cam = {**(batch.get("camera_opts") or {}), **(camera_opts or {})}
        prefix = "similar" if batch.get("mode") == "similar_type" else "replica"
        ts_tag = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
        use_iphone_plugin = (not self.plugins) or self.plugins.is_enabled("iphone_metadata_packager")
        if use_iphone_plugin:
            final_out = self.outputs_dir / f"{prefix}_{batch_id}_{card_id}_{ts_tag}_iphone18pro.mp4"
            if self.plugins:
                tags = self.plugins.invoke(
                    "iphone_metadata_packager",
                    {
                        "in_path": str(raw_path),
                        "out_path": str(final_out),
                        "ios_version": str(cam.get("ios_version") or "iOS 20.2"),
                        "aperture": str(cam.get("aperture") or "f/1.78"),
                        "shutter": str(cam.get("shutter") or "1/60 s"),
                        "iso": int(cam.get("iso") or 125),
                        "focal_length": str(cam.get("focal_length") or "6.765 mm"),
                        "focal_35mm": str(cam.get("focal_35mm") or "24 mm"),
                        "exposure_bias": str(cam.get("exposure_bias") or "0.0 EV"),
                        "white_balance": str(cam.get("white_balance") or "Auto"),
                    },
                )["tags"]
            else:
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
        else:
            final_out = self.outputs_dir / f"{prefix}_{batch_id}_{card_id}_{ts_tag}_clean.mp4"
            self.outputs_dir.mkdir(parents=True, exist_ok=True)
            final_out.write_bytes(raw_path.read_bytes())
            tags = {"mode": "clean_passthrough", "note": "iPhone 元数据插件已关闭，保留原始纯净成片"}

        # 最后一步：清除 C2PA / JUMBF / XMP / AIGC 与 SEI 溯源凭证（保留纯净 iPhone 18 Pro 拍摄参数）
        want_strip_c2pa = bool(cam.get("strip_c2pa", True))
        use_c2pa_plugin = want_strip_c2pa and ((not self.plugins) or self.plugins.is_enabled("c2pa_metadata_stripper"))
        c2pa_report: dict | None = None
        if use_c2pa_plugin:
            if self.plugins:
                c2pa_report = self.plugins.invoke(
                    "c2pa_metadata_stripper",
                    {
                        "in_path": str(final_out),
                        "out_path": str(final_out),
                        "preserve_clean_apple_tags": use_iphone_plugin,
                    },
                )
            else:
                c2pa_report = strip_c2pa_from_mp4(
                    final_out,
                    final_out,
                    preserve_clean_apple_tags=use_iphone_plugin,
                )

        qa_model = ver.get("model") or "local-cli"
        outfit_lbl = str((card.get("variant") or {}).get("outfit_label") or card.get("title") or "抽卡精选")
        c2pa_note = " | C2PA已清除(0残留)" if (c2pa_report and (c2pa_report.get("after") or {}).get("clean")) else ""
        rec = register_asset(
            self.outputs_dir,
            final_out,
            role="output",
            outfit=outfit_lbl,
            source_ref=str(batch.get("source_title") or ""),
            notes=f"工作流:{batch.get('workflow_name') or '-'} | 人模:{batch.get('character_name', '-')} | 自动抽卡精选({card['title']}) | 本地模型({qa_model}) 6/6 PASS{c2pa_note}",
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
            "c2pa_report": c2pa_report,
            "final_video": str(final_out),
            "final_video_url": final_url,
        }
