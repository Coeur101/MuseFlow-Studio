# -*- coding: utf-8 -*-
"""可插拔视频插件：上传前 720p/24fps 智能压制（防代理上传超时，关闭后直接透传原视频）。"""

from __future__ import annotations

import subprocess
from pathlib import Path

from core.video_ops import probe_video, summarize_video

PLUGIN_META = {
    "id": "video_upload_optimizer",
    "name": "上传前智能压制 (720p / 24fps)",
    "stage": "preprocess",
    "version": "1.0.0",
    "description": "当参考视频超过阈值体积时自动压制为 Muse 原生 720p/24fps 轻量 MP4，防止上传超时；关闭本插件则直传原始视频。",
    "builtin": True,
    "default_enabled": True,
    "locked_enabled": False,
    "default_config": {
        "max_mb": 1.5,
        "fps": 24,
        "video_bitrate_kbps": 600,
    },
}


def run(payload: dict, config: dict, ctx: dict) -> dict:
    video_path = Path(payload["video_path"])
    work_dir = Path(payload["work_dir"])
    max_bytes = int(float(config.get("max_mb") or 1.5) * 1_000_000)
    if video_path.stat().st_size <= max_bytes:
        return {"ok": True, "output_path": str(video_path), "compressed": False}

    fps = max(15, min(60, int(config.get("fps") or 24)))
    br = max(300, min(4000, int(config.get("video_bitrate_kbps") or 600)))
    summary = summarize_video(probe_video(video_path))
    scale = "720:1280" if summary["height"] >= summary["width"] else "1280:720"
    out_path = work_dir / f"{video_path.stem}_opt.mp4"
    cmd = [
        "ffmpeg",
        "-y",
        "-i",
        str(video_path),
        "-vf",
        f"scale={scale}:force_original_aspect_ratio=decrease,pad={scale}:(ow-iw)/2:(oh-ih)/2",
        "-r",
        str(fps),
        "-c:v",
        "libx264",
        "-preset",
        "fast",
        "-b:v",
        f"{br}k",
        "-maxrate",
        f"{int(br * 1.25)}k",
        "-bufsize",
        f"{int(br * 2)}k",
        "-pix_fmt",
        "yuv420p",
        "-c:a",
        "aac",
        "-b:a",
        "96k",
        "-movflags",
        "+faststart",
        str(out_path),
    ]
    subprocess.run(cmd, check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    return {"ok": True, "output_path": str(out_path), "compressed": True}
