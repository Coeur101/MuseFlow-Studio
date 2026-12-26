"""使用临时目录验证日报交接、方法学习、计费上限和重启恢复。"""
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import daily_report as daily
from core.daily_batch import DailyBatch, read, write
from core import daily_batch


class BatchTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.day = daily_batch.today()
        self.folder = self.root / f"{self.day}-viral"
        self.folder.mkdir()
        self.engine = Mock(resources_dir=self.root)
        self.engine.start_run.side_effect = self.start
        self.runs = []
        self.engine.list_runs.side_effect = lambda: self.runs
        self.queue = DailyBatch(self.root, self.engine)
        (self.root / "default_face_model_opt.jpg").write_bytes(b"test")
        self.ids = [str(7000000000000000000 + i) for i in range(10)]
        self.shots = [dict(rank=i+1, look="暖光", technique="定格", beats=[f"{i}动作{n}" for n in range(5)])
                      for i in range(10)]
        self.items = [dict(title="测试舞蹈", analysis="节奏分析", score=9, video_id=vid, **shot)
                      for vid, shot in zip(self.ids, self.shots)]
        write(self.folder / "production.json", {"date": self.day, "items": self.items})
        mock_hash = patch.object(daily_batch.hashlib, "sha256")
        digest = mock_hash.start()
        self.addCleanup(mock_hash.stop)
        digest.return_value.hexdigest.return_value = "834c213118bffcc6e539415db27afa1da918cc17c9f514420a6a5707c0b33c2d"

    def start(self, **plan):
        run = {**plan, "id": f"run{len(self.runs)}", "status": "running", "node_states": {"n_muse": {}}}
        self.runs.append(run)
        return run

    def test_pause_and_failures_do_not_spend_twice(self):
        self.queue.pause(True)
        self.queue.tick()
        self.assertFalse(self.runs)
        self.queue.pause(False)
        for i in range(10):
            self.queue.tick()
            self.queue.tick()
            self.assertEqual(len(self.runs), i+1)
            run = self.runs[-1]
            self.assertEqual(run["nodes"][1]["data"]["duration"], 5)
            self.assertFalse(run["nodes"][1]["data"]["auto_cloud_recover"])
            self.assertEqual(run["nodes"][2]["data"]["auto_retry_on_fail"], 0)
            run["status"] = "failed" if i == 1 else "completed"
            if i != 1:
                run["node_states"]["n_muse"]["output"] = {"raw_video_url": "/files/test.mp4"}
                run["qa_report"] = {"passed": True}
        self.queue.tick()
        self.queue.tick()
        rows = self.queue.snapshot()["items"]
        self.assertEqual([r["status"] for r in rows].count("ready"), 9)
        self.assertEqual(rows[1]["status"], "failed")
        self.assertEqual(len(set(r["workflow_id"] for r in self.runs)), 10)
        self.assertEqual(len(self.runs), 10)

    def test_restart_and_inflight_qa(self):
        self.queue.tick()
        self.runs[0]["node_states"]["n_muse"]["output"] = {"raw_video_url": "/files/test.mp4"}
        self.queue.tick()
        self.assertEqual(len(self.runs), 2)
        self.assertEqual(self.queue.snapshot()["items"][0]["status"], "qa")
        new_queue = DailyBatch(self.root, self.engine)
        new_queue.tick()
        self.assertEqual(len(self.runs), 3)
        self.assertEqual(new_queue.snapshot()["items"][0]["status"], "failed")
        self.assertTrue(self.runs[-1]["workflow_id"].endswith(self.ids[2]))

    def test_duplicate_or_old_date_blocked(self):
        for data in (dict(date="2000-01-01", items=self.items), dict(date=self.day, items=self.items[:1]*10)):
            write(self.folder / "production.json", data)
            with self.assertRaises(ValueError):
                self.queue.tick()
        self.assertFalse(self.runs)

    def test_method_memory_and_reuse(self):
        (self.folder / "production.json").unlink()
        text = f"---\ndate: {self.day}\n---\n第一部分：抖音 Top 10\n"
        for v in self.ids:
            text += f"https://www.douyin.com/video/{v} 动作 服装 妆容 发型 背景 AI复刻分9/10。\n"
        text += "第二部分：X 复刻方法\n教程｜77 分 https://x.com/author/status/99"
        (self.folder / daily.REPORT).write_text(text, encoding="utf-8")
        write(self.folder / "analysis.json", dict(date=self.day, items=self.items, trend="趋势"))
        review = dict(post_id="99", accepted=True, reason="可执行", rule="锁定衣料纹理")
        with patch.object(daily, "ask_agy", side_effect=[dict(shots=self.shots, reviews=[review]),
                                                       dict(shots=self.shots, reviews=[])]) as agy:
            daily.prepare_batch(self.folder)
            daily.prepare_batch(self.folder)
            self.assertEqual(agy.call_count, 1)
            (self.folder / "production.json").unlink()
            daily.prepare_batch(self.folder)
            self.assertIn("锁定衣料纹理", agy.call_args.args[0])
            self.assertEqual(len(read(self.root / "viral-methods.json")), 1)
            self.assertEqual(len(read(self.folder / "production.json")["items"]), 10)
