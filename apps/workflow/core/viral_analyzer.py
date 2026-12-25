# -*- coding: utf-8 -*-
"""调用通用 Skill `viral-video-deconstructor` 对任意爆款视频执行全维拆解（镜头切点/音频峰值取证 + 运镜分析 + 逐秒分镜脚本 + 二创公式）。"""

from __future__ import annotations

import datetime
import json
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from .gemini_cli import _extract_json_block, _run_cli_headless

VIRAL_BREAKDOWN_SCHEMA = {
    "type": "object",
    "properties": {
        "genre_positioning": {
            "type": "object",
            "properties": {
                "track": {"type": "string"},
                "target_audience": {"type": "string"},
                "emotional_value": {"type": "string"},
                "viral_drivers": {"type": "array", "items": {"type": "string"}},
            },
            "required": ["track", "target_audience", "emotional_value", "viral_drivers"],
        },
        "hook_3s": {
            "type": "object",
            "properties": {
                "visual_hook": {"type": "string"},
                "text_hook": {"type": "string"},
                "audio_hook": {"type": "string"},
                "stop_scroll_reason": {"type": "string"},
            },
            "required": ["visual_hook", "text_hook", "audio_hook", "stop_scroll_reason"],
        },
        "camera_cinematography": {
            "type": "object",
            "properties": {
                "shot_size_progression": {"type": "string"},
                "camera_angles": {"type": "string"},
                "camera_movements": {"type": "string"},
                "lighting_and_color": {"type": "string"},
                "visual_texture": {"type": "string"},
            },
            "required": [
                "shot_size_progression",
                "camera_angles",
                "camera_movements",
                "lighting_and_color",
                "visual_texture",
            ],
        },
        "shot_script": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "shot_no": {"type": "string"},
                    "time_range": {"type": "string"},
                    "framing_angle": {"type": "string"},
                    "camera_move_transition": {"type": "string"},
                    "visual_action": {"type": "string"},
                    "caption_or_voiceover": {"type": "string"},
                    "retention_role": {"type": "string"},
                },
                "required": [
                    "shot_no",
                    "time_range",
                    "framing_angle",
                    "camera_move_transition",
                    "visual_action",
                    "caption_or_voiceover",
                    "retention_role",
                ],
            },
        },
        "editing_and_audio_pacing": {
            "type": "object",
            "properties": {
                "cut_rhythm_summary": {"type": "string"},
                "beat_sync_points": {"type": "array", "items": {"type": "string"}},
                "captions_detected": {"type": "string"},
            },
            "required": ["cut_rhythm_summary", "beat_sync_points", "captions_detected"],
        },
        "remix_formula": {
            "type": "object",
            "properties": {
                "keep_invariants": {"type": "array", "items": {"type": "string"}},
                "swap_variables": {"type": "array", "items": {"type": "string"}},
                "adaptation_ideas": {
                    "type": "array",
                    "items": {
                        "type": "object",
                        "properties": {
                            "title": {"type": "string"},
                            "angle": {"type": "string"},
                            "opening_hook": {"type": "string"},
                            "script_outline": {"type": "string"},
                        },
                        "required": ["title", "angle", "opening_hook", "script_outline"],
                    },
                },
                "director_brief_zh": {"type": "string"},
            },
            "required": ["keep_invariants", "swap_variables", "adaptation_ideas", "director_brief_zh"],
        },
        "summary_zh": {"type": "string"},
    },
    "required": [
        "genre_positioning",
        "hook_3s",
        "camera_cinematography",
        "shot_script",
        "editing_and_audio_pacing",
        "remix_formula",
        "summary_zh",
    ],
}


def locate_skill_forensics_script(base_dir: Path) -> Path:
    """定位通用 Skill `viral-video-deconstructor` 的确定性取证脚本（工作区优先，其次全局用户 Skill 目录）。"""
    candidates = [
        base_dir.parent / ".agents" / "skills" / "viral-video-deconstructor" / "scripts" / "video_forensics.py",
        Path.home() / ".gemini" / "config" / "skills" / "viral-video-deconstructor" / "scripts" / "video_forensics.py",
        Path.home() / ".agents" / "skills" / "viral-video-deconstructor" / "scripts" / "video_forensics.py",
    ]
    for p in candidates:
        if p.exists() and p.is_file():
            return p
    raise FileNotFoundError("未找到通用 Skill 脚本 viral-video-deconstructor/scripts/video_forensics.py")


