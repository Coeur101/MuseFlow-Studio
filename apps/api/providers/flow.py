"""Google Flow 专用浏览器。所有页面操作在同一个工作线程中串行执行。"""
import base64
import json
import queue
import re
import shutil
import subprocess
import tempfile
import threading
import time
from pathlib import Path

from fastapi import HTTPException

OMNI = "gemini-omni-1.2-flash"
MODEL = {"id": OMNI, "object": "model", "owned_by": "google-flow",
         "description": "Google Flow · Omni Flash 1.2", "ratios": ["9:16", "16:9"],
         "resolutions": ["360p", "720p"], "min_seconds": 3, "max_seconds": 15}
HOME = "https://labs.google/fx/tools/flow"
PROJECT = re.compile(r"https://labs\.google/fx/(?:[a-zA-Z-]+/)?tools/flow/project/[a-zA-Z0-9_-]+/?")
TYPES = {"image/jpeg": ".jpg", "image/png": ".png", "image/webp": ".webp", "video/mp4": ".mp4"}


def prepare(req, directory):
    duration = req.duration if req.duration is not None else req.seconds
    duration = 8 if duration is None else duration
    ratio = req.aspect_ratio or "9:16"
    resolution = req.resolution or "720p"
    if not req.prompt.strip() or not 3 <= duration <= 15 or ratio not in MODEL["ratios"] or resolution not in MODEL["resolutions"]:
        raise HTTPException(422, "请填写提示词，选择 3–15 秒、9:16 或 16:9、360p 或 720p")
    if req.audios or req.files or req.image_url or req.reference_image or req.size:
        raise HTTPException(422, "Flow 接受 images、videos 和 aspect_ratio 参数")
    videos = req.videos or []
    images = ([req.image] if req.image else []) + (req.images or [])
    if len(videos) > 1 or len(images) > 3 or req.video_mode not in (None, "", "edit") or (req.video_mode == "edit" and not videos):
        raise HTTPException(422, "编辑模式需要一段 MP4，最多使用三张参考图")
    paths = []
    for idx, item in enumerate(videos + images):
        if not isinstance(item, str) or len(item) > 96 * 1024 * 1024:
            raise HTTPException(422, "请提交单个不超过 72 MB 的媒体数据")
        header, _, encoded = item.partition(",")
        mime = header.removeprefix("data:").removesuffix(";base64")
        if header != f"data:{mime};base64" or mime not in TYPES or (idx < len(videos)) != mime.startswith("video/"):
            raise HTTPException(422, "只接受 MP4、JPEG、PNG 或 WebP 的 Base64 Data URL")
        try:
            raw = base64.b64decode(encoded, validate=True)
        except ValueError:
            raise HTTPException(422, "素材编码无效") from None
        if not raw:
            raise HTTPException(422, "素材为空")
        path = directory / (("动作视频" if idx < len(videos) else f"参考图{idx-len(videos)+1}") + TYPES[mime])
        path.write_bytes(raw)
        paths.append(path)
    return dict(duration=duration, aspect_ratio=ratio, resolution=resolution,
                video_mode="edit" if videos else "generate", files=paths)


def verify_mp4(path):
    if not path.is_file() or path.stat().st_size < 32:
        raise RuntimeError("下载文件为空")
    with path.open("rb") as f:
        if f.read(8)[4:] != b"ftyp":
            raise RuntimeError("下载内容不是 MP4")
    probe = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0",
                            "-show_entries", "stream=width,height:format=duration",
                            "-of", "json", str(path)], capture_output=True, timeout=25, check=True)
    data = json.loads(probe.stdout)
    if not data.get("streams") or float(data["format"]["duration"]) <= 0:
        raise RuntimeError("未检测到有效视频流")
    return float(data["format"]["duration"])


