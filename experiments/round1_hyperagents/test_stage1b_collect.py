"""Multi-worker recovery must select current seeds and verify its source archive."""
import json
from pathlib import Path
import tempfile
import unittest
import hashlib
import tarfile
import io
from unittest.mock import patch
from experiments.round1_hyperagents.stage1b_collect import collect

ROOT=Path(__file__).resolve().parents[2]


class CompositeCollectionTests(unittest.TestCase):
    def fixture(self,root):
        old=root/'old/plan.json';new=root/'new/plan.json'
        old.parent.mkdir();new.parent.mkdir()
        old.write_text(json.dumps({'run_id':'old','runtime_commit':'old-commit'}))
        new.write_text(json.dumps({'run_id':'new','runtime_commit':'new-commit',
            'seed_result_origins':{'s1':str(old),'s2':str(old),'s3':str(new)},
            'parent_worker_plan':str(old),'prior_seed_archive':{'name':'s3','sha256':'expected'}}))
        return old,new

    def test_replaced_failure_is_not_reported_as_current_and_all_workers_must_exit(self):
        with tempfile.TemporaryDirectory(dir=ROOT/'work/stage1b') as directory:
            old,new=self.fixture(Path(directory))
            parent={'terminal':False,'seeds':{'s1':{'status':'completed_15_generations'},
                's2':{'status':'completed_15_generations'},'s3':{'status':'infrastructure_failed'}},'checkpoints':{'s1':16,'s2':16}}
            for status in ('running','completed_15_generations'):
                child={'terminal':status!='running','seeds':{'s3':{'status':status}},'checkpoints':{'s3':1}}
                with patch('experiments.round1_hyperagents.stage1b_collect._collect_worker',
                    side_effect=lambda p,a:parent if p==old else child):
                    result=collect(new)
                self.assertFalse(result['terminal']);self.assertEqual(result['seeds']['s3']['status'],status)
                self.assertFalse((new.parent/'retrieved/collection_receipt.json').exists())

    def test_producer_sha_mismatch_prevents_composite_acceptance(self):
        with tempfile.TemporaryDirectory(dir=ROOT/'work/stage1b') as directory:
            old,new=self.fixture(Path(directory))
            parent={'terminal':True,'exit_code':1,'seeds':{'s1':{'status':'completed_15_generations'},
                's2':{'status':'completed_15_generations'},'s3':{'status':'infrastructure_failed'}},
                'archives':{'main':{'sha256':'old-main'},'s3':{'sha256':'different'}},'checkpoints':[]}
            child={'terminal':True,'exit_code':0,'seeds':{'s3':{'status':'completed_15_generations'}},
                'archives':{'main':{'sha256':'new-main'}},'checkpoints':[]}
            with patch('experiments.round1_hyperagents.stage1b_collect._collect_worker',
                side_effect=lambda p,a:parent if p==old else child):
                with self.assertRaisesRegex(AssertionError,'producer SHA mismatch'):collect(new)
            self.assertFalse((new.parent/'retrieved/collection_receipt.json').exists())

    def test_completed_checkpoint_history_survives_a_mid_generation_worker_recovery(self):
        with tempfile.TemporaryDirectory(dir=ROOT/'work/stage1b') as directory:
            old,new=self.fixture(Path(directory))
            def archive(path):
                path.parent.mkdir(parents=True,exist_ok=True)
                with tarfile.open(path,'w:gz') as file:
                    body=b'{"elapsed_seconds":1}';item=tarfile.TarInfo('output/seed_state.json');item.size=len(body)
                    file.addfile(item,io.BytesIO(body))
                return hashlib.sha256(path.read_bytes()).hexdigest()
            artifacts={name:{'sha256':archive(old.parent/'retrieved'/(name+'-results.tar.gz')),'verified':True} for name in ('s1','s2','s3')}
            parent={'terminal':True,'exit_code':1,'seeds':{name:{'status':'hard_budget_exhausted'} for name in ('s1','s2')},
                    'archives':{'main':{'sha256':'main'},**artifacts},'checkpoints':[]}
            for generation in (0,1):
                digest=archive(old.parent/'retrieved/checkpoints/s3'/f'gen{generation:02d}.tar.gz')
                parent['checkpoints'].append({'seed':'s3','generation':generation,'sha256':digest,'verified_by_download':True})
            digest=archive(new.parent/'retrieved/checkpoints/s3/gen02.tar.gz')
            child={'terminal':True,'exit_code':0,'seeds':{'s3':{'status':'hard_budget_exhausted'}},
                'archives':{'main':{'sha256':'new-main'},'s3':{'sha256':'new-s3'}},
                'checkpoints':[{'seed':'s3','generation':2,'sha256':digest,'verified_by_download':True}]}
            cfg=json.loads(new.read_text());cfg['prior_seed_archive']['sha256']=artifacts['s3']['sha256'];new.write_text(json.dumps(cfg))
            with patch('experiments.round1_hyperagents.stage1b_collect._collect_worker',side_effect=lambda p,a:parent if p==old else child):
                result=collect(new,all_checkpoints=True)
            points=[r for r in result['checkpoints'] if r['seed']=='s3']
            self.assertEqual([r['generation'] for r in points],[0,1,2])
            self.assertEqual([r['producer_run_id'] for r in points],['old','old','new'])
            self.assertTrue(result['recovered_archive_checks'][0]['producer_sha_verified'])
            self.assertTrue((new.parent/'retrieved/checkpoints/s3/gen00.tar.gz').exists())


if __name__=='__main__':unittest.main()
