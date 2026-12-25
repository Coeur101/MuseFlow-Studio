# -*- coding: utf-8 -*-
"""可插拔视频插件：抖音无水印解析下载器。"""

from __future__ import annotations

from pathlib import Path

from core.douyin_parser import parse_and_download_douyin

PLUGIN_META = {
    "id": "douyin_watermark_free",
    "name": "抖音无水印解析下载",
    "stage": "ingest",
    "version": "1.0.0",
    "description": "自动识别抖音短链与分享口令，拉取最高画质无水印 MP4 并提取点赞、作者与话题标签。",
    "builtin": True,
    "default_enabled": True,
    "locked_enabled": False,
    "default_config": {},
}


def run(payload: dict, config: dict, ctx: dict) -> dict:
    url = str(payload.get("url") or "").strip()
    out_dir = Path(payload["out_dir"])
    res = parse_and_download_douyin(url, out_dir)
    return {"ok": True, "result": res}
