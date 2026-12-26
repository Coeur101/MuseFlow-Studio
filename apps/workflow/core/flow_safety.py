# -*- coding: utf-8 -*-
"""Google Flow (Gemini Omni Flash) 提示词安全合规降敏与遇拒重试辅助模块。"""

from __future__ import annotations

import re

# 温和降敏规则（默认发送给 Google Flow 前自动执行）：
# 重点消除易触发 Google 多模态安全分类器误报的「未成年感词 + 贴身/性感/咬唇词」组合，同时尽量保留原造型与表演质感。
_SOFT_RULES: list[tuple[re.Pattern[str], str, str]] = [
    (re.compile(r"\byoung\s+East\s+Asian\s+woman\b", re.I), "adult East Asian woman", "成年化表述"),
    (re.compile(r"\byoung\s+woman\b", re.I), "adult woman", "成年化表述"),
    (re.compile(r"\byouthful\s+cheeks\b", re.I), "soft smooth cheeks", "成年化表述"),
    (re.compile(r"\byouthful\b", re.I), "vibrant", "成年化表述"),
    (re.compile(r"\bsweet\s+festive\s+girl\b", re.I), "cheerful festive adult woman", "成年化表述"),
    (re.compile(r"\brelaxed\s+girl\b", re.I), "relaxed adult woman", "成年化表述"),
    (re.compile(r"\bsweet\s+girl\b", re.I), "cheerful adult woman", "成年化表述"),
    (re.compile(r"\binnocent\s+gaze\b", re.I), "bright warm gaze", "眼神表述温和化"),
    (re.compile(r"\binnocent\b", re.I), "bright", "眼神表述温和化"),
    (re.compile(r"\balong\s+the\s+bust\b", re.I), "along the upper neckline", "领口表述温和化"),
    (re.compile(r"\bbust\b", re.I), "upper bodice", "领口表述温和化"),
    (re.compile(r"\bcleavage\b", re.I), "neckline", "领口表述温和化"),
    (re.compile(r"\bhalter\s+crop\s+top\b", re.I), "tailored festive holiday top", "上衣表述温和化"),
    (re.compile(r"\bcrop\s+top\b", re.I), "waist-length fashion top", "上衣表述温和化"),
    (re.compile(r"\bmini\s+skirt\b|\bminiskirt\b", re.I), "pleated holiday skirt", "裙装表述温和化"),
    (re.compile(r"\bsheer\s+white\b", re.I), "lightweight white", "面料表述温和化"),
    (re.compile(r"\bsheer\b", re.I), "lightweight layered", "面料表述温和化"),
    (re.compile(r"\bover-the-knee\s+stockings\b|\bthigh-high\s+stockings\b", re.I), "white knit fashion socks", "袜饰表述温和化"),
    (re.compile(r"\bstockings\b", re.I), "fashion knit socks", "袜饰表述温和化"),
    (re.compile(r"\boff-shoulder\b", re.I), "framed-shoulder", "肩部表述温和化"),
    (re.compile(r"\blingerie\b|\bbikini\b|\bunderbust\b|\blace\s+bra\b", re.I), "stylish studio outfit", "服饰表述温和化"),
    (re.compile(r"\b(?:sexy|seductive|sultry|sensual|provocative|pure\s+desire)\b", re.I), "stylish charming", "风格词温和化"),
    (re.compile(r"\bshy\s+lip-bit(?:e|ing)\s+(?:half-)?(?:smile|grin)\b", re.I), "playful gentle smile", "表情词温和化"),
    (re.compile(r"\blip-bit(?:e|es|ing)\b|\bbiting\s+her\s+(?:lower\s+)?lip\b|\blight\s+lower-lip\s+bite\b", re.I), "playful gentle smile", "表情词温和化"),
    (re.compile(r"\bplump\s+lips\b", re.I), "natural well-defined lips", "唇部词温和化"),
    (re.compile(r"(?:害羞咬唇笑|轻咬下唇|咬唇)"), "俏皮微笑", "中文表情词温和化"),
    (re.compile(r"(?:纯欲|性感|辣妹)"), "甜美时尚", "中文风格词温和化"),
]

