"""Automated live GUI probe, invoked by the opt-in test."""
import runpy
import sqlite3
import sys
import time
import tkinter as tk
from pathlib import Path
from tkinter import ttk

directory = Path(sys.argv[1])
reopen = len(sys.argv) > 2 and sys.argv[2] == "reopen"
original_init = tk.Tk.__init__
errors = []


def initialize(root, *args, **kwargs):
    original_init(root, *args, **kwargs)
    deadline = time.monotonic() + 150
    stage = 0

    def fail(error):
        errors.append(str(error))
        root.destroy()

    def widgets(parent):
        for child in parent.winfo_children():
            yield child
            yield from widgets(child)

    def button(label):
        return next(widget for widget in widgets(root)
                    if isinstance(widget, ttk.Button) and widget.cget("text") == label)

    def send(text):
        entry = next(widget for widget in widgets(root)
                     if isinstance(widget, tk.Text) and widget.cget("state") == "normal")
        entry.insert("1.0", text)
        if not entry.bind("<Control-Return>"):
            raise AssertionError("Send keyboard binding missing")
        button("Send").invoke()

    def rows():
        with sqlite3.connect(directory / "tasks.sqlite3") as db:
            return db.execute("SELECT content, status FROM messages WHERE role = 'assistant' ORDER BY id").fetchall()

    def tick():
        nonlocal stage
        try:
            if time.monotonic() > deadline:
                raise TimeoutError("GUI probe timed out")
            if stage == 0:
                send("Remember the codeword amber. Reply briefly.")
                stage = 1
            elif stage == 1 and len(rows()) == 1 and rows()[0][1] == "complete":
                send("What codeword did I give you? Reply with only the codeword.")
                stage = 2
            elif stage == 2 and len(rows()) == 2 and rows()[1][1] == "complete":
                if "amber" not in rows()[1][0].lower():
                    raise AssertionError("Second turn did not recall the codeword")
                send("Write a long story about a mountain.")
                stage = 3
            elif stage == 3 and len(rows()) == 3 and rows()[2][0]:
                button("Stop").invoke()
                if rows()[2][1] != "cancelled":
                    raise AssertionError("Cancellation was not persisted")
                root.tk.call(root.protocol("WM_DELETE_WINDOW"))
                return
            elif stage and rows() and rows()[-1][1] == "interrupted":
                raise AssertionError("Local provider failed")
            root.after(100, tick)
        except Exception as error:
            fail(error)

    def verify_reopen():
        try:
            transcript = next(widget for widget in widgets(root) if isinstance(widget, tk.Text) and widget.cget("state") == "disabled")
            text = transcript.get("1.0", "end")
            if "amber" not in text.lower() or "cancelled" not in text:
                raise AssertionError("Reopened transcript is incomplete")
            root.tk.call(root.protocol("WM_DELETE_WINDOW"))
        except Exception as error:
            fail(error)

    root.after(300, verify_reopen if reopen else tick)


tk.Tk.__init__ = initialize
sys.argv = ["anakin", "--data-dir", str(directory), "gui"]
runpy.run_module("anakin", run_name="__main__")
if errors:
    raise RuntimeError(errors[0])
