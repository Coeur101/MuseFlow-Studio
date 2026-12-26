# -*- coding: utf-8 -*-
"""验证多视角人物包新增导入、去挥手收尾、解绑自动图库注入及全自动第 0 帧两段式管线。"""

from __future__ import annotations

import importlib.util
import io
import json
import shutil
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest.mock import Mock, patch

from PIL import Image

WORK = Path(__file__).resolve().parents[1] / "apps/workflow"
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(WORK))
sys.path.insert(0, str(ROOT))

from core import daily_batch  # noqa: E402
from core.expression_motion_store import DEFAULT_EXPRESSION_COMBOS, DEFAULT_EXPRESSION_MOTIONS  # noqa: E402
from core.persona_pack import _decode_zip_name, import_persona_pack_zip  # noqa: E402
from core.preset_store import DEFAULT_ACTION_PRESETS  # noqa: E402


def _isolated_server(root: Path):
    target = root / "server.py"
    shutil.copy2(WORK / "server.py", target)
    shutil.copytree(WORK / "plugins", root / "plugins", ignore=shutil.ignore_patterns("__pycache__"))
    spec = importlib.util.spec_from_file_location("test_persona_workbench", target)
    app = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(app)
    app.ensure_dirs()
    app.RESOURCES_DIR.mkdir(exist_ok=True)
    app.WEB_DIST_DIR = WORK / "web/dist"
    return app


def _make_jpeg_bytes(color: tuple[int, int, int] = (230, 210, 200), size: tuple[int, int] = (240, 320)) -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", size, color).save(buf, format="JPEG", quality=90)
    return buf.getvalue()


def _build_demo_persona_zip(dst: Path) -> Path:
    names = [
        "persona-demo/01-正面基准.webp",
        "persona-demo/02-左侧脸.webp",
        "persona-demo/03-右侧脸.webp",
        "persona-demo/04-自然浅笑.webp",
        "persona-demo/05-自然露齿.webp",
        "persona-demo/06-松弛状态.webp",
        "persona-demo/07-半身比例.webp",
        "persona-demo/08-全身体型.webp",
    ]
    with zipfile.ZipFile(dst, "w") as zf:
        for idx, name in enumerate(names):
            buf = io.BytesIO()
            Image.new("RGB", (240, 320), (180 + idx * 5, 190, 200)).save(buf, format="WEBP")
            zf.writestr(name, buf.getvalue())
    return dst