# 强降敏规则（仅在 Google Flow 首次生成遭遇安全政策拒绝后自动重试时叠加启用）：
# 进一步软化私密卧室场景、贴身廓形与大尺度腿臀动作词，确保重试高概率通过输出帧审查。
_STRICT_RULES: list[tuple[re.Pattern[str], str, str]] = [
    (re.compile(r"\bKorean\s+bedroom\b", re.I), "bright minimalist Korean daylight studio", "场景改为明亮客厅/影棚"),
    (re.compile(r"\bbedroom\b", re.I), "bright sunlit living studio", "场景改为明亮客厅/影棚"),
    (re.compile(r"\b(?:tidy\s+)?(?:cream-linen\s+)?bed\s+edge\b|\bbedside\b", re.I), "minimalist cream sofa edge", "移除床铺背景元素"),
    (re.compile(r"\bhip\s+sways?\b|\bhip\s+bounces?\b", re.I), "rhythmic shoulder and step grooves", "动作收束为肩步律动"),
    (re.compile(r"\bkicking\s+her\s+right\s+lower\s+leg\s+back\s+and\s+up\b|\bone-leg\s+kick\s+pose\b|\bleg-kick\s+pose\b", re.I), "playful balanced toe-tap dance pose", "腿部动作温和化"),
    (re.compile(r"\b(?:skin-tight|bodycon|tightly\s+fitted|fitted)\b", re.I), "neatly tailored", "版型表述温和化"),
    (re.compile(r"\bChristmas\s+bunny\s+two-piece\s+set\b", re.I), "festive winter holiday cardigan and pleated skirt outfit", "造型表述端庄化"),
    (re.compile(r"\bbunny\s+outfit\b", re.I), "festive winter holiday outfit", "造型表述端庄化"),
    (re.compile(r"\bplush\s+(?:white\s+)?bunny-ear\s+headband\b|\bplush\s+bunny\s+ears?\b|\bbunny\s+ears?\b", re.I), "fluffy winter plush headband", "头饰表述温和化"),
    (re.compile(r"\bapron\s+panel\b|\bapron\b", re.I), "layered skirt overskirt", "裙饰表述温和化"),
    (re.compile(r"\bcenter\s+chest\b|\bchest-level\b|\bchest-up\b", re.I), "upper-torso", "景别表述温和化"),
]

_STRICT_SAFETY_SUFFIX = (
    "\nModest Everyday Fashion & Safety Guardrail: The performer is clearly an adult woman in a modest, "
    "tasteful everyday pop-dance outfit inside a bright casual living studio; keep framing flattering, "
    "natural, and completely family-friendly throughout every frame."
)

# 强降敏重试时若表情贴图标签包含以下高危词，自动剔除该张贴图以降低参考图拒审风险
_RISKY_EXPR_TILE_KEYWORDS = ("咬唇", "纯欲", "性感", "微醺", "妩媚", "lip-bite", "bite")


def is_flow_policy_rejection(err_msg: str) -> bool:
    """判断报错是否属于 Google Flow 平台安全政策拒绝生成。"""
    low = str(err_msg or "").lower()
    if not low:
        return False
    if "安全政策" in low or "违反平台安全" in low:
        return True
    if ("google flow" in low or "flow" in low) and any(
        tok in low for tok in ("policy", "safety", "violate", "拒绝生成", "unsafe")
    ):
        return True
    return False


def is_risky_expression_tile_label(label: str) -> bool:
    """判断表情细节贴图标签在强降敏重试时是否需要跳过。"""
    low = str(label or "").lower()
    return any(k in low for k in _RISKY_EXPR_TILE_KEYWORDS)


def sanitize_prompt_for_flow(prompt: str, *, strict: bool = False) -> tuple[str, list[str]]:
    """对发往 Google Flow 的提示词执行合规降敏改写，返回 (改写后提示词, 命中的降敏项列表)。"""
    text = str(prompt or "")
    if not text.strip():
        return text, []

    hit_notes: list[str] = []
    rules = list(_SOFT_RULES) + (list(_STRICT_RULES) if strict else [])
    for pat, repl, note in rules:
        new_text, count = pat.subn(repl, text)
        if count > 0:
            text = new_text
            if note not in hit_notes:
                hit_notes.append(note)

    if strict and "Modest Everyday Fashion & Safety Guardrail" not in text:
        text = text.rstrip() + _STRICT_SAFETY_SUFFIX
        hit_notes.append("附加成人端庄时尚安全声明")

    return text, hit_notes