def render_breakdown_markdown(title: str, forensics: dict, analysis: dict) -> str:
    st = forensics.get("stream") or {}
    sc = forensics.get("scenes") or {}
    au = forensics.get("audio") or {}
    gp = analysis.get("genre_positioning") or {}
    hk = analysis.get("hook_3s") or {}
    cm = analysis.get("camera_cinematography") or {}
    ep = analysis.get("editing_and_audio_pacing") or {}
    rf = analysis.get("remix_formula") or {}
    shots = analysis.get("shot_script") or []

    peaks_str = ", ".join(f"{t}s" for t in (au.get("peak_timestamps") or [])) or "无明显突变峰值"
    lines = [
        f"# 爆款视频全维拆解报告：{title}",
        "",
        f"> 总结：{analysis.get('summary_zh', '')}",
        "",
        "## 1. 基础技术与剪辑节奏指标（客观取证）",
        f"- 时长 / 分辨率 / 画幅：`{st.get('duration', 0)}s` / `{st.get('resolution', '-')}` / `{st.get('aspect_ratio', '-')}`（{st.get('fps', 0)} fps）",
        f"- 镜头数 / 平均镜头时长（ASL）：`{sc.get('shot_count', 1)}` 镜 / `{sc.get('avg_shot_length_sec', 0)}s`（{sc.get('pacing_style', '-')}）",
        f"- 音频能量峰值秒点：`{peaks_str}`",
        "",
        "## 2. 爆款基因与赛道定位",
        f"- 赛道定位：{gp.get('track', '')}",
        f"- 目标受众：{gp.get('target_audience', '')}",
        f"- 核心情绪价值：{gp.get('emotional_value', '')}",
        f"- 互动与完播诱因：{'；'.join(gp.get('viral_drivers') or [])}",
        "",
        "## 3. 黄金 3 秒钩子拆解（0s - 3s）",
        f"- 视觉钩子：{hk.get('visual_hook', '')}",
        f"- 文案/字幕钩子：{hk.get('text_hook', '')}",
        f"- 听觉/节奏钩子：{hk.get('audio_hook', '')}",
        f"- 止滑留存原理：{hk.get('stop_scroll_reason', '')}",
        "",
        "## 4. 运镜与视听语言分析",
        f"- 景别变化策略：{cm.get('shot_size_progression', '')}",
        f"- 机位与角度：{cm.get('camera_angles', '')}",
        f"- 运镜与转场手法：{cm.get('camera_movements', '')}",
        f"- 光线与色调：{cm.get('lighting_and_color', '')}",
        f"- 画面质感风格：{cm.get('visual_texture', '')}",
        "",
        "## 5. 逐镜头分镜与脚本表",
        "| 镜号 | 时间段 | 景别/机位 | 运镜与转场 | 画面主体与核心动作 | 字幕/口播 | 节奏与留存作用 |",
        "| :--- | :--- | :--- | :--- | :--- | :--- | :--- |",
    ]
    esc = lambda v: str(v or "-").replace("|", "\\|").replace("\n", " ").strip()
    for row in shots:
        lines.append(
            f"| {esc(row.get('shot_no'))} | {esc(row.get('time_range'))} | {esc(row.get('framing_angle'))} | "
            f"{esc(row.get('camera_move_transition'))} | {esc(row.get('visual_action'))} | "
            f"{esc(row.get('caption_or_voiceover'))} | {esc(row.get('retention_role'))} |"
        )

    lines.extend(
        [
            "",
            "## 6. 剪辑节奏与音频卡点",
            f"- 节奏规律：{ep.get('cut_rhythm_summary', '')}",
            f"- 关键卡点：{'；'.join(ep.get('beat_sync_points') or [])}",
            f"- 检测到字幕/水印：{ep.get('captions_detected', '无')}",
            "",
            "## 7. 可复用「同类爆款二创公式」",
            f"- 不变爆款骨架：{'；'.join(rf.get('keep_invariants') or [])}",
            f"- 可替换去重变量：{'；'.join(rf.get('swap_variables') or [])}",
            f"- 一句话二创导演指令：{rf.get('director_brief_zh', '')}",
            "",
        ]
    )
    for idx, idea in enumerate(rf.get("adaptation_ideas") or [], start=1):
        lines.append(f"### 原创改编方案 {idx}：{idea.get('title', '')}")
        lines.append(f"- 切入角度：{idea.get('angle', '')}")
        lines.append(f"- 黄金前 3 秒钩子：{idea.get('opening_hook', '')}")
        lines.append(f"- 分镜大纲：{idea.get('script_outline', '')}")
        lines.append("")
    return "\n".join(lines)


