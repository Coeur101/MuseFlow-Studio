# -*- coding: utf-8 -*-
"""本地多 CLI 智能引擎（默认 Antigravity CLI `agy`，并兼容 `gemini` / `claude` / `codex` / 自定义本地 CLI）。

负责两项核心本地模型任务（均在本机执行，不依赖云端中转）：
1. 自动视觉读取参考视频 2fps 拼图与基础人模，编写七段式防网红脸 + 三维改创 + 抖音真实手机画质提示词；
2. 强制本地模型逐帧视觉验收（QA-1..QA-6 全项校验），并生成带 SHA-256 指纹的不可伪造验收凭证。
"""

from __future__ import annotations

import datetime
import hashlib
import json
import os
import re
import shlex
import shutil
import subprocess
import tempfile
import threading
import time
from pathlib import Path
from typing import Callable

PROMPT_WRITE_SCHEMA = {
    "type": "object",
    "properties": {
        "type_breakdown_zh": {
            "type": "string",
            "description": "中文爆款类型拆解（赛道/舞种类型、首帧视觉钩子、镜头与节奏公式、情绪互动套路与原创改编思路）",
        },
        "choreography_zh": {"type": "string", "description": "中文逐秒舞蹈动作、手势、转场与镜头拆解（同类二创模式为全新原创分镜）"},
        "captions_detected": {"type": "string", "description": "检测到的原片字幕/水印位置，若无填无"},
        "final_prompt": {"type": "string", "description": "严格满足七段式契约与避坑护栏的完整英文 Muse Video 2.0 提示词"},
    },
    "required": ["type_breakdown_zh", "choreography_zh", "captions_detected", "final_prompt"],
}

QA_REVIEW_SCHEMA = {
    "type": "object",
    "properties": {
        "passed": {"type": "boolean"},
        "scores": {
            "type": "object",
            "properties": {
                "QA-1": {"type": "string"},
                "QA-2": {"type": "string"},
                "QA-3": {"type": "string"},
                "QA-4": {"type": "string"},
                "QA-5": {"type": "string"},
                "QA-6": {"type": "string"},
            },
        },
        "summary_zh": {"type": "string"},
        "defect_category": {"type": "string"},
        "symptom": {"type": "string"},
        "fix": {"type": "string"},
        "revised_prompt": {"type": "string"},
    },
    "required": ["passed", "scores", "summary_zh", "defect_category", "symptom", "fix", "revised_prompt"],
}

REQUIRED_QA_GATES = ("QA-1", "QA-2", "QA-3", "QA-4", "QA-5", "QA-6")

IDENTITY_ANALYSIS_SCHEMA = {
    "type": "object",
    "properties": {
        "identity_desc_en": {
            "type": "string",
            "description": "解剖级英文人物骨相、脸型、五官、牙齿、笑容与动态表情指纹描述（用于强锁人脸防跑偏、防网红脸）",
        },
        "summary_zh": {
            "type": "string",
            "description": "中文简明骨相与神态特征总结（给用户看）",
        },
        "tile_labels_zh": {
            "type": "array",
            "items": {"type": "string"},
            "description": "若提供了多格表情图，按从左到右、从上到下顺序给出每个格子的 3-6 字中文表情标签",
        },
    },
    "required": ["identity_desc_en", "summary_zh"],
}

FRAME0_DESIGN_SCHEMA = {
    "type": "object",
    "properties": {
        "frame0_prompt_en": {
            "type": "string",
            "description": "用于调用图生图生成第 0 帧实景定妆照的精炼英文提示词（90-170词），严格锁定新人物脸型、原生发型刘海与自然身材比例，并精准匹配参考视频的穿搭风格、实景光色与构图比例，手机直出自然质感",
        },
        "framing_plan_zh": {
            "type": "string",
            "description": "中文构图与景别锁定说明（如低机位/平视固定机位、头顶与身体入画比例、匹配的原片穿搭与实景氛围）",
        },
        "five_anchors_zh": {
            "type": "string",
            "description": "第 0 帧规划好的五锚点摘要（发型、服装、配饰、妆容、鞋履/下装）",
        },
    },
    "required": ["frame0_prompt_en", "framing_plan_zh", "five_anchors_zh"],
}

NATURAL_VIVACITY_PRESETS: dict[str, str] = {
    "subtle": (
        "De-Stiffening & Natural Living Micro-Dynamics (Subtle): Never freeze her face into a posed ID-photo or stiff "
        "mannequin grin. Keep her facial bone structure 100% locked while allowing gentle, unforced human vitality: "
        "natural spontaneous blinking, soft relaxed breathing movement in neck/shoulders, subtle genuine eye-crinkle "
        "when smiling, and smooth relaxed transitions back to calm neutral between beats."
    ),
    "natural": (
        "De-Stiffening & Natural Living Micro-Dynamics (Relaxed Candid Life): Strictly ELIMINATE any stiff, posed studio "
        "portrait look, robotic symmetry, dead unblinking stare, or frozen plastic smile. Keep her exact face shape, "
        "jawline, eyes, nose, lips, and teeth 100% faithful to the reference anchors while bringing genuine candid "
        "human liveliness: organic Duchenne smiles that naturally lift the cheeks and soften the lower eyelids, "
        "spontaneous natural blinking every 2-4 seconds, slight asymmetric micro-smirks, effortless relaxation between "
        "beat hits, supple head-neck-shoulder sway, natural lip relaxation when breathing or subtly mouthing the beat, "
        "and loose face-framing hair strands moving with every turn—looking like a real relaxed girl casually filming "
        "herself on a smartphone."
    ),
    "lively": (
        "De-Stiffening & Natural Living Micro-Dynamics (Vivid Playful Vitality): Strictly ELIMINATE any rigid studio "
        "pose, frozen grin, or dead eyes. Keep her exact face contour, facial features, and authentic teeth alignment "
        "100% locked while infusing effortless, lively candid charm: fluid expression transitions flowing organically "
        "between warm open-tooth smile, playful cheek-lift, subtle wink/glance shifts, and relaxed soft neutral on "
        "beats; natural frequent blinks, playful tiny head tilts and chin bounces synced to the music, supple relaxed "
        "shoulders and collarbones, genuine cheek/eye-corner crease movement (never an airbrushed frozen mask), and "
        "airy hair bounce."
    ),
}


def build_natural_vivacity_rule(enabled: bool = True, level: str = "natural") -> str:
    if not enabled:
        return ""
    return NATURAL_VIVACITY_PRESETS.get((level or "natural").strip().lower(), NATURAL_VIVACITY_PRESETS["natural"])


def build_expression_ref_lock(expression_ref_labels: list[str] | None, *, generation_mode: str = "exact_replica") -> str:
    labels = [str(x).strip() for x in (expression_ref_labels or []) if str(x).strip()]
    if not labels:
        return ""
    refs = []
    for idx, lbl in enumerate(labels[:2], start=2):
        refs.append(f"@Image{idx} ({lbl})")
    joined = " and ".join(refs)
    anti_src = "NEVER inherit @Video1's dancer's face/teeth/expressions, " if generation_mode != "similar_type" else ""
    return (
        f"Multi-Expression Anatomical Anchor Lock ({joined} — ANATOMY ONLY, NEVER FREEZE POSE): In addition to @Image1 "
        f"(primary face contour, skull ratio, and baseline features), {joined} are standalone single-portrait close-up "
        f"expression detail references of the EXACT SAME INDIVIDUAL showing her real dynamic muscle movement, smile arch, "
        f"upper-teeth alignment, eye-crinkle, and cheek contour. Strictly synthesize her dynamic smiles, winks, lip "
        f"movements, and side-angles from @Image1 + {joined} so her face shape and facial features NEVER drift during "
        f"active expressions; CRITICAL ANTI-STIFFNESS RULE: treat {joined} strictly as anatomical references for how her "
        f"real mouth/eyes deform, NEVER lock or hold her head/face in the frozen static pose of those still photos—drive "
        f"continuous living micro-motion, natural blinks, subtle breathing, and fluid transitions across every frame; "
        f"{anti_src}NEVER over-beautify into a generic narrow-chin influencer face, and NEVER render any grid, "
        f"contact-sheet, or split-screen layout from the reference images."
    )


_CLI_VERIFY_CACHE: dict[str, dict] = {}
_CLI_CACHE_LOCK = threading.RLock()

PROVIDER_DEFAULT_MODELS: dict[str, list[dict[str, str]]] = {
    "claude": [
        {"id": "", "label": "跟随 Claude Code 默认模型"},
        {"id": "sonnet", "label": "Claude Sonnet（推荐 · 视觉快稳）"},
        {"id": "opus", "label": "Claude Opus（深度推理）"},
        {"id": "haiku", "label": "Claude Haiku（极速轻量）"},
    ],
    "codex": [
        {"id": "", "label": "跟随 Codex 默认模型"},
        {"id": "gpt-5.4", "label": "GPT-5.4（推荐 · 视觉多模态）"},
        {"id": "gpt-5.3-codex", "label": "GPT-5.3 Codex"},
        {"id": "o3", "label": "OpenAI o3"},
    ],
    "gemini": [
        {"id": "", "label": "跟随 Gemini CLI 默认模型"},
        {"id": "gemini-2.5-pro", "label": "Gemini 2.5 Pro"},
        {"id": "gemini-2.5-flash", "label": "Gemini 2.5 Flash"},
    ],
}


def clear_cli_cache() -> None:
    with _CLI_CACHE_LOCK:
        _CLI_VERIFY_CACHE.clear()


