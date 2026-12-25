# -*- coding: utf-8 -*-
"""可插拔视频插件：通用爆款视频 7 维拆解器（桥接通用 Skill `viral-video-deconstructor`）。"""

from __future__ import annotations

from pathlib import Path

from core.viral_analyzer import analyze_viral_video_with_skill

PLUGIN_META = {
    "id": "viral_deconstructor",
    "name": "爆款 7 维拆解（运镜 · 脚本 · 公式）",
    "stage": "analyze",
    "version": "1.0.0",
    "description": "调用独立通用 Skill `viral-video-deconstructor` 提取镜头切点/ASL/音频高潮峰值，并输出运镜分析、逐秒分镜脚本与二创公式。",
    "builtin": True,
    "default_enabled": True,
    "locked_enabled": False,
    "default_config": {"timeout": 210},
}


def run(payload: dict, config: dict, ctx: dict) -> dict:
    bd = analyze_viral_video_with_skill(
        base_dir=Path(ctx["base_dir"]),
        video_path=Path(payload["video_path"]),
        out_dir=Path(payload["out_dir"]),
        title=str(payload.get("title") or "爆款视频"),
        cli_bin=str(payload.get("cli_bin") or "agy"),
        model=str(payload.get("model") or ""),
        timeout=int(config.get("timeout") or 210),
    )
    return {"ok": True, "breakdown": bd}
