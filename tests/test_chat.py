import json
import os
import tempfile
import time
import unittest
from unittest.mock import patch

from anakin.chat import Conversations, Ollama
from anakin.journal import Journal


class ChatTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.store = Conversations(Journal(self.temp.name))

    def test_persistence_context_and_interruption(self):
        first = self.store.start("Remember amber.")
        self.store.update(first, "I will remember amber.", "complete")
        second = self.store.start("What did I say?")
        self.store.update(second, "Partial", "cancelled")
        reopened = Conversations(Journal(self.temp.name))
        self.assertEqual(len(reopened.messages()), 4)
        self.assertEqual(reopened.context(), [
            {"role": "user", "content": "Remember amber."},
            {"role": "assistant", "content": "I will remember amber."},
        ])

    def test_recent_history_and_context_are_bounded(self):
        for index in range(60):
            message = self.store.start(str(index))
            self.store.update(message, "answer", "complete")
        self.assertEqual(len(self.store.recent()), 100)
        self.assertEqual(self.store.recent(2)[0]["content"], "59")
        self.assertLessEqual(len(self.store.context()), 100)

    def test_stream_protocol(self):
        class Response:
            status = 200

            def __init__(self):
                self.lines = iter([
                    b'{"message":{"content":"Hello"},"done":false}\n',
                    b'{"message":{"content":" there"},"done":true}\n',
                ])

            def readline(self, limit):
                return next(self.lines, b"")

        class Connection:
            def __init__(self, *args, **kwargs):
                self.sock = None
                self.body = None

            def request(self, method, path, body, headers):
                self.body = json.loads(body)
                self_test.assertEqual((method, path), ("POST", "/api/chat"))
                self_test.assertTrue(self.body["stream"])
                self_test.assertNotIn("tools", self.body)

            def getresponse(self):
                return Response()

            def close(self):
                pass

        self_test = self
        with patch("anakin.chat.http.client.HTTPConnection", Connection), patch.object(Ollama, "available", return_value=True):
            self.assertEqual(list(Ollama().stream([{"role": "user", "content": "Hi"}])), ["Hello", " there"])


    @unittest.skipUnless(os.environ.get("ANAKIN_LIVE_OLLAMA") == "1", "Local GUI test is opt-in")
    def test_live_gui(self):
        import subprocess
        import sys
        subprocess.run([sys.executable, "-c",
                        "import runpy; runpy.run_path('tests/gui_probe.py', run_name='__main__')",
                        self.temp.name], check=True, timeout=200)
        subprocess.run([sys.executable, "-c",
                        "import runpy; runpy.run_path('tests/gui_probe.py', run_name='__main__')",
                        self.temp.name, "reopen"], check=True, timeout=30)
        messages = Conversations(Journal(self.temp.name)).messages()
        self.assertEqual(len(messages), 6)
        self.assertEqual(messages[-1]["status"], "cancelled")
        self.assertEqual(messages[3]["status"], "complete")

    @unittest.skipUnless(os.environ.get("ANAKIN_LIVE_OLLAMA") == "1", "Local model test is opt-in")
    def test_live_multiturn_and_cancel(self):
        self.assertTrue(Ollama().available())
        first = self.store.start("Remember the codeword amber. Reply briefly.")
        start = time.monotonic()
        chunks = list(Ollama().stream(self.store.context() + [
            {"role": "user", "content": "Remember the codeword amber. Reply briefly."}]))
        self.assertTrue(chunks)
        self.store.update(first, "".join(chunks), "complete")
        second = self.store.start("What codeword did I give you? Reply with only the codeword.")
        context = self.store.context() + [
            {"role": "user", "content": "What codeword did I give you? Reply with only the codeword."}]
        reply = "".join(Ollama().stream(context))
        self.assertIn("amber", reply.lower())
        self.store.update(second, reply, "complete")
        provider = Ollama()
        stream = provider.stream([{"role": "user", "content": "Write a long story about a mountain."}])
        self.assertTrue(next(stream))
        provider.cancel()
        stream.close()
        self.assertEqual(len(Conversations(Journal(self.temp.name)).messages()), 4)
        print(f"Live two-turn elapsed: {time.monotonic() - start:.2f}s (includes cancellation probe)")


if __name__ == "__main__":
    unittest.main()
