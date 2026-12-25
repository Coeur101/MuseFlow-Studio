# -*- coding: utf-8 -*-
"""可插拔视频插件：多宫格表情细节图无损切格器。"""

from __future__ import annotations

from pathlib import Path

from core.video_ops import slice_expression_grid

PLUGIN_META = {
    "id": "expression_grid_slicer",
    "name": "多宫格表情图自动切格",
    "stage": "character",
    "version": "1.0.0",
    "description": "将 4x2 / 3x2 / 2x2 / 3x3 表情细节图自动裁掉接缝并无损拆分为独立高清单人特写锚点，防止分屏泄漏。",
    "builtin": True,
    "default_enabled": True,
    "locked_enabled": False,
    "default_config": {
        "min_edge": 640,
        "max_edge": 1024,
        "trim_ratio": 0.012,
    },
}


def run(payload: dict, config: dict, ctx: dict) -> dict:
    tiles = slice_expression_grid(
        Path(payload["src_image_path"]),
        Path(payload["out_dir"]),
        cols=int(payload.get("cols") or 4),
        rows=int(payload.get("rows") or 2),
        labels=payload.get("labels"),
        min_edge=int(config.get("min_edge") or 640),
        max_edge=int(config.get("max_edge") or 1024),
        trim_ratio=float(config.get("trim_ratio") or 0.012),
    )
    return {"ok": True, "tiles": tiles}