def analyze_viral_video_with_skill(
    *,
    base_dir: Path,
    video_path: Path,
    out_dir: Path,
    title: str,
    cli_bin: str,
    model: str,
    timeout: int = 210,
) -> dict:
    """运行通用 Skill 取证脚本 + 本地 CLI 视觉模型，输出完整的 7 维爆款拆解报告（含运镜、分镜脚本与二创公式）。"""
    script_path = locate_skill_forensics_script(base_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    proc = subprocess.run(
        [sys.executable, str(script_path), "--input", str(video_path), "--out-dir", str(out_dir)],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=90,
    )
    if proc.returncode != 0:
        raise RuntimeError(f"视频取证脚本执行失败: {(proc.stderr or proc.stdout)[-500:]}")

    forensics_file = out_dir / "forensics.json"
    forensics = json.loads(forensics_file.read_text(encoding="utf-8"))
    timeline_path = Path(str(((forensics.get("artifacts") or {}).get("timeline_sheet") or {}).get("path") or ""))
    keyframes_path = Path(str(((forensics.get("artifacts") or {}).get("shot_keyframes") or {}).get("path") or ""))

    with tempfile.TemporaryDirectory(prefix="agy_viral_decon_", ignore_cleanup_errors=True) as tmp:
        work = Path(tmp)
        file_list: list[str] = []
        if keyframes_path.exists():
            dst_kf = work / "shot_keyframes.jpg"
            shutil.copy2(keyframes_path, dst_kf)
            file_list.append(f"1. Golden-3s & per-shot keyframes (`shot_keyframes.jpg`): `{dst_kf}`")
        if timeline_path.exists():
            dst_tl = work / "timeline_sheet.jpg"
            shutil.copy2(timeline_path, dst_tl)
            file_list.append(f"2. Timestamped full-timeline contact sheet (`timeline_sheet.jpg`): `{dst_tl}`")

        st = forensics.get("stream") or {}
        sc = forensics.get("scenes") or {}
        au = forensics.get("audio") or {}
        forensics_brief = json.dumps(
            {
                "title": title,
                "duration": st.get("duration"),
                "resolution": st.get("resolution"),
                "aspect_ratio": st.get("aspect_ratio"),
                "fps": st.get("fps"),
                "shot_count": sc.get("shot_count"),
                "avg_shot_length_sec": sc.get("avg_shot_length_sec"),
                "pacing_style": sc.get("pacing_style"),
                "cut_timestamps": sc.get("cut_timestamps"),
                "shot_segments": sc.get("shot_segments"),
                "audio_peak_timestamps": au.get("peak_timestamps"),
                "audio_quiet_timestamps": au.get("quiet_timestamps"),
            },
            ensure_ascii=False,
            indent=2,
        )

        prompt = (
            "You are a senior short-video director, cinematographer, and viral growth analyst following the "
            "`viral-video-deconstructor` skill. Do NOT modify or create any files.\n"
            "First, use your file-reading tool to carefully inspect BOTH images:\n"
            + "\n".join(file_list)
            + "\n\nDeterministic technical forensics extracted via ffmpeg/ffprobe:\n"
            + forensics_brief
            + "\n\nProduce a thorough, evidence-backed Chinese analysis strictly matching the required JSON schema:\n"
            "- Never hallucinate camera movements not visible across frames; clearly distinguish subject movement from camera movement.\n"
            "- For `shot_script`, break the video into 3-8 clear timestamped beats/shots (even for a one-take video, split by action/framing/rhythm beats so every 2-3 seconds is actionable).\n"
            "- For `camera_cinematography`, specify exact shot sizes (特写/近景/中景/全景), camera angles (平拍/微仰/微俯/斜侧), camera movement (固定/手持微晃/推拉/甩镜), lighting, and visual texture.\n"
            "- For `remix_formula.director_brief_zh`, write ONE crisp Chinese creative brief that an AI video director can directly execute to create a brand-new same-genre viral video.\n"
            "- Return ONLY valid JSON."
        )

        raw_reply, cli_meta = _run_cli_headless(
            cli_bin=cli_bin,
            model=model,
            prompt_text=prompt,
            work_dir=work,
            schema=VIRAL_BREAKDOWN_SCHEMA,
            timeout=timeout,
        )
        analysis = _extract_json_block(raw_reply)
        if not analysis or not isinstance(analysis.get("shot_script"), list):
            raise RuntimeError(f"本地 CLI 未返回有效 7 维拆解 JSON: {raw_reply[:400]}")

    markdown_report = render_breakdown_markdown(title, forensics, analysis)
    md_path = out_dir / "viral_breakdown.md"
    md_path.write_text(markdown_report, encoding="utf-8")

    return {
        "skill": "viral-video-deconstructor",
        "analyzed_at": datetime.datetime.now().astimezone().isoformat(timespec="seconds"),
        "forensics": forensics,
        "analysis": analysis,
        "markdown_report": markdown_report,
        "markdown_path": str(md_path),
        "timeline_sheet_path": str(timeline_path) if timeline_path.exists() else "",
        "keyframes_sheet_path": str(keyframes_path) if keyframes_path.exists() else "",
        "cli_meta": cli_meta,
    }
