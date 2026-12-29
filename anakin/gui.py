"""Small local task interface. The worker owns execution independently."""
import tkinter as tk
from tkinter import ttk, messagebox

from anakin.worker import launch


def open_app(journal, directory):
    root = tk.Tk()
    root.title("ANAKIN")
    root.geometry("850x580")
    root.minsize(560, 350)
    style = ttk.Style(root)
    style.theme_use("clam")
    style.configure("TFrame", background="#17202e")
    style.configure("TLabel", background="#17202e", foreground="#e6edf5")
    style.configure("Title.TLabel", font=("Segoe UI", 22, "bold"))
    root.configure(background="#17202e")
    from anakin.chat_ui import chat_panel
    tabs = ttk.Notebook(root)
    tabs.pack(fill="both", expand=True, padx=12, pady=12)
    def create_task(objective, kind="plan"):
        tabs.select(task_container)
        task_tabs.select(user_panel.frame)
        return user_panel.new(objective, kind=kind, suggest=(kind == "plan"))

    chat, close_chat, add_draft, clear_action = chat_panel(tabs, journal, create_task)
    tabs.add(chat, text="Chat")
    from anakin.voice_ui import voice_panel
    def review_in_chat(text):
        tabs.select(chat)
        add_draft(text)
    voice, close_voice, deactivate_voice = voice_panel(tabs, journal, review_in_chat)
    tabs.add(voice, text="Voice")
    def on_tab_change(event=None):
        if tabs.select() != str(chat):
            clear_action()
        if tabs.select() != str(voice):
            deactivate_voice()
    def on_unmap(event):
        if event.widget is root:
            deactivate_voice()
    tabs.bind("<<NotebookTabChanged>>", on_tab_change)
    root.bind("<Unmap>", on_unmap, add="+")
    def check_focus():
        if root.winfo_exists() and root.focus_displayof() is None:
            deactivate_voice()
    def on_focus_out(event):
        root.after(100, check_focus)
    root.bind("<FocusOut>", on_focus_out, add="+")
    from anakin.tasks_ui import TasksPanel
    task_container = ttk.Frame(tabs, padding=4)
    tabs.add(task_container, text="Tasks")
    task_tabs = ttk.Notebook(task_container)
    task_tabs.pack(fill="both", expand=True)
    user_panel = TasksPanel(task_tabs, journal, directory)
    task_tabs.add(user_panel.frame, text="Your tasks")
    frame = ttk.Frame(task_tabs, padding=20)
    task_tabs.add(frame, text="Sample")
    from anakin.readiness_ui import readiness_panel
    readiness, close_readiness = readiness_panel(tabs, journal)
    tabs.add(readiness, text="Readiness")
    def close_app():
        close_readiness()
        close_voice()
        close_chat()
        root.destroy()
    root.protocol("WM_DELETE_WINDOW", close_app)
    ttk.Label(frame, text="ANAKIN", style="Title.TLabel").pack(anchor="w")
    ttk.Label(frame, text="Local task journal").pack(anchor="w", pady=(0, 14))
    table = ttk.Treeview(frame, columns=("state", "progress"), show="tree headings", selectmode="browse")
    table.heading("#0", text="Task")
    table.heading("state", text="State")
    table.heading("progress", text="Checkpoint")
    table.pack(fill="both", expand=True)
    detail = ttk.Label(frame, text="Select a task to view its result.", wraplength=680)
    detail.pack(anchor="w", pady=10)
    buttons = ttk.Frame(frame)
    buttons.pack(fill="x")

    def submit():
        if messagebox.askyesno("Authorize sample", "Run the fixed sample report using built-in numbers?"):
            task_id = journal.submit(authorized=True)
            launch(directory, sample_id=task_id)
            refresh()

    def act(action):
        selected = table.selection()
        if not selected:
            return
        try:
            journal.transition(selected[0], action)
            if action == "resume":
                launch(directory, sample_id=selected[0])
            refresh()
        except ValueError as error:
            messagebox.showerror("Task", str(error))

    def show_detail(event=None):
        selected = table.selection()
        if selected:
            task = journal.get(selected[0])
            detail.configure(text=task["result"] or task["error"] or task["state"])

    def refresh():
        tasks = journal.list()
        present = set(table.get_children())
        for task in tasks:
            task_id = task["id"]
            values = (task["state"], str(task["checkpoint"]) + "/6")
            if task_id in present:
                table.item(task_id, values=values)
                present.remove(task_id)
            else:
                table.insert("", "end", iid=task_id, text="Sample report " + task_id[:8], values=values)
        for task_id in present:
            table.delete(task_id)
        show_detail()

    def poll():
        refresh()
        root.after(700, poll)

    ttk.Button(buttons, text="Run sample", command=submit).pack(side="left", padx=(0, 8))
    for action in ("pause", "resume", "cancel"):
        ttk.Button(buttons, text=action.title(), command=lambda action=action: act(action)).pack(side="left", padx=4)
    table.bind("<<TreeviewSelect>>", show_detail)
    poll()
    root.mainloop()
