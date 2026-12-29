"""Single-profile Edge app host. No filesystem or general command routes."""
import json
import os
import re
import secrets
import subprocess
import sys
import tempfile
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from uuid import uuid4

from anakin.actions import ActionSession, parse_action
from anakin.chat import Conversations, Ollama
from anakin.journal import Journal
from anakin.models import model_health, ModelSettings
from anakin.nim import Credential, KEY_PATTERN, MODELS, Nim, REASONING_BLOCK, validate_model
from anakin.readiness import inspect
from anakin.research import analyze_research, prepare_research, suggest_plan
from anakin.speech import SpeechJob
from anakin.user_tasks import UserTasks, chat_task, chat_research, plan_steps
from anakin.worker import launch

EDGE = Path(os.environ.get("ProgramFiles(x86)", "C:/Program Files (x86)")) / "Microsoft/Edge/Application/msedge.exe"
SCHEMA = dict(profile="name remember", connection="provider model", key="secret remember", forget="", test_nim="", stoptest="",
              preview_research="id revision", consent_research="id revision ticket", discard_research="ticket",
              browse="", state="", health="", audit="", select="model", switch="id", new="",
              send="text", send_room="text room", deny="", approve="id text", stop="", suggest="text", suggest_cloud="text",
              save="id name objective kind folder steps revision", task="id action revision index",
              listen="", speak="", quiet="", sample="id action", stopplan="")


