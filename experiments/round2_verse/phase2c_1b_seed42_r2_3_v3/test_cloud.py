from unittest import TestCase,mock
from . import cloud_ack as a, integration as i
from pathlib import Path
import io,json,shutil,tempfile

class Cloud(TestCase):
    def setUp(self):
        self.data=b'hello'
        self.proof=dict(bytes=5,sha256=a.sha(self.data))
        self.spec=dict(tool='cli',get='source',ack_put='write',ack='read')

    def test_reject_before_put(self):
        with mock.patch.object(a,'download',return_value=b'wrong'),mock.patch.object(a,'request') as req:
            with self.assertRaises(ValueError):
                a.confirm(self.spec,self.proof)
            req.assert_not_called()

    def test_lost_write_reply(self):
        for value in (self.proof,{}):
            with mock.patch.object(a,'download',return_value=self.data),mock.patch.object(a,'verify'),mock.patch.object(
                a,'request',side_effect=[TimeoutError(),io.BytesIO(json.dumps(value,sort_keys=True).encode())]):
                if value:
                    self.assertEqual(a.confirm(self.spec,self.proof),value)
                else:
                    with self.assertRaises(ValueError):
                        a.confirm(self.spec,self.proof)

    def test_timeout(self):
        from ..phase2c_1b_seed42_r2_3_v2 import durable
        for count in (1,3):
            with mock.patch.object(durable,'upload_checkpoint',return_value=a.sha(self.data)) as put, mock.patch.object(
                a,'confirm',side_effect=[TimeoutError()]*count+[self.proof]) as confirm,mock.patch.object(a.time,'sleep'):
                if count==3:
                    with self.assertRaises(TimeoutError):
                        a.publish(self.spec,self.data)
                else:
                    self.assertEqual(a.publish(self.spec,self.data),self.proof)
                self.assertEqual(put.call_count,1)
                self.assertEqual(confirm.call_count,min(3,count+1))

    def test_staging(self):
        base=i.old.WORK.with_name(Path(i.__file__).parent.name)
        base.mkdir(exist_ok=True,parents=True)
        with tempfile.TemporaryDirectory(dir=base) as folder:
            b=Path(folder)
            for name in ('backend.py','evolve.py','checkpoints.py'):
                shutil.copyfile(i.old.LOCAL/name,b/name)
            i.wire(b)
            for f in b.glob('*.py'):
                compile(f.read_bytes(),str(f),'exec')
            self.assertIn('from cloud_ack import grade_ack',(b/'backend.py').read_text())
            self.assertIn('from cloud_ack import commit',(b/'evolve.py').read_text())
            with self.assertRaises(ValueError):
                i.wire(b)

    def test_scope(self):
        s=mock.Mock()
        cfg=dict(grades={f's{n:03d}':{} for n in range(80)},rounds={k:{} for k in i.old.LABELS})
        with self.assertRaises(ValueError):
            i.sign_ack_paths(s,cfg,i.old.SCOPE)
        i.sign_ack_paths(s,cfg,i.old.SCOPE.replace('_v2/','_v3/'))
        self.assertEqual(s.sign_url.call_count,329)
        for call in s.sign_url.call_args_list:
            if call.args[0]=='PUT':
                self.assertEqual(call.kwargs['headers']['x-oss-forbid-overwrite'],'true')

    def test_signed_methods(self):
        with mock.patch.object(a.urllib.request,'build_opener') as build:
            for body,method in [(None,'GET'),(b'ack','PUT')]:
                a.request('https://'+a.HOST+'/synthetic?mock=1',body)
                req=build.return_value.open.call_args.args[0]
                self.assertEqual(req.get_method(),method)
                if body:
                    self.assertEqual(req.get_header('X-oss-forbid-overwrite'),'true')
