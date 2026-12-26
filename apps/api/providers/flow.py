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
        self.mode_file = self.root / "cdp_mode.txt"
        self.state_file = self.root / "state.json"
        self.active = ""
        self.message = "请打开专用浏览器，登录后进入一个独立的 Flow 项目"
        self.credits = ""
        self.stopping = threading.Event()
        self.cancelled = threading.Event()
        self.project = ""
        self.automatic = False
        self.headless = False
        self._load_state()

    def _load_state(self):
        if not self.state_file.is_file():
            return
        try:
            data = json.loads(self.state_file.read_text(encoding="utf-8"))
        except Exception:
            return
        proj = str(data.get("project") or "").strip()
        if proj and PROJECT.fullmatch(proj):
            self.project = proj
            self.headless = bool(data.get("headless"))
            self.automatic = True if self.headless else bool(data.get("automatic"))
            self.credits = str(data.get("credits") or "")
            if self.headless:
                self.message = "已绑定并启用后台无头静默模式，生成时将在后台自动运行"
            else:
                self.message = "已恢复项目绑定，可切入后台无头模式或打开可视窗口"

    def _save_state(self):
        payload = {
            "project": self.project,
            "automatic": bool(self.automatic),
            "headless": bool(self.headless),
            "credits": self.credits,
        }
        try:
            self.state_file.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
        except OSError:
            pass

    def status(self):
        return dict(message=self.message, project=self.project, automatic=self.automatic,
                    headless=self.headless, active=self.active, pending=self.queue.qsize(), credits=self.credits)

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

    def _saved_mode(self):
        try:
            return self.mode_file.read_text(encoding="utf-8").strip().lower()
        except Exception:
            return "visible"

    def _live_cdp_port(self):
        if self.cdp_port and self._cdp_ready(self.cdp_port):
            return self.cdp_port
        saved = self._saved_port()
        if saved and self._cdp_ready(saved):
            self.cdp_port = saved
            return saved
        return 0

    def _browser_cmd(self, port, headless=False, start_url=None):
        # 直接启动原生 Chrome，不附加 Playwright 自动化参数，避免 Google 登录提示不安全。
        cmd = [self.cfg.chromium]
        if headless:
            cmd.extend(["--headless=new", "--window-size=1440,900", "--disable-gpu"])
        cmd.extend([
            f"--remote-debugging-port={port}",
            "--remote-debugging-address=127.0.0.1",
            f"--user-data-dir={self.root / 'browser'}",
            "--no-first-run",
            "--no-default-browser-check",
            start_url or HOME,
        ])
        return cmd

    def _disconnect_cdp(self):
        browser = self.browser
        self.browser = None
        self.context = None
        if browser is not None:
            try:
                browser.close()
            except Exception:
                pass

    def _close_remote_chrome(self, port):
        """通过 CDP Browser.close 关闭由上一轮服务启动的 Chrome，释放资料目录锁。"""
        if not port or not self._cdp_ready(port, timeout=1.0):
            return
        try:
            from playwright.sync_api import sync_playwright
            if self.driver is None:
                self.driver = sync_playwright().start()
            b = self.driver.chromium.connect_over_cdp(f"http://127.0.0.1:{port}")
            try:
                session = b.new_browser_cdp_session()
                session.send("Browser.close")
            finally:
                try:
                    b.close()
                except Exception:
                    pass
        except Exception:
            pass
        deadline = time.monotonic() + 6.0
        while time.monotonic() < deadline and self._cdp_ready(port, timeout=0.5):
            time.sleep(0.2)
        # 给 Windows 留出释放 Chrome user-data-dir/lockfile 的短暂缓冲时间。
        time.sleep(0.8)

    def _close_browser(self):
        live = self._live_cdp_port()
        self._disconnect_cdp()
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
        elif live:
            self._close_remote_chrome(live)
        if self.driver is not None:
            try:
                self.driver.stop()
            except Exception:
                pass
            self.driver = None
        self.cdp_port = 0
        for p in (self.port_file, self.mode_file):
            try:
                p.unlink(missing_ok=True)
            except OSError:
                pass

    def _open_browser(self, headless=False, start_url=None):
        live = self._live_cdp_port()
        if live:
            if (self._saved_mode() == "headless") == bool(headless):
                return live
            self._close_browser()
        self._disconnect_cdp()
        port = self._pick_port()
        if not headless and not start_url:
            cmd = self._browser_cmd(port)
        else:
            cmd = self._browser_cmd(port, headless=headless, start_url=start_url)
        self.proc = subprocess.Popen(
            cmd,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        deadline = time.monotonic() + 18.0
        while time.monotonic() < deadline:
            if self._cdp_ready(port, timeout=1.0):
                self.cdp_port = port
                self.port_file.write_text(str(port), encoding="utf-8")
                self.mode_file.write_text("headless" if headless else "visible", encoding="utf-8")
                return port
            if self.proc.poll() is not None:
                self.proc = None
                raise RuntimeError("检测到已有旧的 Flow 浏览器窗口占用同一资料目录，请先关闭旧窗口后再重试")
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

    def _page(self, *, auto_headless=False, start_url=None):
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
        if not port and auto_headless and self.headless:
            port = self._open_browser(headless=True, start_url=start_url or self.project or HOME)
        if not port:
            raise RuntimeError("原浏览器已关闭或尚未打开，请先在服务管理 → Google Flow 打开可视窗口或启用后台无头模式")
        from playwright.sync_api import sync_playwright
        if self.driver is None:
            self.driver = sync_playwright().start()
        self.browser = self.driver.chromium.connect_over_cdp(f"http://127.0.0.1:{port}")
        if not self.browser.contexts:
            self._disconnect_cdp()
            raise RuntimeError("未检测到浏览器上下文，请重新打开 Google Flow")
        self.context = self.browser.contexts[0]
        pages = self.context.pages
        if not pages:
            self._disconnect_cdp()
            raise RuntimeError("原浏览器已关闭，请再次打开 Google Flow")
        page = self._select_page(pages)
        page.set_default_timeout(5000)
        return page

    @staticmethod
    def _wait_for_dialog_clear(page, *, report=None, cancelled=None, stopping=None, timeout_sec=90.0, headless=False):
        dialog = page.locator('[role="dialog"]:visible, mat-dialog-container:visible')
        if dialog.count() == 0:
            return False
        if headless:
            # 后台无头模式下不长时间静默卡死：短暂等待瞬态加载层消失，若仍是规则/确认弹窗则立刻提示切回可视窗口。
            deadline = time.monotonic() + min(float(timeout_sec), 2.5)
            while dialog.count() > 0 and time.monotonic() < deadline:
                if (cancelled and cancelled.is_set()) or (stopping and stopping.is_set()):
                    raise RuntimeError("已停止本地等待")
                page.wait_for_timeout(200)
            if dialog.count() == 0:
                return True
            try:
                snippet = re.sub(r"\s+", " ", dialog.first.inner_text() or "").strip()[:60]
            except Exception:
                snippet = "用户规则或安全确认"
            raise RuntimeError(
                f"Google Flow 在后台弹出确认弹窗（{snippet}），请到服务管理 → Google Flow 点击「打开可视窗口」手动同意后，再切回后台无头模式"
            )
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
    def _upload_files(cls, page, files, *, report=None, cancelled=None, stopping=None, headless=False):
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
            before_assets = page.locator("button.asset-item").count()
            used_popover = False
            for attempt in range(2):
                cls._wait_for_dialog_clear(page, report=report, cancelled=cancelled, stopping=stopping, headless=headless)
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
                            before_assets = page.locator("button.asset-item").count()
                        cls._wait_for_dialog_clear(page, report=report, cancelled=cancelled, stopping=stopping, headless=headless)
                        direct = page.locator("input[type=file]")
                        if direct.count() == 1:
                            direct.set_input_files(str(path))
                            page.wait_for_timeout(1000)
                            break
                        target_btn = find_visible_upload()
                    if target_btn is None:
                        raise RuntimeError("未找到 Google Flow 上传媒体按钮，请确认项目编辑栏已打开")
                    used_popover = True
                    before_assets = page.locator("button.asset-item").count()
                    with page.expect_file_chooser(timeout=10000) as pick:
                        target_btn.click()
                    pick.value.set_files(str(path))
                    break
                except Exception:
                    if attempt == 0 and cls._wait_for_dialog_clear(page, report=report, cancelled=cancelled, stopping=stopping, headless=headless):
                        continue
                    raise

            # 上传后若弹出首次使用规则/协议弹窗，先处理弹窗，再等新素材真正入库并出现在素材列表中。
            page.wait_for_timeout(700)
            cls._wait_for_dialog_clear(page, report=report, cancelled=cancelled, stopping=stopping, headless=headless)
            up_deadline = time.monotonic() + 35.0
            want_is_video = path.suffix.lower() == ".mp4"
            while time.monotonic() < up_deadline:
                if (cancelled and cancelled.is_set()) or (stopping and stopping.is_set()):
                    raise RuntimeError("已停止本地等待")
                cls._wait_for_dialog_clear(page, report=report, cancelled=cancelled, stopping=stopping, headless=headless)
                still_uploading = page.get_by_role("button", name=uploading_re).locator("visible=true").count() > 0
                if not still_uploading:
                    if not used_popover:
                        break
                    assets = page.locator("button.asset-item:visible")
                    acount = assets.count()
                    if acount == 0:
                        break
                    first_txt = (assets.first.inner_text() or "").strip()
                    type_ok = ("视频" in first_txt or "video" in first_txt.lower()) if want_is_video else ("图片" in first_txt or "image" in first_txt.lower())
                    name_ok = (path.name in first_txt) or (path.stem in first_txt)
                    if acount > before_assets and (name_ok or type_ok):
                        break
                    if before_assets == 0 and name_ok and type_ok:
                        break
                page.wait_for_timeout(400)
            page.wait_for_timeout(350)

            # 在浮层中确保选中本次上传的素材，再点击「添加到提示」挂入提示框。
            if used_popover:
                assets = page.locator("button.asset-item:visible")
                if assets.count() > 0:
                    active = page.locator("button.asset-item.asset-item-active:visible")
                    active_txt = (active.first.inner_text() or "").strip() if active.count() > 0 else ""
                    if path.stem not in active_txt:
                        matched = assets.filter(has_text=path.stem)
                        if matched.count() > 0:
                            try:
                                matched.first.click()
                                page.wait_for_timeout(250)
                            except Exception:
                                pass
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

        # 兼容非浮层模式下仍可见的「添加到提示」按钮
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

    @staticmethod
    def _video_tiles(page):
        # 读取新版 flow.google.com 媒体网格里的 <flow-video-tile> 列表。
        # 剥离 =s512-rw / =s1600-rw 尺寸参数与查询串，避免虚拟滚动重绘时把旧视频误判为新成片。
        return page.evaluate("""() => Array.from(document.querySelectorAll('flow-video-tile')).map((tile, idx) => {
            const img = tile.querySelector('img');
            const vid = tile.querySelector('video');
            const dl = tile.querySelector('button.download-button, button[aria-label="下载"], button[aria-label="Download"]');
            const footer = tile.querySelector('button.footer-left');
            const rawKey = (img?.getAttribute('src') || vid?.getAttribute('src') || vid?.currentSrc || '').trim();
            const key = rawKey.split('?')[0].replace(/=s\\d+[^/]*$/i, '');
            return {
                idx,
                key,
                footer: (footer?.getAttribute('aria-label') || footer?.innerText || '').trim(),
                has_download: !!dl,
                download_enabled: !!(dl && !dl.disabled),
            };
        })""")

    @staticmethod
    def _clear_editor_draft(page, editor):
        clear_btn = page.locator('button[aria-label="清除提示"]:visible, button[aria-label*="Clear prompt" i]:visible')
        if clear_btn.count() > 0:
            try:
                clear_btn.first.click()
                page.wait_for_timeout(200)
            except Exception:
                pass
        remaining = editor.evaluate("e => (e.value || e.innerText || '').trim()")
        if remaining:
            try:
                editor.click()
                page.keyboard.press("Control+A")
                page.keyboard.press("Backspace")
                page.wait_for_timeout(150)
            except Exception:
                pass

    @staticmethod
    def _approve_credit_prompt(page, min_groups=0):
        # 新版 flow.google.com 会在右侧对话面板弹出点数消耗确认单选组（批准 / 在项目中一律批准 / 拒绝）。
        # 仅点击本次提交后新增且未选中的确认选项，优先选「在项目中一律批准」减少后续打断。
        patterns = (
            re.compile(r"(在项目中一律批准|Always approve)", re.I),
            re.compile(r"^(?:check\s*)?(批准|Approve)$", re.I),
        )
        groups = page.locator('[role="radiogroup"].choice-container:visible, [role="radiogroup"]:visible')
        gcount = groups.count()
        if gcount > min_groups:
            grp = groups.nth(gcount - 1)
            if grp.locator('[role="radio"][aria-checked="true"]').count() > 0:
                return False
            radios = grp.locator('[role="radio"]:visible, .option-row:visible')
            rcount = radios.count()
            for pat in patterns:
                for idx in range(rcount):
                    cand = radios.nth(idx)
                    try:
                        if cand.get_attribute("aria-disabled") == "true":
                            continue
                        txt = re.sub(r"\s+", " ", cand.inner_text() or "").strip()
                        if pat.search(txt):
                            cand.click()
                            page.wait_for_timeout(350)
                            return True
                    except Exception:
                        continue
        return False

    @staticmethod
    def _trigger_tile_download(page, tile_idx, resolution="720p"):
        # 兼容宽屏直出下载按钮，以及 9:16 竖屏卡片收纳进「⋮ 更多选项 -> 下载 -> 720p 原始尺寸」二级菜单的场景。
        tile_loc = page.locator("flow-video-tile").nth(tile_idx)
        try:
            tile_loc.scroll_into_view_if_needed(timeout=2000)
        except Exception:
            pass
        try:
            tile_loc.hover(timeout=2000)
            page.wait_for_timeout(300)
        except Exception:
            pass

        dl_loc = tile_loc.locator(
            'button.download-button, button[aria-label="下载"], button[aria-label="Download"]'
        )
        opened_from_more = False
        if dl_loc.count() > 0:
            try:
                if dl_loc.first.is_visible():
                    dl_loc.first.click(timeout=2500)
                    page.wait_for_timeout(450)
                else:
                    opened_from_more = True
            except Exception:
                opened_from_more = True
        else:
            opened_from_more = True

        if opened_from_more:
            more_loc = tile_loc.locator(
                'button[aria-label="更多选项"], button[aria-label="More options"], button.mat-mdc-menu-trigger'
            )
            if more_loc.count() == 0:
                if dl_loc.count() > 0:
                    dl_loc.first.click(force=True)
                    page.wait_for_timeout(450)
                else:
                    return False
            else:
                more_loc.first.click(timeout=3000)
                page.wait_for_timeout(450)
                dl_menu = page.locator('[role="menuitem"]:visible').filter(
                    has_text=re.compile(r"(下载|Download)", re.I)
                )
                if dl_menu.count() > 0:
                    try:
                        dl_menu.first.hover(timeout=2000)
                        page.wait_for_timeout(450)
                    except Exception:
                        pass
                    # 若悬停未展开子菜单，则点击一次触发展开或直接下载
                    res_check = page.locator('[role="menuitem"]:visible').filter(
                        has_text=re.compile(r"(720p|360p|1080p|原始|Original)", re.I)
                    )
                    if res_check.count() == 0:
                        try:
                            dl_menu.first.click(timeout=2500)
                            page.wait_for_timeout(450)
                        except Exception:
                            pass

        # 选择清晰度子菜单项（排除 GIF 动画，优先匹配目标分辨率或「原始尺寸」）
        res_items = page.locator('[role="menuitem"]:visible').filter(
            has_text=re.compile(r"(720p|360p|1080p|4K|原始|Original)", re.I)
        )
        rcount = res_items.count()
        if rcount > 0:
            want = (resolution or "720p").lower()
            chosen = None
            for mi in range(rcount):
                txt = (res_items.nth(mi).inner_text() or "").lower()
                if "gif" in txt:
                    continue
                if want in txt or "原始" in txt or "original" in txt:
                    chosen = res_items.nth(mi)
                    if want in txt and ("原始" in txt or "original" in txt):
                        break
            if chosen is None:
                for mi in range(rcount):
                    txt = (res_items.nth(mi).inner_text() or "").lower()
                    if "gif" not in txt:
                        chosen = res_items.nth(mi)
                        break
            (chosen or res_items.first).click(timeout=3000)
            page.wait_for_timeout(400)
        return True

    @staticmethod
    def _find_saved_mp4(dl_dir):
        if not dl_dir or not dl_dir.is_dir():
            return None
        # 等待正在写入的 .crdownload 完成
        if list(dl_dir.glob("*.crdownload")):
            return None
        mp4s = sorted(
            (p for p in dl_dir.glob("*.mp4") if p.is_file() and p.stat().st_size > 1024),
            key=lambda p: p.stat().st_mtime,
            reverse=True,
        )
        return mp4s[0] if mp4s else None

    @staticmethod
    def _policy_failure_count(page):
        return page.evaluate("""() => {
            const re = /(违反了我们的政策|violate our policies|could not be generated|生成失败)/i;
            return Array.from(document.querySelectorAll('div, p, span')).filter(el => {
                if (!(el.offsetWidth || el.offsetHeight)) return false;
                const t = (el.innerText || '').trim();
                return t.length > 0 && t.length < 180 && re.test(t);
            }).length;
        }""")

    @staticmethod
    def _is_auth_page(url):
        low = (url or "").lower()
        return "accounts.google.com" in low or "/signin" in low or "servicelogin" in low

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
                    self.headless = False
                    if self.project:
                        self._save_state()
                    self._open_browser(headless=False, start_url=self.project or HOME)
                    self.message = "已打开可视 Chrome 窗口，请完成登录/确认后点击「绑定并切入后台无头模式」"
                elif cmd[0] == "bind":
                    automatic = bool(cmd[1]) if len(cmd) > 1 else True
                    want_headless = bool(cmd[2]) if len(cmd) > 2 else False
                    page = self._page()
                    url = page.url.split("?")[0].split("#")[0]
                    if not PROJECT.fullmatch(url):
                        self._disconnect_cdp()
                        raise RuntimeError("请先在浏览器中点击“新建项目”或点进一个具体项目（网址含 /project/），再点击绑定")
                    self.project = url
                    self.headless = want_headless
                    self.automatic = True if want_headless else automatic
                    body = page.locator("body").inner_text()
                    m = re.search(r"[\d,]+\s*(?:AI credits|credits|积分)", body, re.I)
                    self.credits = m.group() if m else "页面未展示"
                    self._save_state()
                    if self.headless:
                        self._close_browser()
                        self.message = "已绑定并切入后台无头静默模式，后续生成将全程后台运行"
                    else:
                        self.message = "已绑定，生成前请保持项目打开"
                elif cmd[0] == "headless":
                    enabled = bool(cmd[1]) if len(cmd) > 1 else True
                    if not self.project:
                        raise RuntimeError("请先打开可视窗口登录并绑定一个 Flow 项目")
                    self.headless = enabled
                    if enabled:
                        self.automatic = True
                        self._save_state()
                        self._close_browser()
                        self.message = "已切入后台无头静默模式，后续生成将全程后台运行"
                    else:
                        self._save_state()
                        self._open_browser(headless=False, start_url=self.project)
                        self.message = "已切回可视窗口模式"
            except Exception as exc:
                self.message = str(exc).splitlines()[0][:240]
                if cmd[0] == "run":
                    self.store.update_task(cmd[1], status="failed", error=self.message)
                err_low = str(exc).lower()
                if any(tok in err_low for tok in ("has been closed", "connection closed", "browser closed", "原浏览器已关闭")):
                    self._disconnect_cdp()
                    if not self.headless:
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
        headless = bool(self.headless)
        auto_submit = bool(automatic or headless)

        def report(progress, message):
            self.message = message
            self.store.update_task(tid, status="processing", progress=progress, stage=message)

        report(10, "正在后台静默准备 Google Flow 素材" if headless else "正在准备 Google Flow 素材")
        try:
            page = self._page(auto_headless=True, start_url=project)
        except TypeError:
            page = self._page()

        if self._is_auth_page(page.url):
            raise RuntimeError("Google Flow 登录已失效或需要验证，请到服务管理 → Google Flow 点击「打开可视窗口」重新登录后再切回无头模式")

        clean_url = page.url.split("?")[0].split("#")[0].rstrip("/")
        if clean_url != project.rstrip("/") and not clean_url.startswith(project.rstrip("/") + "/"):
            if headless and project.startswith(("http://", "https://")):
                page.goto(project, wait_until="domcontentloaded", timeout=30000)
                page.wait_for_timeout(1500)
                if self._is_auth_page(page.url):
                    raise RuntimeError("Google Flow 登录已失效或需要验证，请到服务管理 → Google Flow 点击「打开可视窗口」重新登录后再切回无头模式")
                clean_url = page.url.split("?")[0].split("#")[0].rstrip("/")
            if clean_url != project.rstrip("/") and not clean_url.startswith(project.rstrip("/") + "/"):
                raise RuntimeError("当前项目已改变，请返回绑定的 Flow 项目后重试")

        if not headless:
            page.bring_to_front()

        self._wait_for_dialog_clear(page, report=report, cancelled=self.cancelled, stopping=self.stopping, headless=headless)
        editor = page.locator('[contenteditable="true"]:visible, textarea:visible')
        if editor.count() == 0 and project.startswith(("http://", "https://")):
            wait_end = time.monotonic() + 25.0
            while time.monotonic() < wait_end and editor.count() == 0:
                if self._is_auth_page(page.url):
                    raise RuntimeError("Google Flow 登录已失效或需要验证，请到服务管理 → Google Flow 点击「打开可视窗口」重新登录后再切回无头模式")
                self._wait_for_dialog_clear(page, report=report, cancelled=self.cancelled, stopping=self.stopping, headless=headless)
                page.wait_for_timeout(500)
        if editor.count() != 1:
            raise RuntimeError("未找到唯一的 Flow 提示词输入框，请打开可视窗口确认项目状态")

        existing = editor.evaluate("e => (e.value || e.innerText || '').trim()")
        if existing:
            if auto_submit:
                self._clear_editor_draft(page, editor)
                existing = editor.evaluate("e => (e.value || e.innerText || '').trim()")
            if existing:
                raise RuntimeError("输入框已有草稿，请先保存或清空草稿")

        pre_upload_tiles = {t["key"] for t in self._video_tiles(page) if t.get("key")}
        if files:
            self._upload_files(page, files, report=report, cancelled=self.cancelled, stopping=self.stopping, headless=headless)
        self._wait_for_dialog_clear(page, report=report, cancelled=self.cancelled, stopping=self.stopping, headless=headless)
        editor.fill(prompt)
        desc = f"Omni Flash 1.2 · {opts['duration']}s · {opts['aspect_ratio']} · {opts['resolution']}"
        downloads = []
        dl_dir = tmp / "downloads"
        dl_dir.mkdir(exist_ok=True)
        cdp_session = None
        if headless or self.browser is not None:
            try:
                cdp_session = page.context.new_cdp_session(page)
                cdp_session.send(
                    "Browser.setDownloadBehavior",
                    {"behavior": "allow", "downloadPath": str(dl_dir), "eventsEnabled": True},
                )
            except Exception:
                try:
                    if cdp_session is not None:
                        cdp_session.send(
                            "Page.setDownloadBehavior",
                            {"behavior": "allow", "downloadPath": str(dl_dir)},
                        )
                except Exception:
                    pass

        def downloaded(item):
            if item.suggested_filename.lower().endswith(".mp4"):
                downloads.append(item)

        page.on("download", downloaded)
        try:
            submitted = False
            submitted_modern = False
            old_links = set(self._result_links(page, prompt))
            old_tiles = pre_upload_tiles | {t["key"] for t in self._video_tiles(page) if t.get("key")}
            old_approval_groups = page.locator('[role="radiogroup"].choice-container:visible, [role="radiogroup"]:visible').count()
            old_policy_fails = self._policy_failure_count(page)
            input_stems = {p.stem for p in files}
            submit_ts = time.monotonic()

            if auto_submit:
                # 优先适配新版 flow.google.com 提示框的生成按钮。
                modern_gen = page.locator(
                    'button.generate-icon-button:visible, '
                    'button[aria-label="开始生成"]:visible, '
                    'button[aria-label="Generate"]:visible'
                )
                if modern_gen.count() >= 1:
                    gen_deadline = time.monotonic() + 3.0
                    while time.monotonic() < gen_deadline and not modern_gen.first.is_enabled():
                        page.wait_for_timeout(150)
                    if modern_gen.first.is_enabled():
                        report(35, "已在后台提交 Google Flow 生成请求" if headless else "即将提交一次生成请求")
                        modern_gen.first.click()
                        submitted = True
                        submitted_modern = True

                if not submitted:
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
                            report(35, "即将提交一次生成请求")
                            generate.click()
                            submitted = True

            if headless and not submitted:
                raise RuntimeError("后台无头模式下未能定位到可用的生成按钮，请切回可视窗口检查页面状态")

            report(45, ("已在后台生成中，完成后自动下载成片" if (submitted and headless)
                        else ("已提交，等待成片自动下载" if submitted else "请在专用窗口核对素材、设置并生成，完成后下载 MP4")) + " · " + desc)
            end = time.monotonic() + 600
            next_scan = 0
            clicked_tiles = set()
            approved_credits = False
            saved_direct_mp4 = None
            while not downloads and saved_direct_mp4 is None:
                if page.is_closed():
                    if not headless:
                        self.project = ""
                    raise RuntimeError("Flow 窗口已关闭，请重新打开并绑定项目")
                if self.cancelled.is_set() or self.stopping.is_set():
                    raise RuntimeError("已停止本地等待，请在 Flow 查看已提交任务")
                if time.monotonic() > end:
                    raise RuntimeError("等待本次项目下载超时，请在 Flow 查看结果，勿重复提交")
                saved_direct_mp4 = self._find_saved_mp4(dl_dir)
                if saved_direct_mp4 is not None:
                    break
                if submitted and time.monotonic() >= next_scan:
                    next_scan = time.monotonic() + 2
                    if submitted_modern and self._policy_failure_count(page) > old_policy_fails:
                        raise RuntimeError("Google Flow 拒绝生成：此生成内容可能违反平台安全政策，请调整服装/提示词或切换 Muse Video 2.0")
                    if auto_submit and not approved_credits and self._approve_credit_prompt(page, min_groups=old_approval_groups):
                        approved_credits = True
                        report(55, ("已自动批准 Google Flow 点数确认，正在后台生成视频" if headless
                                    else "已自动批准点数确认，等待成片自动下载") + " · " + desc)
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
                    else:
                        tiles = self._video_tiles(page)
                        # 真实线上 Flow 刚提交后的前 12 秒内虚拟滚动可能懒加载历史视频卡片，先并入基线避免误下旧片。
                        if submitted_modern and project.startswith(("http://", "https://")) and (time.monotonic() - submit_ts) < 12.0:
                            for tile in tiles:
                                if tile.get("key"):
                                    old_tiles.add(tile["key"])
                            tiles = []
                        for tile in tiles:
                            key = tile.get("key") or ""
                            if not key or key in old_tiles or key in clicked_tiles:
                                continue
                            if tile.get("footer") and tile["footer"] in input_stems:
                                old_tiles.add(key)
                                continue
                            if tile.get("has_download") and tile.get("download_enabled"):
                                clicked_tiles.add(key)
                                report(80, "检测到新生成视频，正在后台自动下载")
                                try:
                                    ok_dl = self._trigger_tile_download(page, tile["idx"], opts["resolution"])
                                    if not ok_dl:
                                        clicked_tiles.discard(key)
                                except Exception:
                                    clicked_tiles.discard(key)
                                    continue
                                break
                page.wait_for_timeout(400)

            if not page.url.startswith(project.rstrip("/") + "/") and page.url.split("?")[0].rstrip("/") != project.rstrip("/"):
                raise RuntimeError("下载时项目已改变，拒绝接收")
            report(90, "校验本次下载")
            path = tmp / (tid + ".mp4")
            if saved_direct_mp4 is not None:
                time.sleep(0.4)
                shutil.copy2(saved_direct_mp4, path)
            else:
                try:
                    downloads[0].save_as(str(path))
                except Exception:
                    # 兼容 headless CDP 下直接落盘到 downloadPath 时的读取回退
                    dl_wait = time.monotonic() + 25.0
                    found = None
                    while time.monotonic() < dl_wait:
                        found = self._find_saved_mp4(dl_dir)
                        if found is not None:
                            break
                        page.wait_for_timeout(400)
                    if found is None:
                        raise
                    shutil.copy2(found, path)
            duration = verify_mp4(path)
            if not submitted_modern and abs(duration - opts["duration"]) > 0.65:
                raise RuntimeError("成片时长与任务不符，请核对下载内容")
            if any(p.suffix == ".mp4" and p.read_bytes() == path.read_bytes() for p in files):
                raise RuntimeError("下载的是输入素材，请选择生成结果")
            size = path.stat().st_size
            path.replace(Path(self.cfg.media_dir) / path.name)
            url = "/v1/media/" + path.name
            self.message = "成片已入库"
            self.store.update_task(tid, status="completed", progress=100, stage=self.message,
                                   url=url, video={"url": url}, result={"filename": path.name, "bytes": size, "url": url, "kind": "video"})
        finally:
            page.remove_listener("download", downloaded)
            if cdp_session is not None:
                try:
                    cdp_session.detach()
                except Exception:
                    pass

    def stop(self):
        self.stopping.set()
        if self.thread:
            self.thread.join(4)

