"""Task creation, review and progress controls."""
import json
import queue
import threading
import tkinter as tk
from tkinter import filedialog, messagebox, ttk

from anakin.user_tasks import UserTasks, plan_steps
from anakin.worker import launch


class TasksPanel:
    def __init__(self, parent, journal, directory):
        self.store = UserTasks(journal)
        self.directory = directory
        self.frame = ttk.Frame(parent, padding=10)
        self.frame.columnconfigure(0, weight=1)
        self.frame.rowconfigure(1, weight=1)
        self.frame.rowconfigure(2, weight=2)
        self.table = ttk.Treeview(self.frame, columns=("state",), show="tree headings",
                                  selectmode="browse", height=2)
        self.table.heading("#0", text="Task")
        self.table.heading("state", text="Status")
        self.table.column("state", width=85, stretch=False)
        self.table.grid(row=1, column=0, sticky="nsew", pady=4)
        ttk.Label(self.frame, text="Your tasks · select a task to review its scope").grid(row=0, sticky="w")
        self.detail = tk.Text(self.frame, height=2, wrap="word", state="disabled")
        self.detail.grid(row=2, column=0, sticky="nsew", pady=4)
        self.steps = tk.Listbox(self.frame, height=2, exportselection=False)
        self.steps.grid(row=3, column=0, sticky="ew")
        buttons = ttk.Frame(self.frame)
        buttons.grid(row=4, column=0, sticky="ew", pady=4)
        for index, (label, command) in enumerate([
            ("New", self.new), ("Edit", self.edit), ("Approve", lambda: self.act("approve")),
            ("Pause", lambda: self.act("pause")), ("Resume", lambda: self.act("resume")),
            ("Cancel", lambda: self.act("cancel")), ("Toggle step", self.mark),
        ]):
            ttk.Button(buttons, text=label, command=command, width=9).grid(
                row=index // 4, column=index % 4, padx=2, pady=2, sticky="ew")
        self.table.bind("<<TreeviewSelect>>", lambda event: self.show())
        self.last = None
        self.refresh()
        self.frame.after(700, self.poll)

    def selected(self):
        selection = self.table.selection()
        return self.store.get(selection[0]) if selection else None

    def refresh(self, select=None):
        tasks = self.store.list()
        signature = [(task["id"], task["revision"]) for task in tasks]
        if signature == self.last and select is None:
            return
        self.last = signature
        existing = set(self.table.get_children())
        for task in tasks:
            key = task["id"]
            values = (task["state"],)
            if key in existing:
                self.table.item(key, text=task["name"], values=values)
                existing.remove(key)
            else:
                self.table.insert("", "end", iid=key, text=task["name"], values=values)
        for key in existing:
            self.table.delete(key)
        if select and self.table.exists(select):
            self.table.selection_set(select)
            self.table.see(select)
        self.show()

    def poll(self):
        self.refresh()
        self.frame.after(700, self.poll)

    def show(self):
        task = self.selected()
        self.detail.configure(state="normal")
        self.detail.delete("1.0", "end")
        self.steps.delete(0, "end")
        if task:
            lines = [task["name"] + " · " + task["state"], "Objective: " + task["objective"],
                     "Type: " + task["kind"], "Updated: " + task["updated"] + " UTC"]
            if task["folder"]:
                lines.append("Scope: " + task["folder"])
                if task["kind"] == "research":
                    lines.append("Text excerpts · up to 8 files / 12 KB · model: " + str(task["model"]))
                else:
                    lines.append("Metadata only · 500 files / 5 levels / 5 seconds")
            if task["result"]:
                result = json.loads(task["result"])
                if result.get("sources"):
                    lines.append("Proposed plan · " + str(result.get("files_inspected", 0)) + " files inspected")
                    lines.append(result.get("summary", ""))
                    for index, ref in enumerate(result["sources"], 1):
                        lines.append(f'{index}. {ref["file"]}:{ref["start"]}-{ref["end"]}')
                    if result.get("partial"):
                        lines.append("Scope limits applied; inspection was partial.")
                elif "files" in result:
                    lines.append(f'{result["count"]} files · types: {result["types"]}')
                    lines.append("Partial: " + str(result["partial"]))
                    lines.extend(result["files"])
                else:
                    lines.append(str(result.get("summary") or result.get("error") or ""))
            events = self.store.events(task["id"])
            if events:
                lines.append("Activity: " + " · ".join(e["state"] for e in reversed(events[-6:])))
            self.detail.insert("1.0", "\n".join(lines))
            for step in json.loads(task["steps"]):
                self.steps.insert("end", ("[x] " if step["done"] else "[ ] ") + step["text"])
        else:
            self.detail.insert("1.0", "Create a plan or a read-only folder inventory. Review drafts before approving.")
        self.detail.configure(state="disabled")

    def new(self, objective="", kind="plan", suggest=False):
        return self.editor(objective=objective, initial_kind=kind, suggest=suggest)

    def edit(self):
        task = self.selected()
        if task and task["state"] in ("draft", "paused", "ready", "failed"):
            self.editor(task=task)
        else:
            messagebox.showinfo("Edit task", "Select a draft or pause the task first.", parent=self.frame)

    def editor(self, task=None, objective="", initial_kind="plan", suggest=False):
        window = tk.Toplevel(self.frame)
        window.title("Edit task draft" if task else "New task draft")
        window.transient(self.frame.winfo_toplevel())
        window.columnconfigure(1, weight=1)
        name = tk.StringVar(value=task["name"] if task else objective[:60])
        kind = tk.StringVar(value=task["kind"] if task else initial_kind)
        folder = tk.StringVar(value=(task["folder"] or "") if task else "")
        for row, label in enumerate(("Name", "Type", "Objective", "Folder scope", "Plan steps")):
            ttk.Label(window, text=label).grid(row=row, column=0, sticky="nw", padx=8, pady=4)
        ttk.Entry(window, textvariable=name, width=36).grid(row=0, column=1, sticky="ew", padx=8)
        ttk.Combobox(window, textvariable=kind, values=("plan", "inventory", "research"), state="readonly").grid(
            row=1, column=1, sticky="ew", padx=8)
        objective_box = tk.Text(window, height=4, width=40, wrap="word")
        objective_box.grid(row=2, column=1, sticky="ew", padx=8)
        objective_box.insert("1.0", task["objective"] if task else objective)
        scope = ttk.Frame(window)
        scope.grid(row=3, column=1, sticky="ew", padx=8)
        ttk.Entry(scope, textvariable=folder, width=28).pack(side="left", fill="x", expand=True)

        def browse():
            chosen = filedialog.askdirectory(parent=window, mustexist=True)
            if chosen:
                folder.set(chosen)

        ttk.Button(scope, text="Browse", command=browse).pack(side="left")
        steps = tk.Text(window, height=4, width=40, wrap="word")
        steps.grid(row=4, column=1, sticky="ew", padx=8)
        if task:
            steps.insert("1.0", "\n".join(step["text"] for step in json.loads(task["steps"])))
        else:
            steps.insert("1.0", "\n".join(plan_steps(objective)) if objective else "")

        def generate():
            steps.delete("1.0", "end")
            steps.insert("1.0", "\n".join(plan_steps(objective_box.get("1.0", "end").strip())))

        tools = ttk.Frame(window)
        tools.grid(row=5, column=1, sticky="ew", padx=8)
        ttk.Button(tools, text="Basic steps", command=generate).pack(side="left")
        local = ttk.Button(tools, text="Local model draft")
        local.pack(side="left", padx=4)
        status = ttk.Label(window, text="Review before saving. Research reads only after approval.", wraplength=390)
        status.grid(row=7, column=1, sticky="w", padx=8, pady=4)
        results = queue.Queue()
        active_provider = [None]
        timer = [None]
        def local_suggestion():
            if active_provider[0] is not None:
                return
            objective_text = objective_box.get("1.0", "end").strip()
            if not objective_text or len(objective_text) > 4000 or kind.get() != "plan":
                status.configure(text="Enter a plan objective first.")
                return
            from anakin.chat import Ollama
            from anakin.models import ModelSettings
            from anakin.research import suggest_plan
            provider = Ollama(ModelSettings(self.store.journal).selected())
            active_provider[0] = provider
            original = steps.get("1.0", "end").strip()
            local.configure(state="disabled")
            status.configure(text="Drafting locally… Close the editor to stop.")
            def work():
                try:
                    results.put((suggest_plan(objective_text, provider), None))
                except Exception as error:
                    results.put((None, str(error)))
            def check():
                try:
                    value, error = results.get_nowait()
                except queue.Empty:
                    timer[0] = window.after(100, check)
                    return
                active_provider[0] = None
                local.configure(state="normal")
                if error:
                    status.configure(text="Local draft unavailable. Edit basic steps or retry.")
                elif (objective_text == objective_box.get("1.0", "end").strip()
                      and original == steps.get("1.0", "end").strip() and kind.get() == "plan"):
                    steps.delete("1.0", "end")
                    steps.insert("1.0", "\n".join(value))
                    status.configure(text="Local draft ready. Review and edit every step.")
                else:
                    status.configure(text="Draft discarded because the editor changed.")
            threading.Thread(target=work, daemon=True).start()
            timer[0] = window.after(100, check)
        def close_editor():
            if active_provider[0]:
                active_provider[0].cancel()
            if timer[0]:
                window.after_cancel(timer[0])
            window.destroy()
        window.protocol("WM_DELETE_WINDOW", close_editor)
        local.configure(command=local_suggestion)
        outcome = []

        def save():
            objective_text = objective_box.get("1.0", "end").strip()
            lines = [line.strip() for line in steps.get("1.0", "end").splitlines() if line.strip()]
            try:
                if kind.get() == "plan" and not lines:
                    lines = plan_steps(objective_text)
                key = self.store.save(name.get(), objective_text, kind.get(),
                                      folder.get() if kind.get() in ("inventory", "research") else None,
                                      lines if kind.get() == "plan" else [],
                                      task["id"] if task else None)
            except (ValueError, OSError) as error:
                messagebox.showerror("Task draft", str(error), parent=window)
                return
            outcome.append(key)
            close_editor()
            self.refresh(key)

        ttk.Button(window, text="Save draft", command=save).grid(row=6, column=1, sticky="e", padx=8, pady=8)
        window.grab_set()
        if suggest:
            timer[0] = window.after(100, local_suggestion)
        window.wait_window()
        return bool(outcome)

    def act(self, action):
        task = self.selected()
        if not task:
            return
        if action == "approve" or (action == "resume" and task["kind"] == "research" and not task["result"]):
            if task["kind"] == "research":
                scope = ("Read eligible UTF-8 source/text under " + task["folder"] +
                         "\nUp to 8 files, 8 KB each, 12 KB total, 3 levels. "
                         "Send excerpts and objective to local model " + str(task["model"]) +
                         ". Sensitive names and recognized secrets are excluded. "
                         "Review the resulting citations and plan. Approve once?")
            elif task["kind"] == "inventory":
                scope = ("Read filenames and extensions under " + task["folder"] +
                         " (500 files, 5 levels, 5 seconds).")
            else:
                scope = "Prepare the displayed checklist."
            if not messagebox.askyesno("Approve task once", scope, parent=self.frame):
                return
        if action == "cancel" and not messagebox.askyesno("Cancel task", "Cancel this task?", parent=self.frame):
            return
        try:
            state = self.store.transition(task["id"], action)
            if state == "queued":
                launch(self.directory, task["id"])
            self.refresh(task["id"])
        except (ValueError, OSError) as error:
            messagebox.showerror("Task", str(error), parent=self.frame)

    def mark(self):
        task = self.selected()
        selection = self.steps.curselection()
        if not task or not selection:
            return
        try:
            self.store.mark(task["id"], selection[0])
            self.refresh(task["id"])
        except ValueError as error:
            messagebox.showerror("Task", str(error), parent=self.frame)
