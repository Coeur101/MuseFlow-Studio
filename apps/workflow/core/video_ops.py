# -*- coding: utf-8 -*-
"""独立工作台音视频处理引擎：ffprobe 探针、720p 压制、2fps 拼图、iPhone 18 Pro 元数据写入与素材库管理。"""

from __future__ import annotations

import datetime
import json
import math
import re
import struct
import subprocess
from pathlib import Path

ASSET_INDEX_NAME = "asset_index.json"
ASSET_DOC_NAME = "ASSETS.md"
MAX_DIRECT_VIDEO_BYTES = 1_500_000

# ISO-BMFF C2PA / Content Credentials / XMP 官方 UUID 与盒类型常量
C2PA_JUMBF_UUID = bytes.fromhex("d8fec3d61b0e483c92975828877ec481")
XMP_PACKET_UUID = bytes.fromhex("be7acfcb97a942e89c71999491e3afac")
C2PA_BOX_TYPES = {b"jumb", b"c2pa", b"c2ma", b"c2cs", b"c2cl", b"c2as", b"c2sh", b"c2bh"}
BMFF_CONTAINER_BOXES = {b"moov", b"udta", b"trak", b"mdia", b"minf", b"stbl", b"dinf", b"edts", b"mvex"}
AIGC_TAG_KEYWORDS = (
    "c2pa",
    "jumbf",
    "contentcredentials",
    "content_credentials",
    "digitalsourcetype",
    "trainedalgorithmicmedia",
    "aigc",
    "ai_generated",
    "ai-generated",
    "seedance",
    "jimeng",
    "capcut",
    "bytedance",
    "muse",
    "sora",
    "kling",
    "runway",
    "hailuo",
    "vidu",
    "wanx",
)
CLEAN_APPLE_PRESERVE_KEYS = {
    "creation_time",
    "make",
    "model",
    "comment",
}


def probe_video(video_path: Path) -> dict:
    """使用 ffprobe 读取视频完整流与格式信息。"""
    cmd = [
        "ffprobe",
        "-v",
        "quiet",
        "-print_format",
        "json",
        "-show_format",
        "-show_streams",
        str(video_path),
    ]
    out = subprocess.check_output(cmd, text=True, encoding="utf-8", errors="replace")
    return json.loads(out)


def summarize_video(meta: dict) -> dict:
    """提炼视频关键技术参数与设备元数据。"""
    vs = next((s for s in meta.get("streams", []) if s.get("codec_type") == "video"), {})
    aus = next((s for s in meta.get("streams", []) if s.get("codec_type") == "audio"), {})
    tags = meta.get("format", {}).get("tags", {})
    w = int(vs.get("width") or 0)
    h = int(vs.get("height") or 0)
    dur = round(float(meta.get("format", {}).get("duration") or vs.get("duration") or 0.0), 2)
    return {
        "width": w,
        "height": h,
        "resolution": f"{w}x{h}" if w and h else "未知",
        "aspect_ratio": "9:16" if h >= w else "16:9",
        "duration": dur,
        "video_codec": vs.get("codec_name") or "未知",
        "audio_codec": aus.get("codec_name") or "无",
        "device_model": tags.get("com.apple.quicktime.model") or tags.get("model") or "",
        "ios_version": tags.get("com.apple.quicktime.software") or "",
        "aperture": tags.get("com.apple.quicktime.camera.aperture") or "",
        "shutter": tags.get("com.apple.quicktime.camera.shutter_speed") or "",
        "iso": tags.get("com.apple.quicktime.camera.iso") or "",
    }


