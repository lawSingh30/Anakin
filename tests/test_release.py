import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from anakin.chat import Conversations
from anakin.journal import Journal
from anakin.readiness import inspect

ROOT = Path(__file__).resolve().parent.parent

HOOK = """
import os
import time
import tkinter as tk
from pathlib import Path
original = tk.Tk.mainloop
def mainloop(root, *args, **kwargs):
    folder = Path(os.environ["ANAKIN_PROBE_DIR"])
    deadline = time.monotonic() + 30
    def check():
        def checking(widget):
            return ("checking" in str(widget.cget("text")).lower() if "text" in widget.keys() else False) or any(checking(child) for child in widget.winfo_children())
        if not checking(root):
            (folder / "ready").touch()
        if (folder / "close").exists() or time.monotonic() > deadline:
            root.tk.call(root.protocol("WM_DELETE_WINDOW"))
        else:
            root.after(100, check)
    root.after(100, check)
    return original(root, *args, **kwargs)
tk.Tk.mainloop = mainloop
"""


@unittest.skipUnless(os.name == "nt", "Windows launcher required")
class ReleaseTests(unittest.TestCase):
    def test_readiness_is_read_only(self):
        with patch("anakin.readiness.Ollama") as ollama, \
             patch("anakin.readiness.SpeechJob") as speech, \
             patch("anakin.readiness.app_paths", return_value={"calculator": Path(__file__)}):
            ollama.return_value.available.return_value = False
            speech.return_value.run.return_value = {
                "voices": ["voice"], "recognizers": ["recognizer"], "input_devices": 0}
            result = inspect()
            speech.assert_called_once_with("audit")
            self.assertIn("unavailable", result["Chat"])
            self.assertIn("physical input and output untested", result["Voice"])
            self.assertIn("launch untested", result["Actions"])

    def test_double_click_launcher_and_preservation(self):
        with tempfile.TemporaryDirectory() as temporary:
            temp = Path(temporary)
            project = temp / "ANAKIN copy"
            project.mkdir()
            shutil.copytree(ROOT / "anakin", project / "anakin",
                            ignore=shutil.ignore_patterns("__pycache__"))
            shutil.copy2(ROOT / "Launch ANAKIN Legacy.cmd", project)
            hook = temp / "hook"
            hook.mkdir()
            (hook / "sitecustomize.py").write_text(HOOK, encoding="utf-8")
            journal = Journal(project / ".anakin")
            task = journal.submit()
            conversations = Conversations(journal)
            message = conversations.start("Preserved test message")
            conversations.update(message, "Preserved reply", "complete")
            env = os.environ.copy()
            env["PYTHONPATH"] = str(hook)
            env["ANAKIN_PROBE_DIR"] = str(temp)
            command = ["cmd.exe", "/d", "/c", "call", str(project / "Launch ANAKIN Legacy.cmd")]
            first = subprocess.Popen(command, cwd=temp, env=env, stdout=subprocess.PIPE,
                                     stderr=subprocess.STDOUT, text=True)
            try:
                deadline = time.monotonic() + 25
                while not (temp / "ready").exists() and first.poll() is None and time.monotonic() < deadline:
                    time.sleep(0.1)
                self.assertTrue((temp / "ready").exists(), "Launcher did not reach the GUI")
                second = subprocess.run(command, cwd=temp, env=env, capture_output=True,
                                        text=True, timeout=15)
                self.assertEqual(second.returncode, 2, second.stdout + second.stderr)
                self.assertIn("already running", (second.stdout + second.stderr).lower())
            finally:
                (temp / "close").touch()
                output, _ = first.communicate(timeout=35)
            self.assertEqual(first.returncode, 0, output)
            self.assertEqual(journal.get(task)["state"], "pending")
            self.assertEqual(conversations.messages()[-1]["content"], "Preserved reply")


if __name__ == "__main__":
    unittest.main()
