"""Reviewed, durable tasks with fixed, bounded local operations."""
import json
import re
from uuid import uuid4

from anakin.workspace import inventory, validate_folder

KINDS = ("plan", "inventory", "research", "cloud_research")


def plan_steps(objective):
    lines = [re.sub(r"^[-*\d.\s]+", "", line).strip()
             for line in objective.splitlines() if line.strip()]
    if len(lines) == 1:
        lines = [part.strip() for part in re.split(r"[;]\s*|(?<=[.!?])\s+", lines[0]) if part.strip()]
    if len(lines) > 1:
        return [line[:300] for line in lines[:20]]
    subject = objective[:220]
    return ["Define the desired outcome for: " + subject,
            "Carry out: " + subject, "Review the outcome against: " + subject]


def chat_task(text):
    match = re.fullmatch(r"(?:create task|task)\s*:\s*(.+)", text.strip(), re.I | re.S)
    if match:
        return match.group(1).strip()
    match = re.fullmatch(
        r"(?:(?:can|could|would) you\s+|please\s+)?(?:create|make|draft|prepare|build)\s+"
        r"(?:a\s+|an\s+)?(?:task|plan|checklist)\s+(?:(?:for|to|about|of)\s+)?(.+)",
        text.strip(), re.I | re.S)
    return match.group(1).strip() if match else None


def chat_research(text):
    match = re.fullmatch(r"(?:(?:can|could|would) you\s+|please\s+)?(?:review|inspect|research|analy[sz]e)\s+"
                         r"(?:my|the|this|a)\s+(?:workspace|project|folder)(?:\s+(?:for|to|about)\s+(.+))?",
                         text.strip(), re.I | re.S)
    return (match.group(1) or "Review the workspace and propose next steps") if match else None


