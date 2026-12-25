# -*- coding: utf-8 -*-
"""anhao/ai-pose-gallery-zh 中文服装、姿势与原创角色卡本地索引与缓存引擎（默认严格 SFW 过滤）。"""

from __future__ import annotations

import gzip
import json
import re
import threading
import urllib.parse
import urllib.request
from pathlib import Path

REMOTE_CDN_BASE = "https://ai-pose-gallery.anhao.app"
REMOTE_RAW_BASE = "https://raw.githubusercontent.com/anhao/ai-pose-gallery-zh/main"

# 严格 SFW 白名单/黑名单（屏蔽成人向与敏感内衣/亲密姿势，保证平台合规与 Muse 审核安全）
NSFW_COSTUME_CATS = {"内衣・睡衣", "性感穿搭", "泳装・度假"}
NSFW_POSE_SYSTEMS = {"全身单人・性感系", "双人缠绵"}
NSFW_POSE_CATS = {
    "性感・大胆系",
    "挤胸・强调事业线系",
    "后入位",
    "正常位（传教士）",
    "侧卧位",
    "立位贴身",
    "坐位贴身",
    "背向坐位",
    "贴身",
}
NSFW_CHAR_CATS = {"泳装度假", "纯欲辣妹"}

CATALOG_FILES = (
    "costume-zh.json",
    "costume-shisei-zh.json",
    "pose-zh.json",
    "character-zh.json",
)


