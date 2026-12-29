import tempfile
import unittest
from unittest.mock import patch
from pathlib import Path

from anakin.actions import ActionSession, APPS, TTL, dispatch, parse_action
from anakin.journal import Journal


class ActionTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.journal = Journal(self.temp.name)
        self.now = 100.0
        self.opened = []
        self.session = ActionSession(self.journal, self.opened.append, lambda: self.now)

    def test_explicit_parser(self):
        for text, expected in [
            ("please open calculator", "calculator"),
            ("can you lauch notepad?", "notepad"),
            ("open calclator", "calculator"),
            ("opne calculator", "calculator"),
            ("start Windows Notepad", "notepad"),
        ]:
            self.assertEqual(parse_action(text), expected)
        for text in ("open calculator and notepad", "open notepad file.txt",
                     "open https://example.com", "the model says open calculator",
                     "do not open calculator", "open cmd", "approve", "open calculator /x"):
            self.assertIsNone(parse_action(text), text)

    def test_approval_is_one_use_and_bound_to_text(self):
        preview = self.session.request("open calculator")
        self.assertEqual(self.opened, [])
        self.assertTrue(self.session.approve(preview.id, "open calculator"))
        self.assertFalse(self.session.approve(preview.id, "open calculator"))
        self.assertEqual(self.opened, ["calculator"])
        self.assertEqual([row["status"] for row in reversed(self.session.history())],
                         ["requested", "confirmed", "opened"])
        other = self.session.request("open notepad")
        self.assertFalse(self.session.approve(other.id, "open calculator"))
        self.assertFalse(self.session.approve(other.id, "open notepad"))
        self.assertEqual(self.opened, ["calculator"])

    def test_expiry_denial_and_restart(self):
        preview = self.session.request("open calculator")
        self.now += TTL
        self.assertFalse(self.session.approve(preview.id, "open calculator"))
        denied = self.session.request("open notepad")
        self.session.clear("denied")
        self.assertFalse(self.session.approve(denied.id, "open notepad"))
        old = self.session.request("open calculator")
        restarted = ActionSession(self.journal, self.opened.append)
        self.assertFalse(restarted.approve(old.id, "open calculator"))
        self.assertEqual(self.opened, [])
        self.assertIn("expired", [row["status"] for row in self.session.history()])

    def test_failure_consumes_approval(self):
        def fail(app):
            raise OSError("launch failed")
        session = ActionSession(self.journal, fail)
        preview = session.request("open notepad")
        self.assertFalse(session.approve(preview.id, "open notepad"))
        self.assertFalse(session.approve(preview.id, "open notepad"))
        self.assertEqual(session.history()[0]["status"], "failed")

    def test_dispatch_uses_only_fixed_executables(self):
        with patch("anakin.actions.subprocess.Popen") as popen:
            for app in APPS:
                dispatch(app)
                args, kwargs = popen.call_args
                self.assertEqual(len(args[0]), 1)
                self.assertEqual(Path(args[0][0]).name, APPS[app][1])
                self.assertFalse(kwargs["shell"])
            with self.assertRaises(ValueError):
                dispatch("notepad.exe /x")
            self.assertEqual(popen.call_count, 2)

    def test_gui_approval_flow(self):
        import subprocess
        import sys
        with tempfile.TemporaryDirectory() as directory:
            subprocess.run([sys.executable, "-c",
                            "import runpy; runpy.run_path('tests/action_probe.py', run_name='__main__')",
                            directory], check=True, timeout=45)


if __name__ == "__main__":
    unittest.main()
