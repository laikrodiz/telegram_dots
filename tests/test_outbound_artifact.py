import sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'relay'))
import base64
import hashlib
import unittest
from unittest.mock import Mock, patch
from types import SimpleNamespace
import outbound_artifact as a

PNG=base64.b64decode('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMB/6V3yX8AAAAASUVORK5CYII=')
PDF=b'%PDF-1.4\n%%EOF'
KEY='jt_'+'4'*32

class Outbound(unittest.TestCase):
    def test_allowed_types_and_validation(self):
        self.assertEqual(a.validate('cartoon.png',PNG),('sendPhoto','image/png'))
        self.assertEqual(a.validate('report.pdf',PDF),('sendDocument','application/pdf'))
        self.assertEqual(a.validate('data.csv',b'one,two'),('sendDocument','text/csv'))
        for name,data in [('x.exe',PNG),('../x.png',PNG),('x.zip',PDF),('x.json',b'bad')]:
            with self.assertRaises(ValueError):a.validate(name,data)

    def test_stage_and_verify_hash(self):
        def lookup(cfg,op,**kw):
            return {'data':base64.b64encode(PNG).decode()} if op=='tg_artifact_get' else {'accepted':True}
        with patch.object(a,'job_request',side_effect=lookup):
            identity=a.stage({},KEY,'x.png',PNG)
            meta=dict(id=identity,anchor=KEY,bytes=len(PNG),parts=1,sha256=hashlib.sha256(PNG).hexdigest())
            self.assertEqual(a.fetch({},meta,KEY),PNG)
            with self.assertRaises(ValueError):a.fetch({},dict(meta,sha256='0'*64),KEY)

    def test_exact_multipart_reply_and_ack(self):
        for name,data,method,field in [('x.png',PNG,'sendPhoto','photo'),('x.pdf',PDF,'sendDocument','document')]:
            mock=Mock()
            c=mock.return_value
            c.getresponse.return_value.status=200
            c.getresponse.return_value.read.return_value=('{"ok":true,"result":{"chat":{"id":12},"reply_to_message":{"message_id":34},"'+field+'":[{}]}}').encode()
            self.assertEqual(a.send(SimpleNamespace(token='123:fake'),12,34,name,data,'Caption',connection=mock),'sent')
            m,path,body,headers=c.request.call_args.args
            self.assertEqual((m,path),('POST','/bot123:fake/'+method))
            self.assertIn(b'"message_id": 34',body)
            self.assertIn(data,body)
            c.getresponse.return_value.read.return_value=b'{}'
            self.assertEqual(a.send(SimpleNamespace(token='123:fake'),12,34,name,data,'Caption',connection=mock),'delivery_unknown')

if __name__=='__main__':unittest.main()
