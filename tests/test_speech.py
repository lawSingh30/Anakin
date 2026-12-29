import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from anakin.speech import SpeechJob


@unittest.skipUnless(os.name == "nt", "Windows System.Speech required")
class SpeechTests(unittest.TestCase):
    def test_audit_and_synthetic_transcription(self):
        audit = SpeechJob("audit").run()
        self.assertGreaterEqual(audit["input_devices"], 0)
        self.assertTrue(audit["voices"])
        self.assertTrue(audit["recognizers"])
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "neutral.wav"
            self.assertTrue(SpeechJob("fixture", path=str(path)).run()["ok"])
            result = SpeechJob("transcribe_fixture", path=str(path),
                               recognizer=audit["recognizers"][0]).run()
            self.assertIn("garden", result["text"].lower())

    def test_voice_gui_review_and_cancel(self):
        with tempfile.TemporaryDirectory() as directory:
            subprocess.run([sys.executable, "-c", "import runpy; runpy.run_path('tests/voice_probe.py', run_name='__main__')", directory], check=True, timeout=40)

    def test_cancel_before_start(self):
        job = SpeechJob("listen", recognizer="unused")
        job.cancel()
        with self.assertRaisesRegex(RuntimeError, "stopped"):
            job.run()

    def test_reject_unknown_operation(self):
        with self.assertRaises(ValueError):
            SpeechJob("command")

    def test_failure_is_reported(self):
        with patch("anakin.speech.subprocess.Popen", side_effect=OSError("unavailable")):
            with self.assertRaisesRegex(OSError, "unavailable"):
                SpeechJob("audit").run()


if __name__ == "__main__":
    unittest.main()
