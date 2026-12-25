# -*- coding: utf-8 -*-
"""对话式 AI 导演与工作流自动编排器：用户只需自然语言对话 + 挑选姿势/服装图，AI 自动组装工作流并触发抽卡。"""

from __future__ import annotations

import datetime
import json
import re
import threading
import uuid
from pathlib import Path
from typing import Callable

from .douyin_parser import extract_douyin_links
from .gacha_engine import GachaBatchEngine
from .gemini_cli import _extract_json_block, _run_cli_headless
from .pose_gallery import PoseGalleryStore

DIRECTOR_PLAN_SCHEMA = {
    "type": "object",
    "properties": {
        "reply_zh": {"type": "string", "description": "给用户的自然、简明中文回复，说明已理解需求、推荐的服装/姿势及工作流编排结果"},
        "mode": {"type": "string", "enum": ["exact_replica", "similar_type"]},
        "face_only": {"type": "boolean"},
        "count": {"type": "integer"},
        "duration": {"type": "integer"},
        "vivacity_level": {"type": "string", "enum": ["subtle", "natural", "lively"]},
        "idea_zh": {"type": "string", "description": "整理后的中文创意与动作节奏方向"},
        "picked_costume_ids": {"type": "array", "items": {"type": "string"}},
        "picked_pose_ids": {"type": "array", "items": {"type": "string"}},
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
        get_gacha_engine_fn: Callable[[], GachaBatchEngine],
        list_characters_fn: Callable[[], list[dict]],
        load_state_fn: Callable[[], dict],
        load_settings_fn: Callable[[], dict],
    ) -> None:
        self.history_file = data_dir / "director_chat.json"
        self.pose_gallery = pose_gallery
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
        if not cand and ready_candidates and (mode == "exact_replica" or any(k in msg for k in ("爆款", "第一条", "最新", "这条", "视频"))):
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

        # 是否只是想先找图/挑图而不立刻开跑
        browse_only = any(k in msg for k in ("只找", "先看看", "先推荐", "先挑", "先帮我找", "别开始", "先不跑"))
        explicit_launch = any(k in msg for k in ("直接跑", "帮我跑", "开始", "生成", "抽卡", "开跑", "出片", "来", "做"))
        should_launch = (auto_launch or explicit_launch) and not browse_only

        # 如果复刻模式既没链接也没现成爆款，先提示选视频
        missing_source_hint = ""
        if mode == "exact_replica" and not douyin_url and not cand:
            should_launch = False
            missing_source_hint = "当前爆款库里还没有已下载的视频，请直接把抖音分享链接发给我或上传一段本地 MP4，我马上为您启动纯净换脸复刻。"

        if mode == "exact_replica":
            mode_desc = "爆款复刻（纯净换脸，保留原片服化道与动作）" if face_only else "爆款复刻（防查重换装版）"
            ref_desc = f"对标原片《{(cand or {}).get('title', douyin_url[:24])}》" if (cand or douyin_url) else "等待提供参考视频"
            reply = (
                missing_source_hint
                or f"已为您编排【{mode_desc}】全自动流水线：人模锁定「{character['name']}」（已开启自然活人去僵与 8 宫格动态表情锚点），{ref_desc}，准备自动生成 {count} 张抽卡并由本地模型 6 关验收。"
            )
        else:
            c_names = "、".join(c["title"][:14] for c in chosen_costumes[:2]) if chosen_costumes else "AI 自动搭配"
            p_names = "、".join(p["title"][:14] for p in chosen_poses[:2]) if chosen_poses else "AI 自动编舞"
            reply = (
                f"已为您编排【同类爆款二创】全自动流水线：基于人模「{character['name']}」结合您的想法，"
                f"从姿势与服装图库为您匹配了参考服装（{c_names}）与参考姿势（{p_names}），将自动产出 {count} 张不同风味的同类型抽卡并经本地模型 6 关验收。"
                f"您也可以直接点选下方任意服装/姿势图替换后再一键开跑。"
            )

        return {
            "reply_zh": reply,
            "mode": mode,
            "face_only": face_only,
            "character_id": character["id"],
            "character_name": character["name"],
            "candidate_id": "" if douyin_url else (cand["id"] if cand else ""),
            "douyin_url": douyin_url,
            "idea": msg,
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
        auto_launch = bool(body.get("auto_launch", True))
        use_cli = bool(body.get("use_cli", False))
        dry_run = bool(body.get("dry_run", False))
        prompt_engine = str(body.get("prompt_engine") or "cli").strip().lower()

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

        # 从 ai-pose-gallery-zh 本地索引中实时检索最匹配的服装 & 姿势卡片供用户直观参考挑选
        rec_costumes = self.pose_gallery.recommend_for_text(message, kind="costume", limit=6)
        rec_poses = self.pose_gallery.recommend_for_text(message, kind="pose", limit=6)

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

        # 可选调用本地 agy CLI 对话式精炼计划（快速失败回退到启发式，保证零卡顿）
        if use_cli:
            try:
                settings = self.load_settings()
                cos_brief = "\n".join(f"- {c['id']}: {c['title']} ({c['category']})" for c in rec_costumes)
                pose_brief = "\n".join(f"- {p['id']}: {p['title']} ({p['category']})" for p in rec_poses)
                cli_prompt = (
                    "你是 MuseFlow 本地视频工作台的 AI 导演助手。请根据用户需求输出 JSON 编排方案（不要修改任何文件）。\n"
                    f"用户说：{message}\n"
                    f"当前人模：{char['name']}（已有 {len(char.get('expression_tiles') or [])} 格表情细节包）\n"
                    f"可选服装参考图：\n{cos_brief}\n"
                    f"可选姿势参考图：\n{pose_brief}\n"
                    "规则：用户说复刻/换脸时 mode=exact_replica 且默认 face_only=true；用户说同类二创/穿搭/姿势/原创时 mode=similar_type 且 face_only=false。"
                    "从上面候选列表中挑选最匹配的 picked_costume_ids 和 picked_pose_ids（各 1-2 个）。只输出合法 JSON。"
                )
                raw_reply, _ = _run_cli_headless(
                    cli_bin=settings["gemini_cli_bin"],
                    model=settings["gemini_model"],
                    prompt_text=cli_prompt,
                    work_dir=Path.cwd(),
                    schema=DIRECTOR_PLAN_SCHEMA,
                    timeout=35,
                )
                parsed = _extract_json_block(raw_reply)
                if parsed and isinstance(parsed.get("reply_zh"), str) and parsed["reply_zh"].strip():
                    plan["reply_zh"] = parsed["reply_zh"].strip()
                    if parsed.get("mode") in ("exact_replica", "similar_type"):
                        plan["mode"] = parsed["mode"]
                    if isinstance(parsed.get("face_only"), bool):
                        plan["face_only"] = parsed["face_only"] if plan["mode"] == "exact_replica" else False
                    if isinstance(parsed.get("count"), int):
                        plan["count"] = max(1, min(4, parsed["count"]))
                    if isinstance(parsed.get("duration"), int):
                        plan["duration"] = max(4, min(30, parsed["duration"]))
                    if parsed.get("vivacity_level") in ("subtle", "natural", "lively"):
                        plan["vivacity_level"] = parsed["vivacity_level"]
                    if isinstance(parsed.get("idea_zh"), str) and parsed["idea_zh"].strip():
                        plan["idea"] = parsed["idea_zh"].strip()
                    if not pinned_costumes and isinstance(parsed.get("picked_costume_ids"), list):
                        ai_cos = [self.pose_gallery.get_item(str(x)) for x in parsed["picked_costume_ids"]]
                        ai_cos = [x for x in ai_cos if x]
                        if ai_cos:
                            plan["costume_refs"] = ai_cos[: plan["count"]]
                    if not pinned_poses and isinstance(parsed.get("picked_pose_ids"), list):
                        ai_poses = [self.pose_gallery.get_item(str(x)) for x in parsed["picked_pose_ids"]]
                        ai_poses = [x for x in ai_poses if x]
                        if ai_poses:
                            plan["pose_refs"] = ai_poses[: plan["count"]]
            except Exception:  # noqa: BLE001
                pass

        # 记录用户消息
        user_msg = {
            "id": f"msg_{uuid.uuid4().hex[:8]}",
            "role": "user",
            "text": message,
            "pinned_costumes": pinned_costumes,
            "pinned_poses": pinned_poses,
            "time": _now_iso(),
        }
        self._append_msg(user_msg)

        # 若满足自动启动条件，直接触发平台全自动抽卡！
        started_batch = None
        launch_error = ""
        if plan.get("should_launch"):
            try:
                started_batch = self.get_gacha_engine().start_batch(
                    {
                        "mode": plan["mode"],
                        "face_only": plan["face_only"],
                        "character_id": plan["character_id"],
                        "candidate_id": plan["candidate_id"],
                        "douyin_url": plan["douyin_url"],
                        "idea": plan["idea"],
                        "count": plan["count"],
                        "duration": plan["duration"],
                        "aspect_ratio": "9:16",
                        "natural_vivacity": plan["natural_vivacity"],
                        "vivacity_level": plan["vivacity_level"],
                        "costume_refs": plan["costume_refs"],
                        "pose_refs": plan["pose_refs"],
                        "dry_run": dry_run,
                        "prompt_engine": prompt_engine,
                    }
                )
            except Exception as exc:  # noqa: BLE001
                launch_error = str(exc)

        assistant_msg = {
            "id": f"msg_{uuid.uuid4().hex[:8]}",
            "role": "assistant",
            "text": plan["reply_zh"] + (f"\n（提示：{launch_error}）" if launch_error else ""),
            "plan": plan,
            "recommended_costumes": rec_costumes,
            "recommended_poses": rec_poses,
            "batch_id": started_batch["id"] if started_batch else "",
            "time": _now_iso(),
        }
        self._append_msg(assistant_msg)

        return {
            "ok": True,
            "user_message": user_msg,
            "assistant_message": assistant_msg,
            "plan": plan,
            "recommended_costumes": rec_costumes,
            "recommended_poses": rec_poses,
            "batch": started_batch,
            "launch_error": launch_error,
        }
