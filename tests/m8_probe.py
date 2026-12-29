"""Mapped isolated GUI workflow with a deterministic local-model fixture."""
import json
import runpy
import sys
import traceback
import tkinter as tk
from pathlib import Path
from tkinter import ttk
from unittest.mock import patch

from anakin.journal import Journal
from anakin.user_tasks import UserTasks

data, folder = map(Path, sys.argv[1:3])
store = UserTasks(Journal(data))
errors, previews = [], []
original = tk.Tk.__init__


def stream(self, messages, **options):
    if '"summary"' in messages[0]["content"]:
        files = json.loads(messages[-1]["content"])["files"]
        yield json.dumps({"summary": "A greeting is documented.",
                          "steps": [{"text": "Review greeting", "file": next(iter(files)),
                                     "start": 1, "end": 1}]})
    else:
        yield json.dumps({"steps": ["Collect notes", "Review notes"]})


def initialize(root, *args, **kwargs):
    original(root, *args, **kwargs)
    def walk(widget):
        for child in widget.winfo_children():
            yield child
            yield from walk(child)
    def button(text):
        return next(w for w in walk(root) if isinstance(w, ttk.Button) and w.cget("text") == text)
    def mapped(widget):
        root.update_idletasks()
        assert widget.winfo_ismapped(), str(widget)
        x, y = widget.winfo_rootx(), widget.winfo_rooty()
        r, b = x + widget.winfo_width(), y + widget.winfo_height()
        parent = widget.master
        while parent:
            px, py = parent.winfo_rootx(), parent.winfo_rooty()
            assert px <= x < r <= px + parent.winfo_width(), str(widget)
            assert py <= y < b <= py + parent.winfo_height(), str(widget)
            parent = parent.master
    def save_plan():
        try:
            button("Save draft").invoke()
        except Exception as error:
            errors.append(traceback.format_exc())
            root.destroy()
    def save_research():
        try:
            entries = [w for w in walk(root) if w.winfo_class() == "TEntry"]
            entries[-1].delete(0, "end")
            entries[-1].insert(0, str(folder))
            button("Save draft").invoke()
        except Exception as error:
            errors.append(traceback.format_exc())
            root.destroy()
    def exercise():
        try:
            root.geometry("560x350")
            root.update()
            send = button("Send")
            mapped(send)
            entry = next(w for w in send.master.master.winfo_children()
                         if isinstance(w, tk.Text) and w.cget("state") == "normal")
            mapped(entry)
            entry.insert("1.0", "Could you make a plan to review the release?")
            root.after(800, save_plan)
            send.invoke()
            assert store.list()[0]["state"] == "draft"
            assert json.loads(store.list()[0]["steps"])[0]["text"] == "Collect notes"
            button("Approve").invoke()
            assert store.list()[0]["state"] == "ready"
            mapped(button("Approve"))
            root.geometry("850x580")
            root.update()
            mapped(button("Toggle step"))
            tabs = next(w for w in walk(root) if isinstance(w, ttk.Notebook))
            tabs.select(0)
            root.update_idletasks()
            entry.delete("1.0", "end")
            entry.insert("1.0", "Please review my workspace")
            root.after(400, save_research)
            send.invoke()
            assert store.list()[0]["kind"] == "research"
            assert store.list()[0]["state"] == "draft"
            button("Approve").invoke()
            task = store.list()[0]
            assert task["state"] == "ready", task
            assert json.loads(task["result"])["sources"][0]["file"] == "readme.md"
            assert previews and str(folder) in previews[-1]
            root.tk.call(root.protocol("WM_DELETE_WINDOW"))
        except Exception as error:
            errors.append(traceback.format_exc())
            root.destroy()
    root.after(600, exercise)
    root.after(20000, lambda: (errors.append("GUI probe timeout"), root.destroy()))


def launch_fixture(directory, task_id=None, **kwargs):
    UserTasks(Journal(directory)).run_one(task_id)


def confirm(title, message, **kwargs):
    previews.append(message)
    return True


tk.Tk.__init__ = initialize
sys.argv = ["anakin", "--data-dir", str(data), "gui"]
with patch("anakin.chat.Ollama.stream", stream), \
     patch("anakin.chat.Ollama.available", return_value=True), \
     patch("anakin.tasks_ui.launch", launch_fixture), \
     patch("anakin.tasks_ui.messagebox.askyesno", confirm):
    runpy.run_module("anakin", run_name="__main__")
if errors:
    raise RuntimeError(errors)
print("Mapped plan and research approval at 560x350 and 850x580")
