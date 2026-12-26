# -*- coding: utf-8 -*-
"""可拖拽连线 DAG 工作流执行引擎（本地独立运行 · 强制本地模型 QA 验收 · 实时 SSE 推流）。"""

from __future__ import annotations

import collections
import datetime
import json
import queue
import re
import threading
import time
import urllib.parse
import uuid
from pathlib import Path
from typing import Any, Callable

from .viral_analyzer import remix_brief
from .douyin_parser import parse_and_download_douyin
from .flow_safety import (
    is_flow_policy_rejection,
    is_risky_expression_tile_label,
    sanitize_prompt_for_flow,
)
from .muse_client import OMNI, video_options
from .gemini_cli import (
    compute_file_sha256,
    design_frame0_prompt_with_gemini,
    review_video_with_gemini,
    write_muse_prompt_with_gemini,
)
from .viral_asset_extractor import extract_reference_frame
from .video_similarity import check_similarity
from .video_ops import (
    load_asset_index,
    inject_iphone18pro_metadata,
    make_contact_sheet,
    register_asset,
    strip_c2pa_from_mp4,
)


def _now_iso() -> str:
    return datetime.datetime.now().astimezone().isoformat(timespec="seconds")


class WorkflowCancelledError(RuntimeError):
    """用户主动取消工作流运行。"""


