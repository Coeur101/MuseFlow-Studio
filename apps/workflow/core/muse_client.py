# -*- coding: utf-8 -*-
"""完全解耦的远程/本地 muse2api 客户端（可跨电脑连接局域网或公网 muse2api 服务）。"""

from __future__ import annotations

import base64
import ipaddress
import json
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Callable

from .flow_safety import sanitize_prompt_for_flow
from .video_ops import optimize_video_for_upload


def _is_direct_local_host(url: str) -> bool:
    """环回地址与局域网私网 IP 自动绕过系统代理直连，公网域名走默认网络。"""
    host = (urllib.parse.urlparse(url).hostname or "").lower()
    if host in ("localhost", "127.0.0.1", "::1"):
        return True
    try:
        ip = ipaddress.ip_address(host)
        return ip.is_private or ip.is_loopback
    except ValueError:
        return False


def _normalize_url(base_url: str, path: str) -> str:
    url = base_url.rstrip("/") + path
    if "://localhost" in url:
        url = url.replace("://localhost", "://127.0.0.1", 1)
    return url


def _opener_for(url: str) -> urllib.request.OpenerDirector:
    if _is_direct_local_host(url):
        return urllib.request.build_opener(urllib.request.ProxyHandler({}))
    return urllib.request.build_opener()


def _to_data_url(path: Path, mime: str) -> str:
    return f"data:{mime};base64,{base64.b64encode(path.read_bytes()).decode('ascii')}"


def _image_to_data_url(path: Path) -> str:
    with path.open("rb") as src:
        signature = src.read(12)
    mime = "image/png" if signature.startswith(b"\x89PNG") else "image/webp" if signature[8:] == b"WEBP" else "image/jpeg"
    return _to_data_url(path, mime)


OMNI = "gemini-omni-1.2-flash"
MUSE = "muse-video-2.0"


def video_options(data, duration, ratio):
    model = str(data.get("video_model") or MUSE)
    resolution = str(data.get("video_resolution") or "720p")
    if model not in (MUSE, OMNI):
        raise ValueError("未识别的视频模型")
    if model == OMNI:
        if not 3 <= duration <= 15 or ratio not in ("9:16", "16:9") or resolution not in ("720p", "360p"):
            raise ValueError("Flow 需要 3–15 秒、横屏或竖屏，分辨率 360p 或 720p。超过 10 秒需要订阅。")
    return {"video_model": model, "video_resolution": resolution}


