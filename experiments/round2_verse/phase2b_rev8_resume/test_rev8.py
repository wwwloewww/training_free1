"""Rev8 regression additions; execute only in the offline Linux CPU image."""
from pathlib import Path
import ast
import copy
import hashlib
import io
import json
import os
import subprocess
import tempfile
import threading
import time
import unittest
from unittest.mock import patch,Mock
from .task_cache import ImageCache
from .status_state import WorkerState
from .carry_policy import decide_full,hashes,FIVE

ROOT=Path('/code/phase2b_rev8_resume')

class Rev8Contracts(unittest.TestCase):
    def cache(self,root):
        root=Path(root);(root/'output').mkdir();runtime=root/'engine-runtime';runtime.mkdir();home=root/'engine-home';home.mkdir()
        config={'engine_uid':20001,'engine_prefix':['fake-podman'],'engine_env':{'HOME':str(home),'XDG_RUNTIME_DIR':str(runtime)}}
        (root/'engine-config.json').write_text(json.dumps(config));raw=b'only synthetic image bytes'
        plan={'cases':{'sample':{'image_cache':{'bytes':len(raw),'sha256':hashlib.sha256(raw).hexdigest(),'image_id':'sha256:abc'}}}}
        return ImageCache(root,{'image_get':{'sample':'https://example.invalid/scoped'}},plan),raw
    def test_rev8_01_TMPDIR_override_even_after_runtime_environment(self):
        with tempfile.TemporaryDirectory() as t,patch('os.chown'),patch.dict(os.environ,{'TMPDIR':'/root-owned-evaluator-tmp'}):
            c,_=self.cache(t)
            with patch('subprocess.run',return_value=subprocess.CompletedProcess([],0,'','')) as run:c.command(['rmi','-f','sha256:abc'])
            self.assertEqual(run.call_args.kwargs['env']['TMPDIR'],str(c.tmp));self.assertEqual(c.tmp.stat().st_mode&0o777,0o700)
    def test_rev8_02_failure_diagnostic_bounded_redacted_and_stat(self):
        with tempfile.TemporaryDirectory() as t,patch('os.chown'):
            c,_=self.cache(t);text='x'*9000+' https://example.invalid/?Signature=secret sk-'+'a'*40
            with patch('subprocess.run',return_value=subprocess.CompletedProcess([],125,text,'TMPDIR denied')):
                with self.assertRaises(RuntimeError):c.command(['load','-i','synthetic'])
            r=json.loads(next(c.diagnostics.glob('command-*.json')).read_text());self.assertEqual(r['returncode'],125);self.assertLessEqual(len(r['stdout_tail']),4096);self.assertNotIn('Signature=secret',r['stdout_tail']);self.assertNotIn('sk-'+'a'*40,r['stdout_tail']);self.assertIn('available_bytes',r['TMPDIR']);self.assertIn('available_bytes',r['engine_home'])
    def test_rev8_03_timeout_diagnostics_preserve_stderr(self):
        with tempfile.TemporaryDirectory() as t,patch('os.chown'):
            c,_=self.cache(t)
            with patch('subprocess.run',side_effect=subprocess.TimeoutExpired(['fake'],1,output=b'partial',stderr=b'bounded error')):
                with self.assertRaises(subprocess.TimeoutExpired):c.command(['load','-i','synthetic'],1)
            self.assertTrue(c.command_records[-1]['timed_out']);self.assertEqual(c.command_records[-1]['stderr_tail'],'bounded error')
    def test_rev8_04_failed_load_always_deletes_tar(self):
        with tempfile.TemporaryDirectory() as t,patch('os.chown'):
            c,raw=self.cache(t);opener=Mock();opener.open.return_value=io.BytesIO(raw)
            with patch('urllib.request.build_opener',return_value=opener),patch.object(c,'command',side_effect=RuntimeError('synthetic load failure')):
                with self.assertRaises(RuntimeError):c.load('sample')
            self.assertFalse(list(c.tar_root.glob('*.tar')));self.assertTrue(c.receipts[-1]['archive_deleted_after_load']);self.assertTrue(c.receipts[-1]['whole_source_SHA_verified'])
    def test_rev8_05_tar_owner_readability_and_successful_cleanup(self):
        with tempfile.TemporaryDirectory() as t,patch('os.chown') as chown:
            c,raw=self.cache(t);opener=Mock();opener.open.return_value=io.BytesIO(raw)
            def command(args,timeout):
                if args[0]=='load':
                    p=Path(args[-1]);self.assertEqual(p.stat().st_mode&0o777,0o600);self.assertIn(unittest.mock.call(p,20001,20001),chown.call_args_list)
                    return subprocess.CompletedProcess([],0,'loaded','')
                return subprocess.CompletedProcess([],0,json.dumps([{'Id':'abc'}]),'')
            with patch('urllib.request.build_opener',return_value=opener),patch.object(c,'command',side_effect=command):self.assertEqual(c.load('sample'),'sha256:abc')
            self.assertFalse(list(c.tar_root.glob('*.tar')))
    def test_rev8_06_wrong_source_SHA_never_loads_and_deletes(self):
        with tempfile.TemporaryDirectory() as t,patch('os.chown'):
            c,raw=self.cache(t);opener=Mock();opener.open.return_value=io.BytesIO(b'wrong')
            with patch('urllib.request.build_opener',return_value=opener),patch.object(c,'command') as command:
                with self.assertRaises(ValueError):c.load('sample')
            command.assert_not_called();self.assertFalse(list(c.tar_root.glob('*.tar')))
    def test_rev8_07_release_exact_rmi_prune(self):
        with tempfile.TemporaryDirectory() as t,patch('os.chown'):
            c,_=self.cache(t);c.active='sha256:abc'
            with patch.object(c,'command') as command:c.release()
            self.assertEqual([x.args[0] for x in command.call_args_list],[['rmi','-f','sha256:abc'],['image','prune','-f']]);self.assertIsNone(c.active)
    def test_rev8_08_actual_both_worker_terminal_callbacks_with_solver_dict(self):
        for filename in ('experiment_worker.py','provider_worker.py'):
            tree=ast.parse((ROOT/filename).read_text());status=next(n for n in ast.walk(tree) if isinstance(n,ast.FunctionDef) and n.name=='status')
            lock=threading.RLock();state=WorkerState(lock,{'status':'completed'});solver_lock={'candidate':'E1','model':'qwen3.7-plus-2026-05-26'};uploads=[]
            state.update(solver_lock=solver_lock,artifact={'sha256':'synthetic'},terminal=True)
            env={'status_lock':lock,'state':state,'budget':None,'time':time,'json':json,'private':{'status_put':'synthetic'},'put':lambda url,data,ctype:uploads.append(json.loads(data))}
            exec(compile(ast.Module(body=[status],type_ignores=[]),filename,'exec'),env);env['status']();self.assertTrue(uploads[-1]['terminal']);self.assertEqual(uploads[-1]['solver_lock'],solver_lock)
    def test_rev8_09_state_lock_never_rebound_and_all_state_writes_locked(self):
        for name in ('experiment_worker.py','provider_worker.py'):
            tree=ast.parse((ROOT/name).read_text());stores=[n for n in ast.walk(tree) if isinstance(n,ast.Name) and isinstance(n.ctx,ast.Store) and n.id=='status_lock'];self.assertEqual(len(stores),1)
            self.assertTrue(any(isinstance(n,ast.Call) and isinstance(n.func,ast.Name) and n.func.id=='WorkerState' for n in ast.walk(tree)))
        lock=threading.RLock();s=WorkerState(lock,{})
        with lock:s.update(terminal=True,solver_lock={'model':'E1'});self.assertTrue(s.snapshot()['terminal'])
    def full_evidence(self):return json.loads((ROOT/'full_carry_evidence.json').read_text())
    def decision(self,e,current=None):return decide_full(current or FIVE,e['archive_receipts'],e['aggregate'],e['recovery'],e['recovery_sha256'],e['approval'])
    def test_rev8_10_entire_Gate1_carry_and_historical300K(self):
        d=self.decision(self.full_evidence(),hashes(ROOT));self.assertTrue(d['Gate2B1_entirely_carried']);self.assertEqual(d['new_model_calls'],0);self.assertEqual(d['historical_calls'],1235);self.assertEqual(d['historical_permanent_reserved_tokens'],300000)
    def test_rev8_11_all_four_archives_mandatory(self):
        e=self.full_evidence()
        for sha in ('064228bff7acfa55bb34ead6ac5b78c0c8a986ec437582d1efa512eace619841','3abb3a146590338b90b2bbb4441587b2ce590781b90811d52c4bba8909042a4b','0b67758374b4989d3a7ab391a0edf7e7ce7f615a73e4963054b5fa54e033a157','d7df4311fd144f319fb5393c8478de902916050812e12161f1b91a668fdb1152'):
            v=copy.deepcopy(e);v['archive_receipts']=[r for r in v['archive_receipts'] if r['sha256']!=sha];self.assertFalse(self.decision(v)['Gate2B1_entirely_carried'])
    def test_rev8_12_recovery_and_human_approval_mandatory(self):
        for section,key,value in [('recovery','model_requests_replayed',1),('recovery','official_platform_status','SUCCESS'),('approval','Rev7_postarchive_recovery_explicitly_accepted',False),('approval','authorization_sha256','0'*64)]:
            e=self.full_evidence();e[section][key]=value;self.assertFalse(self.decision(e)['Gate2B1_entirely_carried'])
        e=self.full_evidence();e['recovery_sha256']='0'*64;self.assertFalse(self.decision(e)['Gate2B1_entirely_carried'])
    def test_rev8_13_core_or_coach_drift_fails_without_retest(self):
        e=self.full_evidence();d=self.decision(e,{**FIVE,'broker.py':'0'*64});self.assertFalse(d['Gate2B1_entirely_carried']);self.assertEqual(d['new_model_calls'],0);self.assertFalse(d['E1_full_probe_required'])
        e=self.full_evidence();next(r for r in e['aggregate']['models'] if r.get('model')=='qwen4-max')['unknown_requests']=1;self.assertFalse(self.decision(e)['coach_result_carried'])