class UserTasks:
    def __init__(self, journal):
        self.journal = journal
        with journal.connection() as db:
            db.execute("""CREATE TABLE IF NOT EXISTS user_tasks (
                id TEXT PRIMARY KEY, name TEXT NOT NULL, objective TEXT NOT NULL,
                kind TEXT NOT NULL, folder TEXT, steps TEXT NOT NULL, state TEXT NOT NULL,
                result TEXT, revision INTEGER NOT NULL DEFAULT 0,
                updated TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP)""")
            columns = {row["name"] for row in db.execute("PRAGMA table_info(user_tasks)")}
            if "model" not in columns:
                db.execute("ALTER TABLE user_tasks ADD COLUMN model TEXT")
            db.execute("""CREATE TABLE IF NOT EXISTS task_events (
                id INTEGER PRIMARY KEY, task_id TEXT NOT NULL, state TEXT NOT NULL,
                revision INTEGER NOT NULL, at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP)""")
            db.execute("""CREATE TRIGGER IF NOT EXISTS user_task_created AFTER INSERT ON user_tasks
                BEGIN INSERT INTO task_events(task_id,state,revision) VALUES (NEW.id,NEW.state,NEW.revision); END""")
            db.execute("""CREATE TRIGGER IF NOT EXISTS user_task_changed AFTER UPDATE ON user_tasks
                WHEN NEW.revision != OLD.revision
                BEGIN INSERT INTO task_events(task_id,state,revision)
                VALUES (NEW.id,CASE WHEN NEW.state=OLD.state THEN 'updated' ELSE NEW.state END,NEW.revision); END""")

    def events(self, task_id):
        with self.journal.connection() as db:
            return [dict(row) for row in db.execute(
                "SELECT state,revision,at FROM task_events WHERE task_id=? ORDER BY id DESC LIMIT 50", (task_id,))]

    def validate(self, name, objective, kind, folder, steps):
        if not name.strip() or len(name) > 100 or not objective.strip() or len(objective) > 4000:
            raise ValueError("Enter a name (100 characters) and objective (4,000 characters)")
        if kind not in KINDS:
            raise ValueError("Unsupported task type")
        if kind in ("inventory", "research", "cloud_research"):
            if not folder:
                raise ValueError("Choose a local folder for this task")
            validate_folder(folder)
        elif folder:
            raise ValueError("Plans cannot access folders")
        if len(steps) > 20 or any(not isinstance(step, str) or not step.strip() or len(step) > 300 for step in steps):
            raise ValueError("Use up to 20 nonempty steps of 300 characters each")

    def save(self, name, objective, kind="plan", folder=None, steps=None, task_id=None, model=None):
        name, objective = name.strip(), objective.strip()
        if steps is None:
            steps = plan_steps(objective) if kind == "plan" else []
        self.validate(name, objective, kind, folder, steps)
        from anakin.models import ModelSettings
        if kind == "research":
            model = ModelSettings(self.journal).selected()
        elif kind == "cloud_research":
            from anakin.nim import validate_model
            model = validate_model(model or "")
        else:
            model = None
        encoded = json.dumps([{"text": step.strip(), "done": False} for step in steps])
        with self.journal.connection() as db:
            if task_id:
                cursor = db.execute("""UPDATE user_tasks SET name=?, objective=?, kind=?, folder=?,
                    steps=?, model=?, state='draft', result=NULL, revision=revision+1, updated=CURRENT_TIMESTAMP
                    WHERE id=? AND state IN ('draft','paused','ready','failed')""",
                    (name, objective, kind, folder, encoded, model, task_id))
                if cursor.rowcount != 1:
                    raise ValueError("Pause the task before editing")
            else:
                task_id = str(uuid4())
                db.execute("""INSERT INTO user_tasks(id,name,objective,kind,folder,steps,model,state)
                    VALUES (?,?,?,?,?,?,?,'draft')""", (task_id,name,objective,kind,folder,encoded,model))
        return task_id

    def get(self, task_id):
        with self.journal.connection() as db:
            row = db.execute("SELECT * FROM user_tasks WHERE id=?", (task_id,)).fetchone()
            if row is None:
                raise ValueError("Unknown task")
            return dict(row)

    def list(self):
        with self.journal.connection() as db:
            return [dict(row) for row in db.execute("SELECT * FROM user_tasks ORDER BY rowid DESC")]

    def transition(self, task_id, action):
        rules = {
            "approve": (("draft",), "queued"),
            "pause": (("queued", "running", "ready"), "paused"),
            "resume": (("paused", "queued", "running"), None),
            "cancel": (("draft", "queued", "running", "ready", "paused"), "cancelled"),
        }
        if action not in rules:
            raise ValueError("Unsupported action")
        allowed, destination = rules[action]
        with self.journal.connection() as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("SELECT state,result FROM user_tasks WHERE id=?", (task_id,)).fetchone()
            if not row or row["state"] not in allowed:
                raise ValueError("Task cannot perform that action now")
            if destination is None:
                destination = "ready" if row["result"] is not None else "queued"
            db.execute("""UPDATE user_tasks SET state=?, revision=revision+1,
                updated=CURRENT_TIMESTAMP WHERE id=?""", (destination,task_id))
            return destination

    def mark(self, task_id, index):
        with self.journal.connection() as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("SELECT * FROM user_tasks WHERE id=?", (task_id,)).fetchone()
            if not row or row["state"] != "ready" or row["kind"] not in ("plan", "research", "cloud_research"):
                raise ValueError("Only a ready checklist can be checked off")
            steps = json.loads(row["steps"])
            if not 0 <= index < len(steps):
                raise ValueError("Choose a step")
            steps[index]["done"] = not steps[index]["done"]
            state = "completed" if all(step["done"] for step in steps) else "ready"
            db.execute("""UPDATE user_tasks SET steps=?, state=?, revision=revision+1,
                updated=CURRENT_TIMESTAMP WHERE id=?""", (json.dumps(steps),state,task_id))

    def run_one(self, task_id=None, cloud_runner=None):
        # Revision checks discard stale results after pause, edit or cancellation.
        with self.journal.connection() as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("""SELECT * FROM user_tasks WHERE state IN ('queued','running')
                AND (? IS NULL OR id=?) ORDER BY rowid LIMIT 1""", (task_id,task_id)).fetchone()
            if not row:
                return False
            task = dict(row)
            revision = task["revision"] + 1
            db.execute("""UPDATE user_tasks SET state='running', revision=?,
                updated=CURRENT_TIMESTAMP WHERE id=?""", (revision,task["id"]))
        new_steps = None
        try:
            if task["kind"] == "plan":
                steps = json.loads(task["steps"])
                if not steps:
                    raise ValueError("Plan needs at least one step")
                result = {"summary": "Checklist ready", "steps": len(steps)}
                state = "ready"
            elif task["kind"] == "research":
                import threading
                from anakin.chat import Ollama
                from anakin.research import research
                if not task["model"]:
                    raise ValueError("Select a local model and save a new research draft")
                provider = Ollama(task["model"])
                stop = threading.Event()
                def watch():
                    while not stop.wait(0.25):
                        current = self.get(task["id"])
                        if current["revision"] != revision or current["state"] != "running":
                            provider.cancel()
                            return
                watcher = threading.Thread(target=watch, daemon=True)
                watcher.start()
                try:
                    result, steps = research(task["folder"], task["objective"], provider,
                                             provider.cancelled.is_set)
                    new_steps = json.dumps([{"text": step, "done": False} for step in steps])
                    state = "ready"
                finally:
                    stop.set()
                    watcher.join(timeout=1)
            elif task["kind"] == "cloud_research":
                if cloud_runner is None:
                    raise ValueError("Cloud research requires a fresh preview in the desktop app.")
                result, steps = cloud_runner()
                new_steps = json.dumps([{"text": step, "done": False} for step in steps])
                state = "ready"
            elif task["kind"] == "inventory":
                result = inventory(task["folder"])
                state = "completed"
            else:
                raise ValueError("Unsupported task type")
        except Exception as error:
            result, state = {"error": str(error)[:200]}, "failed"
        with self.journal.connection() as db:
            db.execute("""UPDATE user_tasks SET state=?, result=?, steps=COALESCE(?,steps), revision=revision+1,
                updated=CURRENT_TIMESTAMP WHERE id=? AND revision=? AND state='running'""",
                (state,json.dumps(result),new_steps,task["id"],revision))
        return True
