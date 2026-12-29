"""Bounded metadata-only inventory of an explicitly selected local folder."""
import ctypes
import os
import stat
import time
from contextlib import contextmanager
from ctypes import wintypes
from pathlib import Path

BLOCKED = {"windows", "system32", "program files", "program files (x86)", "programdata",
           "appdata", "config", "credentials", "secrets", "secret", "private", "passwords",
           "vault", "ssh", "aws", "azure", "gnupg", "keychains", "system volume information",
           "$recycle.bin", "node_modules", "__pycache__", "dropbox", "google drive", "icloud"}
SENSITIVE = ("credential", "secret", "password", "private", "token", "apikey", "api_key")
EXTENSIONS = {".pem", ".key", ".pfx", ".p12", ".kdbx", ".env", ".id_rsa"}
MAX_ENTRIES = 500
MAX_DEPTH = 5


def excluded(name):
    lower = name.casefold()
    return (lower.startswith((".", "$", "onedrive")) or lower in BLOCKED or
            any(word in lower for word in SENSITIVE) or Path(lower).suffix in EXTENSIONS)


def restricted_entry(path):
    info = path.lstat()
    return stat.S_ISLNK(info.st_mode) or bool(getattr(info, "st_file_attributes", 0) & (0x400 | 0x2 | 0x4 | 0x1000))


def validate_folder(value):
    path = Path(value)
    if not path.is_absolute() or str(path).startswith(("\\\\", "//")):
        raise ValueError("Choose an absolute local folder")
    if ".." in path.parts or path == Path(path.anchor):
        raise ValueError("Choose a specific folder without parent traversal")
    if os.name == "nt" and ctypes.windll.kernel32.GetDriveTypeW(str(path.anchor)) != 3:
        raise ValueError("Only fixed local drives are supported")
    for part in reversed((path, *path.parents)):
        if part == Path(path.anchor):
            continue
        if excluded(part.name) or restricted_entry(part):
            raise ValueError("Private, system or linked folders are excluded")
    home = Path.home()
    if path == home or not path.is_dir():
        raise ValueError("Choose an existing folder below your home or project directory")
    return path



@contextmanager
def locked_folder(folder):
    """Hold Windows directory handles against replacement while scanning."""
    if os.name != "nt":
        yield
        return
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.CreateFileW.argtypes = (wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD,
                                   wintypes.LPVOID, wintypes.DWORD, wintypes.DWORD, wintypes.HANDLE)
    kernel.CreateFileW.restype = wintypes.HANDLE
    kernel.GetFileInformationByHandleEx.argtypes = (wintypes.HANDLE, ctypes.c_int,
                                                     wintypes.LPVOID, wintypes.DWORD)
    kernel.CloseHandle.argtypes = (wintypes.HANDLE,)
    class AttributeTag(ctypes.Structure):
        _fields_ = [("attributes", wintypes.DWORD), ("tag", wintypes.DWORD)]
    handles = []
    try:
        for part in reversed((folder, *folder.parents)):
            if part == Path(part.anchor):
                continue
            # Read attributes, deny write/delete sharing, and inspect the link itself.
            handle = kernel.CreateFileW(str(part), 0x80, 1, None, 3, 0x02000000 | 0x00200000, None)
            if handle == wintypes.HANDLE(-1).value:
                raise ctypes.WinError(ctypes.get_last_error())
            handles.append(handle)
            info = AttributeTag()
            if not kernel.GetFileInformationByHandleEx(handle, 9, ctypes.byref(info), ctypes.sizeof(info)):
                raise ctypes.WinError(ctypes.get_last_error())
            if info.attributes & (0x400 | 0x2 | 0x4 | 0x1000):
                raise ValueError("Private, system or linked folders are excluded")
        yield
    finally:
        for handle in reversed(handles):
            kernel.CloseHandle(handle)

def inventory(value):
    root = validate_folder(value)
    deadline = time.monotonic() + 5
    paths = []
    pending = [(root, 0)]
    truncated = False
    visited = 0
    while pending:
        if time.monotonic() > deadline or visited >= MAX_ENTRIES:
            truncated = True
            break
        folder, depth = pending.pop()
        validate_folder(folder)
        with locked_folder(folder), os.scandir(folder) as entries:
            for entry in entries:
                visited += 1
                if time.monotonic() > deadline or visited > MAX_ENTRIES:
                    truncated = True
                    pending.clear()
                    break
                if excluded(entry.name):
                    continue
                path = Path(entry.path)
                try:
                    if restricted_entry(path):
                        continue
                    if entry.is_dir(follow_symlinks=False):
                        if depth < MAX_DEPTH:
                            pending.append((path, depth + 1))
                        else:
                            truncated = True
                    elif entry.is_file(follow_symlinks=False):
                        paths.append(path.relative_to(root).as_posix())
                except OSError:
                    truncated = True
    paths.sort()
    counts = {}
    for name in paths:
        suffix = Path(name).suffix.lower() or "(no extension)"
        counts[suffix] = counts.get(suffix, 0) + 1
    return {"files": paths, "count": len(paths), "types": counts, "partial": truncated}
