# -*- coding: utf-8 -*-
"""可插拔视频插件：本地模型强制 6 关视觉 QA 门禁（安全锁定，禁止人工绕过）。"""

from __future__ import annotations

from pathlib import Path

from core.gemini_cli import review_video_with_gemini

PLUGIN_META = {
    "id": "local_model_qa_gate",
    "name": "本地模型强制 6 关 QA 验收",
    "stage": "qa",
    "version": "1.0.0",
    "description": "强制调用本机 CLI 多模态模型对成片执行 QA-1..QA-6 逐帧审核并签发 SHA-256 防伪凭证（系统安全锁定不可关闭）。",
    "builtin": True,
    "default_enabled": True,
    "locked_enabled": True,
    "default_config": {
        "timeout": 240,
    },
}


def run(payload: dict, config: dict, ctx: dict) -> dict:
    qa_res = review_video_with_gemini(
        cli_bin=str(payload["cli_bin"]),
        model=str(payload.get("model") or ""),
        ref_sheet_path=Path(payload["ref_sheet_path"]) if payload.get("ref_sheet_path") else None,
        qa_sheet_path=Path(payload["qa_sheet_path"]),
        face_model_path=Path(payload["face_model_path"]),
        current_prompt=str(payload.get("current_prompt") or ""),
        generation_mode=str(payload.get("generation_mode") or "exact_replica"),
        expression_ref_paths=[Path(p) for p in (payload.get("expression_ref_paths") or []) if p],
        expression_sheet_path=Path(payload["expression_sheet_path"]) if payload.get("expression_sheet_path") else None,
        natural_vivacity=bool(payload.get("natural_vivacity", True)),
        face_only=bool(payload.get("face_only", False)),
        raw_video_path=Path(payload["raw_video_path"]) if payload.get("raw_video_path") else None,
        timeout=int(config.get("timeout") or 240),
        cli_provider=str(payload.get("cli_provider") or ""),
        custom_args_template=str(payload.get("custom_args_template") or ""),
        on_event=payload.get("on_event"),
    )
    return {"ok": True, "qa": qa_res}
