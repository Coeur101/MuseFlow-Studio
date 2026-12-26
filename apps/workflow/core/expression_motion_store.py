# -*- coding: utf-8 -*-
"""动态表情动作库：支持精选动态微表情动作胶囊、真人驱动视频上传/截取与多段连招合成。"""

from __future__ import annotations

import base64
import datetime
import json
import random
import re
import subprocess
import threading
import uuid
from pathlib import Path
from typing import Callable

from .video_ops import make_contact_sheet, probe_video

DEFAULT_EXPRESSION_MOTIONS: list[dict] = [
    # ---------- 开场钩子 ----------
    {
        "id": "em_hook_brow_smile",
        "kind": "kinetic_preset",
        "category": "开场钩子",
        "name": "轻挑眉甜笑钩子",
        "duration_sec": 2.5,
        "energy": "natural",
        "tags": ["开场", "甜笑", "挑眉", "吸睛", "自然"],
        "beat_arc_zh": "放松微垂眼 → 抬眼直视轻挑眉 → 嘴角自然扬起露齿笑 → 眨眼松弛",
        "recommended_tile_keywords": ["露齿", "甜笑", "微笑"],
        "muscle_cue_en": (
            "Start relaxed with soft downward glance, smoothly lift eyes to lock onto the lens with a subtle 1-beat "
            "eyebrow raise, let a genuine Duchenne smile bloom naturally raising the cheeks and softening the lower eyelids, "
            "then blink organically as the jaw stays relaxed"
        ),
        "hand_cue_en": "Keep shoulders loose with a tiny natural chin lift synced to the opening beat.",
        "builtin": True,
    },
    {
        "id": "em_hook_lean_wink",
        "kind": "kinetic_preset",
        "category": "开场钩子",
        "name": "凑近镜头俏皮 Wink",
        "duration_sec": 2.5,
        "energy": "lively",
        "tags": ["开场", "凑近", "wink", "眨眼", "俏皮", "元气"],
        "beat_arc_zh": "微前倾贴近镜头 → 单眼利落眨眼Wink → 苹果肌扬起歪头笑 → 自然退回",
        "recommended_tile_keywords": ["眨眼", "wink", "俏皮"],
        "muscle_cue_en": (
            "Lean gently 10% closer toward the smartphone lens with sparkling eye contact, execute a crisp playful "
            "single-eye wink where the cheek naturally crinkles upward while the opposite eye stays bright, then smoothly "
            "release into an effortless lively smile as she leans back"
        ),
        "hand_cue_en": "Add a subtle playful tilt of the head (~8 degrees) and buoyant hair sway.",
        "builtin": True,
    },
    {
        "id": "em_hook_lookup_pure",
        "kind": "kinetic_preset",
        "category": "开场钩子",
        "name": "低头抬眼纯欲杀",
        "duration_sec": 3.0,
        "energy": "subtle",
        "tags": ["开场", "纯欲", "抬眼", "清纯", "温柔"],
        "beat_arc_zh": "微低头松弛呼吸 → 慢抬眼睫聚焦镜头 → 唇角微抿轻扬 → 柔和眨眼",
        "recommended_tile_keywords": ["温柔", "浅笑", "自然"],
        "muscle_cue_en": (
            "Begin with chin gently lowered and soft breathing movement in collarbones, slowly lift eyes through lashes "
            "to meet the camera with warm candid clarity, lips softly parted then curving into a gentle unforced smile "
            "with one slow natural blink"
        ),
        "hand_cue_en": "Let loose face-framing hair strands drift naturally as the chin rises.",
        "builtin": True,
    },
    {
        "id": "em_hook_cover_giggle",
        "kind": "kinetic_preset",
        "category": "开场钩子",
        "name": "捂嘴偷笑展颜",
        "duration_sec": 3.0,
        "energy": "lively",
        "tags": ["开场", "偷笑", "害羞", "甜妹", "治愈"],
        "beat_arc_zh": "抬手轻遮唇角眼笑弯 → 轻晃肩偷笑 → 放手展露灿烂露齿笑",
        "recommended_tile_keywords": ["露齿", "甜笑", "俏皮"],
        "muscle_cue_en": (
            "Eyes crinkle into happy crescents first while fingers lightly brush near her lower lip in a candid giggle, "
            "shoulders give a tiny natural chuckle bounce, then hand lowers smoothly revealing a bright authentic open-tooth smile"
        ),
        "hand_cue_en": "Light airy wrist motion near chin without blocking her nose or eyes, then drop smoothly.",
        "builtin": True,
    },
    # ---------- 甜妹灵动 ----------
    {
        "id": "em_sweet_peace_wink",
        "kind": "kinetic_preset",
        "category": "甜妹灵动",
        "name": "眼角比耶 + 单眼 Wink",
        "duration_sec": 2.5,
        "energy": "lively",
        "tags": ["手势舞", "比耶", "wink", "甜妹", "女团"],
        "beat_arc_zh": "手抬至眼角轻比耶 → 卡点俏皮眨眼 → 嘴角微扬露齿 → 顺势滑落",
        "recommended_tile_keywords": ["眨眼", "wink", "甜笑"],
        "muscle_cue_en": (
            "Synchronize a lively horizontal peace sign near the outer eye corner with a spontaneous crisp wink and "
            "asymmetric cheeky smile; keep facial muscles supple and relax immediately after the beat hit"
        ),
        "hand_cue_en": "Clean relaxed fingers (5 distinct natural digits) framing outer eye, wrist flicks down on next beat.",
        "builtin": True,
    },
    {
        "id": "em_sweet_cheek_poke",
        "kind": "kinetic_preset",
        "category": "甜妹灵动",
        "name": "食指轻点脸颊歪头笑",
        "duration_sec": 2.5,
        "energy": "natural",
        "tags": ["戳脸", "歪头", "甜妹", "手势舞", "萌"],
        "beat_arc_zh": "微歪头眼神发亮 → 食指轻点苹果肌 → 脸颊微陷甜笑 → 松弛回正",
        "recommended_tile_keywords": ["手指", "甜笑", "浅笑"],
        "muscle_cue_en": (
            "Tilt head gently to one side with bright warm eye contact as her index fingertip lightly dimples her cheek, "
            "triggering a sweet spontaneous grin with natural cheek lift and a quick double blink"
        ),
        "hand_cue_en": "Soft index finger tap on cheek with curled relaxed remaining fingers, never rigid.",
        "builtin": True,
    },
    {
        "id": "em_sweet_pout_to_smile",
        "kind": "kinetic_preset",
        "category": "甜妹灵动",
        "name": "轻嘟嘴切弯眼甜笑",
        "duration_sec": 2.5,
        "energy": "lively",
        "tags": ["嘟嘴", "卖萌", "反差", "甜妹", "俏皮"],
        "beat_arc_zh": "卡点轻嘟嘴微皱鼻 → 停顿半拍眼神灵动 → 瞬间破功弯眼甜笑",
        "recommended_tile_keywords": ["嘟嘴", "亲亲", "露齿"],
        "muscle_cue_en": (
            "Form an adorable brief subtle pout with a tiny playful nose scrunch and bright inquiring eyes for 0.8s, "
            "then dissolve organically into a radiant crescent-eye smile with natural cheek motion"
        ),
        "hand_cue_en": "Subtle tiny shoulder shrug on the pout beat, releasing fluidly into the smile.",
        "builtin": True,
    },
    {
        "id": "em_sweet_lipsync_groove",
        "kind": "kinetic_preset",
        "category": "甜妹灵动",
        "name": "松弛跟唱微晃律动",
        "duration_sec": 3.5,
        "energy": "natural",
        "tags": ["跟唱", "对口型", "松弛", "居家", "自然"],
        "beat_arc_zh": "随拍左右轻晃肩颈 → 自然轻张唇跟唱节奏 → 句尾带笑意眨眼",
        "recommended_tile_keywords": ["微笑", "惊讶", "自然"],
        "muscle_cue_en": (
            "Perform effortless natural lip-syncing to the music rhythm with soft varied mouth shapes (never wide robotic "
            "gaping), gentle head bobbing, relaxed eye-focus shifts, and candid micro-smiles at phrase endings"
        ),
        "hand_cue_en": "Easy upper-body groove with natural breathing sway and relaxed elbows.",
        "builtin": True,
    },
    # ---------- 纯欲氛围 ----------
    {
        "id": "em_pure_lip_bite",
        "kind": "kinetic_preset",
        "category": "纯欲氛围",
        "name": "轻咬下唇眼神拉丝",
        "duration_sec": 2.5,
        "energy": "natural",
        "tags": ["咬唇", "纯欲", "眼神", "俏皮", "钩人"],
        "beat_arc_zh": "眼神清亮锁镜头 → 轻抿轻咬下唇半秒 → 松口化开羞涩浅笑",
        "recommended_tile_keywords": ["咬唇", "俏皮", "浅笑"],
        "muscle_cue_en": (
            "Maintain luminous eye contact while gently catching her lower lip for a brief 0.7s playful beat, brow soft "
            "and relaxed, then release smoothly into a warm shy smile with a natural blink"
        ),
        "hand_cue_en": "Keep neck supple with a slight 6-degree chin angle change.",
        "builtin": True,
    },
    {
        "id": "em_pure_hair_tuck",
        "kind": "kinetic_preset",
        "category": "纯欲氛围",
        "name": "慢撩耳侧发丝浅笑",
        "duration_sec": 3.0,
        "energy": "subtle",
        "tags": ["撩发", "温柔", "氛围", "国风", "法式"],
        "beat_arc_zh": "眼神柔和轻偏头 → 指尖顺滑撩起耳侧长发 → 露耳廓温柔浅笑",
        "recommended_tile_keywords": ["温柔", "浅笑", "自然"],
        "muscle_cue_en": (
            "Softly turn chin 12 degrees as fingers brush loose dark hair behind one ear, eyes shifting warmly back to "
            "the camera with a calm genuine micro-smile and soft natural blink"
        ),
        "hand_cue_en": "Graceful unhurried finger sweep along temple hair, letting strands fall back naturally.",
        "builtin": True,
    },
    {
        "id": "em_pure_chin_rest",
        "kind": "kinetic_preset",
        "category": "纯欲氛围",
        "name": "轻托下颌歪头凝视",
        "duration_sec": 3.0,
        "energy": "subtle",
        "tags": ["托腮", "歪头", "纯欲", "近景", "甜美"],
        "beat_arc_zh": "手背轻托下颌微倾头 → 眼波流转注视镜头 → 嘴角漾开软甜笑意",
        "recommended_tile_keywords": ["浅笑", "温柔", "微笑"],
        "muscle_cue_en": (
            "Rest fingertips lightly under her jawline with a soft head tilt, letting natural breathing rise and fall "
            "gently while her eyes soften and corners of her lips curl into an unhurried tender smile"
        ),
        "hand_cue_en": "Feather-light hand contact under chin without squishing face contour.",
        "builtin": True,
    },
    {
        "id": "em_pure_breath_gaze",
        "kind": "kinetic_preset",
        "category": "纯欲氛围",
        "name": "呼吸感清澈凝视",
        "duration_sec": 2.5,
        "energy": "subtle",
        "tags": ["清冷", "呼吸感", "原生", "去僵", "自然"],
        "beat_arc_zh": "微张唇轻吐气 → 眼睑自然眨动 → 极淡原生笑意浮现",
        "recommended_tile_keywords": ["自然", "放松", "温柔"],
        "muscle_cue_en": (
            "Hold an effortlessly alive candid gaze with subtle chest-and-shoulder breathing motion, lips softly relaxed "
            "barely parted, natural blinking every 2 seconds, and a whisper-soft organic hint of warmth in the eyes"
        ),
        "hand_cue_en": "Zero rigid posing; natural weight shift between shoulders.",
        "builtin": True,
    },
    # ---------- 甜酷卡点 ----------
    {
        "id": "em_cool_contrast_switch",
        "kind": "kinetic_preset",
        "category": "甜酷卡点",
        "name": "高冷切甜笑反差杀",
        "duration_sec": 3.0,
        "energy": "lively",
        "tags": ["反差", "甜酷", "女团", "卡点", "御姐"],
        "beat_arc_zh": "前拍淡定微抬下巴酷飒凝视 → 重拍微顿 → 骤然绽放灿烂甜笑",
        "recommended_tile_keywords": ["自然", "露齿", "甜笑"],
        "muscle_cue_en": (
            "Hold a poised cool-chic idol expression with slightly lifted chin and calm focused gaze for the first half, "
            "then snap right on the bass drop into an infectious warm open-tooth smile with animated eye crinkles"
        ),
        "hand_cue_en": "Crisp beat-synced shoulder drop transitioning from cool poise into bouncy charm.",
        "builtin": True,
    },
    {
        "id": "em_cool_chin_brow",
        "kind": "kinetic_preset",
        "category": "甜酷卡点",
        "name": "卡点轻抬下巴挑眉",
        "duration_sec": 2.5,
        "energy": "lively",
        "tags": ["挑眉", "酷飒", "卡点", "女团", "律动"],
        "beat_arc_zh": "踩拍微扬下颌 → 单侧轻挑眉带自信浅笑 → 眼神锐利切柔和",
        "recommended_tile_keywords": ["自然", "俏皮", "微笑"],
        "muscle_cue_en": (
            "Pop chin slightly upward on the beat with an effortless confident micro-smirk and subtle one-sided brow "
            "accent, blinking naturally as her neck flows smoothly into the groove"
        ),
        "hand_cue_en": "One hand casually grazing waist/hip with rhythmic upper-torso isolation.",
        "builtin": True,
    },
    {
        "id": "em_cool_shoulder_lookback",
        "kind": "kinetic_preset",
        "category": "甜酷卡点",
        "name": "侧身抖肩回眸一笑",
        "duration_sec": 3.0,
        "energy": "lively",
        "tags": ["侧身", "抖肩", "回眸", "女团", "律动"],
        "beat_arc_zh": "三四分侧身律动抖肩 → 颈部流畅转回镜头 → 明亮回眸甜笑",
        "recommended_tile_keywords": ["露齿", "甜笑", "眨眼"],
        "muscle_cue_en": (
            "Angle torso into a 3/4 side stance hitting two snappy rhythmic shoulder pulses, then glide her head back "
            "over her shoulder toward the camera blooming into a vivid lively smile with airy hair motion"
        ),
        "hand_cue_en": "Rhythmic shoulder isolations with loose flowing hair catching rim light.",
        "builtin": True,
    },
    {
        "id": "em_cool_heart_kiss",
        "kind": "kinetic_preset",
        "category": "甜酷卡点",
        "name": "比心飞吻卡点杀",
        "duration_sec": 2.5,
        "energy": "lively",
        "tags": ["比心", "飞吻", "甜酷", "结尾", "互动"],
        "beat_arc_zh": "胸前快比心眉眼含笑 → 唇边轻送飞吻 → 顺势松弛俏皮一笑",
        "recommended_tile_keywords": ["嘟嘴", "眨眼", "甜笑"],
        "muscle_cue_en": (
            "Beam warmly into the lens while forming a clean chest-level hand heart, follow smoothly with a quick light "
            "blown kiss (soft pursed lips for 0.4s) immediately dissolving into a playful relaxed smile"
        ),
        "hand_cue_en": "Clean finger heart transitioning fluidly to an open-palm kiss toss toward camera.",
        "builtin": True,
    },
    # ---------- 自然互动 ----------
    {
        "id": "em_inter_shy_glance",
        "kind": "kinetic_preset",
        "category": "自然互动",
        "name": "害羞移目再回看镜头",
        "duration_sec": 2.5,
        "energy": "natural",
        "tags": ["害羞", "移目", "活人感", "去僵", "自然"],
        "beat_arc_zh": "轻笑眼神羞涩右移半秒 → 微咬唇或抿笑 → 眼波弯弯回锁镜头",
        "recommended_tile_keywords": ["浅笑", "咬唇", "甜笑"],
        "muscle_cue_en": (
            "Break any robotic staring by glancing shyly off-axis for 0.6s with an embarrassed genuine laugh-crinkle "
            "around her eyes, then sweeping her gaze right back to the camera with candid warmth"
        ),
        "hand_cue_en": "Tiny involuntary head turn accompanying the eye shift, completely unscripted feel.",
        "builtin": True,
    },
    {
        "id": "em_inter_shrug_relax",
        "kind": "kinetic_preset",
        "category": "自然互动",
        "name": "随拍自然耸肩放松笑",
        "duration_sec": 2.5,
        "energy": "natural",
        "tags": ["松弛", "耸肩", "随拍", "生活感", "去僵"],
        "beat_arc_zh": "轻耸双肩气息放松 → 自然吐气轻笑 → 身体随拍回弹",
        "recommended_tile_keywords": ["自然", "甜笑", "微笑"],
        "muscle_cue_en": (
            "Drop tension completely with a casual carefree single-beat shoulder shrug, relaxed open-mouth breathy laugh, "
            "natural blinking, and effortless smartphone-selfie spontaneity"
        ),
        "hand_cue_en": "Loose relaxed arms swaying slightly with the shrug.",
        "builtin": True,
    },
    {
        "id": "em_inter_bangs_sing",
        "kind": "kinetic_preset",
        "category": "自然互动",
        "name": "轻拨刘海自然跟唱",
        "duration_sec": 3.0,
        "energy": "natural",
        "tags": ["拨刘海", "跟唱", "随拍", "日常", "自然"],
        "beat_arc_zh": "抬手轻理鬓角刘海 → 眼神轻松看镜头微唱 → 唇角带松弛笑意",
        "recommended_tile_keywords": ["微笑", "自然", "浅笑"],
        "muscle_cue_en": (
            "Casually adjust a wispy temple hair strand while softly mouthing the beat with relaxed jaw and warm casual "
            "eye contact, as if casually filming a daily Douyin clip in her bedroom"
        ),
        "hand_cue_en": "Natural casual two-finger hair brush near temple, never covering eyes.",
        "builtin": True,
    },
    {
        "id": "em_inter_wave_outro",
        "kind": "kinetic_preset",
        "category": "自然互动",
        "name": "温柔回眸封面定格",
        "duration_sec": 2.5,
        "energy": "natural",
        "tags": ["收尾", "回眸", "温柔", "甜笑", "结尾", "封面定格"],
        "beat_arc_zh": "身体微侧缓停律动 → 眼含暖意微偏头直视 → 自然微笑封面定格（禁止挥手）",
        "recommended_tile_keywords": ["温柔", "浅笑", "自然"],
        "muscle_cue_en": (
            "Decelerate smoothly out of the groove, settling into a calm cover-worthy eye-contact frame with a gentle "
            "unforced smile, one natural blink, and a tiny relaxed head tilt as the clip concludes—never perform a stiff "
            "goodbye wave"
        ),
        "hand_cue_en": "Keep hands naturally relaxed at her sides, collarbone, or gently grazing her hair/chin; strictly NO waving goodbye.",
        "builtin": True,
    },
]

