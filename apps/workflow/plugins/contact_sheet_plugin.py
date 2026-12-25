# -*- coding: utf-8 -*-
"""可插拔视频插件：带时间戳逐帧拼图抽帧器（供写词与本地模型 QA 视觉审查）。"""

from __future__ import annotations

from pathlib import Path

from core.video_ops import make_contact_sheet

PLUGIN_META = {
    "id": "contact_sheet_extractor",
    "name": "逐帧时间轴拼图抽帧",
    "stage": "preprocess",
    "version": "1.0.0",
    "description": "将参考视频与生成成片按指定帧率抽取带时间戳的高清网格拼图，用于动作拆解与逐帧验收。",
    "builtin": True,
    "default_enabled": True,
    "locked_enabled": False,
    "default_config": {
        "fps": 2.0,
        "cols": 6,
    },
}


def run(payload: dict, config: dict, ctx: dict) -> dict:
    fps = float(payload.get("fps") or config.get("fps") or 2.0)
    cols = int(payload.get("cols") or config.get("cols") or 6)
    info = make_contact_sheet(Path(payload["video_path"]), Path(payload["output_path"]), fps=fps, cols=cols)
    return {"ok": True, **info}
