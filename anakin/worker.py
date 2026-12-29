"""Independent local worker. Each step commits before the next begins."""
import os
import subprocess
import sys
import time


def launch(directory, task_id=None, sample_id=None):
    options = {"stdin": subprocess.DEVNULL, "stdout": subprocess.DEVNULL,
               "stderr": subprocess.DEVNULL, "close_fds": True}
    if os.name == "nt":
        options["creationflags"] = subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP
    else:
        options["start_new_session"] = True
    command = [sys.executable, "-m", "anakin", "--data-dir", str(directory), "worker"]
    if sample_id:
        command.extend(["--sample", sample_id])
    if task_id:
        command.extend(["--task", task_id])
    return subprocess.Popen(command, **options)


def run(journal, timeout=60, task_id=None, sample_id=None):
    from anakin.user_tasks import UserTasks
    tasks = UserTasks(journal)
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        progressed = tasks.run_one(task_id) if task_id else journal.step(sample_id)
        if not progressed:
            return
        time.sleep(0.35)