DEFAULT_EXPRESSION_COMBOS: list[dict] = [
    {
        "id": "combo_sweet_viral",
        "name": "纯欲甜妹 · 3段式爆款连招",
        "description": "开场抬眼纯欲吸睛 → 中段戳脸歪头杀 → 害羞移目自然封面定格，彻底消除木头脸与机械挥手",
        "motion_ids": ["em_hook_lookup_pure", "em_sweet_cheek_poke", "em_inter_shy_glance"],
    },
    {
        "id": "combo_gesture_idol",
        "name": "元气手势舞 · 灵动女团连招",
        "description": "凑近Wink抓黄金2秒 → 眼角比耶卡点 → 嘟嘴破功甜笑 → 比心飞吻结尾",
        "motion_ids": ["em_hook_lean_wink", "em_sweet_peace_wink", "em_sweet_pout_to_smile", "em_cool_heart_kiss"],
    },
    {
        "id": "combo_cool_contrast",
        "name": "甜酷反差 · 卡点表情管理",
        "description": "高冷切甜笑反差钩子 → 卡点挑眉 → 侧身抖肩回眸，情绪起伏极强",
        "motion_ids": ["em_cool_contrast_switch", "em_cool_chin_brow", "em_cool_shoulder_lookback"],
    },
    {
        "id": "combo_casual_daily",
        "name": "居家活人感 · 松弛随拍连招",
        "description": "轻挑眉甜笑 → 拨刘海松弛跟唱 → 随拍耸肩笑，最像真实手机自拍",
        "motion_ids": ["em_hook_brow_smile", "em_inter_bangs_sing", "em_sweet_lipsync_groove", "em_inter_shrug_relax"],
    },
    {
        "id": "combo_guofeng_soft",
        "name": "国风温柔 · 氛围回眸连招",
        "description": "呼吸感凝视 → 慢撩发丝浅笑 → 轻托下颌歪头自然定格",
        "motion_ids": ["em_pure_breath_gaze", "em_pure_hair_tuck", "em_pure_chin_rest"],
    },
]