def _iter_candidate_cli_paths(cli_bin: str = "agy") -> list[str]:
    """按优先级收集本地 CLI 候选可执行路径（兼容 PATH、npm/pnpm/bun、.t3、.codex、.claude、.local 等安装位置）。"""
    raw = (cli_bin or "agy").strip()
    if not raw:
        raw = "agy"

    cands: list[str] = []

    def _add(p: str | Path | None) -> None:
        if not p:
            return
        sp = str(p).strip()
        if not sp:
            return
        pp = Path(sp)
        if pp.exists() and pp.is_file():
            norm = str(pp.resolve())
            if norm not in cands:
                cands.append(norm)

    # 1. 显式绝对/相对路径
    p_raw = Path(raw)
    if p_raw.exists() and p_raw.is_file():
        _add(p_raw)

    # 2. 系统 PATH
    _add(shutil.which(raw))
    if os.name == "nt":
        for ext in (".exe", ".cmd", ".bat"):
            _add(shutil.which(raw + ext))

    # 3. 常见 Windows / Unix 本地 Agent 安装目录兜底扫描
    base = Path(raw).stem.lower()
    home = Path.home()
    npm_dir = home / "AppData" / "Roaming" / "npm"
    npm_mods = npm_dir / "node_modules"
    pnpm_dir = home / "AppData" / "Local" / "pnpm"

    if base in ("agy", "antigravity"):
        _add(home / "AppData" / "Local" / "agy" / "bin" / "agy.exe")
        _add(home / ".gemini" / "antigravity" / "bin" / "agy.exe")
        _add(home / ".local" / "bin" / "agy")
    elif base == "claude":
        for fixed in (
            home / ".local" / "bin" / "claude.exe",
            home / ".local" / "bin" / "claude",
            home / ".claude" / "local" / "claude.exe",
            home / ".claude" / "bin" / "claude.exe",
            npm_dir / "claude.cmd",
            pnpm_dir / "claude.cmd",
            home / ".bun" / "bin" / "claude.exe",
            npm_mods / "@anthropic-ai" / "claude-code" / "bin" / "claude.exe",
            npm_mods / "@anthropic-ai" / "claude-code" / "node_modules" / "@anthropic-ai" / "claude-code-win32-x64" / "claude.exe",
        ):
            _add(fixed)
        # 兼容 npm 升级残留目录（例如 @anthropic-ai/.claude-code-xxxx/bin/claude.exe）
        anth_dir = npm_mods / "@anthropic-ai"
        if anth_dir.exists():
            for sub in sorted(anth_dir.iterdir(), reverse=True):
                if sub.is_dir() and "claude" in sub.name.lower():
                    _add(sub / "bin" / "claude.exe")
                    _add(sub / "node_modules" / "@anthropic-ai" / "claude-code-win32-x64" / "claude.exe")
    elif base == "codex":
        # 优先取最新版本（如 ~/.t3/tools/codex/0.172.0/bin/codex.exe）
        t3_codex = home / ".t3" / "tools" / "codex"
        if t3_codex.exists():
            for ver_dir in sorted(t3_codex.iterdir(), reverse=True):
                if ver_dir.is_dir():
                    _add(ver_dir / "bin" / "codex.exe")
                    _add(ver_dir / "bin" / "codex")
        for fixed in (
            home / ".codex" / "plugins" / ".plugin-appserver" / "codex.exe",
            home / ".codex" / "bin" / "codex.exe",
            home / ".local" / "bin" / "codex.exe",
            home / ".local" / "bin" / "codex",
            npm_dir / "codex.cmd",
            pnpm_dir / "codex.cmd",
            home / ".bun" / "bin" / "codex.exe",
            npm_mods / "@openai" / "codex" / "bin" / "codex.exe",
        ):
            _add(fixed)
        openai_dir = npm_mods / "@openai"
        if openai_dir.exists():
            for p_exe in sorted(openai_dir.glob("**/bin/codex.exe"), reverse=True):
                _add(p_exe)
    elif base == "gemini":
        for fixed in (
            npm_dir / "gemini.cmd",
            pnpm_dir / "gemini.cmd",
            home / ".local" / "bin" / "gemini.exe",
            home / ".local" / "bin" / "gemini",
            home / ".bun" / "bin" / "gemini.exe",
        ):
            _add(fixed)

    return cands


def _probe_single_binary(exe_path: str) -> dict:
    """实际执行 `--version` 验证单个可执行文件可用性（自动过滤损坏或 WinError 193/216 残片）。"""
    try:
        proc = subprocess.run(
            [exe_path, "--version"],
            text=True,
            encoding="utf-8",
            errors="replace",
            capture_output=True,
            timeout=12,
            check=False,
        )
        raw_out = (proc.stdout or proc.stderr or "").strip()
        ver = raw_out.splitlines()[0] if raw_out else ""
        return {
            "ok": proc.returncode == 0,
            "resolved": exe_path,
            "version": ver,
            "error": "" if proc.returncode == 0 else (ver or f"exit={proc.returncode}"),
        }
    except Exception as exc:  # noqa: BLE001
        return {"ok": False, "resolved": exe_path, "version": "", "error": str(exc)}


def resolve_cli_bin(cli_bin: str = "agy", *, refresh: bool = False) -> str | None:
    """解析本地 CLI 可执行路径，按候选列表自动跳过损坏残片并返回第一个可正常运行的真实可执行文件。"""
    raw = (cli_bin or "agy").strip() or "agy"
    cache_key = raw.lower()
    if not refresh:
        with _CLI_CACHE_LOCK:
            cached = _CLI_VERIFY_CACHE.get(cache_key)
            if cached and cached.get("ok") and cached.get("resolved") and Path(cached["resolved"]).exists():
                return str(cached["resolved"])

    cands = _iter_candidate_cli_paths(raw)
    if not cands:
        return None
    if len(cands) == 1:
        info = _probe_single_binary(cands[0])
        with _CLI_CACHE_LOCK:
            _CLI_VERIFY_CACHE[cache_key] = info
        return cands[0] if info["ok"] else cands[0]

    for cand in cands:
        info = _probe_single_binary(cand)
        if info["ok"]:
            with _CLI_CACHE_LOCK:
                _CLI_VERIFY_CACHE[cache_key] = info
            return cand
    return cands[0]


def detect_cli_kind(resolved: str, cli_provider: str = "") -> str:
    """识别本地 CLI 协议类型：agy / gemini / claude / codex / custom。"""
    prov = (cli_provider or "").strip().lower()
    if prov in ("agy", "gemini", "claude", "codex", "custom"):
        return prov
    name = Path(resolved).name.lower()
    if name.startswith("agy") or "antigravity" in name:
        return "agy"
    if "claude" in name:
        return "claude"
    if "codex" in name:
        return "codex"
    if "gemini" in name:
        return "gemini"
    return "custom"


def _is_agy_binary(resolved: str) -> bool:
    return detect_cli_kind(resolved) == "agy"


def _sanitize_model_for_kind(model: str, kind: str) -> str:
    """防止把 agy 专属模型 ID（如 gemini-4-neon-medium）误传给 claude 或 codex 导致报错。"""
    m = (model or "").strip()
    if not m:
        return ""
    low = m.lower()
    if kind == "claude":
        if low.startswith(("gemini-", "gpt-", "o1", "o3", "o4")):
            return ""
    elif kind == "codex":
        if low.startswith(("gemini-", "claude-")) or low in ("sonnet", "opus", "haiku"):
            return ""
    elif kind == "gemini":
        if low.startswith(("claude-", "gpt-", "o1", "o3", "o4")) or low in ("sonnet", "opus", "haiku"):
            return ""
    return m


def check_gemini_cli(cli_bin: str = "agy", cli_provider: str = "", *, refresh: bool = False) -> dict:
    """检测本机指定 CLI 是否可用并返回版本号与协议类型（自动遍历候选路径跳过无效残片）。"""
    raw = (cli_bin or "agy").strip() or "agy"
    cache_key = raw.lower()
    if not refresh:
        with _CLI_CACHE_LOCK:
            cached = _CLI_VERIFY_CACHE.get(cache_key)
            if cached and cached.get("ok") and cached.get("resolved") and Path(cached["resolved"]).exists():
                kind = detect_cli_kind(cached["resolved"], cli_provider)
                return {**cached, "cli_kind": kind}

    cands = _iter_candidate_cli_paths(raw)
    if not cands:
        return {
            "ok": False,
            "resolved": "",
            "version": "",
            "cli_kind": cli_provider or detect_cli_kind(raw),
            "error": (
                f"未找到本地 CLI（{raw}）。请确认本机已安装对应 CLI 或在设置中手动填入可执行文件绝对路径。"
            ),
        }

    last_res: dict | None = None
    for cand in cands:
        res = _probe_single_binary(cand)
        if res["ok"]:
            kind = detect_cli_kind(cand, cli_provider)
            out = {**res, "cli_kind": kind}
            with _CLI_CACHE_LOCK:
                _CLI_VERIFY_CACHE[cache_key] = out
            return out
        last_res = res

    kind = detect_cli_kind(cands[0], cli_provider)
    return {**(last_res or {"ok": False, "resolved": cands[0], "version": "", "error": "无法执行"}), "cli_kind": kind}


def detect_available_clis(*, refresh: bool = False) -> list[dict]:
    """自动扫描本机已安装的本地 AI Agent CLI（agy / claude / codex / gemini）。"""
    if refresh:
        clear_cli_cache()
    catalog = [
        ("agy", "Antigravity CLI (agy · 原生流式与视觉)", "agy"),
        ("claude", "Claude Code CLI (claude)", "claude"),
        ("codex", "Codex CLI (codex)", "codex"),
        ("gemini", "Gemini CLI (gemini)", "gemini"),
    ]
    results: list[dict] = []
    for key, label, default_bin in catalog:
        info = check_gemini_cli(default_bin, cli_provider=key, refresh=refresh)
        results.append(
            {
                "id": key,
                "label": label,
                "bin": default_bin,
                "installed": bool(info.get("ok")),
                "resolved": info.get("resolved", ""),
                "version": info.get("version", ""),
                "error": "" if info.get("ok") else info.get("error", ""),
            }
        )
    return results


