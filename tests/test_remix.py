"""在隔离的工作台中验证拆解、参考复用、写词、查重及验收。"""
import importlib.util
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch

WORK = Path(__file__).resolve().parents[1] / "apps/workflow"
sys.path.insert(0, str(WORK))
from core import viral_analyzer
from core.gemini_cli import validate_strict_qa_result
from core.video_similarity import check_similarity
from core.workflow_engine import _QAFailedRetryable


def isolated_server(root):
    # 保持应用的真实目录约定，防止读写个人素材。
    target = root / "server.py"
    shutil.copy2(WORK / "server.py", target)
    shutil.copytree(WORK / "plugins", root / "plugins", ignore=shutil.ignore_patterns("__pycache__"))
    spec = importlib.util.spec_from_file_location("test_workbench", target)
    app = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(app)
    app.ensure_dirs()
    app.RESOURCES_DIR.mkdir(exist_ok=True)
    app.WEB_DIST_DIR = WORK / "web/dist"
    app.load_settings = lambda: {"auto_extract_viral_assets": True, "gemini_cli_bin": "agy", "gemini_model": "",
                                 "muse2api_base_url": "", "muse2api_key": "", "default_sync_prompt": ""}
    return app


def make_video(path, source="testsrc2"):
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i",
                    f"{source}=size=180x320:duration=4:rate=24", "-pix_fmt", "yuv420p", str(path)], check=True)


def fixture(app):
    video = app.INPUTS_DIR / "ref.mp4"
    make_video(video)
    sheet = app.INPUTS_DIR / "ref.jpg"
    app.make_contact_sheet(video, sheet)
    shutil.copy2(sheet, app.RESOURCES_DIR / "default_face_model_opt.jpg")
    assets = {}
    for key, label in zip(("outfits", "makeups", "expressions", "actions"), ("浅色针织", "杏色腮红", "微笑", "转身")):
        assets[key] = app.PRESETS.add_style_preset(key, {"name": label, "prompt": "cue-" + key,
            "source_type": "douyin_viral", "source_candidate_id": "cand_demo", "tag": label})
    analysis = {"camera_cinematography": {"camera_movements": "侧向跟拍", "lighting_and_color": "窗边柔光"},
                "shot_script": [{"time_range": "0–2s", "framing_angle": "平视", "camera_move_transition": "推近",
                                 "visual_action": "向左转身", "caption_or_voiceover": "不要照抄这句"}]}
    candidate = {"id": "cand_demo", "title": "窗边手势舞", "status": "ready", "author": "样片",
                 "local_video": str(video), "sheet_path": str(sheet), "duration": 4, "hashtags": [],
                 "selection": "pending", "resolution": "180x320", "likes": 23000,
                 "breakdown": {"analysis": analysis, "forensics": {}}, "extracted_assets": {"items": assets}}
    app.save_state({"candidates": [candidate], "jobs": [], "characters": []})
    return candidate


class RemixTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.app = isolated_server(self.root)

    def test_fallback_forensics_and_validation(self):
        video = self.root / "cut.mp4"
        subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "color=black:s=180x320:d=2",
                        "-f", "lavfi", "-i", "color=white:s=180x320:d=2", "-filter_complex",
                        "concat=n=2:v=1:a=0", str(video)], check=True)
        info = viral_analyzer.local_forensics(video, self.root)
        self.assertEqual(info["scenes"]["cut_timestamps"], [2.0])
        self.assertEqual(info["audio"]["peak_timestamps"], [])
        self.assertFalse(viral_analyzer.valid_analysis({"shot_script": []}))
        self.assertTrue(Path(info["artifacts"]["timeline_sheet"]["path"]).is_file())

    def test_cached_plan_to_prompt_and_overrides(self):
        app = self.app
        cand = fixture(app)
        engine = app.get_workflow_engine()
        gacha = app.get_gacha_engine()
        spec = {"candidate_id": cand["id"], "mode": "similar_type", "overrides": {"makeup": "manual-tone"}}
        with patch("threading.Thread.start"):
            batch = gacha.start_batch(spec)
        styles = [next(n for n in c["nodes"] if n["type"] == "style_transform")["data"] for c in batch["cards"]]
        self.assertNotEqual(styles[0]["choreography_note"], styles[1]["choreography_note"])
        self.assertEqual(styles[0]["makeup"], "manual-tone")
        self.assertIn("cue-outfits", styles[0]["outfit"])
        self.assertIn("cue-expressions", styles[0]["expression"])
        self.assertIn("cue-actions", styles[0]["action"])
        engine._append_log = Mock()
        engine.pitfalls.preflight = Mock(return_value=(True, "", []))
        src = engine._exec_viral_source("run", "src", spec)
        face = engine._exec_character_model("face", {})
        with patch("core.workflow_engine.write_muse_prompt_with_gemini", return_value={"final_prompt": "test"}) as cli:
            output = engine._exec_cli_prompt("run", "prompt", {}, {"video": src, "face": face,
                "style": engine._exec_style_transform(styles[0])})
        notes = cli.call_args.kwargs["extra_user_note"]
        for value in ("向左转身", "侧向跟拍", "窗边柔光", "0–2s", "推近"):
            self.assertIn(value, notes)
        self.assertNotIn("不要照抄这句", notes)
        self.assertIn("body proportions", output["prompt"])
        with self.assertRaises(RuntimeError):
            engine._exec_viral_source("run", "src", {"candidate_id": "deleted"})
        with self.assertRaises(RuntimeError):
            engine._exec_character_model("face", {"character_id": "deleted"})

    def test_reencode_fails_gate_and_distinct_video_passes(self):
        app = self.app
        cand = fixture(app)
        source = cand["local_video"]
        output = self.root / "copy.mp4"
        other = self.root / "other.mp4"
        make_video(other, "smptebars")
        subprocess.run(["ffmpeg", "-v", "error", "-i", source, "-crf", "29", str(output)], check=True)
        self.assertFalse(check_similarity(other, source, [])["duplicate"])
        self.assertTrue(check_similarity(output, "", [source])["duplicate"])
        engine = app.get_workflow_engine()
        engine._append_log = Mock()
        engine.plugins = None
        qa = {"passed": True, "all_gates_passed": True, "verification": {"verified_by_local_model": True}}
        with patch("core.workflow_engine.review_video_with_gemini", return_value=qa), self.assertRaises(_QAFailedRetryable) as ctx:
            engine._exec_local_model_qa("run", self.root, "qa", {"record_pitfall_on_fail": False}, {
                "video": {"video_path": source}, "raw_video": {"raw_video": str(output), "generation_mode": "similar_type"}})
        self.assertFalse(ctx.exception.output["verification"]["verified_by_local_model"])
        self.assertIn("QA-4", ctx.exception.qa_result["failed_gates"])

    def test_dry_run_does_not_verify_presets(self):
        app = self.app
        fixture(app)
        verifier = app.get_preset_verifier()
        before = app.PRESETS.get_style_presets()
        with patch("threading.Thread.start", lambda thread: thread.run()):
            rec = verifier.start_verification(candidate_id="cand_demo", dry_run=True)
        result = verifier.get_verification(rec["id"])
        self.assertEqual(result["status"], "dry_run_ok", result.get("error"))
        self.assertIsNone(result["passed"])
        self.assertEqual(before, app.PRESETS.get_style_presets())
        with self.assertRaises(ValueError):
            verifier.start_verification(candidate_id="cand_demo", character_id="deleted", dry_run=True)

    def test_contradictory_scores(self):
        scores = {f"QA-{i}": "PASS - ok" for i in range(1, 7)}
        scores["QA-2"] = "PASS - FAIL"
        result = validate_strict_qa_result({"passed": True, "scores": scores}, qa_sheet_path=None, raw_video_path=None)
        self.assertFalse(result["passed"])
