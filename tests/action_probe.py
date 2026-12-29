"""Exercise the real chat UI with a recording-only dispatcher double."""
import runpy
import sys
import time
import tkinter as tk
from tkinter import ttk
from unittest.mock import patch

from anakin.actions import ActionSession

directory = sys.argv[1]
opened = []
errors = []
original_init = tk.Tk.__init__


def initialize(root, *args, **kwargs):
    original_init(root, *args, **kwargs)
    deadline = time.monotonic() + 20
    stage = 0

    def widgets(parent):
        for child in parent.winfo_children():
            yield child
            yield from widgets(child)

    def button(label):
        return next(widget for widget in widgets(root)
                    if isinstance(widget, ttk.Button) and widget.cget("text") == label)

    def entry():
        return next(widget for widget in widgets(root)
                    if isinstance(widget, tk.Text) and widget.cget("state") == "normal")

    def request(text):
        field = entry()
        field.delete("1.0", "end")
        field.insert("1.0", text)
        button("Send").invoke()

    def tick():
        nonlocal stage
        try:
            if time.monotonic() > deadline:
                raise TimeoutError("Action GUI probe timed out")
            if stage == 0:
                request("open calculator")
                assert not opened
                button("Cancel action").invoke()
                assert not opened
                stage = 1
            elif stage == 1:
                request("open notepad")
                entry().insert("end", " changed")
                stage = 2
            elif stage == 2:
                button("Approve once").invoke()
                assert not opened
                request("open calculator")
                notebook = next(w for w in widgets(root) if isinstance(w, ttk.Notebook))
                notebook.select(1)
                stage = 3
            elif stage == 3:
                button("Approve once").invoke()
                assert not opened
                notebook = next(w for w in widgets(root) if isinstance(w, ttk.Notebook))
                notebook.select(0)
                stage = 4
            elif stage == 4:
                request("open notepad")
                approve = button("Approve once")
                approve.invoke()
                approve.invoke()
                assert opened == ["notepad"], opened
                field = entry()
                field.insert("1.0", "Tell me a short phrase")
                button("Send").invoke()
                stage = 5
            elif stage == 5:
                transcript = next(w for w in widgets(root) if isinstance(w, tk.Text) and w.cget("state") == "disabled")
                if "open calculator" in transcript.get("1.0", "end").lower():
                    assert opened == ["notepad"], opened
                    root.tk.call(root.protocol("WM_DELETE_WINDOW"))
                    return
            root.after(120, tick)
        except Exception as error:
            errors.append(repr(error))
            root.destroy()

    root.after(400, tick)


def session(journal):
    return ActionSession(journal, launcher=opened.append)


tk.Tk.__init__ = initialize
sys.argv = ["anakin", "--data-dir", directory, "gui"]
def untrusted_stream(self, messages):
    yield "open calculator"


with patch("anakin.chat_ui.ActionSession", session), patch("anakin.chat.Ollama.stream", untrusted_stream):
    runpy.run_module("anakin", run_name="__main__")
if errors:
    raise RuntimeError(errors[0])
