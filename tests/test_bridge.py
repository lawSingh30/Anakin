import http.client
import json
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import Mock
from anakin.desktop import server


class Bridge(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.s = server(Path(tmp.name))
        self.addCleanup(self.s.server_close)
        threading.Thread(target=self.s.serve_forever,daemon=True).start()
        self.addCleanup(self.s.shutdown)

    def post(self, path, data, **headers):
        defaults = {'Authorization':self.s.auth.decode(),'Origin':'http://'+self.s.host,
                    'Content-Type':'application/json'}
        defaults.update(headers)
        from contextlib import closing
        with closing(http.client.HTTPConnection(self.s.host,timeout=5)) as c:
            c.request('POST','/'+path,json.dumps(data),defaults)
            r=c.getresponse()
            self.assertIsNone(r.getheader('Access-Control-Allow-Origin'))
            return r.status,json.loads(r.read())

    def test_session_bound(self):
        self.assertEqual(self.s.server_address[0],'127.0.0.1')
        for bad in [{'Authorization':''},{'Origin':'https://invalid.example'},{'Host':'localhost'},
                    {'Content-Type':'text/plain'}]:
            self.assertEqual(self.post('state',{},**bad)[0],403)
        for path,data in [('shell',{}),('save',{'path':'x'}),('send',{'text':1}),('send',{'text':'a'*4001})]:
            self.assertEqual(self.post(path,data)[0],400)

    def test_conversation_and_replay(self):
        launch=Mock()
        self.s.app.actions.launcher=launch
        text='open calculator'
        _,preview=self.post('send',dict(text=text))
        self.post('new',{})
        self.assertEqual(self.post('approve',dict(id=preview['ticket'],text=text))[0],400)
        launch.assert_not_called()
        _,preview=self.post('send',dict(text=text))
        for expected in (200,400):
            self.assertEqual(self.post('approve',dict(id=preview['ticket'],text=text))[0],expected)
        launch.assert_called_once_with('calculator')

    def test_stale_review(self):
        key=self.s.app.tasks.save('Test','Original')
        self.s.app.tasks.save('Test','Updated',task_id=key)
        self.assertEqual(self.post('task',dict(id=key,action='approve',revision=0,index=0))[0],400)
        self.assertEqual(self.s.app.tasks.get(key)['state'],'draft')
