"""消费已校验的本地日报。每条只允许一次付费提交，原片与审片结果一一对应。"""
from datetime import datetime, timedelta, timezone
import hashlib
import json
from pathlib import Path
import re
import threading


def today():
    return datetime.now(timezone(timedelta(hours=8))).date().isoformat()


def read(path, default=None):
    return json.loads(path.read_text("utf-8")) if path.is_file() else default


def write(path, data):
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(path)


def workflow(day, row, character_id="default_base_face"):
    timing = " ".join(f"{i}-{i+1}s {beat}" for i, beat in enumerate(row["beats"]))
    prompt = (
        "Create one single continuous full-frame 9:16 vertical video, 5 seconds, 720p, 1x real-time speed. "
        "One fictional adult woman only. Use @Image1 as identity and native hairstyle reference only. "
        "Strictly lock facial proportions, eyebrows, eyes, nose, lips, teeth, smile line, native hairstyle/bangs, "
        "and expressions to @Image1. Never invent conflicting hairstyles or unshown accessories. No generic influencer face. "
        "No turnaround collage, split-screen or reference sheet in frame. "
        "Remove all on-screen text, captions, subtitles, logos and watermarks. "
        "Original modest everyday adult styling, no brands. Fixed steady smartphone tripod camera, no cuts or digital zoom, "
        "keep head and body stably framed throughout with zero framing overshoot. "
        f"造型与场景：{row['look']}。稀疏逐秒表演（每秒最多一个手势，严禁结尾挥手拜拜或机械僵笑）：{timing}。镜头要求：{row['technique']}。"
        "Raw smartphone capture realism: natural shadow grain, subtle focus breathing, visible skin texture and stray flyaway "
        "hairs, natural fabric folds, slight motion blur on fast hands, realistic finger anatomy, NO plastic skin smoothing or studio gloss. "
        "Keep the same face, native hair, outfit, light and static lived-in background throughout. Never end with a goodbye wave. "
        "Natural room tone only. No music, singing, or speech."
    )
    nodes = [
        ("n_face", "character_model", {"label": "固定基础人模", "character_id": character_id,
                                        "use_expression_pack": False}),
        ("n_muse", "muse_generate", {"label": "日报分镜 · Muse 生成", "generation_mode": "similar_type",
                                     "video_model": "muse-video-2.0", "duration": 5, "aspect_ratio": "9:16",
                                     "auto_cloud_recover": False, "_override_prompt": prompt}),
        ("n_qa", "local_model_qa", {"label": "agy 验收", "cli_provider": "agy", "fps": 2, "auto_retry_on_fail": 0}),
    ]
    edges = [("n_face", "n_muse", "face"), ("n_face", "n_qa", "face"), ("n_muse", "n_qa", "raw_video")]
    return dict(
        workflow_id=f"daily-{day}-{row['video_id']}",
        workflow_name=f"日报 {day} · {row['rank']:02d} · {row['title']}",
        nodes=[dict(id=n, type=t, position={"x": 330*i, "y": 80}, data=d) for i, (n, t, d) in enumerate(nodes)],
        edges=[dict(id=f"{a}-{b}", source=a, target=b, sourceHandle=h, targetHandle=h) for a, b, h in edges],
    )


