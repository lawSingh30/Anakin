"""NVIDIA's fixed HTTPS chat endpoint and user-bound credential storage."""
import ctypes
import http.client
import json
import os
import re
import socket
import ssl
import threading
import time
from ctypes import wintypes

from anakin.chat import MAX_CONTEXT, MAX_INPUT, MAX_OUTPUT

HOST = "integrate.api.nvidia.com"
ENDPOINT = "/v1/chat/completions"
MODELS = ("nvidia/nemotron-3.5-lightning-30b-a3b", "nvidia/nemotron-3.5-bolt-e4b",
          "moonshotai/kimi-k2.5", "moonshotai/kimi-k2-instruct")
MODEL_ID = re.compile(r"[a-zA-Z0-9][a-zA-Z0-9_-]{0,48}/[a-zA-Z0-9][a-zA-Z0-9._-]{0,100}")
KEY_PATTERN = re.compile(r"\b(?:nvapi|sk)-[A-Za-z0-9_-]{12,}")
REASONING_BLOCK = re.compile(r"<\s*/?\s*(?:think|thinking|reasoning|analysis)\s*>", re.I)
HTTP_ERRORS = {401: "NVIDIA rejected the API key. Replace it in Settings.",
               402: "NVIDIA reported insufficient API credits. Check your existing access.",
               403: "NVIDIA denied access to this model or account. Check your existing entitlement.",
               404: "NVIDIA did not find this model. Choose a catalogue model or update the model ID.",
               410: "NVIDIA reports this model endpoint is gone or no longer available for your access. Choose an available chat model in Settings and test it.",
               422: "NVIDIA rejected the request for this model.",
               429: "NVIDIA rate or quota limit reached. Check your existing access before retrying."}


def validate_model(model):
    if not MODEL_ID.fullmatch(model) or ".." in model:
        raise ValueError("Enter a NVIDIA catalogue model ID in vendor/model-name format.")
    return model


def dpapi(value, decrypt=False):
    if os.name != "nt":
        raise OSError("Windows credential protection unavailable")

    class Blob(ctypes.Structure):
        _fields_ = (("length", wintypes.DWORD), ("data", ctypes.c_void_p))

    buffer = ctypes.create_string_buffer(value)
    source = Blob(len(value), ctypes.addressof(buffer))
    target = Blob()
    library = ctypes.WinDLL("crypt32", use_last_error=True)
    function = library.CryptUnprotectData if decrypt else library.CryptProtectData
    try:
        if not function(ctypes.byref(source), None, None, None, None, 1, ctypes.byref(target)):
            raise OSError("Windows credential protection failed")
        return ctypes.string_at(target.data, target.length)
    finally:
        ctypes.memset(buffer, 0, len(value))
        if target.data:
            ctypes.memset(target.data, 0, target.length)
            ctypes.windll.kernel32.LocalFree(ctypes.c_void_p(target.data))


class Credential:
    def __init__(self, journal):
        self.journal = journal
        self.key = ""
        self.mode = "none"
        with journal.connection() as db:
            db.execute("CREATE TABLE IF NOT EXISTS nim_credential (id INTEGER PRIMARY KEY, protected BLOB NOT NULL)")
            row = db.execute("SELECT protected FROM nim_credential WHERE id=1").fetchone()
        if row:
            try:
                self.key = dpapi(row[0], decrypt=True).decode("ascii")
                self.mode = "windows"
            except (OSError, UnicodeError):
                self.mode = "unavailable"

    def save(self, key, remember):
        key = key.strip()
        if not re.fullmatch(r"[\x21-\x7e]{16,512}", key):
            raise ValueError("Enter a valid NVIDIA API key in the private field.")
        sealed = None
        if remember:
            try:
                sealed = dpapi(key.encode("ascii"))
            except OSError:
                pass
        with self.journal.connection() as db:
            db.execute("PRAGMA secure_delete=ON")
            db.execute("DELETE FROM nim_credential")
            if sealed:
                db.execute("INSERT INTO nim_credential VALUES (1,?)", (sealed,))
        self.key = key
        self.mode = "windows" if sealed else "session"

    def forget(self):
        with self.journal.connection() as db:
            db.execute("PRAGMA secure_delete=ON")
            db.execute("DELETE FROM nim_credential")
        self.key = ""
        self.mode = "none"


