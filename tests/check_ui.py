"""仅访问本机启动器生成的地址，检查管理页面、工作流与模型接口。"""
from pathlib import Path
import sys
from urllib.parse import urlsplit
import urllib.error
from unittest.mock import patch
from playwright.sync_api import sync_playwright
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import launch


def inspect(admin, work):
    base = admin.split("/#")[0]
    assert launch.request(work+"/api/muse/status")["ok"]
    assert launch.request(work+"/api/settings")["managed"]
    for path in ("/v1/models", "/admin/flow"):
        try:
            launch.request(base+path)
        except urllib.error.HTTPError as e:
            assert e.code == 401
        else:
            raise AssertionError("匿名请求未被拒绝")
    with sync_playwright() as pw:
        import shutil
        exe = next((p for p in [r"C:\Program Files\Google\Chrome\Application\chrome.exe",
            "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
            shutil.which("google-chrome"), shutil.which("chromium")] if p and Path(p).exists()),None)
        browser = pw.chromium.launch(executable_path=exe, headless=True)
        ctx = browser.new_context(viewport={"width":1500,"height":900})
        ctx.route("**/*",lambda r:r.continue_() if urlsplit(r.request.url).hostname=="127.0.0.1" else r.abort())
        errors = []
        page = ctx.new_page()
        page.on("pageerror",lambda e:errors.append(str(e)))
        page.set_default_timeout(20000)
        page.goto(admin, wait_until="domcontentloaded")
        assert not errors, errors
        page.wait_for_function("localStorage.getItem('museflow_local_key') !== null")
        page.wait_for_load_state("load")
        page.locator('button[data-t="flow"]').click()
        page.locator('#flowState').get_by_text("未绑定项目",exact=False).wait_for(timeout=12000)
        page.locator("#pSvc.on").wait_for()
        assert page.locator('#tab-flow a').get_attribute("href") == work + "/"
        page.goto(work,wait_until="domcontentloaded")
        page.locator('a[href="/api/service-admin"]').wait_for()
        picker = page.get_by_label("视频模型",exact=False).first
        picker.select_option("gemini-omni-1.2-flash")
        page.get_by_label("生成分辨率",exact=False).select_option("360p")
        page.get_by_text("极速表单",exact=True).first.click()
        assert picker.input_value() == "gemini-omni-1.2-flash"
        assert page.get_by_label("生成分辨率",exact=False).input_value() == "360p"
        assert page.request.get(work+"/api/service-admin",max_redirects=0).headers["location"] == base + "/"
        page.wait_for_timeout(1200)
        print("当前页面模型控件",page.locator('option[value="gemini-omni-1.2-flash"]').count())
        assert not errors, errors
        browser.close()
    print("双服务页面和鉴权检查通过")


if __name__ == "__main__":
    links = []
    def open_page(url):
        links.append(url)
        if len(links) == 2:
            inspect(*links)
            raise KeyboardInterrupt
    try:
        with patch.object(launch.webbrowser, "open", open_page):
            launch.main()
    except KeyboardInterrupt:
        if len(links) != 2:
            raise

