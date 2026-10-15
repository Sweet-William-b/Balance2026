"""在 Node VM 中执行前端行为回归，不启动或修改正式服务。"""
import shutil
import subprocess
import unittest
from pathlib import Path


class UIBehaviorTest(unittest.TestCase):
    @unittest.skipUnless(shutil.which("node"), "前端行为回归需要 Node.js")
    def test_switching_records_isolates_video(self):
        result = subprocess.run([shutil.which("node"), str(Path(__file__).with_name("ui_record_switch.js"))],
                                capture_output=True, text=True, encoding="utf-8", timeout=20)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)


if __name__ == "__main__":
    unittest.main(verbosity=2)
