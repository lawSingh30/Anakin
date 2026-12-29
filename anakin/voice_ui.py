"""Explicit local speech controls. Recognized text stays in review until copied."""
import queue
import threading
import tkinter as tk
from tkinter import ttk

from anakin.chat import Conversations, MAX_INPUT
from anakin.speech import SpeechJob


def voice_panel(parent, journal, add_draft):
    store = Conversations(journal)
    frame = ttk.Frame(parent, padding=20)
    ttk.Label(frame, text="Local voice", style="Title.TLabel").pack(anchor="w")
    ttk.Label(frame, text="Record one short utterance, review it, then add it to Chat.").pack(anchor="w", pady=(4, 12))
    status = ttk.Label(frame, text="Checking Windows speech…", wraplength=680)
    status.pack(anchor="w", pady=(0, 10))
    controls = ttk.Frame(frame)
    controls.pack(fill="x")
    record = ttk.Button(controls, text="Record up to 8s", state="disabled")
    record.pack(side="left", padx=(0, 8))
    speak = ttk.Button(controls, text="Read last reply", state="disabled")
    speak.pack(side="left", padx=(0, 8))
    stop = ttk.Button(controls, text="Stop", state="disabled")
    stop.pack(side="left")
    check = ttk.Button(frame, text="Check speech engines (no audio)")
    check.pack(anchor="w", pady=6)
    ttk.Label(frame, text="Transcript review").pack(anchor="w", pady=(16, 4))
    review = tk.Text(frame, height=5, wrap="word", background="#202c3c", foreground="#e6edf5",
                     insertbackground="#e6edf5", font=("Segoe UI", 11))
    review.pack(fill="both", expand=True)
    copy = ttk.Button(frame, text="Add to chat draft", state="disabled")
    copy.pack(anchor="w", pady=8)
    events = queue.Queue()
    current = None
    closed = False
    recognizers = []
    voices = []

    def update_controls():
        record.configure(state="normal" if recognizers and current is None else "disabled")
        speak.configure(state="normal" if voices and current is None else "disabled")
        stop.configure(state="normal" if current else "disabled")
        copy.configure(state="normal" if current is None else "disabled")

    def start(operation, **arguments):
        nonlocal current
        if current:
            return
        try:
            job = SpeechJob(operation, **arguments)
        except ValueError as error:
            status.configure(text=str(error))
            return
        current = job
        update_controls()
        status.configure(text={"audit": "Checking Windows speech…",
                               "listen": "Microphone active · up to 8 seconds · Stop discards",
                               "speak": "Speaking locally · Stop ends playback"}[operation])

        def run():
            try:
                events.put((job, job.run(), None))
            except Exception as error:
                events.put((job, None, str(error)))

        threading.Thread(target=run, daemon=True).start()

    def halt(event=None):
        nonlocal current
        if current:
            current.cancel()
            current = None
            status.configure(text="Stopped · no recording retained")
            update_controls()
        return "break"

    def listen():
        if recognizers:
            start("listen", recognizer=recognizers[0])

    def read_reply():
        for message in reversed(store.recent()):
            if message["role"] == "assistant" and message["status"] == "complete" and message["content"].strip():
                start("speak", text=message["content"][:4000])
                return
        status.configure(text="No completed chat reply to read")

    def add():
        text = review.get("1.0", "end").strip()
        if not text or len(text) > MAX_INPUT:
            status.configure(text="Enter a transcript of up to 4,000 characters")
            return
        add_draft(text)
        review.delete("1.0", "end")
        status.configure(text="Added to chat draft for review")

    def poll():
        nonlocal current, recognizers, voices
        if closed:
            return
        while True:
            try:
                job, result, error = events.get_nowait()
            except queue.Empty:
                break
            if job is not current:
                continue
            current = None
            if error:
                status.configure(text="Windows speech unavailable: " + error)
            elif job.operation == "audit":
                recognizers = result.get("recognizers", []) if result.get("input_devices", 0) else []
                voices = result.get("voices", [])
                status.configure(text=("Local speech ready · microphone access checked when recording"
                                       if recognizers and voices else
                                       "Speech engine, voice or input device unavailable · check Windows sound settings"))
            elif job.operation == "listen":
                review.delete("1.0", "end")
                review.insert("1.0", result["text"])
                status.configure(text="Review and edit the transcript before adding it to Chat")
            else:
                status.configure(text="Playback finished")
            update_controls()
        frame.after(100, poll)

    def deactivate():
        if current and current.operation == "listen":
            halt()

    def close():
        nonlocal closed
        closed = True
        halt()

    check.configure(command=lambda: start("audit") if current is None else None)
    record.configure(command=listen)
    speak.configure(command=read_reply)
    stop.configure(command=halt)
    copy.configure(command=add)
    frame.bind("<Escape>", halt)
    review.bind("<Escape>", halt)
    start("audit")
    poll()
    return frame, close, deactivate
