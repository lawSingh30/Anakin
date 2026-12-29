"""Isolated mapped task workflow using the real GUI and worker."""
import runpy
import sys
import time
import tkinter as tk
from tkinter import ttk
from unittest.mock import patch
from pathlib import Path

from anakin.journal import Journal
from anakin.user_tasks import UserTasks

directory = Path(sys.argv[1])
store = UserTasks(Journal(directory))
errors = []
original = tk.Tk.__init__


def initialize(root, *args, **kwargs):
    original(root, *args, **kwargs)
    deadline = time.monotonic() + 30
    stage = 0

    def widgets(parent):
        for child in parent.winfo_children():
            yield child
            yield from widgets(child)

    def button(label):
        return next(w for w in widgets(root) if isinstance(w, ttk.Button) and w.cget("text") == label)

    def mapped(widget):
        root.update_idletasks()
        assert widget.winfo_ismapped(), str(widget)
        x, y = widget.winfo_rootx(), widget.winfo_rooty()
        right, bottom = x + widget.winfo_width(), y + widget.winfo_height()
        parent = widget.master
        while parent:
            px, py = parent.winfo_rootx(), parent.winfo_rooty()
            assert px <= x < right <= px + parent.winfo_width(), str(widget)
            assert py <= y < bottom <= py + parent.winfo_height(), str(widget)
            parent = parent.master

    def save_dialog():
        button("Save draft").invoke()

    def tick():
        nonlocal stage
        try:
            if time.monotonic() > deadline:
                raise TimeoutError("Task GUI probe timed out")
            if stage == 0:
                entry = next(w for w in widgets(root) if isinstance(w, tk.Text) and w.cget("state") == "normal")
                entry.insert("1.0", "task: Prepare a weekly checklist")
                root.after(250, save_dialog)
                button("Send").invoke()
            elif stage == 1:
                assert store.list()[0]["state"] == "draft"
                root.geometry("850x580")
            elif stage == 2:
                mapped(button("Approve"))
                assert (root.winfo_width(), root.winfo_height()) == (850, 580)
                button("Approve").invoke()
            elif stage == 3:
                if store.list()[0]["state"] != "ready":
                    root.after(150, tick)
                    return
                root.geometry("560x350")
            elif stage == 4:
                assert (root.winfo_width(), root.winfo_height()) == (560, 350)
                mapped(button("Toggle step"))
                listing = next(w for w in widgets(root) if isinstance(w, tk.Listbox))
                listing.selection_set(0)
                button("Toggle step").invoke()
                import json
                assert json.loads(store.list()[0]["steps"])[0]["done"]
                button("Pause").invoke()
                assert store.list()[0]["state"] == "paused"
                button("Resume").invoke()
                assert store.list()[0]["state"] == "ready"
                root.tk.call(root.protocol("WM_DELETE_WINDOW"))
                return
            stage += 1
            root.after(250, tick)
        except Exception as error:
            errors.append(repr(error))
            root.tk.call(root.protocol("WM_DELETE_WINDOW"))

    root.after(500, tick)


tk.Tk.__init__ = initialize
sys.argv = ["anakin", "--data-dir", str(directory), "gui"]
with patch("anakin.tasks_ui.messagebox.askyesno", return_value=True):
    runpy.run_module("anakin", run_name="__main__")
if errors:
    raise RuntimeError(errors[0])