class PersonaAndFrame0Tests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.app = _isolated_server(self.root)
        # 写入旧默认人模，验证新增人模不会删除旧默认人模
        (self.app.RESOURCES_DIR / "default_face_model_opt.jpg").write_bytes(_make_jpeg_bytes())

    def test_import_persona_pack_preserves_default_and_prioritizes_new(self):
        # 同时验证未带 UTF-8 标志位的 CP437 中文 ZIP 文件名解码
        fake_info = zipfile.ZipInfo("07-半身比例.webp".encode("utf-8").decode("cp437"))
        fake_info.flag_bits = 0
        self.assertEqual(_decode_zip_name(fake_info), "07-半身比例.webp")

        zpath = _build_demo_persona_zip(self.root / "demo-persona.zip")
        res = import_persona_pack_zip(
            zip_path=zpath,
            characters_dir=self.app.CHARACTERS_DIR,
            load_state_fn=self.app.load_state,
            save_state_fn=self.app.save_state,
            load_packs_fn=self.app.load_character_packs,
            save_packs_fn=self.app.save_character_packs,
            path_to_web_url_fn=self.app.path_to_web_url,
            expression_motions=None,
            character_id="persona_new",
            name="空气刘海测试人模",
            set_preferred=True,
        )
        self.assertEqual(res["tiles_count"], 7)
        self.assertIn("half_body", res["body_ref_paths"])
        self.assertIn("full_body", res["body_ref_paths"])

        chars = self.app.list_all_characters()
        self.assertEqual([c["id"] for c in chars], ["persona_new", "default_base_face"])
        self.assertEqual(chars[0]["layout_type"], "single_portrait")
        self.assertIn("airy bangs", chars[0]["identity_desc"].lower())
        self.assertEqual(len(chars[0]["expression_tiles"]), 7)

    def test_no_waving_goodbye_in_defaults_or_daily_workflow(self):
        for item in DEFAULT_EXPRESSION_MOTIONS:
            if item["id"] == "em_inter_wave_outro":
                self.assertNotIn("挥手", item["name"])
                self.assertIn("NO waving", item["hand_cue_en"])
        for combo in DEFAULT_EXPRESSION_COMBOS:
            self.assertNotIn("em_inter_wave_outro", combo["motion_ids"])
        spin = next(a for a in DEFAULT_ACTION_PRESETS if a["id"] == "act_spin_pose_outro")
        self.assertNotIn("gentle hand wave", spin["prompt"])

        plan = daily_batch.workflow(
            "2026-12-26",
            {"rank": 1, "title": "测试", "video_id": "1234567890", "look": "日常针织", "technique": "固定机位", "beats": ["a", "b", "c", "d", "e"]},
            character_id="persona_new",
        )
        prompt = plan["nodes"][1]["data"]["_override_prompt"]
        self.assertEqual(plan["nodes"][0]["data"]["character_id"], "persona_new")
        self.assertIn("Never end with a goodbye wave", prompt)
        self.assertIn("native hairstyle", prompt)

    def test_unbound_pose_and_cross_video_preset_isolation(self):
        # 注册一条属于旧圣诞视频的 verified 预设，确认不会劫持无关新视频
        self.app.PRESETS.add_style_preset(
            "outfits",
            {
                "name": "圣诞兔女郎套装",
                "tag": "圣诞兔女郎",
                "prompt": "christmas bunny costume",
                "source_type": "douyin_viral",
                "source_candidate_id": "cand_christmas_old",
                "verification": {"status": "passed", "passed": True},
            },
        )
        gacha = self.app.get_gacha_engine()
        char = self.app.list_all_characters()[0]
        variants = gacha._build_card_variants(
            mode="similar_type",
            face_only=False,
            count=2,
            char=char,
            idea="街头轻松手势舞",
            duration=6,
            aspect_ratio="9:16",
            overrides={},
            vivacity_level="natural",
            natural_vivacity=True,
            candidate_id="cand_street_new",
        )
        for v in variants:
            self.assertNotIn("christmas bunny", v["outfit"].lower())
            self.assertEqual(v["outfit_source"], "video_matched")
            self.assertEqual(v["pose_ref_path"], "")

        # 确认对话导演在未手动点选图库时，不自动绑定 pose_refs / costume_refs / motion_ids
        director = self.app.get_chat_director()
        plan = director._heuristic_plan(
            message="按这个风格做两条轻松视频",
            character=char,
            ready_candidates=[],
            preferred_candidate_id="",
            pinned_costumes=[],
            pinned_poses=[],
            rec_costumes=[{"id": "c1", "title": "静态服装"}],
            rec_poses=[{"id": "p1", "title": "僵硬站姿"}],
            auto_launch=False,
        )
        self.assertEqual(plan["costume_refs"], [])
        self.assertEqual(plan["pose_refs"], [])

    def test_full_auto_frame0_pipeline_and_preflight(self):
        zpath = _build_demo_persona_zip(self.root / "demo-persona2.zip")
        import_persona_pack_zip(
            zip_path=zpath,
            characters_dir=self.app.CHARACTERS_DIR,
            load_state_fn=self.app.load_state,
            save_state_fn=self.app.save_state,
            load_packs_fn=self.app.load_character_packs,
            save_packs_fn=self.app.save_character_packs,
            path_to_web_url_fn=self.app.path_to_web_url,
            expression_motions=None,
            character_id="persona_auto",
            name="全自动测试人模",
            set_preferred=True,
        )
        self.app.load_settings = lambda: {
            "auto_extract_viral_assets": False,
            "gemini_cli_bin": "agy",
            "gemini_model": "",
            "muse2api_base_url": "http://127.0.0.1:18610",
            "muse2api_key": "test-key",
            "default_sync_prompt": "",
        }
        engine = self.app.get_workflow_engine()
        engine._append_log = Mock()
        face = engine._exec_character_model("n_face", {})
        self.assertEqual(face["character_id"], "persona_auto")

        mock_client = Mock()

        def fake_frame0(**kwargs):
            out = Path(kwargs["output_path"])
            out.parent.mkdir(parents=True, exist_ok=True)
            out.write_bytes(_make_jpeg_bytes((210, 220, 230)))
            return {"task_id": "img_1", "output_path": str(out), "bytes": out.stat().st_size}

        mock_client.generate_frame0_image.side_effect = fake_frame0
        engine.make_muse_client = lambda: mock_client

        lean_prompt = (
            "Single continuous full-frame 9:16 vertical video, 6s, 720p. "
            "Tightly lock her exact face shape, facial features, teeth, smile, facial expressions, and native wispy bangs "
            "strictly to @Image1 (no generic influencer face, no turnaround collage). "
            "Remove all on-screen text, captions, and watermarks completely. "
            "Douyin smartphone footage with natural shadow grain, subtle focus breathing, and sparse natural movement; "
            "never end with a goodbye wave."
        )
        run_dir = self.root / "run_f0"
        style_out = engine._exec_style_transform(
            {
                "generation_mode": "similar_type",
                "outfit": "日常白针织",
                "background": "自然窗边客厅",
                "makeup": "清透日常妆",
                "duration": 6,
            }
        )
        with (
            patch(
                "core.workflow_engine.design_frame0_prompt_with_gemini",
                return_value={
                    "frame0_prompt_en": "raw smartphone portrait of @Image1",
                    "framing_plan_zh": "平视半身固定机位",
                    "five_anchors_zh": "空气刘海微卷发+白针织",
                },
            ) as mock_design,
            patch(
                "core.workflow_engine.write_muse_prompt_with_gemini",
                return_value={"final_prompt": lean_prompt, "type_breakdown_zh": "ok", "choreography_zh": "ok"},
            ) as mock_write,
        ):
            out = engine._exec_cli_prompt(
                "run_f0",
                "n_prompt",
                {"engine": "cli", "auto_frame0": True},
                {"face": face, "style": style_out},
                run_dir=run_dir,
            )

        self.assertEqual(mock_design.call_count, 1)
        self.assertEqual(mock_client.generate_frame0_image.call_count, 1)
        self.assertTrue(Path(out["frame0_image"]).is_file())
        self.assertEqual(mock_write.call_args.kwargs["frame0_image_path"], Path(out["frame0_image"]))
        self.assertTrue(out["preflight_ok"])

        # 验证离线规则兜底也能通过全部避坑预检
        rule_prompt = self.app.build_rule_prompt(
            character=face,
            outfit_text="日常浅色针织开衫",
            background_text="自然光客厅窗边",
            makeup_text="清透淡妆",
            choreography_text="",
            duration=6,
            aspect_ratio="9:16",
            generation_mode="similar_type",
            face_only=False,
        )
        ok, _log, violations = engine.pitfalls.preflight(rule_prompt, generation_mode="similar_type")
        self.assertTrue(ok, f"preflight violations: {violations}")
        self.assertIn("NO goodbye waving", rule_prompt)


if __name__ == "__main__":
    unittest.main()
