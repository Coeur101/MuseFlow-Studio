# -*- coding: utf-8 -*-
"""可插拔视频插件：iPhone 18 Pro 拍摄元数据无损封装器（关闭时直接原样拷贝无损入库）。"""

from __future__ import annotations

from pathlib import Path

from core.video_ops import inject_iphone18pro_metadata

PLUGIN_META = {
    "id": "iphone_metadata_packager",
    "name": "iPhone 18 Pro 拍摄元数据封装",
    "stage": "package",
    "version": "1.0.0",
    "description": "无损重封装 MP4 并写入 iPhone 18 Pro 镜头光圈/快门/ISO/iOS 元数据并回读校验；关闭本插件则直接保留原始纯净 MP4 入库。",
    "builtin": True,
    "default_enabled": True,
    "locked_enabled": False,
    "default_config": {
        "ios_version": "iOS 20.2",
        "aperture": "f/1.78",
        "shutter": "1/60 s",
        "iso": 125,
        "focal_length": "6.765 mm",
        "focal_35mm": "24 mm",
        "exposure_bias": "0.0 EV",
        "white_balance": "Auto",
    },
}


def run(payload: dict, config: dict, ctx: dict) -> dict:
    tags = inject_iphone18pro_metadata(
        Path(payload["in_path"]),
        Path(payload["out_path"]),
        ios_version=str(payload.get("ios_version") or config.get("ios_version") or "iOS 20.2"),
        aperture=str(payload.get("aperture") or config.get("aperture") or "f/1.78"),
        shutter=str(payload.get("shutter") or config.get("shutter") or "1/60 s"),
        iso=int(payload.get("iso") or config.get("iso") or 125),
        focal_length=str(payload.get("focal_length") or config.get("focal_length") or "6.765 mm"),
        focal_35mm=str(payload.get("focal_35mm") or config.get("focal_35mm") or "24 mm"),
        exposure_bias=str(payload.get("exposure_bias") or config.get("exposure_bias") or "0.0 EV"),
        white_balance=str(payload.get("white_balance") or config.get("white_balance") or "Auto"),
    )
    return {"ok": True, "tags": tags}
