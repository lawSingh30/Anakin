import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


@unittest.skipUnless(os.name == "nt", "Windows mapped GUI required")
class M8GuiTests(unittest.TestCase):
    def test_mapped_reviewed_workflows(self):
        with tempfile.TemporaryDirectory(dir=ROOT) as directory:
            root = Path(directory)
            folder = root / "workspace"
            folder.mkdir()
            (folder / "readme.md").write_text("Hello sample\n", encoding="utf-8")
            result = subprocess.run([sys.executable, "-c", "import runpy; runpy.run_path('tests/m8_probe.py', run_name='__main__')", str(root / "data"), str(folder)],
                                    cwd=ROOT, capture_output=True, text=True, timeout=45)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            self.assertIn("Mapped plan and research approval", result.stdout)
