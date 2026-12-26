"""合并报入口、日期和分析重试的离线回归。"""
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import daily_report as daily

DAY = "2026-12-26"
TOP = "第一部分：抖音爆款 Top 10\n" + "".join(
    f"https://www.douyin.com/video/{7700000000000000000+i} 动作 服装 妆容 发型 背景 AI复刻分9/10。\n"
    for i in range(10)
)
X = "第二部分：X 复刻方法\n方法甲｜72 分 来源 https://x.com/author/status/12345\n"
REPORT = f"---\ndate: {DAY}\n---\n{TOP}{X}"


def analysis():
    return dict(trend="趋势", reason="依据", pick=1, adaptation="建议",
                items=[dict(title=str(i), dance="舞种", analysis="分析") for i in range(10)])


class DailyReportTests(unittest.TestCase):
    def test_schedule(self):
        now = daily.datetime.fromisoformat(DAY + "T10:40:00+08:00")
        self.assertEqual(daily.next_check(now, False).strftime("%H:%M"), "11:10")
        last = daily.next_check(now.replace(hour=13), False)
        self.assertEqual(last.strftime("%H:%M"), "14:00")
        self.assertEqual(daily.next_check(last, False), now + daily.timedelta(days=1))
        self.assertEqual(daily.next_check(now, True), now + daily.timedelta(days=1))

    def test_frontmatter_required(self):
        for bad in (TOP + X + DAY, REPORT.replace(DAY, "2026-12-25") + DAY,
                    REPORT.replace("date:", f"date: {DAY}\ndate:"), REPORT.replace(X, "")):
            with self.subTest(head=bad[:55]), self.assertRaises(ValueError):
                daily.parse_report(bad, DAY)

    def test_preview(self):
        flat = (daily.REPORT * 2 + "H1H2H3date: " + DAY +
                "timezone: Asia/Shanghaidouyin_report: workspace/a.md"
                "x_methods: workspace/b.mdmerged_at: 2026-12-26T10:48:31" + TOP + X)
        restored = daily.restore_preview(flat.replace("\n", ""))
        self.assertEqual(len(daily.parse_report(restored, DAY)[0]), 10)
        with self.assertRaises(ValueError):
            daily.parse_report(restored, "2026-12-27")

    def test_incomplete(self):
        for bad in (REPORT.replace("7700000000000000001", "7700000000000000002"),
                    REPORT.replace("妆容", "", 1), REPORT.replace("9/10", "", 1),
                    REPORT.split("方法甲")[0]):
            with self.assertRaises(ValueError):
                daily.parse_report(bad, DAY)

    def test_methods(self):
        extra = X.replace("72 分", "59 分").replace("12345", "23456")
        self.assertEqual(len(daily.parse_report(REPORT + X + extra, DAY)[2]), 1)
        empty = REPORT.split("方法甲")[0] + "今日无新增"
        self.assertEqual(daily.parse_report(empty, DAY)[2], [])

    def test_single_endpoint(self):
        client = Mock()
        client.read_cloud_doc.return_value = dict(name=daily.REPORT, content=REPORT)
        with tempfile.TemporaryDirectory() as tmp:
            daily.fetch(client, Path(tmp), DAY)
            client.read_cloud_doc.assert_called_once_with(
                "viral-daily-latest.md", folder="workspace/viral-daily", timeout=210)

    def test_retry_and_idempotence(self):
        def sync(folder, day):
            daily.save(folder / daily.REPORT, REPORT)

        with tempfile.TemporaryDirectory() as tmp, patch.object(daily, "sync_sources", side_effect=sync) as fetch, \
                patch.object(daily, "analyze", side_effect=[dict(analysis(), pick=12), analysis()]) as agy:
            root = Path(tmp)
            with self.assertRaises(ValueError):
                daily.run(root, DAY)
            self.assertFalse(list(root.glob("*/analysis.json")))
            folder = daily.run(root, DAY)
            daily.run(root, DAY)
            self.assertTrue((folder / "analysis.md").exists())
            self.assertEqual(fetch.call_count, 1)
            self.assertEqual(agy.call_count, 2)
            self.assertEqual(daily.history(root, "2026-12-27"), ({"7700000000000000000"}, "舞种"))

    def test_temporary_gateway(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(daily.launch, "acquire_instance"), \
                patch.object(daily.launch, "run", side_effect=lambda api_action: api_action("http://localhost", "key")), \
                patch.object(daily, "Muse2APIClient") as client:
            client.return_value.read_cloud_doc.return_value = dict(name=daily.REPORT, content=REPORT)
            daily.sync_sources(Path(tmp), DAY)
            self.assertTrue((Path(tmp) / daily.REPORT).exists())
