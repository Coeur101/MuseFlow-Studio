"""模拟子进程退出和端口冲突，避免干扰本机运行的工作流。"""
import sys
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import launch


class SupervisorTests(unittest.TestCase):
    def test_restart_only_failed_child(self):
        for failed, healthy in [(launch.WORK, launch.API), (launch.API, launch.WORK)]:
            with self.subTest(failed=failed.name):
                alive = Mock(pid=123)
                alive.poll.return_value = None
                dead = Mock(pid=124)
                dead.poll.return_value = 1
                children = {failed: dead, healthy: alive}
                starts = []

                def restart(cwd):
                    starts.append(cwd)
                    if len(starts) == 1:
                        raise OSError("模拟端口占用")
                    children[cwd] = Mock(pid=125)
                    children[cwd].poll.return_value = None

                with patch.object(launch.time, "sleep", side_effect=[None, None, None, KeyboardInterrupt]), patch.object(
                    launch.time, "monotonic", side_effect=[0, 0, 1, 6, 6]
                ), self.assertRaises(KeyboardInterrupt):
                    launch.supervise([failed, healthy], children, restart)
                self.assertEqual(starts, [failed, failed])
                self.assertIs(children[healthy], alive)
                alive.terminate.assert_not_called()
                self.assertEqual(children[failed].pid, 125)
