# -*- coding: utf-8 -*-
"""独立自包含抖音无水印链接解析与下载模块（参考 Zhalstar/astrbot_plugin_parser）。"""

from __future__ import annotations

import json
import re
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

SHARE_BASE_URL = "https://www.iesdouyin.com"
TTWID_REGISTER_URL = "https://ttwid.bytedance.com/ttwid/union/register/"
PLAY_RATIOS = ("1080p", "720p", "540p", "360p")

IOS_UA = (
    "Mozilla/5.0 (iPhone; CPU iPhone OS 16_6 like Mac OS X) "
    "AppleWebKit/605.1.15 (KHTML, like Gecko) Version/16.6 Mobile/15E148 Safari/604.1 Edg/132.0.0.0"
)

VIDEO_DOMAINS = (
    "douyinvod.com",
    "douyin.com",
    "douyinstatic.com",
    "iesdouyin.com",
    "snssdk.com",
)

DOUYIN_LINK_FIND_RE = re.compile(
    r"https?://(?:(?:v|jx|www|m|jingxuan)\.)?(?:douyin|iesdouyin)\.com/[A-Za-z0-9\-._~:/?#\[\]@!$&'()*+,;=%]+",
    re.I,
)
SHORT_LINK_RE = re.compile(r"(?:https?://)?(?P<host>(?:v|jx)\.douyin\.com)/(?P<code>[a-zA-Z0-9_\-]+)")
DIRECT_WORK_RES = (
    re.compile(r"iesdouyin\.com/share/(?P<ty>slides|video|note)/(?P<vid>\d+)"),
    re.compile(r"m\.douyin\.com/share/(?P<ty>slides|video|note)/(?P<vid>\d+)"),
    re.compile(r"jingxuan\.douyin\.com/m/(?P<ty>slides|video|note)/(?P<vid>\d+)"),
    re.compile(r"douyin\.com/(?P<ty>video|note)/(?P<vid>\d+)"),
    re.compile(r"(?:modal_id|aweme_id)[=:/\s]+(?P<vid>\d{10,})"),
    re.compile(r"aweme/(?P<vid>\d{10,})"),
)
ROUTER_DATA_RE = re.compile(r"window\._ROUTER_DATA\s*=\s*(.*?)</script>", re.DOTALL)


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def _opener(proxy: str = "", allow_redirects: bool = True) -> urllib.request.OpenerDirector:
    handlers: list[urllib.request.BaseHandler] = [
        urllib.request.ProxyHandler({"http": proxy, "https": proxy} if proxy else {})
    ]
    if not allow_redirects:
        handlers.append(_NoRedirect())
    return urllib.request.build_opener(*handlers)


def extract_douyin_links(text: str) -> list[str]:
    """从任意分享文案或聊天记录中批量提取去重后的抖音链接。"""
    deduped: list[str] = []
    for raw in DOUYIN_LINK_FIND_RE.findall(text or ""):
        clean = raw.rstrip(".,;:!?/）)】]`'\"")
        if clean and clean not in deduped:
            deduped.append(clean)
    return deduped


def _parse_like_token(text: str) -> int | None:
    """从表格列或文本中解析类似 12.5万 / 8.3w / 65000 的点赞数。"""
    m = re.search(r"(\d+(?:\.\d+)?)\s*(万|w|W)", text)
    if m:
        return int(float(m.group(1)) * 10000)
    m2 = re.search(r"(?:点赞|赞|likes?)\s*[:：]?\s*(\d{3,})", text, re.I)
    if m2:
        return int(m2.group(1))
    return None