class DailyBatch:
    def __init__(self, root: Path, engine):
        self.root = root
        self.engine = engine
        self.lock = threading.RLock()
        self.pause_file = root / "daily-paused"
        self.active = set()
        self.error = ""

    def pause(self, paused):
        with self.lock:
            self.root.mkdir(exist_ok=True)
            if paused:
                self.pause_file.touch()
            else:
                self.pause_file.unlink(missing_ok=True)

    def snapshot(self, day=""):
        with self.lock:
            if not re.fullmatch(r"\d{4}-\d\d-\d\d", day):
                day = today()
            folder = self.root / f"{day}-viral"
            batch = read(folder / "production.json") or read(folder / "analysis.json") or {}
            ledger = read(folder / "queue.json", {})
            rows = []
            for index, row in enumerate(batch.get("items", []), 1):
                vid = row["video_id"]
                rows.append({**row, "rank": index, "url": f"https://www.douyin.com/video/{vid}",
                             "status": "queued" if "beats" in row else "planning", **ledger.get(vid, {})})
            dates = sorted((p.parent.name[:10] for p in self.root.glob("????-??-??-viral/analysis.json")), reverse=True)
            return {"date": day, "dates": dates, "today": today(), "paused": self.pause_file.exists(),
                    "items": rows, "methods": batch.get("methods", []), "trend": batch.get("trend", ""),
                    "error": self.error, "sync": read(self.root / "viral-status.json", {})}

    def tick(self):
        with self.lock:
            day = today()
            folder = self.root / f"{day}-viral"
            batch = read(folder / "production.json")
            if not batch:
                return
            rows = batch["items"]
            ids = {r["video_id"] for r in rows}
            if (batch["date"] != day or len(rows) != 10 or len(ids) != 10
                    or not all(re.fullmatch(r"\d{10,21}", v) for v in ids)):
                raise ValueError("批次日期或视频 ID 无效")
            file = folder / "queue.json"
            ledger = read(file, {})
            pending = [r for r in rows if r["video_id"] not in ledger]
            running = [v for v in ledger.values() if v["status"] in ("starting", "running", "qa")]
            if not running and (not pending or self.pause_file.exists()):
                return
            if running:
                runs = {r["workflow_id"]: r for r in self.engine.list_runs()}
                for entry in running:
                    run = runs.get(entry["workflow_id"])
                    if not run:
                        entry.update(status="failed", error="未找到运行记录，已停止重复提交")
                        continue
                    media = (run["node_states"]["n_muse"].get("output") or {})
                    qa = run.get("qa_report") or {}
                    entry.update(run_id=run["id"], task_id=media.get("task_id", ""),
                                 video=media.get("raw_video_url", ""), error=run.get("error", ""),
                                 summary=(qa.get("qa") or {}).get("summary_zh", ""))
                    if run["status"] == "running" and run["id"] in self.active:
                        entry.update(status="qa" if entry["video"] else "running")
                    elif run["status"] == "running":
                        entry.update(status="failed", error="工作台重启，需按任务 ID 复查，未重复提交")
                    else:
                        entry.update(status="ready" if run["status"] == "completed" and qa.get("passed")
                                     else "rejected" if entry["video"] else "failed")
                        self.active.discard(run["id"])
                write(file, ledger)
            if (not pending or self.pause_file.exists() or any(e["status"] in ("starting", "running") for e in running)
                    or sum(e["status"] == "qa" for e in running) >= 2):
                return
            selected_char_id = "default_base_face"
            list_chars = getattr(self.engine, "list_characters", None)
            if callable(list_chars):
                try:
                    chars = list_chars() or []
                    preferred = next(
                        (c for c in chars if isinstance(c, dict) and c.get("is_preferred") and Path(str(c.get("path") or "")).is_file()),
                        None,
                    )
                    if preferred:
                        selected_char_id = str(preferred["id"])
                except Exception:  # noqa: BLE001
                    selected_char_id = "default_base_face"

            if selected_char_id == "default_base_face":
                face = self.engine.resources_dir / "default_face_model_opt.jpg"
                if not face.is_file() or hashlib.sha256(face.read_bytes()).hexdigest() != (
                        "834c213118bffcc6e539415db27afa1da918cc17c9f514420a6a5707c0b33c2d"):
                    raise ValueError("基础人模缺失或校验失败，暂停提交")
            row = pending[0]
            plan = workflow(day, row, character_id=selected_char_id)
            entry = {"status": "starting", "workflow_id": plan["workflow_id"]}
            ledger[row["video_id"]] = entry
            # 先落盘再调用引擎。即使在返回任务编号前断电，也不再次创建同一任务。
            write(file, ledger)
            try:
                run = self.engine.start_run(**plan)
                self.active.add(run["id"])
                entry.update(status="running", run_id=run["id"])
            except Exception as exc:
                entry.update(status="failed", error=str(exc)[:300])
            write(file, ledger)

    def serve(self):
        timer = threading.Event()
        while True:
            try:
                self.tick()
                self.error = ""
            except Exception as exc:
                self.error = str(exc)[:300]
            timer.wait(8)
