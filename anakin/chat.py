"""Local text chat storage and Ollama streaming adapter."""
import http.client
import json
import socket
import threading
import time

MODEL = "qwen2.5:1.5b"
MAX_INPUT = 4000
MAX_CONTEXT = 12000
MAX_OUTPUT = 8000
TIMEOUT = 120


class Conversations:
    def __init__(self, journal):
        self.journal = journal
        with journal.connection() as db:
            db.execute("""CREATE TABLE IF NOT EXISTS messages (
                id INTEGER PRIMARY KEY, role TEXT NOT NULL, content TEXT NOT NULL,
                status TEXT NOT NULL
            )""")

    def messages(self):
        with self.journal.connection() as db:
            return [dict(row) for row in db.execute("SELECT * FROM messages ORDER BY id")]

    def mark_interrupted(self):
        with self.journal.connection() as db:
            db.execute("UPDATE messages SET status = 'interrupted' WHERE status = 'streaming'")

    def recent(self, limit=100):
        with self.journal.connection() as db:
            rows = db.execute("SELECT * FROM messages ORDER BY id DESC LIMIT ?", (limit,)).fetchall()
            return [dict(row) for row in reversed(rows)]

    def start(self, text):
        with self.journal.connection() as db:
            db.execute("INSERT INTO messages(role, content, status) VALUES ('user', ?, 'complete')", (text,))
            cursor = db.execute("INSERT INTO messages(role, content, status) VALUES ('assistant', '', 'streaming')")
            return cursor.lastrowid

    def update(self, message_id, content, status):
        with self.journal.connection() as db:
            db.execute("UPDATE messages SET content = ?, status = ? WHERE id = ?",
                       (content, status, message_id))

    def context(self):
        messages = self.recent(100)
        pairs = []
        index = 0
        while index + 1 < len(messages):
            user, assistant = messages[index:index + 2]
            if user["role"] == "user" and assistant["role"] == "assistant" and assistant["status"] == "complete":
                pairs.append([{"role": "user", "content": user["content"]},
                              {"role": "assistant", "content": assistant["content"]}])
            index += 2
        selected = []
        remaining = MAX_CONTEXT
        for pair in reversed(pairs[-12:]):
            size = sum(len(message["content"]) for message in pair)
            if size > remaining:
                break
            selected[0:0] = pair
            remaining -= size
        return selected


class Ollama:
    """One local request per instance. No proxy, tools or remote endpoints."""
    def __init__(self, model=MODEL):
        self.model = model
        self.cancelled = threading.Event()
        self.socket = None
        self.metrics = {}

    def available(self):
        from anakin.models import installed_models
        return self.model in installed_models()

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

    def stream(self, messages, *, json_mode=False, timeout=TIMEOUT):
        if self.cancelled.is_set():
            return
        if not self.available():
            raise RuntimeError("Selected model is unavailable locally. Open Settings and refresh.")
        if self.cancelled.is_set():
            return
        if (len(messages) > 25 or any(m.get("role") not in ("system", "user", "assistant")
                or type(m.get("content")) is not str for m in messages)
                or sum(len(m["content"]) for m in messages) > MAX_CONTEXT + MAX_INPUT + 512):
            raise ValueError("Local model input exceeded its context limits")
        started = time.monotonic()
        expired = threading.Event()

        def expire():
            expired.set()
            self._interrupt()

        connection = http.client.HTTPConnection("127.0.0.1", 11434, timeout=min(timeout, 15))
        timer = threading.Timer(timeout, expire)
        timer.daemon = True
        timer.start()
        try:
            payload = {
                "model": self.model, "messages": messages, "stream": True, "keep_alive": "30s",
                "options": {"num_predict": 384 if json_mode else 512, "num_ctx": 4096},
            }
            if json_mode:
                payload["format"] = "json"
                payload["options"]["temperature"] = 0
            connection.request("POST", "/api/chat", json.dumps(payload, ensure_ascii=False).encode(),
                               {"Content-Type": "application/json"})
            self.socket = connection.sock
            if self.cancelled.is_set():
                return
            if expired.is_set():
                raise TimeoutError("Local model timed out")
            if self.socket:
                self.socket.settimeout(timeout)
            response = connection.getresponse()
            if response.status != 200:
                raise RuntimeError(f"Local Ollama returned HTTP {response.status}. Refresh the model list.")
            emitted = 0
            while not self.cancelled.is_set():
                line = response.readline(65537)
                if expired.is_set():
                    raise TimeoutError("Local model timed out")
                if not line:
                    raise RuntimeError("Local stream ended before completion")
                if len(line) > 65536:
                    raise RuntimeError("Local stream chunk exceeded the limit")
                try:
                    data = json.loads(line)
                    if not isinstance(data, dict) or "error" in data or type(data.get("done")) is not bool:
                        raise ValueError
                    content = data.get("message", {}).get("content", "")
                    if type(content) is not str:
                        raise ValueError
                except (ValueError, AttributeError):
                    raise RuntimeError("Local Ollama returned an invalid stream.") from None
                if content:
                    self.metrics.setdefault("first_seconds", time.monotonic() - started)
                    emitted += len(content)
                    if emitted > (12000 if json_mode else MAX_OUTPUT):
                        raise RuntimeError("Local model output exceeded the limit")
                    yield content
                if data["done"]:
                    self.metrics["total_seconds"] = time.monotonic() - started
                    for name in ("eval_count", "eval_duration", "load_duration", "prompt_eval_count"):
                        if type(data.get(name)) is int and data[name] >= 0:
                            self.metrics[name] = data[name]
                    if self.metrics.get("eval_duration") and "eval_count" in self.metrics:
                        self.metrics["tokens_per_second"] = self.metrics["eval_count"] * 1e9 / self.metrics["eval_duration"]
                    return
        except (OSError, http.client.HTTPException) as error:
            if self.cancelled.is_set():
                return
            if expired.is_set() or isinstance(error, TimeoutError):
                raise TimeoutError("Local model timed out") from None
            raise RuntimeError("Local model connection failed. Refresh Settings and retry.") from None
        finally:
            timer.cancel()
            connection.close()
            self.socket = None
