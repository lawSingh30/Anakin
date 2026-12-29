"""Test-only voice UI probe. Never opens an audio device."""
import runpy
import sys
import threading
import time
import tkinter as tk
from tkinter import ttk
from unittest.mock import patch

directory = sys.argv[1]
calls = []
errors = []


class FixtureJob:
    def __init__(self, operation, **arguments):
        self.operation = operation
        self.stopped = threading.Event()

    def run(self):
        calls.append(self.operation)
        if self.operation == "audit":
            return {"voices": ["fixture"], "recognizers": ["fixture"], "input_devices": 1}
        if self.operation == "listen":
            if calls.count("listen") == 1:
                return {"text": "blue garden"}
            self.stopped.wait(5)
            raise RuntimeError("Stopped")
        raise AssertionError("Unexpected speech operation")

    def cancel(self):
        self.stopped.set()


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

    def tick():
        nonlocal stage
        try:
            if time.monotonic() > deadline:
                raise TimeoutError("Voice UI probe timed out")
            if stage == 0 and button("Record up to 8s").instate(["!disabled"]):
                assert calls == ["audit"], calls
                button("Record up to 8s").invoke()
                stage = 1
            elif stage == 1:
                review = next((widget for widget in widgets(root)
                               if isinstance(widget, tk.Text) and widget.get("1.0", "end").strip() == "blue garden"), None)
                if review is None:
                    root.after(100, tick)
                    return
                review.delete("1.0", "end")
                review.insert("1.0", "edited blue garden")
                button("Add to chat draft").invoke()
                draft = next(widget for widget in widgets(root)
                             if isinstance(widget, tk.Text) and widget.get("1.0", "end").strip() == "edited blue garden")
                assert draft is not None
                record = button("Record up to 8s")
                record.master.master.master.select(record.master.master)
                record.invoke()
                stage = 2
            elif stage == 2 and calls.count("listen") == 2:
                record = button("Record up to 8s")
                stop = next(widget for widget in record.master.winfo_children()
                            if isinstance(widget, ttk.Button) and widget.cget("text") == "Stop")
                stop.invoke()
                assert record.instate(["!disabled"])
                root.tk.call(root.protocol("WM_DELETE_WINDOW"))
                return
            root.after(100, tick)
        except Exception as error:
            errors.append(repr(error))
            root.destroy()

    root.after(300, tick)


tk.Tk.__init__ = initialize
sys.argv = ["anakin", "--data-dir", directory, "gui"]
with patch("anakin.voice_ui.SpeechJob", FixtureJob):
    runpy.run_module("anakin", run_name="__main__")
if errors:
    raise RuntimeError(errors[0])