class FlowProvider:
    def __init__(self, cfg, store):
        self.cfg, self.store = cfg, store
        self.root = Path(cfg.data_dir) / "flow"
        self.root.mkdir(exist_ok=True)
        self.queue = queue.Queue(maxsize=24)
        self.lock = threading.Lock()
        self.thread = self.context = self.driver = None
        self.active = ""
        self.message = "请打开专用浏览器，登录后进入一个独立的 Flow 项目"
        self.credits = ""
        self.stopping = threading.Event()
        self.cancelled = threading.Event()
        self.project = ""
        self.automatic = False

    def status(self):
        return dict(message=self.message, project=self.project, automatic=self.automatic,
                    active=self.active, pending=self.queue.qsize(), credits=self.credits)

    def enqueue(self, command):
        with self.lock:
            if self.queue.full():
                raise HTTPException(429, "Flow 队列已满")
            if not self.thread or not self.thread.is_alive():
                self.thread = threading.Thread(target=self._loop, daemon=True, name="flow-browser")
                self.thread.start()
            self.queue.put_nowait(command)

    def submit(self, req):
        if not self.project:
            raise HTTPException(409, "请在服务管理 → Google Flow 打开浏览器，登录并绑定项目")
        tmp = Path(tempfile.mkdtemp(dir=self.root, prefix="input-"))
        task = None
        try:
            opts = prepare(req, tmp)
            paths = opts.pop("files")
            task = self.store.create_task("video", req.prompt)
            tid = task["id"]
            self.store.update_task(tid, provider="flow", model=OMNI, progress=0, **opts)
            self.enqueue(("run", tid, req.prompt, opts, paths, tmp, self.project, self.automatic))
            return {"id": tid, "task_id": tid, "object": "video.task", "status": "queued",
                    "model": OMNI, "provider": "flow", "progress": 0}
        except Exception:
            shutil.rmtree(tmp, ignore_errors=True)
            if task:
                self.store.update_task(task["id"], status="failed", error="未能加入 Flow 队列")
            raise

    def _page(self):
        if self.context is None:
            from playwright.sync_api import sync_playwright
            if self.driver is None:
                self.driver = sync_playwright().start()
            self.context = self.driver.chromium.launch_persistent_context(
                str(self.root / "browser"), headless=False, executable_path=self.cfg.chromium,
                accept_downloads=True, no_viewport=True)
        pages = self.context.pages
        if not pages:
            self.context = None
            self.project = ""
            raise RuntimeError("原浏览器已关闭，请再次点击打开 Google Flow")
        page = pages[-1]
        page.set_default_timeout(5000)
        return page

    @staticmethod
    def _result_links(page, prompt):
        # 只接受带完整提示词和下载地址的成片卡片，避免下载历史视频。
        return page.evaluate("""prompt => Array.from(document.querySelectorAll('a[download][href]'))
            .filter(a => {
                const card = a.closest('[data-prompt],article,[role="article"]')
                if (!card || !card.querySelector('video')) return false
                const text = card.getAttribute('data-prompt') || card.querySelector('[data-testid="prompt"]')?.textContent
                return text?.trim() === prompt.trim() && a.download.toLowerCase().endsWith('.mp4')
            }).map(a => a.getAttribute('href'))""", prompt)

    def _loop(self):
        while not self.stopping.is_set():
            try:
                cmd = self.queue.get(timeout=0.5)
            except queue.Empty:
                continue
            try:
                if cmd[0] == "run":
                    self._run(*cmd[1:])
                elif cmd[0] == "open":
                    page = self._page()
                    if not PROJECT.fullmatch(page.url):
                        page.goto(HOME, wait_until="domcontentloaded", timeout=45000)
                    page.bring_to_front()
                    self.message = "登录并进入独立项目后，点击绑定当前项目"
                elif cmd[0] == "bind":
                    page = self._page()
                    url = page.url.split("?")[0].split("#")[0]
                    if not PROJECT.fullmatch(url):
                        raise RuntimeError("请先进入 Google Flow 项目首页，再绑定")
                    self.project = url
                    self.automatic = cmd[1]
                    body = page.locator("body").inner_text()
                    m = re.search(r"[\d,]+\s*(?:AI credits|credits|积分)", body, re.I)
                    self.credits = m.group() if m else "页面未展示"
                    self.message = "已绑定，生成前请保持项目打开"
            except Exception as exc:
                self.message = str(exc).splitlines()[0][:240]
                if cmd[0] == "run":
                    self.store.update_task(cmd[1], status="failed", error=self.message)
                if "closed" in str(exc).lower():
                    self.context = None
                    self.project = ""
            finally:
                if cmd[0] == "run":
                    shutil.rmtree(cmd[5], ignore_errors=True)
                    self.active = ""
                self.queue.task_done()
        if self.context:
            self.context.close()
        if self.driver:
            self.driver.stop()

    def _run(self, tid, prompt, opts, files, tmp, project, automatic):
        self.cancelled.clear()
        self.active = tid
        def report(progress, message):
            self.message = message
            self.store.update_task(tid, status="processing", progress=progress, stage=message)
        report(10, "正在准备 Google Flow 素材")
        page = self._page()
        if page.url.split("?")[0].split("#")[0] != project:
            raise RuntimeError("当前项目已改变，请返回绑定的 Flow 项目后重试")
        page.bring_to_front()
        editor = page.locator('[contenteditable="true"]:visible, textarea:visible')
        if editor.count() != 1:
            raise RuntimeError("未找到唯一的 Flow 提示词输入框，请打开视频编辑器并关闭弹窗")
        existing = editor.evaluate("e => (e.value || e.innerText || '').trim()")
        if existing:
            raise RuntimeError("输入框已有草稿，请先保存或清空草稿")
        if files:
            upload = page.locator('input[type=file]')
            if upload.count() == 1:
                for path in files:
                    upload.set_input_files(str(path))
                    page.wait_for_timeout(1000)
            else:
                for path in files:
                    with page.expect_file_chooser() as pick:
                        page.get_by_role("button", name=re.compile(r"^(Upload|上传|Upload media|上传素材)$", re.I)).first.click()
                    pick.value.set_files(str(path))
                    page.wait_for_timeout(1000)
        editor.fill(prompt)
        desc = f"Omni Flash 1.2 · {opts['duration']}s · {opts['aspect_ratio']} · {opts['resolution']}"
        downloads = []
        def downloaded(item):
            if item.suggested_filename.lower().endswith(".mp4"):
                downloads.append(item)
        page.on("download", downloaded)
        try:
            submitted = False
            if automatic:
                area = editor.locator("xpath=ancestor::*[self::form or @role='group'][1]")
                if area.count() == 1:
                    labels = area.locator("button:visible").all_inner_texts()
                    settings = " ".join(labels)
                    generate = area.get_by_role("button", name=re.compile(r"^(Generate|生成|Create)$", re.I))
                    required = ["Omni Flash 1.2", opts["aspect_ratio"], opts["resolution"]]
                    duration_ok = re.search(r"(?<!\d)" + str(opts["duration"]) + r"\s*(?:s\b|秒)", settings)
                    count_ok = re.search(r"(?:^|\s)(?:x1|1x|1×|×1)(?:\s|$)", settings, re.I)
                    media_ok = all(path.name in settings for path in files)
                    edit_ok = opts["video_mode"] != "edit" or re.search(r"Edit video|视频编辑|编辑视频", settings, re.I)
                    if (all(x in settings for x in required) and duration_ok and count_ok and media_ok and edit_ok
                            and generate.count() == 1 and generate.is_enabled()):
                        old_links = set(self._result_links(page, prompt))
                        report(35, "即将提交一次生成请求")
                        generate.click()
                        submitted = True
            report(45, ("已提交，请下载本次 MP4" if submitted else "请在专用窗口核对素材、设置并生成，完成后下载 MP4") + " · " + desc)
            end = time.monotonic() + 600
            next_scan = 0
            while not downloads:
                if page.is_closed():
                    self.project = ""
                    raise RuntimeError("Flow 窗口已关闭，请重新打开并绑定项目")
                if self.cancelled.is_set() or self.stopping.is_set():
                    raise RuntimeError("已停止本地等待，请在 Flow 查看已提交任务")
                if time.monotonic() > end:
                    raise RuntimeError("等待本次项目下载超时，请在 Flow 查看结果，勿重复提交")
                if submitted and time.monotonic() >= next_scan:
                    next_scan = time.monotonic() + 4
                    new_links = set(self._result_links(page, prompt)) - old_links
                    if len(new_links) == 1:
                        href = new_links.pop()
                        if href and href.startswith(("blob:", "https://", "/")):
                            submitted = False
                            page.evaluate("""url => {
                                const links = Array.from(document.querySelectorAll('a[download]'))
                                    .filter(a => a.getAttribute('href') === url)
                                if (links.length === 1) links[0].click()
                            }""", href)
                page.wait_for_timeout(500)
            if not page.url.startswith(project.rstrip("/") + "/") and page.url.split("?")[0].rstrip("/") != project.rstrip("/"):
                raise RuntimeError("下载时项目已改变，拒绝接收")
            report(90, "校验本次下载")
            path = tmp / (tid + ".mp4")
            downloads[0].save_as(str(path))
            duration = verify_mp4(path)
            if abs(duration - opts["duration"]) > 0.65:
                raise RuntimeError("成片时长与任务不符，请核对下载内容")
            if any(p.suffix == ".mp4" and p.read_bytes() == path.read_bytes() for p in files):
                raise RuntimeError("下载的是输入素材，请选择生成结果")
            size = path.stat().st_size
            path.replace(Path(self.cfg.media_dir) / path.name)
            url = "/v1/media/" + path.name
            self.message = "成片已入库"
            self.store.update_task(tid, status="completed", progress=100, stage=self.message,
                                   url=url, video={"url": url}, result={"filename":path.name,"bytes":size,"url":url,"kind":"video"})
        finally:
            page.remove_listener("download", downloaded)

    def stop(self):
        self.stopping.set()
        if self.thread:
            self.thread.join(4)

