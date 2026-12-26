"""所有生成请求使用本地替身。浏览器测试拦截整个网络，不使用真实账号。"""
import asyncio
import json
import time
import base64
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT/"apps/api"), str(ROOT/"apps/workflow")]
STATE = tempfile.TemporaryDirectory()
os.environ.update(MUSE2API_HOME=STATE.name, MUSE2API_PROFILE_ROOT=STATE.name, MUSE2API_KEY="test-only")
import app
from core.muse_client import Muse2APIClient, MUSE, OMNI, video_options
from core.workflow_engine import WorkflowEngine
from core.gacha_engine import GachaBatchEngine
from providers.flow import prepare
from fastapi import HTTPException


class VideoTests(unittest.TestCase):
    def test_unsupported_model_and_unbound_project(self):
        for model, expected in (("invalid",422),(OMNI,409)):
            with self.assertRaises(HTTPException) as ctx:
                asyncio.run(app.create_video(app.VideoRequest(model=model, prompt="测试")))
            self.assertEqual(ctx.exception.status_code, expected)

    def test_legacy_muse(self):
        with patch.object(app, "_run_generation", return_value=({"filename":"a.mp4","size":56,"kind":"video"},"test")), \
             patch.object(app, "media_url", return_value="/v1/media/a.mp4"):
            created = asyncio.run(app.create_video(app.VideoRequest(model=MUSE, prompt="测试")))
            for _ in range(120):
                task = app.get_video(created["id"])
                if task["status"] in ("completed","failed"):
                    break
                time.sleep(.05)
            self.assertEqual((task["provider"],task["status"]), ("muse","completed"), task.get("error"))

    def test_invalid_flow(self):
        for kw in ({"duration":16},{"aspect_ratio":"1:1"},{"video_mode":"edit"},{"images":["file:///local"]},{"resolution":"4k"}):
            with self.assertRaises(HTTPException):
                prepare(app.VideoRequest(model=OMNI,prompt="测试",**kw),Path(STATE.name))

    def test_edit_keeps_order(self):
        files = ["data:image/png;base64," + base64.b64encode(x).decode() for x in (b"portrait",b"costume")]
        req = app.VideoRequest(model=OMNI, prompt="测试", duration=15, video_mode="edit",
                               videos=["data:video/mp4;base64,bW90aW9u"], images=files)
        with tempfile.TemporaryDirectory() as tmp:
            opts = prepare(req, Path(tmp))
            self.assertEqual(opts["video_mode"], "edit")
            self.assertEqual([p.read_bytes() for p in opts["files"]], [b"motion",b"portrait",b"costume"])

    def test_workflow_client(self):
        face = Path(STATE.name)/"face.jpg"
        face.write_bytes(b"test")
        client = Muse2APIClient("http://127.0.0.1:1","test")
        posted = []
        def req(path, **kwargs):
            if path == "/v1/models":
                return app.models()
            posted.append(kwargs["payload"])
            return {"id": "flow01"}
        client.request_json = req
        client.poll_video_task = Mock(return_value={})
        for model in [OMNI,MUSE]:
            client.run_video_edit(video_path=None, face_path=face, prompt="@Image1", duration=5,
                                  aspect_ratio="9:16",output_path=face,log_fn=lambda _:None,
                                  video_model=model, video_resolution="360p", poll_interval=0)
        self.assertEqual(posted[0]["model"],OMNI)
        self.assertEqual(posted[0]["resolution"],"360p")
        self.assertEqual(posted[1]["model"],MUSE)
        self.assertNotIn("resolution",posted[1])
        self.assertEqual(video_options({}, 10, "9:16")["video_model"], MUSE)

    def test_no_cross_provider_recovery(self):
        face = Path(STATE.name)/"face.jpg"
        face.write_bytes(b"test")
        eng = object.__new__(WorkflowEngine)
        eng.make_muse_client = Mock()
        eng.make_muse_client.return_value.run_video_edit.side_effect = RuntimeError("timeout")
        eng.fetch_muse_media = Mock()
        eng.load_muse_media_cache = Mock()
        data = {"video_model":OMNI,"generation_mode":"similar_type"}
        inputs = {"face":{"character_path":str(face)},"prompt":{"prompt":"测试"}}
        with self.assertRaisesRegex(RuntimeError,"timeout"):
            eng._exec_muse_generate("r", Path(STATE.name), "n", data, inputs)
        eng.fetch_muse_media.assert_not_called()
        eng.load_muse_media_cache.assert_not_called()

    def test_batch_graph(self):
        eng = object.__new__(GachaBatchEngine)
        nodes, _ = eng._build_card_graph(mode="similar_type", character={"id":"c"},candidate_id="",
                    douyin_url="", variant={"video_model":OMNI,"video_resolution":"360p"})
        node = next(n for n in nodes if n["id"]=="n_muse")
        self.assertEqual(node["data"]["video_model"],OMNI)
        self.assertFalse(node["data"]["auto_cloud_recover"])

    def test_browser_to_content(self):
        from playwright.sync_api import sync_playwright
        with tempfile.TemporaryDirectory() as root, sync_playwright() as pw:
            tmp = Path(root)
            video = tmp / "video.mp4"
            subprocess.run(["ffmpeg","-v","error","-f","lavfi","-i","color=navy:s=360x640:d=3","-c:v","libx264",str(video)],check=True)
            encoded = base64.b64encode(video.read_bytes()).decode()
            browser = pw.chromium.launch(executable_path=app.CFG.chromium, headless=True)
            page = browser.new_page()
            project = page.url
            html = """<form><textarea></textarea><button type=button>Omni Flash 1.2 3s 9:16 360p x1</button>
            <button type=button onclick="const a=document.createElement('a');a.download='result.mp4';
            const card=document.createElement('article');card.dataset.prompt='测试';
            card.append(document.createElement('video'));
            const bytes=Uint8Array.from(atob('"""+encoded+"""'),c=>c.charCodeAt(0));
            a.href=window.URL.createObjectURL(new Blob([bytes],{type:'video/mp4'}));
            card.append(a);document.body.append(card)">Generate</button></form>"""
            page.on("pageerror", lambda e:print(str(e)[:180]))
            page.route("**/*", lambda route:route.abort())
            page.set_content(html)
            service = app.FlowProvider(app.CFG, app.store)
            service._page = lambda:page
            service.project = project
            service.automatic = True
            service.enqueue = Mock()
            req = app.VideoRequest(model=OMNI, prompt="测试", duration=3, resolution="360p")
            created = service.submit(req)
            command = service.enqueue.call_args.args[0]
            original = page.wait_for_timeout
            count = 0
            def bounded(ms):
                nonlocal count
                count += 1
                self.assertLess(count,10,(service.message, service._result_links(page, "测试"),page.locator("article").count()))
                original(ms)
            page.wait_for_timeout = bounded
            service._run(*command[1:])
            task = app.get_video(created["id"])
            self.assertEqual(task["status"],"completed")
            self.assertEqual(task["provider"],"flow")
            self.assertEqual(Path(app.get_video_content(created["id"]).path).read_bytes(),video.read_bytes())
            browser.close()

    def test_flow_browser_cmd_avoids_automation_flags(self):
        from config import Config
        with tempfile.TemporaryDirectory() as root:
            cfg = Config(base_dir=root)
            cfg.ensure_dirs()
            service = app.FlowProvider(cfg, app.store)
            cmd = service._browser_cmd(19999)
            self.assertEqual(cmd[0], cfg.chromium)
            self.assertIn("--remote-debugging-port=19999", cmd)
            self.assertIn("--remote-debugging-address=127.0.0.1", cmd)
            self.assertIn(f"--user-data-dir={service.root / 'browser'}", cmd)
            self.assertEqual(cmd[-1], "https://flow.google.com/")
            for forbidden in ("--enable-automation", "--remote-debugging-pipe", "--no-sandbox", "--disable-sync", "--disable-extensions"):
                self.assertNotIn(forbidden, cmd)

    def test_flow_project_url_matches_new_and_legacy_domains(self):
        from providers.flow import PROJECT
        self.assertIsNotNone(PROJECT.fullmatch("https://flow.google.com/project/9d064932-303f-47ee-a2e6-f65a10ddf87f"))
        self.assertIsNotNone(PROJECT.fullmatch("https://flow.google.com/project/9d064932-303f-47ee-a2e6-f65a10ddf87f/"))
        self.assertIsNotNone(PROJECT.fullmatch("https://labs.google/fx/tools/flow/project/abc_123"))
        self.assertIsNone(PROJECT.fullmatch("https://flow.google.com/"))
        self.assertIsNone(PROJECT.fullmatch("https://flow.google.com/academy"))

    def test_flow_native_browser_open_and_lazy_cdp(self):
        from config import Config
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as root:
            cfg = Config(base_dir=root)
            cfg.ensure_dirs()
            service = app.FlowProvider(cfg, app.store)
            orig_cmd = service._browser_cmd
            service._browser_cmd = lambda port: [orig_cmd(port)[0], "--headless=new", *orig_cmd(port)[1:-1], "about:blank"]
            try:
                service._open_browser()
                self.assertIsNotNone(service.proc)
                self.assertIsNone(service.proc.poll())
                # 登录阶段不得挂载 Playwright，避免触发 Google 不安全浏览器检测。
                self.assertIsNone(service.browser)
                self.assertIsNone(service.driver)
                page = service._page()
                self.assertIsNotNone(service.browser)
                self.assertFalse(page.evaluate("navigator.webdriver"))
            finally:
                service._close_browser()
                self.assertIsNone(service.proc)

    def test_director_chat_preserves_google_flow_and_waits_before_launch(self):
        from core.chat_director import WorkflowChatDirector
        from core.preset_store import PresetStore
        from core.pose_gallery import PoseGalleryStore
        from core.expression_motion_store import ExpressionMotionStore
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as root:
            d = Path(root)
            face = d / "face.jpg"
            face.write_bytes(b"\xff\xd8\xff\xe0test")
            chars = [{"id": "char_1", "name": "测试人模", "path": str(face), "preview_url": "/face.jpg", "expression_tiles": []}]
            presets = PresetStore(d)
            pose_gallery = PoseGalleryStore(d)
            motions = ExpressionMotionStore(d, lambda p: p)
            gacha = GachaBatchEngine(
                data_dir=d,
                outputs_dir=d / "outputs",
                presets=presets,
                pose_gallery=pose_gallery,
                expression_motions=motions,
                get_workflow_engine_fn=lambda: Mock(),
                list_characters_fn=lambda: chars,
                load_state_fn=lambda: {"candidates": []},
                load_settings_fn=lambda: {"gemini_cli_bin": "agy", "gemini_model": ""},
                path_to_web_url_fn=lambda p: p,
            )
            director = WorkflowChatDirector(
                data_dir=d,
                pose_gallery=pose_gallery,
                get_gacha_engine_fn=lambda: gacha,
                list_characters_fn=lambda: chars,
                load_state_fn=lambda: {"candidates": []},
                load_settings_fn=lambda: {"gemini_cli_bin": "agy", "gemini_model": ""},
                expression_motions=motions,
            )
            res = director.chat({
                "message": "按甜妹居家手势舞做同类二创，抽 2 张",
                "character_id": "char_1",
                "video_model": OMNI,
                "video_resolution": "360p",
                "use_cli": False,
            })
            # 默认先创建工作流供确认，不直接启动视频生成
            self.assertIsNone(res["batch"])
            wf = res["workflow"]
            self.assertIsNotNone(wf)
            self.assertEqual(res["plan"]["video_model"], OMNI)
            self.assertEqual(res["plan"]["video_resolution"], "360p")
            n_muse = next(n for n in wf["nodes"] if n["type"] == "muse_generate")
            self.assertEqual(n_muse["data"]["video_model"], OMNI)
            self.assertEqual(n_muse["data"]["video_resolution"], "360p")
            self.assertFalse(n_muse["data"]["auto_cloud_recover"])
            # 确认后基于工作流启动抽卡时，Google Flow 模型参数完整透传到每张卡节点
            with patch.object(gacha, "_run_batch_thread"):
                batch = gacha.start_batch_from_workflow(
                    wf["id"], count=1, video_model=OMNI, video_resolution="360p", dry_run=True
                )
            self.assertEqual(batch["video_model"], OMNI)
            self.assertEqual(batch["video_resolution"], "360p")
            card_muse = next(n for n in batch["cards"][0]["nodes"] if n["type"] == "muse_generate")
            self.assertEqual(card_muse["data"]["video_model"], OMNI)
            self.assertEqual(card_muse["data"]["video_resolution"], "360p")
            self.assertFalse(card_muse["data"]["auto_cloud_recover"])

    def test_costume_pose_motion_references_are_soft_human_guidance(self):
        from core import gemini_cli
        import importlib.util
        spec = importlib.util.spec_from_file_location(
            "expression_motion_plugin",
            ROOT / "apps/workflow/plugins/expression_motion_plugin.py",
        )
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)

        syn = mod.run(
            {
                "items": [{"id": "m1", "name": "自然微笑", "duration_sec": 3.0, "muscle_cue_en": "soft natural smile", "hand_cue_en": "relaxed hand sway"}],
                "duration": 8,
                "vivacity_level": "natural",
            },
            {"insert_breathing_bridges": True, "enforce_anatomy_only_image_rule": True},
            {},
        )
        block = syn["prompt_block_en"]
        self.assertNotIn("strictly follow every second", block)
        self.assertIn("reference", block.lower())
        self.assertIn("biomechanics", block.lower())

        captured = {}
        def fake_cli(**kwargs):
            captured["prompt"] = kwargs["prompt_text"]
            return '{"type_breakdown_zh":"t","choreography_zh":"c","captions_detected":"无","final_prompt":"ok"}', {"cli_kind": "agy"}

        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as root:
            d = Path(root)
            face = d / "face.jpg"
            cos = d / "cos.jpg"
            pose = d / "pose.jpg"
            for p in (face, cos, pose):
                p.write_bytes(b"\xff\xd8\xff\xe0img")
            with patch.object(gemini_cli, "_run_cli_headless", side_effect=fake_cli):
                gemini_cli.write_muse_prompt_with_gemini(
                    cli_bin="agy",
                    model="",
                    ref_sheet_path=None,
                    face_model_path=face,
                    character_desc="natural woman",
                    character_layout="single_portrait",
                    outfit_text="knit sweater",
                    background_text="bright room",
                    makeup_text="light makeup",
                    duration=8,
                    aspect_ratio="9:16",
                    active_pitfalls=[],
                    generation_mode="similar_type",
                    costume_ref_path=cos,
                    costume_ref_label="针织裙",
                    pose_ref_path=pose,
                    pose_ref_label="可爱站姿",
                    expression_motion_timeline=block,
                )
        mp = captured["prompt"]
        self.assertNotIn("THIS exact outfit", mp)
        self.assertNotIn("EXACT outfit silhouette", mp)
        self.assertNotIn("exact starting body silhouette", mp)
        self.assertNotIn("Mandatory Synthesized Expression-Action", mp)
        self.assertIn("NOT rigid 1:1", mp)
        self.assertIn("human biomechanics", mp.lower())

    def test_director_chat_varies_recommendations_across_turns(self):
        from core.chat_director import WorkflowChatDirector
        from core.preset_store import PresetStore
        from core.pose_gallery import PoseGalleryStore
        from core.expression_motion_store import ExpressionMotionStore
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as root:
            d = Path(root)
            face = d / "face.jpg"
            face.write_bytes(b"\xff\xd8\xff\xe0test")
            chars = [{"id": "char_1", "name": "测试人模", "path": str(face), "preview_url": "/face.jpg", "expression_tiles": []}]
            presets = PresetStore(d)
            pose_gallery = PoseGalleryStore(d)
            pose_gallery._loaded = True
            pose_gallery._items_by_kind = {
                "costume": [
                    {
                        "id": f"cos_{i}", "kind": "costume", "title": f"甜妹针织穿搭 {i}",
                        "category": f"风格{i % 4}", "style": "写实", "tags": ["甜妹", "针织"],
                        "prompt_hint": f"sweet outfit {i}", "summary_zh": f"甜妹穿搭 {i}",
                        "thumb_rel": f"t_{i}.jpg", "img_rel": f"i_{i}.jpg",
                        "search_text": f"cos_{i} 甜妹 针织 百褶裙 风格{i % 4}",
                    }
                    for i in range(16)
                ],
                "pose": [
                    {
                        "id": f"pose_{i}", "kind": "pose", "title": f"可爱手势舞站姿 {i}",
                        "category": f"姿势{i % 4}", "angle": "正面", "tags": ["可爱系", "正面"],
                        "prompt_hint": f"cute pose {i}", "summary_zh": f"可爱站姿 {i}",
                        "thumb_rel": f"pt_{i}.jpg", "img_rel": f"pi_{i}.jpg",
                        "search_text": f"pose_{i} 可爱系 站姿 正面 上半身 姿势{i % 4}",
                    }
                    for i in range(16)
                ],
            }
            pose_gallery._item_index = {
                it["id"]: it for arr in pose_gallery._items_by_kind.values() for it in arr
            }
            motions = ExpressionMotionStore(d, lambda p: p)
            gacha = GachaBatchEngine(
                data_dir=d,
                outputs_dir=d / "outputs",
                presets=presets,
                pose_gallery=pose_gallery,
                expression_motions=motions,
                get_workflow_engine_fn=lambda: Mock(),
                list_characters_fn=lambda: chars,
                load_state_fn=lambda: {"candidates": []},
                load_settings_fn=lambda: {"gemini_cli_bin": "agy", "gemini_model": ""},
                path_to_web_url_fn=lambda p: p,
            )
            director = WorkflowChatDirector(
                data_dir=d,
                pose_gallery=pose_gallery,
                get_gacha_engine_fn=lambda: gacha,
                list_characters_fn=lambda: chars,
                load_state_fn=lambda: {"candidates": []},
                load_settings_fn=lambda: {"gemini_cli_bin": "agy", "gemini_model": ""},
                expression_motions=motions,
            )
            r1 = director.chat({"message": "按甜妹居家手势舞做同类二创，抽 2 张", "character_id": "char_1", "use_cli": False})
            r2 = director.chat({"message": "按甜妹居家手势舞做同类二创，抽 2 张", "character_id": "char_1", "use_cli": False})
            c1 = [x["id"] for x in r1["recommended_costumes"]]
            c2 = [x["id"] for x in r2["recommended_costumes"]]
            p1 = [x["id"] for x in r1["recommended_poses"]]
            p2 = [x["id"] for x in r2["recommended_poses"]]
            m1 = [x["id"] for x in (r1.get("recommended_motions") or [])]
            m2 = [x["id"] for x in (r2.get("recommended_motions") or [])]
            self.assertEqual(len(c1), 6)
            self.assertEqual(len(c2), 6)
            self.assertNotEqual(set(c1), set(c2))
            self.assertNotEqual(set(p1), set(p2))
            self.assertNotEqual(m1, m2)
            # 未手动点选时，绝不暗中将外部姿势库或表情胶囊强制写入工作流
            self.assertEqual(r1["plan"]["motion_ids"], [])
            self.assertEqual(r1["plan"]["pose_refs"], [])

    def test_director_chat_uses_local_cli_with_video_breakdown_to_pick_refs(self):
        from core import chat_director
        from core.preset_store import PresetStore
        from core.pose_gallery import PoseGalleryStore
        from core.expression_motion_store import ExpressionMotionStore
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as root:
            d = Path(root)
            face = d / "face.jpg"
            sheet = d / "ref_sheet.jpg"
            face.write_bytes(b"\xff\xd8\xff\xe0face")
            sheet.write_bytes(b"\xff\xd8\xff\xe0sheet")
            chars = [{"id": "char_1", "name": "测试人模", "path": str(face), "preview_url": "/face.jpg", "expression_tiles": []}]
            cand = {
                "id": "cand_demo",
                "title": "圣诞树前居家手势舞变装",
                "status": "ready",
                "duration": 10,
                "sheet_path": str(sheet),
                "breakdown": {
                    "analysis": {
                        "camera_cinematography": {"camera_angles": "正面平视居家三脚架固定机位"},
                        "hook_and_pacing": "前2秒微笑眨眼加手势律动留人",
                    }
                },
            }
            presets = PresetStore(d)
            pose_gallery = PoseGalleryStore(d)
            pose_gallery._loaded = True
            pose_gallery._items_by_kind = {
                "costume": [
                    {
                        "id": f"cos_{i}", "kind": "costume", "title": f"甜美居家针织 {i}",
                        "category": f"风格{i % 4}", "style": "写实", "tags": ["甜妹", "针织"],
                        "prompt_hint": f"knit {i}", "summary_zh": f"针织 {i}",
                        "thumb_rel": f"t_{i}.jpg", "img_rel": f"i_{i}.jpg",
                        "search_text": f"cos_{i} 甜妹 针织 居家 风格{i % 4}",
                    }
                    for i in range(12)
                ],
                "pose": [
                    {
                        "id": f"pose_{i}", "kind": "pose", "title": f"正面自然手势姿态 {i}",
                        "category": f"姿势{i % 4}", "angle": "正面", "tags": ["正面", "自然"],
                        "prompt_hint": f"pose {i}", "summary_zh": f"正面姿态 {i}",
                        "thumb_rel": f"pt_{i}.jpg", "img_rel": f"pi_{i}.jpg",
                        "search_text": f"pose_{i} 正面 自然 手势 姿势{i % 4}",
                    }
                    for i in range(12)
                ],
            }
            pose_gallery._item_index = {it["id"]: it for arr in pose_gallery._items_by_kind.values() for it in arr}
            motions = ExpressionMotionStore(d, lambda p: p)
            all_motion_ids = [m["id"] for m in motions.list_items()]
            picked_m = all_motion_ids[4:7]

            gacha = GachaBatchEngine(
                data_dir=d,
                outputs_dir=d / "outputs",
                presets=presets,
                pose_gallery=pose_gallery,
                expression_motions=motions,
                get_workflow_engine_fn=lambda: Mock(),
                list_characters_fn=lambda: chars,
                load_state_fn=lambda: {"candidates": [cand]},
                load_settings_fn=lambda: {"gemini_cli_bin": "agy", "gemini_model": "gemini-4-neon-medium"},
                path_to_web_url_fn=lambda p: p,
            )
            director = chat_director.WorkflowChatDirector(
                data_dir=d,
                pose_gallery=pose_gallery,
                get_gacha_engine_fn=lambda: gacha,
                list_characters_fn=lambda: chars,
                load_state_fn=lambda: {"candidates": [cand]},
                load_settings_fn=lambda: {"gemini_cli_bin": "agy", "gemini_model": "gemini-4-neon-medium"},
                expression_motions=motions,
            )
            captured = {}
            def fake_cli(**kwargs):
                captured.update(kwargs)
                return json.dumps({
                    "reply_zh": "已拆解素材视频并挑选最搭的居家针织穿搭与自然手势动作。",
                    "video_breakdown_zh": "原片采用正面固定平视机位，前2秒自然微笑眨眼留人，适合轻松居家风格二创。",
                    "mode": "similar_type",
                    "face_only": False,
                    "count": 2,
                    "duration": 10,
                    "vivacity_level": "natural",
                    "idea_zh": "居家暖光甜美针织手势舞同类二创",
                    "picked_costume_ids": ["cos_9", "cos_7", "cos_5"],
                    "picked_pose_ids": ["pose_10", "pose_8", "pose_6"],
                    "picked_motion_ids": picked_m,
                    "should_launch": False,
                }, ensure_ascii=False), {"cli_kind": "codex"}

            with patch.object(chat_director, "_run_cli_headless", side_effect=fake_cli):
                res = director.chat({
                    "message": "结合这条素材做一条松弛自然的同类二创",
                    "character_id": "char_1",
                    "candidate_id": "cand_demo",
                    "cli_provider": "codex",
                })
            self.assertTrue(res["ai_picked"])
            self.assertEqual(res["cli_used"], "codex")
            self.assertEqual(captured["cli_bin"], "codex")
            self.assertIn("正面平视居家三脚架固定机位", captured["prompt_text"])
            self.assertIn("ref_sheet.jpg", captured["prompt_text"])
            self.assertEqual([x["id"] for x in res["recommended_costumes"][:3]], ["cos_9", "cos_7", "cos_5"])
            self.assertEqual([x["id"] for x in res["recommended_poses"][:3]], ["pose_10", "pose_8", "pose_6"])
            self.assertEqual([x["id"] for x in res["recommended_motions"]], picked_m)
            self.assertEqual(res["plan"]["motion_ids"], [])
            self.assertEqual(res["plan"]["pose_refs"], [])
            self.assertIn("正面固定平视机位", res["assistant_message"]["video_breakdown_zh"])

    def test_flow_upload_via_two_step_popover_menu(self):
        from playwright.sync_api import sync_playwright
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as root, sync_playwright() as pw:
            tmp = Path(root)
            f1 = tmp / "参考图1.jpg"
            f2 = tmp / "参考图2.jpg"
            f1.write_bytes(b"\xff\xd8\xff\xe0img1")
            f2.write_bytes(b"\xff\xd8\xff\xe0img2")
            browser = pw.chromium.launch(executable_path=app.CFG.chromium, headless=True)
            page = browser.new_page()
            html = """
            <div role="textbox" aria-label="您希望创作什么？" contenteditable="true" class="ProseMirror"></div>
            <button type="button" class="add-menu-trigger" aria-label="在提示框中添加素材" aria-haspopup="true">add</button>
            <div id="overlay" style="display:none">
              <button type="button" class="sidebar-upload-btn">upload 上传媒体</button>
            </div>
            <div id="uploaded"></div>
            <script>
              const trig = document.querySelector('.add-menu-trigger');
              const ov = document.getElementById('overlay');
              const up = document.querySelector('.sidebar-upload-btn');
              window._uploadedNames = [];
              trig.addEventListener('click', () => { ov.style.display = 'block'; });
              up.addEventListener('click', () => {
                const inp = document.createElement('input');
                inp.type = 'file';
                inp.onchange = () => {
                  window._uploadedNames.push(inp.files[0]?.name || '');
                  ov.style.display = 'none';
                };
                inp.click();
              });
            </script>
            """
            page.set_content(html)
            app.FlowProvider._upload_files(page, [f1, f2])
            names = page.evaluate("window._uploadedNames")
            self.assertEqual(names, ["参考图1.jpg", "参考图2.jpg"])
            browser.close()

    def test_flow_upload_waits_for_consent_dialog_and_clicks_add_to_prompt(self):
        from playwright.sync_api import sync_playwright
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as root, sync_playwright() as pw:
            tmp = Path(root)
            f1 = tmp / "参考图1.jpg"
            f1.write_bytes(b"\xff\xd8\xff\xe0img1")
            browser = pw.chromium.launch(executable_path=app.CFG.chromium, headless=True)
            page = browser.new_page()
            html = """
            <div role="textbox" aria-label="您希望创作什么？" contenteditable="true" class="ProseMirror"></div>
            <button type="button" class="add-menu-trigger" aria-label="在提示框中添加素材">add</button>
            <div id="overlay" style="display:none">
              <button type="button" class="sidebar-upload-btn">upload 上传媒体</button>
              <button type="button" id="uploading" style="display:none">正在上传 参考图1</button>
              <button type="button" id="attach" disabled>添加到提示</button>
            </div>
            <div id="consent" role="dialog" style="position:fixed;inset:0;background:rgba(0,0,0,.5)">
              <p>用户规则与条款</p>
              <button type="button" id="agree">同意</button>
            </div>
            <script>
              window._attached = false;
              window._uploaded = [];
              setTimeout(() => { document.getElementById('consent')?.remove(); }, 500);
              document.querySelector('.add-menu-trigger').addEventListener('click', () => {
                document.getElementById('overlay').style.display = 'block';
              });
              document.querySelector('.sidebar-upload-btn').addEventListener('click', () => {
                const inp = document.createElement('input');
                inp.type = 'file';
                inp.onchange = () => {
                  window._uploaded.push(inp.files[0]?.name || '');
                  document.getElementById('uploading').style.display = 'inline-block';
                  setTimeout(() => {
                    document.getElementById('uploading').style.display = 'none';
                    document.getElementById('attach').disabled = false;
                  }, 300);
                };
                inp.click();
              });
              document.getElementById('attach').addEventListener('click', () => {
                window._attached = true;
                document.getElementById('overlay').style.display = 'none';
              });
            </script>
            """
            page.set_content(html)
            notices = []
            app.FlowProvider._upload_files(page, [f1], report=lambda p, m: notices.append(m))
            self.assertEqual(page.evaluate("window._uploaded"), ["参考图1.jpg"])
            self.assertTrue(page.evaluate("window._attached"))
            self.assertTrue(any("弹窗" in m or "同意" in m for m in notices))
            browser.close()

    def test_flow_persists_state_and_builds_headless_cmd(self):
        from config import Config
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as root:
            cfg = Config(base_dir=root)
            cfg.ensure_dirs()
            service = app.FlowProvider(cfg, app.store)
            proj = "https://flow.google.com/project/9d064932-303f-47ee-a2e6-f65a10ddf87f"
            service.project = proj
            service.headless = True
            service.automatic = True
            service.credits = "100 credits"
            service._save_state()

            reloaded = app.FlowProvider(cfg, app.store)
            self.assertEqual(reloaded.project, proj)
            self.assertTrue(reloaded.headless)
            self.assertTrue(reloaded.automatic)
            self.assertEqual(reloaded.credits, "100 credits")

            cmd = reloaded._browser_cmd(19998, headless=True, start_url=proj)
            self.assertIn("--headless=new", cmd)
            self.assertIn("--window-size=1440,900", cmd)
            self.assertEqual(cmd[-1], proj)
            for forbidden in ("--enable-automation", "--remote-debugging-pipe", "--no-sandbox"):
                self.assertNotIn(forbidden, cmd)

    def test_flow_headless_end_to_end_new_dom_clears_draft_submits_and_downloads(self):
        from playwright.sync_api import sync_playwright
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as root, sync_playwright() as pw:
            tmp = Path(root)
            video = tmp / "gen.mp4"
            subprocess.run(
                ["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "color=purple:s=360x640:d=3", "-c:v", "libx264", str(video)],
                check=True,
            )
            encoded = base64.b64encode(video.read_bytes()).decode()
            browser = pw.chromium.launch(executable_path=app.CFG.chromium, headless=True)
            page = browser.new_page()
            project = page.url
            html = """
            <div class="gallery">
              <flow-video-tile>
                <img class="thumbnail" src="https://flow.google.com/asb/old_input_video">
                <button type="button" class="download-button" aria-label="下载">download</button>
                <button type="button" class="footer-left" aria-label="动作视频"></button>
              </flow-video-tile>
            </div>
            <div class="prompt-box-body">
              <button type="button" aria-label="清除提示" onclick="document.querySelector('.ProseMirror').innerText=''">close</button>
              <div role="textbox" aria-label="您希望创作什么？" contenteditable="true" class="ProseMirror">旧草稿内容</div>
              <button type="button" class="generate-icon-button" aria-label="开始生成">arrow_forward</button>
            </div>
            <script>
              window._submittedPrompt = '';
              document.querySelector('.generate-icon-button').addEventListener('click', () => {
                window._submittedPrompt = document.querySelector('.ProseMirror').innerText.trim();
                setTimeout(() => {
                  const tile = document.createElement('flow-video-tile');
                  tile.innerHTML = '<img class="thumbnail" src="https://flow.google.com/asb/new_gen_001">'
                    + '<button type="button" class="download-button" aria-label="下载">download</button>'
                    + '<button type="button" class="footer-left" aria-label="新成片"></button>';
                  tile.querySelector('.download-button').addEventListener('click', () => {
                    const bytes = Uint8Array.from(atob('""" + encoded + """'), c => c.charCodeAt(0));
                    const a = document.createElement('a');
                    a.download = 'flow_output.mp4';
                    a.href = URL.createObjectURL(new Blob([bytes], {type: 'video/mp4'}));
                    a.click();
                  });
                  document.querySelector('.gallery').appendChild(tile);
                }, 200);
              });
            </script>
            """
            page.route("**/*", lambda route: route.abort())
            page.set_content(html)
            brought_to_front = []
            page.bring_to_front = lambda: brought_to_front.append(True)

            service = app.FlowProvider(app.CFG, app.store)
            service._page = lambda: page
            service.project = project
            service.headless = True
            service.automatic = True
            service.enqueue = Mock()
            req = app.VideoRequest(model=OMNI, prompt="无头后台测试提示词", duration=8, resolution="720p")
            created = service.submit(req)
            command = service.enqueue.call_args.args[0]
            service._run(*command[1:])
            task = app.get_video(created["id"])
            self.assertEqual(task["status"], "completed")
            self.assertEqual(page.evaluate("window._submittedPrompt"), "无头后台测试提示词")
            self.assertEqual(brought_to_front, [])
            self.assertEqual(Path(app.get_video_content(created["id"]).path).read_bytes(), video.read_bytes())
            browser.close()

    def test_flow_headless_fails_fast_on_consent_dialog(self):
        from playwright.sync_api import sync_playwright
        with sync_playwright() as pw:
            browser = pw.chromium.launch(executable_path=app.CFG.chromium, headless=True)
            page = browser.new_page()
            page.set_content('<div role="dialog">请先阅读并同意用户条款</div>')
            with self.assertRaisesRegex(RuntimeError, "可视窗口"):
                app.FlowProvider._wait_for_dialog_clear(page, headless=True, timeout_sec=0.3)
            browser.close()








