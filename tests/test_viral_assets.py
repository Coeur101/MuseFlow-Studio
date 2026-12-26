# -*- coding: utf-8 -*-
"""单元测试：抖音爆款四维参考素材提炼入库 + 参考验证闭环 + Flow/Muse 修复回归测试。"""
import json
import socket
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "apps/api"), str(ROOT / "apps/workflow")]

from core.expression_motion_store import ExpressionMotionStore
from core.preset_store import PresetStore
from core.viral_asset_extractor import PresetVerificationManager, extract_viral_assets_from_candidate


class ViralAssetAndFixesTests(unittest.TestCase):
    def _make_sample_mp4(self, path: Path, duration: int = 4) -> None:
        subprocess.run(
            [
                "ffmpeg", "-v", "error", "-y",
                "-f", "lavfi", "-i", f"color=pink:s=360x640:d={duration}",
                "-f", "lavfi", "-i", f"sine=frequency=440:duration={duration}",
                "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac",
                str(path),
            ],
            check=True,
        )

    def test_extract_viral_4_dimensions_and_dedupe(self):
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as root:
            d = Path(root)
            vid = d / "viral_demo.mp4"
            self._make_sample_mp4(vid, duration=4)
            presets = PresetStore(d)
            motions = ExpressionMotionStore(d, lambda p: f"/files/{Path(p).name}")
            refs_dir = d / "preset_refs"

            fake_json = json.dumps(
                {
                    "overall_vibe_zh": "圣诞纯欲甜妹变装氛围，动作轻快眼神灵动",
                    "outfit": {
                        "tag": "圣诞甜妹",
                        "name": "樱桃红毛绒露肩圣诞短裙",
                        "summary_zh": "红白毛绒露肩短裙搭配兔耳发箍，节日甜妹氛围拉满",
                        "prompt_en": "Style her outfit inspired by this viral look: cherry-red velvet off-shoulder mini dress with fluffy white fur trim.",
                        "best_frame_sec": 2.0,
                    },
                    "makeup": {
                        "tag": "微醺纯欲",
                        "name": "清透冬日微醺苹果红妆",
                        "summary_zh": "透亮水光底妆配鼻尖微红腮红与水光粉唇",
                        "prompt_en": "soft rosy apple blush across cheeks and nose tip with glossy berry-pink lips",
                        "best_frame_sec": 1.2,
                    },
                    "expression": {
                        "tag": "俏皮眨眼",
                        "name": "甜笑眨眼配歪头拉丝眼神",
                        "summary_zh": "开场温柔浅笑切卡点俏皮眨眼，结尾灿烂露齿笑",
                        "beat_arc_zh": "温柔浅笑 → 卡点俏皮眨眼 → 灿烂露齿收尾",
                        "prompt_en": "Maintain bright direct eye contact strictly locking facial anatomy and teeth to @Image1 with a playful beat-synced wink.",
                        "best_frame_sec": 1.5,
                    },
                    "action": {
                        "tag": "圣诞变装",
                        "name": "双手比兔耳加律动挥手舞",
                        "summary_zh": "双手抬至头侧点兔耳，重拍变装后双臂轻快左右挥手",
                        "prompt_en": "Raise both hands playfully near head like bunny ears on beat 1, then bounce smoothly with cheerful two-hand waves.",
                        "clip_start_sec": 0.5,
                        "clip_duration_sec": 3.0,
                        "best_frame_sec": 2.5,
                    },
                },
                ensure_ascii=False,
            )

            cand = {
                "id": "cand_test01",
                "title": "圣诞预告 #变装",
                "url": "https://v.douyin.com/demo123/",
                "local_video": str(vid),
                "sheet_path": "",
                "duration": 4.0,
            }

            with patch("core.viral_asset_extractor._run_cli_headless", return_value=(fake_json, {"cli_kind": "agy", "model": "test"})):
                res1 = extract_viral_assets_from_candidate(
                    candidate=cand,
                    presets=presets,
                    expression_motions=motions,
                    refs_dir=refs_dir,
                    cli_bin="agy",
                    model="test",
                )
                # 第二次重复提炼同一爆款应幂等去重而非重复写入
                res2 = extract_viral_assets_from_candidate(
                    candidate=cand,
                    presets=presets,
                    expression_motions=motions,
                    refs_dir=refs_dir,
                    cli_bin="agy",
                    model="test",
                )

            self.assertEqual(set(res1["items"].keys()), {"outfits", "makeups", "expressions", "actions"})
            self.assertIsNotNone(res1["motion_clip"])
            for k in ("outfits", "makeups", "expressions", "actions"):
                self.assertEqual(res1["items"][k]["id"], res2["items"][k]["id"])
                p = Path(res1["items"][k]["ref_image_path"])
                self.assertTrue(p.exists() and p.stat().st_size > 1000)

            all_styles = presets.get_style_presets()
            mk = next(x for x in all_styles["makeups"] if x["id"] == res1["items"]["makeups"]["id"])
            self.assertIn("bone structure", mk["prompt"].lower())
            self.assertEqual(mk["source_type"], "douyin_viral")
            self.assertEqual(mk["source_candidate_id"], "cand_test01")
            # 确保没有重复条目
            outfits_for_cand = [x for x in all_styles["outfits"] if x.get("source_candidate_id") == "cand_test01"]
            self.assertEqual(len(outfits_for_cand), 1)
            clips_for_cand = [x for x in motions.list_items() if x.get("source_candidate_id") == "cand_test01"]
            self.assertEqual(len(clips_for_cand), 1)

    def test_preset_verification_manager_end_to_end_mocked(self):
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as root:
            d = Path(root)
            face = d / "face.jpg"
            face.write_bytes(b"\xff\xd8\xff\xe0face")
            sample_out = d / "generated.mp4"
            self._make_sample_mp4(sample_out, duration=4)

            presets = PresetStore(d)
            motions = ExpressionMotionStore(d, lambda p: p)
            o = presets.add_style_preset("outfits", {"tag": "测试", "name": "测试穿搭", "prompt": "Cream knit top", "source_candidate_id": "cand_v1", "source_type": "douyin_viral"})
            m = presets.add_style_preset("makeups", {"tag": "测试", "name": "测试妆容", "prompt": "Keep her exact facial bone structure unchanged with peach blush", "source_candidate_id": "cand_v1", "source_type": "douyin_viral"})

            state = {"candidates": [{"id": "cand_v1", "title": "测试爆款", "extracted_assets": {"items": {"outfits": {"id": o["id"]}, "makeups": {"id": m["id"]}}}}]}
            lock = threading.RLock()

            fake_client = Mock()
            def fake_run_video_edit(**kwargs):
                Path(kwargs["output_path"]).write_bytes(sample_out.read_bytes())
                return {"ok": True}
            fake_client.run_video_edit.side_effect = fake_run_video_edit

            fake_qa = {
                "passed": True,
                "all_gates_passed": True,
                "scores": {f"QA-{i}": "PASS - ok" for i in range(1, 7)},
                "summary_zh": "人模锁定与服装妆容参考高度一致，6/6 PASS",
                "failed_gates": [],
            }

            mgr = PresetVerificationManager(
                data_dir=d,
                presets=presets,
                expression_motions=motions,
                list_characters_fn=lambda: [{"id": "default_base_face", "name": "默认人模", "path": str(face)}],
                load_settings_fn=lambda: {"gemini_cli_bin": "agy", "gemini_model": "test", "verify_video_model": "gemini-omni-1.2-flash"},
                load_state_fn=lambda: state,
                save_state_fn=lambda s: None,
                state_lock=lock,
                make_muse_client_fn=lambda: fake_client,
                build_rule_prompt_fn=lambda **kw: f"VERIFY_PROMPT {kw['outfit_text']} {kw['makeup_text']}",
                path_to_web_url_fn=lambda p: f"/files/{Path(p).name}" if p else "",
            )

            with patch("core.viral_asset_extractor.review_video_with_gemini", return_value=fake_qa):
                ver = mgr.start_verification(candidate_id="cand_v1", video_model="gemini-omni-1.2-flash", duration=5)
                for _ in range(80):
                    cur = mgr.get_verification(ver["id"])
                    if cur and cur["status"] != "running":
                        break
                    time.sleep(0.1)

            self.assertEqual(cur["status"], "passed")
            self.assertTrue(cur["passed"])
            updated_o = presets.get_style_preset("outfits", o["id"])
            updated_m = presets.get_style_preset("makeups", m["id"])
            self.assertEqual(updated_o["verification"]["status"], "passed")
            self.assertEqual(updated_m["verification"]["status"], "passed")
            self.assertEqual(state["candidates"][0]["extracted_assets"]["last_verification"]["status"], "passed")

    def test_muse_engine_dynamic_cdp_port_fallback(self):
        from config import Config
        from engine import MuseEngine
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as root:
            sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            sock.bind(("127.0.0.1", 0))
            sock.listen(1)
            busy_port = sock.getsockname()[1]
            try:
                cfg = Config(base_dir=root, cdp_port=busy_port)
                eng = MuseEngine(cfg)
                picked = eng._pick_cdp_port()
                self.assertNotEqual(picked, busy_port)
                self.assertGreater(picked, 0)
                self.assertEqual(eng._current_cdp_port(), picked)
            finally:
                sock.close()

    def test_flow_credit_auto_approval_and_vertical_more_menu(self):
        from playwright.sync_api import sync_playwright
        from config import Config
        from providers.flow import FlowProvider
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as root, sync_playwright() as pw:
            cfg = Config(base_dir=root)
            browser = pw.chromium.launch(executable_path=cfg.chromium, headless=True)
            page = browser.new_page()
            html = """
            <div role="radiogroup" class="choice-container">
              <div role="radio" class="option-row" aria-checked="false" onclick="this.setAttribute('aria-checked','true'); window._approved='once'">批准</div>
              <div role="radio" class="option-row" aria-checked="false" onclick="this.setAttribute('aria-checked','true'); window._approved='always'">在项目中一律批准</div>
            </div>
            <flow-video-tile>
              <button class="download-button" style="display:none" aria-label="下载">download</button>
              <button aria-label="更多选项" onclick="document.getElementById('m1').style.display='block'">more</button>
            </flow-video-tile>
            <div id="m1" style="display:none">
              <button role="menuitem" onmouseover="document.getElementById('m2').style.display='block'">download 下载</button>
            </div>
            <div id="m2" style="display:none">
              <button role="menuitem" onclick="window._picked='gif'">270p GIF 动画</button>
              <button role="menuitem" onclick="window._picked='720p'">720p 原始尺寸</button>
            </div>
            """
            page.set_content(html)
            self.assertTrue(FlowProvider._approve_credit_prompt(page, min_groups=0))
            self.assertEqual(page.evaluate("window._approved"), "always")
            # 已选中后不再重复点击
            self.assertFalse(FlowProvider._approve_credit_prompt(page, min_groups=0))
            # 隐藏直接下载按钮时自动走 更多选项 -> 下载 -> 720p 原始尺寸
            self.assertTrue(FlowProvider._trigger_tile_download(page, 0, "720p"))
            self.assertEqual(page.evaluate("window._picked"), "720p")
            browser.close()

    def test_ai_director_persists_style_provenance_and_rationale(self):
        from unittest.mock import Mock
        from apps.workflow.core.chat_director import WorkflowChatDirector
        from apps.workflow.core.gacha_engine import GachaBatchEngine
        from apps.workflow.core.pose_gallery import PoseGalleryStore
        from apps.workflow.core.preset_store import PresetStore

        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as root:
            data_dir = Path(root)
            presets = PresetStore(data_dir)
            pose_gallery = PoseGalleryStore(data_dir)
            expr_store = ExpressionMotionStore(data_dir, lambda p: p)

            face_img = data_dir / "face.jpg"
            face_img.write_bytes(b"\xff\xd8\xff\xe0test")
            chars = [{"id": "default_base_face", "name": "测试人模", "path": str(face_img), "preview_url": "/face.jpg", "expression_tiles": []}]

            gacha = GachaBatchEngine(
                data_dir=data_dir,
                outputs_dir=data_dir / "outputs",
                presets=presets,
                pose_gallery=pose_gallery,
                expression_motions=expr_store,
                get_workflow_engine_fn=lambda: Mock(),
                list_characters_fn=lambda: chars,
                load_state_fn=lambda: {"candidates": [], "jobs": []},
                load_settings_fn=lambda: {"gemini_cli_bin": "agy", "gemini_model": ""},
                path_to_web_url_fn=lambda p: p,
            )
            director = WorkflowChatDirector(
                data_dir=data_dir,
                pose_gallery=pose_gallery,
                get_gacha_engine_fn=lambda: gacha,
                list_characters_fn=lambda: chars,
                load_state_fn=lambda: {"candidates": [], "jobs": []},
                load_settings_fn=lambda: {"gemini_cli_bin": "agy", "gemini_model": ""},
                expression_motions=expr_store,
            )

            res = director.chat(
                {
                    "message": "帮我做一个同类二创穿搭视频，不要启动，先建好工作流给我看",
                    "character_id": "default_base_face",
                    "use_cli": False,
                    "auto_launch": False,
                }
            )
            wf = res["workflow"]
            self.assertIsNotNone(wf)
            n_style = next(n for n in wf["nodes"] if n["type"] == "style_transform")
            sd = n_style["data"]

            self.assertTrue(sd.get("ai_built"))
            self.assertIn("同类二创穿搭", sd.get("source_user_request", ""))
            self.assertTrue(sd.get("ai_rationale_zh"))
            # 服装、背景、妆容、表情、动作均需完整写入来源、中文名与预设 ID（或图库参考图）
            self.assertTrue(sd.get("outfit"))
            self.assertTrue(sd.get("outfit_label"))
            self.assertIn(sd.get("outfit_source"), ("gallery_ref", "viral_extract", "preset", "custom"))
            self.assertTrue(sd.get("background"))
            self.assertTrue(sd.get("background_label"))
            self.assertTrue(sd.get("background_preset_id"))
            self.assertIn(sd.get("background_source"), ("viral_extract", "preset"))
            self.assertTrue(sd.get("makeup"))
            self.assertTrue(sd.get("makeup_label"))
            self.assertTrue(sd.get("makeup_preset_id"))
            self.assertIn(sd.get("makeup_source"), ("viral_extract", "preset"))
            self.assertTrue(sd.get("expression"))
            self.assertTrue(sd.get("expression_preset_ids"))
            self.assertTrue(sd.get("action"))
            self.assertTrue(sd.get("action_preset_ids"))

    def test_flow_safety_sanitizer_soft_and_strict(self):
        from apps.workflow.core.flow_safety import (
            is_flow_policy_rejection,
            is_risky_expression_tile_label,
            sanitize_prompt_for_flow,
        )

        self.assertTrue(
            is_flow_policy_rejection("muse2api 任务失败 (progress=45): Google Flow 拒绝生成：此生成内容可能违反平台安全政策")
        )
        self.assertFalse(is_flow_policy_rejection("muse2api 轮询超时"))
        self.assertTrue(is_risky_expression_tile_label("害羞咬唇笑"))
        self.assertFalse(is_risky_expression_tile_label("灿烂露齿笑"))

        # 普通干净提示词应原样透传，不做无谓改动
        clean = "A single continuous 9:16 video of an adult woman smiling warmly in a sunlit studio."
        out_clean, notes_clean = sanitize_prompt_for_flow(clean, strict=False)
        self.assertEqual(out_clean, clean)
        self.assertEqual(notes_clean, [])

        # 含真实线上触发拒审的高危词组合：温和降敏 + 强降敏应分别精准改写且保留参考图占位符
        risky = (
            "Star the exact young East Asian woman from 第1张参考图 with full youthful cheeks and plump lips. "
            "She wears a festive red-and-white Christmas bunny two-piece set with a halter crop top bordered along the bust, "
            "a pleated mini skirt with sheer white apron and over-the-knee stockings inside a Korean bedroom with a tidy bed edge. "
            "She gives an innocent gaze and shy lip-biting smile during hip sways and a one-leg kick pose."
        )
        soft_out, soft_notes = sanitize_prompt_for_flow(risky, strict=False)
        self.assertIn("第1张参考图", soft_out)
        self.assertIn("adult East Asian woman", soft_out)
        for banned in ("young East Asian", "along the bust", "mini skirt", "sheer", "over-the-knee stockings", "lip-biting", "innocent"):
            self.assertNotIn(banned, soft_out.lower())
        self.assertTrue(len(soft_notes) >= 5)

        strict_out, strict_notes = sanitize_prompt_for_flow(risky, strict=True)
        for banned_strict in ("bedroom", "bed edge", "hip sways", "one-leg kick", "bunny"):
            self.assertNotIn(banned_strict, strict_out.lower())
        self.assertIn("Modest Everyday Fashion & Safety Guardrail", strict_out)
        self.assertTrue(len(strict_notes) > len(soft_notes))

    def test_workflow_engine_flow_policy_auto_retry_without_cross_provider(self):
        from unittest.mock import Mock
        from apps.workflow.core.muse_client import OMNI
        from apps.workflow.core.workflow_engine import WorkflowEngine

        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as root:
            d = Path(root)
            face = d / "face.jpg"
            tile_smile = d / "tile_smile.jpg"
            tile_bite = d / "tile_bite.jpg"
            for p in (face, tile_smile, tile_bite):
                p.write_bytes(b"\xff\xd8\xff\xe0img")

            calls: list[dict] = []

            class FakeMuseClient:
                base_url = "http://127.0.0.1:18610"

                def run_video_edit(self, **kwargs):
                    calls.append(kwargs)
                    if len(calls) == 1:
                        raise RuntimeError(
                            "muse2api 任务失败 (progress=45): Google Flow 拒绝生成：此生成内容可能违反平台安全政策，请调整服装/提示词或切换 Muse Video 2.0"
                        )
                    kwargs["output_path"].write_bytes(b"\x00\x00\x00\x18ftypmp42")
                    return {"task_id": "flow_retry_ok", "output_path": str(kwargs["output_path"]), "bytes": 12}

            eng = WorkflowEngine.__new__(WorkflowEngine)
            eng.make_muse_client = lambda: FakeMuseClient()
            eng.load_muse_media_cache = None
            eng.plugins = None
            eng.path_to_web_url = lambda p: f"/files/{Path(p).name}"
            eng._check_cancelled = lambda rid: None
            logs: list[str] = []
            eng._append_log = lambda rid, nid, msg: logs.append(msg)
            eng._set_node_state = lambda *a, **kw: None
            eng.fetch_muse_media = Mock(side_effect=AssertionError("禁止跨平台调用 Muse 云端找回"))

            res = eng._exec_muse_generate(
                run_id="run_test_flow_retry",
                run_dir=d,
                node_id="n_muse",
                data={"video_model": OMNI, "video_resolution": "720p", "duration": 7, "aspect_ratio": "9:16"},
                inputs={
                    "face": {"character_path": str(face)},
                    "prompt": {
                        "generation_mode": "similar_type",
                        "prompt": "young East Asian woman wearing mini skirt in a bedroom with shy lip-biting smile",
                        "duration": 7,
                        "aspect_ratio": "9:16",
                        "picked_expression_tiles": [
                            {"label": "灿烂露齿笑", "path": str(tile_smile)},
                            {"label": "害羞咬唇笑", "path": str(tile_bite)},
                        ],
                    },
                },
            )
            self.assertEqual(len(calls), 2)
            # 两次都在 Google Flow 上运行，绝不跨切到 Muse 2.0
            self.assertEqual(calls[0]["video_model"], OMNI)
            self.assertEqual(calls[1]["video_model"], OMNI)
            self.assertTrue(calls[1].get("flow_strict_safety"))
            # 第二次重试已自动剔除「害羞咬唇笑」表情贴图并做强降敏改写
            self.assertEqual(len(calls[0]["extra_face_paths"]), 2)
            self.assertEqual(len(calls[1]["extra_face_paths"]), 1)
            self.assertEqual(calls[1]["extra_face_paths"][0], tile_smile)
            self.assertNotIn("bedroom", calls[1]["prompt"].lower())
            self.assertNotIn("lip-biting", calls[1]["prompt"].lower())
            self.assertEqual(res["task_id"], "flow_retry_ok")
            self.assertTrue(any("安全自愈成功" in line for line in logs))


if __name__ == "__main__":
    unittest.main()
