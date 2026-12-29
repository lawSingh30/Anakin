"""Return a user-selected folder only. No workspace enumeration here."""
import sys
import tkinter as tk
from tkinter import filedialog

if __name__ == "__main__":
    root = tk.Tk()
    root.withdraw()
    root.attributes("-topmost", True)
    try:
        path = filedialog.askdirectory(parent=root, mustexist=True, title="Choose a local workspace")
        sys.stdout.buffer.write(path.encode("utf-8"))
    finally:
        root.destroy()