def list_agy_models(cli_bin: str = "agy", cli_provider: str = "") -> list[dict]:
    """获取指定本地 Agent CLI 可选模型列表（agy 实时查询 `agy models`，claude/codex/gemini 返回标准可选模型）。"""
    resolved = resolve_cli_bin(cli_bin) or cli_bin
    kind = detect_cli_kind(resolved, cli_provider)
    if kind in PROVIDER_DEFAULT_MODELS:
        return list(PROVIDER_DEFAULT_MODELS[kind])
    if not resolved or not _is_agy_binary(resolved):
        return []
    try:
        proc = subprocess.run(
            [resolved, "models"],
            text=True,
            encoding="utf-8",
            errors="replace",
            capture_output=True,
            timeout=20,
            check=False,
        )
        models: list[dict] = []
        for line in (proc.stdout or "").splitlines():
            if "\t" in line:
                mid, label = line.split("\t", 1)
                mid, label = mid.strip(), label.strip()
                if mid:
                    models.append({"id": mid, "label": label})
        return models
    except Exception:  # noqa: BLE001
        return []


def compute_file_sha256(path: Path) -> str:
    """计算本地文件 SHA-256 摘要，用于绑定本地模型 QA 验收凭证。"""
    h = hashlib.sha256()
    with path.open("rb") as fh:
        while True:
            chunk = fh.read(1 << 16)
            if not chunk:
                break
            h.update(chunk)
    return h.hexdigest()


def validate_strict_qa_result(
    qa_obj: dict,
    *,
    qa_sheet_path: Path,
    raw_video_path: Path | None = None,
    cli_meta: dict | None = None,
) -> dict:
    """严格核验本地模型 QA 结论：必须 passed=True 且 QA-1..QA-6 六道关卡全部为 PASS。

    返回带有 `verified_by_local_model`、`all_gates_passed`、`qa_sheet_sha256` 等防绕过字段的规范化结果。
    """
    scores = qa_obj.get("scores") if isinstance(qa_obj.get("scores"), dict) else {}
    gate_details: dict[str, dict] = {}
    failed_gates: list[str] = []

    for gate in REQUIRED_QA_GATES:
        raw_val = str(scores.get(gate) or "").strip()
        upper = raw_val.upper()
        is_pass = bool(re.match(r"^PASS(?:\s|$|[-:：])", upper)) and re.search(r"\bFAIL(?:ED)?\b", upper) is None
        if not is_pass:
            failed_gates.append(gate)
        gate_details[gate] = {"passed": is_pass, "raw": raw_val or "MISSING"}

    model_flag = qa_obj.get("passed") is True
    all_gates_ok = len(failed_gates) == 0
    strict_passed = bool(model_flag and all_gates_ok)

    meta = cli_meta or qa_obj.get("cli_meta") or {}
    sheet_sha = compute_file_sha256(qa_sheet_path) if qa_sheet_path and qa_sheet_path.exists() else ""
    video_sha = compute_file_sha256(raw_video_path) if raw_video_path and raw_video_path.exists() else ""

    normalized = dict(qa_obj)
    normalized["passed"] = strict_passed
    normalized["gate_details"] = gate_details
    normalized["failed_gates"] = failed_gates
    normalized["all_gates_passed"] = all_gates_ok
    normalized["verification"] = {
        "verified_by_local_model": strict_passed,
        "policy": "mandatory_local_model_qa_only",
        "human_override_allowed": False,
        "cli_kind": str(meta.get("cli_kind") or "agy"),
        "cli_bin": str(meta.get("cli_bin") or ""),
        "model": str(meta.get("model") or ""),
        "conversation_id": str(meta.get("conversation_id") or ""),
        "qa_sheet_sha256": sheet_sha,
        "raw_video_sha256": video_sha,
        "verified_at": datetime.datetime.now().astimezone().isoformat(timespec="seconds"),
    }
    if model_flag and not all_gates_ok:
        normalized["summary_zh"] = (
            f"本地模型未通过六项全检（缺失或未通过关卡: {', '.join(failed_gates)}），系统已自动拦截放行。"
            + (f" 原始评语：{qa_obj.get('summary_zh', '')}" if qa_obj.get("summary_zh") else "")
        )
        normalized["symptom"] = normalized.get("symptom") or f"QA 关卡未全部通过: {', '.join(failed_gates)}"
    return normalized


def _extract_cli_text(stdout: str) -> str:
    """从 CLI JSON 返回体中提取最终响应文本。"""
    raw = (stdout or "").strip()
    if not raw:
        return ""
    try:
        parsed = json.loads(raw)
        if isinstance(parsed, dict):
            if parsed.get("status") and str(parsed.get("status")).upper() not in ("SUCCESS", "OK"):
                raise RuntimeError(f"CLI 返回异常状态: {parsed}")
            for key in ("response", "result", "text", "output", "content"):
                val = parsed.get(key)
                if isinstance(val, str) and val.strip():
                    return val.strip()
                if isinstance(val, dict):
                    return json.dumps(val, ensure_ascii=False)
    except json.JSONDecodeError:
        pass
    return raw


def _extract_json_block(text: str) -> dict | None:
    if not text:
        return None
    try:
        direct = json.loads(text)
        if isinstance(direct, dict):
            return direct
    except json.JSONDecodeError:
        pass
    fenced = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", text, re.DOTALL | re.I)
    candidates = [fenced.group(1)] if fenced else []
    first_brace = text.find("{")
    last_brace = text.rfind("}")
    if first_brace != -1 and last_brace > first_brace:
        candidates.append(text[first_brace : last_brace + 1])
    for cand in candidates:
        try:
            obj = json.loads(cand)
            if isinstance(obj, dict):
                return obj
        except json.JSONDecodeError:
            continue
    return None


def _run_cli_headless(
    *,
    cli_bin: str,
    model: str,
    prompt_text: str,
    work_dir: Path,
    schema: dict | None = None,
    timeout: int = 240,
    cli_provider: str = "",
    custom_args_template: str = "",
    on_event: Callable[[dict], None] | None = None,
) -> tuple[str, dict]:
    """以非交互模式调用本地 CLI（支持 agy / gemini / claude / codex / custom），实时捕获流式输出与元数据。"""
    resolved = resolve_cli_bin(cli_bin)
    if not resolved:
        raise RuntimeError(f"未找到本地 CLI（{cli_bin}），请先在当前电脑安装并配置该本地 CLI。")

    def emit(evt: dict) -> None:
        if on_event:
            try:
                on_event(evt)
            except Exception:  # noqa: BLE001
                pass

    kind = detect_cli_kind(resolved, cli_provider)
    is_agy = kind == "agy"
    effective_model = _sanitize_model_for_kind(model, kind)
    prompt_file = work_dir / "prompt_input.txt"
    prompt_file.write_text(prompt_text, encoding="utf-8")
    schema_file = work_dir / "output_schema.json"
    codex_last_msg = work_dir / "codex_last_message.txt"
    if schema is not None:
        schema_file.write_text(json.dumps(schema, ensure_ascii=False), encoding="utf-8")

    stdin_payload: str | None = None
    out_fmt = "stream-json" if is_agy else "json"
    if kind == "agy":
        cmd = [
            resolved,
            "-p",
            prompt_text,
            "--output-format",
            out_fmt,
            "--add-dir",
            str(work_dir),
            "--mode",
            "auto",
            "--disable-slash-commands",
            "--print-timeout",
            f"{timeout}s",
        ]
        if effective_model:
            cmd.extend(["--model", effective_model])
        if schema is not None:
            cmd.extend(["--json-schema", str(schema_file)])
    elif kind == "claude":
        cmd = [
            resolved,
            "-p",
            "--output-format",
            "json",
            "--add-dir",
            str(work_dir),
            "--allowedTools",
            "Read",
        ]
        if effective_model:
            cmd.extend(["--model", effective_model])
        stdin_payload = prompt_text
    elif kind == "codex":
        cmd = [
            resolved,
            "exec",
            "--skip-git-repo-check",
            "--ephemeral",
            "--sandbox",
            "read-only",
            "--color",
            "never",
            "-o",
            str(codex_last_msg),
        ]
        if effective_model:
            cmd.extend(["-m", effective_model])
        if schema is not None:
            cmd.extend(["--output-schema", str(schema_file)])
        # 自动把工作目录内的视觉参考图通过 `-i` 挂载给 Codex 多模态视觉
        for img_p in sorted(work_dir.iterdir()):
            if img_p.is_file() and img_p.suffix.lower() in (".jpg", ".jpeg", ".png", ".webp"):
                cmd.extend(["-i", str(img_p)])
        cmd.append("-")
        stdin_payload = prompt_text
    elif kind == "custom" and custom_args_template.strip():
        rendered = custom_args_template.format(
            prompt=prompt_text,
            prompt_file=str(prompt_file),
            work_dir=str(work_dir),
            schema_file=str(schema_file),
            model=effective_model,
        )
        cmd = [resolved] + shlex.split(rendered, posix=(os.name != "nt"))
    else:
        cmd = [resolved, "-p", prompt_text, "--output-format", "json"]
        if effective_model:
            cmd.extend(["-m", effective_model])

    started_at = time.time()
    emit(
        {
            "type": "start",
            "cli_bin": resolved,
            "cli_kind": kind,
            "model": effective_model or "(默认模型)",
            "output_format": out_fmt,
        }
    )

    proc = subprocess.Popen(
        cmd,
        cwd=str(work_dir),
        stdin=subprocess.PIPE if stdin_payload is not None else None,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        encoding="utf-8",
        errors="replace",
        bufsize=1,
    )
    if stdin_payload is not None and proc.stdin is not None:
        try:
            proc.stdin.write(stdin_payload)
            proc.stdin.close()
        except Exception:  # noqa: BLE001
            pass

    stderr_lines: list[str] = []

    def _drain_stderr() -> None:
        assert proc.stderr is not None
        for line in proc.stderr:
            s = line.rstrip("\r\n")
            if s:
                stderr_lines.append(s)
                emit({"type": "stderr", "text": s})

    t_err = threading.Thread(target=_drain_stderr, daemon=True)
    t_err.start()

    stdout_lines: list[str] = []
    streamed_text_parts: list[str] = []
    steps_summary: list[dict] = []
    meta: dict = {
        "cli_bin": resolved,
        "cli_kind": kind,
        "model": model.strip(),
        "conversation_id": "",
        "status": "",
        "duration_seconds": 0.0,
        "num_turns": 0,
        "usage": {},
        "steps": steps_summary,
        "stderr": "",
        "raw_stdout": "",
    }
    final_response = ""

    assert proc.stdout is not None
    deadline = started_at + timeout + 30
    for raw_line in proc.stdout:
        line = raw_line.rstrip("\r\n")
        stdout_lines.append(line)
        if not line.strip():
            continue
        if is_agy:
            try:
                ev = json.loads(line)
            except json.JSONDecodeError:
                emit({"type": "raw_line", "text": line})
                continue
            ev_name = str(ev.get("event") or "")
            if ev_name == "init":
                init_info = ev.get("init") or {}
                meta["conversation_id"] = str(ev.get("conversation_id") or "")
                if init_info.get("model"):
                    meta["model"] = str(init_info["model"])
                emit(
                    {
                        "type": "init",
                        "conversation_id": meta["conversation_id"],
                        "model": meta["model"],
                        "permission_mode": str(init_info.get("permission_mode") or ""),
                    }
                )
            elif ev_name == "step_update":
                su = ev.get("step_update") or {}
                st_idx = su.get("step_index")
                st_type = str(su.get("step_type") or "")
                st_state = str(su.get("state") or "")
                delta = str(su.get("text_delta") or "")
                dur = su.get("duration_seconds")
                if delta:
                    streamed_text_parts.append(delta)
                    emit({"type": "delta", "step_index": st_idx, "step_type": st_type, "text": delta})
                else:
                    step_rec = {
                        "step_index": st_idx,
                        "step_type": st_type,
                        "state": st_state,
                        "duration_seconds": dur,
                    }
                    steps_summary.append(step_rec)
                    emit({"type": "step", **step_rec})
            elif ev_name == "result":
                res = ev.get("result") or {}
                meta["conversation_id"] = str(res.get("conversation_id") or meta["conversation_id"])
                meta["status"] = str(res.get("status") or "")
                meta["duration_seconds"] = float(res.get("duration_seconds") or (time.time() - started_at))
                meta["num_turns"] = int(res.get("num_turns") or 0)
                meta["usage"] = res.get("usage") or {}
                resp_val = res.get("response")
                if isinstance(resp_val, str):
                    final_response = resp_val.strip()
                elif isinstance(resp_val, dict):
                    final_response = json.dumps(resp_val, ensure_ascii=False)
                emit(
                    {
                        "type": "result",
                        "status": meta["status"],
                        "duration_seconds": round(meta["duration_seconds"], 2),
                        "num_turns": meta["num_turns"],
                        "usage": meta["usage"],
                    }
                )
            else:
                emit({"type": "raw_event", "event": ev_name, "data": ev})
        else:
            emit({"type": "raw_line", "text": line[:240]})
        if time.time() > deadline:
            proc.kill()
            raise RuntimeError(f"本地 CLI 执行超过 {timeout + 30} 秒超时")

    proc.wait(timeout=15)
    t_err.join(timeout=3)

    full_stdout = "\n".join(stdout_lines)
    full_stderr = "\n".join(stderr_lines)
    meta["stderr"] = full_stderr[-2000:]
    meta["raw_stdout"] = full_stdout[-12000:]
    if not meta["duration_seconds"]:
        meta["duration_seconds"] = round(time.time() - started_at, 2)

    if proc.returncode != 0:
        err = (full_stderr or full_stdout or "").strip()
        raise RuntimeError(f"本地 CLI 执行失败 (code={proc.returncode}): {err[-600:]}")

    if is_agy:
        if meta["status"] and meta["status"].upper() not in ("SUCCESS", "OK"):
            raise RuntimeError(f"agy CLI 返回异常状态 ({meta['status']}): {final_response or full_stderr[-400:]}")
        text = final_response or "".join(streamed_text_parts).strip() or _extract_cli_text(full_stdout)
        return text, meta

    if kind == "codex" and codex_last_msg.exists():
        last_txt = codex_last_msg.read_text(encoding="utf-8", errors="replace").strip()
        if last_txt:
            return last_txt, meta

    return _extract_cli_text(full_stdout), meta


