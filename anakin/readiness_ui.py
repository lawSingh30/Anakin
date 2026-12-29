"""Local readiness and manual verification guidance."""
import queue
import threading
from tkinter import ttk

from anakin.readiness import inspect
from anakin.models import ModelSettings
from anakin.speech import SpeechJob


def readiness_panel(parent, journal):
    settings = ModelSettings(journal)
    frame = ttk.Frame(parent, padding=20)
    ttk.Label(frame, text="Readiness", style="Title.TLabel").pack(anchor="w")
    ttk.Label(frame, text="Local checks run without recording, playback or application launches.",
              wraplength=700).pack(anchor="w", pady=(4, 14))
    labels = {}
    for name in ("Chat", "Voice", "Actions"):
        label = ttk.Label(frame, text=name + " · checking…", wraplength=700)
        label.pack(anchor="w", pady=6)
        labels[name] = label
    refresh = ttk.Button(frame, text="Refresh checks")
    refresh.pack(anchor="w", pady=12)
    ttk.Label(frame, text="Manual release checklist", style="Title.TLabel").pack(anchor="w", pady=(12, 4))
    ttk.Label(frame, text="1. Send a local chat and stop a response.\n"
              "2. In Voice, explicitly record a short phrase, edit it and add it to Chat.\n"
              "3. Choose Read last reply and verify sound, then test Stop.\n"
              "4. Review and approve a Windows action only when ready.\n"
              "5. Run the sample task, close ANAKIN and reopen to inspect its result.",
              wraplength=700, justify="left").pack(anchor="w")
    events = queue.Queue()
    busy = False
    closed = False
    job = None

    def check():
        nonlocal busy, job
        if busy:
            return
        busy = True
        job = SpeechJob("audit")
        model = settings.selected()
        refresh.configure(state="disabled")
        for name, label in labels.items():
            label.configure(text=name + " · checking…")

        def run():
            events.put(inspect(job, model))

        threading.Thread(target=run, daemon=True).start()

    def poll():
        nonlocal busy
        if closed:
            return
        try:
            result = events.get_nowait()
        except queue.Empty:
            pass
        else:
            for name, label in labels.items():
                label.configure(text=name + " · " + result.get(name, "Check failed"))
            busy = False
            refresh.configure(state="normal")
        frame.after(150, poll)

    def close():
        nonlocal closed
        closed = True
        if job:
            job.cancel()

    refresh.configure(command=check)
    check()
    poll()
    return frame, close