def parse_markdown_candidates(md_text: str) -> list[dict]:
    """智能解析 Muse 生成的爆款 Markdown (.md) 文档。

    支持：
    1. Markdown 表格行（自动提取同行标题、作者、点赞数、爆点备注与抖音链接）；
    2. Markdown 链接语法 `[标题](https://v.douyin.com/...)` 与列表项；
    3. 按二级/三级标题分段（`### 标题` 下附抖音链接）；
    4. 任意散落裸链兜底提取并按链接去重。
    """
    results: list[dict] = []
    seen_urls: set[str] = set()
    current_heading = ""

    for raw_line in (md_text or "").splitlines():
        line = raw_line.strip()
        if not line:
            continue

        # 记录最近的 Markdown 标题作为上下文兜底标题
        hm = re.match(r"^#{1,6}\s+(.+)$", line)
        if hm:
            current_heading = re.sub(r"[*`]+", "", hm.group(1)).strip()
            continue

        links = extract_douyin_links(line)
        if not links:
            continue

        # 提取 [标题](url) 里的显式锚文本
        md_link_titles = {}
        for am in re.finditer(r"\[([^\]]+)\]\((https?://[^)\s]+)\)", line):
            lbl = am.group(1).strip()
            href = am.group(2).rstrip(".,;:!?/）)】]`'\"")
            if lbl and not lbl.lower().startswith("http"):
                md_link_titles[href] = lbl

        likes = _parse_like_token(line)
        title_guess = ""

        # Markdown 表格行：| 编号 | 标题/爆点 | 链接 | 点赞 | ... |
        if "|" in line:
            cells = [re.sub(r"[*`]+", "", c).strip() for c in line.strip("|").split("|")]
            text_cells = [
                c
                for c in cells
                if c
                and not re.fullmatch(r"[-:\s]+", c)
                and not re.fullmatch(r"\d+", c)
                and not DOUYIN_LINK_FIND_RE.search(c)
                and len(c) >= 2
            ]
            if text_cells:
                title_guess = " · ".join(text_cells[:2])[:120]
        else:
            # 普通列表项或正文行：剔除 URL 与列表前缀后保留剩余文字作为标题
            cleaned = DOUYIN_LINK_FIND_RE.sub("", line)
            cleaned = re.sub(r"\[[^\]]*\]\(\s*\)", "", cleaned)
            cleaned = re.sub(r"^[-*+>\d.\s、)）]+", "", cleaned)
            cleaned = re.sub(r"[*`()（）【】]+", " ", cleaned)
            cleaned = re.sub(r"\s+", " ", cleaned).strip(" :：|-—")
            if len(cleaned) >= 2:
                title_guess = cleaned[:120]

        for lk in links:
            if lk in seen_urls:
                continue
            seen_urls.add(lk)
            final_title = md_link_titles.get(lk) or title_guess or current_heading or lk
            results.append(
                {
                    "url": lk,
                    "title": final_title,
                    "likes": likes,
                    "raw_input": line[:240],
                }
            )

    return results


def _is_trusted_video_url(url: str) -> bool:
    p = urllib.parse.urlparse(url)
    host = (p.hostname or "").lower()
    return p.scheme in ("http", "https") and any(host == d or host.endswith("." + d) for d in VIDEO_DOMAINS)


def _extract_target(raw_text: str) -> tuple[str, str, str]:
    text = raw_text.strip()
    for pat in DIRECT_WORK_RES:
        m = pat.search(text)
        if m:
            return ("direct", m.groupdict().get("ty") or "video", m.group("vid"))
    sm = SHORT_LINK_RE.search(text)
    if sm:
        return ("short", "", f"https://{sm.group('host')}/{sm.group('code')}")
    raise ValueError(f"未能识别有效抖音链接: {text[:100]}")


def _collect_cookies(headers, jar: dict[str, str]) -> None:
    for line in headers.get_all("Set-Cookie") or []:
        pair = line.split(";", 1)[0].strip()
        if "=" in pair:
            k, v = pair.split("=", 1)
            jar[k.strip()] = v.strip()