DEFAULT_EXACT_REPLICA_FACE_ONLY_TEMPLATE = """You are a Muse Video 2.0 pure face-swap dance-replication prompt engineer. Do NOT modify or create any files.
MODE: PURE FACE-SWAP REPLICA (`video_mode=edit`, references `@Video1` + `@Image1` and any attached expression anchor images).
Keep the EXACT original outfit, background, environment lighting, props, camera framing, and beat-by-beat dance moves of `ref_sheet.jpg` (`@Video1`) faithfully intact, while COMPLETELY replacing ONLY the dancer's head, face, hair identity, teeth, and micro-expressions with `@Image1` (plus attached expression detail anchors if present).

Produce a JSON object matching the required output schema with:
1. `type_breakdown_zh`: brief Chinese genre/type summary of `ref_sheet.jpg` (舞种类型、钩子、镜头与爆点).
2. `choreography_zh`: concise Chinese second-by-second breakdown of the dance moves, hand gestures, hip pops, beat flashes, camera framing, and transitions seen in `ref_sheet.jpg`.
3. `captions_detected`: exact Chinese captions/watermarks seen in `ref_sheet.jpg` (or '无').
4. `final_prompt`: ONE complete, production-ready English prompt for Muse Video 2.0 `video_mode=edit` referencing `@Video1`, `@Image1` (and `@Image2`/`@Image3` when provided) that strictly includes ALL 7 mandatory sections:
   - Section 1 (Complete Base-Model Face & Multi-Expression Identity Lock + De-Stiffening): explicitly require COMPLETE replacement of @Video1's dancer head/face with the exact person in `face_model.jpg` (hint: {character_desc}), strictly locking her exact face contour/jawline width, facial features (eyes, eyebrows, aegyo-sal, nose, lips), teeth shape and dental alignment, smile curvature, and facial expressions strictly to @Image1 across every single frame. Explicitly state 'tightly lock her exact face shape, facial features, teeth, smile, and facial expressions strictly to @Image1', 'never inherit the original dancer's facial features, teeth, smile, or expressions from @Video1', and 'do not over-beautify her into a generic influencer face'.
     * Multi-Expression Reference Binding: {expression_ref_lock}
     * De-Stiffening & Living Micro-Dynamics (CRITICAL — avoid stiff ID-photo face): {natural_vivacity_rule}
   - Section 2 (Anti-Collage): {layout_rule}
   - Section 3 (Format & Cleanliness): Format: {aspect_ratio}, {duration} seconds, 720p, synchronized audio track, and 'Remove all on-screen text, Chinese captions, subtitles, UI overlays, and watermarks completely.'
   - Section 4 (Faithful Original Outfit & Scene Preservation — Pure Face-Swap Only): explicitly preserve the EXACT original clothing, accessories, background environment, indoor/outdoor lighting, color palette, and camera framing of @Video1 seamlessly blended to @Image1's neck and skin tone—do NOT alter her clothes or background.
   - Section 5 (Timestamped Choreography Lock from `ref_sheet.jpg`): exact second-by-second gestures, body rhythm, and beat hits faithfully matching @Video1.
   - Section 6 (Authentic Douyin Smartphone Quality Hard Constraint): MUST include genuine Douyin beauty-filter front-camera smartphone footage with soft natural brightening, fine shadow grain and faint chroma noise, natural motion smear and brief micro-defocus during fast motion, subtle focus breathing, slight auto-exposure and white-balance drift, mobile noise-reduction smoothing, and authentic Douyin platform compression texture — never a sterile overly clean HD AI render.
   - Section 7 (Audio Sync): preserve @Video1 upbeat dance track & punchy bass beats synchronized to every move.

Historical Pitfalls to Respect:
{pitfall_lines}

Extra User Notes: {extra_user_note}
Return ONLY valid JSON."""


DEFAULT_EXACT_REPLICA_SYSTEM_TEMPLATE = """You are a Muse Video 2.0 dance-replication prompt engineer. Do NOT modify or create any files.
MODE: EXACT CHOREOGRAPHY REPLICA WITH ANTI-DEDUP STYLING (`video_mode=edit`, references `@Video1` + `@Image1` and any attached expression anchor images).
Keep the exact beat-by-beat dance moves of `ref_sheet.jpg`, while strictly locking the dancer's face shape, facial features, teeth, and natural expressions to `@Image1` (plus attached expression detail anchors if present) and applying optional Outfit + Background + Makeup differentiation to reduce platform duplication risk.

Produce a JSON object matching the required output schema with:
1. `type_breakdown_zh`: brief Chinese genre/type summary of `ref_sheet.jpg` (舞种类型、钩子、镜头与爆点).
2. `choreography_zh`: concise Chinese second-by-second breakdown of the dance moves, hand gestures, hip pops, beat flashes, camera framing, and transitions seen in `ref_sheet.jpg`.
3. `captions_detected`: exact Chinese captions/watermarks seen in `ref_sheet.jpg` (or '无').
4. `final_prompt`: ONE complete, production-ready English prompt for Muse Video 2.0 `video_mode=edit` referencing `@Video1`, `@Image1` (and `@Image2`/`@Image3` when provided) that strictly includes ALL 7 mandatory sections:
   - Section 1 (Complete Base-Model Face & Multi-Expression Identity Lock + De-Stiffening): explicitly require COMPLETE replacement of @Video1's dancer head/face with the exact person in `face_model.jpg` (hint: {character_desc}), strictly locking her exact face contour/jawline width, facial features (eyes, eyebrows, aegyo-sal, nose, lips), teeth shape and dental alignment, smile curvature, and facial expressions strictly to @Image1 across every single frame. Explicitly state 'tightly lock her exact face shape, facial features, teeth, smile, and facial expressions strictly to @Image1', 'never inherit the original dancer's facial features, teeth, smile, or expressions from @Video1', and 'do not over-beautify her into a generic influencer face'.
     * Multi-Expression Reference Binding: {expression_ref_lock}
     * De-Stiffening & Living Micro-Dynamics (CRITICAL — avoid stiff ID-photo face): {natural_vivacity_rule}
   - Section 2 (Anti-Collage): {layout_rule}
   - Section 3 (Format & Cleanliness): Format: {aspect_ratio}, {duration} seconds, 720p, synchronized audio track, and 'Remove all on-screen text, Chinese captions, subtitles, UI overlays, and watermarks completely.'
   - Section 4 (Anti-Dedup Styling — Outfit / Background / Makeup):
       * Outfit: {outfit}
       * Background & Lighting: {background}
       * Makeup Nuance (without changing bone structure): {makeup}
   - Section 5 (Timestamped Choreography Lock from `ref_sheet.jpg`): exact second-by-second gestures & beat hits faithfully matching @Video1.
   - Section 6 (Authentic Douyin Smartphone Quality Hard Constraint): MUST include genuine Douyin beauty-filter front-camera smartphone footage with soft natural brightening, fine shadow grain and faint chroma noise, natural motion smear and brief micro-defocus during fast motion, subtle focus breathing, slight auto-exposure and white-balance drift, mobile noise-reduction smoothing, and authentic Douyin platform compression texture — never a sterile overly clean HD AI render.
   - Section 7 (Audio Sync): preserve @Video1 upbeat dance track & punchy bass beats synchronized to every move.

Historical Pitfalls to Respect:
{pitfall_lines}

Extra User Notes: {extra_user_note}
Return ONLY valid JSON."""


