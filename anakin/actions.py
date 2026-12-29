"""One-use approvals for two fixed Windows applications."""
import ctypes
import os
import subprocess
import time
from dataclasses import dataclass
from pathlib import Path
from uuid import uuid4

APPS = {
    "calculator": ("Calculator", "calc.exe"),
    "notepad": ("Notepad", "notepad.exe"),
}
TTL = 30


def close_typo(word, expected):
    if word == expected:
        return True
    if len(word) == len(expected):
        differences = [i for i, pair in enumerate(zip(word, expected)) if pair[0] != pair[1]]
        if len(differences) == 1 and len(expected) >= 5:
            return True
        if len(differences) == 2:
            first, second = differences
            return second == first + 1 and word[first] == expected[second] and word[second] == expected[first]
    if len(expected) >= 5 and abs(len(word) - len(expected)) == 1:
        longer, shorter = sorted((word, expected), key=len, reverse=True)
        return any(longer[:i] + longer[i + 1:] == shorter for i in range(len(longer)))
    return False


def parse_action(text):
    words = text.lower().strip().rstrip(".!?").split()
    if words[:2] in (["can", "you"], ["could", "you"]):
        words = words[2:]
    if words[:1] == ["please"]:
        words = words[1:]
    if words[-1:] == ["please"]:
        words = words[:-1]
    if len(words) == 3 and words[1] == "windows":
        words.pop(1)
    if len(words) != 2:
        return None
    verb, target = words
    if not any(close_typo(verb, candidate) for candidate in ("open", "launch", "start")):
        return None
    matches = [app for app in APPS if close_typo(target, app)]
    return matches[0] if len(matches) == 1 else None


def app_paths():
    if os.name != "nt":
        raise ValueError("Windows applications unavailable")
    buffer = ctypes.create_unicode_buffer(32768)
    length = ctypes.windll.kernel32.GetSystemDirectoryW(buffer, len(buffer))
    if not 0 < length < len(buffer):
        raise OSError("Windows system directory unavailable")
    return {name: Path(buffer.value) / executable for name, (_, executable) in APPS.items()}


def dispatch(app):
    if app not in APPS:
        raise ValueError("Windows application unavailable")
    executable = app_paths()[app]
    subprocess.Popen([str(executable)], shell=False, close_fds=True)


@dataclass(frozen=True)
class Preview:
    id: str
    session: str
    app: str
    source: str
    expires: float


class ActionSession:
    """UI-thread controller. Approvals exist only as a current in-memory preview."""
    def __init__(self, journal, launcher=dispatch, clock=time.monotonic):
        self.journal = journal
        self.launcher = launcher
        self.clock = clock
        self.session = str(uuid4())
        self.preview = None
        with journal.connection() as db:
            db.execute("""CREATE TABLE IF NOT EXISTS action_events (
                id INTEGER PRIMARY KEY, request_id TEXT NOT NULL, action TEXT NOT NULL,
                status TEXT NOT NULL, timestamp TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
            )""")

    def event(self, preview, status):
        with self.journal.connection() as db:
            db.execute("INSERT INTO action_events(request_id, action, status) VALUES (?, ?, ?)",
                       (preview.id, preview.app, status))

    def history(self):
        with self.journal.connection() as db:
            return [dict(row) for row in db.execute("SELECT * FROM action_events ORDER BY id DESC LIMIT 100")]

    def request(self, text):
        self.clear("cancelled")
        app = parse_action(text)
        if app is None:
            return None
        preview = Preview(str(uuid4()), self.session, app, text, self.clock() + TTL)
        self.event(preview, "requested")
        self.preview = preview
        return preview

    def clear(self, status="cancelled"):
        preview = self.preview
        self.preview = None
        if preview:
            self.event(preview, status)

    def expire(self):
        if self.preview and self.clock() >= self.preview.expires:
            self.clear("expired")
            return True
        return False

    def approve(self, preview_id, source):
        preview = self.preview
        if not preview or preview.id != preview_id or preview.session != self.session:
            return False
        if self.expire():
            return False
        if source != preview.source:
            self.clear("cancelled")
            return False
        # Consume before dispatch, including when dispatch fails.
        self.preview = None
        self.event(preview, "confirmed")
        try:
            self.launcher(preview.app)
        except (OSError, ValueError):
            self.event(preview, "failed")
            return False
        self.event(preview, "opened")
        return True
