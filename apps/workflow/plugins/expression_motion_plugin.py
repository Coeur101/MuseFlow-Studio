# -*- coding: utf-8 -*-
"""可热插拔视频处理插件：表情动作合成引擎（将多段表情动作胶囊/真人驱动视频合成为逐秒去僵微表情时间轴）。"""

from __future__ import annotations

PLUGIN_META = {
    "id": "expression_motion_synthesizer",
    "name": "表情动作合成引擎（去僵时间轴）",
    "stage": "character",
    "version": "1.0.0",
    "description": "将所选表情动作库胶囊或真人驱动视频合成为逐秒微表情+头肩手势动力学表演时间轴，彻底解除静态表情图导致的僵硬假笑，并自动匹配 8 宫格动态锚点。",
    "builtin": True,
    "default_enabled": True,
    "locked_enabled": False,
    "default_config": {
        "insert_breathing_bridges": True,
        "enforce_anatomy_only_image_rule": True,
        "allow_motion_video_driver": True,
    },
}


def run(payload: dict, config: dict, ctx: dict) -> dict:
    """将用户挑选的有序表情动作列表合成为逐秒表演时间轴与 Muse 动力学去僵指令。"""
    items = [it for it in (payload.get("items") or []) if isinstance(it, dict)]
    total_dur = max(4.0, min(30.0, float(payload.get("duration") or 10.0)))
    vivacity_level = str(payload.get("vivacity_level") or "natural").strip().lower()
    use_bridges = bool(config.get("insert_breathing_bridges", True))
    enforce_anatomy_only = bool(config.get("enforce_anatomy_only_image_rule", True))
    allow_video_driver = bool(config.get("allow_motion_video_driver", True))

    if not items:
        return {
            "timeline_zh": "",
            "prompt_block_en": "",
            "segments": [],
            "recommended_tile_keywords": [],
            "motion_driver_video_path": "",
            "motion_driver_sheet_path": "",
            "motion_driver_label": "",
        }

    # 若包含真人驱动视频，取第一条作为 @Video1 动力学驱动源
    driver_item = next(
        (it for it in items if it.get("kind") == "motion_video" and it.get("video_path")),
        None,
    ) if allow_video_driver else None

    # 按权重把总时长分配到每个动作胶囊，形成连贯逐秒表演时间轴
    weights = [max(1.5, float(it.get("duration_sec") or 2.5)) for it in items]
    w_sum = sum(weights) or 1.0
    segments: list[dict] = []
    zh_lines: list[str] = []
    en_lines: list[str] = []
    kw_pool: list[str] = []

    cursor = 0.0
    for idx, it in enumerate(items):
        span = round(total_dur * (weights[idx] / w_sum), 1)
        end_t = total_dur if idx == len(items) - 1 else min(total_dur, round(cursor + span, 1))
        name = str(it.get("name") or f"动作{idx + 1}")
        arc_zh = str(it.get("beat_arc_zh") or name)
        muscle_en = str(it.get("muscle_cue_en") or "").strip()
        hand_en = str(it.get("hand_cue_en") or "").strip()
        for kw in (it.get("recommended_tile_keywords") or []):
            s_kw = str(kw).strip()
            if s_kw and s_kw not in kw_pool:
                kw_pool.append(s_kw)

        segments.append(
            {
                "id": it.get("id", ""),
                "name": name,
                "kind": it.get("kind", "kinetic_preset"),
                "start_sec": round(cursor, 1),
                "end_sec": round(end_t, 1),
                "beat_arc_zh": arc_zh,
            }
        )
        zh_lines.append(f"[{cursor:.1f}s–{end_t:.1f}s] {name}：{arc_zh}")
        bridge = (
            " Finish with a brief 0.3s natural eye blink and relaxed breath transition into the next beat."
            if (use_bridges and idx < len(items) - 1)
            else ""
        )
        en_lines.append(
            f"  - {cursor:.1f}s to {end_t:.1f}s ({name}): {muscle_en} {hand_en}{bridge}".strip()
        )
        cursor = end_t

    header_parts = [
        "DYNAMIC EXPRESSION & ACTION REFERENCE GUIDE (Human Biomechanics & Aesthetic Inspiration Only — NOT rigid 1:1 replication; prioritize natural effortless human motion, relaxed anatomy, and authentic everyday aesthetics over hitting every cue mechanically):"
    ]
    if enforce_anatomy_only:
        header_parts.append(
            "CRITICAL ANTI-STIFFNESS & NATURAL HUMAN PRINCIPLE: Static reference images (@Image1/@Image2) and action/pose library items "
            "exist ONLY as visual references to keep facial anatomy, styling taste, and body rhythm grounded in natural human aesthetics—"
            "NEVER freeze her face into a still photo and NEVER force stiff, exaggerated, or unnatural joint/body poses! "
            "Let movement flow with authentic human biomechanics: spontaneous natural blinks every 2–3s, soft cheek-and-eyelid elasticity, "
            "relaxed shoulders, subtle collarbone breathing, loose hair inertia, and organic transitions—freely soften or blend any cue that would feel robotic."
        )
    if driver_item:
        header_parts.append(
            f"REAL HUMAN MOTION DRIVER (@Video1 — {driver_item.get('name', 'Motion Driver')}): "
            "Extract ONLY the authentic human micro-expression velocity, blink rhythm, lip relaxation, and natural head/neck/shoulder "
            "kinetics from @Video1 so her face feels 100% alive and un-stiff. Strictly DISCARD @Video1's original person identity, "
            "clothing, and background—render @Image1's exact face with the target outfit and background."
        )

    prompt_block_en = "\n".join(header_parts + en_lines)
    if vivacity_level == "lively":
        prompt_block_en += "\nOverall kinetic energy: lively, buoyant, playful rhythmic accents with crisp eye-contact beats."
    elif vivacity_level == "subtle":
        prompt_block_en += "\nOverall kinetic energy: gentle, candid, unhurried breathing rhythm with soft subtle micro-smiles."
    else:
        prompt_block_en += "\nOverall kinetic energy: relaxed candid real-person flow like an unscripted smartphone Douyin clip."

    return {
        "timeline_zh": "\n".join(zh_lines),
        "prompt_block_en": prompt_block_en,
        "segments": segments,
        "recommended_tile_keywords": kw_pool[:6],
        "motion_driver_video_path": str(driver_item.get("video_path") or "") if driver_item else "",
        "motion_driver_sheet_path": str(driver_item.get("sheet_path") or "") if driver_item else "",
        "motion_driver_label": str(driver_item.get("name") or "") if driver_item else "",
    }