class Nim:
    def __init__(self, model, key, max_tokens=512, gate=None):
        self.model = validate_model(model)
        self.key = key
        self.max_tokens = max_tokens
        self.gate = gate
        self.cancelled = threading.Event()
        self.metrics = {}
        self.socket = None

    def available(self):
        return bool(self.key)

    def _interrupt(self):
        active = self.socket
        if active:
            try:
                active.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass

    def cancel(self):
        self.cancelled.set()
        self._interrupt()

    def stream(self, messages, *, json_mode=False, timeout=60):
        if self.cancelled.is_set():
            return
        if not self.key:
            raise ValueError("Add your NVIDIA API key in Settings.")
        if (not 1 <= len(messages) <= 25 or
                sum(len(m["content"]) for m in messages) > MAX_CONTEXT + MAX_INPUT + 512 or
                any(set(m) != {"role", "content"} or m["role"] not in ("system", "user", "assistant")
                    or self.key in m["content"] or KEY_PATTERN.search(m["content"]) for m in messages)):
            raise ValueError("Cloud request contains unsupported input or a possible credential.")
        started = time.monotonic()
        expired = threading.Event()

        def expire():
            expired.set()
            self._interrupt()

        connection = http.client.HTTPSConnection(HOST, 443, timeout=min(timeout, 8),
                                                 context=ssl.create_default_context())
        timer = threading.Timer(timeout, expire)
        timer.daemon = True
        timer.start()
        try:
            connection.connect()
            self.socket = connection.sock
            if self.cancelled.is_set() or expired.is_set():
                return
            self.socket.settimeout(min(timeout, 20))
            payload = {"model": self.model, "messages": messages, "stream": True,
                       "max_tokens": min(self.max_tokens, 384) if json_mode else self.max_tokens,
                       "temperature": 0.2 if json_mode else 0.6}
            if self.model == "moonshotai/kimi-k2.5":
                payload["thinking"] = {"type": "disabled"}
            elif self.model == "nvidia/nemotron-3.5-lightning-30b-a3b":
                # Bound reasoning so short connection tests and chat get final text.
                payload["reasoning_budget"] = 0
            elif self.model == "nvidia/nemotron-3-nano-30b-a3b":
                payload["chat_template_kwargs"] = {"enable_thinking": False}
            if self.gate:
                self.gate()
            if self.cancelled.is_set() or expired.is_set():
                return
            connection.request("POST", ENDPOINT, json.dumps(payload, ensure_ascii=False).encode(),
                               {"Authorization": "Bearer " + self.key,
                                "Content-Type": "application/json", "Accept": "text/event-stream"})
            with connection.getresponse() as response:
                if response.status != 200:
                    raise RuntimeError(HTTP_ERRORS.get(response.status,
                        f"NVIDIA responded with HTTP {response.status}. No further request was sent."))
                if response.getheader("Content-Type", "").split(";", 1)[0].strip() != "text/event-stream":
                    raise RuntimeError("NVIDIA did not return a streaming response.")
                yield from self._events(response, started, expired, 12000 if json_mode else MAX_OUTPUT)
        except (OSError, http.client.HTTPException):
            if self.cancelled.is_set():
                return
            if expired.is_set():
                raise RuntimeError("NVIDIA request timed out.") from None
            raise RuntimeError("NVIDIA connection failed or timed out. Check Internet access.") from None
        finally:
            timer.cancel()
            connection.close()
            self.socket = None

    def _events(self, response, started, expired, limit):
        event = []
        event_size = received = emitted = 0
        tail = ""
        while not self.cancelled.is_set():
            line = response.readline(65537)
            received += len(line)
            if expired.is_set():
                raise RuntimeError("NVIDIA request timed out.")
            if not line:
                break
            if len(line) > 65536 or received > 1_048_576:
                raise RuntimeError("NVIDIA stream exceeded its size limit.")
            line = line.rstrip(b"\r\n")
            if line.startswith(b"data:"):
                piece = line[5:].lstrip(b" ")
                event_size += len(piece) + 1
                if event_size > 65536:
                    raise RuntimeError("NVIDIA stream event exceeded its size limit.")
                event.append(piece)
                continue
            if line or not event:
                continue
            data = b"\n".join(event)
            event.clear()
            event_size = 0
            if data == b"[DONE]":
                if emitted == 0:
                    raise RuntimeError("NVIDIA returned no final reply text. Try an available non-reasoning chat model or a larger output budget.")
                if tail:
                    yield tail
                self.metrics["total_seconds"] = time.monotonic() - started
                return
            try:
                value = json.loads(data)
                if "error" in value:
                    raise RuntimeError("NVIDIA reported a stream error. Check quota and model access.")
                choices = value["choices"]
                if not choices:
                    continue
                content = choices[0].get("delta", {}).get("content")
                if content is None:
                    continue
                if type(content) is not str:
                    raise ValueError
            except (AttributeError, IndexError, KeyError, TypeError, ValueError):
                raise RuntimeError("NVIDIA returned an invalid streaming event.") from None
            emitted += len(content)
            if emitted > limit:
                raise RuntimeError("NVIDIA output exceeded its size limit.")
            # Check across delta boundaries before exposing a possible credential.
            combined = tail + content
            if REASONING_BLOCK.search(combined):
                raise RuntimeError("The model returned a reasoning block in its answer. Response discarded.")
            if self.key in combined or KEY_PATTERN.search(combined):
                raise RuntimeError("NVIDIA output contained a possible credential.")
            self.metrics.setdefault("first_seconds", time.monotonic() - started)
            keep = max(len(self.key) - 1, 48)
            if len(combined) > keep:
                yield combined[:-keep]
                tail = combined[-keep:]
            else:
                tail = combined
        if not self.cancelled.is_set():
            raise RuntimeError("NVIDIA stream ended before completion.")