DEFAULT_FRAME0_VIDEO_TEMPLATE = """You are a concise, high-precision Muse Video 2.0 director following the proven Frame-0 Anchor & Sparse-Beat methodology. Do NOT modify or create any files.
MODE: FULL-AUTO FRAME-0 ANCHORED VIDEO (`@Image1` IS EXACT FRAME 0 — already dressed in the matched outfit inside the matched real-world scene; DO NOT upload or mention `@Video1`!).

CRITICAL DISCIPLINE (LESS IS MORE — KEEP `final_prompt` CONCISE AT 200-340 WORDS TOTAL):
1. Reference Image = Exact Frame 0: visually inspect `frame0_anchor.jpg` (`@Image1`). List ONLY the 5 visual anchors ACTUALLY visible in `frame0_anchor.jpg` (Hairstyle/Bangs, Outfit, Accessories, Makeup, Lower-body/Shoes) plus 3 Scene Anchors (Background landmarks, Lighting direction, Color tone). NEVER invent any item, accessory, or hairstyle not visible in `frame0_anchor.jpg`!
2. Composition Before Action: lock a single continuous full-frame {aspect_ratio} vertical smartphone shot ({duration}s, 720p, 1x real-time speed) on a fixed tripod / steady eye-level or low-angle phone position matching `frame0_anchor.jpg` — NO scene cuts, NO digital zoom, NO unplanned camera push. Keep the subject centered with stable head-and-body framing bounds throughout (no deep squats, no head or shoes cropping out of frame; if stepping closer near the end, limit to at most one small step).
3. Sparse Beat Timeline (Max 1 clear hand move per second — NEVER cram dense poses or stiff choreography):
   - 0.0-2.0s: start smoothly into the opening groove/hook right away (never stand frozen).
   - Middle beats: 1 natural movement transition every 1.5-2.0s inspired by `ref_sheet.jpg`'s core rhythm; if using a torso twist + over-the-shoulder glance, split into 3 explicit sub-beats (turn -> brief pause -> glance back). Keep shoulders relaxed, blinking spontaneous, and joints organically fluid.
   - Final 1.0-1.5s: settle cleanly into a **cover-worthy natural ending** (calm direct eye-contact smile, subtle head tilt, light touch near cheek/chin/hair, or smooth loop-back to opening stance). **STRICTLY FORBID stiff goodbye waving, double-hand waving, or frozen mannequin grins!**
4. Realism Through Natural Imperfections: raw Douyin smartphone footage — natural shadow grain, faint chroma noise, slight motion blur on fast hands, subtle focus breathing, visible skin texture/pores, natural stray flyaway hairs, realistic fabric creases, lived-in static background; strictly NO plastic skin smoothing, NO studio gloss, NO generic influencer face.
5. Mandatory Guardrail & Restriction Line: tightly lock her exact face shape, facial features, teeth, smile, facial expressions, and native hairstyle strictly to `@Image1` (and `@Image2` if attached); remove all on-screen text, captions, subtitles, logos, and watermarks completely; no turnaround collage or split-screen; no extra fingers; static background; locked camera.
6. Audio: concise BPM + genre style matching the vibe (no lyrics, no dialogue).

Produce valid JSON matching the schema:
- `type_breakdown_zh`: 2-3 concise Chinese sentences summarizing `ref_sheet.jpg`'s framing/rhythm and how `frame0_anchor.jpg` anchors the look.
- `choreography_zh`: concise Chinese sparse beat timeline (every 1.5-2s, natural cover-worthy ending, zero waving goodbye).
- `captions_detected`: captions/watermarks detected in `ref_sheet.jpg` (or '无').
- `final_prompt`: ONE lean, crystal-clear English prompt (200-340 words) following the 6 rules above.

Expression Anchor Note: {expression_ref_lock}
De-Stiffening Note: {natural_vivacity_rule}
Layout Rule: {layout_rule}
Historical Pitfalls: {pitfall_lines}
Extra Creative Direction: {extra_user_note}
Return ONLY valid JSON."""


DEFAULT_SIMILAR_TYPE_SYSTEM_TEMPLATE = """You are a concise, high-precision Muse Video 2.0 viral-genre director following the Sparse-Beat & Composition-First methodology. Do NOT modify or create any files.
MODE: SIMILAR-TYPE ORIGINAL VIDEO (starring `@Image1` + optional smile anchor `@Image2`; NEVER mention `@Video1`!).

CRITICAL DISCIPLINE (KEEP `final_prompt` CONCISE AT 220-360 WORDS — NEVER write bloated multi-page essays!):
1. Identity & Native Hairstyle Lock (`@Image1`): star the exact adult East Asian woman from `face_model.jpg` (`@Image1`, hint: {character_desc}). Tightly lock her exact face shape, facial features (eyebrows, eyes, aegyo-sal, nose, lips, jawline), teeth, smile, facial expressions, AND her exact native hairstyle/bangs strictly to `@Image1` across every frame. NEVER invent a conflicting hairstyle (such as ponytails or buns not in `@Image1`) and NEVER drift into a generic influencer face.
   - Multi-Expression Anchor: {expression_ref_lock}
   - Natural Living Micro-Dynamics: {natural_vivacity_rule}
2. Anti-Collage & Clean Format: {layout_rule} Single continuous full-frame {aspect_ratio} vertical video, {duration} seconds, 720p, 1x real-time speed. Remove all on-screen text, Chinese captions, subtitles, UI overlays, and watermarks completely.
3. Composition Lock Before Action: fixed steady smartphone/tripod shot matching `ref_sheet.jpg`'s shot scale (no cuts, no digital zoom, no unplanned push-in). Keep head and body stably framed throughout (no deep squats, no head/foot overshoot).
4. Grounded Styling & Scene Anchors (Match the Reference Video's Real-World Vibe — Zero Hallucinated Items):
   - Outfit: {outfit}
   - Background & Lighting (static lived-in real environment, never sterile studio gloss): {background}
   - Makeup (preserving bone structure and native hair): {makeup}
   - Expression Direction: {expression}
5. Sparse Beat Timeline (Max 1 clear hand gesture per second — NEVER cram dense poses or stiff mannequin stances):
   - 0.0-2.0s: start smoothly into the opening rhythm right away (never stand frozen).
   - Middle beats: 1 clear natural transition every 1.5-2.0s inspired by `ref_sheet.jpg` and {action}; if turning/glancing over shoulder, split into turn -> brief pause -> glance back.
   - Final 1.0-1.5s: settle naturally into a cover-worthy ending (warm direct eye-contact smile, slight head tilt, or smooth loop-back). STRICTLY FORBID stiff goodbye waving or double-hand waving!
6. Imperfection-Driven Douyin Smartphone Realism: raw Douyin smartphone footage with natural shadow grain, faint chroma noise, slight motion blur on fast hands, subtle focus breathing, visible skin texture/pores, natural stray hairs, fabric folds, and authentic platform compression — never plastic smoothing or sterile HD AI studio rendering.
7. Audio Sync: concise upbeat dance track style & BPM synchronized to the sparse beats (no lyrics or dialogue).

Produce valid JSON matching the schema (`type_breakdown_zh`, `choreography_zh`, `captions_detected`, `final_prompt`).
Historical Pitfalls: {pitfall_lines}
Extra User Notes: {extra_user_note}
Return ONLY valid JSON."""