class WorkflowEngine:
    """管理基于 React Flow 图结构的工作流 DAG 执行、历史持久化与 SSE 实时事件流。"""

    def __init__(
        self,
        *,
        data_dir: Path,
        inputs_dir: Path,
        outputs_dir: Path,
        jobs_dir: Path,
        resources_dir: Path,
        pitfalls,
        load_settings_fn: Callable[[], dict],
        load_state_fn: Callable[[], dict],
        save_state_fn: Callable[[dict], None],
        state_lock: threading.RLock,
        list_characters_fn: Callable[[], list[dict]],
        make_muse_client_fn: Callable[[], Any],
        build_rule_prompt_fn: Callable[..., str],
        path_to_web_url_fn: Callable[[str], str],
        fetch_muse_media_fn: Callable[..., dict],
        load_muse_media_cache_fn: Callable[[], dict | None] | None = None,
        plugins=None,
        expression_motions=None,
        prepare_remix_fn: Callable[[str], tuple[dict, dict]] | None = None,
    ) -> None:
        self.data_dir = data_dir
        self.inputs_dir = inputs_dir
        self.outputs_dir = outputs_dir
        self.jobs_dir = jobs_dir
        self.resources_dir = resources_dir
        self.runs_dir = data_dir / "workflow_runs"
        self.runs_file = data_dir / "workflow_runs.json"
        self.pitfalls = pitfalls
        self.plugins = plugins
        self.expression_motions = expression_motions
        self.prepare_remix = prepare_remix_fn
        self.load_settings = load_settings_fn
        self.load_state = load_state_fn
        self.save_state = save_state_fn
        self.state_lock = state_lock
        self.list_characters = list_characters_fn
        self.make_muse_client = make_muse_client_fn
        self.build_rule_prompt = build_rule_prompt_fn
        self.path_to_web_url = path_to_web_url_fn
        self.fetch_muse_media = fetch_muse_media_fn
        self.load_muse_media_cache = load_muse_media_cache_fn

        self._lock = threading.RLock()
        self._cancel_flags: dict[str, threading.Event] = {}
        self._subscribers: dict[str, list[queue.Queue]] = {}
        self._ensure_initialized()

    def _ensure_initialized(self) -> None:
        self.runs_dir.mkdir(parents=True, exist_ok=True)
        with self._lock:
            if not self.runs_file.exists():
                self.runs_file.write_text(
                    json.dumps({"schema_version": 1, "runs": []}, ensure_ascii=False, indent=2) + "\n",
                    encoding="utf-8",
                )

    def _load_runs(self) -> list[dict]:
        self._ensure_initialized()
        with self._lock:
            try:
                data = json.loads(self.runs_file.read_text(encoding="utf-8"))
                return data.get("runs") or []
            except Exception:  # noqa: BLE001
                return []

    def _save_runs(self, runs: list[dict]) -> None:
        with self._lock:
            trimmed = runs[:80]
            tmp = self.runs_file.with_suffix(".tmp")
            tmp.write_text(
                json.dumps({"schema_version": 1, "updated_at": _now_iso(), "runs": trimmed}, ensure_ascii=False, indent=2)
                + "\n",
                encoding="utf-8",
            )
            tmp.replace(self.runs_file)

    def list_runs(self) -> list[dict]:
        return self._load_runs()

    def get_run(self, run_id: str) -> dict | None:
        return next((r for r in self._load_runs() if r.get("id") == run_id), None)

    def subscribe(self, run_id: str) -> queue.Queue:
        q: queue.Queue = queue.Queue(maxsize=256)
        with self._lock:
            self._subscribers.setdefault(run_id, []).append(q)
        return q

    def unsubscribe(self, run_id: str, q: queue.Queue) -> None:
        with self._lock:
            subs = self._subscribers.get(run_id) or []
            if q in subs:
                subs.remove(q)

    def _publish(self, run_id: str, event: dict) -> None:
        with self._lock:
            subs = list(self._subscribers.get(run_id) or [])
        for q in subs:
            try:
                q.put_nowait(event)
            except queue.Full:
                pass

    def _mutate_run(self, run_id: str, mutator: Callable[[dict], None]) -> dict | None:
        with self._lock:
            runs = self._load_runs()
            target = next((r for r in runs if r.get("id") == run_id), None)
            if not target:
                return None
            mutator(target)
            target["updated_at"] = _now_iso()
            self._save_runs(runs)
            return target

    def cancel_run(self, run_id: str) -> bool:
        ev = self._cancel_flags.get(run_id)
        if ev:
            ev.set()
            self._append_log(run_id, "", "收到取消指令，正在安全中断工作流...")
            return True
        return False

    def _append_log(self, run_id: str, node_id: str, line: str, level: str = "info") -> None:
        ts = _now_iso()
        entry = {"time": ts, "node_id": node_id, "level": level, "text": line}

        def _mut(run: dict) -> None:
            run.setdefault("logs", []).append(entry)
            run["logs"] = run["logs"][-400:]
            if node_id and node_id in run.get("node_states", {}):
                ns = run["node_states"][node_id]
                ns.setdefault("logs", []).append(f"[{ts}] {line}")
                ns["logs"] = ns["logs"][-120:]

        self._mutate_run(run_id, _mut)
        self._publish(run_id, {"type": "log", "run_id": run_id, **entry})

    def _set_node_state(
        self,
        run_id: str,
        node_id: str,
        *,
        status: str,
        output: dict | None = None,
        error: str = "",
        duration_sec: float | None = None,
    ) -> None:
        def _mut(run: dict) -> None:
            ns = run.setdefault("node_states", {}).setdefault(node_id, {"status": "idle", "logs": [], "output": None})
            ns["status"] = status
            ns["updated_at"] = _now_iso()
            if output is not None:
                ns["output"] = output
            if error or status in ("running", "success"):
                ns["error"] = error
            if duration_sec is not None:
                ns["duration_sec"] = round(duration_sec, 2)

        self._mutate_run(run_id, _mut)
        self._publish(
            run_id,
            {
                "type": "node_state",
                "run_id": run_id,
                "node_id": node_id,
                "status": status,
                "output": output,
                "error": error,
                "duration_sec": round(duration_sec, 2) if duration_sec is not None else None,
            },
        )

    @staticmethod
    def _topo_sort(nodes: list[dict], edges: list[dict]) -> list[str]:
        node_ids = [str(n["id"]) for n in nodes]
        id_set = set(node_ids)
        indeg: dict[str, int] = {nid: 0 for nid in node_ids}
        adj: dict[str, list[str]] = {nid: [] for nid in node_ids}
        for e in edges:
            src, dst = str(e.get("source") or ""), str(e.get("target") or "")
            if src in id_set and dst in id_set and src != dst:
                adj[src].append(dst)
                indeg[dst] += 1
        q = collections.deque(nid for nid in node_ids if indeg[nid] == 0)
        order: list[str] = []
        while q:
            cur = q.popleft()
            order.append(cur)
            for nxt in adj[cur]:
                indeg[nxt] -= 1
                if indeg[nxt] == 0:
                    q.append(nxt)
        if len(order) != len(node_ids):
            raise ValueError("工作流存在循环连线（Cycle），请断开环路后再执行。")
        return order

    @staticmethod
    def _ancestors_of(target_id: str, edges: list[dict]) -> set[str]:
        parents: dict[str, list[str]] = {}
        for e in edges:
            parents.setdefault(str(e.get("target") or ""), []).append(str(e.get("source") or ""))
        visited: set[str] = set()
        stack = [target_id]
        while stack:
            cur = stack.pop()
            for p in parents.get(cur, []):
                if p not in visited:
                    visited.add(p)
                    stack.append(p)
        return visited

    @staticmethod
    def _descendants_of(start_id: str, edges: list[dict]) -> set[str]:
        children: dict[str, list[str]] = {}
        for e in edges:
            children.setdefault(str(e.get("source") or ""), []).append(str(e.get("target") or ""))
        visited: set[str] = set()
        stack = [start_id]
        while stack:
            cur = stack.pop()
            for c in children.get(cur, []):
                if c not in visited:
                    visited.add(c)
                    stack.append(c)
        return visited

    def start_run(
        self,
        *,
        workflow_id: str,
        workflow_name: str,
        nodes: list[dict],
        edges: list[dict],
        target_node_id: str = "",
        from_node_id: str = "",
        base_run_id: str = "",
    ) -> dict:
        if not nodes:
            raise ValueError("画布中没有任何节点，请先从左侧节点库拖入或加载预设。")
        order = self._topo_sort(nodes, edges)
        node_map = {str(n["id"]): n for n in nodes}

        # 如果指定了 base_run_id，继承上游已完成节点的输出以支持单节点/断点续跑
        cached_outputs: dict[str, dict] = {}
        if base_run_id:
            prev = self.get_run(base_run_id)
            if prev:
                for nid, ns in (prev.get("node_states") or {}).items():
                    if ns.get("status") == "success" and isinstance(ns.get("output"), dict):
                        cached_outputs[nid] = ns["output"]

        if target_node_id:
            if target_node_id not in node_map:
                raise ValueError(f"目标节点不存在: {target_node_id}")
            anc = self._ancestors_of(target_node_id, edges)
            active_set = (anc - set(cached_outputs.keys())) | {target_node_id}
            exec_order = [nid for nid in order if nid in active_set]
            run_mode = f"single:{target_node_id}"
        elif from_node_id:
            if from_node_id not in node_map:
                raise ValueError(f"起始节点不存在: {from_node_id}")
            desc = self._descendants_of(from_node_id, edges) | {from_node_id}
            anc_needed = set()
            for nid in desc:
                anc_needed |= self._ancestors_of(nid, edges)
            missing_anc = anc_needed - desc - set(cached_outputs.keys())
            exec_order = [nid for nid in order if nid in (desc | missing_anc)]
            run_mode = f"from:{from_node_id}"
        else:
            exec_order = order
            cached_outputs = {}
            run_mode = "full"

        run_id = f"run_{uuid.uuid4().hex[:10]}"
        now = _now_iso()
        node_states: dict[str, dict] = {}
        for nid in order:
            if nid in cached_outputs and nid not in exec_order:
                node_states[nid] = {
                    "status": "success",
                    "cached": True,
                    "output": cached_outputs[nid],
                    "logs": ["[复用上次运行缓存输出]"],
                    "error": "",
                }
            elif nid in exec_order:
                node_states[nid] = {"status": "queued", "cached": False, "output": None, "logs": [], "error": ""}
            else:
                node_states[nid] = {"status": "skipped", "cached": False, "output": None, "logs": [], "error": ""}

        run_record = {
            "id": run_id,
            "workflow_id": workflow_id,
            "workflow_name": workflow_name or "自定义工作流",
            "mode": run_mode,
            "status": "running",
            "nodes": nodes,
            "edges": edges,
            "exec_order": exec_order,
            "node_states": node_states,
            "logs": [{"time": now, "node_id": "", "level": "info", "text": f"启动本地工作流执行（{len(exec_order)} 个待执行节点）..."}],
            "qa_report": None,
            "final_video": "",
            "final_video_url": "",
            "error": "",
            "created_at": now,
            "updated_at": now,
        }

        with self._lock:
            runs = self._load_runs()
            runs.insert(0, run_record)
            self._save_runs(runs)
            self._cancel_flags[run_id] = threading.Event()

        threading.Thread(
            target=self._execute_run_thread,
            args=(run_id, node_map, edges, exec_order, cached_outputs),
            daemon=True,
            name=f"wf-{run_id}",
        ).start()
        return run_record

    def _gather_inputs(self, node_id: str, edges: list[dict], outputs: dict[str, dict]) -> dict[str, dict]:
        """根据连线聚合上游节点输出，按 targetHandle / sourceHandle 命名归类。"""
        collected: dict[str, dict] = {}
        for e in edges:
            if str(e.get("target") or "") != node_id:
                continue
            src_id = str(e.get("source") or "")
            if src_id not in outputs:
                continue
            handle = str(e.get("targetHandle") or e.get("sourceHandle") or "default")
            collected[handle] = outputs[src_id]
        return collected

    def _check_cancelled(self, run_id: str) -> None:
        ev = self._cancel_flags.get(run_id)
        if ev and ev.is_set():
            raise WorkflowCancelledError("工作流已被用户取消")

    def _execute_run_thread(
        self,
        run_id: str,
        node_map: dict[str, dict],
        edges: list[dict],
        exec_order: list[str],
        cached_outputs: dict[str, dict],
    ) -> None:
        run_dir = self.runs_dir / run_id
        run_dir.mkdir(parents=True, exist_ok=True)
        outputs: dict[str, dict] = dict(cached_outputs)

        try:
            idx = 0
            retry_counts: dict[str, int] = {}
            prompt_overrides: dict[str, str] = {}

            while idx < len(exec_order):
                self._check_cancelled(run_id)
                nid = exec_order[idx]
                node = node_map[nid]
                ntype = str(node.get("type") or "")
                ndata = dict(node.get("data") or {})
                label = str(ndata.get("label") or ntype)
                inputs = self._gather_inputs(nid, edges, outputs)

                # 若 QA 自纠回退触发，给 muse_generate 注入修正后的提示词
                if ntype == "muse_generate" and nid in prompt_overrides:
                    ndata["_override_prompt"] = prompt_overrides[nid]

                self._set_node_state(run_id, nid, status="running")
                self._append_log(run_id, nid, f"开始执行节点【{label}】({ntype})")
                t0 = time.time()

                try:
                    out = self._run_single_node(
                        run_id=run_id,
                        run_dir=run_dir,
                        node_id=nid,
                        node_type=ntype,
                        data=ndata,
                        inputs=inputs,
                    )
                    outputs[nid] = out
                    self._set_node_state(run_id, nid, status="success", output=out, duration_sec=time.time() - t0)
                    self._append_log(run_id, nid, f"节点【{label}】执行完成 ({time.time() - t0:.1f}s)")

                    if ntype == "local_model_qa":
                        self._mutate_run(run_id, lambda r, o=out: r.__setitem__("qa_report", o))
                    elif ntype == "metadata_package":
                        def _set_final(r: dict, o=out) -> None:
                            r["final_video"] = o.get("final_video", "")
                            r["final_video_url"] = o.get("final_video_url", "")

                        self._mutate_run(run_id, _set_final)
                    idx += 1

                except _QAFailedRetryable as qa_fail:
                    # 自主自纠闭环：检查是否允许回退到上游 muse_generate 用修正提示词重生成
                    max_retries = max(0, min(2, int(ndata.get("auto_retry_on_fail") or 0)))
                    used = retry_counts.get(nid, 0)
                    upstream_muse_id = self._find_upstream_muse(nid, edges, node_map)
                    revised = str((qa_fail.qa_result or {}).get("revised_prompt") or "").strip()
                    can_retry = (
                        used < max_retries
                        and bool(upstream_muse_id)
                        and upstream_muse_id in exec_order
                        and bool(revised)
                        and not bool((node_map[upstream_muse_id].get("data") or {}).get("dry_run"))
                        and not bool((node_map[upstream_muse_id].get("data") or {}).get("reuse_existing_job_id"))
                    )
                    self._mutate_run(run_id, lambda r, o=qa_fail.output: r.__setitem__("qa_report", o))
                    if can_retry and upstream_muse_id:
                        retry_counts[nid] = used + 1
                        prompt_overrides[upstream_muse_id] = revised
                        self._set_node_state(
                            run_id,
                            nid,
                            status="retrying",
                            output=qa_fail.output,
                            error=f"第 {used + 1} 轮本地模型验收未通过，正按修正提示词自动回退重生成...",
                            duration_sec=time.time() - t0,
                        )
                        self._append_log(
                            run_id,
                            nid,
                            f"本地模型 QA 未通过，触发自动自纠第 {used + 1}/{max_retries} 轮：回退到【Muse 生成】并应用修正提示词。",
                            level="warn",
                        )
                        idx = exec_order.index(upstream_muse_id)
                        continue
                    self._set_node_state(
                        run_id,
                        nid,
                        status="failed",
                        output=qa_fail.output,
                        error=str(qa_fail),
                        duration_sec=time.time() - t0,
                    )
                    raise RuntimeError(str(qa_fail)) from qa_fail

            self._mutate_run(run_id, lambda r: r.update({"status": "completed", "error": ""}))
            self._append_log(run_id, "", "工作流全部执行完毕。", level="success")
            self._publish(run_id, {"type": "run_done", "run_id": run_id, "status": "completed"})

        except WorkflowCancelledError as exc:
            self._mutate_run(run_id, lambda r: r.update({"status": "cancelled", "error": str(exc)}))
            self._append_log(run_id, "", str(exc), level="warn")
            self._publish(run_id, {"type": "run_done", "run_id": run_id, "status": "cancelled", "error": str(exc)})
        except Exception as exc:  # noqa: BLE001
            err_text = str(exc)
            # 标记当前处于 running 的节点为 failed
            def _mark_failed(r: dict) -> None:
                r["status"] = "failed"
                r["error"] = err_text
                for ns in (r.get("node_states") or {}).values():
                    if ns.get("status") == "running":
                        ns["status"] = "failed"
                        ns["error"] = err_text

            self._mutate_run(run_id, _mark_failed)
            self._append_log(run_id, "", f"工作流执行中止：{err_text}", level="error")
            self._publish(run_id, {"type": "run_done", "run_id": run_id, "status": "failed", "error": err_text})
        finally:
            self._cancel_flags.pop(run_id, None)

    @staticmethod
    def _find_upstream_muse(qa_node_id: str, edges: list[dict], node_map: dict[str, dict]) -> str | None:
        for e in edges:
            if str(e.get("target") or "") == qa_node_id:
                src = str(e.get("source") or "")
                if (node_map.get(src) or {}).get("type") == "muse_generate":
                    return src
        return None

    def _run_single_node(
        self,
        *,
        run_id: str,
        run_dir: Path,
        node_id: str,
        node_type: str,
        data: dict,
        inputs: dict[str, dict],
    ) -> dict:
        if node_type == "viral_source":
            return self._exec_viral_source(run_id, node_id, data)
        if node_type == "muse_cloud_source":
            return self._exec_muse_cloud_source(run_id, run_dir, node_id, data)
        if node_type == "character_model":
            return self._exec_character_model(node_id, data)
        if node_type == "style_transform":
            return self._exec_style_transform(data)
        if node_type == "cli_prompt":
            return self._exec_cli_prompt(run_id, node_id, data, inputs, run_dir=run_dir)
        if node_type == "muse_generate":
            return self._exec_muse_generate(run_id, run_dir, node_id, data, inputs)
        if node_type == "local_model_qa":
            return self._exec_local_model_qa(run_id, run_dir, node_id, data, inputs)
        if node_type == "metadata_package":
            return self._exec_metadata_package(run_id, node_id, data, inputs)
        raise RuntimeError(f"未知节点类型: {node_type}")

    # ---------------- Node Implementations ----------------

    def _exec_viral_source(self, run_id: str, node_id: str, data: dict) -> dict:
        cand_id = str(data.get("candidate_id") or "").strip()
        douyin_url = str(data.get("douyin_url") or "").strip()
        fps = float(data.get("fps") or 2.0)

        st = self.load_state()
        cand = None
        if cand_id:
            cand = next((c for c in st.get("candidates", []) if c.get("id") == cand_id), None)
            if not cand:
                raise RuntimeError("指定参考视频已失效，请重新选择")
        elif douyin_url:
            cand = next((c for c in st.get("candidates", []) if c.get("url") == douyin_url
                         and c.get("status") == "ready" and Path(c.get("local_video") or "").is_file()), None)
        if not cand and douyin_url:
            self._append_log(run_id, node_id, f"正在调用视频插件解析并下载抖音无水印视频: {douyin_url}")
            if self.plugins:
                res = self.plugins.invoke("douyin_watermark_free", {"url": douyin_url, "out_dir": str(self.inputs_dir)})["result"]
            else:
                res = parse_and_download_douyin(douyin_url, self.inputs_dir)
            vid_path = Path(res["local_video"])
            sheet_path = self.inputs_dir / f"{vid_path.stem}_ref_sheet.jpg"
            if self.plugins and self.plugins.is_enabled("contact_sheet_extractor"):
                sheet_info = self.plugins.invoke(
                    "contact_sheet_extractor",
                    {"video_path": str(vid_path), "output_path": str(sheet_path), "fps": fps},
                )
            else:
                sheet_info = make_contact_sheet(vid_path, sheet_path, fps=fps)
            summary = sheet_info["summary"]
            register_asset(
                self.outputs_dir,
                vid_path,
                role="reference",
                source_ref=res["canonical_url"],
                notes=f"工作流解析 | 作者:{res['author']} | {res['desc'][:60]}",
            )
            with self.state_lock:
                state = self.load_state()
                cand = next((c for c in state["candidates"] if c.get("aweme_id") == res["aweme_id"]
                             and c.get("status") == "ready"), None)
                if not cand:
                    cand = {**res, "id": f"cand_{uuid.uuid4().hex[:10]}", "source": "workflow",
                            "url": douyin_url, "title": res["desc"] or res["canonical_url"],
                            "local_video": str(vid_path), "sheet_path": str(sheet_path),
                            "duration": summary["duration"] or res["duration"],
                            "resolution": summary["resolution"], "aspect_ratio": summary["aspect_ratio"],
                            "created_at": _now_iso(), "status": "ready", "selection": "pending", "error": ""}
                    state["candidates"].insert(0, cand)
                    self.save_state(state)

        if not cand or cand.get("status") != "ready" or not Path(cand.get("local_video") or "").is_file():
            raise RuntimeError("请先在『爆款视频源』节点选择一条已下载的爆款视频，或粘贴抖音链接。")

        vid_path = Path(cand["local_video"])
        sheet_path = Path(cand["sheet_path"]) if cand.get("sheet_path") else (self.inputs_dir / f"{vid_path.stem}_ref_sheet.jpg")
        if not sheet_path.exists():
            self._append_log(run_id, node_id, f"正在生成 {fps}fps 编舞参考拼图...")
            make_contact_sheet(vid_path, sheet_path, fps=fps)

        self._append_log(run_id, node_id, f"已载入爆款参考：{cand.get('title', vid_path.name)} ({cand.get('duration', 0)}s)")
        return {
            "candidate_id": cand["id"],
            "title": cand.get("title") or vid_path.name,
            "author": cand.get("author") or "",
            "video_path": str(vid_path),
            "video_url": self.path_to_web_url(str(vid_path)),
            "sheet_path": str(sheet_path),
            "sheet_url": self.path_to_web_url(str(sheet_path)),
            "duration": float(cand.get("duration") or 10),
            "aspect_ratio": cand.get("aspect_ratio") or "9:16",
            "resolution": cand.get("resolution") or "1080x1920",
        }

    def _exec_muse_cloud_source(self, run_id: str, run_dir: Path, node_id: str, data: dict) -> dict:
        existing_job_id = str(data.get("existing_job_id") or "").strip()
        if existing_job_id:
            st = self.load_state()
            job = next((j for j in st.get("jobs", []) if j.get("id") == existing_job_id), None)
            if not job or not job.get("raw_video") or not Path(job["raw_video"]).exists():
                raise RuntimeError(f"未找到历史任务 {existing_job_id} 的 raw_output.mp4")
            raw_p = Path(job["raw_video"])
            self._append_log(run_id, node_id, f"已载入历史任务成片: {existing_job_id} -> {raw_p.name}")
            return {
                "raw_video": str(raw_p),
                "raw_video_url": self.path_to_web_url(str(raw_p)),
                "ref_sheet": job.get("ref_sheet") or "",
                "prompt": job.get("prompt") or "",
                "title": job.get("candidate_title") or raw_p.name,
                "outfit_label": job.get("outfit_label") or "历史成片",
                "generation_mode": job.get("generation_mode") or "exact_replica",
                "source_job_id": existing_job_id,
            }

        cloud_name = str(data.get("cloud_name") or "").strip()
        folder = str(data.get("folder") or "workspace/imagine_media").strip()
        local_name = str(data.get("local_name") or "").strip()
        if not cloud_name and not local_name:
            # 自动回退检查是否有待验收的历史任务成片，给出明确提示
            raise RuntimeError("请在『Muse 云端/历史成品源』节点选择一条云端视频或历史待验收任务。")

        client = self.make_muse_client()
        resolved_local = local_name
        if not resolved_local:
            self._append_log(run_id, node_id, f"正在从 Muse 云端同步 {cloud_name} ({folder})...")
            sync_res = client.sync_cloud_video(cloud_name, folder=folder, timeout=180)
            resolved_local = str(sync_res.get("local_name") or "").strip()
            if not resolved_local:
                raise RuntimeError(f"云端同步未返回本地文件名: {sync_res}")

        raw_out = run_dir / f"{node_id}_{resolved_local}"
        qname = urllib.parse.quote(resolved_local, safe="")
        media_url = client.base_url.rstrip("/") + f"/v1/media/{qname}"
        size = client.download_url(media_url, raw_out)
        self._append_log(run_id, node_id, f"已拉取云端成片 {resolved_local} ({size} 字节)")
        return {
            "raw_video": str(raw_out),
            "raw_video_url": self.path_to_web_url(str(raw_out)),
            "ref_sheet": "",
            "prompt": str(data.get("prompt") or f"Muse 云端成品验收: {cloud_name}"),
            "title": cloud_name or resolved_local,
            "outfit_label": str(data.get("category") or "Muse 云端成品"),
            "generation_mode": "exact_replica",
        }

    @staticmethod
    def _pick_expression_tiles(
        tiles: list[dict],
        *,
        pick_mode: str = "auto",
        selected_ids: list[str] | None = None,
        max_refs: int = 2,
        expression_hint: str = "",
        exclude_path: str = "",
    ) -> list[dict]:
        """从已切格的单人表情细节图中精选 1~2 张作为 @Image2/@Image3，兼顾动态表情准确度与画面清晰度。"""
        max_n = max(0, min(2, int(max_refs or 2)))
        if max_n == 0 or not tiles:
            return []
        excl = str(Path(exclude_path).resolve()).lower() if exclude_path and Path(exclude_path).exists() else ""
        valid = []
        for t in tiles:
            tp = str(t.get("path") or "")
            if not tp or not Path(tp).exists():
                continue
            if excl and str(Path(tp).resolve()).lower() == excl:
                continue
            valid.append(t)
        if not valid:
            return []

        if pick_mode == "manual" and selected_ids:
            id_set = {str(x) for x in selected_ids}
            picked = [t for t in valid if str(t.get("id") or "") in id_set][:max_n]
            if picked:
                return picked

        hint = (expression_hint or "").lower()
        scored: list[tuple[int, int, dict]] = []
        for idx, t in enumerate(valid):
            score = 0
            lbl = str(t.get("label") or "").lower()
            tags = [str(x).lower() for x in (t.get("tags") or [])]
            if hint:
                if lbl and lbl in hint:
                    score += 5
                for tg in tags:
                    if tg and tg in hint:
                        score += 3
            # 若没有命中关键词，优先选「露齿甜笑」与「眨眼/温柔抿嘴笑」覆盖张嘴露齿与自然放松两个动态端点
            if score == 0:
                if any(k in lbl for k in ("露齿", "甜笑", "微笑")):
                    score = 2
                elif any(k in lbl for k in ("眨眼", "wink", "温柔", "咬唇")):
                    score = 1
            scored.append((score, -idx, t))
        scored.sort(key=lambda x: (x[0], x[1]), reverse=True)
        return [item[2] for item in scored[:max_n]]

    def _exec_character_model(self, node_id: str, data: dict) -> dict:
        char_list = self.list_characters()
        chars = {c["id"]: c for c in char_list}
        default_cid = char_list[0]["id"] if char_list else "default_base_face"
        cid = str(data.get("character_id") or default_cid).strip()
        char = chars.get(cid)
        if not char or not Path(char["path"]).is_file():
            raise RuntimeError(f"节点 {node_id} 找不到有效基础人模（{cid}）")
        identity_desc = str(data.get("identity_desc_override") or "").strip() or char.get("identity_desc", "")
        layout_type = str(data.get("layout_type") or char.get("layout_type") or "four_panel")
        all_tiles = [t for t in (char.get("expression_tiles") or []) if t.get("path") and Path(t["path"]).exists()]
        use_expr_pack = bool(data.get("use_expression_pack", True)) and bool(all_tiles)
        pick_mode = "manual" if str(data.get("expression_pick_mode") or "auto") == "manual" else "auto"
        selected_ids = [str(x) for x in (data.get("selected_tile_ids") or []) if str(x).strip()]
        max_refs = max(1, min(2, int(data.get("max_expression_refs") or 2)))
        natural_vivacity = bool(data.get("natural_vivacity", True))
        vivacity_level = str(data.get("vivacity_level") or "natural").strip().lower()
        if vivacity_level not in ("subtle", "natural", "lively"):
            vivacity_level = "natural"
        default_picked = (
            self._pick_expression_tiles(
                all_tiles,
                pick_mode=pick_mode,
                selected_ids=selected_ids,
                max_refs=max_refs,
                exclude_path=char["path"],
            )
            if use_expr_pack
            else []
        )
        expr_sheet = char.get("expression_sheet") or {}
        expr_sheet_path = str(expr_sheet.get("path") or "") if expr_sheet.get("path") and Path(expr_sheet["path"]).exists() else ""
        raw_body = char.get("body_ref_paths") if isinstance(char.get("body_ref_paths"), dict) else {}
        body_ref_paths = {str(k): str(v) for k, v in raw_body.items() if v and Path(str(v)).exists()}
        return {
            "character_id": char["id"],
            "character_name": char["name"],
            "character_path": char["path"],
            "preview_url": char.get("preview_url") or self.path_to_web_url(char["path"]),
            "layout_type": layout_type,
            "identity_desc": identity_desc,
            "body_ref_paths": body_ref_paths,
            "expression_tiles": all_tiles,
            "expression_sheet_path": expr_sheet_path,
            "use_expression_pack": use_expr_pack,
            "expression_pick_mode": pick_mode,
            "selected_tile_ids": selected_ids,
            "max_expression_refs": max_refs,
            "picked_expression_tiles": default_picked,
            "natural_vivacity": natural_vivacity,
            "vivacity_level": vivacity_level,
        }

    def _exec_style_transform(self, data: dict) -> dict:
        gen_mode = "similar_type" if str(data.get("generation_mode") or "") == "similar_type" else "exact_replica"
        face_only = bool(data.get("face_only", True)) if gen_mode != "similar_type" else False
        outfit = str(data.get("outfit") or "").strip()
        bg = str(data.get("background") or "").strip()
        makeup = str(data.get("makeup") or "").strip()
        if not face_only and (not outfit or not bg or not makeup):
            raise RuntimeError("自定义服化道模式下：服装、背景与光线、妆容微调三项均不能为空。")
        return {
            "generation_mode": gen_mode,
            "face_only": face_only,
            "outfit": "" if face_only else outfit,
            "outfit_label": "纯净换脸（保留原片服化道）" if face_only else str(data.get("outfit_label") or outfit[:36]),
            "background": "" if face_only else bg,
            "makeup": "" if face_only else makeup,
            "expression": "" if gen_mode != "similar_type" else str(data.get("expression") or "").strip(),
            "expression_label": "" if gen_mode != "similar_type" else str(data.get("expression_label") or "").strip(),
            "action": "" if gen_mode != "similar_type" else str(data.get("action") or "").strip(),
            "action_label": "" if gen_mode != "similar_type" else str(data.get("action_label") or "").strip(),
            "variant_index": int(data.get("variant_index") or 0),
            "choreography_note": str(data.get("choreography_note") or "").strip(),
            "costume_ref_path": "" if face_only else str(data.get("costume_ref_path") or "").strip(),
            "costume_ref_label": "" if face_only else str(data.get("costume_ref_label") or "").strip(),
            "pose_ref_path": "" if gen_mode != "similar_type" else str(data.get("pose_ref_path") or "").strip(),
            "pose_ref_label": "" if gen_mode != "similar_type" else str(data.get("pose_ref_label") or "").strip(),
            "motion_ids": [str(x).strip() for x in (data.get("motion_ids") or []) if str(x).strip()],
            "duration": max(3, min(30, int(data.get("duration") or 10))),
            "aspect_ratio": str(data.get("aspect_ratio") or "9:16"),
        }

    def _exec_cli_prompt(
        self,
        run_id: str,
        node_id: str,
        data: dict,
        inputs: dict[str, dict],
        run_dir: Path | None = None,
    ) -> dict:
        settings = self.load_settings()
        video_in = inputs.get("video") or {}
        face_in = inputs.get("face") or {}
        style_in = inputs.get("style") or {}

        if not face_in.get("character_path"):
            chars = self.list_characters()
            if not chars:
                raise RuntimeError("未连接基础人模节点，且本机无可用默认脸模。")
            face_in = chars[0]
            face_in["character_path"] = face_in["path"]

        gen_mode = str(style_in.get("generation_mode") or data.get("generation_mode") or "exact_replica")
        face_only = bool(style_in.get("face_only", True)) if gen_mode != "similar_type" else False
        duration = max(3, min(30, int(style_in.get("duration") or round(video_in.get("duration") or 10))))
        aspect_ratio = str(style_in.get("aspect_ratio") or video_in.get("aspect_ratio") or "9:16")
        outfit = str(style_in.get("outfit") or "").strip()
        bg = str(style_in.get("background") or "").strip()
        makeup = str(style_in.get("makeup") or "").strip()
        expression = str(style_in.get("expression") or "").strip()
        expression_label = str(style_in.get("expression_label") or "").strip()
        action = str(style_in.get("action") or "").strip()
        choreo_note = str(style_in.get("choreography_note") or "").strip()
        outfit_label = "纯净换脸（保留原片服化道）" if face_only else str(style_in.get("outfit_label") or outfit[:36] or "自定义穿搭")
        costume_ref_str = str(style_in.get("costume_ref_path") or "").strip()
        costume_ref_path = Path(costume_ref_str) if costume_ref_str and Path(costume_ref_str).exists() else None
        costume_ref_label = str(style_in.get("costume_ref_label") or "").strip()
        pose_ref_str = str(style_in.get("pose_ref_path") or "").strip()
        pose_ref_path = Path(pose_ref_str) if pose_ref_str and Path(pose_ref_str).exists() else None
        pose_ref_label = str(style_in.get("pose_ref_label") or "").strip()

        natural_vivacity = bool(face_in.get("natural_vivacity", True))
        vivacity_level = str(face_in.get("vivacity_level") or "natural")

        # 若配置了「表情动作库」有序胶囊或真人驱动视频，调用可插拔合成插件生成逐秒微表情表演时间轴
        motion_ids = [str(x).strip() for x in (style_in.get("motion_ids") or []) if str(x).strip()]
        motion_prompt_en = ""
        motion_timeline_zh = ""
        motion_tile_kws: list[str] = []
        motion_driver_video_path = ""
        motion_driver_sheet_path: Path | None = None
        motion_driver_label = ""
        if motion_ids and self.expression_motions:
            motion_items = self.expression_motions.get_items_by_ids(motion_ids)
            if motion_items:
                if self.plugins and self.plugins.is_enabled("expression_motion_synthesizer"):
                    syn = self.plugins.invoke(
                        "expression_motion_synthesizer",
                        {"items": motion_items, "duration": duration, "vivacity_level": vivacity_level},
                    )
                else:
                    syn = {}
                motion_prompt_en = str(syn.get("prompt_block_en") or "").strip()
                motion_timeline_zh = str(syn.get("timeline_zh") or "").strip()
                motion_tile_kws = [str(k) for k in (syn.get("recommended_tile_keywords") or []) if k]
                drv_v = str(syn.get("motion_driver_video_path") or "").strip()
                drv_s = str(syn.get("motion_driver_sheet_path") or "").strip()
                if drv_v and Path(drv_v).exists():
                    motion_driver_video_path = drv_v
                    motion_driver_label = str(syn.get("motion_driver_label") or "")
                if drv_s and Path(drv_s).exists():
                    motion_driver_sheet_path = Path(drv_s)
                self._append_log(
                    run_id,
                    node_id,
                    f"[表情动作合成] 已合成 {len(motion_items)} 段动态表情动作时间轴"
                    + (f"（含真人驱动视频：{motion_driver_label}）" if motion_driver_label else "（纯动力学去僵时间轴）"),
                )

        use_expr_pack = bool(face_in.get("use_expression_pack", False))
        max_expr_slots = 1 if costume_ref_path else int(face_in.get("max_expression_refs") or 2)
        picked_tiles = (
            self._pick_expression_tiles(
                face_in.get("expression_tiles") or [],
                pick_mode=str(face_in.get("expression_pick_mode") or "auto"),
                selected_ids=face_in.get("selected_tile_ids") or [],
                max_refs=max_expr_slots,
                expression_hint=f"{expression_label} {expression} {' '.join(motion_tile_kws)}",
                exclude_path=str(face_in.get("character_path") or ""),
            )
            if use_expr_pack
            else []
        )
        expr_ref_paths = [Path(t["path"]) for t in picked_tiles if t.get("path") and Path(t["path"]).exists()]
        expr_ref_labels = [str(t.get("label") or t.get("id") or "") for t in picked_tiles]
        expr_sheet_str = str(face_in.get("expression_sheet_path") or "").strip()
        expr_sheet_path = Path(expr_sheet_str) if expr_sheet_str and Path(expr_sheet_str).exists() else None
        costume_img_tag = f"@Image{2 + len(expr_ref_paths)}" if costume_ref_path else ""
        if picked_tiles or costume_ref_path or pose_ref_path:
            parts = []
            if picked_tiles:
                parts.append("表情细节: " + "、".join(f"@Image{i + 2}({t.get('label')})" for i, t in enumerate(picked_tiles)))
            if costume_ref_path:
                parts.append(f"图库服装参考: {costume_img_tag}({costume_ref_label or costume_ref_path.name})")
            if pose_ref_path:
                parts.append(f"图库姿势参考: {pose_ref_label or pose_ref_path.name}")
            self._append_log(run_id, node_id, "[多图视觉锚点] " + " | ".join(parts))

        engine = str(data.get("engine") or "cli").strip().lower()
        manual_prompt = str(data.get("manual_prompt") or "").strip()

        if gen_mode == "similar_type" and video_in.get("candidate_id") and engine not in ("manual", "rule_fallback"):
            if not self.prepare_remix:
                raise RuntimeError("未配置二创拆解服务")
            self._append_log(run_id, node_id, "正在核对分镜、运镜与造型参考")
            analysis, assets = self.prepare_remix(video_in["candidate_id"])
            self._check_cancelled(run_id)
            choreo_note += "\n" + remix_brief(analysis, assets, style_in.get("variant_index", 0))
        elif gen_mode == "similar_type" and video_in.get("candidate_id") and engine == "rule_fallback":
            cand = next((c for c in self.load_state()["candidates"] if c["id"] == video_in["candidate_id"]), {})
            if cand.get("breakdown"):
                choreo_note += "\n" + remix_brief(cand["breakdown"]["analysis"],
                    (cand.get("extracted_assets") or {}).get("items") or {}, style_in.get("variant_index", 0))

        frame0_image_path: Path | None = None
        frame0_prompt = ""
        frame0_framing_zh = ""
        frame0_anchors_zh = ""

        if engine == "manual" and manual_prompt:
            prompt_text = manual_prompt
            type_breakdown_zh = "使用手动编写的提示词"
            choreography_zh = choreo_note or "手动提示词模式"
            captions_detected = ""
            cli_meta = {"cli_kind": "manual"}
        elif engine == "rule_fallback":
            self._append_log(run_id, node_id, "使用离线七段式规则引擎组装提示词...")
            prompt_text = self.build_rule_prompt(
                character={
                    "identity_desc": face_in.get("identity_desc", ""),
                    "layout_type": face_in.get("layout_type", "four_panel"),
                },
                outfit_text=(
                    f"Use {costume_img_tag} ({costume_ref_label or outfit}) as a soft wardrobe aesthetic and styling reference (natural color harmony, wearable silhouette, organic fabric drape—NOT rigid 1:1 cloning); adapt naturally to @Image1's real human body and NEVER copy any mannequin, face, or backdrop."
                    if costume_img_tag
                    else (outfit or "Match a realistic everyday wearable outfit harmonious with the reference video.")
                ),
                background_text=bg or "Real-world everyday indoor/outdoor setting with natural window daylight and static lived-in background.",
                makeup_text=makeup or "Keep her exact facial bone structure and native hairstyle/bangs unchanged with clean daily makeup.",
                choreography_text="\n".join(
                    x
                    for x in (
                        f"Loose Pose & Human-Aesthetic Reference (inspiration only, NOT rigid 1:1 pose copying; keep natural human biomechanics and relaxed fluidity): {pose_ref_label}" if pose_ref_label and gen_mode == "similar_type" else "",
                        motion_prompt_en,
                        expression,
                        action,
                        choreo_note,
                    )
                    if x
                ),
                duration=duration,
                aspect_ratio=aspect_ratio,
                generation_mode=gen_mode,
                face_only=face_only,
                expression_ref_labels=expr_ref_labels,
                natural_vivacity=natural_vivacity,
                vivacity_level=vivacity_level,
            )
            type_breakdown_zh = "离线精简规则组装"
            choreography_zh = choreo_note or "稀疏自然节奏编排"
            captions_detected = ""
            cli_meta = {"cli_kind": "rule_fallback"}
        else:
            cli_provider = str(data.get("cli_provider") or "").strip()
            cli_bin = str(data.get("cli_bin") or "").strip() or (
                cli_provider if cli_provider in ("agy", "gemini", "claude", "codex") else settings["gemini_cli_bin"]
            )
            model = str(data.get("model") or "").strip() or settings["gemini_model"]
            custom_tpl = str(data.get("custom_args_template") or "")
            sys_prompt_tpl = str(data.get("system_prompt_template") or "").strip()
            ref_sheet = Path(video_in["sheet_path"]) if video_in.get("sheet_path") and Path(video_in["sheet_path"]).exists() else None

            # 全自动两段式第 0 帧实景定妆锚点：仅在 similar_type 且网关配置可用、非演练模式且未禁用 auto_frame0 时自动执行
            auto_frame0 = bool(data.get("auto_frame0", True))
            can_gen_frame0 = bool(
                gen_mode == "similar_type"
                and auto_frame0
                and not bool(data.get("dry_run"))
                and (bool(settings.get("muse2api_base_url")) or bool(data.get("force_frame0")))
            )
            if can_gen_frame0:
                work_f0_dir = run_dir if run_dir is not None else (self.runs_dir / run_id)
                work_f0_dir.mkdir(parents=True, exist_ok=True)
                body_refs = face_in.get("body_ref_paths") if isinstance(face_in.get("body_ref_paths"), dict) else {}
                body_ref_str = str(body_refs.get("full_body") or body_refs.get("half_body") or "").strip()
                body_ref_p = Path(body_ref_str) if body_ref_str and Path(body_ref_str).exists() else None
                scene_ref_p: Path | None = costume_ref_path
                if scene_ref_p is None and video_in.get("video_path") and Path(video_in["video_path"]).exists():
                    try:
                        cand_ref = work_f0_dir / f"{node_id}_scene_ref.jpg"
                        ref_dur = float(video_in.get("duration") or 5.0)
                        extract_reference_frame(Path(video_in["video_path"]), min(1.5, ref_dur * 0.25), cand_ref, duration=ref_dur)
                        if cand_ref.exists() and cand_ref.stat().st_size > 1000:
                            scene_ref_p = cand_ref
                    except Exception:  # noqa: BLE001
                        scene_ref_p = None
                try:
                    self._append_log(run_id, node_id, "[全自动第 0 帧] 正在基于人物画像与参考视频设计实景定妆照提示词...")
                    f0_design = design_frame0_prompt_with_gemini(
                        cli_bin=cli_bin,
                        model=model,
                        face_model_path=Path(face_in["character_path"]),
                        character_desc=face_in.get("identity_desc", ""),
                        ref_sheet_path=ref_sheet,
                        body_ref_path=body_ref_p,
                        scene_ref_path=scene_ref_p,
                        outfit_text=outfit,
                        background_text=bg,
                        makeup_text=makeup,
                        aspect_ratio=aspect_ratio,
                        extra_user_note=choreo_note,
                        cli_provider=cli_provider,
                        custom_args_template=custom_tpl,
                    )
                    frame0_prompt = f0_design["frame0_prompt_en"]
                    frame0_framing_zh = f0_design.get("framing_plan_zh") or ""
                    frame0_anchors_zh = f0_design.get("five_anchors_zh") or ""
                    self._append_log(
                        run_id,
                        node_id,
                        f"[全自动第 0 帧] 五锚点规划：{frame0_anchors_zh[:120] or '已对齐人模与原片'}，开始调用生图...",
                    )
                    f0_out = work_f0_dir / f"{node_id}_frame0.jpg"
                    client = self.make_muse_client()
                    client.generate_frame0_image(
                        face_path=Path(face_in["character_path"]),
                        body_ref_path=body_ref_p,
                        scene_ref_path=scene_ref_p,
                        prompt=frame0_prompt,
                        aspect_ratio=aspect_ratio,
                        output_path=f0_out,
                        log_fn=lambda msg: self._append_log(run_id, node_id, msg),
                    )
                    if f0_out.exists() and f0_out.stat().st_size > 1000:
                        frame0_image_path = f0_out
                        self._append_log(
                            run_id,
                            node_id,
                            f"[全自动第 0 帧就绪] 已生成实景定妆锚点图 -> {f0_out.name}，后续视频提示词与生成将严格以该图为第 0 帧。",
                        )
                except Exception as f0_exc:  # noqa: BLE001
                    self._append_log(
                        run_id,
                        node_id,
                        f"[第 0 帧定妆回退] 自动生图未完成（{str(f0_exc)[:140]}），已平滑回退至精简直出写词流程。",
                        level="warn",
                    )

            mode_zh = (
                "两段式第 0 帧锚点原创"
                if frame0_image_path
                else ("同类爆款二创（精简稀疏版）" if gen_mode == "similar_type" else "完整动作复刻")
            )
            self._append_log(
                run_id,
                node_id,
                f"调用本地 CLI ({cli_bin} / model={model or '默认'} / 模式={mode_zh} / {'使用画布自定义母版' if sys_prompt_tpl else '使用默认母版'}) 分析素材并生成精简提示词...",
            )
            stream_buf: list[str] = []

            def _on_evt(evt: dict) -> None:
                et = evt.get("type")
                if et == "init":
                    self._append_log(run_id, node_id, f"[CLI 会话就绪] model={evt.get('model')} | conv={str(evt.get('conversation_id') or '')[:12]}")
                elif et == "step":
                    st_type = evt.get("step_type") or ""
                    if st_type and st_type not in ("user_input", "system_message"):
                        self._append_log(run_id, node_id, f"[CLI 步骤 #{evt.get('step_index')}] {st_type} -> {evt.get('state')}")
                elif et == "delta":
                    stream_buf.append(str(evt.get("text") or ""))
                    joined = "".join(stream_buf)
                    if len(joined) >= 160 or "\n" in joined:
                        snippet = joined.replace("\n", " ").strip()[:180]
                        if snippet:
                            self._append_log(run_id, node_id, f"[CLI 输出] {snippet}")
                        stream_buf.clear()
                elif et == "result":
                    usage = evt.get("usage") or {}
                    self._append_log(
                        run_id,
                        node_id,
                        f"[CLI 完成] status={evt.get('status')} | 耗时={evt.get('duration_seconds')}s | tokens={usage.get('total_tokens', 0)}",
                    )

            gem = write_muse_prompt_with_gemini(
                cli_bin=cli_bin,
                model=model,
                ref_sheet_path=ref_sheet,
                face_model_path=Path(face_in["character_path"]),
                character_layout="single_portrait" if frame0_image_path else face_in.get("layout_type", "four_panel"),
                character_desc=face_in.get("identity_desc", ""),
                outfit_text=outfit or "Match a realistic everyday wearable outfit harmonious with the reference video.",
                background_text=bg or "Real-world everyday environment with natural lighting matching the reference video.",
                makeup_text=makeup or "Keep her exact facial bone structure and native hairstyle/bangs unchanged with clean daily makeup.",
                duration=duration,
                aspect_ratio=aspect_ratio,
                active_pitfalls=self.pitfalls.load().get("entries", []),
                extra_user_note=choreo_note,
                expression_text=expression,
                action_text=action,
                expression_ref_paths=expr_ref_paths[:1] if frame0_image_path else expr_ref_paths,
                expression_ref_labels=expr_ref_labels[:1] if frame0_image_path else expr_ref_labels,
                expression_sheet_path=expr_sheet_path,
                costume_ref_path=None if frame0_image_path else costume_ref_path,
                costume_ref_label="" if frame0_image_path else costume_ref_label,
                pose_ref_path=pose_ref_path,
                pose_ref_label=pose_ref_label,
                frame0_image_path=frame0_image_path,
                expression_motion_timeline=motion_prompt_en,
                motion_driver_sheet_path=motion_driver_sheet_path,
                motion_driver_label=motion_driver_label,
                natural_vivacity=natural_vivacity,
                vivacity_level=vivacity_level,
                face_only=face_only,
                generation_mode=gen_mode,
                system_prompt_template=sys_prompt_tpl,
                cli_provider=cli_provider,
                custom_args_template=custom_tpl,
                on_event=_on_evt,
            )
            prompt_text = gem["final_prompt"]
            type_breakdown_zh = gem.get("type_breakdown_zh") or ""
            choreography_zh = gem.get("choreography_zh") or ""
            captions_detected = gem.get("captions_detected") or ""
            cli_meta = gem.get("cli_meta") or {}

        if gen_mode == "similar_type" and engine != "manual":
            prompt_text += (
                "\n@Image1 is the sole identity and framing reference. Keep one person, stable facial geometry, "
                "native hairstyle/bangs, body proportions, limb lengths, hands and joint anatomy throughout. Preserve the "
                "exact visible wardrobe, lighting and static background with zero hallucinated items. Never end with a stiff goodbye wave."
            )
        enforce_preflight = bool(data.get("enforce_preflight", True))
        ok, preflight_log, violations = self.pitfalls.preflight(prompt_text, generation_mode=gen_mode)
        self._append_log(run_id, node_id, f"避坑预检结果: {'通过' if ok else '拦截 (' + str(len(violations)) + ' 项)'}")
        if enforce_preflight and not ok:
            raise RuntimeError(f"提示词未通过避坑预检：\n{preflight_log}")

        return {
            "prompt": prompt_text,
            "style_targets": {k: style_in[k] for k in ("outfit", "makeup", "expression", "action") if style_in.get(k)},
            "source_path": video_in.get("video_path") or "",
            "type_breakdown_zh": type_breakdown_zh,
            "choreography_zh": choreography_zh,
            "captions_detected": captions_detected,
            "preflight_ok": ok,
            "preflight_log": preflight_log,
            "violations": violations,
            "cli_meta": cli_meta,
            "generation_mode": gen_mode,
            "face_only": face_only,
            "duration": duration,
            "aspect_ratio": aspect_ratio,
            "outfit_label": outfit_label,
            "picked_expression_tiles": picked_tiles,
            "costume_ref_path": str(costume_ref_path) if costume_ref_path else "",
            "costume_ref_label": costume_ref_label,
            "pose_ref_path": str(pose_ref_path) if pose_ref_path else "",
            "pose_ref_label": pose_ref_label,
            "motion_ids": motion_ids,
            "motion_timeline_zh": motion_timeline_zh,
            "motion_driver_video_path": motion_driver_video_path,
            "motion_driver_label": motion_driver_label,
            "natural_vivacity": natural_vivacity,
            "vivacity_level": vivacity_level,
            "frame0_image": str(frame0_image_path) if frame0_image_path else "",
            "frame0_image_url": self.path_to_web_url(str(frame0_image_path)) if frame0_image_path else "",
            "frame0_prompt": frame0_prompt,
            "frame0_framing_zh": frame0_framing_zh,
            "frame0_anchors_zh": frame0_anchors_zh,
        }

    def _exec_muse_generate(self, run_id: str, run_dir: Path, node_id: str, data: dict, inputs: dict[str, dict]) -> dict:
        video_in = inputs.get("video") or {}
        face_in = inputs.get("face") or {}
        prompt_in = inputs.get("prompt") or {}

        gen_mode = str(data.get("generation_mode") or prompt_in.get("generation_mode") or "exact_replica")
        prompt_text = str(data.get("_override_prompt") or prompt_in.get("prompt") or "").strip()
        duration = max(
            3 if data.get("video_model") == OMNI else 4,
            min(30, int(data.get("duration") or prompt_in.get("duration") or round(video_in.get("duration") or 10))),
        )
        aspect_ratio = str(data.get("aspect_ratio") or prompt_in.get("aspect_ratio") or "9:16")

        reuse_job_id = str(data.get("reuse_existing_job_id") or "").strip()
        if reuse_job_id:
            st = self.load_state()
            job = next((j for j in st.get("jobs", []) if j.get("id") == reuse_job_id), None)
            if not job or not job.get("raw_video") or not Path(job["raw_video"]).exists():
                raise RuntimeError(f"复用历史成片失败：任务 {reuse_job_id} 缺少 raw_output.mp4")
            raw_p = Path(job["raw_video"])
            self._append_log(run_id, node_id, f"[零额度复用模式] 复用历史任务 {reuse_job_id} 的已生成视频 -> {raw_p.name}")
            return {
                "raw_video": str(raw_p),
                "raw_video_url": self.path_to_web_url(str(raw_p)),
                "task_id": job.get("muse_task_id") or f"reuse_{reuse_job_id}",
                "duration": job.get("duration") or duration,
                "aspect_ratio": job.get("aspect_ratio") or aspect_ratio,
                "generation_mode": job.get("generation_mode") or gen_mode,
                "prompt": prompt_text or job.get("prompt") or "",
                "ref_sheet": video_in.get("sheet_path") or job.get("ref_sheet") or "",
                "title": video_in.get("title") or job.get("candidate_title") or raw_p.name,
                "outfit_label": prompt_in.get("outfit_label") or job.get("outfit_label") or "复用成片",
                "reused": True,
            }

        if not prompt_text:
            raise RuntimeError("Muse 生成节点未收到上游提示词，请将『本地 CLI 写词与预检』连线到本节点的 prompt 端口。")
        if not face_in.get("character_path") or not Path(face_in["character_path"]).exists():
            raise RuntimeError("Muse 生成节点缺少有效基础人模，请连线『基础人模锁定』节点。")
        if gen_mode == "exact_replica" and (not video_in.get("video_path") or not Path(video_in["video_path"]).exists()):
            raise RuntimeError("完整动作复刻模式需要连线『爆款视频源』节点并提供已下载参考视频。")

        options = video_options(data, duration, aspect_ratio)
        is_flow = options["video_model"] == OMNI
        if bool(data.get("dry_run")):
            self._append_log(
                run_id,
                node_id,
                f"[Dry-Run 演练模式] 已校验模型={options['video_model']}、模式={gen_mode}、时长={duration}s、画幅={aspect_ratio}、提示词长度={len(prompt_text)} 字符（未消耗生成额度）",
            )
            return {
                **options,
                "dry_run": True,
                "raw_video": "",
                "raw_video_url": "",
                "task_id": "dry_run",
                "duration": duration,
                "aspect_ratio": aspect_ratio,
                "generation_mode": gen_mode,
                "prompt": prompt_text,
                "ref_sheet": video_in.get("sheet_path") or "",
                "title": video_in.get("title") or "Dry-Run 演练",
                "outfit_label": prompt_in.get("outfit_label") or "Dry-Run",
            }

        client = self.make_muse_client()
        raw_out = run_dir / f"{node_id}_raw_{int(time.time())}.mp4"
        motion_drv_str = str(prompt_in.get("motion_driver_video_path") or "").strip()
        motion_drv_path = Path(motion_drv_str) if motion_drv_str and Path(motion_drv_str).exists() else None
        if gen_mode != "similar_type" and video_in.get("video_path"):
            vid_arg = Path(video_in["video_path"])
        elif gen_mode == "similar_type" and motion_drv_path:
            vid_arg = motion_drv_path
            self._append_log(
                run_id,
                node_id,
                f"[表情动作驱动视频] 已将「{prompt_in.get('motion_driver_label') or motion_drv_path.name}」作为 @Video1 动力学驱动源传入 Muse（仅驱动微表情与头肩节奏）",
            )
        else:
            vid_arg = None
        poll_interval = max(4, min(30, int(data.get("poll_interval") or 8)))
        max_wait = max(120, min(1200, int(data.get("max_wait") or 700)))

        # 仅读取本机已有缓存快照（0ms，不发起网络请求也不抢占 muse2api 浏览器槽位）
        known_names: set[str] = set()
        try:
            cached_cloud = self.load_muse_media_cache() if (not is_flow and self.load_muse_media_cache) else None
            if isinstance(cached_cloud, dict):
                known_names = {str(m.get("name") or "") for m in (cached_cloud.get("media") or []) if m.get("name")}
        except Exception:  # noqa: BLE001
            pass

        def _log(msg: str) -> None:
            self._check_cancelled(run_id)
            self._append_log(run_id, node_id, msg)

        f0_str = str(prompt_in.get("frame0_image") or "").strip()
        f0_path = Path(f0_str) if f0_str and Path(f0_str).exists() and gen_mode == "similar_type" else None
        primary_image_path = f0_path or Path(face_in["character_path"])
        if f0_path:
            _log(f"[两段式第 0 帧锚点] 已将实景定妆照 {f0_path.name} 作为 @Image1 第 0 帧送入视频生成")

        picked_tiles = (
            prompt_in.get("picked_expression_tiles")
            or face_in.get("picked_expression_tiles")
            or []
        )
        max_extra = 1 if f0_path else 2
        extra_face_paths = [Path(t["path"]) for t in picked_tiles if t.get("path") and Path(t["path"]).exists()][:max_extra]
        cos_str = str(prompt_in.get("costume_ref_path") or "").strip()
        costume_ref_path = None if f0_path else (Path(cos_str) if cos_str and Path(cos_str).exists() else None)

        plugins = getattr(self, "plugins", None)

        def _video_opt(vp: Path, tmp_dir: Path) -> Path:
            if plugins:
                if not plugins.is_enabled("video_upload_optimizer"):
                    _log("[视频插件] 上传前压制插件已关闭，直接透传原视频文件")
                    return vp
                r = plugins.invoke("video_upload_optimizer", {"video_path": str(vp), "work_dir": str(tmp_dir)})
                return Path(r["output_path"])
            return vp

        task_id_holder = {"id": ""}

        def remember_task(tid: str) -> None:
            task_id_holder["id"] = tid
            self._set_node_state(run_id, node_id, status="running", output={**options, "task_id": tid})

        effective_prompt = prompt_text
        try:
            res = client.run_video_edit(
                **options,
                video_path=vid_arg,
                face_path=primary_image_path,
                extra_face_paths=extra_face_paths,
                costume_ref_path=costume_ref_path,
                prompt=effective_prompt,
                duration=duration,
                aspect_ratio=aspect_ratio,
                output_path=raw_out,
                log_fn=_log,
                generation_mode=gen_mode,
                video_optimizer_fn=_video_opt if plugins else None,
                on_task_created=remember_task,
                poll_interval=poll_interval,
                max_wait=max_wait,
            )
            task_id = res.get("task_id") or task_id_holder["id"]
        except Exception as exc:  # noqa: BLE001
            err_msg = str(exc)
            if is_flow and is_flow_policy_rejection(err_msg):
                _log(
                    "[Google Flow 安全自愈] 首次生成触发平台安全政策拦截，"
                    "正在自动执行强降敏提示词改写并在 Google Flow 重试 1 次..."
                )
                retry_prompt, retry_notes = sanitize_prompt_for_flow(prompt_text, strict=True)
                safe_tiles = [
                    t for t in picked_tiles
                    if not is_risky_expression_tile_label(str(t.get("label") or ""))
                ]
                retry_extras = [
                    Path(t["path"]) for t in safe_tiles
                    if t.get("path") and Path(t["path"]).exists()
                ][:2]
                if len(retry_extras) < len(extra_face_paths):
                    _log(
                        f"[Google Flow 安全自愈] 已跳过 {len(extra_face_paths) - len(retry_extras)} 张易触发误报的表情参考图"
                    )
                if retry_notes:
                    _log(f"[Google Flow 安全自愈] 强降敏调整项：{'、'.join(retry_notes)}")
                effective_prompt = retry_prompt
                try:
                    res = client.run_video_edit(
                        **options,
                        video_path=vid_arg,
                        face_path=primary_image_path,
                        extra_face_paths=retry_extras,
                        costume_ref_path=costume_ref_path,
                        prompt=effective_prompt,
                        duration=duration,
                        aspect_ratio=aspect_ratio,
                        output_path=raw_out,
                        log_fn=_log,
                        generation_mode=gen_mode,
                        video_optimizer_fn=_video_opt if plugins else None,
                        on_task_created=remember_task,
                        poll_interval=poll_interval,
                        max_wait=max_wait,
                        flow_strict_safety=True,
                    )
                    task_id = res.get("task_id") or task_id_holder["id"]
                    _log(f"[Google Flow 安全自愈成功] 强降敏重试已生成成片 -> {raw_out.name}")
                except Exception as retry_exc:  # noqa: BLE001
                    raise RuntimeError(
                        f"Google Flow 强降敏自动重试仍被安全政策拒绝：{retry_exc}（建议更换为更日常的服装/参考图后重试）"
                    ) from retry_exc
            elif not is_flow and bool(data.get("auto_cloud_recover", True)) and any(
                tok in err_msg.lower() for tok in ("超时", "timeout", "progress=40", "progress=25")
            ):
                _log("[L-002 自动自愈] 检测到轮询超时，正在核查 Muse 云端最新出片...")
                cloud = self.fetch_muse_media(refresh=True)
                media = cloud.get("media") or []
                newly = [m for m in media if m.get("name") and m["name"] not in known_names]
                chosen = newly[0] if newly else None
                if not chosen:
                    raise RuntimeError(f"Muse 生成超时且云端未检测到新成片：{err_msg}") from exc
                sync_res = client.sync_cloud_video(chosen["name"], folder=chosen.get("folder") or "workspace/imagine_media", timeout=180)
                local_name = str(sync_res.get("local_name") or "").strip()
                if not local_name:
                    raise RuntimeError(f"云端自愈同步未返回本地文件名: {sync_res}") from exc
                qname = urllib.parse.quote(local_name, safe="")
                client.download_url(client.base_url.rstrip("/") + f"/v1/media/{qname}", raw_out)
                _log(f"[自愈成功] 已从 Muse 云端取回成片 {chosen['name']} -> {raw_out.name}")
                task_id = task_id_holder["id"] or "cloud_recovered"
            else:
                raise

        return {
            **options,
            "raw_video": str(raw_out),
            "raw_video_url": self.path_to_web_url(str(raw_out)),
            "task_id": task_id,
            "duration": duration,
            "aspect_ratio": aspect_ratio,
            "generation_mode": gen_mode,
            "prompt": effective_prompt,
            "ref_sheet": video_in.get("sheet_path") or "",
            "frame0_image": str(f0_path) if f0_path else "",
            "frame0_image_url": self.path_to_web_url(str(f0_path)) if f0_path else "",
            "title": video_in.get("title") or raw_out.name,
            "outfit_label": prompt_in.get("outfit_label") or "Muse 成片",
        }

    def _exec_local_model_qa(self, run_id: str, run_dir: Path, node_id: str, data: dict, inputs: dict[str, dict]) -> dict:
        """强制本地模型逐帧视觉验收节点：严禁人工直接通过，必须 6 关全 PASS 才签发防伪验收凭证。"""
        settings = self.load_settings()
        raw_in = inputs.get("raw_video") or {}
        face_in = inputs.get("face") or {}
        video_in = inputs.get("video") or {}
        prompt_in = inputs.get("prompt") or {}

        if raw_in.get("dry_run"):
            raise RuntimeError("上游 Muse 节点处于 Dry-Run 演练模式未产生视频文件，本地模型 QA 无法验收。")

        raw_video_str = str(raw_in.get("raw_video") or "").strip()
        if not raw_video_str or not Path(raw_video_str).exists():
            raise RuntimeError("本地模型 QA 节点未收到有效待验收视频，请连线『Muse 生成』或『Muse 云端/历史成品源』。")

        raw_path = Path(raw_video_str)
        fps = float(data.get("fps") or 2.0)
        qa_sheet = run_dir / f"{node_id}_qa_sheet_{int(time.time())}.jpg"
        self._append_log(run_id, node_id, f"正在抽取 {fps}fps 逐帧验收拼图: {raw_path.name}")
        sheet_info = make_contact_sheet(raw_path, qa_sheet, fps=fps)

        if not face_in.get("character_path"):
            chars = self.list_characters()
            face_path = Path(chars[0]["path"]) if chars else (self.resources_dir / "default_face_model_opt.jpg")
            char_name = chars[0]["name"] if chars else "默认脸模"
        else:
            face_path = Path(face_in["character_path"])
            char_name = str(face_in.get("character_name") or "基础人模")

        ref_sheet_str = str(video_in.get("sheet_path") or raw_in.get("ref_sheet") or "").strip()
        ref_sheet = Path(ref_sheet_str) if ref_sheet_str and Path(ref_sheet_str).exists() else None
        prompt_used = str(raw_in.get("prompt") or prompt_in.get("prompt") or "")
        gen_mode = str(raw_in.get("generation_mode") or prompt_in.get("generation_mode") or "exact_replica")
        if gen_mode == "similar_type" and prompt_in.get("style_targets"):
            prompt_used += "\n核验以下造型及表演要求，参考项只核对风格与节奏：" + json.dumps(
                prompt_in["style_targets"], ensure_ascii=False)

        cli_provider = str(data.get("cli_provider") or "").strip()
        cli_bin = str(data.get("cli_bin") or "").strip() or (
            cli_provider if cli_provider in ("agy", "gemini", "claude", "codex") else settings["gemini_cli_bin"]
        )
        model = str(data.get("model") or "").strip() or settings["gemini_model"]
        custom_tpl = str(data.get("custom_args_template") or "")

        self._append_log(
            run_id,
            node_id,
            f"[强制本地模型验收] 调用本地 CLI ({cli_bin} / model={model or '默认'}) 逐帧审查 QA-1..QA-6（禁止人工绕过）...",
        )

        qa_buf: list[str] = []

        def _on_qa_evt(evt: dict) -> None:
            et = evt.get("type")
            if et == "init":
                self._append_log(run_id, node_id, f"[QA 会话就绪] model={evt.get('model')} | conv={str(evt.get('conversation_id') or '')[:12]}")
            elif et == "step":
                st_type = evt.get("step_type") or ""
                if st_type and st_type not in ("user_input", "system_message"):
                    self._append_log(run_id, node_id, f"[QA 步骤 #{evt.get('step_index')}] {st_type} -> {evt.get('state')}")
            elif et == "delta":
                qa_buf.append(str(evt.get("text") or ""))
                joined = "".join(qa_buf)
                if len(joined) >= 160 or "\n" in joined:
                    snippet = joined.replace("\n", " ").strip()[:180]
                    if snippet:
                        self._append_log(run_id, node_id, f"[QA 审查] {snippet}")
                    qa_buf.clear()
            elif et == "result":
                usage = evt.get("usage") or {}
                self._append_log(
                    run_id,
                    node_id,
                    f"[QA 完成] status={evt.get('status')} | 耗时={evt.get('duration_seconds')}s | tokens={usage.get('total_tokens', 0)}",
                )

        qa_picked_tiles = (
            prompt_in.get("picked_expression_tiles")
            or face_in.get("picked_expression_tiles")
            or []
        )
        qa_expr_paths = [Path(t["path"]) for t in qa_picked_tiles if t.get("path") and Path(t["path"]).exists()][:2]
        qa_expr_sheet_str = str(face_in.get("expression_sheet_path") or "").strip()
        qa_expr_sheet = Path(qa_expr_sheet_str) if qa_expr_sheet_str and Path(qa_expr_sheet_str).exists() else None
        qa_vivacity = bool(face_in.get("natural_vivacity", True))
        qa_face_only = bool(prompt_in.get("face_only", False))

        if self.plugins:
            qa_res = self.plugins.invoke(
                "local_model_qa_gate",
                {
                    "cli_bin": cli_bin,
                    "model": model,
                    "ref_sheet_path": str(ref_sheet) if ref_sheet else "",
                    "qa_sheet_path": str(qa_sheet),
                    "face_model_path": str(face_path),
                    "current_prompt": prompt_used,
                    "generation_mode": gen_mode,
                    "expression_ref_paths": [str(p) for p in qa_expr_paths],
                    "expression_sheet_path": str(qa_expr_sheet) if qa_expr_sheet else "",
                    "natural_vivacity": qa_vivacity,
                    "face_only": qa_face_only,
                    "raw_video_path": str(raw_path),
                    "cli_provider": cli_provider,
                    "custom_args_template": custom_tpl,
                    "on_event": _on_qa_evt,
                },
            )["qa"]
        else:
            qa_res = review_video_with_gemini(
                cli_bin=cli_bin,
                model=model,
                ref_sheet_path=ref_sheet,
                qa_sheet_path=qa_sheet,
                face_model_path=face_path,
                current_prompt=prompt_used,
                generation_mode=gen_mode,
                expression_ref_paths=qa_expr_paths,
                expression_sheet_path=qa_expr_sheet,
                natural_vivacity=qa_vivacity,
                face_only=qa_face_only,
                raw_video_path=raw_path,
                cli_provider=cli_provider,
                custom_args_template=custom_tpl,
                on_event=_on_qa_evt,
            )

        if gen_mode == "similar_type" and qa_res.get("passed"):
            history = [r["qa_report"].get("raw_video") for r in self.list_runs()
                       if r.get("id") != run_id and (r.get("qa_report") or {}).get("passed")]
            history.extend(a.get("path") for a in load_asset_index(self.outputs_dir)["assets"]
                           if a.get("role") == "output")
            comparison = check_similarity(raw_path, video_in.get("video_path") or prompt_in.get("source_path") or "", history)
            qa_res["similarity"] = comparison
            self._append_log(run_id, node_id, f"查重对比 {comparison['checked']} 条，跳过 {comparison['skipped']} 条，最多相近 {comparison['matched']} 帧")
            if comparison["duplicate"]:
                reason = f"与{comparison['source']} {comparison['filename']} 高度相似（{comparison['matched']} 帧）"
                qa_res.update(passed=False, all_gates_passed=False, failed_gates=["QA-4"],
                              summary_zh=reason, symptom=reason, revised_prompt="",
                              fix="重新设计开头、场景与动作节奏")
                qa_res.setdefault("scores", {})["QA-4"] = "FAIL - " + reason
                qa_res.setdefault("gate_details", {})["QA-4"] = {"passed": False, "raw": "FAIL - " + reason}
                qa_res.setdefault("verification", {})["verified_by_local_model"] = False

        out = {
            "passed": bool(qa_res.get("passed")),
            "qa": qa_res,
            "verification": qa_res.get("verification") or {},
            "raw_video": str(raw_path),
            "raw_video_url": self.path_to_web_url(str(raw_path)),
            "qa_sheet": str(qa_sheet),
            "qa_sheet_url": self.path_to_web_url(str(qa_sheet)),
            "ref_sheet": str(ref_sheet) if ref_sheet else "",
            "ref_sheet_url": self.path_to_web_url(str(ref_sheet)) if ref_sheet else "",
            "summary": sheet_info.get("summary") or {},
            "title": raw_in.get("title") or raw_path.name,
            "outfit_label": raw_in.get("outfit_label") or "Muse 成片",
            "character_name": char_name,
        }

        if not out["passed"]:
            pitfall_entry = None
            if bool(data.get("record_pitfall_on_fail", True)):
                symptom = str(qa_res.get("symptom") or qa_res.get("summary_zh") or "本地模型逐帧验收未通过").strip()[:200]
                fix = str(qa_res.get("fix") or "按本地模型修正提示词重跑").strip()[:200]
                pitfall_entry = self.pitfalls.record(
                    category=str(qa_res.get("defect_category") or "qa_artifact"),
                    symptom=symptom,
                    root_cause=str(qa_res.get("summary_zh") or "本地模型 QA 检出瑕疵")[:240],
                    fix_applied=fix,
                    prevention_rule=fix,
                )
                out["pitfall"] = pitfall_entry
                self._append_log(run_id, node_id, f"[避坑沉淀] 已自动记录缺陷 {pitfall_entry['id']}: {symptom}", level="warn")
            failed_str = ", ".join(qa_res.get("failed_gates") or []) or "未通过"
            raise _QAFailedRetryable(
                f"本地模型强制验收未通过（失败项: {failed_str}），已拦截进入封装入库：{qa_res.get('summary_zh') or ''}",
                qa_result=qa_res,
                output=out,
            )

        self._append_log(
            run_id,
            node_id,
            f"[本地模型验收通过] QA-1..QA-6 全部 PASS | 模型={out['verification'].get('model') or model} | 已签发防伪验收凭证",
            level="success",
        )
        return out

    def _exec_metadata_package(self, run_id: str, node_id: str, data: dict, inputs: dict[str, dict]) -> dict:
        """iPhone 18 Pro 无损封装入库节点：强制校验本地模型 QA 防伪凭证，禁止人工绕过。"""
        qa_in = inputs.get("qa_report") or {}
        ver = qa_in.get("verification") if isinstance(qa_in.get("verification"), dict) else {}
        qa_obj = qa_in.get("qa") if isinstance(qa_in.get("qa"), dict) else {}

        if not (qa_in.get("passed") is True and ver.get("verified_by_local_model") is True and qa_obj.get("all_gates_passed") is True):
            raise RuntimeError(
                "安全策略拦截：『iPhone 18 Pro 封装入库』节点必须直连已通过本地模型 6 关验收的『本地模型强制验收 QA』节点，严禁跳过模型验收或人工放行！"
            )

        raw_path = Path(str(qa_in.get("raw_video") or ""))
        qa_sheet_path = Path(str(qa_in.get("qa_sheet") or ""))
        if not raw_path.exists() or not qa_sheet_path.exists():
            raise RuntimeError("待封装成片或验收拼图文件不存在。")

        # 校验文件 SHA-256 指纹与本地模型验收时完全一致，防止中途掉包
        if ver.get("raw_video_sha256") and compute_file_sha256(raw_path) != ver["raw_video_sha256"]:
            raise RuntimeError("安全策略拦截：待封装视频指纹与本地模型验收记录不一致！")
        if ver.get("qa_sheet_sha256") and compute_file_sha256(qa_sheet_path) != ver["qa_sheet_sha256"]:
            raise RuntimeError("安全策略拦截：验收拼图指纹与本地模型验收记录不一致！")

        ios_version = str(data.get("ios_version") or "iOS 20.2").strip()
        aperture = str(data.get("aperture") or "f/1.78").strip()
        shutter = str(data.get("shutter") or "1/60 s").strip()
        iso = int(data.get("iso") or 125)
        focal_length = str(data.get("focal_length") or "6.765 mm").strip()
        focal_35mm = str(data.get("focal_35mm") or "24 mm").strip()
        exposure_bias = str(data.get("exposure_bias") or "0.0 EV").strip()
        white_balance = str(data.get("white_balance") or "Auto").strip()
        prefix = re.sub(r"[^a-zA-Z0-9_-]+", "_", str(data.get("output_prefix") or "replica"))[:32] or "replica"

        ts_tag = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
        use_iphone_plugin = (not self.plugins) or self.plugins.is_enabled("iphone_metadata_packager")
        if use_iphone_plugin:
            final_out = self.outputs_dir / f"{prefix}_{ts_tag}_iphone18pro.mp4"
            self._append_log(
                run_id,
                node_id,
                f"正在调用封装插件写入 iPhone 18 Pro 元数据 ({ios_version} / {aperture} / {shutter} / ISO {iso})...",
            )
            if self.plugins:
                tags = self.plugins.invoke(
                    "iphone_metadata_packager",
                    {
                        "in_path": str(raw_path),
                        "out_path": str(final_out),
                        "ios_version": ios_version,
                        "aperture": aperture,
                        "shutter": shutter,
                        "iso": iso,
                        "focal_length": focal_length,
                        "focal_35mm": focal_35mm,
                        "exposure_bias": exposure_bias,
                        "white_balance": white_balance,
                    },
                )["tags"]
            else:
                tags = inject_iphone18pro_metadata(
                    raw_path,
                    final_out,
                    ios_version=ios_version,
                    aperture=aperture,
                    shutter=shutter,
                    iso=iso,
                    focal_length=focal_length,
                    focal_35mm=focal_35mm,
                    exposure_bias=exposure_bias,
                    white_balance=white_balance,
                )
        else:
            final_out = self.outputs_dir / f"{prefix}_{ts_tag}_clean.mp4"
            self.outputs_dir.mkdir(parents=True, exist_ok=True)
            final_out.write_bytes(raw_path.read_bytes())
            tags = {"mode": "clean_passthrough", "note": "iPhone 元数据封装插件已关闭，保留原始无损成片"}
            self._append_log(run_id, node_id, "[视频插件] iPhone 元数据封装插件已关闭，直接无损归档纯净成片")

        # 最后一步：调用可插拔 C2PA 清除插件，无损清除 JUMBF / UUID / XMP / AIGC 元数据及 SEI 溯源包并执行 0 残留验证
        want_strip_c2pa = bool(data.get("strip_c2pa", True))
        use_c2pa_plugin = want_strip_c2pa and ((not self.plugins) or self.plugins.is_enabled("c2pa_metadata_stripper"))
        c2pa_report: dict | None = None
        if use_c2pa_plugin:
            self._append_log(run_id, node_id, "[最后一步 · 清除 C2PA] 正在无损清除 MP4 中 C2PA/JUMBF/XMP/SEI 溯源凭证...")
            if self.plugins:
                c2pa_report = self.plugins.invoke(
                    "c2pa_metadata_stripper",
                    {
                        "in_path": str(final_out),
                        "out_path": str(final_out),
                        "preserve_clean_apple_tags": use_iphone_plugin,
                    },
                )
            else:
                c2pa_report = strip_c2pa_from_mp4(
                    final_out,
                    final_out,
                    preserve_clean_apple_tags=use_iphone_plugin,
                )
            self._append_log(run_id, node_id, f"[C2PA 清除完成] {c2pa_report.get('summary_zh', '0 残留验证通过')}", level="success")
        else:
            self._append_log(run_id, node_id, "[提示] C2PA 清除步骤已关闭，跳过清除", level="warn")

        qa_model = ver.get("model") or "local-cli"
        c2pa_note = " | C2PA已清除(0残留)" if (c2pa_report and (c2pa_report.get("after") or {}).get("clean")) else ""
        rec = register_asset(
            self.outputs_dir,
            final_out,
            role="output",
            outfit=str(qa_in.get("outfit_label") or "Muse 成品"),
            source_ref=str(qa_in.get("title") or ""),
            notes=f"人模:{qa_in.get('character_name', '-')} | 本地模型({qa_model}) QA 6/6 PASS 自动封装{c2pa_note}",
        )
        final_url = self.path_to_web_url(str(final_out))
        self._append_log(run_id, node_id, f"已入库成品 {rec['id']}: {final_out.name}", level="success")
        return {
            "asset": rec,
            "tags": tags,
            "c2pa_report": c2pa_report,
            "final_video": str(final_out),
            "final_video_url": final_url,
            "qa_verification": ver,
        }


class _QAFailedRetryable(RuntimeError):
    def __init__(self, message: str, *, qa_result: dict, output: dict) -> None:
        super().__init__(message)
        self.qa_result = qa_result
        self.output = output
