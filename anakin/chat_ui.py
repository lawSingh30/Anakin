"""Local chat panel with incremental rendering and keyboard controls."""
import queue
import threading
import time
import tkinter as tk
from tkinter import ttk

from anakin.actions import ActionSession, APPS, parse_action
from anakin.chat import Conversations, MAX_INPUT, MAX_OUTPUT, MODEL, Ollama, TIMEOUT
from anakin.models import ModelSettings, model_health
from anakin.user_tasks import chat_task, chat_research


def chat_panel(parent, journal, create_task=None):
    actions = ActionSession(journal)
    settings = ModelSettings(journal)
    store = Conversations(journal)
    store.mark_interrupted()

    frame = ttk.Frame(parent, padding=16)
    ttk.Label(frame, text="Local chat", style="Title.TLabel").pack(anchor="w")
    model_bar = ttk.Frame(frame)
    model_bar.pack(fill="x", pady=(0, 6))
    ttk.Label(model_bar, text="Model").pack(side="left", padx=(0, 6))
    model_var = tk.StringVar(value=settings.selected())
    model_box = ttk.Combobox(model_bar, textvariable=model_var, state="readonly", width=19)
    model_box.pack(side="left")
    refresh_models = ttk.Button(model_bar, text="Refresh", width=8)
    refresh_models.pack(side="left", padx=4)
    available_models = []
    visible_limit = 100
    history = ttk.Frame(frame)
    transcript = tk.Text(history, height=1, wrap="word", state="disabled", background="#202c3c",
                         foreground="#e6edf5", relief="flat", padx=14, pady=12,
                         font=("Segoe UI", 11), takefocus=True)
    scrollbar = ttk.Scrollbar(history, orient="vertical", command=transcript.yview)
    transcript.configure(yscrollcommand=scrollbar.set)
    scrollbar.pack(side="right", fill="y")
    transcript.pack(side="left", fill="both", expand=True)
    transcript.tag_configure("user", foreground="#8ac9ff", font=("Segoe UI", 11, "bold"))
    transcript.tag_configure("assistant", foreground="#9fe2c5", font=("Segoe UI", 11, "bold"))
    transcript.tag_configure("body", spacing3=8)
    older = ttk.Button(frame, text="Load earlier messages", command=lambda: load_older())
    entry = tk.Text(frame, height=3, wrap="word", background="#202c3c", foreground="#e6edf5",
                    insertbackground="#e6edf5", relief="flat", padx=10, pady=8, font=("Segoe UI", 11))
    controls = ttk.Frame(frame)
    status = ttk.Label(controls, text="Checking local Ollama…", width=18, wraplength=140)
    status.pack(side="left", fill="x", expand=True)
    stop_button = ttk.Button(controls, text="Stop", state="disabled")
    stop_button.pack(side="right", padx=(8, 0))
    send_button = ttk.Button(controls, text="Send")
    send_button.pack(side="right")
    hint = ttk.Label(frame, text="Ctrl+Enter sends · Enter adds a line · Esc stops")
    # Reserve the bottom controls before giving the transcript remaining space.
    hint.pack(side="bottom", anchor="w", pady=(4, 0))
    controls.pack(side="bottom", fill="x")
    entry.pack(side="bottom", fill="x", pady=(6, 4))
    older.pack(side="bottom", anchor="w", pady=(4, 0))
    history.pack(side="top", fill="both", expand=True)
    preview_bar = ttk.Frame(frame)
    preview_label = ttk.Label(preview_bar, wraplength=210)
    preview_label.pack(side="left", fill="x", expand=True)
    approve_button = ttk.Button(preview_bar, text="Approve once")
    approve_button.pack(side="left", padx=4)
    deny_button = ttk.Button(preview_bar, text="Cancel action")
    deny_button.pack(side="left")
    history_button = ttk.Button(controls, text="Action history")
    history_button.pack(side="right", padx=8)
    events = queue.Queue()
    active = None
    closed = False

    def render():
        position = transcript.yview()
        follow = position[1] >= 0.98
        transcript.configure(state="normal")
        transcript.delete("1.0", "end")
        messages = store.recent(visible_limit)
        for message in messages:
            label = "You" if message["role"] == "user" else "ANAKIN"
            suffix = "" if message["status"] in ("complete", "streaming") else " · " + message["status"]
            transcript.insert("end", label + suffix + "\n", message["role"])
            transcript.insert("end", message["content"], "body")
            if message["status"] != "streaming":
                transcript.insert("end", "\n\n")
        transcript.configure(state="disabled")
        older.configure(state="normal" if len(messages) == visible_limit else "disabled")
        if follow:
            transcript.see("end")
        else:
            transcript.yview_moveto(position[0])

    def load_older():
        nonlocal visible_limit
        visible_limit += 100
        render()
        transcript.yview_moveto(0)

    def append_text(text):
        follow = transcript.yview()[1] >= 0.98
        transcript.configure(state="normal")
        transcript.insert("end", text, "body")
        transcript.configure(state="disabled")
        if follow:
            transcript.see("end")

    def finish(state, detail):
        nonlocal active
        if active is None:
            return
        store.update(active["id"], active["text"], state)
        active = None
        send_button.configure(state="normal")
        model_box.configure(state="readonly")
        stop_button.configure(state="disabled")
        status.configure(text=detail)
        render()

    def cancel(event=None):
        if active:
            active["provider"].cancel()
            finish("cancelled", "Stopped")
        return "break"

    def clear_preview(reason="cancelled"):
        if actions.preview:
            actions.clear(reason)
        preview_bar.pack_forget()

    def show_preview(preview):
        description = "Open " + APPS[preview.app][0] + " without a file"
        preview_label.configure(text=description + " · expires in 30 seconds")
        preview_bar.pack(side="bottom", fill="x", pady=4, before=entry)
        status.configure(text="Review the action before approving")

    def approve(preview_id):
        if not actions.preview or actions.preview.id != preview_id:
            return
        source = entry.get("1.0", "end").strip()
        success = actions.approve(preview_id, source)
        preview_bar.pack_forget()
        if success:
            entry.delete("1.0", "end")
            status.configure(text="Application launch requested")
        else:
            status.configure(text="Action expired, changed or failed · see Action history")

    def deny():
        clear_preview("denied")
        status.configure(text="Action cancelled")

    def edited(event=None):
        if entry.edit_modified():
            entry.edit_modified(False)
            if actions.preview:
                clear_preview()
                status.configure(text="Action cleared after edit")

    def action_history():
        window = tk.Toplevel(frame)
        window.title("Action history")
        view = tk.Text(window, width=58, height=16, state="normal")
        view.pack(fill="both", expand=True)
        for event in actions.history():
            view.insert("end", f'{event["timestamp"]}  {APPS[event["action"]][0]}  {event["status"]}\n')
        view.configure(state="disabled")

    def send(event=None):
        nonlocal active
        text = entry.get("1.0", "end").strip()
        if active or not text:
            return "break"
        if actions.preview:
            status.configure(text="Approve or cancel the displayed action")
            return "break"
        research_objective = chat_research(text)
        objective = chat_task(text)
        if research_objective is not None and create_task:
            if create_task(research_objective, "research"):
                entry.delete("1.0", "end")
                status.configure(text="Research draft saved for review")
            return "break"
        if objective is not None and create_task:
            if create_task(objective):
                entry.delete("1.0", "end")
                status.configure(text="Task draft saved for review")
            return "break"
        if parse_action(text):
            entry.edit_modified(False)
            preview = actions.request(text)
            approve_button.configure(command=lambda ticket=preview.id: approve(ticket))
            show_preview(preview)
            return "break"
        if len(text) > MAX_INPUT:
            status.configure(text="Message exceeds 4,000 characters")
            return "break"
        context = store.context() + [{"role": "user", "content": text}]
        message_id = store.start(text)
        provider = Ollama(settings.selected())
        active = {"id": message_id, "provider": provider, "text": "", "start": time.monotonic(),
                  "saved": time.monotonic(), "received": False}
        entry.delete("1.0", "end")
        send_button.configure(state="disabled")
        model_box.configure(state="disabled")
        stop_button.configure(state="normal")
        status.configure(text="Waiting for first text…")
        transcript.see("end")
        render()

        def generate():
            try:
                for chunk in provider.stream(context):
                    if provider.cancelled.is_set():
                        return
                    events.put((message_id, "chunk", chunk))
                events.put((message_id, "done", ""))
            except Exception as error:
                events.put((message_id, "error", str(error)))

        threading.Thread(target=generate, daemon=True).start()
        return "break"

    def poll():
        if closed:
            return
        if actions.expire():
            preview_bar.pack_forget()
            status.configure(text="Action expired")
        delta = ""
        while True:
            try:
                message_id, kind, value = events.get_nowait()
            except queue.Empty:
                break
            if message_id == 0:
                if kind == "models":
                    available_models[:] = value["models"]
                    model_box.configure(values=value["models"])
                    refresh_models.configure(state="normal")
                    if active is None:
                        if value["state"] in ("offline", "error"):
                            label = value["detail"]
                        elif settings.selected() in value["models"]:
                            label = "Local model ready"
                        else:
                            label = "Selected model unavailable. Choose an installed model."
                        status.configure(text=label)
                continue
            if not active or active["id"] != message_id:
                continue
            if kind == "chunk":
                remaining = MAX_OUTPUT - len(active["text"])
                part = value[:remaining]
                active["text"] += part
                delta += part
                if not active["received"]:
                    active["first"] = time.monotonic() - active["start"]
                active["received"] = True
                if len(value) > remaining:
                    active["provider"].cancel()
                    finish("interrupted", "Output limit reached")
                    delta = ""
            elif kind == "done":
                elapsed = time.monotonic() - active["start"]
                first = active.get("first", elapsed)
                finish("complete", f"First {first:.1f}s · turn {elapsed:.1f}s")
                delta = ""
            else:
                finish("interrupted", "Local model unavailable or failed: " + value[:90])
                delta = ""
        if active:
            elapsed = time.monotonic() - active["start"]
            if elapsed > TIMEOUT:
                active["provider"].cancel()
                finish("interrupted", "Local chat timed out")
            else:
                if delta:
                    append_text(delta)
                label = "Streaming" if active["received"] else "Waiting for first text · model may be loading"
                status.configure(text=f"{label} · {elapsed:.0f}s")
                if delta and time.monotonic() - active["saved"] >= 0.5:
                    store.update(active["id"], active["text"], "streaming")
                    active["saved"] = time.monotonic()
        frame.after(75, poll)

    def close():
        nonlocal closed
        closed = True
        clear_preview()
        if active:
            active["provider"].cancel()
            finish("interrupted", "Closed")

    def move_focus(event):
        event.widget.tk_focusNext().focus_set()
        return "break"

    def previous_focus(event):
        event.widget.tk_focusPrev().focus_set()
        return "break"

    deny_button.configure(command=deny)
    history_button.configure(command=action_history)
    entry.bind("<<Modified>>", edited)
    entry.edit_modified(False)
    send_button.configure(command=send)
    stop_button.configure(command=cancel)
    entry.bind("<Control-Return>", send)
    entry.bind("<Escape>", cancel)
    entry.bind("<Tab>", move_focus)
    entry.bind("<Shift-Tab>", previous_focus)
    entry.bind("<ISO_Left_Tab>", previous_focus)
    frame.winfo_toplevel().bind("<Escape>", cancel, add="+")
    entry.focus_set()

    def select_model(event=None):
        if not active and model_var.get() in available_models:
            clear_preview()
            settings.select(model_var.get(), available_models)
            status.configure(text="Local model selected")

    def probe():
        refresh_models.configure(state="disabled")
        threading.Thread(target=lambda: events.put((0, "models", model_health())), daemon=True).start()

    model_box.bind("<<ComboboxSelected>>", select_model)
    refresh_models.configure(command=probe)
    probe()
    render()
    poll()
    def add_draft(text):
        clear_preview()
        existing = entry.get("1.0", "end").strip()
        draft = existing + "\n" + text if existing else text
        entry.delete("1.0", "end")
        entry.insert("1.0", draft)
        entry.focus_set()

    return frame, close, add_draft, clear_preview