class PoseGalleryStore:
    """加载并检索 ai-pose-gallery-zh 的服装、姿势与角色设定卡，按需本地缓存缩略图与高清图。"""

    def __init__(self, data_dir: Path, local_repo_dir: str = "") -> None:
        self.root_dir = data_dir / "pose_gallery"
        self.cache_dir = self.root_dir / "cache"
        self.muse_jpg_dir = self.root_dir / "muse_jpg"
        self.local_repo_dir = Path(local_repo_dir) if local_repo_dir else None
        self.root_dir.mkdir(parents=True, exist_ok=True)
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        self.muse_jpg_dir.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._items_by_kind: dict[str, list[dict]] | None = None
        self._item_index: dict[str, dict] = {}

    def set_local_repo_dir(self, local_dir: str) -> None:
        with self._lock:
            self.local_repo_dir = Path(local_dir) if local_dir.strip() else None
            self._items_by_kind = None
            self._item_index = {}

    def _download_remote(self, rel_path: str, timeout: int = 25) -> bytes:
        clean = rel_path.lstrip("/")
        last_err: Exception | None = None
        for base in (REMOTE_CDN_BASE, REMOTE_RAW_BASE):
            url = f"{base}/{urllib.parse.quote(clean, safe='/')}"
            req = urllib.request.Request(
                url,
                headers={"User-Agent": "Mozilla/5.0", "Accept-Encoding": "gzip"},
            )
            try:
                with urllib.request.urlopen(req, timeout=timeout) as resp:
                    raw = resp.read()
                    if resp.headers.get("Content-Encoding") == "gzip":
                        raw = gzip.decompress(raw)
                    if raw:
                        return raw
            except Exception as exc:  # noqa: BLE001
                last_err = exc
        raise RuntimeError(f"下载图库素材失败 ({clean}): {last_err}")

    def _load_catalog_json(self, filename: str) -> list[dict]:
        # 优先读本地克隆目录，其次读 data/pose_gallery 缓存，缺失时自动拉取并缓存
        candidates = []
        if self.local_repo_dir and (self.local_repo_dir / "data" / filename).exists():
            candidates.append(self.local_repo_dir / "data" / filename)
        cached = self.root_dir / filename
        if cached.exists():
            candidates.append(cached)

        for p in candidates:
            try:
                obj = json.loads(p.read_text(encoding="utf-8"))
                if isinstance(obj, list):
                    return obj
            except Exception:  # noqa: BLE001
                pass

        try:
            raw = self._download_remote(f"data/{filename}", timeout=25)
            cached.write_bytes(raw)
            obj = json.loads(raw.decode("utf-8"))
            return obj if isinstance(obj, list) else []
        except Exception:  # noqa: BLE001
            return []

    def _ensure_loaded(self) -> dict[str, list[dict]]:
        with self._lock:
            if self._items_by_kind is not None:
                return self._items_by_kind

            costumes: list[dict] = []
            # 1. 现实日常穿搭 (costume-zh.json)
            for raw in self._load_catalog_json("costume-zh.json"):
                cat = str(raw.get("分类") or "").strip()
                if cat in NSFW_COSTUME_CATS:
                    continue
                cid = str(raw.get("id") or "")
                thumb = str(raw.get("缩略图") or "")
                img = str(raw.get("原图") or raw.get("预览图") or thumb)
                if not cid or not thumb:
                    continue
                tags = [str(x) for x in (raw.get("标签") or []) if str(x).strip()]
                title = str(raw.get("服装名称") or cid)
                kw = str(raw.get("关键词") or "")
                costumes.append(
                    {
                        "id": f"costume:{cid}",
                        "raw_id": cid,
                        "kind": "costume",
                        "title": title,
                        "category": cat or "日常穿搭",
                        "tags": tags[:8],
                        "prompt_hint": f"wearing {kw}" if kw else title,
                        "summary_zh": title,
                        "thumb_rel": thumb,
                        "img_rel": img,
                        "search_text": f"{cid} {cat} {title} {' '.join(tags)} {kw}".lower(),
                    }
                )

            # 2. 中国历代国风服饰 (costume-shisei-zh.json)
            for raw in self._load_catalog_json("costume-shisei-zh.json"):
                cid = str(raw.get("id") or "")
                thumb = str(raw.get("缩略图") or "")
                img = str(raw.get("原图") or raw.get("预览图") or thumb)
                if not cid or not thumb:
                    continue
                tags = [str(x) for x in (raw.get("标签") or []) if str(x).strip()]
                # 默认优先女装，避免男装混入女舞者默认搜索（但搜“男装”仍可查到）
                title = str(raw.get("服装名称") or cid)
                kw = str(raw.get("关键词") or "")
                costumes.append(
                    {
                        "id": f"costume:{cid}",
                        "raw_id": cid,
                        "kind": "costume",
                        "title": title,
                        "category": "中国历代国风",
                        "tags": (["国风", "汉服"] + tags)[:8],
                        "prompt_hint": kw or title,
                        "summary_zh": title,
                        "thumb_rel": thumb,
                        "img_rel": img,
                        "search_text": f"{cid} 中国历代 国风 汉服 {title} {' '.join(tags)} {kw}".lower(),
                    }
                )

            # 3. 姿势库 (pose-zh.json，仅保留安全单人标准与上半身姿势)
            poses: list[dict] = []
            for raw in self._load_catalog_json("pose-zh.json"):
                sys_name = str(raw.get("体系") or "").strip()
                cat = str(raw.get("分类") or "").strip()
                if sys_name in NSFW_POSE_SYSTEMS or cat in NSFW_POSE_CATS:
                    continue
                pid = str(raw.get("id") or "")
                thumb = str(raw.get("缩略图") or "")
                img = str(raw.get("原图") or thumb)
                if not pid or not thumb:
                    continue
                name = str(raw.get("姿势名称") or pid)
                angle = str(raw.get("角度") or "正面")
                poses.append(
                    {
                        "id": f"pose:{pid}",
                        "raw_id": pid,
                        "kind": "pose",
                        "title": f"{name} ({angle})",
                        "category": f"{sys_name.replace('全身单人・', '')} · {cat}" if cat else sys_name,
                        "sub_category": cat or "站姿",
                        "angle": angle,
                        "tags": [x for x in (cat, angle, sys_name.replace("全身单人・", "")) if x],
                        "prompt_hint": f"Pose reference: {name}, camera view angle: {angle} ({cat})",
                        "summary_zh": f"{name} · {angle}机位",
                        "thumb_rel": thumb,
                        "img_rel": img,
                        "search_text": f"{pid} {sys_name} {cat} {name} {angle}".lower(),
                    }
                )

            # 4. 原创三视图角色设定卡 (character-zh.json，仅写实 SFW 分类)
            characters: list[dict] = []
            for raw in self._load_catalog_json("character-zh.json"):
                cat = str(raw.get("分类") or "").strip()
                style = str(raw.get("画风") or "").strip()
                gender = str(raw.get("性别") or "").strip()
                if cat in NSFW_CHAR_CATS or gender == "男":
                    continue
                cid = str(raw.get("id") or "")
                thumb = str(raw.get("缩略图") or "")
                img = str(raw.get("原图") or thumb)
                if not cid or not thumb:
                    continue
                title = str(raw.get("标题") or raw.get("姓名") or cid)
                outfit_sum = str(raw.get("穿搭摘要") or "")
                hair = str(raw.get("发型") or "")
                tags = [str(x) for x in (raw.get("标签") or []) if str(x).strip()]
                characters.append(
                    {
                        "id": f"character:{cid}",
                        "raw_id": cid,
                        "kind": "character",
                        "title": f"{raw.get('姓名', '')} · {title}".strip(" ·"),
                        "category": cat or "日韩日常",
                        "style": style or "写实",
                        "tags": ([style] + tags)[:8],
                        "prompt_hint": f"{outfit_sum} ({hair})".strip(),
                        "summary_zh": outfit_sum or title,
                        "thumb_rel": thumb,
                        "img_rel": img,
                        "search_text": f"{cid} {raw.get('姓名','')} {cat} {style} {title} {outfit_sum} {hair} {' '.join(tags)}".lower(),
                    }
                )

            self._items_by_kind = {
                "costume": costumes,
                "pose": poses,
                "character": characters,
            }
            self._item_index = {}
            for arr in self._items_by_kind.values():
                for it in arr:
                    self._item_index[it["id"]] = it
            return self._items_by_kind

    @staticmethod
    def _decorate_urls(item: dict) -> dict:
        t_rel = urllib.parse.quote(item["thumb_rel"], safe="")
        i_rel = urllib.parse.quote(item["img_rel"], safe="")
        return {
            **item,
            "thumb_url": f"/api/pose-gallery/asset?rel={t_rel}",
            "img_url": f"/api/pose-gallery/asset?rel={i_rel}",
        }

    def get_item(self, item_id: str) -> dict | None:
        self._ensure_loaded()
        it = self._item_index.get(item_id)
        return self._decorate_urls(it) if it else None

    def stats(self) -> dict:
        by_kind = self._ensure_loaded()
        return {
            "costume": len(by_kind.get("costume") or []),
            "pose": len(by_kind.get("pose") or []),
            "character": len(by_kind.get("character") or []),
            "local_repo_enabled": bool(self.local_repo_dir and self.local_repo_dir.exists()),
        }

    def search(
        self,
        *,
        kind: str = "costume",
        q: str = "",
        category: str = "",
        page: int = 1,
        page_size: int = 24,
    ) -> dict:
        by_kind = self._ensure_loaded()
        k = kind if kind in ("costume", "pose", "character") else "costume"
        source = by_kind.get(k) or []

        cat_counts: dict[str, int] = {}
        for it in source:
            c = str(it.get("category") or "其他")
            cat_counts[c] = cat_counts.get(c, 0) + 1
        categories = [{"name": name, "count": cnt} for name, cnt in sorted(cat_counts.items(), key=lambda x: -x[1])]

        filtered = source
        if category and category != "全部":
            filtered = [it for it in filtered if it.get("category") == category]

        tokens = [t.strip().lower() for t in re.split(r"[\s,，、/+]+", q or "") if t.strip()]
        if tokens:
            # 常见中文检索同义词扩展，避免搜“百褶裙/短裙/汉服”因命名差异返回空
            query_syns = {
                "百褶裙": ["百褶", "半身裙", "迷你裙", "裙"],
                "短裙": ["迷你", "半身裙", "裙"],
                "裙子": ["裙", "连衣裙", "半身裙"],
                "汉服": ["中国历代", "国风", "唐", "宋", "明"],
                "国风": ["中国历代", "汉服", "旗袍"],
                "甜妹": ["荷叶边", "蕾丝", "针织", "粉", "蝴蝶结"],
                "卫衣": ["卫衣", "连帽", "运动"],
                "衬衫": ["衬衫", "衬衣"],
                "牛仔": ["牛仔", "丹宁"],
            }
            expanded: list[str] = []
            for tok in tokens:
                expanded.append(tok)
                for key, vals in query_syns.items():
                    if key in tok:
                        expanded.extend(vals)
            expanded = list(dict.fromkeys(expanded))

            scored: list[tuple[int, dict]] = []
            for it in filtered:
                st = it.get("search_text") or ""
                exact_hits = sum(1 for tok in tokens if tok in st)
                syn_hits = sum(1 for tok in expanded if tok in st)
                if exact_hits > 0 or syn_hits > 0:
                    bonus = 1 if (it.get("style") == "写实" or it.get("angle") == "正面") else 0
                    scored.append((exact_hits * 20 + syn_hits * 6 + bonus, it))
            scored.sort(key=lambda x: x[0], reverse=True)
            filtered = [x[1] for x in scored]
        elif k == "pose":
            # 默认姿势列表优先展示正面、斜前等适合短视频跳舞的视角
            filtered = sorted(
                filtered,
                key=lambda x: (0 if x.get("angle") == "正面" else 1 if x.get("angle") == "斜前" else 2),
            )
        elif k == "character":
            filtered = sorted(filtered, key=lambda x: (0 if x.get("style") == "写实" else 1))

        total = len(filtered)
        page = max(1, int(page or 1))
        page_size = max(1, min(60, int(page_size or 24)))
        start = (page - 1) * page_size
        slice_items = [self._decorate_urls(it) for it in filtered[start : start + page_size]]
        return {
            "kind": k,
            "items": slice_items,
            "total": total,
            "page": page,
            "page_size": page_size,
            "categories": categories,
        }

    def recommend_for_text(self, text: str, *, kind: str, limit: int = 6) -> list[dict]:
        """根据用户对话自然语言提取视觉关键词，智能推荐最契合的服装或姿势参考图。"""
        raw = (text or "").strip()
        # 常见中文穿搭/风格同义词扩充，提高召回率
        syn_map = {
            "甜妹": "荷叶边 针织 百褶裙 粉色 奶油 甜美",
            "清纯": "白色 针织 百褶裙 学院 清爽 衬衫",
            "女团": "短裙 露肩 针织 牛仔 迷你 短款",
            "辣妹": "短款 迷你 牛仔 露腰 潮酷",
            "国风": "国风 汉服 旗袍 唐 宋 明",
            "汉服": "国风 汉服 唐 宋 明 襦裙",
            "复古": "复古 格纹 贝雷帽 针织 连衣裙",
            "礼服": "礼服 连衣裙 派对 丝绒 晚礼服",
            "职场": "西装 衬衫 职场 通勤",
            "运动": "运动 卫衣 休闲 短裤",
            "眨眼": "可爱系 站姿 正面 上半身",
            "手势舞": "上半身 可爱系 站姿 正面",
            "可爱": "可爱系 贴脸系 正面",
            "酷": "站姿 扭身 斜前",
            "坐": "坐姿 侧坐",
            "站": "站姿 正面",
        }
        expanded_tokens: list[str] = []
        for kw, ext in syn_map.items():
            if kw in raw:
                expanded_tokens.extend(ext.split())
        # 提取连续中文词片段作为补充关键词
        for seg in re.findall(r"[\u4e00-\u9fff]{2,4}|[a-zA-Z]{3,}", raw):
            if seg not in ("帮我", "生成", "视频", "工作流", "复刻", "同类", "爆款", "二创", "抽卡", "人模", "换脸", "一张", "两张", "三张"):
                expanded_tokens.append(seg)

        query = " ".join(dict.fromkeys(expanded_tokens))
        res = self.search(kind=kind, q=query, page=1, page_size=limit)
        items = res["items"]
        if len(items) < limit:
            fallback = self.search(kind=kind, q="", page=1, page_size=limit)["items"]
            seen = {x["id"] for x in items}
            for fb in fallback:
                if fb["id"] not in seen:
                    items.append(fb)
                    seen.add(fb["id"])
                if len(items) >= limit:
                    break
        return items[:limit]

    @staticmethod
    def _validate_rel_path(rel_path: str) -> str:
        clean = str(rel_path or "").strip().lstrip("/")
        if not clean or ".." in clean or "\\" in clean:
            raise ValueError("非法的图库相对路径")
        if not (clean.startswith("thumbs/") or clean.startswith("img/")):
            raise ValueError("仅允许访问 thumbs/ 或 img/ 下的图库素材")
        return clean

    def ensure_local_asset(self, rel_path: str) -> Path:
        """确保图库原图/缩略图缓存在本机硬盘（后续纯离线可用）。"""
        clean = self._validate_rel_path(rel_path)
        if self.local_repo_dir:
            local_fp = (self.local_repo_dir / clean).resolve()
            if local_fp.exists() and local_fp.is_file():
                return local_fp

        dst = (self.cache_dir / clean).resolve()
        if not str(dst).startswith(str(self.cache_dir.resolve())):
            raise ValueError("路径越界")
        if dst.exists() and dst.stat().st_size > 0:
            return dst

        blob = self._download_remote(clean, timeout=25)
        dst.parent.mkdir(parents=True, exist_ok=True)
        dst.write_bytes(blob)
        return dst

    def ensure_jpeg_for_muse(self, rel_path: str, max_edge: int = 1600) -> Path:
        """将图库 WebP/PNG 转为 Muse 前端兼容的高清 JPEG 并缓存，避免 Muse 拒收 WebP。"""
        from PIL import Image

        src = self.ensure_local_asset(rel_path)
        safe_name = re.sub(r"[^a-zA-Z0-9._-]+", "_", rel_path.strip("/"))
        dst = self.muse_jpg_dir / f"{safe_name}.jpg"
        if dst.exists() and dst.stat().st_size > 0:
            return dst

        im = Image.open(src).convert("RGB")
        w, h = im.size
        long_side = max(w, h)
        if long_side > max_edge:
            scale = max_edge / long_side
            im = im.resize((int(round(w * scale)), int(round(h * scale))), Image.Resampling.LANCZOS)
        im.save(dst, format="JPEG", quality=92, optimize=True)
        return dst
