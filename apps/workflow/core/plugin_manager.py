# -*- coding: utf-8 -*-
"""可热插拔视频处理插件管理器（自动扫描 plugins/*.py、支持运行时启停、参数热更新与热重载）。"""

from __future__ import annotations

import datetime
import importlib.util
import json
import threading
from pathlib import Path
from typing import Any

STAGE_ORDER = ("ingest", "analyze", "preprocess", "character", "qa", "package", "custom")
STAGE_LABELS = {
    "ingest": "素材采集",
    "analyze": "爆款拆解",
    "preprocess": "视频预处理",
    "character": "人模与表情",
    "qa": "模型验收",
    "package": "封装导出",
    "custom": "扩展插件",
}


class PluginDisabledError(RuntimeError):
    """当调用了已被用户拔出/禁用的插件时抛出。"""


class PluginManager:
    """扫描并管理 plugins/*.py 中的可插拔视频处理插件。"""

    def __init__(self, plugins_dir: Path, data_dir: Path, base_dir: Path) -> None:
        self.plugins_dir = plugins_dir
        self.data_dir = data_dir
        self.base_dir = base_dir
        self.config_file = data_dir / "plugins_config.json"
        self._lock = threading.RLock()
        self._plugins: dict[str, dict[str, Any]] = {}
        self.plugins_dir.mkdir(parents=True, exist_ok=True)
        self.data_dir.mkdir(parents=True, exist_ok=True)
        self.reload()

    def _load_saved_cfg(self) -> dict[str, dict]:
        if not self.config_file.exists():
            return {}
        try:
            obj = json.loads(self.config_file.read_text(encoding="utf-8"))
            return obj if isinstance(obj, dict) else {}
        except Exception:  # noqa: BLE001
            return {}

    def _save_cfg(self, cfg: dict[str, dict]) -> None:
        self.config_file.write_text(json.dumps(cfg, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    def reload(self) -> list[dict]:
        """动态扫描并热重载 plugins/*.py 中所有合法插件模块。"""
        with self._lock:
            saved = self._load_saved_cfg()
            discovered: dict[str, dict[str, Any]] = {}
            for py_file in sorted(self.plugins_dir.glob("*.py")):
                if py_file.name.startswith("_"):
                    continue
                mod_name = f"museflow_plugin_{py_file.stem}"
                try:
                    spec = importlib.util.spec_from_file_location(mod_name, str(py_file))
                    if not spec or not spec.loader:
                        continue
                    mod = importlib.util.module_from_spec(spec)
                    spec.loader.exec_module(mod)
                    meta = getattr(mod, "PLUGIN_META", None)
                    run_fn = getattr(mod, "run", None)
                    if not isinstance(meta, dict) or not callable(run_fn):
                        continue
                    pid = str(meta.get("id") or py_file.stem).strip()
                    locked = bool(meta.get("locked_enabled", False))
                    user_entry = saved.get(pid) or {}
                    enabled = True if locked else bool(user_entry.get("enabled", meta.get("default_enabled", True)))
                    merged_cfg = dict(meta.get("default_config") or {})
                    if isinstance(user_entry.get("config"), dict):
                        merged_cfg.update(user_entry["config"])
                    discovered[pid] = {
                        "id": pid,
                        "name": str(meta.get("name") or pid),
                        "stage": str(meta.get("stage") or "custom"),
                        "stage_label": STAGE_LABELS.get(str(meta.get("stage") or "custom"), "扩展插件"),
                        "version": str(meta.get("version") or "1.0.0"),
                        "description": str(meta.get("description") or ""),
                        "builtin": bool(meta.get("builtin", False)),
                        "locked_enabled": locked,
                        "enabled": enabled,
                        "config": merged_cfg,
                        "default_config": dict(meta.get("default_config") or {}),
                        "file": str(py_file),
                        "filename": py_file.name,
                        "loaded_at": datetime.datetime.now().astimezone().isoformat(timespec="seconds"),
                        "_run": run_fn,
                    }
                except Exception as exc:  # noqa: BLE001
                    discovered[f"broken_{py_file.stem}"] = {
                        "id": f"broken_{py_file.stem}",
                        "name": f"{py_file.name} (加载失败)",
                        "stage": "custom",
                        "stage_label": "加载异常",
                        "version": "-",
                        "description": f"插件加载报错: {exc}",
                        "builtin": False,
                        "locked_enabled": False,
                        "enabled": False,
                        "config": {},
                        "default_config": {},
                        "file": str(py_file),
                        "filename": py_file.name,
                        "error": str(exc),
                        "_run": None,
                    }
            self._plugins = discovered
            return self.list_plugins()

    def list_plugins(self) -> list[dict]:
        with self._lock:
            order_map = {s: idx for idx, s in enumerate(STAGE_ORDER)}
            rows = []
            for p in self._plugins.values():
                rows.append({k: v for k, v in p.items() if not k.startswith("_")})
            rows.sort(key=lambda x: (order_map.get(x["stage"], 99), x["id"]))
            return rows

    def get_plugin(self, plugin_id: str) -> dict | None:
        with self._lock:
            p = self._plugins.get(plugin_id)
            return {k: v for k, v in p.items() if not k.startswith("_")} if p else None

    def is_enabled(self, plugin_id: str) -> bool:
        with self._lock:
            p = self._plugins.get(plugin_id)
            return bool(p and p.get("enabled") and callable(p.get("_run")))

    def set_plugin_state(
        self,
        plugin_id: str,
        *,
        enabled: bool | None = None,
        config: dict | None = None,
    ) -> dict:
        with self._lock:
            p = self._plugins.get(plugin_id)
            if not p:
                raise ValueError(f"未找到插件: {plugin_id}")
            if enabled is not None:
                if p.get("locked_enabled") and not enabled:
                    raise PermissionError(f"安全策略锁定：插件【{p['name']}】为系统强制门禁，不允许禁用。")
                p["enabled"] = bool(enabled)
            if isinstance(config, dict):
                merged = dict(p.get("config") or {})
                merged.update(config)
                p["config"] = merged

            saved = self._load_saved_cfg()
            saved[plugin_id] = {
                "enabled": p["enabled"],
                "config": p["config"],
                "updated_at": datetime.datetime.now().astimezone().isoformat(timespec="seconds"),
            }
            self._save_cfg(saved)
            return {k: v for k, v in p.items() if not k.startswith("_")}

    def invoke(
        self,
        plugin_id: str,
        payload: dict[str, Any],
        *,
        config_override: dict[str, Any] | None = None,
        ctx: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """执行指定视频处理插件；若该插件已被用户拔出/禁用则抛出 PluginDisabledError。"""
        with self._lock:
            p = self._plugins.get(plugin_id)
            if not p or not callable(p.get("_run")):
                raise PluginDisabledError(f"视频处理插件未安装或未加载: {plugin_id}")
            if not p.get("enabled"):
                raise PluginDisabledError(f"视频处理插件【{p['name']}】当前已关闭/拔出，请在『预设 -> 视频插件』中启用。")
            run_fn = p["_run"]
            eff_cfg = dict(p.get("config") or {})
            if isinstance(config_override, dict):
                eff_cfg.update({k: v for k, v in config_override.items() if v is not None})

        runtime_ctx = {
            "base_dir": self.base_dir,
            "data_dir": self.data_dir,
            "plugins_dir": self.plugins_dir,
            **(ctx or {}),
        }
        return run_fn(payload, eff_cfg, runtime_ctx)
