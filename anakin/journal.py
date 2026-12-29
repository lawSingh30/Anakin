"""Transactional task journal for the bounded sample report."""
import json
import sqlite3
from contextlib import contextmanager
from pathlib import Path
from uuid import uuid4

SAMPLE = (12, 18, 9, 21, 15, 24)


class Journal:
    def __init__(self, directory):
        self.directory = Path(directory)
        self.directory.mkdir(parents=True, exist_ok=True)
        self.path = self.directory / "tasks.sqlite3"
        with self.connection() as db:
            db.execute("""CREATE TABLE IF NOT EXISTS tasks (
                id TEXT PRIMARY KEY, state TEXT NOT NULL, checkpoint INTEGER NOT NULL,
                values_json TEXT NOT NULL, result TEXT, error TEXT
            )""")

    @contextmanager
    def connection(self):
        db = sqlite3.connect(self.path, timeout=5)
        db.row_factory = sqlite3.Row
        try:
            with db:
                yield db
        finally:
            db.close()

    def submit(self, authorized=False):
        task_id = str(uuid4())
        state = "queued" if authorized else "pending"
        with self.connection() as db:
            db.execute("INSERT INTO tasks VALUES (?, ?, 0, ?, NULL, NULL)",
                       (task_id, state, json.dumps(SAMPLE)))
        return task_id

    def get(self, task_id):
        with self.connection() as db:
            row = db.execute("SELECT * FROM tasks WHERE id = ?", (task_id,)).fetchone()
        if row is None:
            raise ValueError("Unknown task")
        return dict(row)

    def list(self):
        with self.connection() as db:
            return [dict(row) for row in db.execute("SELECT * FROM tasks ORDER BY rowid DESC")]

    def transition(self, task_id, action):
        allowed = {
            "approve": (("pending",), "queued"),
            "deny": (("pending",), "denied"),
            "pause": (("queued", "running"), "paused"),
            "resume": (("paused",), "queued"),
            "cancel": (("pending", "queued", "running", "paused"), "cancelled"),
        }
        if action not in allowed:
            raise ValueError("Unknown action")
        states, destination = allowed[action]
        with self.connection() as db:
            placeholders = ",".join("?" for _ in states)
            cursor = db.execute(
                f"UPDATE tasks SET state = ? WHERE id = ? AND state IN ({placeholders})",
                (destination, task_id, *states),
            )
            if cursor.rowcount != 1:
                raise ValueError("Task cannot perform that action in its current state")

    def step(self, task_id=None):
        """Commit one checkpoint and its result atomically. Safe across workers."""
        with self.connection() as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute(
                """SELECT * FROM tasks WHERE state IN ('queued', 'running')
                AND (? IS NULL OR id=?) ORDER BY rowid LIMIT 1""", (task_id, task_id)
            ).fetchone()
            if row is None:
                return False
            checkpoint = row["checkpoint"]
            values = json.loads(row["values_json"])
            if not isinstance(values, list) or not values or any(type(v) is not int for v in values) or not 0 <= checkpoint <= len(values):
                db.execute("UPDATE tasks SET state = 'failed', error = ? WHERE id = ?",
                           ("Invalid sample checkpoint", row["id"]))
                return True
            if checkpoint < len(values):
                db.execute("UPDATE tasks SET state = 'running', checkpoint = ? WHERE id = ?",
                           (checkpoint + 1, row["id"]))
            else:
                report = json.dumps({"count": len(values), "sum": sum(values),
                                     "mean": sum(values) / len(values)}, sort_keys=True)
                db.execute("UPDATE tasks SET state = 'completed', result = ? WHERE id = ?",
                           (report, row["id"]))
            return True
