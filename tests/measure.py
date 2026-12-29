"""Opt-in local timing probe. Never unloads or pins a model."""
import argparse
import json
import subprocess
import sys
import tempfile
import time
import urllib.request

from anakin.chat import MODEL, Ollama

LAUNCH = """
import runpy, sys, time, tkinter as tk
original = tk.Tk.mainloop
def measured(self, *args, **kwargs):
    self.update_idletasks()
    print('INTERACTIVE', time.perf_counter(), flush=True)
    self.after(100, lambda: self.tk.call(self.protocol('WM_DELETE_WINDOW')))
    return original(self, *args, **kwargs)
tk.Tk.mainloop = measured
sys.argv = ['anakin', '--data-dir', sys.argv[1], 'gui']
runpy.run_module('anakin', run_name='__main__')
"""


def resident():
    with urllib.request.urlopen("http://127.0.0.1:11434/api/ps", timeout=4) as response:
        return any(item.get("name") == MODEL for item in json.load(response)["models"])


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--live", action="store_true", help="Explicitly run two local inference requests")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as directory:
        start = time.perf_counter()
        process = subprocess.run([sys.executable, "-c", LAUNCH, directory], capture_output=True,
                                 text=True, timeout=60, check=True)
        line = next(line for line in process.stdout.splitlines() if line.startswith("INTERACTIVE "))
        print(f"Launch to Tk mainloop: {(float(line.split()[1]) - start) * 1000:.0f} ms")
    if args.live:
        for attempt in range(2):
            loaded = resident()
            start = time.perf_counter()
            stream = Ollama().stream([{"role": "user", "content": "Say hello briefly."}])
            try:
                next(stream)
                print(f"First text token, {'resident' if loaded else 'nonresident'}: "
                      f"{(time.perf_counter() - start) * 1000:.0f} ms")
                for _ in stream:
                    pass
            finally:
                stream.close()


if __name__ == "__main__":
    main()
