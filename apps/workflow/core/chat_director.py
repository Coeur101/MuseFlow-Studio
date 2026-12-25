# -*- coding: utf-8 -*-
"""对话式 AI 导演与工作流自动编排器：用户只需自然语言对话 + 挑选姿势/服装图，AI 自动组装工作流并触发抽卡。"""

from __future__ import annotations

import datetime
import json
import re
import shutil
import tempfile
import threading
import uuid
from pathlib import Path
from typing import Callable

from .douyin_parser import extract_douyin_links
from .gacha_engine import GachaBatchEngine, _summarize_workflow_nodes
from .gemini_cli import _extract_json_block, _run_cli_headless, detect_cli_kind
from .muse_client import OMNI
from .pose_gallery import PoseGalleryStore
from .preset_store import PresetStore

DIRECTOR_PLAN_SCHEMA = {
    "type": "object",
    "properties": {
        "reply_zh": {"type": "string", "description": "给用户的自然、简明中文回复，说明已结合素材拆解理解需求、推荐的服装/姿势/动作理由及工作流编排结果"},
        "video_breakdown_zh": {"type": "string", "description": "基于素材视频拆解（机位、节奏、氛围、爆点）给出的简明中文拆解与二创搭配理由"},
        "mode": {"type": "string", "enum": ["exact_replica", "similar_type"]},
        "face_only": {"type": "boolean"},
        "count": {"type": "integer"},
        "duration": {"type": "integer"},
        "vivacity_level": {"type": "string", "enum": ["subtle", "natural", "lively"]},
        "idea_zh": {"type": "string", "description": "整理后的中文创意与动作节奏方向"},
        "picked_costume_ids": {"type": "array", "items": {"type": "string"}},
        "picked_pose_ids": {"type": "array", "items": {"type": "string"}},
        "picked_motion_ids": {"type": "array", "items": {"type": "string"}},
        "should_launch": {"type": "boolean"},
    },
    "required": ["reply_zh", "mode", "face_only", "count", "idea_zh", "should_launch"],
}


def _now_iso() -> str:
    return datetime.datetime.now().astimezone().isoformat(timespec="seconds")