def _register_ttwid(cookies: dict[str, str], proxy: str = "") -> None:
    if cookies.get("ttwid"):
        return
    opener = _opener(proxy=proxy, allow_redirects=False)
    payload = json.dumps(
        {
            "region": "cn",
            "aid": 1768,
            "needFid": False,
            "service": "www.iesdouyin.com",
            "union": True,
            "fid": "",
        }
    ).encode("utf-8")
    req = urllib.request.Request(
        TTWID_REGISTER_URL,
        data=payload,
        headers={"User-Agent": IOS_UA, "Content-Type": "application/json", "Referer": f"{SHARE_BASE_URL}/"},
        method="POST",
    )
    try:
        with opener.open(req, timeout=15) as resp:
            _collect_cookies(resp.headers, cookies)
            body = json.loads(resp.read().decode("utf-8", errors="replace"))
        cb = body.get("redirect_url") if isinstance(body, dict) else ""
        if cb:
            try:
                with opener.open(
                    urllib.request.Request(cb, headers={"User-Agent": IOS_UA, "Referer": f"{SHARE_BASE_URL}/"}),
                    timeout=15,
                ) as cb_resp:
                    _collect_cookies(cb_resp.headers, cookies)
            except urllib.error.HTTPError as exc:
                _collect_cookies(exc.headers, cookies)
    except Exception:  # noqa: BLE001
        pass


def _resolve_short(short_url: str, cookies: dict[str, str], proxy: str = "") -> tuple[str, str]:
    opener = _opener(proxy=proxy, allow_redirects=False)
    cur = short_url
    for _ in range(5):
        req = urllib.request.Request(cur, headers={"User-Agent": IOS_UA})
        loc = ""
        try:
            with opener.open(req, timeout=15) as resp:
                _collect_cookies(resp.headers, cookies)
                loc = resp.headers.get("Location") or ""
        except urllib.error.HTTPError as exc:
            _collect_cookies(exc.headers, cookies)
            if exc.code in (301, 302, 303, 307, 308):
                loc = exc.headers.get("Location") or ""
            else:
                raise RuntimeError(f"短链展开失败 HTTP {exc.code}") from exc
        if not loc:
            break
        cur = urllib.parse.urljoin(cur, loc)
        kind, ty, val = _extract_target(cur)
        if kind == "direct":
            return ty, val
    raise RuntimeError(f"无法解析短链作品 ID: {cur}")


def _extract_size(headers) -> int:
    cr = headers.get("Content-Range") or ""
    m = re.search(r"/(\d+)\s*$", cr)
    if m:
        return int(m.group(1))
    cl = headers.get("Content-Length") or ""
    return int(cl) if cl.isdigit() else 0


def _probe_best_url(play_token: str, referer: str, proxy: str = "") -> str:
    opener = _opener(proxy=proxy, allow_redirects=True)
    best_url, best_size = "", 0
    for ratio in PLAY_RATIOS:
        req = urllib.request.Request(
            f"https://aweme.snssdk.com/aweme/v1/play/?video_id={play_token}&ratio={ratio}",
            headers={"User-Agent": IOS_UA, "Referer": referer, "Range": "bytes=0-1"},
        )
        try:
            with opener.open(req, timeout=15) as resp:
                sz = _extract_size(resp.headers)
                final_url = resp.geturl()
                if sz > best_size and _is_trusted_video_url(final_url):
                    best_size, best_url = sz, final_url
        except Exception:  # noqa: BLE001
            continue
    return best_url


