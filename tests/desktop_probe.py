"""Synthetic browser acceptance test. No owner profile or real audio."""
import sys, tempfile, subprocess, threading, time, json
from pathlib import Path
from unittest.mock import patch
from anakin.desktop import server, EDGE
from anakin.nim import Nim
from anakin.speech import SpeechJob
from anakin.chat import Ollama
from anakin.user_tasks import UserTasks

def stream(self,messages,**kwargs):
    for part in ["**Start with the input boundary.**\n\n","The parser accepts a list of readings. Filter missing values before computing the average, then handle an empty list explicitly.\n\n",
                 "\x60\x60\x60python\ndef average(readings):\n    values = [v for v in readings if v is not None]\n    return sum(values) / len(values) if values else None\n\x60\x60\x60",
                 "\n\n### What to test\n• Empty inputs and missing readings\n• A single zero, which is valid data\n• Mixed positive and negative readings"]:
        time.sleep(.25)
        yield part

def nim_stream(self, messages, **kwargs):
    prompt = messages[-1]["content"]
    if prompt == "Reply with only OK.":
        yield "OK"
    elif '"files"' in prompt:
        yield json.dumps(dict(summary="Synthetic NIM fixture summary.", steps=[
            dict(text="Handle empty readings", file="metrics.py", start=1, end=2)]))
    elif kwargs.get("json_mode"):
        yield json.dumps({"steps": ["Read the release notes", "Review the fixture"]})
    else:
        time.sleep(1.2)
        yield "Synthetic NVIDIA response."


with tempfile.TemporaryDirectory(dir=Path.cwd()) as tmp, server(Path(tmp)/'data') as s:
    root=Path(tmp)
    out=Path('deliverables')
    out.mkdir(exist_ok=True)
    folder=root/'example'
    folder.mkdir()
    (folder/'metrics.py').write_text('def average(values):\n    return sum(values) / len(values)\n')
    tasks=s.app.tasks
    key=tasks.save('Review the metrics module','Check how empty inputs are handled.','research',str(folder))
    tasks.transition(key,'approve')
    def research_stream(*a,**kw):
        yield json.dumps(dict(summary='The average calculation divides by the number of readings. An empty list will raise a division error.',steps=[dict(text='Add an empty input check',file='metrics.py',start=1,end=2),dict(text='Cover the zero-length case in tests',file='metrics.py',start=2,end=2)]))
    with patch.object(Ollama,'available',return_value=True),patch.object(Ollama,'stream',research_stream):
        tasks.run_one(key)
    tasks.mark(key,0);tasks.mark(key,1)
    thread=threading.Thread(target=s.serve_forever,daemon=True)
    thread.start()
    with patch.object(Ollama,'stream',stream), patch.object(Nim,'stream',nim_stream), patch.object(SpeechJob,'run',lambda job: {'text':'Synthetic transcript'} if job.operation=='listen' else {}):
        result=subprocess.run(['node','tests/browser.cjs',str(EDGE),str(root),'http://'+s.host+'/#'+s.auth.decode()[7:],str(folder)],timeout=100)
    s.shutdown()
    assert result.returncode==0
    reopened=UserTasks(s.app.db)
    assert 'cancelled' in {row['state'] for row in reopened.list()}
    assert any(row['kind']=='cloud_research' and row['state']=='ready' for row in reopened.list())
    print('Reopened journal verified')