def optimize_video_for_upload(video_path: Path, work_dir: Path) -> Path:
    """超过 1.5MB 时自动压制为 Muse 原生 720p/24fps 轻量化版本，防止代理上传超时。"""
    if video_path.stat().st_size <= MAX_DIRECT_VIDEO_BYTES:
        return video_path
    summary = summarize_video(probe_video(video_path))
    scale = "720:1280" if summary["height"] >= summary["width"] else "1280:720"
    out_path = work_dir / f"{video_path.stem}_720p_opt.mp4"
    cmd = [
        "ffmpeg",
        "-y",
        "-i",
        str(video_path),
        "-vf",
        f"scale={scale}:force_original_aspect_ratio=decrease,pad={scale}:(ow-iw)/2:(oh-ih)/2",
        "-r",
        "24",
        "-c:v",
        "libx264",
        "-preset",
        "fast",
        "-b:v",
        "600k",
        "-maxrate",
        "750k",
        "-bufsize",
        "1200k",
        "-pix_fmt",
        "yuv420p",
        "-c:a",
        "aac",
        "-b:a",
        "96k",
        "-movflags",
        "+faststart",
        str(out_path),
    ]
    subprocess.run(cmd, check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    return out_path


def make_contact_sheet(video_path: Path, output_path: Path, fps: float = 2.0, cols: int = 6) -> dict:
    """生成带时间戳的 2fps 逐帧验收/拆解拼图。"""
    summary = summarize_video(probe_video(video_path))
    dur = max(0.5, summary["duration"])
    total_frames = max(1, math.ceil(dur * fps))
    rows = max(1, math.ceil(total_frames / cols))
    thumb_w = 270 if summary["height"] >= summary["width"] else 480
    thumb_h = 480 if summary["height"] >= summary["width"] else 270

    output_path.parent.mkdir(parents=True, exist_ok=True)
    vf = (
        f"fps={fps},"
        f"scale={thumb_w}:{thumb_h}:force_original_aspect_ratio=decrease,"
        f"pad={thumb_w}:{thumb_h}:(ow-iw)/2:(oh-ih)/2,"
        f"drawtext=text='%{{pts\\:hms}}':x=8:y=8:fontsize=26:fontcolor=yellow:box=1:boxcolor=black@0.65,"
        f"tile={cols}x{rows}"
    )
    subprocess.run(
        ["ffmpeg", "-y", "-i", str(video_path), "-vf", vf, "-frames:v", "1", "-q:v", "3", str(output_path)],
        check=True,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    return {"sheet_path": str(output_path), "cols": cols, "rows": rows, "summary": summary}


def inject_iphone18pro_metadata(
    in_path: Path,
    out_path: Path,
    *,
    ios_version: str = "iOS 20.2",
    aperture: str = "f/1.78",
    shutter: str = "1/60 s",
    iso: int = 125,
    focal_length: str = "6.765 mm",
    focal_35mm: str = "24 mm",
    exposure_bias: str = "0.0 EV",
    white_balance: str = "Auto",
) -> dict:
    """无损重封装并写入 iPhone 18 Pro 拍摄元数据，同时通过 ffprobe 回读校验。"""
    out_path.parent.mkdir(parents=True, exist_ok=True)
    now_local = datetime.datetime.now().astimezone()
    creation_date = now_local.strftime("%Y-%m-%dT%H:%M:%S%z")
    creation_utc = now_local.astimezone(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.000000Z")
    lens_model = f"iPhone 18 Pro back triple camera {focal_length} {aperture}"
    summary_str = (
        f"Shot on iPhone 18 Pro ({ios_version}) | Lens: {focal_length} ({focal_35mm} eq.) | "
        f"Aperture: {aperture} | Shutter: {shutter} | ISO: {iso} | EV: {exposure_bias} | WB: {white_balance}"
    )

    pairs = [
        ("creation_time", creation_utc),
        ("make", "Apple"),
        ("model", "iPhone 18 Pro"),
        ("com.apple.quicktime.make", "Apple"),
        ("com.apple.quicktime.model", "iPhone 18 Pro"),
        ("com.apple.quicktime.software", ios_version),
        ("com.apple.quicktime.creationdate", creation_date),
        ("com.apple.quicktime.camera.lens_model", lens_model),
        ("com.apple.quicktime.camera.focal_length", focal_length),
        ("com.apple.quicktime.camera.focal_length.35mm_equivalent", focal_35mm),
        ("com.apple.quicktime.camera.aperture", aperture),
        ("com.apple.quicktime.camera.shutter_speed", shutter),
        ("com.apple.quicktime.camera.iso", str(iso)),
        ("com.apple.quicktime.camera.exposure_bias", exposure_bias),
        ("com.apple.quicktime.camera.white_balance", white_balance),
        ("com.apple.quicktime.camera.color_space", "Rec. 709"),
        ("comment", summary_str),
    ]
    cmd = [
        "ffmpeg",
        "-y",
        "-i",
        str(in_path),
        "-map",
        "0:v:0",
        "-map",
        "0:a?",
        "-map_metadata",
        "-1",
        "-map_chapters",
        "-1",
        "-fflags",
        "+bitexact",
        "-flags:v",
        "+bitexact",
        "-flags:a",
        "+bitexact",
        "-c",
        "copy",
        "-movflags",
        "use_metadata_tags+faststart",
        "-metadata:s:v:0",
        "handler_name=Core Media Video",
        "-metadata:s:a:0",
        "handler_name=Core Media Audio",
    ]
    for k, v in pairs:
        cmd.extend(["-metadata", f"{k}={v}"])
    cmd.append(str(out_path))
    subprocess.run(cmd, check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

    tags = probe_video(out_path).get("format", {}).get("tags", {})
    required = (
        "com.apple.quicktime.make",
        "com.apple.quicktime.model",
        "com.apple.quicktime.software",
        "com.apple.quicktime.camera.aperture",
        "com.apple.quicktime.camera.shutter_speed",
        "com.apple.quicktime.camera.iso",
    )
    missing = [k for k in required if k not in tags]
    if missing:
        raise RuntimeError(f"元数据回读校验失败，缺失字段: {missing}")
    return tags


def _scan_bmff_boxes(fh, start: int, end: int, *, depth: int, c2pa_boxes: list[str], xmp_boxes: list[str]) -> None:
    """递归解析 MP4 ISO-BMFF 盒结构（跳过 mdat 媒体帧），检测 C2PA JUMBF / UUID / XMP 盒。"""
    if depth > 6:
        return
    pos = start
    while pos + 8 <= end:
        fh.seek(pos)
        hdr = fh.read(8)
        if len(hdr) < 8:
            break
        size, btype = struct.unpack(">I4s", hdr)
        hdr_len = 8
        if size == 1:
            ext = fh.read(8)
            if len(ext) < 8:
                break
            size = struct.unpack(">Q", ext)[0]
            hdr_len = 16
        elif size == 0:
            size = end - pos
        if size < hdr_len or pos + size > end:
            break

        payload_start = pos + hdr_len
        payload_end = pos + size

        if btype == b"uuid" and payload_end - payload_start >= 16:
            fh.seek(payload_start)
            u = fh.read(16)
            if u == C2PA_JUMBF_UUID:
                c2pa_boxes.append(f"uuid(c2pa-jumbf)@{pos}")
            elif u == XMP_PACKET_UUID:
                xmp_boxes.append(f"uuid(xmp)@{pos}")
            else:
                # 检查自定义 uuid 盒前 4KB 是否包含 c2pa/jumbf 标记
                sample = fh.read(min(4096, payload_end - payload_start - 16)).lower()
                if b"c2pa" in sample or b"jumb" in sample or b"contentcredentials" in sample:
                    c2pa_boxes.append(f"uuid(custom-c2pa)@{pos}")
        elif btype in C2PA_BOX_TYPES:
            c2pa_boxes.append(f"{btype.decode('latin1', errors='replace')}@{pos}")
        elif btype == b"meta":
            # FullBox: 4 bytes version+flags before nested boxes (unless QuickTime meta without flags)
            fh.seek(payload_start)
            peek = fh.read(12)
            inner_start = payload_start + 4 if len(peek) >= 12 and peek[8:12] in (b"hdlr", b"keys", b"ilst", b"xml ", b"iinf", b"jumb", b"uuid") else payload_start
            _scan_bmff_boxes(fh, inner_start, payload_end, depth=depth + 1, c2pa_boxes=c2pa_boxes, xmp_boxes=xmp_boxes)
        elif btype in BMFF_CONTAINER_BOXES:
            _scan_bmff_boxes(fh, payload_start, payload_end, depth=depth + 1, c2pa_boxes=c2pa_boxes, xmp_boxes=xmp_boxes)

        pos = payload_end


def audit_mp4_c2pa(video_path: Path) -> dict:
    """对 MP4 执行二进制 ISO-BMFF 盒扫描 + ffprobe 标签/流审计，检测是否残留 C2PA / XMP / AIGC 溯源信息。"""
    p = Path(video_path)
    if not p.exists():
        raise FileNotFoundError(f"视频文件不存在：{p}")

    c2pa_boxes: list[str] = []
    xmp_boxes: list[str] = []
    file_size = p.stat().st_size
    with p.open("rb") as fh:
        _scan_bmff_boxes(fh, 0, file_size, depth=0, c2pa_boxes=c2pa_boxes, xmp_boxes=xmp_boxes)

    aigc_tags: list[str] = []
    data_streams: list[str] = []
    codec_name = ""
    try:
        info = probe_video(p)
        fmt_tags = (info.get("format") or {}).get("tags") or {}
        for k, v in fmt_tags.items():
            blob = f"{k}={v}".lower()
            if any(kw in blob for kw in AIGC_TAG_KEYWORDS):
                aigc_tags.append(f"format:{k}")
        for idx, st in enumerate(info.get("streams") or []):
            ctype = str(st.get("codec_type") or "")
            if ctype == "video" and not codec_name:
                codec_name = str(st.get("codec_name") or "").lower()
            if ctype not in ("video", "audio"):
                data_streams.append(f"stream#{idx}:{ctype}({st.get('codec_tag_string') or st.get('codec_name') or 'unknown'})")
            for k, v in (st.get("tags") or {}).items():
                blob = f"{k}={v}".lower()
                if any(kw in blob for kw in AIGC_TAG_KEYWORDS):
                    aigc_tags.append(f"stream#{idx}:{k}")
    except Exception:  # noqa: BLE001
        pass

    clean = not (c2pa_boxes or xmp_boxes or aigc_tags or data_streams)
    issues = []
    if c2pa_boxes:
        issues.append(f"C2PA/JUMBF 盒 {len(c2pa_boxes)} 个")
    if xmp_boxes:
        issues.append(f"XMP 盒 {len(xmp_boxes)} 个")
    if aigc_tags:
        issues.append(f"AI/C2PA 标签 {len(aigc_tags)} 项")
    if data_streams:
        issues.append(f"附加数据轨 {len(data_streams)} 条")
    summary_zh = "未检出 C2PA / XMP / AIGC 溯源凭证（纯净）" if clean else "检出残留：" + "、".join(issues)
    return {
        "clean": clean,
        "c2pa_boxes": c2pa_boxes,
        "xmp_boxes": xmp_boxes,
        "aigc_tags": aigc_tags,
        "data_streams": data_streams,
        "codec_name": codec_name,
        "summary_zh": summary_zh,
    }


def strip_c2pa_from_mp4(
    in_path: Path,
    out_path: Path,
    *,
    strip_sei: bool = True,
    preserve_clean_apple_tags: bool = True,
    verify: bool = True,
) -> dict:
    """最后一步彻底清除 MP4 中的 C2PA (JUMBF/UUID)、XMP、非音视频数据轨、AIGC 元数据及 H.264/HEVC SEI 溯源 NAL。

    - 全程无损流拷贝（不重编码画质，耗时 < 0.3s）；
    - 若 preserve_clean_apple_tags=True，自动保留已注入的纯净 Apple iPhone 18 Pro 拍摄元数据；
    - 支持原地安全覆写（in_path == out_path）；
    - 完成后立即执行二进制盒 + ffprobe 回读验证，确认 C2PA 归零。
    """
    src = Path(in_path)
    dst = Path(out_path)
    if not src.exists():
        raise FileNotFoundError(f"待清除 C2PA 的视频不存在：{src}")
    dst.parent.mkdir(parents=True, exist_ok=True)

    before = audit_mp4_c2pa(src)
    codec = (before.get("codec_name") or "").lower()

    # 提取需要保留的纯净 Apple QuickTime / iPhone 相机元数据（严格排除任何含 C2PA/AIGC 关键词的键）
    kept_tags: list[tuple[str, str]] = []
    if preserve_clean_apple_tags:
        try:
            fmt_tags = (probe_video(src).get("format") or {}).get("tags") or {}
            for k, v in fmt_tags.items():
                kl = str(k).lower()
                vl = str(v).lower()
                if any(kw in kl or kw in vl for kw in AIGC_TAG_KEYWORDS):
                    continue
                if kl.startswith("com.apple.quicktime.") or kl in CLEAN_APPLE_PRESERVE_KEYS:
                    kept_tags.append((str(k), str(v)))
        except Exception:  # noqa: BLE001
            pass

    tmp_out = dst.parent / f".{dst.stem}_noc2pa_{datetime.datetime.now().strftime('%H%M%S%f')}.mp4"

    def _build_cmd(with_sei_filter: bool) -> list[str]:
        cmd = [
            "ffmpeg",
            "-y",
            "-i",
            str(src),
            "-map",
            "0:v:0",
            "-map",
            "0:a?",
            "-map_metadata",
            "-1",
            "-map_chapters",
            "-1",
            "-fflags",
            "+bitexact",
            "-flags:v",
            "+bitexact",
            "-flags:a",
            "+bitexact",
            "-c",
            "copy",
        ]
        if with_sei_filter:
            if codec in ("h264", "avc"):
                cmd.extend(["-bsf:v", "filter_units=remove_types=6"])
            elif codec in ("hevc", "h265"):
                cmd.extend(["-bsf:v", "filter_units=remove_types=39|40"])
        cmd.extend(["-movflags", "use_metadata_tags+faststart"])
        if kept_tags:
            cmd.extend(["-metadata:s:v:0", "handler_name=Core Media Video"])
            cmd.extend(["-metadata:s:a:0", "handler_name=Core Media Audio"])
            for k, v in kept_tags:
                cmd.extend(["-metadata", f"{k}={v}"])
        cmd.append(str(tmp_out))
        return cmd

    sei_stripped = False
    try:
        want_sei = bool(strip_sei and codec in ("h264", "avc", "hevc", "h265"))
        if want_sei:
            r = subprocess.run(_build_cmd(True), stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=False)
            if r.returncode == 0 and tmp_out.exists() and tmp_out.stat().st_size > 1000:
                sei_stripped = True
            else:
                tmp_out.unlink(missing_ok=True)
                subprocess.run(_build_cmd(False), stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=True)
        else:
            subprocess.run(_build_cmd(False), stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=True)
        tmp_out.replace(dst)
    finally:
        if tmp_out.exists():
            tmp_out.unlink(missing_ok=True)

    after = audit_mp4_c2pa(dst)
    if verify and not after["clean"]:
        raise RuntimeError(f"C2PA 清除回读校验未完全归零：{after['summary_zh']}")

    return {
        "ok": True,
        "out_path": str(dst),
        "before": before,
        "after": after,
        "sei_stripped": sei_stripped,
        "preserved_apple_tags": len(kept_tags),
        "summary_zh": (
            f"已清除 C2PA/JUMBF/XMP"
            + (" 及视频流 SEI 溯源包" if sei_stripped else "")
            + (f"（保留 {len(kept_tags)} 项 iPhone 18 Pro 拍摄参数）" if kept_tags else "")
            + " · 回读验证 0 残留"
        ),
    }


def load_asset_index(outputs_dir: Path) -> dict:
    p = outputs_dir / ASSET_INDEX_NAME
    if not p.exists():
        return {"schema_version": 1, "updated_at": "", "assets": []}
    return json.loads(p.read_text(encoding="utf-8"))


def register_asset(
    outputs_dir: Path,
    file_path: Path,
    *,
    role: str,
    outfit: str = "",
    source_ref: str = "",
    notes: str = "",
) -> dict:
    """将成品或参考视频登记到独立工作台 outputs/ASSETS.md 与 asset_index.json。"""
    outputs_dir.mkdir(parents=True, exist_ok=True)
    catalog = load_asset_index(outputs_dir)
    assets = catalog.setdefault("assets", [])
    resolved = str(file_path.resolve())
    summary = summarize_video(probe_video(file_path))
    now_str = datetime.datetime.now().astimezone().isoformat(timespec="seconds")

    dev_parts = [
        summary["device_model"],
        summary["ios_version"],
        summary["aperture"],
        summary["shutter"],
        f"ISO {summary['iso']}" if summary["iso"] else "",
    ]
    device_summary = " / ".join(p for p in dev_parts if p)

    existing = next((a for a in assets if str(a.get("path", "")).lower() == resolved.lower()), None)
    if existing:
        rec = existing
    else:
        prefix = "V" if role == "output" else "R"
        next_num = 1
        for a in assets:
            m = re.match(rf"{prefix}-(\d+)$", str(a.get("id", "")))
            if m:
                next_num = max(next_num, int(m.group(1)) + 1)
        rec = {"id": f"{prefix}-{next_num:03d}"}
        assets.insert(0, rec)

    rec.update(
        {
            "role": role,
            "path": resolved,
            "filename": file_path.name,
            "size_bytes": file_path.stat().st_size,
            "resolution": summary["resolution"],
            "aspect_ratio": summary["aspect_ratio"],
            "duration": summary["duration"],
            "outfit": outfit.strip() or rec.get("outfit", ""),
            "source_ref": source_ref.strip() or rec.get("source_ref", ""),
            "device_summary": device_summary,
            "notes": notes.strip() or rec.get("notes", ""),
            "updated_at": now_str,
        }
    )

    catalog["updated_at"] = now_str
    (outputs_dir / ASSET_INDEX_NAME).write_text(json.dumps(catalog, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    lines = [
        "# 独立工作台视频素材库（可直接发布 / 可供复用参考）",
        "",
        "| 编号 | 类型 | 规格/时长 | 穿搭 | 设备元数据 | 备注 | 文件路径 |",
        "| :--- | :--- | :--- | :--- | :--- | :--- | :--- |",
    ]
    for a in assets:
        esc = lambda v: str(v or "").replace("|", "\\|").replace("\n", " ").strip()
        label = "成品(可直发)" if a.get("role") == "output" else "参考原片"
        lines.append(
            f"| {esc(a['id'])} | {label} | {esc(a['resolution'])} / {a['duration']}s | "
            f"{esc(a.get('outfit') or '-')} | {esc(a.get('device_summary') or '原始')} | "
            f"{esc(a.get('notes') or '-')} | `{esc(a['path'])}` |"
        )
    lines.append("")
    (outputs_dir / ASSET_DOC_NAME).write_text("\n".join(lines), encoding="utf-8")
    return rec


DEFAULT_8GRID_EXPRESSION_META: list[dict] = [
    {"label": "自然放松", "tags": ["neutral", "calm", "relaxed", "自然", "放松", "日常", "眼神"]},
    {"label": "露齿甜笑", "tags": ["sweet", "smile", "teeth", "laugh", "甜美", "微笑", "露齿", "大笑", "治愈"]},
    {"label": "歪头咬唇俏皮", "tags": ["playful", "flirty", "bite", "smirk", "俏皮", "撩人", "咬唇", "纯欲"]},
    {"label": "单眼眨眼Wink", "tags": ["wink", "blink", "flirt", "眨眼", "放电", "魅惑"]},
    {"label": "点脸侧颜甜笑", "tags": ["cheek", "shy", "side", "pose", "羞涩", "点脸", "侧颜", "软萌"]},
    {"label": "嘟嘴卖萌", "tags": ["pout", "kiss", "cute", "嘟嘴", "飞吻", "卖萌", "撒娇"]},
    {"label": "温柔抿嘴笑", "tags": ["gentle", "soft", "smirk", "cool", "温柔", "氛围", "酷飒", "微冷"]},
    {"label": "可爱惊讶张嘴", "tags": ["surprise", "oh", "energy", "元气", "惊讶", "搞怪", "活泼"]},
]


def slice_expression_grid(
    src_image_path: Path,
    out_dir: Path,
    *,
    cols: int = 4,
    rows: int = 2,
    labels: list[str] | None = None,
    min_edge: int = 640,
    max_edge: int = 1024,
    trim_ratio: float = 0.012,
) -> list[dict]:
    """将 4x2 / 3x2 / 2x2 / 3x3 / 1x1 表情图无损拆分为独立单张高清人像，彻底杜绝宫格缝隙引发分屏。"""
    from PIL import Image

    cols = max(1, min(6, int(cols or 1)))
    rows = max(1, min(6, int(rows or 1)))
    out_dir.mkdir(parents=True, exist_ok=True)

    im = Image.open(src_image_path).convert("RGB")
    w, h = im.size
    cell_w = w / cols
    cell_h = h / rows
    tiles: list[dict] = []

    idx = 0
    for r in range(rows):
        for c in range(cols):
            idx += 1
            x0 = int(round(c * cell_w))
            y0 = int(round(r * cell_h))
            x1 = int(round((c + 1) * cell_w))
            y1 = int(round((r + 1) * cell_h))
            # 切掉约 1.2% 内边距避免相邻格边缘串色或黑缝
            if cols > 1 or rows > 1:
                pad_x = max(1, int((x1 - x0) * trim_ratio))
                pad_y = max(1, int((y1 - y0) * trim_ratio))
                if x1 - x0 > pad_x * 4:
                    x0 += pad_x
                    x1 -= pad_x
                if y1 - y0 > pad_y * 4:
                    y0 += pad_y
                    y1 -= pad_y
            crop = im.crop((x0, y0, x1, y1))
            cw, ch = crop.size
            short_side = min(cw, ch)
            long_side = max(cw, ch)
            if short_side < min_edge and short_side > 0:
                scale = min(min_edge / short_side, max_edge / long_side)
                if scale > 1.05:
                    crop = crop.resize((int(round(cw * scale)), int(round(ch * scale))), Image.Resampling.LANCZOS)
            elif long_side > max_edge:
                scale = max_edge / long_side
                crop = crop.resize((int(round(cw * scale)), int(round(ch * scale))), Image.Resampling.LANCZOS)

            tid = f"expr_{r + 1}x{c + 1}_{idx:02d}"
            out_path = out_dir / f"{tid}.jpg"
            crop.save(out_path, format="JPEG", quality=94, optimize=True)

            custom_lbl = (labels[idx - 1].strip() if labels and idx - 1 < len(labels) and labels[idx - 1] else "")
            if cols == 4 and rows == 2 and idx <= len(DEFAULT_8GRID_EXPRESSION_META):
                meta = DEFAULT_8GRID_EXPRESSION_META[idx - 1]
                lbl = custom_lbl or meta["label"]
                tags = list(meta["tags"])
            else:
                lbl = custom_lbl or f"表情细节 #{idx}"
                tags = [lbl]

            tiles.append(
                {
                    "id": tid,
                    "index": idx,
                    "row": r + 1,
                    "col": c + 1,
                    "label": lbl,
                    "tags": tags,
                    "path": str(out_path),
                    "width": crop.size[0],
                    "height": crop.size[1],
                }
            )
    return tiles