class Desktop:
    def __init__(self, directory):
        self.db = Journal(directory)
        self.chat = Conversations(self.db)
        self.chat.mark_interrupted()
        self.tasks = UserTasks(self.db)
        self.settings = ModelSettings(self.db)
        self.credential = Credential(self.db)
        self.research_preview = None
        self.actions = ActionSession(self.db)
        self.lock = threading.RLock()
        self.picker = threading.Lock()
        self.jobs = {}
        self.results = {}
        self.voice_started = None
        with self.db.connection() as db:
            db.execute("CREATE TABLE IF NOT EXISTS activity(id INTEGER PRIMARY KEY, room TEXT, kind TEXT, status TEXT, message INTEGER, created TEXT DEFAULT CURRENT_TIMESTAMP)")
            db.execute("CREATE TABLE IF NOT EXISTS nim_usage(at REAL)")
            db.execute("CREATE TABLE IF NOT EXISTS rooms(id TEXT PRIMARY KEY,title TEXT)")
            if "provider" not in {row["name"] for row in db.execute("PRAGMA table_info(rooms)")}:
                db.execute("ALTER TABLE rooms ADD COLUMN provider TEXT NOT NULL DEFAULT 'local'")
            db.execute("""UPDATE user_tasks SET state='failed',revision=revision+1,updated=CURRENT_TIMESTAMP,
                       result=? WHERE kind='cloud_research' AND state IN ('queued','running')""",
                       (json.dumps({"error":"Interrupted. Edit the draft and review a fresh cloud preview."}),))
            db.execute("CREATE TABLE IF NOT EXISTS links(message INTEGER PRIMARY KEY,room TEXT)")
            db.execute("CREATE TABLE IF NOT EXISTS cards(task TEXT PRIMARY KEY,room TEXT,after_id INTEGER)")
            db.execute("INSERT OR IGNORE INTO rooms(id,title) VALUES ('home','Main conversation')")
            self.room = db.execute("SELECT id FROM rooms ORDER BY rowid DESC LIMIT 1").fetchone()[0]

    def messages(self):
        with self.db.connection() as db:
            return [dict(r) for r in db.execute("""SELECT m.* FROM messages m LEFT JOIN links l
                ON m.id=l.message WHERE coalesce(l.room,'home')=? ORDER BY m.id""", (self.room,))]

    def connection(self):
        with self.db.connection() as db:
            values = dict(db.execute("SELECT key,value FROM preferences WHERE key IN ('provider','nim_model')"))
            room_provider = db.execute("SELECT provider FROM rooms WHERE id=?", (self.room,)).fetchone()[0]
        return {"provider": values.get("provider", "nim"), "room_provider": room_provider,
                "nim_model": values.get("nim_model", MODELS[0]), "catalogue": MODELS,
                "credential": self.credential.mode}

    def cloud(self, model=None, max_tokens=512):
        if not self.credential.key:
            raise ValueError("Add your NVIDIA API key privately in Settings.")
        return Nim(model or self.connection()["nim_model"], self.credential.key, max_tokens, gate=self.claim_request)

    def claim_request(self):
        now = time.time()
        with self.db.connection() as db:
            db.execute("BEGIN IMMEDIATE")
            db.execute("DELETE FROM nim_usage WHERE at <= ?", (now - 60,))
            if db.execute("SELECT count(*) FROM nim_usage").fetchone()[0] >= 35:
                raise ValueError("NVIDIA request limit reached (35 in 60 seconds). Wait before trying again.")
            db.execute("INSERT INTO nim_usage VALUES (?)", (now,))

    def profile(self):
        with self.db.connection() as db:
            values = dict(db.execute("SELECT key,value FROM preferences WHERE key IN ('owner_name','share_name')"))
        return {"name": values.get("owner_name", ""), "share": values.get("share_name") == "1"}

    def persona(self):
        text = ("You are Anakin, the assistant. Anakin is your name. The user is a separate person. "
                "Answer directly and concisely. Provide only the final answer, with no private deliberation, "
                "reasoning tags, or planning monologue. Never claim tools, actions or sources you have not used.")
        profile = self.profile()
        if profile["share"] and profile["name"]:
            text += " The user's preferred name is " + json.dumps(profile["name"]) + ". Use it only when natural."
        return {"role":"system","content":text}

    def event(self, kind, status, room=None, message=None):
        with self.db.connection() as db:
            db.execute("INSERT INTO activity(room,kind,status,message) VALUES (?,?,?,?)",
                       (room or self.room, kind, status, message))
            db.execute("DELETE FROM activity WHERE id <= (SELECT max(id)-300 FROM activity)")

    def invalidate_cloud(self):
        self.research_preview = None
        if self.connection()["room_provider"] == "nim":
            self.stop("chat")
        for key in ("test_nim", "plan", "research"):
            self.stop(key)

    def stop(self, key):
        job = self.jobs.pop(key, None)
        if job:
            job[0].cancel()
            if key in ("chat", "voice", "research"):
                self.event(key, "stopped", message=job[1] if key == "chat" else None)
            if key == "chat":
                self.chat.update(job[1], job[2], "cancelled")
        self.results.pop(key, None)

    def start(self, key, provider, operation, mid=None, task_id=None):
        if key in self.jobs:
            raise ValueError("Already active")
        job = [provider, mid if mid is not None else task_id, ""]
        self.jobs[key] = job
        room = self.room
        kind = provider.operation if key == "voice" else "nim" if key == "chat" and isinstance(provider,Nim) else key
        if key == "voice":
            self.voice_started = time.monotonic()
        if key in ("chat","voice","research"):
            self.event(kind, "started", room, mid)
        self.results.pop(key, None)

        def run():
            start = time.monotonic()
            first = None
            try:
                result = operation()
                if mid:
                    for part in result:
                        with self.lock:
                            if self.jobs.get(key) is not job:
                                return
                            first = first or time.monotonic() - start
                            if len(job[2]) + len(part) > 8000 or time.monotonic()-start > 120:
                                provider.cancel()
                                raise ValueError("Response limit reached")
                            job[2] += part
                    if not job[2]:
                        raise ValueError("Empty local response")
                    first = provider.metrics.get("first_seconds", first)
                    result = f"First text {first:.1f}s · Total {time.monotonic()-start:.1f}s"
                error = None
            except Exception as exc:
                result, error = None, str(exc)[:180]
            with self.lock:
                if self.jobs.get(key) is job:
                    if mid:
                        if error and "reasoning block" in error:
                            job[2] = ""
                        self.chat.update(mid, job[2], "interrupted" if error else "complete")
                    self.results[key] = dict(value=result, error=error, message=mid,
                                             operation=kind, run=str(uuid4()))
                    if key in ("chat","voice","research"):
                        status = "failed" if error else "captured" if kind == "listen" else "ready"
                        if key == "research" and self.tasks.get(task_id)["state"] != "ready":
                            status = "finished; see task"
                        self.event(kind, status, room, mid)
                    del self.jobs[key]

        threading.Thread(target=run, daemon=True).start()

    def call(self, route, data):
        fields = SCHEMA.get(route)
        if fields is None or type(data) is not dict or set(data) != set(fields.split()):
            raise ValueError("Unexpected request")
        for k, v in data.items():
            if k in ("revision", "index"):
                if type(v) is not int or v < 0:
                    raise ValueError("Invalid revision or step")
            elif k == "remember":
                if type(v) is not bool:
                    raise ValueError("Invalid credential preference")
            elif type(v) is not str or len(v) > (6100 if k == "steps" else 4000) or "\0" in v:
                raise ValueError("Invalid text or length")
        if route == "browse":
            # Tk owns its event loop on a dedicated interpreter main thread.
            with self.picker:
                result = subprocess.run([sys.executable, "-m", "anakin.folder_picker"],
                                        capture_output=True, timeout=120,
                                        creationflags=subprocess.CREATE_NO_WINDOW)
                if result.returncode:
                    raise ValueError("Picker unavailable. Paste a local path.")
                return dict(folder=result.stdout.decode("utf-8"))
        if route == "health":
            return model_health()
        if route == "audit":
            return inspect(model=self.settings.selected())
        if route == "select":
            self.settings.select(data["model"], model_health()["models"])
            return {}
        with self.lock:
            if route != "key" and any(
                KEY_PATTERN.search(value) or (self.credential.key and self.credential.key in value)
                for value in data.values() if isinstance(value, str)
            ):
                raise ValueError("Possible API credential detected. Use the private Settings field.")
            return self.handle(route, **data) or {}

    def handle(self, route, id="", text="", action="", revision=0, index=0, **kw):
        self.actions.expire()
        if self.research_preview and self.research_preview["expires"] < time.monotonic():
            self.research_preview = None
        if route == "profile":
            name = kw["name"].strip()
            if len(name)>48 or any(not (c.isalpha() or c in " .-'") for c in name):
                raise ValueError("Use a name of up to 48 letters, spaces or name punctuation.")
            with self.db.connection() as db:
                db.executemany("INSERT OR REPLACE INTO preferences VALUES (?,?)",
                               (("owner_name",name),("share_name",str(int(kw["remember"])))))
        elif route == "connection":
            if kw["provider"] not in ("local", "nim"):
                raise ValueError("Unknown provider")
            model = validate_model(kw["model"])
            self.invalidate_cloud()
            with self.db.connection() as db:
                db.executemany("INSERT OR REPLACE INTO preferences VALUES (?,?)",
                               (("provider", kw["provider"]), ("nim_model", model)))
        elif route == "key":
            self.credential.save(kw["secret"], kw["remember"])
            self.invalidate_cloud()
        elif route == "forget":
            self.credential.forget()
            self.invalidate_cloud()
        elif route == "stoptest":
            self.stop("test_nim")
        elif route == "test_nim":
            provider = self.cloud(max_tokens=24)

            def probe():
                reply = "".join(provider.stream([{"role":"user","content":"Reply with only OK."}], timeout=25))
                if not reply.strip():
                    raise ValueError("NVIDIA returned no text. Try a different accessible catalogue model.")
                return "NVIDIA returned text for the neutral test request."

            self.start("test_nim", provider, probe)
        elif route == "state":
            with self.db.connection() as db:
                rooms = [dict(r) for r in db.execute("SELECT * FROM rooms ORDER BY rowid DESC")]
                activity = [dict(r) for r in db.execute("SELECT * FROM activity WHERE room=? ORDER BY id DESC LIMIT 16", (self.room,))]
                cards = dict(db.execute("SELECT task,after_id FROM cards WHERE room=?", (self.room,)))
            rows = self.messages()
            if "chat" in self.jobs and rows:
                rows[-1]["content"] = self.jobs["chat"][2]
            tasks = self.tasks.list()
            with self.db.connection() as db:
                events = {}
                for event in db.execute("SELECT * FROM task_events ORDER BY id DESC"):
                    recent = events.setdefault(event["task_id"], [])
                    if len(recent) < 50:
                        recent.append(dict(event))
            for t in tasks:
                t["events"] = events.get(t["id"], [])
            active_voice = self.jobs.get("voice")
            voice_job = None if not active_voice else {"type":active_voice[0].operation,
                "elapsed":round(time.monotonic()-self.voice_started,1)}
            return dict(room=self.room, rooms=rooms, messages=rows, cards=cards, tasks=tasks,
                        activity=activity, profile=self.profile(), voice_job=voice_job,
                        samples=self.db.list(), history=self.actions.history(), jobs=list(self.jobs),
                        results=self.results.copy(), model=self.settings.selected(), connection=self.connection())
        elif route == "stopplan":
            self.stop("plan")
        elif route in ("switch", "new"):
            self.actions.clear()
            self.research_preview = None
            for key in ("chat", "plan", "voice"):
                self.stop(key)
            with self.db.connection() as db:
                if route == "new":
                    id = str(uuid4())
                    db.execute("INSERT INTO rooms VALUES (?, 'New chat', ?)",
                               (id, self.connection()["provider"]))
                elif not db.execute("SELECT 1 FROM rooms WHERE id=?", (id,)).fetchone():
                    raise ValueError("Unknown conversation")
                self.room = id
        elif route == "deny":
            self.actions.clear("denied")
        elif route == "approve":
            if not self.actions.approve(id, text):
                raise ValueError("Expired, changed or failed. Check action history.")
            self.event("action", "launch requested")
        elif route == "stop":
            self.stop("chat")
            self.stop("plan")
        elif route == "quiet":
            self.stop("voice")
        elif route in ("listen", "speak"):
            args = {}
            if route == "speak":
                replies = [m for m in self.messages() if m["role"] == "assistant" and m["status"] == "complete"]
                if not replies:
                    raise ValueError("No completed reply in this chat")
                args["text"] = replies[-1]["content"][:4000]
            job = SpeechJob(route, **args)
            self.start("voice", job, job.run)
        elif route in ("suggest","suggest_cloud"):
            provider = self.cloud() if route == "suggest_cloud" else Ollama(self.settings.selected())
            self.start("plan", provider, lambda: suggest_plan(text, provider))
        elif route in ("send","send_room"):
            if route == "send_room" and kw["room"] != self.room:
                raise ValueError("Conversation changed. Review your message before sending.")
            if not text.strip() or "chat" in self.jobs:
                raise ValueError("Enter a message or stop the active reply")
            self.actions.clear()
            if parse_action(text):
                preview = self.actions.request(text)
                return dict(ticket=preview.id, app=preview.app)
            if re.fullmatch(r"(?:what(?:'s| is) (?:the )?|check (?:the )?|show me (?:the )?)?"
                            r"(?:current )?(?:weather|forecast)(?: (?:in|for|at) .{1,100})?[?.!]?",
                            text.strip(), re.I):
                self.event("weather", "unavailable")
                return {"unavailable":"Live weather lookup is unavailable. No forecast was fetched."}
            objective = chat_research(text) or chat_task(text)
            if objective:
                kind = "plan"
                if chat_research(text):
                    kind = "cloud_research" if self.connection()["room_provider"] == "nim" else "research"
                return dict(kind=kind, objective=objective,
                            name=objective[:60], steps=plan_steps(objective))
            cloud_room = self.connection()["room_provider"] == "nim"
            if cloud_room and route != "send_room":
                raise ValueError("Select the intended NVIDIA conversation before sending.")
            provider = self.cloud() if cloud_room else Ollama(self.settings.selected())
            rows = self.messages()
            context = []
            for a,b in reversed(list(zip(rows[::2],rows[1::2]))[-12:]):
                if b["status"] != "complete" or REASONING_BLOCK.search(b["content"]):
                    continue
                pair = [dict(role=m["role"], content=m["content"]) for m in (a,b)]
                if sum(len(m["content"]) for m in pair+context) > 12000:
                    break
                context[:0] = pair
            with self.db.connection() as db:
                for role, body, status in [("user",text,"complete"),("assistant","","streaming")]:
                    mid = db.execute("INSERT INTO messages(role,content,status) VALUES(?,?,?)",
                                     (role,body,status)).lastrowid
                    db.execute("INSERT INTO links VALUES(?,?)", (mid,self.room))
                if not rows:
                    db.execute("UPDATE rooms SET title=? WHERE id=?", (text[:48],self.room))
            messages = [self.persona(), *context, {"role":"user","content":text}]
            self.start("chat", provider, lambda: provider.stream(messages), mid)
            return {"message":mid}
        elif route == "discard_research":
            if self.research_preview and self.research_preview["ticket"] == kw["ticket"]:
                self.research_preview = None
        elif route == "preview_research":
            task = self.tasks.get(id)
            if task["revision"] != revision or task["kind"] != "cloud_research" or task["state"] != "draft":
                raise ValueError("Save and review a current cloud research draft first.")
            self.cloud(task["model"])
            messages, files, partial = prepare_research(task["folder"], task["objective"])
            if any(KEY_PATTERN.search(m["content"]) or self.credential.key in m["content"] for m in messages):
                raise ValueError("Potential credential in this preview. Choose a different scope.")
            ticket = secrets.token_urlsafe(24)
            self.research_preview = dict(id=id, revision=revision, ticket=ticket, messages=messages,
                                         files=files, partial=partial, expires=time.monotonic()+120)
            return dict(ticket=ticket, messages=messages, model=task["model"])
        elif route == "consent_research":
            preview = self.research_preview
            task = self.tasks.get(id)
            if (not preview or preview["id"] != id or preview["revision"] != revision or
                    task["revision"] != revision or task["state"] != "draft" or
                    preview["ticket"] != kw["ticket"] or "research" in self.jobs):
                raise ValueError("Preview expired, changed or research is busy. Review again.")
            provider = self.cloud(task["model"])
            self.research_preview = None
            self.tasks.transition(id, "approve")

            def perform():
                self.tasks.run_one(id, cloud_runner=lambda: analyze_research(
                    preview["messages"], preview["files"], preview["partial"], provider,
                    provider.cancelled.is_set))

            self.start("research", provider, perform, task_id=id)
        elif route in ("task", "save"):
            if id and self.tasks.get(id)["revision"] != revision:
                raise ValueError("Task changed. Review it again.")
            if route == "save":
                if kw["kind"] == "cloud_research":
                    kw["model"] = self.connection()["nim_model"]
                if id and self.research_preview and self.research_preview["id"] == id:
                    self.research_preview = None
                step_text = kw.pop("steps")
                steps = step_text.splitlines() if kw["kind"] == "plan" else []
                key = self.tasks.save(**kw, steps=steps or None, task_id=id or None)
                if not id:
                    with self.db.connection() as db:
                        db.execute("INSERT INTO cards VALUES(?,?,?)", (key,self.room,
                                   db.execute("SELECT coalesce(max(id),0) FROM messages").fetchone()[0]))
                return dict(id=key)
            cloud_task = self.tasks.get(id)["kind"] == "cloud_research"
            if cloud_task and action in ("approve", "resume") and self.tasks.get(id)["result"] is None:
                raise ValueError("Edit the draft and review a fresh cloud preview before sending.")
            if action == "mark":
                self.tasks.mark(id,index)
            elif self.tasks.transition(id,action) == "queued":
                launch(self.db.directory,id)
            if cloud_task and action in ("cancel", "pause"):
                self.research_preview = None
                active = self.jobs.get("research")
                if active and active[1] == id:
                    active[0].cancel()
        elif route == "sample":
            if action == "authorize" and not id:
                id = self.db.submit(True)
            elif action in ("pause","resume","cancel","approve","deny") and id:
                self.db.transition(id,action)
            else:
                raise ValueError("Unsupported sample operation")
            if action in ("authorize","resume","approve"):
                launch(self.db.directory,sample_id=id)

    def shutdown(self):
        self.actions.clear()
        for key in list(self.jobs):
            self.stop(key)