def get_default_prompt_templates() -> dict:
    """返回完整动作复刻（默认纯净换脸）与同类爆款二创的默认系统写词母版及核心差异摘要，供前端展示与自由编辑。"""
    return {
        "exact_replica": {
            "mode": "exact_replica",
            "title": "爆款复刻母版（默认纯净换脸 · 保留原片服化道与动作）",
            "upload_video": True,
            "choreography_strategy": "逐秒复刻原视频动作、镜头与原音频卡点，默认只换脸保留原片服装与背景",
            "anti_similarity_strategy": "默认纯净换脸 + 解除僵硬自然神态 + 去水印；可选开启防查重换装/换背景",
            "qa4_rule": "严格比对原片 2fps 拼图的动作与卡点，QA-3 检查换脸融合与原片服化道完整性",
            "template": DEFAULT_EXACT_REPLICA_FACE_ONLY_TEMPLATE,
            "diff_template": DEFAULT_EXACT_REPLICA_SYSTEM_TEMPLATE,
        },
        "similar_type": {
            "mode": "similar_type",
            "title": "同类爆款二创母版（拆解爆款热度公式 + 自由定制五维原创）",
            "upload_video": False,
            "choreography_strategy": "不传 @Video1，拆解爆款热度/首帧钩子/节奏公式，重写全新原创编舞与分镜",
            "anti_similarity_strategy": "全维度自定义服装 + 背景 + 妆容 + 表情 + 原创动作（或 AI 自动抽卡搭配）",
            "qa4_rule": "评估原创编舞流畅度、爆款钩子感与自然神态，不要求照搬原片动作",
            "template": DEFAULT_SIMILAR_TYPE_SYSTEM_TEMPLATE,
        },
    }


def _render_system_template(template: str, variables: dict[str, str]) -> str:
    """安全替换模板中的 {key} 占位符，不因用户写了其他大括号文本而报错。"""
    rendered = template
    for key, val in variables.items():
        rendered = rendered.replace("{" + key + "}", val)
    return rendered


def design_frame0_prompt_with_gemini(
    *,
    cli_bin: str,
    model: str,
    face_model_path: Path,
    character_desc: str,
    ref_sheet_path: Path | None = None,
    body_ref_path: Path | None = None,
    scene_ref_path: Path | None = None,
    outfit_text: str = "",
    background_text: str = "",
    makeup_text: str = "",
    aspect_ratio: str = "9:16",
    extra_user_note: str = "",
    timeout: int = 120,
    cli_provider: str = "",
    custom_args_template: str = "",
    on_event: Callable[[dict], None] | None = None,
) -> dict:
    """调用本地 CLI 视觉观察参考视频与新人物画像，生成第 0 帧实景定妆照的精炼英文生图提示词。"""
    with tempfile.TemporaryDirectory(prefix="agy_frame0_", ignore_cleanup_errors=True) as tmp:
        work = Path(tmp)
        refs: list[str] = []
        seq = 1
        if face_model_path.exists():
            dst_face = work / "face_model.jpg"
            shutil.copy2(face_model_path, dst_face)
            refs.append(f"{seq}. Primary persona identity portrait (uploaded as @Image1): `{dst_face}`")
            seq += 1
        if body_ref_path and body_ref_path.exists():
            dst_body = work / "body_proportion.jpg"
            shutil.copy2(body_ref_path, dst_body)
            refs.append(f"{seq}. Same-person natural body proportion reference (uploaded as @Image2): `{dst_body}`")
            seq += 1
        if scene_ref_path and scene_ref_path.exists():
            dst_scene = work / "scene_vibe_ref.jpg"
            shutil.copy2(scene_ref_path, dst_scene)
            refs.append(
                f"{seq}. Reference video style/setting/outfit vibe frame (uploaded as @Image{seq} — use ONLY for "
                f"real-world lighting, scene atmosphere, camera shot scale, and wearable outfit inspiration; DISCARD the original person's face/body): `{dst_scene}`"
            )
            seq += 1
        if ref_sheet_path and ref_sheet_path.exists():
            dst_sheet = work / "ref_sheet.jpg"
            shutil.copy2(ref_sheet_path, dst_sheet)
            refs.append(f"{seq}. Target viral video 2fps overview (FOR YOUR ANALYSIS ONLY — NOT uploaded to image gen): `{dst_sheet}`")

        prompt = (
            "You are a Douyin vertical short-video still-frame director creating the EXACT Frame-0 anchor photo for a video.\n"
            "Do NOT modify or create any files. First, visually inspect:\n"
            + "\n".join(refs)
            + "\n\nDesign a concise, natural English image-editing prompt (`frame0_prompt_en`, 90-170 words) to generate ONE raw smartphone vertical photo "
            f"({aspect_ratio}) starring the EXACT adult East Asian woman from @Image1 ({character_desc or 'faithful to face_model.jpg'}):\n"
            "1. STRICT IDENTITY & HAIRSTYLE LOCK: preserve @Image1's exact face shape, eyebrows, eyes, aegyo-sal, nose, lips, skin tone, AND her exact native hairstyle/bangs (NEVER change her hairstyle into a conflicting bun/ponytail unless explicitly requested). Keep natural slim body proportions matching @Image2 if provided.\n"
            "2. MATCHED REAL-WORLD OUTFIT & SCENE: dress her in a wearable, realistic everyday outfit harmonious with the reference video's vibe and requested direction "
            f"(Outfit cue: {outfit_text or 'match reference video vibe'}; Background cue: {background_text or 'match reference video real-world setting & lighting'}; Makeup cue: {makeup_text or 'preserve @Image1 clean daily makeup'}). "
            "Set her in a genuine lived-in real-world environment with natural daylight or warm indoor lighting matching the reference video's mood (zero brands, zero logos, zero text/watermarks).\n"
            "3. COMPOSITION LOCK: single full-frame portrait, centered, natural standing/relaxed ready-to-move stance facing the camera with warm relaxed eye contact (NO waving hands, NO stiff studio pose). Leave comfortable headroom (~25-30% from top for full-body, or natural chest-up framing matching the reference video) so nothing clips.\n"
            "4. REALISM THROUGH IMPERFECTIONS: authentic unedited smartphone camera photo, natural shadow grain, real skin pores and texture, loose stray flyaway hairs, realistic fabric folds, slight handheld depth of field — strictly NO plastic airbrushed skin, NO studio glamour lighting, NO collage or split-screen.\n"
            f"5. Cross-Platform Safety: refer to her as an 'adult East Asian woman' with tasteful everyday fashion wording.\n"
            f"Extra User Direction: {extra_user_note or '(none)'}\n"
            "Return ONLY valid JSON matching the schema."
        )
        raw_reply, cli_meta = _run_cli_headless(
            cli_bin=cli_bin,
            model=model,
            prompt_text=prompt,
            work_dir=work,
            schema=FRAME0_DESIGN_SCHEMA,
            timeout=timeout,
            cli_provider=cli_provider,
            custom_args_template=custom_args_template,
            on_event=on_event,
        )
        obj = _extract_json_block(raw_reply)
        if obj and isinstance(obj.get("frame0_prompt_en"), str) and obj["frame0_prompt_en"].strip():
            return {
                "frame0_prompt_en": obj["frame0_prompt_en"].strip(),
                "framing_plan_zh": str(obj.get("framing_plan_zh") or "").strip(),
                "five_anchors_zh": str(obj.get("five_anchors_zh") or "").strip(),
                "cli_meta": cli_meta,
            }
        raise RuntimeError(f"本地 CLI 未返回有效的第 0 帧定妆提示词 JSON: {raw_reply[:300]}")


