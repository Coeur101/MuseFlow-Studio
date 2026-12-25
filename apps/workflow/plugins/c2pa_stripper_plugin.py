# -*- coding: utf-8 -*-
"""可热插拔视频处理插件：最后一步清除 C2PA / JUMBF / XMP / AIGC 元数据与 H.264/HEVC SEI 溯源包。"""

from __future__ import annotations

from pathlib import Path

from core.video_ops import audit_mp4_c2pa, strip_c2pa_from_mp4

PLUGIN_META = {
    "id": "c2pa_metadata_stripper",
    "name": "C2PA 与 AI 溯源凭证清除器",
    "stage": "package",
    "version": "1.0.0",
    "description": "在成片输出的最后一步无损移除 MP4 中的 C2PA (JUMBF/UUID)、XMP、附加数据轨、AIGC 元数据及 H.264/HEVC SEI 溯源 NAL 单元，并保留纯净 iPhone 18 Pro 相机参数与执行 0 残留回读验证。",
    "builtin": True,
    "default_enabled": True,
    "locked_enabled": False,
    "default_config": {
        "strip_sei_aigc": True,
        "preserve_clean_apple_tags": True,
        "verify_zero_c2pa": True,
    },
}


def run(payload: dict, config: dict, ctx: dict) -> dict:
    action = str(payload.get("action") or "strip").strip().lower()
    in_path = Path(payload["in_path"])
    if action == "audit":
        return {"ok": True, "audit": audit_mp4_c2pa(in_path)}

    out_path = Path(payload.get("out_path") or payload["in_path"])
    return strip_c2pa_from_mp4(
        in_path,
        out_path,
        strip_sei=bool(payload.get("strip_sei", config.get("strip_sei_aigc", True))),
        preserve_clean_apple_tags=bool(
            payload.get("preserve_clean_apple_tags", config.get("preserve_clean_apple_tags", True))
        ),
        verify=bool(payload.get("verify", config.get("verify_zero_c2pa", True))),
    )
