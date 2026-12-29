import io
import json
import os
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from anakin.desktop import Desktop
from anakin.journal import Journal
from anakin.nim import Credential, ENDPOINT, HOST, MODELS, Nim, validate_model
from anakin.chat import Conversations

KEY = "nvapi-synthetic-00000000000"
MESSAGES = [{"role": "user", "content": "Reply briefly."}]


class Response(io.BytesIO):
    status = 200

    def getheader(self, name, default=None):
        return "text/event-stream; charset=utf-8"


def event(content):
    return b"data: " + json.dumps({"choices": [{"delta": {"content": content}}]}).encode() + b"\n\n"


class ProviderTests(unittest.TestCase):
    def test_stream_and_fixed_endpoint(self):
        data = event("First segment.") + event(" Second segment.") + b"data: [DONE]\r\n\r\n"
        with patch("anakin.nim.http.client.HTTPSConnection") as factory:
            conn = factory.return_value
            conn.getresponse.return_value = Response(data)
            provider = Nim(MODELS[0], KEY)
            self.assertEqual("".join(provider.stream(MESSAGES)), "First segment. Second segment.")
            self.assertEqual(factory.call_args.args, (HOST,443))
            self.assertTrue(factory.call_args.kwargs["context"].check_hostname)
            method, path, body, headers = conn.request.call_args.args
            self.assertEqual((method,path), ("POST", ENDPOINT))
            self.assertNotIn(KEY.encode(), body)
            self.assertNotIn("tools", json.loads(body))
            self.assertEqual(json.loads(body)["reasoning_budget"], 0)
            self.assertEqual(headers["Authorization"], "Bearer " + KEY)
            self.assertIn("first_seconds", provider.metrics)

    def test_http_errors_and_redirect_never_retried(self):
        for status, message in [(302,"HTTP 302"),(401,"rejected"),(402,"credits"),
                                (403,"denied"),(410,"gone"),(429,"quota"),(503,"HTTP 503")]:
            with self.subTest(status=status), patch("anakin.nim.http.client.HTTPSConnection") as factory:
                conn = factory.return_value
                response = Response(KEY.encode())
                response.status = status
                conn.getresponse.return_value = response
                with self.assertRaisesRegex(RuntimeError,message) as error:
                    list(Nim(MODELS[0],KEY).stream(MESSAGES))
                self.assertNotIn(KEY,str(error.exception))
                conn.request.assert_called_once()

    def test_malformed_truncated_and_credential_output(self):
        for data in (b"data: no\n\n", event("no terminator"), event(KEY[:12])+event(KEY[12:])):
            provider = Nim(MODELS[0], KEY)
            with self.assertRaises(RuntimeError):
                list(provider._events(Response(data), time.monotonic(), provider.cancelled, 8000))

    def test_reasoning_only_stream_has_clear_failure(self):
        data = b'data: {"choices":[{"delta":{"reasoning_content":"synthetic"}}]}\n\n' + b"data: [DONE]\n\n"
        provider = Nim(MODELS[0], KEY, max_tokens=24)
        with self.assertRaisesRegex(RuntimeError, "no final reply text"):
            list(provider._events(Response(data), time.monotonic(), provider.cancelled, 8000))

    def test_explicit_reasoning_blocks_are_rejected(self):
        model = Nim(MODELS[0], KEY)
        data = event("<th") + event("ink>hidden text</think>") + b"data: [DONE]\n\n"
        with self.assertRaisesRegex(RuntimeError, "reasoning block"):
            list(model._events(Response(data), time.monotonic(), model.cancelled, 8000))

    def test_cancel_and_model_validation(self):
        with patch("anakin.nim.http.client.HTTPSConnection") as factory:
            provider = Nim(MODELS[0],KEY)
            provider.cancel()
            self.assertEqual(list(provider.stream(MESSAGES)), [])
            factory.assert_not_called()
            for model in ("https://other.example/path", "a/../b", "x/y?key=test", "xyz"):
                with self.assertRaises(ValueError):
                    validate_model(model)
            provider = Nim(MODELS[0],KEY)
            with self.assertRaises(ValueError):
                list(provider.stream([{"role":"user","content":KEY}]))
            factory.assert_not_called()

    def test_cancel_interrupts_active_transport(self):
        with patch("anakin.nim.http.client.HTTPSConnection") as factory:
            conn = factory.return_value
            provider = Nim(MODELS[0], KEY)
            conn.getresponse.side_effect = lambda: (provider.cancel(), Response())[1]
            self.assertEqual(list(provider.stream(MESSAGES)), [])
            conn.sock.shutdown.assert_called_once()

    @unittest.skipUnless(os.name == "nt", "DPAPI requires Windows")
    def test_private_storage_roundtrip_forget_and_session_fallback(self):
        with tempfile.TemporaryDirectory() as tmp:
            journal = Journal(Path(tmp))
            credential = Credential(journal)
            credential.save(KEY, True)
            self.assertEqual(credential.mode,"windows")
            self.assertNotIn(KEY.encode(), journal.path.read_bytes())
            self.assertEqual(Credential(journal).key, KEY)
            with patch("anakin.nim.dpapi", side_effect=OSError):
                credential.save(KEY,True)
            self.assertEqual(credential.mode,"session")
            self.assertEqual(Credential(journal).key,"")
            credential.save(KEY, True)
            credential.forget()
            self.assertEqual(Credential(journal).key,"")


