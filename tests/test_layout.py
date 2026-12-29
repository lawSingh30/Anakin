import os
import subprocess
import sys
import tempfile
import unittest


@unittest.skipUnless(os.name == "nt", "Windows mapped GUI required")
class LayoutTests(unittest.TestCase):
    def test_mapped_chat_controls(self):
        with tempfile.TemporaryDirectory() as directory:
            result = subprocess.run(
                [sys.executable, "-c", "import runpy; runpy.run_path('tests/layout_probe.py', run_name='__main__')", directory],
                capture_output=True, text=True, timeout=40)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            self.assertIn("(850, 580)", result.stdout)
            self.assertIn("(560, 350)", result.stdout)


if __name__ == "__main__":
    unittest.main()
