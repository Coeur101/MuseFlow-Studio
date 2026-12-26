# -*- coding: utf-8 -*-
"""多视角完整人物包（ZIP）导入器：支持正面/侧脸/微笑/露齿/松弛/半身/全身图与生活记录视频一键建档。"""

from __future__ import annotations

import datetime
import re
import shutil
import tempfile
import zipfile
from pathlib import Path
from typing import Callable

from PIL import Image

IMAGE_EXTS = {".webp", ".jpg", ".jpeg", ".png"}
VIDEO_EXTS = {".mp4", ".mov", ".webm", ".m4v"}

DEFAULT_NEW_PERSONA_IDENTITY_EN = (
    "Adult East Asian woman with a soft, gently rounded oval face, smooth delicate jawline, soft youthful cheeks, "
    "natural double eyelids with subtle aegyo-sal, bright warm brown eyes, a refined straight slender nose bridge "
    "with a delicately rounded tip, short philtrum, and warm coral-peach glossy lips; smiling gently or openly shows "
    "even natural white upper teeth and soft cheek lift. Signature hairstyle: light wispy airy bangs paired with "
    "long dark brown-black softly wavy hair flowing past her chest with natural loose flyaway strands. Slim natural "
    "proportions with straight shoulders and balanced head-to-body ratio. Always preserve her exact facial bone "
    "structure, wispy bangs, and dark wavy hair across every frame; never morph into a generic narrow-chin influencer face."
)

DEFAULT_NEW_PERSONA_SUMMARY_ZH = (
    "柔和鹅蛋脸配流畅圆润下颌线与偏短中下庭，自然双眼皮配软萌卧蚕与暖棕清澈眼眸，鼻梁挺直鼻头微圆，"
    "暖珊瑚粉水光唇，露齿笑时上排牙齿整齐自然、苹果肌轻提。核心辨识发型为轻盈空气刘海配深棕黑长微卷波浪发，"
    "整体气质清甜松弛、头身比自然纤细。"
)

SLOT_RULES: list[tuple[tuple[str, ...], str, list[str]]] = [
    (("正面", "基准", "front"), "正面基准", ["正面", "基准", "neutral", "natural", "自然"]),
    (("左", "left"), "左侧脸轮廓", ["侧脸", "左侧", "side", "profile", "回眸"]),
    (("右", "right"), "右侧脸轮廓", ["侧脸", "右侧", "side", "profile", "回眸"]),
    (("浅笑", "微笑", "gentle"), "自然浅笑", ["浅笑", "微笑", "温柔", "smile", "gentle", "sweet"]),
    (("露齿", "大笑", "teeth"), "自然露齿笑", ["露齿", "甜笑", "微笑", "teeth", "smile", "laugh"]),
    (("松弛", "放松", "relax", "candid"), "松弛自然态", ["松弛", "放松", "日常", "自然", "relaxed", "calm"]),
    (("半身", "half"), "半身比例参考", ["半身", "比例", "half_body", "framing"]),
    (("全身", "体型", "full"), "全身体型参考", ["全身", "体型", "full_body", "proportion"]),
]


def _now_iso() -> str:
    return datetime.datetime.now().astimezone().isoformat(timespec="seconds")


def _decode_zip_name(info: zipfile.ZipInfo) -> str:
    """兼容未设置 UTF-8 标志位 (0x800) 的 Windows/macOS 中文 ZIP 文件名。"""
    raw_name = info.filename
    if info.flag_bits & 0x800:
        return raw_name
    try:
        raw_bytes = raw_name.encode("cp437")
        for enc in ("utf-8", "gb18030"):
            try:
                return raw_bytes.decode(enc)
            except UnicodeDecodeError:
                continue
    except UnicodeEncodeError:
        pass
    return raw_name


