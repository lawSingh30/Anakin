"""One GUI per journal directory in the current Windows session."""
import ctypes
import hashlib
import os
from contextlib import contextmanager
from ctypes import wintypes


@contextmanager
def gui_instance(directory):
    if os.name != "nt":
        yield True
        return
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.CreateMutexW.argtypes = (wintypes.LPVOID, wintypes.BOOL, wintypes.LPCWSTR)
    kernel.CreateMutexW.restype = wintypes.HANDLE
    kernel.CloseHandle.argtypes = (wintypes.HANDLE,)
    identity = os.path.normcase(str(directory.resolve()))
    digest = hashlib.sha256(identity.encode("utf-8")).hexdigest()
    ctypes.set_last_error(0)
    handle = kernel.CreateMutexW(None, False, "Local\\ANAKIN-" + digest)
    error = ctypes.get_last_error()
    if not handle:
        raise ctypes.WinError(error)
    try:
        yield error != 183
    finally:
        kernel.CloseHandle(handle)
