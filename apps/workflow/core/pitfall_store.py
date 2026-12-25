# -*- coding: utf-8 -*-
"""独立工作台避坑记忆库（生成前预检 preflight + 缺陷沉淀 record）。"""

from __future__ import annotations

import datetime
import json
import re
import shutil
from pathlib import Path

VALID_CATEGORIES = (
    "pipeline",
    "qa_face",
    "qa_collage",
    "qa_outfit",
    "qa_motion",
    "qa_text",
    "qa_artifact",
    "metadata",
)


class PitfallStore:
    """管理独立工作台 data/pitfalls.json 与 data/lessons-learned.md。"""

    def __init__(self, data_dir: Path) -> None:
        self.data_dir = data_dir
        self.json_path = data_dir / "pitfalls.json"
        self.seed_path = data_dir / "pitfalls.seed.json"
        self.md_path = data_dir / "lessons-learned.md"
        self._ensure_initialized()

    def _ensure_initialized(self) -> None:
        self.data_dir.mkdir(parents=True, exist_ok=True)
        if not self.json_path.exists():
            if self.seed_path.exists():
                shutil.copy2(self.seed_path, self.json_path)
            else:
                self.json_path.write_text(
                    json.dumps({"schema_version": 1, "updated_at": "", "entries": []}, ensure_ascii=False, indent=2) + "\n",
                    encoding="utf-8",
                )
        if not self.md_path.exists():
            data = json.loads(self.json_path.read_text(encoding="utf-8"))
            self.md_path.write_text(self._render_md(data), encoding="utf-8")

    def load(self) -> dict:
        self._ensure_initialized()
        return json.loads(self.json_path.read_text(encoding="utf-8"))

    def _render_md(self, ledger: dict) -> str:
        lines = [
            "# 独立工作台历史踩坑与避坑台账",
            "",
            "| 编号 | 分类 | 次数 | 症状 | 根因 | 避坑铁律 |",
            "| :--- | :--- | :--- | :--- | :--- | :--- |",
        ]
        for e in ledger.get("entries", []):
            if e.get("status", "active") != "active":
                continue
            esc = lambda v: str(v or "").replace("|", "\\|").replace("\n", " ").strip()
            lines.append(
                f"| {esc(e.get('id'))} | `{esc(e.get('category'))}` | {e.get('occurrences', 1)} | "
                f"{esc(e.get('symptom'))} | {esc(e.get('root_cause'))} | {esc(e.get('prevention_rule'))} |"
            )
        lines.append("")
        return "\n".join(lines)

    def _save(self, ledger: dict) -> None:
        ledger["updated_at"] = datetime.datetime.now().astimezone().isoformat(timespec="seconds")
        self.json_path.write_text(json.dumps(ledger, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        self.md_path.write_text(self._render_md(ledger), encoding="utf-8")

    def preflight(self, prompt_text: str, generation_mode: str = "exact_replica") -> tuple[bool, str, list[str]]:
        """对提示词执行历史避坑护栏预检，返回 (是否通过, 详情日志, 违规列表)。"""
        ledger = self.load()
        active = [e for e in ledger.get("entries", []) if e.get("status", "active") == "active"]
        mode_label = "同类爆款二创 (similar_type)" if generation_mode == "similar_type" else "完整动作复刻 (exact_replica)"
        logs = [f"[预检启动] 模式={mode_label} | 已加载 {len(active)} 条活跃避坑规则："]
        for e in active:
            logs.append(f"  - [{e['id']}][{e['category']}][x{e.get('occurrences', 1)}] {e['prevention_rule']}")

        violations: list[str] = []
        if generation_mode != "similar_type" and "@Video1" not in prompt_text:
            violations.append("缺少 @Video1 参考视频绑定标记")
        if "@Image1" not in prompt_text:
            violations.append("缺少 @Image1 基础人模绑定标记")
        for e in active:
            guard = (e.get("prompt_guardrail") or "").strip()
            if guard and not re.search(guard, prompt_text, re.I):
                violations.append(f"未满足护栏 [{e['id']}] ({e['category']}): {e['prevention_rule']}")

        if violations:
            logs.append("[预检拦截] 发现以下风险项：")
            for idx, v in enumerate(violations, 1):
                logs.append(f"  {idx}. {v}")
            return False, "\n".join(logs), violations

        logs.append("[预检通过] 提示词已全部覆盖历史避坑护栏。")
        return True, "\n".join(logs), []

    def record(
        self,
        *,
        category: str,
        symptom: str,
        root_cause: str,
        fix_applied: str,
        prevention_rule: str,
        prompt_guardrail: str = "",
    ) -> dict:
        """沉淀或去重累加一条避坑记录。"""
        cat = category if category in VALID_CATEGORIES else "qa_artifact"
        ledger = self.load()
        entries = ledger.setdefault("entries", [])
        now_str = datetime.datetime.now().astimezone().isoformat(timespec="seconds")
        norm = re.sub(r"\s+", " ", symptom.strip()).lower()

        existing = next(
            (
                e
                for e in entries
                if e.get("category") == cat
                and re.sub(r"\s+", " ", str(e.get("symptom", "")).strip()).lower() == norm
            ),
            None,
        )
        if existing:
            existing["occurrences"] = int(existing.get("occurrences", 1)) + 1
            existing["timestamp"] = now_str
            existing["root_cause"] = root_cause.strip() or existing.get("root_cause", "")
            existing["fix_applied"] = fix_applied.strip() or existing.get("fix_applied", "")
            existing["prevention_rule"] = prevention_rule.strip() or existing.get("prevention_rule", "")
            if prompt_guardrail.strip():
                existing["prompt_guardrail"] = prompt_guardrail.strip()
            self._save(ledger)
            return existing

        next_num = 1
        for e in entries:
            m = re.match(r"L-(\d+)$", str(e.get("id", "")))
            if m:
                next_num = max(next_num, int(m.group(1)) + 1)
        entry = {
            "id": f"L-{next_num:03d}",
            "timestamp": now_str,
            "category": cat,
            "symptom": symptom.strip(),
            "root_cause": root_cause.strip(),
            "fix_applied": fix_applied.strip(),
            "prompt_guardrail": prompt_guardrail.strip(),
            "prevention_rule": prevention_rule.strip(),
            "occurrences": 1,
            "status": "active",
        }
        entries.append(entry)
        self._save(ledger)
        return entry

    def set_status(self, entry_id: str, status: str) -> dict | None:
        """切换避坑记录的启用状态（active / archived）。"""
        st = "archived" if status == "archived" else "active"
        ledger = self.load()
        target = next((e for e in ledger.get("entries", []) if e.get("id") == entry_id), None)
        if not target:
            return None
        target["status"] = st
        self._save(ledger)
        return target
