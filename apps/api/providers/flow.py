"""Google Flow 专用浏览器。所有页面操作在同一个工作线程中串行执行。"""
import base64
import json
import os
import queue
import re
import shutil
import socket
import subprocess
import tempfile
import threading
import time
import urllib.request
from pathlib import Path

from fastapi import HTTPException

OMNI = "gemini-omni-1.2-flash"
MODEL = {"id": OMNI, "object": "model", "owned_by": "google-flow",
         "description": "Google Flow · Omni Flash 1.2", "ratios": ["9:16", "16:9"],
         "resolutions": ["360p", "720p"], "min_seconds": 3, "max_seconds": 15}
HOME = "https://flow.google.com/"
PROJECT = re.compile(
    r"https://(?:flow\.google\.com/(?:[a-zA-Z-]+/)?project|labs\.google/fx/(?:[a-zA-Z-]+/)?tools/flow/project)/[a-zA-Z0-9_-]+(?:/.*)?"
)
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
        self.thread = self.context = self.driver = self.browser = self.proc = None
        self.cdp_port = 0
        self.port_file = self.root / "cdp_port.txt"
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

    @staticmethod
    def _pick_port():
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
            sock.bind(("127.0.0.1", 0))
            return sock.getsockname()[1]

    @staticmethod
    def _cdp_ready(port, timeout=1.0):
        if not port:
            return False
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        try:
            with opener.open(f"http://127.0.0.1:{port}/json/version", timeout=timeout) as resp:
                data = json.load(resp)
                return bool(data.get("webSocketDebuggerUrl"))
        except Exception:
            return False

    def _saved_port(self):
        try:
            return int(self.port_file.read_text(encoding="utf-8").strip())
        except Exception:
            return 0

    def _live_cdp_port(self):
        if self.cdp_port and self._cdp_ready(self.cdp_port):
            return self.cdp_port
        saved = self._saved_port()
        if saved and self._cdp_ready(saved):
            self.cdp_port = saved
            return saved
        return 0

    def _browser_cmd(self, port):
        # 直接启动原生 Chrome，不附加 Playwright 自动化参数，避免 Google 登录提示不安全。
        return [
            self.cfg.chromium,
            f"--remote-debugging-port={port}",
            "--remote-debugging-address=127.0.0.1",
            f"--user-data-dir={self.root / 'browser'}",
            "--no-first-run",
            "--no-default-browser-check",
            HOME,
        ]

    def _disconnect_cdp(self):
        browser = self.browser
        self.browser = None
        self.context = None
        if browser is not None:
            try:
                browser.close()
            except Exception:
                pass

    def _close_browser(self):
        self._disconnect_cdp()
        if self.driver is not None:
            try:
                self.driver.stop()
            except Exception:
                pass
            self.driver = None
        proc = self.proc
        self.proc = None
        if proc is not None and proc.poll() is None:
            if os.name == "nt":
                # Windows 下终止整个 Chrome 进程树，避免子进程残留并占用用户资料目录锁。
                try:
                    subprocess.run(["taskkill", "/PID", str(proc.pid), "/T", "/F"],
                                   capture_output=True, timeout=5)
                    proc.wait(timeout=5)
                except Exception:
                    try:
                        proc.kill()
                    except Exception:
                        pass
            else:
                try:
                    proc.terminate()
                    proc.wait(timeout=5)
                except Exception:
                    try:
                        proc.kill()
                    except Exception:
                        pass
        self.cdp_port = 0
        try:
            self.port_file.unlink(missing_ok=True)
        except OSError:
            pass

    def _open_browser(self):
        live = self._live_cdp_port()
        if live:
            return live
        self._disconnect_cdp()
        port = self._pick_port()
        self.proc = subprocess.Popen(
            self._browser_cmd(port),
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        deadline = time.monotonic() + 15.0
        while time.monotonic() < deadline:
            if self._cdp_ready(port, timeout=1.0):
                self.cdp_port = port
                self.port_file.write_text(str(port), encoding="utf-8")
                return port
            if self.proc.poll() is not None:
                self.proc = None
                raise RuntimeError("检测到已有旧的 Flow 浏览器窗口占用同一资料目录，请先关闭旧窗口后再点打开")
            time.sleep(0.25)
        self._close_browser()
        raise RuntimeError("原生 Chrome 启动超时，请确认本机已安装 Chrome 后重试")

    def _select_page(self, pages):
        if self.project:
            target = self.project.rstrip("/")
            for page in reversed(pages):
                clean = page.url.split("?")[0].split("#")[0].rstrip("/")
                if clean == target or page.url.startswith(target + "/"):
                    return page
        for page in reversed(pages):
            clean = page.url.split("?")[0].split("#")[0]
            if PROJECT.fullmatch(clean):
                return page
        return pages[-1]

    def _page(self):
        if self.context is not None:
            try:
                pages = self.context.pages
                if pages:
                    page = self._select_page(pages)
                    page.set_default_timeout(5000)
                    return page
            except Exception:
                pass
            self._disconnect_cdp()
        port = self._live_cdp_port()
        if not port:
            self.project = ""
            raise RuntimeError("原浏览器已关闭或尚未打开，请先点击打开 Google Flow")
        from playwright.sync_api import sync_playwright
        if self.driver is None:
            self.driver = sync_playwright().start()
        self.browser = self.driver.chromium.connect_over_cdp(f"http://127.0.0.1:{port}")
        if not self.browser.contexts:
            self._disconnect_cdp()
            self.project = ""
            raise RuntimeError("未检测到浏览器上下文，请重新打开 Google Flow")
        self.context = self.browser.contexts[0]
        pages = self.context.pages
        if not pages:
            self._disconnect_cdp()
            self.project = ""
            raise RuntimeError("原浏览器已关闭，请再次点击打开 Google Flow")
        page = self._select_page(pages)
        page.set_default_timeout(5000)
        return page

    @staticmethod
    def _wait_for_dialog_clear(page, *, report=None, cancelled=None, stopping=None, timeout_sec=90.0):
        dialog = page.locator('[role="dialog"]:visible, mat-dialog-container:visible')
        if dialog.count() == 0:
            return False
        if report:
            report(15, "Google Flow 弹出用户规则/确认弹窗，请在专用 Chrome 窗口点击同意，同意后将自动继续")
        try:
            page.bring_to_front()
        except Exception:
            pass
        deadline = time.monotonic() + timeout_sec
        while dialog.count() > 0:
            if (cancelled and cancelled.is_set()) or (stopping and stopping.is_set()):
                raise RuntimeError("已停止本地等待")
            if time.monotonic() > deadline:
                raise RuntimeError("等待用户在 Google Flow 窗口确认规则弹窗超时，请同意后重试")
            page.wait_for_timeout(500)
        page.wait_for_timeout(300)
        return True

    @classmethod
    def _upload_files(cls, page, files, *, report=None, cancelled=None, stopping=None):
        # 兼容直出 input[type=file]、单步上传按钮，以及新版 flow.google.com 的「+ 添加素材 -> 上传媒体 -> 添加到提示」浮层。
        upload_re = re.compile(r"(上传媒体|上传素材|Upload media|Upload|\b上传\b)", re.I)
        attach_re = re.compile(r"^(添加到提示|Add to prompt|添加至提示)$", re.I)
        uploading_re = re.compile(r"(正在上传|Uploading)", re.I)
        trigger_sel = (
            'button.add-menu-trigger, '
            'button[aria-label*="添加素材"], '
            'button[aria-label*="Add media"], '
            'button[aria-label*="Add to prompt"]'
        )

        def find_visible_upload():
            btn = page.locator("button.sidebar-upload-btn:visible")
            if btn.count() > 0:
                return btn.first
            btn2 = page.get_by_role("button", name=upload_re)
            for idx in range(btn2.count()):
                cand = btn2.nth(idx)
                try:
                    if cand.is_visible():
                        return cand
                except Exception:
                    continue
            return None

        for path in files:
            for attempt in range(2):
                cls._wait_for_dialog_clear(page, report=report, cancelled=cancelled, stopping=stopping)
                try:
                    direct = page.locator("input[type=file]")
                    if direct.count() == 1:
                        direct.set_input_files(str(path))
                        page.wait_for_timeout(1000)
                        break
                    target_btn = find_visible_upload()
                    if target_btn is None:
                        trigger = page.locator(trigger_sel)
                        if trigger.count() > 0:
                            trigger.first.click()
                            page.wait_for_timeout(450)
                        cls._wait_for_dialog_clear(page, report=report, cancelled=cancelled, stopping=stopping)
                        direct = page.locator("input[type=file]")
                        if direct.count() == 1:
                            direct.set_input_files(str(path))
                            page.wait_for_timeout(1000)
                            break
                        target_btn = find_visible_upload()
                    if target_btn is None:
                        raise RuntimeError("未找到 Google Flow 上传媒体按钮，请确认项目编辑栏已打开")
                    with page.expect_file_chooser(timeout=10000) as pick:
                        target_btn.click()
                    pick.value.set_files(str(path))
                    break
                except Exception:
                    if attempt == 0 and cls._wait_for_dialog_clear(page, report=report, cancelled=cancelled, stopping=stopping):
                        continue
                    raise

            # 上传后若弹出首次使用规则/协议弹窗，先等待用户点击同意，再等素材上传完成。
            page.wait_for_timeout(600)
            cls._wait_for_dialog_clear(page, report=report, cancelled=cancelled, stopping=stopping)
            up_deadline = time.monotonic() + 35.0
            while time.monotonic() < up_deadline:
                if (cancelled and cancelled.is_set()) or (stopping and stopping.is_set()):
                    raise RuntimeError("已停止本地等待")
                cls._wait_for_dialog_clear(page, report=report, cancelled=cancelled, stopping=stopping)
                if page.get_by_role("button", name=uploading_re).locator("visible=true").count() == 0:
                    break
                page.wait_for_timeout(400)
            page.wait_for_timeout(400)

        # 若浮层内有已启用的「添加到提示」按钮，自动点击将素材挂入提示框。
        attach_btn = page.get_by_role("button", name=attach_re)
        for idx in range(attach_btn.count()):
            cand = attach_btn.nth(idx)
            try:
                if cand.is_visible() and cand.is_enabled():
                    cand.click()
                    page.wait_for_timeout(400)
                    break
            except Exception:
                continue

        # 若素材浮层仍展开，主动按 Escape 收起以免遮挡提示词输入框。
        if page.locator("button.sidebar-upload-btn:visible, .cdk-overlay-backdrop:visible").count() > 0:
            try:
                page.keyboard.press("Escape")
                page.wait_for_timeout(250)
            except Exception:
                pass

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
                    self._open_browser()
                    self.message = "已启动原生 Chrome，请完成 Google 登录并进入独立项目后，点击绑定当前项目"
                elif cmd[0] == "bind":
                    page = self._page()
                    url = page.url.split("?")[0].split("#")[0]
                    if not PROJECT.fullmatch(url):
                        self._disconnect_cdp()
                        raise RuntimeError("请先在浏览器中点击“新建项目”或点进一个具体项目（网址含 /project/），再点击绑定")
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
                err_low = str(exc).lower()
                if any(tok in err_low for tok in ("has been closed", "connection closed", "browser closed", "原浏览器已关闭")):
                    self._disconnect_cdp()
                    self.project = ""
            finally:
                if cmd[0] == "run":
                    shutil.rmtree(cmd[5], ignore_errors=True)
                    self.active = ""
                self.queue.task_done()
        self._close_browser()

    def _run(self, tid, prompt, opts, files, tmp, project, automatic):
        self.cancelled.clear()
        self.active = tid
        def report(progress, message):
            self.message = message
            self.store.update_task(tid, status="processing", progress=progress, stage=message)
        report(10, "正在准备 Google Flow 素材")
        page = self._page()
        clean_url = page.url.split("?")[0].split("#")[0].rstrip("/")
        if clean_url != project.rstrip("/") and not clean_url.startswith(project.rstrip("/") + "/"):
            raise RuntimeError("当前项目已改变，请返回绑定的 Flow 项目后重试")
        page.bring_to_front()
        self._wait_for_dialog_clear(page, report=report, cancelled=self.cancelled, stopping=self.stopping)
        editor = page.locator('[contenteditable="true"]:visible, textarea:visible')
        if editor.count() != 1:
            raise RuntimeError("未找到唯一的 Flow 提示词输入框，请打开视频编辑器并关闭弹窗")
        existing = editor.evaluate("e => (e.value || e.innerText || '').trim()")
        if existing:
            raise RuntimeError("输入框已有草稿，请先保存或清空草稿")
        if files:
            self._upload_files(page, files, report=report, cancelled=self.cancelled, stopping=self.stopping)
        self._wait_for_dialog_clear(page, report=report, cancelled=self.cancelled, stopping=self.stopping)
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
                    generate = area.get_by_role("button", name=re.compile(r"^(Generate|生成|开始生成|Create)$", re.I))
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

