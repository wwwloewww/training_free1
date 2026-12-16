"""No sockets or real credentials. Run from the exact Nebula package directory."""
import hashlib
import io
import json
from pathlib import Path
import subprocess
import tempfile
import threading
from types import SimpleNamespace as Obj
import unittest
from unittest.mock import Mock, patch
import urllib.error

import envelopes
import model_probes as probes
import paid_worker
import policy
import provider
import rock_api
import rock_session
import swe_probe
from phase2b_rev8_resume.budget import BudgetStop
from phase2b_rev8_resume.codec import encode, ALIASES
from phase2b_rev8_resume.imo_domain import IMOGradingAdapter
from phase2b_rev8_resume.native_executor import _EXECUTOR_TOOLS
from probe_ledger import ProbeLedger
from verse.runtime import swe_env

ROOT = Path.cwd()
P0 = ROOT/'p0_acceptance.json'
AUTH = ROOT/'paid_authorization.json'
M, G, D = 'MiniMax-M2.5', 'glm-5', 'deepseek-v4-pro'
A, B, C = '2C-P1', '2C-P2', '2C-P3'


def read(path):
    return json.loads(Path(path).read_bytes())


class PaidGate(unittest.TestCase):
    def setUp(self):
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.path = Path(scratch.name)
        self.ledger = ProbeLedger(self.path/'phase2c-probes-paid.sqlite')
        self.addCleanup(self.ledger.db.close)
        self.role = lambda stage: 'optimizer' if stage == A else 'executor'
        self.rock = rock_session.ROCKContainerSession(Mock(), 'image@sha256:'+'a'*64,
                                                      '1'*40, threading.BoundedSemaphore(1))
        self.rock.ready = True

    def reserve(self, stage, model, bound):
        return self.ledger.reserve(stage,self.role(stage),model,bound,{})

    def settle(self, rid, tokens):
        self.ledger.settle(rid, dict(prompt_tokens=tokens,completion_tokens=0,total_tokens=tokens))

    def broker(self, stage=A, model=M):
        return provider.ProbeBroker(self.ledger,stage=stage,model=model,base_url='https://dummy.aliyuncs.com/v1',
                                    key='dummy-secret',rawdir=self.path,approval=policy.verify(P0,AUTH))

    def test_approval(self):
        self.assertNotIn('max_total_tokens',read(P0))
        self.assertEqual(policy.verify(P0,AUTH)['max_total_tokens'],6000000)
        path = self.path/'test.json'
        for field, bad in [('max_total_tokens',6000001), ('paid_probes_authorized', False),
                           ('authorizations',{}), ('selected_swe_backend','unapproved')]:
            path.write_text(json.dumps({**read(AUTH),field:bad}))
            with self.assertRaises(PermissionError):
                policy.verify(P0,path)
        with self.assertRaises(AssertionError):
            policy.verify(path,AUTH)

    def test_frozen_hashes(self):
        files = read('frozen_hashes.json')
        names = {Path(k).name for k in files if k.startswith('phase2b_rev8_resume/')}
        self.assertEqual(names,{'broker.py','budget.py','native_streaming.py','codec_core.py','codec.py'})
        for name,digest in files.items():
            self.assertEqual(hashlib.sha256(Path(name).read_bytes()).hexdigest(),digest)
        for filename in ('worker.py','paid_worker.py'):
            compile(Path(filename).read_text(), filename, 'exec')

    def test_imo_selection(self):
        grader=IMOGradingAdapter('frozen-imo-split-manifest.json','pinned-evaluators')
        grader.imo_ids=[hashlib.sha256(('imo_grading/imo_swap_validation/'+x).encode()).hexdigest()[:24]
                        for x in grader.partitions['imo_swap_validation']['ids']]
        self.assertEqual(len(grader.imo_ids),50)
        ids=probes.selection(ROOT,grader)
        self.assertEqual(ids, read('imo_calibration_plan.json')['opaque_validation10_ids'])
        for bad in (ids[:9], ids[:9]+ids[:1], ids[:9]+['not-authorized'], grader.imo_ids):
            (self.path/'imo_calibration_plan.json').write_text(json.dumps({'opaque_validation10_ids':bad}))
            with self.assertRaises(AssertionError):
                probes.selection(self.path,grader)

    def test_swe_scope(self):
        cfg=read('private-offline.json')
        self.assertEqual(len(set(cfg['swe_cases'])),3)
        self.assertEqual(cfg['swe_cases'],read('swe_slice_plan.json')['micro_validation3_case_ids'])
        self.assertEqual(set(cfg['swe_cases']),set(read('swe_source_plan.json')['cases']))
        for k,row in read('swe_source_plan.json')['cases'].items():
            self.assertEqual(row['role'],'val')
            self.assertRegex(cfg['rock_images'][k],r'@sha256:[0-9a-f]{64}$')
        self.assertNotIn('image_get',cfg)
        self.assertEqual(cfg['hard_token_budget'],6000000)

    def test_double_envelope(self):
        from cryptography.hazmat.primitives import serialization
        cfg=read('private-offline.json')
        pairs,pub=envelopes.identities(cfg['nonces'])
        codec=envelopes.transport()
        for name, key in pairs.items():
            self.assertEqual(serialization.load_pem_public_key(key[1]).key_size,3072)
            self.assertIn(name+'-envelope.json',cfg['envelope_get'][name])
            nonce=pub[name]['nonce']
            secret=name*22
            data=codec.envelope(secret,key[1],cfg['run_id'],nonce)
            self.assertEqual(codec.open_envelope(data,*key,cfg['run_id'],nonce),secret)
            other=next(k for k in pairs if k!=name)
            with self.assertRaises(PermissionError):
                codec.open_envelope(data,*pairs[other],cfg['run_id'],nonce)
            with self.assertRaises(PermissionError):
                codec.open_envelope(data,*key,cfg['run_id'],pub[other]['nonce'])

    def test_ledger_boundaries(self):
        limits={A:{M:550000,G:550000,D:400000},B:{G:800000,D:700000},C:{M:3000000}}
        self.assertEqual(policy.MODEL_LIMITS,limits)
        self.assertEqual(policy.STAGE_LIMITS,{A:1500000,B:1500000,C:3000000})
        for stage,models in limits.items():
            for model,limit in models.items():
                with self.assertRaises(BudgetStop):
                    self.reserve(stage,model,limit+1)
                self.settle(self.reserve(stage,model,limit),limit)
                with self.assertRaises(BudgetStop):
                    self.reserve(stage,model,1)
        self.assertEqual(self.ledger.export()['confirmed_plus_retained_reservations'],6000000)

    def test_retained(self):
        rid=self.reserve(A,M,360000)
        with self.assertRaises(BudgetStop):
            self.reserve(A,G,360000)
        self.ledger.unknown(rid,'TimeoutError')
        with self.assertRaises(BudgetStop):
            self.reserve(A,M,1)
        self.settle(self.reserve(A,G,360000),1)
        self.assertEqual(self.ledger.export()['confirmed_plus_retained_reservations'],360001)

    def test_violation(self):
        with self.assertRaises(BudgetStop):
            self.settle(self.reserve(A,M,360000),360001)
        self.assertTrue(self.ledger.export()['stopped'])
        with self.assertRaises(BudgetStop):
            self.reserve(B,D,160000)

    def test_margin(self):
        self.settle(self.reserve(A,M,360000),190000)
        self.settle(self.reserve(A,M,360000),1)
        with self.assertRaises(BudgetStop):
            self.reserve(A,M,360000)

    def test_floors(self):
        for model, floor in ((M,360000),(G,360000),(D,160000)):
            self.assertEqual(provider.request_bound(dict(model=model,messages=[{}],max_tokens=32768)),floor)
        with self.assertRaises(ValueError):
            provider.request_bound(dict(model=G,messages=['x'*170000],max_tokens=1))

    def test_native_limits(self):
        spec=read('cell3b_spec.json')
        for stage,model,expected in [(A,M,4096),(A,G,4096),(A,D,8192),(B,G,8192),(B,D,32768),(C,M,4096)]:
            br=self.broker(stage,model)
            role=self.role(stage)
            tools=probes.coach_tools(role,spec) if stage==A else _EXECUTOR_TOOLS if stage==C else []
            body=encode(role,ALIASES[role],dict(messages=[dict(role='user',content='test')],tools=tools,max_tokens=4096))
            response=dict(model=model,choices=[dict(delta=dict(content='ok'),finish_reason='stop')],
                          usage=dict(prompt_tokens=2,completion_tokens=1,total_tokens=3))
            stream=io.BytesIO(b'data: '+json.dumps(response).encode()+b'\n\ndata: [DONE]\n')
            stream.status=200
            br.opener.open=Mock(return_value=stream)
            br.dispatch(br.issue(role),body)
            self.assertEqual(br.opener.open.call_count,1)
            req=json.loads(br.opener.open.call_args.args[0].data)
            self.assertEqual(req['max_tokens'],expected)
            self.assertEqual((req['temperature'],req['enable_thinking']),(0,True))
            self.assertNotIn('store_diff',str(req))
            self.assertEqual(probes.diagnose(br,(0,0,0))['finish_reason'],'stop')

    def test_diagnostics(self):
        br=self.broker()
        br.opener.open=Mock(side_effect=urllib.error.HTTPError('dummy',429,'',{},None))
        with self.assertRaises(urllib.error.HTTPError):
            br.dispatch(br.issue('optimizer'),encode('optimizer',ALIASES['optimizer'],
                dict(messages=[dict(role='user',content='test')])))
        self.assertTrue(probes.halted(br))
        info=probes.diagnose(br,(0,0,0))
        self.assertEqual((info['broker_HTTP_status'],info['provider_HTTP_status']),(503,429))
        self.assertNotIn('dummy',str(info))
        self.assertEqual(br.opener.open.call_count,1)

    def test_rock_124(self):
        self.rock._logged=Mock(return_value=(124,'partial',''))
        ref=swe_env.SWEContainerSession('dummy')
        ref._started=True
        ref._run=Mock(side_effect=subprocess.TimeoutExpired('dummy',120))
        self.assertEqual(self.rock.execute('dummy'),ref.execute('dummy'))
        ref._started=False

    def test_timeout_wrapping(self):
        self.rock._exec=Mock(side_effect=[dict(exit_code=124)]+[dict(stdout=hashlib.sha256(b'').hexdigest()),dict(stdout='')]*2)
        self.rock.execute('sleep 300')
        cmd=self.rock._exec.call_args_list[0].args[0]
        for word in ('timeout -k 5 120','unshare --net','--reuid=65534','--bounding-set=-all','--no-new-privs',
                     'env -i','/opt/conda/envs/testbed/bin','/opt/miniconda3/envs/testbed/bin'):
            self.assertIn(word,cmd)
        api=rock_api.RockAPI('dummy',123)
        api._request=Mock()
        api.execute('dummy','cmd',timeout=120)
        self.assertEqual(api._request.call_args.kwargs['timeout'],150)

    def test_patch_filters(self):
        self.rock._logged=Mock(return_value=(0,'abc',''))
        self.assertEqual(self.rock.get_patch(),'abc')
        cmd=self.rock._logged.call_args.args[0]
        for glob in ('*.pyc','**/__pycache__/**','.git/**','*.egg-info/**','**/*.so','.pytest_cache/**','build/**','dist/**'):
            self.assertIn("':(exclude)"+glob+"'",cmd)
        self.assertEqual(cmd.count(':(exclude)'),8)

    def test_official_stderr_timeout(self):
        self.rock.scrub_git=False
        self.rock._exec=Mock(return_value={'stdout':hashlib.sha256(b'x').hexdigest()})
        self.rock._logged=Mock(return_value=(0,'out','err'))
        self.assertEqual(self.rock.official_grade('x','x','x'),'out\nerr')
        self.rock._logged.return_value=(124,'out','err')
        with self.assertRaises(RuntimeError):
            self.rock.official_grade('x','x','x')

    def test_preflight(self):
        for code,interpreter in [(0,'testbed'),(128,'testbed'),(1,'base'),(1,'testbed')]:
            prefix='/opt/conda/envs/'+interpreter+'/bin/'
            self.rock._logged=Mock(side_effect=[(code,'',''),(0,prefix+'python\n'+prefix+'pytest\npytest 8.0','')])
            if code==1 and interpreter=='testbed':
                self.assertEqual(self.rock.preflight()['model_calls'],0)
            else:
                with self.assertRaises((PermissionError,RuntimeError)):
                    self.rock.preflight()

    def test_finally(self):
        backend=Mock()
        backend.instance.side_effect=OSError('private')
        broker=self.broker(C)
        rows=[]
        for index in range(2):
            before=json.dumps(rows)
            row=swe_probe.grade_one(backend,None,broker,self.path,index,'private')
            self.assertEqual(before,json.dumps(rows))
            self.assertFalse(row['scored'])
            self.assertEqual(row['tokens'],0)
            self.assertEqual(row['error_type'],'OSError')
            self.assertNotIn('private',str(row))
            rows.append(row)

    def test_threshold(self):
        br=self.broker(C)
        rows=[{'closed':True}]*9
        self.assertFalse(swe_probe.eligible(rows,br))
        self.assertTrue(swe_probe.eligible(rows+[{'closed':False}],br))
        self.ledger.unknown(self.reserve(C,M,360000),'TimeoutError')
        self.assertFalse(swe_probe.eligible(rows*1+[{'closed':True}],br))