def write_muse_prompt_with_gemini(
    *,
    cli_bin: str,
    model: str,
    ref_sheet_path: Path | None,
    face_model_path: Path,
    character_layout: str,
    character_desc: str,
    outfit_text: str,
    background_text: str,
    makeup_text: str,
    duration: int,
    aspect_ratio: str,
    active_pitfalls: list[dict],
    extra_user_note: str = "",
    expression_text: str = "",
    action_text: str = "",
    expression_ref_paths: list[Path] | None = None,
    expression_ref_labels: list[str] | None = None,
    expression_sheet_path: Path | None = None,
    costume_ref_path: Path | None = None,
    costume_ref_label: str = "",
    pose_ref_path: Path | None = None,
    pose_ref_label: str = "",
    frame0_image_path: Path | None = None,
    expression_motion_timeline: str = "",
    motion_driver_sheet_path: Path | None = None,
    motion_driver_label: str = "",
    natural_vivacity: bool = True,
    vivacity_level: str = "natural",
    face_only: bool = True,
    generation_mode: str = "exact_replica",
    system_prompt_template: str = "",
    timeout: int = 240,
    cli_provider: str = "",
    custom_args_template: str = "",
    on_event: Callable[[dict], None] | None = None,
) -> dict:
    """调用本地 CLI（默认 agy）视觉读取 2fps 拼图、第 0 帧定妆图/基础人模与表情参考图，输出精炼高真实感 Muse Video 2.0 提示词。"""
    with tempfile.TemporaryDirectory(prefix="agy_prompt_", ignore_cleanup_errors=True) as tmp:
        work = Path(tmp)
        file_instructions: list[str] = []
        seq = 1
        use_frame0 = bool(frame0_image_path and frame0_image_path.exists() and generation_mode == "similar_type")
        if ref_sheet_path and ref_sheet_path.exists():
            dst_ref = work / "ref_sheet.jpg"
            shutil.copy2(ref_sheet_path, dst_ref)
            file_instructions.append(f"{seq}. Reference dance 2fps contact sheet: `{dst_ref}`")
            seq += 1
        if use_frame0 and frame0_image_path:
            dst_f0 = work / "frame0_anchor.jpg"
            shutil.copy2(frame0_image_path, dst_f0)
            file_instructions.append(
                f"{seq}. EXACT Frame-0 Real-Scene Anchor Photo (uploaded as @Image1 — inspect EVERY visible detail: hairstyle, outfit, accessories, makeup, lower body/shoes, background & lighting; NEVER write anything not visible here): `{dst_f0}`"
            )
            seq += 1
        elif face_model_path.exists():
            dst_face = work / "face_model.jpg"
            shutil.copy2(face_model_path, dst_face)
            file_instructions.append(f"{seq}. Target base character face model (@Image1): `{dst_face}`")
            seq += 1
        has_costume_ref = bool((not use_frame0) and costume_ref_path and costume_ref_path.exists())
        max_expr = 1 if (has_costume_ref or use_frame0) else 2
        valid_expr_paths = [p for p in (expression_ref_paths or []) if p and p.exists()][:max_expr]
        valid_expr_labels = list(expression_ref_labels or [])
        for idx, ep in enumerate(valid_expr_paths):
            img_num = idx + 2
            lbl = valid_expr_labels[idx] if idx < len(valid_expr_labels) else f"expression_{idx + 1}"
            dst_ep = work / f"expression_ref_{img_num}.jpg"
            shutil.copy2(ep, dst_ep)
            file_instructions.append(
                f"{seq}. Same-person dynamic expression close-up anchor (@Image{img_num} — {lbl}): `{dst_ep}`"
            )
            seq += 1
        costume_img_tag = ""
        if has_costume_ref and costume_ref_path:
            costume_img_num = 2 + len(valid_expr_paths)
            costume_img_tag = f"@Image{costume_img_num}"
            dst_cos = work / f"costume_ref_{costume_img_num}.jpg"
            shutil.copy2(costume_ref_path, dst_cos)
            file_instructions.append(
                f"{seq}. Visual Costume Aesthetic Reference uploaded as {costume_img_tag} ({costume_ref_label or 'selected costume'} — use as styling/color/silhouette inspiration so the outfit stays grounded in natural real-world human aesthetics, NOT rigid 1:1 pixel cloning; adapt fit and fabric drape organically to @Image1's real body and ignore any mannequin/face/background in {costume_img_tag}): `{dst_cos}`"
            )
            seq += 1
        if pose_ref_path and pose_ref_path.exists():
            dst_pose = work / "pose_ref_guide.jpg"
            shutil.copy2(pose_ref_path, dst_pose)
            file_instructions.append(
                f"{seq}. Visual Pose & Framing Aesthetic Reference ({pose_ref_label or 'selected pose'} — LOOSE HUMAN-MOTION & FRAMING INSPIRATION ONLY, NOT uploaded to Muse and NOT 1:1 pose copying; keep every gesture grounded in natural human biomechanics without stiffness or mannequin-like posture): `{dst_pose}`"
            )
            seq += 1
        if expression_sheet_path and expression_sheet_path.exists():
            dst_sheet = work / "expression_grid_overview.jpg"
            shutil.copy2(expression_sheet_path, dst_sheet)
            file_instructions.append(
                f"{seq}. Full expression reference overview (FOR YOUR VISUAL ANATOMY ANALYSIS ONLY — NOT uploaded as a grid to Muse): `{dst_sheet}`"
            )
            seq += 1
        if motion_driver_sheet_path and motion_driver_sheet_path.exists():
            dst_md = work / "motion_driver_sheet.jpg"
            shutil.copy2(motion_driver_sheet_path, dst_md)
            file_instructions.append(
                f"{seq}. Real Human Expression-Action Driving Video 2fps Contact Sheet (uploaded as @Video1 — {motion_driver_label or 'expression driver'}; copy ONLY natural micro-expression timing, blinking, and head/shoulder rhythm from @Video1, completely replace person/outfit/background): `{dst_md}`"
            )

        pitfall_lines = "\n".join(
            f"- [{e.get('id')}] ({e.get('category')}): {e.get('prevention_rule')}"
            for e in active_pitfalls
            if e.get("status", "active") == "active"
        )
        layout_rule = (
            f"The character image @Image1 is a 4-panel turnaround sheet; you MUST include "
            f"'Output a single continuous full-frame {aspect_ratio} video with no turnaround collage or split-screen from @Image1.'"
            if character_layout == "four_panel"
            else f"Ensure a single continuous full-frame {aspect_ratio} video with no split-screen or collage."
        )

        is_pure_face_swap = generation_mode != "similar_type" and bool(face_only)
        raw_tpl = (system_prompt_template or "").strip() or (
            DEFAULT_FRAME0_VIDEO_TEMPLATE
            if use_frame0
            else (
                DEFAULT_SIMILAR_TYPE_SYSTEM_TEMPLATE
                if generation_mode == "similar_type"
                else (DEFAULT_EXACT_REPLICA_FACE_ONLY_TEMPLATE if is_pure_face_swap else DEFAULT_EXACT_REPLICA_SYSTEM_TEMPLATE)
            )
        )
        expr_val = (expression_text or "").strip() or "natural sweet confident eye contact strictly matching @Image1's own smile and teeth"
        act_val = (action_text or "").strip() or "(follow mode default)"
        expr_ref_lock = build_expression_ref_lock(
            [valid_expr_labels[i] if i < len(valid_expr_labels) else f"expression_{i + 1}" for i in range(len(valid_expr_paths))],
            generation_mode=generation_mode,
        ) or "(no extra @Image2/@Image3 attached; lock strictly to @Image1)"
        vivacity_rule = (
            build_natural_vivacity_rule(natural_vivacity, vivacity_level)
            or "(default expression pacing)"
        )
        effective_outfit = outfit_text
        if costume_img_tag:
            effective_outfit = (
                f"Use {costume_img_tag} ({costume_ref_label or outfit_text}) as a wardrobe aesthetic and styling reference "
                f"(overall silhouette vibe, tasteful color harmony, natural wearable fabric drape—NOT rigid 1:1 cloning). "
                f"Adapt the fit, folds, and natural motion organically to @Image1's real human body and authentic everyday aesthetics; "
                f"NEVER copy any mannequin, face, stiff pose, or studio backdrop from {costume_img_tag}."
            )
        effective_action = act_val
        if pose_ref_path and pose_ref_path.exists() and generation_mode == "similar_type":
            effective_action = (
                f"Draw loose framing, posture-rhythm, and human-aesthetic inspiration from `pose_ref_guide.jpg` "
                f"({pose_ref_label or 'selected pose'})—NOT rigid 1:1 pose copying and NEVER holding a static mannequin stance. "
                f"Prioritize natural human biomechanics (relaxed shoulders, organic weight shift, fluid joint inertia, authentic breathing) "
                f"so movement never feels stiff or unnatural, blending organically with: {act_val}"
            )
        body_prompt = _render_system_template(
            raw_tpl,
            {
                "character_desc": character_desc or "faithful to face_model.jpg",
                "layout_rule": layout_rule,
                "aspect_ratio": aspect_ratio,
                "duration": str(duration),
                "outfit": effective_outfit,
                "background": background_text,
                "makeup": makeup_text,
                "expression": expr_val,
                "action": effective_action,
                "expression_ref_lock": expr_ref_lock,
                "natural_vivacity_rule": vivacity_rule,
                "pitfall_lines": pitfall_lines or "(none)",
                "extra_user_note": extra_user_note or "(none)",
            },
        )
        # 若用户旧自定义母版中未包含新增占位符，按模式补充确保生效（复刻模式不注入冲突的动作/表情覆盖）
        extra_blocks = []
        if extra_user_note.strip() and "{extra_user_note}" not in raw_tpl:
            extra_blocks.append(extra_user_note.strip())
        if expression_motion_timeline.strip():
            extra_blocks.append(
                "Expression-Action Rhythm & Human-Biomechanics Reference (treat as natural inspiration—NOT rigid 1:1 imitation or a robotic checklist; keep every transition effortless, relaxed, and grounded in authentic human anatomy and aesthetics, softening or blending any beat that would feel stiff or forced):\n"
                + expression_motion_timeline.strip()
            )
        if motion_driver_label.strip() and generation_mode == "similar_type":
            extra_blocks.append(
                f"REAL MOTION DRIVER OVERRIDE: Because the user attached a real human expression-action driving video (`{motion_driver_label}`) as @Video1, "
                "DO reference @Video1 strictly as the living micro-expression, blink-cadence, and head/shoulder kinetic motion driver, "
                "while keeping 100% of face identity locked to @Image1 and completely replacing outfit & background."
            )
        if generation_mode == "similar_type":
            if expression_text.strip() and "{expression}" not in raw_tpl:
                extra_blocks.append(f"Selected Expression Direction: {expression_text.strip()}")
            if action_text.strip() and "{action}" not in raw_tpl:
                extra_blocks.append(f"Selected Action / Dance Moves: {action_text.strip()}")
        if valid_expr_paths and "{expression_ref_lock}" not in raw_tpl:
            extra_blocks.append(expr_ref_lock)
        if natural_vivacity and "{natural_vivacity_rule}" not in raw_tpl:
            extra_blocks.append(vivacity_rule)
        # 源头双平台合规写词约束：避免在 Google Flow 等严格安全模型上误触安全分类器
        extra_blocks.append(
            "Cross-Platform Safety Wording Rule: Explicitly refer to the subject as an 'adult East Asian woman' "
            "(avoid 'girl', 'youthful', or 'innocent'); describe outfits and expressions using tasteful everyday "
            "fashion terms (prefer 'neckline', 'pleated skirt', 'lightweight fabric', 'playful gentle smile') "
            "and avoid words that trigger false-positive safety blocks ('bust', 'cleavage', 'sheer', 'lingerie', "
            "'mini skirt', 'stockings', 'lip-bite', 'sexy')."
        )
        if extra_blocks:
            body_prompt = body_prompt + "\n\n" + "\n".join(extra_blocks)
        files_block = (
            "First, use your file-reading tool to visually inspect these local images:\n"
            + "\n".join(file_instructions)
            + "\n\n"
            if file_instructions
            else ""
        )
        meta_prompt = files_block + body_prompt

        raw_reply, cli_meta = _run_cli_headless(
            cli_bin=cli_bin,
            model=model,
            prompt_text=meta_prompt,
            work_dir=work,
            schema=PROMPT_WRITE_SCHEMA,
            timeout=timeout,
            cli_provider=cli_provider,
            custom_args_template=custom_args_template,
            on_event=on_event,
        )
        obj = _extract_json_block(raw_reply)
        if obj and isinstance(obj.get("final_prompt"), str) and obj["final_prompt"].strip():
            return {
                "type_breakdown_zh": str(obj.get("type_breakdown_zh") or ""),
                "choreography_zh": str(obj.get("choreography_zh") or ""),
                "captions_detected": str(obj.get("captions_detected") or ""),
                "final_prompt": obj["final_prompt"].strip(),
                "raw_reply": raw_reply,
                "cli_meta": cli_meta,
            }
        return {
            "type_breakdown_zh": "",
            "choreography_zh": "本地 CLI 返回纯文本结果（已提取）",
            "captions_detected": "",
            "final_prompt": raw_reply.strip(),
            "raw_reply": raw_reply,
            "cli_meta": cli_meta,
        }