def parse_and_download_douyin(raw_url: str, output_dir: Path, proxy: str = "") -> dict:
    """解析抖音链接并下载最高清无水印 MP4 到 output_dir，返回作品元数据与本地路径。"""
    cookies: dict[str, str] = {}
    kind, ty, val = _extract_target(raw_url)
    if kind == "short":
        ty, vid = _resolve_short(val, cookies, proxy=proxy)
    else:
        vid = val

    _register_ttwid(cookies, proxy=proxy)
    share_url = f"{SHARE_BASE_URL}/share/{ty}/{vid}/"
    headers = {"User-Agent": IOS_UA, "Referer": f"{SHARE_BASE_URL}/"}
    if cookies:
        headers["Cookie"] = "; ".join(f"{k}={v}" for k, v in cookies.items())

    with _opener(proxy=proxy, allow_redirects=True).open(
        urllib.request.Request(share_url, headers=headers), timeout=20
    ) as resp:
        html = resp.read().decode("utf-8", errors="replace")

    m = ROUTER_DATA_RE.search(html)
    if not m or not m.group(1):
        raise RuntimeError("分享页未包含 window._ROUTER_DATA，可能作品已删除或限流")
    raw_json = m.group(1).strip().rstrip(";")
    router = json.loads(raw_json)
    loader = router.get("loaderData") or {}
    page = loader.get("video_(id)/page") or loader.get("note_(id)/page")
    if not isinstance(page, dict):
        page = next((v for v in loader.values() if isinstance(v, dict) and "videoInfoRes" in v), None)
    items = ((page or {}).get("videoInfoRes") or {}).get("item_list") or []
    if not items:
        raise RuntimeError("作品详情为空，可能已下架或私密")

    item = items[0]
    if item.get("images"):
        raise RuntimeError("该链接为抖音图文图集，非跳舞视频")

    aweme_id = str(item.get("aweme_id") or vid)
    video_obj = item.get("video") or {}
    play_addr = video_obj.get("play_addr") or {}
    url_list = [u for u in (play_addr.get("url_list") or []) if isinstance(u, str) and u]
    play_token = play_addr.get("uri") or ""
    if not play_token:
        for u in url_list:
            qs = urllib.parse.parse_qs(urllib.parse.urlparse(u).query)
            if qs.get("video_id"):
                play_token = qs["video_id"][0]
                break

    candidates: list[str] = []
    if play_token:
        probed = _probe_best_url(play_token, share_url, proxy=proxy)
        if probed:
            candidates.append(probed)
    for u in url_list:
        cleaned = u.replace("/playwm/", "/play/").replace("playwm", "play")
        if cleaned.startswith("http://"):
            cleaned = "https://" + cleaned[7:]
        if _is_trusted_video_url(cleaned) and cleaned not in candidates:
            candidates.append(cleaned)
    if not candidates:
        raise RuntimeError("未能提取有效无水印视频直链")

    output_dir.mkdir(parents=True, exist_ok=True)
    video_path = output_dir / f"douyin_{aweme_id}.mp4"
    last_err: Exception | None = None
    downloaded = 0
    for url in candidates:
        try:
            req = urllib.request.Request(url, headers={"User-Agent": IOS_UA, "Referer": share_url})
            total = 0
            head = b""
            with _opener(proxy=proxy, allow_redirects=True).open(req, timeout=120) as resp, video_path.open("wb") as fh:
                while True:
                    chunk = resp.read(1 << 16)
                    if not chunk:
                        break
                    if not head:
                        head = chunk[:32]
                    fh.write(chunk)
                    total += len(chunk)
            if total < 10_000 or b"ftyp" not in head:
                video_path.unlink(missing_ok=True)
                raise RuntimeError("响应体非有效 MP4 文件")
            downloaded = total
            break
        except Exception as exc:  # noqa: BLE001
            last_err = exc
    if downloaded <= 0:
        raise RuntimeError(f"无水印视频下载失败: {last_err}")

    stats = item.get("statistics") or {}
    hashtags = [
        r["hashtag_name"]
        for r in (item.get("text_extra") or [])
        if isinstance(r, dict) and isinstance(r.get("hashtag_name"), str) and r["hashtag_name"]
    ]
    return {
        "aweme_id": aweme_id,
        "author": str((item.get("author") or {}).get("nickname") or "抖音作者"),
        "desc": str(item.get("desc") or "").strip(),
        "hashtags": hashtags,
        "likes": stats.get("digg_count"),
        "duration": round(int(video_obj.get("duration") or 0) / 1000.0, 2),
        "canonical_url": f"https://www.douyin.com/video/{aweme_id}",
        "local_video": str(video_path),
        "downloaded_bytes": downloaded,
    }
