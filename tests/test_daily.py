import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from anakin.chat import MODEL, Ollama
from anakin.journal import Journal
from anakin.models import ModelSettings, installed_models
from anakin.user_tasks import UserTasks, chat_task, plan_steps
from anakin.workspace import inventory, validate_folder

ROOT = Path(__file__).resolve().parent.parent


class DailyTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(dir=ROOT)
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.journal = Journal(self.root / "data")
        self.tasks = UserTasks(self.journal)

    def test_plan_splits_supplied_steps(self):
        self.assertEqual(plan_steps("Collect notes; Review notes"), ["Collect notes", "Review notes"])

    def test_plan_review_pause_reopen_and_complete(self):
        self.assertEqual(chat_task("task: Prepare release"), "Prepare release")
        key = self.tasks.save("Release", "Prepare release", steps=["Draft", "Review"])
        self.assertFalse(self.tasks.run_one())
        self.tasks.transition(key, "approve")
        self.tasks.transition(key, "pause")
        self.assertFalse(UserTasks(Journal(self.root / "data")).run_one())
        self.tasks.transition(key, "resume")
        self.assertTrue(self.tasks.run_one())
        reopened = UserTasks(Journal(self.root / "data"))
        self.assertEqual(reopened.get(key)["state"], "ready")
        reopened.mark(key, 0)
        reopened.mark(key, 1)
        self.assertEqual(reopened.get(key)["state"], "completed")
        self.assertFalse(reopened.run_one())

    def test_worker_scope_does_not_resume_other_tasks(self):
        old = self.tasks.save("Old", "Earlier work")
        new = self.tasks.save("New", "Current work")
        self.tasks.transition(old, "approve")
        self.tasks.transition(new, "approve")
        self.assertTrue(self.tasks.run_one(new))
        self.assertEqual(self.tasks.get(old)["state"], "queued")
        self.assertEqual(self.tasks.get(new)["state"], "ready")
        old_sample = self.journal.submit(True)
        new_sample = self.journal.submit(True)
        self.assertTrue(self.journal.step(new_sample))
        self.assertEqual(self.journal.get(old_sample)["state"], "queued")

    def test_edit_revokes_and_cancel_prevents_work(self):
        key = self.tasks.save("Plan", "Objective")
        self.tasks.transition(key, "approve")
        self.tasks.transition(key, "pause")
        self.tasks.save("Changed", "New objective", steps=["Review"], task_id=key)
        self.assertEqual(self.tasks.get(key)["state"], "draft")
        self.assertFalse(self.tasks.run_one())
        self.tasks.transition(key, "cancel")
        with self.assertRaises(ValueError):
            self.tasks.transition(key, "approve")

    def test_inventory_excludes_private_and_never_reads_contents(self):
        folder = self.root / "workspace"
        folder.mkdir()
        (folder / "notes.txt").write_text("test", encoding="utf-8")
        (folder / ".env").write_text("test", encoding="utf-8")
        (folder / "private").mkdir()
        (folder / "private" / "hidden.txt").write_text("test", encoding="utf-8")
        (folder / "passwords.txt").write_text("test", encoding="utf-8")
        with patch("builtins.open", side_effect=AssertionError("Content read")):
            result = inventory(str(folder))
        self.assertEqual(result["files"], ["notes.txt"])
        key = self.tasks.save("Inventory", "List files", "inventory", str(folder))
        self.assertFalse(self.tasks.run_one())
        self.tasks.transition(key, "approve")
        self.tasks.run_one()
        self.assertEqual(self.tasks.get(key)["state"], "completed")

    def test_reject_paths_and_operations(self):
        for path in ("https://example.com", r"\\server\share", str(self.root / ".."), str(Path(self.root.anchor)),
                     str(self.root / "private")):
            with self.assertRaises((ValueError, OSError)):
                validate_folder(path)
        with self.assertRaises(ValueError):
            self.tasks.save("Run", "Do something", "shell")
        with self.assertRaises(ValueError):
            self.tasks.save("Plan", "Objective", folder=str(self.root))

    def test_symlinks_are_not_followed(self):
        folder = self.root / "workspace"
        folder.mkdir()
        outside = self.root / "outside"
        outside.mkdir()
        (outside / "outside.txt").write_text("test", encoding="utf-8")
        try:
            (folder / "link").symlink_to(outside, target_is_directory=True)
        except OSError as error:
            self.skipTest("Symlink creation unavailable: " + str(error))
        self.assertEqual(inventory(str(folder))["files"], [])
        with self.assertRaises(ValueError):
            validate_folder(str(folder / "link"))

    def test_cancel_during_inventory_discards_result(self):
        folder = self.root / "workspace"
        folder.mkdir()
        key = self.tasks.save("Inventory", "List files", "inventory", str(folder))
        self.tasks.transition(key, "approve")
        def cancelled(path):
            self.tasks.transition(key, "cancel")
            return {"files": [], "count": 0, "types": {}, "partial": False}
        with patch("anakin.user_tasks.inventory", cancelled):
            self.tasks.run_one()
        self.assertEqual(self.tasks.get(key)["state"], "cancelled")
        self.assertIsNone(self.tasks.get(key)["result"])

    def test_mapped_task_creation_and_review(self):
        result = subprocess.run([sys.executable, "-c",
            "import runpy; runpy.run_path('tests/daily_probe.py', run_name='__main__')",
            str(self.root / "gui-data")], capture_output=True, text=True, timeout=45)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        tasks = UserTasks(Journal(self.root / "gui-data"))
        self.assertEqual(tasks.list()[0]["state"], "ready")

    def test_model_selection_and_offline(self):
        settings = ModelSettings(self.journal)
        self.assertEqual(settings.selected(), MODEL)
        with self.assertRaises(ValueError):
            settings.select("remote", [MODEL])
        settings.select("local:latest", ["local:latest"])
        self.assertEqual(ModelSettings(Journal(self.root / "data")).selected(), "local:latest")
        with patch("anakin.models.http.client.HTTPConnection", side_effect=OSError("offline")):
            # Connection construction can fail as well as request.
            self.assertEqual(installed_models(), [])
            self.assertFalse(Ollama().available())


if __name__ == "__main__":
    unittest.main()