def _now_iso() -> str:
    return datetime.datetime.now().astimezone().isoformat(timespec="seconds")


class ExpressionMotionStore:
    """持久化表情动作库：内置 20 个动态表演动作单元 + 支持上传/截取真人表情动作驱动视频。"""

    def __init__(self, data_dir: Path, path_to_web_url_fn: Callable[[str], str], plugins=None) -> None:
        self.data_dir = data_dir
        self.path_to_web_url = path_to_web_url_fn
        self.plugins = plugins
        self.lib_file = data_dir / "expression_motion_lib.json"
        self.clips_dir = data_dir / "expression_motion_clips"
        self._lock = threading.RLock()
        self.data_dir.mkdir(parents=True, exist_ok=True)
        self.clips_dir.mkdir(parents=True, exist_ok=True)
        if not self.lib_file.exists():
            self.lib_file.write_text(json.dumps({"custom_items": []}, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    def _load_custom(self) -> list[dict]:
        with self._lock:
            try:
                raw = json.loads(self.lib_file.read_text(encoding="utf-8"))
                items = raw.get("custom_items") if isinstance(raw, dict) else []
                return items if isinstance(items, list) else []
            except Exception:  # noqa: BLE001
                return []

    def _save_custom(self, items: list[dict]) -> None:
        with self._lock:
            tmp = self.lib_file.with_suffix(".tmp")
            tmp.write_text(
                json.dumps({"updated_at": _now_iso(), "custom_items": items}, ensure_ascii=False, indent=2) + "\n",
                encoding="utf-8",
            )
            tmp.replace(self.lib_file)

    def _hydrate(self, item: dict) -> dict:
        row = dict(item)
        vp = str(row.get("video_path") or "")
        tp = str(row.get("thumb_path") or "")
        sp = str(row.get("sheet_path") or "")
        row["video_url"] = self.path_to_web_url(vp) if vp and Path(vp).exists() else ""
        row["thumb_url"] = self.path_to_web_url(tp) if tp and Path(tp).exists() else ""
        row["sheet_url"] = self.path_to_web_url(sp) if sp and Path(sp).exists() else ""
        return row

    def list_items(self) -> list[dict]:
        customs = [self._hydrate(x) for x in self._load_custom()]
        builtins = [self._hydrate(x) for x in DEFAULT_EXPRESSION_MOTIONS]
        return customs + builtins

    def list_library(self) -> dict:
        items = self.list_items()
        cat_counts: dict[str, int] = {}
        for it in items:
            c = str(it.get("category") or "其他")
            cat_counts[c] = cat_counts.get(c, 0) + 1
        ordered_cats = ["真人驱动视频", "开场钩子", "甜妹灵动", "纯欲氛围", "甜酷卡点", "自然互动"]
        categories = []
        for c in ordered_cats:
            if cat_counts.get(c, 0) > 0:
                categories.append({"name": c, "count": cat_counts.pop(c)})
        for c, cnt in sorted(cat_counts.items(), key=lambda x: -x[1]):
            categories.append({"name": c, "count": cnt})
        return {
            "items": items,
            "categories": categories,
            "combos": DEFAULT_EXPRESSION_COMBOS,
            "total": len(items),
        }

    def get_items_by_ids(self, ids: list[str]) -> list[dict]:
        by_id = {it["id"]: it for it in self.list_items()}
        out: list[dict] = []
        for raw_id in (ids or []):
            it = by_id.get(str(raw_id).strip())
            if it:
                out.append(it)
        return out

    def recommend_for_text(
        self,
        text: str,
        limit: int = 3,
        *,
        exclude_ids: set[str] | list[str] | None = None,
    ) -> list[dict]:
        """按用户中文需求并结合历史去重，自动推荐多样化且自然连贯的「开场 → 中段 → 收尾」动态表情动作组合。"""
        q = (text or "").lower()
        excluded = {str(x) for x in (exclude_ids or []) if x}
        all_items = self.list_items()
        if not all_items:
            return []

        # 为不同风格方向准备关键词加权，而非锁死单一静态组合，确保连续对话有新鲜变化
        vibe_boosts: list[tuple[tuple[str, ...], str, tuple[str, ...]]] = [
            (("国风", "汉服", "旗袍", "温柔", "仙", "古风"), "combo_guofeng_soft", ("温柔", "浅笑", "含蓄", "垂眸", "撩发", "回眸")),
            (("甜酷", "御姐", "高冷", "反差", "酷", "辣妹"), "combo_cool_contrast", ("反差", "挑眉", "甜酷", "微抬", "自信", "轻笑")),
            (("手势舞", "女团", "元气", "wink", "眨眼", "比心", "活泼"), "combo_gesture_idol", ("眨眼", "手势", "元气", "比心", "歪头", "露齿")),
            (("居家", "随拍", "松弛", "日常", "自然", "跟唱"), "combo_casual_daily", ("松弛", "自然", "居家", "微笑", "轻晃", "随拍")),
        ]
        matched_combo_ids: set[str] = set()
        vibe_words: list[str] = []
        for triggers, cid, words in vibe_boosts:
            if any(k in q for k in triggers):
                vibe_words.extend(words)
                combo = next((c for c in DEFAULT_EXPRESSION_COMBOS if c["id"] == cid), None)
                if combo:
                    matched_combo_ids.update(combo["motion_ids"])

        raw_tokens = [tok for tok in re.split(r"[\s,，。、/+]+", q) if len(tok) >= 2]
        scored: list[tuple[float, dict]] = []
        for it in all_items:
            blob = " ".join([it.get("name", ""), it.get("category", ""), it.get("beat_arc_zh", ""), *it.get("tags", [])]).lower()
            sc = 0.0
            sc += sum(3.0 for tok in raw_tokens if tok in blob)
            sc += sum(2.0 for w in vibe_words if w in blob)
            if it["id"] in matched_combo_ids:
                sc += 2.5
            if it.get("kind") == "motion_video":
                sc += 1.0
            # 最近对话已推荐过的动作大幅降权，鼓励轮换不同自然动作
            if it["id"] in excluded:
                sc -= 10.0
            # 轻微随机扰动，避免同等分值每次固定排最前
            sc += random.uniform(0.0, 1.8)
            scored.append((sc, it))

        scored.sort(key=lambda x: x[0], reverse=True)
        chosen: list[dict] = []
        used_cats: set[str] = set()
        leftovers: list[dict] = []
        for _, it in scored:
            cat = str(it.get("category") or "")
            if cat and cat not in used_cats:
                chosen.append(it)
                used_cats.add(cat)
            else:
                leftovers.append(it)
            if len(chosen) >= limit:
                break
        for it in leftovers:
            if len(chosen) >= limit:
                break
            chosen.append(it)
        return chosen[:limit]

    def _extract_video_previews(self, video_path: Path, uid: str) -> tuple[Path, Path, float]:
        thumb_path = self.clips_dir / f"{uid}_thumb.jpg"
        sheet_path = self.clips_dir / f"{uid}_sheet.jpg"
        subprocess.run(
            [
                "ffmpeg",
                "-y",
                "-ss",
                "0.4",
                "-i",
                str(video_path),
                "-frames:v",
                "1",
                "-vf",
                "scale='min(480,iw)':-2:flags=lanczos",
                "-q:v",
                "3",
                str(thumb_path),
            ],
            check=False,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        if not thumb_path.exists():
            subprocess.run(
                ["ffmpeg", "-y", "-i", str(video_path), "-frames:v", "1", "-q:v", "3", str(thumb_path)],
                check=False,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
        if self.plugins and self.plugins.is_enabled("contact_sheet_extractor"):
            info = self.plugins.invoke("contact_sheet_extractor", {"video_path": str(video_path), "output_path": str(sheet_path), "fps": 2.0})
            dur = float((info.get("summary") or {}).get("duration") or 6.0)
        else:
            info = make_contact_sheet(video_path, sheet_path, fps=2.0)
            dur = float((info.get("summary") or {}).get("duration") or 6.0)
        if dur <= 0:
            try:
                dur = float((probe_video(video_path) or {}).get("duration") or 6.0)
            except Exception:  # noqa: BLE001
                dur = 6.0
        return thumb_path, sheet_path, round(dur, 1)

    def upload_motion_video(
        self,
        *,
        name: str,
        data_url: str,
        filename: str = "motion.mp4",
        category: str = "真人驱动视频",
        beat_arc_zh: str = "",
        tags: list[str] | None = None,
    ) -> dict:
        if "," not in data_url:
            raise ValueError("请上传有效的 MP4/MOV/WEBM 视频文件")
        uid = f"em_vid_{uuid.uuid4().hex[:8]}"
        ext = Path(filename or "motion.mp4").suffix.lower()
        if ext not in (".mp4", ".mov", ".webm", ".m4v"):
            ext = ".mp4"
        raw_path = self.clips_dir / f"{uid}_raw{ext}"
        out_mp4 = self.clips_dir / f"{uid}.mp4"
        raw_path.write_bytes(base64.b64decode(data_url.split(",", 1)[1]))
        try:
            # 统一转码为轻量化 H.264 24/30fps MP4，确保 Muse Video 2.0 秒传稳定驱动
            subprocess.run(
                [
                    "ffmpeg",
                    "-y",
                    "-i",
                    str(raw_path),
                    "-t",
                    "15",
                    "-vf",
                    "scale='min(720,iw)':-2:flags=lanczos",
                    "-c:v",
                    "libx264",
                    "-preset",
                    "veryfast",
                    "-crf",
                    "24",
                    "-pix_fmt",
                    "yuv420p",
                    "-movflags",
                    "+faststart",
                    "-c:a",
                    "aac",
                    "-b:a",
                    "96k",
                    str(out_mp4),
                ],
                check=True,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
        finally:
            raw_path.unlink(missing_ok=True)

        thumb_path, sheet_path, dur = self._extract_video_previews(out_mp4, uid)
        rec = {
            "id": uid,
            "kind": "motion_video",
            "category": category or "真人驱动视频",
            "name": (name or Path(filename).stem or "真人表情驱动片段").strip()[:32],
            "duration_sec": dur,
            "energy": "natural",
            "tags": [str(t).strip() for t in (tags or ["真人驱动", "去僵直驱", "自定义"]) if str(t).strip()][:6],
            "beat_arc_zh": beat_arc_zh.strip() or f"真人实拍表情动作驱动视频（{dur}s）· 真实微表情眨眼与头肩惯性直驱",
            "recommended_tile_keywords": ["露齿", "微笑", "自然"],
            "muscle_cue_en": (
                "Follow ONLY the authentic human micro-expression timing, organic blink cadence, lip relaxation, and "
                "head-neck-shoulder rhythm from the motion driving video @Video1 while strictly preserving @Image1's face identity"
            ),
            "hand_cue_en": "Adopt natural upper-body and hand timing from @Video1 with organic fluidity.",
            "video_path": str(out_mp4),
            "thumb_path": str(thumb_path),
            "sheet_path": str(sheet_path),
            "builtin": False,
            "created_at": _now_iso(),
        }
        customs = self._load_custom()
        customs.insert(0, rec)
        self._save_custom(customs)
        return self._hydrate(rec)

    def clip_from_video(
        self,
        *,
        source_video_path: Path,
        name: str,
        start_sec: float = 0.0,
        duration_sec: float = 6.0,
        category: str = "真人驱动视频",
        beat_arc_zh: str = "",
        source_title: str = "",
        source_candidate_id: str = "",
        tags: list[str] | None = None,
        muscle_cue_en: str = "",
        hand_cue_en: str = "",
        dedupe_by_candidate: bool = False,
    ) -> dict:
        if not source_video_path.exists():
            raise ValueError("来源视频文件不存在")
        start = max(0.0, float(start_sec or 0.0))
        dur = max(2.5, min(15.0, float(duration_sec or 6.0)))
        uid = f"em_clip_{uuid.uuid4().hex[:8]}"
        out_mp4 = self.clips_dir / f"{uid}.mp4"
        subprocess.run(
            [
                "ffmpeg",
                "-y",
                "-ss",
                f"{start:.2f}",
                "-i",
                str(source_video_path),
                "-t",
                f"{dur:.2f}",
                "-vf",
                "scale='min(720,iw)':-2:flags=lanczos",
                "-c:v",
                "libx264",
                "-preset",
                "veryfast",
                "-crf",
                "24",
                "-pix_fmt",
                "yuv420p",
                "-movflags",
                "+faststart",
                "-c:a",
                "aac",
                "-b:a",
                "96k",
                str(out_mp4),
            ],
            check=True,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        thumb_path, sheet_path, actual_dur = self._extract_video_previews(out_mp4, uid)
        rec = {
            "id": uid,
            "kind": "motion_video",
            "category": category or "真人驱动视频",
            "name": (name or f"截取动作 · {source_title[:12]}").strip()[:32],
            "duration_sec": actual_dur,
            "energy": "natural",
            "tags": [str(t).strip() for t in (tags or ["爆款截取", "真人驱动", "去僵直驱"]) if str(t).strip()][:6],
            "beat_arc_zh": beat_arc_zh.strip()
            or f"截取自《{source_title[:16] or source_video_path.stem}》{start:.1f}s–{start + actual_dur:.1f}s 真人微表情动作驱动",
            "recommended_tile_keywords": ["露齿", "微笑", "眨眼"],
            "muscle_cue_en": muscle_cue_en.strip()
            or (
                "Drive ONLY natural human micro-expression timing, blink cadence, head tilt rhythm, and organic shoulder "
                "follow-through from @Video1 while strictly locking face identity to @Image1 and replacing outfit/background"
            ),
            "hand_cue_en": hand_cue_en.strip() or "Follow natural hand and head kinetic flow from @Video1.",
            "video_path": str(out_mp4),
            "thumb_path": str(thumb_path),
            "sheet_path": str(sheet_path),
            "source_candidate_id": source_candidate_id.strip(),
            "source_title": source_title.strip(),
            "builtin": False,
            "created_at": _now_iso(),
        }
        customs = self._load_custom()
        if dedupe_by_candidate and source_candidate_id.strip():
            kept = []
            for old in customs:
                if str(old.get("source_candidate_id") or "").strip() == source_candidate_id.strip():
                    for k in ("video_path", "thumb_path", "sheet_path"):
                        op = old.get(k)
                        if op and Path(op).exists():
                            Path(op).unlink(missing_ok=True)
                    continue
                kept.append(old)
            customs = kept
        customs.insert(0, rec)
        self._save_custom(customs)
        return self._hydrate(rec)

    def delete_item(self, item_id: str) -> tuple[bool, str]:
        with self._lock:
            customs = self._load_custom()
            target = next((x for x in customs if x.get("id") == item_id), None)
            if not target:
                return False, "内置动作不可删除，或条目不存在"
            for k in ("video_path", "thumb_path", "sheet_path"):
                p = target.get(k)
                if p and Path(p).exists():
                    Path(p).unlink(missing_ok=True)
            customs = [x for x in customs if x.get("id") != item_id]
            self._save_custom(customs)
            return True, ""
