"""Mapped-window layout probe for an isolated ANAKIN instance."""
import runpy
import sys
import time
import tkinter as tk
from tkinter import ttk
from unittest.mock import patch

directory = sys.argv[1]
original_init = tk.Tk.__init__
errors = []
sizes = []


def initialize(root, *args, **kwargs):
    original_init(root, *args, **kwargs)
    deadline = time.monotonic() + 25
    stage = 0

    def widgets(parent):
        for child in parent.winfo_children():
            yield child
            yield from widgets(child)

    def button(label):
        return next(w for w in widgets(root)
                    if isinstance(w, ttk.Button) and w.cget("text") == label)

    def check_bounds(widget):
        root.update_idletasks()
        assert widget.winfo_ismapped(), f"{widget} is unmapped"
        x, y = widget.winfo_rootx(), widget.winfo_rooty()
        right, bottom = x + widget.winfo_width(), y + widget.winfo_height()
        parent = widget.master
        while parent is not None:
            px, py = parent.winfo_rootx(), parent.winfo_rooty()
            assert x >= px and y >= py and right <= px + parent.winfo_width() and bottom <= py + parent.winfo_height(), (
                f"{widget} bounds {(x, y, right, bottom)} clipped by {parent} "
                f"{(px, py, px + parent.winfo_width(), py + parent.winfo_height())}")
            parent = parent.master
        assert 0 <= x < right <= root.winfo_screenwidth()
        assert 0 <= y < bottom <= root.winfo_screenheight()

    def tick():
        nonlocal stage
        try:
            if time.monotonic() > deadline:
                raise TimeoutError("Layout probe timed out")
            send = button("Send")
            chat = send.master.master
            entry = next(w for w in chat.winfo_children() if isinstance(w, tk.Text))
            notebook = next(w for w in widgets(root) if isinstance(w, ttk.Notebook))
            if stage == 0:
                root.geometry("850x580")
            elif stage == 1:
                check_bounds(entry)
                check_bounds(send)
                sizes.append((root.winfo_width(), root.winfo_height()))
                entry.insert("1.0", "A short test message")
                send.invoke()
            elif stage == 2:
                root.geometry("560x350")
            elif stage == 3:
                check_bounds(entry)
                check_bounds(send)
                sizes.append((root.winfo_width(), root.winfo_height()))
                entry.insert("1.0", "open calculator")
                send.invoke()
            elif stage == 4:
                check_bounds(button("Approve once"))
                check_bounds(button("Cancel action"))
                check_bounds(entry)
                check_bounds(send)
                button("Cancel action").invoke()
                notebook.select(1)
            elif stage == 5:
                notebook.select(0)
            elif stage == 6:
                check_bounds(entry)
                check_bounds(send)
                entry.delete("1.0", "end")
                entry.insert("1.0", "After returning from Voice")
                send.invoke()
            elif stage == 7:
                transcript = next(w for w in widgets(chat) if isinstance(w, tk.Text) and w.cget("state") == "disabled")
                assert "Fixture reply" in transcript.get("1.0", "end")
                root.tk.call(root.protocol("WM_DELETE_WINDOW"))
                return
            stage += 1
            root.after(250, tick)
        except Exception as error:
            errors.append(repr(error))
            root.tk.call(root.protocol("WM_DELETE_WINDOW"))

    root.after(500, tick)


def stream(self, messages):
    yield "Fixture reply"


def session(journal):
    from anakin.actions import ActionSession
    return ActionSession(journal, launcher=lambda app: (_ for _ in ()).throw(AssertionError("Unexpected action")))


tk.Tk.__init__ = initialize
sys.argv = ["anakin", "--data-dir", directory, "gui"]
with patch("anakin.chat.Ollama.stream", stream), patch("anakin.chat_ui.ActionSession", session):
    runpy.run_module("anakin", run_name="__main__")
if errors:
    raise RuntimeError(errors[0])
print("Mapped viewport sizes:", sizes)