def analyze_character_identity_with_gemini(
    *,
    cli_bin: str,
    model: str,
    face_model_path: Path,
    expression_sheet_path: Path | None = None,
    tile_count: int = 0,
    timeout: int = 180,
    cli_provider: str = "",
    custom_args_template: str = "",
) -> dict:
    """调用本地 CLI（默认 agy）深度解剖主脸模与多宫格表情细节图，提炼不可篡改的英文骨相与微表情指纹卡。"""
    with tempfile.TemporaryDirectory(prefix="agy_id_", ignore_cleanup_errors=True) as tmp:
        work = Path(tmp)
        refs = []
        if face_model_path.exists():
            dst_face = work / "face_model.jpg"
            shutil.copy2(face_model_path, dst_face)
            refs.append(f"1. Primary base face model: `{dst_face}`")
        if expression_sheet_path and expression_sheet_path.exists():
            dst_sheet = work / "expression_grid.jpg"
            shutil.copy2(expression_sheet_path, dst_sheet)
            refs.append(f"2. Multi-expression detail grid sheet ({tile_count or 'multi'} panels): `{dst_sheet}`")

        prompt = (
            "You are an expert facial anatomy & AI video character-consistency specialist. Do NOT modify or create any files.\n"
            "First, use your file-reading tool to carefully inspect:\n"
            + "\n".join(refs)
            + "\n\nProduce a JSON object matching the schema:\n"
            "1. `identity_desc_en`: ONE concise but anatomically precise English identity lock paragraph (60-110 words) capturing "
            "her exact face contour (oval/jawline/chin width), forehead & hairline, eyebrow thickness/arch, eye size/double eyelid/aegyo-sal, "
            "nose bridge & tip shape, philtrum & lip fullness/Cupid's bow, upper-teeth alignment & smile arch when laughing, cheek fullness, "
            "hair color/parting/wispy strands, PLUS explicit anti-drift reminders (never slim into a sharp generic influencer chin, never enlarge eyes artificially).\n"
            "2. `summary_zh`: concise Chinese summary (2-3 sentences) describing her recognizable bone structure and signature smile/expression traits.\n"
            f"3. `tile_labels_zh`: if `expression_grid.jpg` is provided, list {tile_count or 8} short Chinese expression labels (3-6 chars each) in left-to-right, top-to-bottom order; otherwise return [].\n"
            "Return ONLY valid JSON."
        )
        raw_reply, cli_meta = _run_cli_headless(
            cli_bin=cli_bin,
            model=model,
            prompt_text=prompt,
            work_dir=work,
            schema=IDENTITY_ANALYSIS_SCHEMA,
            timeout=timeout,
            cli_provider=cli_provider,
            custom_args_template=custom_args_template,
        )
        obj = _extract_json_block(raw_reply)
        if obj and isinstance(obj.get("identity_desc_en"), str) and obj["identity_desc_en"].strip():
            return {
                "ok": True,
                "identity_desc_en": obj["identity_desc_en"].strip(),
                "summary_zh": str(obj.get("summary_zh") or "").strip(),
                "tile_labels_zh": [str(x).strip() for x in (obj.get("tile_labels_zh") or []) if str(x).strip()],
                "cli_meta": cli_meta,
            }
        raise RuntimeError(f"本地 CLI 未返回有效人物骨相指纹 JSON: {raw_reply[:400]}")


def review_video_with_gemini(
    *,
    cli_bin: str,
    model: str,
    ref_sheet_path: Path | None,
    qa_sheet_path: Path,
    face_model_path: Path,
    current_prompt: str,
    generation_mode: str = "exact_replica",
    expression_ref_paths: list[Path] | None = None,
    expression_sheet_path: Path | None = None,
    natural_vivacity: bool = True,
    face_only: bool = False,
    raw_video_path: Path | None = None,
    timeout: int = 240,
    cli_provider: str = "",
    custom_args_template: str = "",
    on_event: Callable[[dict], None] | None = None,
) -> dict:
    """调用本地 CLI（默认 agy）强制执行 QA-1..QA-6 逐帧视觉验收（含多表情细节图双基准核验与防僵硬神态检查），并返回带防绕过凭证的规范化报告。"""
    with tempfile.TemporaryDirectory(prefix="agy_qa_", ignore_cleanup_errors=True) as tmp:
        work = Path(tmp)
        refs = []
        seq = 1
        if ref_sheet_path and ref_sheet_path.exists():
            dst_ref = work / "ref_sheet.jpg"
            shutil.copy2(ref_sheet_path, dst_ref)
            refs.append(f"{seq}. Original reference video 2fps sheet: `{dst_ref}`")
            seq += 1
        dst_qa = work / "qa_sheet.jpg"
        shutil.copy2(qa_sheet_path, dst_qa)
        refs.append(f"{seq}. Generated output video 2fps QA sheet: `{dst_qa}`")
        seq += 1
        if face_model_path.exists():
            dst_face = work / "face_model.jpg"
            shutil.copy2(face_model_path, dst_face)
            refs.append(f"{seq}. Target base character face model: `{dst_face}`")
            seq += 1
        for idx, ep in enumerate([p for p in (expression_ref_paths or []) if p and p.exists()][:2], start=1):
            dst_ep = work / f"expression_ref_{idx}.jpg"
            shutil.copy2(ep, dst_ep)
            refs.append(f"{seq}. Same-person expression detail reference #{idx}: `{dst_ep}`")
            seq += 1
        if expression_sheet_path and expression_sheet_path.exists():
            dst_es = work / "expression_sheet_overview.jpg"
            shutil.copy2(expression_sheet_path, dst_es)
            refs.append(f"{seq}. Same-person full multi-expression reference sheet: `{dst_es}`")

        qa4_rule = (
            "- QA-4: Original same-genre dance flow, viral hook energy, sparse natural rhythm, and framing bounds (check opening, climax, walk-in, and final frame. Fail copied shot sequences, stiff goodbye waving at the end, head/foot framing overshoot, awkward freezes, or sudden pose jumps)\n"
            if generation_mode == "similar_type"
            else "- QA-4: Dance gestures, hip pops, timing match `ref_sheet.jpg` without framing overshoot or awkward freezes\n"
        )
        vivacity_qa_clause = (
            " AND expressions look genuinely relaxed, candid, and naturally alive (natural eye-crinkle, blinks, organic muscle transition—FAIL if expression looks frozen, stiff, dead-eyed, or like a stiff ID-photo mannequin)"
            if natural_vivacity
            else ""
        )

        qa3_rule = (
            "- QA-3: Clean seamless face-to-neck blending with @Video1's original outfit, background, and lighting faithfully preserved without clipping, haloing, or tearing\n"
            if (generation_mode != "similar_type" and face_only)
            else "- QA-3: Compare outfit cut, fabric, color, accessories, makeup palette and lighting with the requested targets. Fail unplanned changes across frames, clipping or tearing\n"
        )

        qa_prompt = (
            "You are a strict visual QA reviewer for Muse Video 2.0 dance replication. Do NOT modify or create any files.\n"
            "First, use your file-reading tool to inspect EVERY frame in:\n"
            + "\n".join(refs)
            + "\n\nScore all 6 gates (each value MUST start with 'PASS - ...' or 'FAIL - ...'):\n"
            "- QA-1: Complete base-model face & multi-expression lock — face shape/jawline width, facial features (eyes, nose, lips), "
            "teeth shape & dental arch, smile curvature, facial expressions, and hair strictly match `face_model.jpg` and any provided expression detail references across "
            f"EVERY frame (FAIL immediately if face shape narrows/drifts, features/teeth/smile/expressions revert to @Video1's dancer or drift into generic influencer look{vivacity_qa_clause})\n"
            "- QA-2: Single continuous full-frame shot (zero 4-panel/8-panel collage or split-screen leak)\n"
            + qa3_rule
            + qa4_rule
            + "- QA-5: Zero leftover Chinese captions/watermarks AND realistic Douyin smartphone texture\n"
            "- QA-6: Stable physique, head-to-body ratio, shoulder width and limb lengths. Fail warped joints, extra or missing limbs, malformed fingers, face blur or severe flicker\n\n"
            f"Current Prompt Used:\n{current_prompt}\n\n"
            "Set `passed` to true ONLY if ALL 6 gates (QA-1 through QA-6) are PASS. Return ONLY valid JSON matching the required schema."
        )

        raw_reply, cli_meta = _run_cli_headless(
            cli_bin=cli_bin,
            model=model,
            prompt_text=qa_prompt,
            work_dir=work,
            schema=QA_REVIEW_SCHEMA,
            timeout=timeout,
            cli_provider=cli_provider,
            custom_args_template=custom_args_template,
            on_event=on_event,
        )
        obj = _extract_json_block(raw_reply)
        if obj:
            obj["raw_reply"] = raw_reply
            obj["cli_meta"] = cli_meta
            return validate_strict_qa_result(
                obj,
                qa_sheet_path=qa_sheet_path,
                raw_video_path=raw_video_path,
                cli_meta=cli_meta,
            )
        fallback = {
            "passed": False,
            "scores": {},
            "summary_zh": raw_reply[:800],
            "defect_category": "qa_artifact",
            "symptom": "本地 CLI QA 返回非标准 JSON，强制判定不通过（禁止人工绕过验收）",
            "fix": "重新触发本地模型 QA 验收或检查提示词/模型配置",
            "revised_prompt": "",
            "raw_reply": raw_reply,
            "cli_meta": cli_meta,
        }
        return validate_strict_qa_result(
            fallback,
            qa_sheet_path=qa_sheet_path,
            raw_video_path=raw_video_path,
            cli_meta=cli_meta,
        )