class WorkflowChatDirector:
    """持久化对话历史，将自然语言需求 + 服装/姿势图库参考自动编排为可执行工作流与抽卡批次。"""

    def __init__(
        self,
        *,
        data_dir: Path,
        pose_gallery: PoseGalleryStore,
        presets: PresetStore | None = None,
        expression_motions=None,
        get_gacha_engine_fn: Callable[[], GachaBatchEngine],
        list_characters_fn: Callable[[], list[dict]],
        load_state_fn: Callable[[], dict],
        load_settings_fn: Callable[[], dict],
    ) -> None:
        self.history_file = data_dir / "director_chat.json"
        self.pose_gallery = pose_gallery
        self.presets = presets
        self.expression_motions = expression_motions
        self.get_gacha_engine = get_gacha_engine_fn
        self.list_characters = list_characters_fn
        self.load_state = load_state_fn
        self.load_settings = load_settings_fn
        self._lock = threading.RLock()
        data_dir.mkdir(parents=True, exist_ok=True)
        if not self.history_file.exists():
            self.history_file.write_text("[]\n", encoding="utf-8")

    def list_history(self, limit: int = 40) -> list[dict]:
        with self._lock:
            try:
                raw = json.loads(self.history_file.read_text(encoding="utf-8"))
                return raw[-limit:] if isinstance(raw, list) else []
            except Exception:  # noqa: BLE001
                return []

    def clear_history(self) -> None:
        with self._lock:
            self.history_file.write_text("[]\n", encoding="utf-8")

    def _append_msg(self, msg: dict) -> None:
        with self._lock:
            arr = self.list_history(limit=80)
            arr.append(msg)
            self.history_file.write_text(json.dumps(arr[-60:], ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    @staticmethod
    def _parse_count(text: str, default: int = 2) -> int:
        m = re.search(r"([1-4])\s*[张条版抽个]", text)
        if m:
            return int(m.group(1))
        cn_map = {"一": 1, "两": 2, "二": 2, "三": 3, "四": 4}
        m2 = re.search(r"([一两二三四])\s*[张条版抽个]", text)
        if m2:
            return cn_map.get(m2.group(1), default)
        return default

    @staticmethod
    def _parse_duration(text: str, default: int = 10) -> int:
        m = re.search(r"(\d{1,2})\s*[秒sS]", text)
        if m:
            return max(4, min(30, int(m.group(1))))
        return default

    def _heuristic_plan(
        self,
        *,
        message: str,
        character: dict,
        ready_candidates: list[dict],
        preferred_candidate_id: str,
        pinned_costumes: list[dict],
        pinned_poses: list[dict],
        rec_costumes: list[dict],
        rec_poses: list[dict],
        auto_launch: bool,
    ) -> dict:
        msg = message.strip()
        links = extract_douyin_links(msg)
        douyin_url = links[0] if links else ""

        # 判断模式：明确说「复刻 / 只换脸 / 换脸」走 exact_replica；说「同类 / 二创 / 原创 / 穿搭 / 姿势 / 服装 / 风格」走 similar_type
        wants_similar = any(
            k in msg
            for k in ("同类", "二创", "原创", "模仿", "同类型", "拍一条", "穿搭", "服装", "汉服", "国风", "礼服", "甜妹", "手势舞", "姿势", "参考图")
        )
        wants_replica = any(k in msg for k in ("复刻", "只换脸", "纯换脸", "换脸", "照跳", "逐拍"))
        if wants_replica and not any(k in msg for k in ("同类", "二创", "原创", "同类型")):
            mode = "exact_replica"
        elif wants_similar or pinned_costumes or pinned_poses:
            mode = "similar_type"
        elif douyin_url or preferred_candidate_id:
            mode = "exact_replica"
        else:
            mode = "similar_type"

        want_change_outfit = bool(pinned_costumes) or any(k in msg for k in ("换装", "换衣服", "换服装", "换背景", "防查重", "防搬运"))
        face_only = (not want_change_outfit) if mode == "exact_replica" else False

        count = self._parse_count(msg, default=2)
        cand = next((c for c in ready_candidates if c["id"] == preferred_candidate_id), None)
        # 绝不背着用户偷偷绑定未选中的素材视频；仅当用户明确在话里指定“最新/第一条”时才兜底取最新一条
        if not cand and not douyin_url and ready_candidates and any(k in msg for k in ("最新视频", "最新一条", "第一条")):
            cand = ready_candidates[0]
        default_dur = round(float(cand.get("duration") or 10)) if cand else 10
        duration = self._parse_duration(msg, default=default_dur)

        vivacity = "natural"
        if any(k in msg for k in ("灵动", "活泼", "元气", "俏皮")):
            vivacity = "lively"
        elif any(k in msg for k in ("柔和", "温柔", "安静", "清冷")):
            vivacity = "subtle"

        # 决定携带的服装与姿势参考图（若用户已从图库点选，优先用用户点的；否则在同类二创模式下自动从推荐中挑前 count 个）
        chosen_costumes = list(pinned_costumes)
        chosen_poses = list(pinned_poses)
        if mode == "similar_type":
            if not chosen_costumes and rec_costumes:
                chosen_costumes = rec_costumes[:count]
            if not chosen_poses and rec_poses:
                chosen_poses = rec_poses[:count]
        elif not face_only and not chosen_costumes and rec_costumes:
            chosen_costumes = rec_costumes[:count]

        # 严格尊重 auto_launch 开关：默认先创建工作流供用户确认绑定素材与节点，绝不未经确认偷偷扣额度开跑！
        browse_only = any(k in msg for k in ("只找", "先看看", "先推荐", "先挑", "先帮我找", "别开始", "先不跑"))
        should_launch = bool(auto_launch) and not browse_only

        # 如果复刻模式既没链接也没在顶部选中素材视频，提示用户先选素材视频
        missing_source_hint = ""
        if mode == "exact_replica" and not douyin_url and not cand:
            should_launch = False
            missing_source_hint = "您当前尚未选择参考素材视频。请先在上方「参考素材」下拉框点选一条素材视频（或点「传MP4」/ 直接粘贴抖音链接），选好后再发送或点工作流卡片的「一键跑通」。"

        cand_title = (cand.get("title") or cand.get("url") or "") if cand else ""
        if mode == "exact_replica":
            mode_desc = "爆款复刻（纯净换脸，保留原片服化道与动作）" if face_only else "爆款复刻（防查重换装版）"
            ref_desc = f"绑定参考素材《{cand_title[:28] or douyin_url[:24]}》" if (cand or douyin_url) else "尚未绑定参考素材"
            reply = (
                missing_source_hint
                or f"已为您编排【{mode_desc}】工作流：人模锁定「{character['name']}」，{ref_desc}，预计抽 {count} 张并由本地模型 6 关验收。"
            )
        else:
            c_names = "、".join(c["title"][:14] for c in chosen_costumes[:2]) if chosen_costumes else "AI 自动搭配"
            p_names = "、".join(p["title"][:14] for p in chosen_poses[:2]) if chosen_poses else "AI 自动编舞"
            ref_part = f"参考素材《{cand_title[:24]}》" if cand_title else ("参考抖音链接" if douyin_url else "无参考视频（纯原创模式）")
            reply = (
                f"已为您编排【同类爆款二创】工作流：人模「{character['name']}」，{ref_part}，"
                f"已匹配参考服装（{c_names}）与参考姿势（{p_names}），预计抽 {count} 张并经本地模型 6 关验收。"
            )

        # 若对标爆款已有深度拆解报告（来自 viral-video-deconstructor skill），自动融入其二创公式与运镜洞察
        bd_brief = ""
        if cand and isinstance(cand.get("breakdown"), dict):
            an = cand["breakdown"].get("analysis") or {}
            rf = an.get("remix_formula") or {}
            cm = an.get("camera_cinematography") or {}
            brief_txt = str(rf.get("director_brief_zh") or "").strip()
            cam_txt = str(cm.get("camera_movements") or "").strip()
            if brief_txt or cam_txt:
                bd_brief = f"【已融合爆款深度拆解公式】{brief_txt}" + (f"（运镜参考：{cam_txt}）" if cam_txt else "")

        return {
            "reply_zh": reply + (f"\n{bd_brief}" if bd_brief and mode == "similar_type" else ""),
            "mode": mode,
            "face_only": face_only,
            "character_id": character["id"],
            "character_name": character["name"],
            "candidate_id": "" if douyin_url else (cand["id"] if cand else ""),
            "candidate_title": "" if douyin_url else cand_title,
            "douyin_url": douyin_url,
            "idea": (f"{msg}\n{bd_brief}".strip() if bd_brief and mode == "similar_type" else msg),
            "count": count,
            "duration": duration,
            "vivacity_level": vivacity,
            "natural_vivacity": True,
            "costume_refs": chosen_costumes,
            "pose_refs": chosen_poses,
            "should_launch": should_launch,
        }

    def chat(self, body: dict) -> dict:
        message = str(body.get("message") or "").strip()
        if not message:
            raise ValueError("请输入你想生成的视频需求或想法")

        chars = self.list_characters()
        cid = str(body.get("character_id") or "default_base_face").strip()
        char = next((c for c in chars if c["id"] == cid), None) or (chars[0] if chars else None)
        if not char:
            raise ValueError("当前没有可用基础人模，请先上传人模图片")

        st = self.load_state()
        ready_cands = [c for c in st.get("candidates", []) if c.get("status") == "ready"]
        preferred_cand_id = str(body.get("candidate_id") or "").strip()
        auto_launch = bool(body.get("auto_launch", False))
        use_cli = bool(body.get("use_cli", True))
        dry_run = bool(body.get("dry_run", False))
        prompt_engine = str(body.get("prompt_engine") or "cli").strip().lower()
        cli_provider = str(body.get("cli_provider") or "").strip().lower()
        video_model = str(body.get("video_model") or "muse-video-2.0").strip() or "muse-video-2.0"
        video_resolution = str(body.get("video_resolution") or "720p").strip() or "720p"

        # 解析用户已手动点选的服装/姿势参考 ID
        pinned_costumes: list[dict] = []
        for raw_id in (body.get("costume_ref_ids") or []):
            it = self.pose_gallery.get_item(str(raw_id))
            if it:
                pinned_costumes.append(it)
        pinned_poses: list[dict] = []
        for raw_id in (body.get("pose_ref_ids") or []):
            it = self.pose_gallery.get_item(str(raw_id))
            if it:
                pinned_poses.append(it)
        pinned_motion_ids = [str(x).strip() for x in (body.get("motion_ids") or []) if str(x).strip()]
        pinned_motions = self.expression_motions.get_items_by_ids(pinned_motion_ids) if (pinned_motion_ids and self.expression_motions) else []

        # 收集最近几轮对话已推荐过的服装、姿势与表情动作 ID，避免连续对话每次都重复推荐同一批
        recent_costume_ids: set[str] = set()
        recent_pose_ids: set[str] = set()
        recent_motion_ids: set[str] = set()
        recent_assistant = [m for m in self.list_history(limit=12) if m.get("role") == "assistant"][-3:]
        for prev in recent_assistant:
            for item in (prev.get("recommended_costumes") or []):
                if isinstance(item, dict) and item.get("id"):
                    recent_costume_ids.add(str(item["id"]))
            for item in (prev.get("recommended_poses") or []):
                if isinstance(item, dict) and item.get("id"):
                    recent_pose_ids.add(str(item["id"]))
            prev_plan = prev.get("plan") if isinstance(prev.get("plan"), dict) else {}
            for mid in (prev_plan.get("motion_ids") or []):
                if mid:
                    recent_motion_ids.add(str(mid))

        # 从 ai-pose-gallery-zh 本地索引中先拉取宽候选池（24 条）供本地 Agent AI 精选；若未开 CLI 则直接取多样化前 6 条
        costume_pool = self.pose_gallery.recommend_for_text(
            message, kind="costume", limit=24 if use_cli else 6, exclude_ids=recent_costume_ids
        )
        pose_pool = self.pose_gallery.recommend_for_text(
            message, kind="pose", limit=24 if use_cli else 6, exclude_ids=recent_pose_ids
        )
        rec_costumes = costume_pool[:6]
        rec_poses = pose_pool[:6]

        plan = self._heuristic_plan(
            message=message,
            character=char,
            ready_candidates=ready_cands,
            preferred_candidate_id=preferred_cand_id,
            pinned_costumes=pinned_costumes,
            pinned_poses=pinned_poses,
            rec_costumes=rec_costumes,
            rec_poses=rec_poses,
            auto_launch=auto_launch,
        )

        selected_cand = next(
            (c for c in ready_cands if c.get("id") == (plan.get("candidate_id") or preferred_cand_id)),
            None,
        )
        all_motions = self.expression_motions.list_items() if self.expression_motions else []
        ai_picked = False
        cli_used = ""
        cli_error = ""
        video_breakdown_zh = ""
        ai_chosen_motions: list[dict] = []

        # 默认调用用户选中的本地 CLI Agent（AGY / Claude / Codex / Gemini），结合素材视频拆解与 2fps 拼图进行合理推荐与二创编排
        if use_cli:
            try:
                settings = self.load_settings()
                cli_bin = (
                    cli_provider
                    if cli_provider in ("agy", "claude", "codex", "gemini")
                    else (settings.get("gemini_cli_bin") or "agy")
                )
                cli_kind = detect_cli_kind(cli_bin)
                cli_model = (settings.get("gemini_model") or "") if cli_kind == "agy" else ""

                cos_brief = "\n".join(
                    f"- {c['id']}: {c['title']} | 分类={c.get('category', '')} | 摘要={str(c.get('summary_zh') or '')[:40]}"
                    for c in costume_pool
                )
                pose_brief = "\n".join(
                    f"- {p['id']}: {p['title']} | 分类={p.get('category', '')} | 视角={p.get('angle', '')}"
                    for p in pose_pool
                )
                motion_brief = "\n".join(
                    f"- {m['id']}: {m['name']} | 分类={m.get('category', '')} | 节奏={str(m.get('beat_arc_zh') or '')[:44]}"
                    + (" [最近推过尽量轮换]" if m["id"] in recent_motion_ids else "")
                    for m in all_motions[:30]
                )

                source_lines: list[str] = []
                if selected_cand:
                    source_lines.append(
                        f"已选素材视频：《{selected_cand.get('title') or ''}》"
                        f"（时长={selected_cand.get('duration') or 10}s，分辨率={selected_cand.get('resolution') or '未知'}）"
                    )
                    bd = selected_cand.get("breakdown") if isinstance(selected_cand.get("breakdown"), dict) else {}
                    analysis_obj = bd.get("analysis")
                    if analysis_obj:
                        source_lines.append(
                            "该素材视频已有深度拆解报告：\n"
                            + json.dumps(analysis_obj, ensure_ascii=False)[:2200]
                        )
                    elif bd.get("markdown_report"):
                        source_lines.append("该素材视频已有拆解摘要：\n" + str(bd["markdown_report"])[:1600])

                with tempfile.TemporaryDirectory(prefix="mf_director_", ignore_cleanup_errors=True) as tmp_dir:
                    work_dir = Path(tmp_dir)
                    sheet_note = ""
                    raw_sheet = str((selected_cand or {}).get("sheet_path") or "").strip()
                    if raw_sheet and Path(raw_sheet).is_file():
                        dst_sheet = work_dir / "ref_sheet.jpg"
                        shutil.copy2(raw_sheet, dst_sheet)
                        sheet_note = (
                            f"请先用你的视觉读图工具观察本地参考素材视频的 2fps 帧拼图 `{dst_sheet}`（ref_sheet.jpg），"
                            "快速拆解其中的景别机位、动作节奏、灯光场景与情绪爆点，再结合下方候选库做合理二创搭配。\n"
                        )

                    source_block = ("\n".join(source_lines) + "\n") if source_lines else "（本次未绑定素材视频，按用户自然语言做纯原创同类二创）\n"
                    cli_prompt = (
                        "你是 MuseFlow 本地视频工作台的 AI 导演与二创编排助手。请仅输出合法 JSON，不要修改或创建任何文件。\n"
                        + sheet_note
                        + f"用户需求：{message}\n"
                        + f"当前锁定基础人模：{char['name']}（已有 {len(char.get('expression_tiles') or [])} 格表情细节包）\n"
                        + source_block
                        + f"\n【服装参考库候选（仅作人类日常审美与风格软参考，不是 1:1 复刻）】\n{cos_brief or '（无）'}\n"
                        + f"\n【姿势参考库候选（仅作自然人体动作与构图软参考，严禁僵硬摆拍）】\n{pose_brief or '（无）'}\n"
                        + f"\n【表情动作库候选（仅作自然人体微表情节奏软参考，禁止机械照搬）】\n{motion_brief or '（无）'}\n\n"
                        + "编排硬规则：\n"
                        + "1. 服装库、姿势库与表情动作库只是给你的审美与人体原始自然动作参考，绝对不是完全复刻；必须保证动作松弛流畅、符合人体自然动力学和人类审美。\n"
                        + "2. 用户说复刻/只换脸时 mode=exact_replica 且默认 face_only=true；用户说同类二创/穿搭/姿势/原创/结合素材二创时 mode=similar_type 且 face_only=false。\n"
                        + "3. 请先在 video_breakdown_zh 中用 2-3 句中文总结你对素材视频的拆解（机位、节奏、氛围）以及为什么选这套二创搭配。\n"
                        + "4. 请从上方候选 ID 中真实挑选最合理的 picked_costume_ids（3-6 个，最搭的排最前）、picked_pose_ids（3-6 个）和 picked_motion_ids（3 个自然连贯动作，优先避开标记为最近推过的条目）。\n"
                        + "5. 只输出符合 Schema 的合法 JSON。"
                    )
                    raw_reply, cli_meta = _run_cli_headless(
                        cli_bin=cli_bin,
                        model=cli_model,
                        prompt_text=cli_prompt,
                        work_dir=work_dir,
                        schema=DIRECTOR_PLAN_SCHEMA,
                        timeout=60,
                    )
                parsed = _extract_json_block(raw_reply)
                if parsed and isinstance(parsed.get("reply_zh"), str) and parsed["reply_zh"].strip():
                    ai_picked = True
                    cli_used = str((cli_meta or {}).get("cli_kind") or cli_kind)
                    plan["reply_zh"] = parsed["reply_zh"].strip()
                    video_breakdown_zh = str(parsed.get("video_breakdown_zh") or "").strip()
                    if parsed.get("mode") in ("exact_replica", "similar_type"):
                        plan["mode"] = parsed["mode"]
                    if isinstance(parsed.get("face_only"), bool):
                        plan["face_only"] = parsed["face_only"] if plan["mode"] == "exact_replica" else False
                    if isinstance(parsed.get("count"), int):
                        plan["count"] = max(1, min(4, parsed["count"]))
                    if isinstance(parsed.get("duration"), int):
                        plan["duration"] = max(3 if video_model == OMNI else 4, min(15 if video_model == OMNI else 30, parsed["duration"]))
                    if parsed.get("vivacity_level") in ("subtle", "natural", "lively"):
                        plan["vivacity_level"] = parsed["vivacity_level"]
                    if isinstance(parsed.get("idea_zh"), str) and parsed["idea_zh"].strip():
                        plan["idea"] = parsed["idea_zh"].strip()
                    if isinstance(parsed.get("picked_costume_ids"), list):
                        ai_cos = [self.pose_gallery.get_item(str(x)) for x in parsed["picked_costume_ids"]]
                        ai_cos = [x for x in ai_cos if x]
                        if ai_cos:
                            seen_c = {x["id"] for x in ai_cos}
                            rec_costumes = (ai_cos + [x for x in costume_pool if x["id"] not in seen_c])[:6]
                            if not pinned_costumes and (plan["mode"] == "similar_type" or not plan["face_only"]):
                                plan["costume_refs"] = ai_cos[: plan["count"]]
                    if isinstance(parsed.get("picked_pose_ids"), list):
                        ai_poses = [self.pose_gallery.get_item(str(x)) for x in parsed["picked_pose_ids"]]
                        ai_poses = [x for x in ai_poses if x]
                        if ai_poses:
                            seen_p = {x["id"] for x in ai_poses}
                            rec_poses = (ai_poses + [x for x in pose_pool if x["id"] not in seen_p])[:6]
                            if not pinned_poses and plan["mode"] == "similar_type":
                                plan["pose_refs"] = ai_poses[: plan["count"]]
                    if not pinned_motions and isinstance(parsed.get("picked_motion_ids"), list) and self.expression_motions:
                        ai_m = self.expression_motions.get_items_by_ids([str(x) for x in parsed["picked_motion_ids"]])
                        if ai_m:
                            ai_chosen_motions = ai_m[:3]
            except Exception as exc:  # noqa: BLE001
                cli_error = str(exc).splitlines()[0][:180]

        # 若用户已挑选表情动作库胶囊/驱动视频，直接纳入工作流；否则优先用本地 CLI Agent 挑出的自然动作，再回退到历史去重推荐
        chosen_motions = list(pinned_motions)
        if not chosen_motions and ai_chosen_motions and plan["mode"] == "similar_type":
            chosen_motions = ai_chosen_motions
        if not chosen_motions and plan["mode"] == "similar_type" and self.expression_motions:
            chosen_motions = self.expression_motions.recommend_for_text(
                message, limit=3, exclude_ids=recent_motion_ids
            )
        chosen_motion_ids = [m["id"] for m in chosen_motions]
        plan["motion_ids"] = chosen_motion_ids
        plan["motion_names"] = [m["name"] for m in chosen_motions]
        plan["video_model"] = video_model
        plan["video_resolution"] = video_resolution
        if video_model == OMNI:
            plan["duration"] = max(3, min(15, int(plan.get("duration") or 10)))

        # 记录用户消息
        user_msg = {
            "id": f"msg_{uuid.uuid4().hex[:8]}",
            "role": "user",
            "text": message,
            "pinned_costumes": pinned_costumes,
            "pinned_poses": pinned_poses,
            "pinned_motion_names": [m["name"] for m in pinned_motions],
            "time": _now_iso(),
        }
        self._append_msg(user_msg)

        # 第一步：无论是否立刻开跑，先由 AI 创建并持久化一个真实完整的一等工作流（含完整节点、连线、6关QA与iPhone封装）
        gacha = self.get_gacha_engine()
        created_workflow: dict | None = None
        wf_node_labels: list[str] = []
        launch_error = ""
        try:
            created_workflow = gacha.create_workflow_from_spec(
                {
                    "mode": plan["mode"],
                    "face_only": plan["face_only"],
                    "character_id": plan["character_id"],
                    "candidate_id": plan["candidate_id"],
                    "douyin_url": plan["douyin_url"],
                    "idea": plan["idea"],
                    "duration": plan["duration"],
                    "aspect_ratio": "9:16",
                    "natural_vivacity": plan["natural_vivacity"],
                    "vivacity_level": plan["vivacity_level"],
                    "costume_refs": plan["costume_refs"],
                    "pose_refs": plan["pose_refs"],
                    "motion_ids": chosen_motion_ids,
                    "video_model": video_model,
                    "video_resolution": video_resolution,
                    "cli_provider": cli_provider,
                    "dry_run": dry_run,
                    "prompt_engine": prompt_engine,
                }
            )
            wf_node_labels = _summarize_workflow_nodes(created_workflow.get("nodes") or [])
            plan["workflow_id"] = created_workflow["id"]
            plan["workflow_name"] = created_workflow["name"]
            plan["workflow_node_labels"] = wf_node_labels
        except Exception as exc:  # noqa: BLE001
            launch_error = f"创建工作流失败：{exc}"

        # 第二步：若满足一键跑通条件，严格基于刚创建的真实工作流一键启动多卡抽卡！
        started_batch = None
        if created_workflow and plan.get("should_launch"):
            try:
                started_batch = gacha.start_batch_from_workflow(
                    created_workflow["id"],
                    count=plan["count"],
                    costume_refs=plan["costume_refs"],
                    pose_refs=plan["pose_refs"],
                    motion_ids=chosen_motion_ids or None,
                    cli_provider=cli_provider,
                    dry_run=dry_run,
                    prompt_engine=prompt_engine,
                    video_model=video_model,
                    video_resolution=video_resolution,
                )
            except Exception as exc:  # noqa: BLE001
                launch_error = str(exc)

        motion_notice = (
            f"\n已合成动态表情动作连招：{' → '.join(plan['motion_names'])}（彻底替代静态表情图，解除僵硬神态）。"
            if plan.get("motion_names")
            else ""
        )
        wf_notice = ""
        if created_workflow:
            chain_str = " → ".join(wf_node_labels)
            if started_batch:
                wf_notice = f"\n已先自动创建并保存工作流「{created_workflow['name']}」（{chain_str}），并已基于该工作流一键启动 {plan['count']} 张抽卡。"
            else:
                wf_notice = f"\n已先自动创建并保存工作流「{created_workflow['name']}」（{chain_str}）。您可在下方工作流卡片直接点「一键跑通」，或进入画布微调节点后再跑。"

        assistant_msg = {
            "id": f"msg_{uuid.uuid4().hex[:8]}",
            "role": "assistant",
            "text": plan["reply_zh"] + motion_notice + wf_notice + (f"\n（提示：{launch_error}）" if launch_error else ""),
            "video_breakdown_zh": video_breakdown_zh,
            "ai_picked": ai_picked,
            "cli_used": cli_used,
            "cli_error": cli_error,
            "plan": plan,
            "recommended_costumes": rec_costumes,
            "recommended_poses": rec_poses,
            "workflow_id": created_workflow["id"] if created_workflow else "",
            "workflow_name": created_workflow["name"] if created_workflow else "",
            "workflow_node_labels": wf_node_labels,
            "batch_id": started_batch["id"] if started_batch else "",
            "time": _now_iso(),
        }
        self._append_msg(assistant_msg)

        return {
            "ok": True,
            "user_message": user_msg,
            "assistant_message": assistant_msg,
            "plan": plan,
            "ai_picked": ai_picked,
            "cli_used": cli_used,
            "cli_error": cli_error,
            "video_breakdown_zh": video_breakdown_zh,
            "workflow": created_workflow,
            "recommended_costumes": rec_costumes,
            "recommended_poses": rec_poses,
            "batch": started_batch,
            "launch_error": launch_error,
        }