class Muse2APIClient:
    """对接独立部署的 muse2api（支持局域网、公网或本机地址）。"""

    def __init__(self, base_url: str, api_key: str) -> None:
        self.base_url = (base_url or "").strip().rstrip("/")
        self.api_key = (api_key or "").strip()

    def _require_cfg(self) -> None:
        if not self.base_url:
            raise RuntimeError("请先配置 muse2api 服务地址（如 http://192.168.x.x:18610）")
        if not self.api_key:
            raise RuntimeError("请先配置 muse2api API Key")

    def request_json(self, path: str, method: str = "GET", payload: dict | None = None, timeout: int = 120) -> dict:
        self._require_cfg()
        url = _normalize_url(self.base_url, path)
        headers = {"Authorization": f"Bearer {self.api_key}"}
        data = None
        if payload is not None:
            headers["Content-Type"] = "application/json"
            data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        req = urllib.request.Request(url, data=data, headers=headers, method=method)
        try:
            with _opener_for(url).open(req, timeout=timeout) as resp:
                return json.loads(resp.read().decode("utf-8", errors="replace"))
        except urllib.error.HTTPError as exc:
            body = exc.read().decode("utf-8", errors="replace")
            raise RuntimeError(f"muse2api HTTP {exc.code}: {body[:400]}") from exc

    def check_status(self) -> dict:
        st = self.request_json("/admin/status", timeout=15)
        acc = self.request_json("/admin/accounts", timeout=15)
        return {"ok": True, "status": st, "accounts": acc.get("accounts", []), "stats": acc.get("stats", {})}

    def chat_completion(self, prompt: str, model: str = "muse-spark", timeout: int = 180) -> str:
        resp = self.request_json(
            "/v1/chat/completions",
            method="POST",
            payload={"model": model, "messages": [{"role": "user", "content": prompt}], "stream": False},
            timeout=timeout,
        )
        choices = resp.get("choices") or []
        return str((choices[0].get("message") or {}).get("content") or "") if choices else ""

    def list_media(self) -> dict:
        return self.request_json("/admin/media", timeout=20)

    def list_tasks(self, limit: int = 120) -> dict:
        return self.request_json(f"/admin/tasks?limit={limit}", timeout=20)

    def list_cloud_videos(self, refresh: bool = False, timeout: int = 180) -> dict:
        """列出 Muse 云端 workspace/imagine_media 下所有 Muse 生成的复刻视频（按分类归组，不含用户上传原片）。"""
        qs = "?refresh=1" if refresh else ""
        return self.request_json(f"/v1/muse/cloud/videos{qs}", timeout=timeout)

    def sync_cloud_video(self, name: str, folder: str = "workspace/imagine_media", timeout: int = 180) -> dict:
        """通知 muse2api 把指定云端 Muse 生成视频下载缓存到本地媒体库。"""
        return self.request_json(
            "/v1/muse/cloud/videos/sync",
            method="POST",
            payload={"name": name, "folder": folder},
            timeout=timeout,
        )

    def list_cloud_docs(self, refresh: bool = False, timeout: int = 180) -> dict:
        """列出 Muse 云端系统文件中的 Markdown (.md) 爆款与业务文档。"""
        qs = "?refresh=1" if refresh else ""
        return self.request_json(f"/v1/muse/cloud/docs{qs}", timeout=timeout)

    def read_cloud_doc(self, name: str, folder: str = "", timeout: int = 120) -> dict:
        """直接读取 Muse 云端指定 .md 文档的完整原文。"""
        return self.request_json(
            "/v1/muse/cloud/docs/read",
            method="POST",
            payload={"name": name, "folder": folder},
            timeout=timeout,
        )

    def open_media_stream(self, path: str, range_header: str | None = None, timeout: int = 60):
        """代理打开远程/本地 muse2api 的 /v1/media/... 流（支持 Range 拖动与鉴权）。"""
        self._require_cfg()
        url = _normalize_url(self.base_url, path)
        headers = {"Authorization": f"Bearer {self.api_key}"}
        if range_header:
            headers["Range"] = range_header
        req = urllib.request.Request(url, headers=headers, method="GET")
        return _opener_for(url).open(req, timeout=timeout)

    def download_url(self, url: str, out_path: Path, timeout: int = 240) -> int:
        self._require_cfg()
        norm = url.replace("://localhost", "://127.0.0.1", 1) if "://localhost" in url else url
        req = urllib.request.Request(norm, headers={"Authorization": f"Bearer {self.api_key}"})
        with _opener_for(norm).open(req, timeout=timeout) as resp:
            blob = resp.read()
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_bytes(blob)
        return len(blob)

    def get_video_task(self, task_id: str, timeout: int = 30) -> dict:
        """查询单个 muse2api 视频生成任务状态。"""
        return self.request_json(f"/v1/videos/{urllib.parse.quote(task_id, safe='')}", timeout=timeout)

    def download_video_content(self, task_id: str, output_path: Path, timeout: int = 240) -> int:
        """直接下载已完成的 muse2api 视频任务成品。"""
        content_url = _normalize_url(self.base_url, f"/v1/videos/{urllib.parse.quote(task_id, safe='')}/content")
        return self.download_url(content_url, output_path, timeout=timeout)

    def poll_video_task(
        self,
        *,
        task_id: str,
        output_path: Path,
        log_fn: Callable[[str], None],
        poll_interval: int = 8,
        max_wait: int = 700,
    ) -> dict:
        """轮询已受理的 muse2api 视频任务直至完成并下载成片。"""
        start_ts = time.time()
        last_line = ""
        while True:
            st = self.get_video_task(task_id, timeout=60)
            status = str(st.get("status", "")).lower()
            progress = st.get("progress")
            stage = str(st.get("stage") or "")
            elapsed = int(time.time() - start_ts)
            line = f"[轮询 {elapsed}s] status={status}, progress={progress} {stage}"
            if line != last_line or elapsed % 30 < poll_interval:
                log_fn(line)
                last_line = line

            if status in ("succeeded", "completed"):
                size = self.download_video_content(task_id, output_path)
                log_fn(f"[下载完成] {output_path.name} ({size} 字节)")
                return {"task_id": task_id, "output_path": str(output_path), "bytes": size}

            if status in ("failed", "error", "cancelled", "canceled"):
                err = st.get("error") or st.get("last_error") or "未知错误"
                if st.get("provider") != "flow" and ("超时" in err or "timeout" in err.lower()):
                    log_fn("[提示] muse2api 轮询超时，将自动尝试从 Muse 云端检索并取回已生成的最新成片...")
                raise RuntimeError(f"muse2api 任务失败 (progress={progress}): {err}")

            if elapsed >= max_wait:
                raise RuntimeError(f"轮询超过 {max_wait} 秒仍未完成 (progress={progress})，请按任务 ID 核查，勿重复提交。")
            time.sleep(poll_interval)

    def generate_frame0_image(
        self,
        *,
        face_path: Path,
        prompt: str,
        output_path: Path,
        body_ref_path: Path | None = None,
        scene_ref_path: Path | None = None,
        aspect_ratio: str = "9:16",
        log_fn: Callable[[str], None] | None = None,
        poll_interval: int = 5,
        max_wait: int = 240,
    ) -> dict:
        """调用本地 muse2api `/v1/images/edits` 自动生成第 0 帧实景定妆锚点图（人物+匹配穿搭+匹配场景一图锁死）。"""
        from PIL import Image

        self._require_cfg()
        emit = log_fn or (lambda _msg: None)
        ordered_refs: list[Path] = [face_path]
        seen = {str(face_path.resolve()).lower()}
        for cand in (body_ref_path, scene_ref_path):
            if cand and cand.exists():
                key = str(cand.resolve()).lower()
                if key not in seen:
                    ordered_refs.append(cand)
                    seen.add(key)
        images_payload = [_image_to_data_url(p) for p in ordered_refs[:3]]
        emit(
            f"[第 0 帧定妆] 正在调用 {self.base_url}/v1/images/edits 合成实景定妆锚点图"
            f"（参考图 {len(images_payload)} 张，画幅 {aspect_ratio}）..."
        )
        payload = {
            "model": "muse-image",
            "prompt": prompt,
            "images": images_payload,
            "aspect_ratio": aspect_ratio,
            "response_format": "url",
            "async": True,
            "timeout": max(60, min(300, int(max_wait))),
        }
        resp = self.request_json("/v1/images/edits", method="POST", payload=payload, timeout=120)
        task_id = str(resp.get("task_id") or resp.get("id") or "").strip()
        img_url = ""
        b64_data = ""
        if task_id and str(resp.get("status") or "").lower() in ("queued", "processing", "running"):
            emit(f"[第 0 帧定妆] 生图任务已受理 task_id={task_id}，等待出图...")
            start_ts = time.time()
            while True:
                st = self.request_json(f"/v1/images/tasks/{urllib.parse.quote(task_id, safe='')}", timeout=45)
                status = str(st.get("status") or "").lower()
                elapsed = int(time.time() - start_ts)
                if status in ("completed", "succeeded"):
                    data_arr = st.get("data") or []
                    if data_arr and isinstance(data_arr[0], dict):
                        img_url = str(data_arr[0].get("url") or "")
                        b64_data = str(data_arr[0].get("b64_json") or "")
                    img_url = img_url or str(st.get("url") or (st.get("result") or {}).get("url") or "")
                    break
                if status in ("failed", "error", "cancelled", "canceled"):
                    raise RuntimeError(f"第 0 帧定妆生图失败: {st.get('error') or '未知错误'}")
                if elapsed >= max_wait:
                    raise RuntimeError(f"第 0 帧定妆生图等待超时（>{max_wait}s）")
                emit(f"[第 0 帧定妆 {elapsed}s] status={status}, progress={st.get('progress')}")
                time.sleep(poll_interval)
        else:
            data_arr = resp.get("data") or []
            if data_arr and isinstance(data_arr[0], dict):
                img_url = str(data_arr[0].get("url") or "")
                b64_data = str(data_arr[0].get("b64_json") or "")
            img_url = img_url or str(resp.get("url") or "")

        output_path.parent.mkdir(parents=True, exist_ok=True)
        raw_tmp = output_path.with_suffix(".raw.bin")
        try:
            if b64_data:
                raw_tmp.write_bytes(base64.b64decode(b64_data))
            elif img_url:
                full_url = img_url if img_url.startswith("http") else _normalize_url(self.base_url, img_url)
                self.download_url(full_url, raw_tmp, timeout=120)
            else:
                raise RuntimeError(f"第 0 帧定妆接口未返回图片数据: {resp}")

            im = Image.open(raw_tmp).convert("RGB")
            w, h = im.size
            if max(w, h) > 1600:
                scale = 1600 / max(w, h)
                im = im.resize((int(round(w * scale)), int(round(h * scale))), Image.Resampling.LANCZOS)
            im.save(output_path, format="JPEG", quality=92, optimize=True)
        finally:
            raw_tmp.unlink(missing_ok=True)

        size_bytes = output_path.stat().st_size
        emit(f"[第 0 帧定妆完成] 已保存 {output_path.name} ({size_bytes} 字节)")
        return {"task_id": task_id, "output_path": str(output_path), "bytes": size_bytes}

    def run_video_edit(
        self,
        *,
        video_path: Path | None,
        face_path: Path,
        extra_face_paths: list[Path] | None = None,
        costume_ref_path: Path | None = None,
        prompt: str,
        duration: int,
        aspect_ratio: str,
        output_path: Path,
        log_fn: Callable[[str], None],
        generation_mode: str = "exact_replica",
        video_model: str = MUSE,
        video_resolution: str = "720p",
        video_optimizer_fn: Callable[[Path, Path], Path] | None = None,
        on_task_created: Callable[[str], None] | None = None,
        poll_interval: int = 8,
        max_wait: int = 700,
        flow_strict_safety: bool = False,
    ) -> dict:
        """提交 POST /v1/videos（支持 @Image1 基础人模 + 动态表情锚点 + 可选图库服装参考图，最多 3 张高清图以保最高画质）。"""
        self._require_cfg()
        video_options({"video_model": video_model, "video_resolution": video_resolution}, duration, aspect_ratio)
        if video_model == OMNI:
            models = self.request_json("/v1/models", timeout=15).get("data") or []
            if not any(m.get("id") == OMNI and m.get("owned_by") == "google-flow" for m in models):
                raise RuntimeError("当前网关不支持 Google Flow，已停止提交")
            log_fn("请在 Google Flow 专用窗口核对生成参数，生成后下载本次 MP4")
        has_costume = bool(costume_ref_path and costume_ref_path.exists())
        max_expr = 1 if has_costume else 2
        valid_extras = [p for p in (extra_face_paths or []) if p and p.exists() and p.resolve() != face_path.resolve()][:max_expr]
        ordered_imgs: list[Path] = [face_path] + valid_extras
        if has_costume and costume_ref_path:
            ordered_imgs.append(costume_ref_path)
        def image_data(p):
            with p.open("rb") as src:
                signature = src.read(12)
            mime = "image/png" if signature.startswith(b"\x89PNG") else "image/webp" if signature[8:] == b"WEBP" else "image/jpeg"
            return _to_data_url(p, mime)
        images_payload = [image_data(p) for p in ordered_imgs]
        desc_parts = []
        for idx, _ in enumerate(valid_extras, start=2):
            desc_parts.append(f"@Image{idx}(表情细节)")
        if has_costume:
            desc_parts.append(f"@Image{len(ordered_imgs)}(图库服装参考)")
        extra_desc = (" + " + " + ".join(desc_parts)) if desc_parts else ""
        with tempfile.TemporaryDirectory(prefix="sw_muse_", ignore_cleanup_errors=True) as tmp:
            if generation_mode == "similar_type" or video_path is None:
                log_fn(
                    f"[同类原创模式] 上传基础人模 @Image1 ({face_path.stat().st_size} 字节){extra_desc}，"
                    f"由 {video_model} 按类型拆解原创脚本直出全新视频 -> {self.base_url}/v1/videos"
                )
                payload = {
                    "model": video_model,
                    "prompt": prompt,
                    "images": images_payload,
                    "duration": max(4, min(30, int(duration))),
                    "aspect_ratio": aspect_ratio,
                }
            else:
                log_fn(f"[预处理] 检查参考视频体积 ({video_path.stat().st_size} 字节)...")
                opt_vid = (video_optimizer_fn or optimize_video_for_upload)(video_path, Path(tmp))
                log_fn(
                    f"[上传就绪] 视频={opt_vid.stat().st_size} 字节, 人模 @Image1={face_path.stat().st_size} 字节{extra_desc}, "
                    f"目标={self.base_url}/v1/videos (video_mode=edit)"
                )
                payload = {
                    "model": video_model,
                    "prompt": prompt,
                    "videos": [_to_data_url(opt_vid, "video/mp4")],
                    "images": images_payload,
                    "video_mode": "edit",
                    "duration": max(4, min(30, int(duration))),
                    "aspect_ratio": aspect_ratio,
                }
            if video_model == OMNI:
                payload.update(resolution=video_resolution, duration=duration)
                payload["prompt"] = prompt.replace("@Video1", "输入的动作视频")
                for index in range(1, len(ordered_imgs) + 1):
                    payload["prompt"] = payload["prompt"].replace(f"@Image{index}", f"第{index}张参考图")
                safe_prompt, hit_notes = sanitize_prompt_for_flow(payload["prompt"], strict=flow_strict_safety)
                payload["prompt"] = safe_prompt
                if hit_notes:
                    mode_lbl = "强降敏重试" if flow_strict_safety else "前置合规降敏"
                    log_fn(f"[Google Flow {mode_lbl}] 已自动温和改写高危词：{'、'.join(hit_notes)}")
            created = self.request_json("/v1/videos", method="POST", payload=payload, timeout=180)
            task_id = created.get("id")
            if not task_id:
                raise RuntimeError(f"muse2api 未返回任务 id: {created}")
            if on_task_created:
                try:
                    on_task_created(task_id)
                except Exception:  # noqa: BLE001
                    pass
            log_fn(f"[已受理] task_id={task_id}，开始轮询进度...")
            time.sleep(poll_interval)
            return self.poll_video_task(
                task_id=task_id,
                output_path=output_path,
                log_fn=log_fn,
                poll_interval=poll_interval,
                max_wait=max_wait,
            )