class Handler(BaseHTTPRequestHandler):
    timeout = 8
    def log_message(self, *args):
        pass

    def reply(self, status, value, mime="application/json"):
        body = value if isinstance(value,bytes) else json.dumps(value).encode()
        self.send_response(status)
        self.send_header("Content-Type",mime)
        self.send_header("Content-Length",str(len(body)))
        self.send_header("Cache-Control","no-store")
        self.send_header("Referrer-Policy","no-referrer")
        self.send_header("X-Content-Type-Options","nosniff")
        self.send_header("Content-Security-Policy","default-src 'none'; style-src 'self'; script-src 'self'; connect-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'")
        self.end_headers()
        try:
            self.wfile.write(body)
        except ConnectionError:
            pass  # Edge closed during an outstanding status request.

    def do_GET(self):
        assets = {"/core.js":("core.js","application/javascript"),"/":("index.html","text/html; charset=utf-8"),"/ui.js":("ui.js","application/javascript"),
                  "/ui.css":("ui.css","text/css")}
        if self.headers.get("Host") != self.server.host or self.path not in assets:
            return self.reply(403,{})
        file,mime = assets[self.path]
        self.reply(200,Path(__file__).with_name(file).read_bytes(),mime)

    def do_POST(self):
        s = self.server
        if (self.headers.get("Host") != s.host or self.headers.get("Origin") != "http://"+s.host
                or not secrets.compare_digest(self.headers.get("Authorization","").encode(),s.auth)
                or self.headers.get("Content-Type") != "application/json"):
            return self.reply(403,{})
        try:
            size = int(self.headers.get("Content-Length","0"))
            if not 0 < size <= 65536:
                raise ValueError("Invalid size")
            value = s.app.call(self.path[1:],json.loads(self.rfile.read(size)))
        except (ValueError,RuntimeError,OSError) as exc:
            return self.reply(400,dict(error=str(exc)[:200]))
        except Exception:
            return self.reply(500,dict(error="Local operation failed"))
        self.reply(200,value)


def server(directory):
    s = ThreadingHTTPServer(("127.0.0.1",0),Handler)
    s.host = "127.0.0.1:"+str(s.server_port)
    s.auth = ("Bearer "+secrets.token_urlsafe(32)).encode()
    s.app = Desktop(directory)
    s.timeout = .4
    return s


def open_desktop(directory):
    if not EDGE.is_file():
        raise ValueError("Edge unavailable. Open Launch ANAKIN Legacy.cmd")
    with server(directory) as s, tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as profile:
        url = "http://"+s.host+"/#"+s.auth.decode()[7:]
        proc = subprocess.Popen([str(EDGE),"--user-data-dir="+profile,"--no-first-run",
            "--no-default-browser-check","--disable-background-networking","--disable-sync",
            "--disable-extensions","--disable-background-mode","--app="+url])
        while proc.poll() is None:
            s.handle_request()
        with s.app.lock:
            s.app.shutdown()
