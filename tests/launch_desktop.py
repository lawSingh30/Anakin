"""Exercise the unmodified default launcher in a synthetic source copy."""
import os, subprocess, shutil, tempfile, time
from pathlib import Path

HOOK = """
import ctypes, os, subprocess, time
from pathlib import Path
from anakin.desktop import Desktop
folder=Path(os.environ['PROBE'])
original=subprocess.Popen
class Observe(original):
    def __init__(self, args,*a,**kw):
        super().__init__(args,*a,**kw)
        if isinstance(args,list) and any(str(v).startswith('--app=') for v in args):
            (folder/'pid').write_text(str(self.pid))
subprocess.Popen=Observe
handle=Desktop.handle
def report(self,route,**kw):
    result=handle(self,route,**kw)
    if route=='state' and not (folder/'ready').exists():
        (folder/'ready').write_text(str(time.perf_counter()))
    return result
Desktop.handle=report
"""
with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
    root=Path(tmp)
    shutil.copytree('anakin',root/'anakin',ignore=shutil.ignore_patterns('__pycache__'))
    shutil.copy2('Launch ANAKIN.cmd',root)
    (root/'sitecustomize.py').write_text(HOOK)
    env=dict(os.environ,PROBE=tmp,PYTHONPATH=tmp)
    cmd=['cmd.exe','/d','/c','call',str(root/'Launch ANAKIN.cmd')]
    start=time.perf_counter()
    proc=subprocess.Popen(cmd,cwd=tmp,env=env,stdin=subprocess.DEVNULL)
    try:
        for i in range(180):
            if (root/'ready').exists() or proc.poll() is not None: break
            time.sleep(.2)
        print('Launcher to first authenticated state, seconds',round(float((root/'ready').read_text())-start,2))
        assert subprocess.run(cmd,cwd=tmp,env=env,timeout=20).returncode==2
    finally:
        if (root/'pid').exists():
            pid=int((root/'pid').read_text())
            subprocess.run(['powershell.exe','-NoProfile','-Command',
                f"$p=Get-Process -Id {pid} -ErrorAction Stop; if($p.ProcessName -eq 'msedge'){{ $p.WorkingSet64; $p.CloseMainWindow() }}"],check=True)
    assert proc.wait(timeout=30)==0
    print('Isolated app closed cleanly')
