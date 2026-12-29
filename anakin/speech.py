"""Fixed local Windows speech operations. Audio is never written by live capture."""
import ctypes
import json
import os
import subprocess
import threading
from pathlib import Path

SCRIPT = Path(__file__).with_name("speech.ps1")
OPERATIONS = {"audit", "listen", "speak", "fixture", "transcribe_fixture"}


class SpeechJob:
    def __init__(self, operation, **arguments):
        if operation not in OPERATIONS or os.name != "nt":
            raise ValueError("Windows speech operation unavailable")
        self.operation = operation
        self.arguments = arguments
        self.process = None
        self.cancelled = threading.Event()

    def cancel(self):
        self.cancelled.set()
        process = self.process
        if process and process.poll() is None:
            process.terminate()

    def run(self):
        if self.cancelled.is_set():
            raise RuntimeError("Speech stopped")
        flags = subprocess.CREATE_NO_WINDOW
        process = subprocess.Popen(
            ["powershell.exe", "-NoProfile", "-NonInteractive", "-File", str(SCRIPT)],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            creationflags=flags,
        )
        self.process = process
        if self.cancelled.is_set():
            process.terminate()
        request = json.dumps({"operation": self.operation, **self.arguments}).encode("utf-8") + b"\n"
        try:
            output, errors = process.communicate(request, timeout=15 if self.operation != "speak" else 120)
        except subprocess.TimeoutExpired:
            process.kill()
            process.communicate()
            raise RuntimeError("Local speech timed out") from None
        finally:
            self.process = None
        if self.cancelled.is_set():
            raise RuntimeError("Speech stopped")
        try:
            result = json.loads(output.decode("utf-8-sig"))
        except (UnicodeError, ValueError):
            raise RuntimeError("Windows speech failed to start") from None
        if process.returncode or "error" in result:
            raise RuntimeError(str(result.get("error", "Windows speech failed"))[:200])
        if self.operation == "audit":
            result["input_devices"] = ctypes.windll.winmm.waveInGetNumDevs()
        return result