class DesktopNimTests(unittest.TestCase):
    def setup_app(self, root):
        journal = Journal(root / "data")
        old = Conversations(journal)
        mid = old.start("private previous local prompt")
        old.update(mid, "private previous local answer", "complete")
        return Desktop(journal.directory)

    def wait(self, app, job):
        for _ in range(150):
            state = app.call("state", {})
            if job not in state["jobs"]:
                return state
            time.sleep(.04)
        self.fail(f"{job} remained active")

    def test_identity_profile_rate_and_activity(self):
        with tempfile.TemporaryDirectory(dir=Path.cwd()) as tmp:
            root = Path(tmp)
            app = self.setup_app(root)
            self.assertIn("You are Anakin", app.persona()["content"])
            app.call("profile", {"name":"Law", "remember":False})
            self.assertNotIn("Law", app.persona()["content"])
            app.call("profile", {"name":"Law", "remember":True})
            self.assertIn("Law", app.persona()["content"])
            with patch.object(app,"cloud",side_effect=AssertionError("Unexpected cloud request")):
                reply = app.call("send_room", {"room":app.room,"text":"What's the weather in Kolkata?"})
                self.assertIn("unavailable",reply)
            app.event("listen","captured")
            state = app.call("state", {})
            self.assertEqual(state["activity"][0]["status"], "captured")
            self.assertIsNone(state["voice_job"])
            with patch("anakin.desktop.time.time",return_value=1000):
                for _ in range(35):
                    app.claim_request()
                with self.assertRaisesRegex(ValueError,"35 in 60"):
                    app.claim_request()
            with patch("anakin.desktop.time.time",return_value=1060):
                app.claim_request()

    def test_cloud_room_never_inherits_old_local_chat(self):
        with tempfile.TemporaryDirectory(dir=Path.cwd()) as tmp:
            root = Path(tmp)
            app = self.setup_app(root)
            calls = []
            def stream(self, messages, **kw):
                calls.append(messages)
                yield "Synthetic response"
            with patch.object(Nim,"stream",stream):
                app.call("key",{"secret":KEY,"remember":False})
                self.assertEqual(calls, [])
                app.call("new",{})
                for text in ("Cloud first", "Cloud second"):
                    app.call("send_room",{"text":text,"room":app.room})
                    state = self.wait(app,"chat")
                    self.assertEqual(state["messages"][-1]["status"],"complete")
                self.assertEqual([m["content"] for m in calls[1] if m["role"] != "system"], ["Cloud first","Synthetic response","Cloud second"])
                self.assertNotIn("private previous",json.dumps(calls))
                self.assertNotIn(KEY,json.dumps(state))
                app.call("forget",{})
                with self.assertRaisesRegex(ValueError,"Settings"):
                    app.call("send_room",{"text":"No saved key","room":app.room})
                self.assertEqual(len(calls),2)
            reopened = Desktop(root/"data")
            state = reopened.call("state",{})
            self.assertEqual(state["connection"]["room_provider"],"nim")
            self.assertEqual(state["connection"]["credential"],"none")
            self.assertEqual(len(state["messages"]),4)

    def test_research_denials_and_immutable_consent(self):
        with tempfile.TemporaryDirectory(dir=Path.cwd()) as tmp:
            root = Path(tmp)
            folder = root / "fixture"
            folder.mkdir()
            sample = folder / "sample.txt"
            sample.write_text("Reviewed sentence",encoding="utf8")
            (folder / "ignored.txt").write_text("nvapi-zzzzzzzzzzzzzzzzzz",encoding="utf8")
            app = self.setup_app(root)
            app.call("key",{"secret":KEY,"remember":False})
            result = app.call("save",dict(id="",revision=0,name="Scan",objective="Review sentence",
                                         kind="cloud_research",folder=str(folder),steps=""))
            target = dict(id=result["id"],revision=0)
            calls = []
            def stream(self,messages,**kwargs):
                calls.append(messages)
                yield json.dumps({"summary":"One sentence.", "steps":[{"text":"Review",
                    "file":"sample.txt","start":1,"end":1}]})
            with patch.object(Nim,"stream",stream):
                with self.assertRaises(ValueError):
                    app.call("task",dict(target,action="approve",index=0))
                with self.assertRaises(ValueError):
                    app.call("consent_research",dict(target,ticket="fake"))
                preview = app.call("preview_research",target)
                self.assertNotIn("ignored.txt",json.dumps(preview))
                self.assertEqual(calls,[])
                app.call("discard_research",{"ticket":preview["ticket"]})
                with self.assertRaises(ValueError):
                    app.call("consent_research", dict(target,ticket=preview["ticket"]))
                preview = app.call("preview_research",target)
                sample.write_text("Changed after review",encoding="utf8")
                approval = dict(target,ticket=preview["ticket"])
                app.call("consent_research",approval)
                with self.assertRaises(ValueError):
                    app.call("consent_research",approval)
                self.wait(app,"research")
                self.assertEqual(calls,[preview["messages"]])
                row = app.tasks.get(target["id"])
                self.assertEqual(row["state"],"ready")
                self.assertIn("sample.txt",row["result"])
                self.assertEqual([e["state"] for e in app.tasks.events(row["id"])],["ready","running","queued","draft"])
