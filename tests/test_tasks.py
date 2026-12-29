import json
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

from anakin.journal import Journal


class TaskTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.directory = Path(self.temp.name)
        self.journal = Journal(self.directory)

    def command(self, *args):
        return [sys.executable, "-m", "anakin", "--data-dir", str(self.directory), *args]

    def test_permission_and_controls(self):
        task = self.journal.submit()
        self.assertFalse(self.journal.step())
        self.journal.transition(task, "deny")
        with self.assertRaises(ValueError):
            self.journal.transition(task, "approve")
        self.assertFalse(self.journal.step())
        other = self.journal.submit(True)
        self.journal.step()
        self.journal.transition(other, "pause")
        self.assertFalse(self.journal.step())
        self.journal.transition(other, "resume")
        self.journal.transition(other, "cancel")
        self.assertFalse(self.journal.step())

    def test_submit_survives_cli_exit(self):
        task = subprocess.check_output(self.command("submit", "--authorize"), text=True, timeout=90).strip()
        deadline = time.monotonic() + 90
        while self.journal.get(task)["state"] != "completed" and time.monotonic() < deadline:
            time.sleep(0.2)
        self.assertEqual(self.journal.get(task)["state"], "completed")

    def test_gui_close_keeps_worker_running(self):
        script = """
import runpy
import sqlite3
from pathlib import Path
import sys
import tkinter as tk
from tkinter import messagebox

data_directory = Path(sys.argv[1])
original_init = tk.Tk.__init__

def init_and_close(self, *args, **kwargs):
    original_init(self, *args, **kwargs)

    def click_sample():
        def visit(widget):
            if widget.winfo_class() == "TButton" and widget.cget("text") == "Run sample":
                widget.invoke()
                return True
            return any(visit(child) for child in widget.winfo_children())
        if not visit(self):
            raise RuntimeError("Sample button not found")
        def close_window():
            with sqlite3.connect(data_directory / "tasks.sqlite3") as db:
                state = db.execute("SELECT state FROM tasks").fetchone()[0]
            (data_directory / "closed_state.txt").write_text(state)
            self.destroy()
        self.after(100, close_window)

    self.after(100, click_sample)
    self.after(5000, self.destroy)

tk.Tk.__init__ = init_and_close
messagebox.askyesno = lambda *args, **kwargs: True
sys.argv = ["anakin", "--data-dir", str(data_directory), "gui"]
runpy.run_module("anakin", run_name="__main__")
"""
        subprocess.run([sys.executable, "-c", script, str(self.directory)], check=True, timeout=90)
        tasks = self.journal.list()
        self.assertEqual(len(tasks), 1)
        self.assertIn((self.directory / "closed_state.txt").read_text(), ("queued", "running"))
        task_id = tasks[0]["id"]
        deadline = time.monotonic() + 90
        while self.journal.get(task_id)["state"] != "completed" and time.monotonic() < deadline:
            time.sleep(0.2)
        self.assertEqual(self.journal.get(task_id)["state"], "completed")

    def test_entrypoint_restart(self):
        task = subprocess.check_output(self.command("submit"), text=True).strip()
        self.journal.transition(task, "approve")
        worker = subprocess.Popen(self.command("worker"))
        try:
            deadline = time.monotonic() + 60
            while self.journal.get(task)["checkpoint"] < 2 and time.monotonic() < deadline:
                time.sleep(0.05)
            self.assertGreaterEqual(self.journal.get(task)["checkpoint"], 2)
        finally:
            worker.terminate()
            worker.wait(timeout=60)
        subprocess.run(self.command("worker"), check=True, timeout=90)
        result = self.journal.get(task)
        self.assertEqual(result["state"], "completed")
        self.assertEqual(json.loads(result["result"]), {"count": 6, "sum": 99, "mean": 16.5})
        subprocess.run(self.command("worker"), check=True, timeout=90)
        self.assertEqual(self.journal.get(task), result)
        self.assertEqual(len(self.journal.list()), 1)


if __name__ == "__main__":
    unittest.main()