def _classify_stem(stem: str) -> tuple[str, list[str], str]:
    clean = re.sub(r"^\d+[\s._-]*", "", stem or "").strip() or stem
    low = clean.lower()
    for keys, label, tags in SLOT_RULES:
        if any(k in low for k in keys):
            role = "primary" if "正面" in label else (
                "half_body" if "半身" in label else (
                    "full_body" if "全身" in label else "expression"
                )
            )
            return label, tags, role
    return clean[:16] or "人物参考", [clean[:8] or "自然"], "expression"


def _convert_to_jpeg(src: Path, dst: Path, max_edge: int = 1600) -> tuple[int, int]:
    im = Image.open(src).convert("RGB")
    w, h = im.size
    long_side = max(w, h)
    if long_side > max_edge:
        scale = max_edge / long_side
        im = im.resize((int(round(w * scale)), int(round(h * scale))), Image.Resampling.LANCZOS)
    dst.parent.mkdir(parents=True, exist_ok=True)
    im.save(dst, format="JPEG", quality=92, optimize=True)
    return im.size


def import_persona_pack_zip(
    *,
    zip_path: Path,
    characters_dir: Path,
    load_state_fn: Callable[[], dict],
    save_state_fn: Callable[[dict], None],
    load_packs_fn: Callable[[], dict],
    save_packs_fn: Callable[[dict], None],
    path_to_web_url_fn: Callable[[str], str],
    expression_motions=None,
    character_id: str = "",
    name: str = "",
    identity_desc: str = "",
    identity_summary_zh: str = "",
    set_preferred: bool = True,
) -> dict:
    """解压并标准化导入完整人物包 ZIP，新增为独立角色（保留原有默认基础脸模）。"""
    zpath = Path(zip_path)
    if not zpath.is_file():
        raise FileNotFoundError(f"人物包不存在：{zpath}")

    slug = re.sub(r"[^a-zA-Z0-9_-]+", "_", zpath.stem).strip("_").lower()
    cid = character_id.strip() or f"persona_{slug[-16:]}"
    display_name = name.strip() or f"新人物画像包（{zpath.stem}）"
    pack_dir = characters_dir / f"{cid}_pack"
    pack_dir.mkdir(parents=True, exist_ok=True)

    image_entries: list[tuple[str, Path]] = []
    video_entries: list[tuple[str, Path]] = []

    with tempfile.TemporaryDirectory(prefix="mf_persona_zip_", ignore_cleanup_errors=True) as tmp:
        tmp_dir = Path(tmp)
        with zipfile.ZipFile(zpath, "r") as zf:
            decoded_infos = [(_decode_zip_name(info), info) for info in zf.infolist()]
            for dec_name, info in sorted(decoded_infos, key=lambda item: item[0]):
                if info.is_dir():
                    continue
                fname = Path(dec_name).name
                if not fname or fname.startswith(".") or "__MACOSX" in dec_name:
                    continue
                ext = Path(fname).suffix.lower()
                if ext not in IMAGE_EXTS and ext not in VIDEO_EXTS:
                    continue
                out_tmp = tmp_dir / f"item_{len(image_entries) + len(video_entries):02d}{ext}"
                with zf.open(info, "r") as src_f, out_tmp.open("wb") as dst_f:
                    shutil.copyfileobj(src_f, dst_f)
                if ext in IMAGE_EXTS:
                    image_entries.append((Path(fname).stem, out_tmp))
                else:
                    video_entries.append((Path(fname).stem, out_tmp))

        if not image_entries:
            raise ValueError("压缩包内未找到可用人物参考图片（支持 webp/jpg/png）")

        primary_path: Path | None = None
        body_refs: dict[str, str] = {}
        tiles: list[dict] = []

        for idx, (stem, tmp_img) in enumerate(image_entries, start=1):
            label, tags, role = _classify_stem(stem)
            out_jpg = pack_dir / f"{idx:02d}_{role}.jpg"
            w, h = _convert_to_jpeg(tmp_img, out_jpg, max_edge=1600)
            if role == "primary" and primary_path is None:
                primary_path = out_jpg
            elif role == "half_body":
                body_refs["half_body"] = str(out_jpg)
            elif role == "full_body":
                body_refs["full_body"] = str(out_jpg)

            tiles.append(
                {
                    "id": f"{cid}_ref_{idx:02d}",
                    "index": idx,
                    "role": role,
                    "label": label,
                    "tags": tags,
                    "path": str(out_jpg),
                    "width": w,
                    "height": h,
                }
            )

        if primary_path is None:
            primary_path = Path(tiles[0]["path"])

        primary_opt = characters_dir / f"{cid}_opt.jpg"
        shutil.copy2(primary_path, primary_opt)

        # 非正面图作为独立多角度/表情/体型锚点切片（避免与主图 @Image1 重复）
        aux_tiles = [t for t in tiles if Path(t["path"]).resolve() != primary_path.resolve()]
        if not aux_tiles:
            aux_tiles = tiles

        motion_clip = None
        living_video_path = ""
        if video_entries:
            v_stem, tmp_vid = video_entries[0]
            saved_vid = pack_dir / "living_reference.mp4"
            shutil.copy2(tmp_vid, saved_vid)
            living_video_path = str(saved_vid)
            if expression_motions is not None:
                try:
                    motion_clip = expression_motions.clip_from_video(
                        source_video_path=saved_vid,
                        name=f"{display_name[:14]} · 自然微表情生活记录",
                        start_sec=0.0,
                        duration_sec=10.0,
                        category="真人驱动视频",
                        beat_arc_zh="自然直视呼吸 → 轻柔左右转头看景 → 浅笑过渡露齿笑 → 自然眨眼松弛",
                        source_title=v_stem,
                        source_candidate_id=f"persona_clip_{cid}",
                        tags=["人物生活态", "自然呼吸", "去僵直驱", "无挥手"],
                        muscle_cue_en=(
                            "Preserve @Image1's exact face shape, wispy air bangs, wavy dark hair, eyes, nose, coral-peach "
                            "lips, and natural teeth alignment while adopting candid relaxed head turns, gentle breathing, "
                            "spontaneous blinking, and warm unforced smiles."
                        ),
                        hand_cue_en="Keep shoulders and posture naturally relaxed without stiff waving or forced posing.",
                        dedupe_by_candidate=True,
                    )
                except Exception:  # noqa: BLE001
                    motion_clip = None

    final_desc_en = identity_desc.strip() or DEFAULT_NEW_PERSONA_IDENTITY_EN
    final_summary_zh = identity_summary_zh.strip() or DEFAULT_NEW_PERSONA_SUMMARY_ZH

    rec = {
        "id": cid,
        "name": display_name,
        "layout_type": "single_portrait",
        "is_default": False,
        "is_preferred": bool(set_preferred),
        "path": str(primary_opt),
        "preview_url": path_to_web_url_fn(str(primary_opt)),
        "identity_desc": final_desc_en,
        "identity_summary_zh": final_summary_zh,
        "body_ref_paths": body_refs,
        "living_video_motion_id": str((motion_clip or {}).get("id") or ""),
        "source_pack": zpath.name,
        "created_at": _now_iso(),
    }

    st = load_state_fn()
    chars = [c for c in (st.get("characters") or []) if c.get("id") != cid]
    if set_preferred:
        for existing in chars:
            existing["is_preferred"] = False
        chars.insert(0, rec)
    else:
        chars.append(rec)
    st["characters"] = chars
    save_state_fn(st)

    packs = load_packs_fn()
    packs[cid] = {
        "expression_sheet": None,
        "expression_tiles": aux_tiles,
        "body_ref_paths": body_refs,
        "identity_desc": final_desc_en,
        "identity_summary_zh": final_summary_zh,
        "updated_at": _now_iso(),
    }
    save_packs_fn(packs)

    return {
        "character": rec,
        "tiles_count": len(aux_tiles),
        "body_ref_paths": body_refs,
        "motion_clip": motion_clip,
    }
