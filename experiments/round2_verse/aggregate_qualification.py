"""Bookkeeping over CLI-verified metadata only; executes no benchmark/task code.

Refuses a final pool freeze until every original source train/validation ID has
one designated shard outcome and every referenced archive has a whole/member SHA
receipt. Technical exclusions remain separate from model accuracy.
"""
from pathlib import Path
import argparse
import hashlib
import json

ROOT=Path(__file__).resolve().parents[2]
WORK=ROOT/'work/round2_verse/phase2a'
PUBLIC=ROOT/'results/round2_verse/phase2a_preflight'


def read(path):return json.loads(path.read_text())
def sha(value):return hashlib.sha256(json.dumps(value,sort_keys=True,separators=(',',':'),ensure_ascii=False).encode()).hexdigest()


def archive(r):
    status=read(r/'latest-status.json');receipt=read(r/'cli_verified_receipt.json')
    assert status.get('terminal') and status['exit_code']==0
    assert status['model_api_calls']==status['api_tokens']==0
    assert receipt['oss_cli_full_readback_verified'] and receipt['all_member_sha256_verified'] and receipt['readback_deleted']
    assert receipt['sha256']==status['artifact']['sha256'] and receipt['bytes']==status['artifact']['bytes'] and receipt['members']==status['artifact']['members']
    plan=read(r/'plan.json')
    assert plan['source_manifest']['baseline_commit']=='e7a1f8872f08aedd48e7584c666f1e04051fa947'
    return {'run_id':r.name,'archive_sha256':receipt['sha256'],'archive_bytes':receipt['bytes'],'archive_members':receipt['members'],'source_manifest_sha256':sha(plan['source_manifest']),'whole_and_member_SHA_verified':True,'local_archive_deleted':True}


def main():
    ap=argparse.ArgumentParser();ap.add_argument('--write-final',action='store_true');ap.add_argument('--replacements',type=Path);args=ap.parse_args()
    replacements=read(args.replacements) if args.replacements else {}
    assert isinstance(replacements,dict)
    for key,value in replacements.items():
        assert key.startswith('verse-phase2a-full-') and '/' not in key
        if isinstance(value,str):value=[value];replacements[key]=value
        assert isinstance(value,list) and value and len(value)==len(set(value)) and all(isinstance(x,str) and x.startswith('verse-phase2a-full-') and '/' not in x for x in value)
    expected={}
    for domain,role,filename in [('swe','train','swe_train_v6.json'),('swe','val','swe_val_v6.json'),('tb','train','tb_train_v3.json'),('tb','val','tb_val_v4.json')]:
        for iid in read(WORK/'upstream/data/splits'/filename)['instance_ids']:
            key=hashlib.sha256((domain+'/'+role+'/'+iid).encode()).hexdigest()[:24]
            assert key not in expected
            expected[key]={'case_id':key,'domain':domain,'role':role,'instance_id':iid}
    assert len(expected)==362
    outcomes={};evidence=[];missing=[]
    source_rows={x['case_id']:x for x in read(WORK/'verse-phase2a-compat-20261211-v7/verified_metadata/compatibility_matrix.json')['rows']}
    for domain in ('swe','tb'):
        for shard in range(4):
            original=WORK/f'verse-phase2a-full-{domain}-s{shard}-20261211-v1'
            for run_name in replacements.get(original.name,[original.name]):
                r=WORK/run_name
                prior=None
                if r!=original:
                    platform=read(original/'platform-check.json');diagnostic=read(original/'platform_failure_diagnostic.json')
                    assert platform['platform_status']=='FAILED' and not (original/'cli_verified_receipt.json').exists()
                    old_manifest=read(original/'plan.json')['source_manifest'];old_selection=old_manifest.get('compatibility_selection')
                    if old_selection is None:
                        # Original v1 predates selection in the public manifest.
                        # Read only its explicit scoped configuration fields.
                        old_config=read(original/'bundle/private-offline.json')
                        assert old_manifest['mode']=='compat' and old_config['model_calls_allowed'] is False and old_config['hard_token_budget']==0
                        old_selection={'scope':old_config['compat_scope'],'domain':old_config['compat_domain'],'shards':old_config['compat_shards'],'shard':old_config['compat_shard'],'case_ids':None}
                    new_selection=read(r/'plan.json')['source_manifest']['compatibility_selection']
                    assert {k:v for k,v in old_selection.items() if k!='case_ids'}=={k:v for k,v in new_selection.items() if k!='case_ids'}=={'scope':'all','domain':domain,'shards':4,'shard':shard}
                    assert isinstance(new_selection['case_ids'],list) and new_selection['case_ids']
                    prior={'run_id':original.name,'task_id':read(original/'task.json')['task_id'],'platform_status':'FAILED','verified_complete_archive':False,'failure_diagnostic_sha256':sha(diagnostic),'reason':'Scratch quota exhausted during final archive; original raw task outcomes unavailable, all designated controls rerun with frozen inputs.'}
                matrix=r/'verified_metadata/compatibility_matrix.json'
                if not (r/'cli_verified_receipt.json').exists() or not matrix.exists():missing.append(r.name);continue
                proof=archive(r)
                if prior:proof['prior_failed_attempt']=prior
                evidence.append(proof);data=read(matrix)
                assert data['scope']=='all' and data['partition']=={'domain':domain,'shard':shard,'shards':4}
                assert data['model_api_calls']==data['api_tokens']==0
                requested=data.get('requested_case_ids')
                if prior:
                    assert requested and sorted(requested)==sorted(new_selection['case_ids'])
                    assert all(rows['source_sha256']==source_rows[rows['case_id']]['source_sha256'] for rows in data['rows'] if rows['case_id'] in requested)
                else:assert requested is None
                assert len(data['rows'])==len(expected)
                assert len({row['case_id'] for row in data['rows']})==len(expected)
                for row in data['rows']:
                    key=row['case_id'];identity=expected[key]
                    assert all(row[k]==v for k,v in identity.items())
                    if row['domain']!=domain or int(key,16)%4!=shard:continue
                    if requested and key not in requested:
                        if row['status']=='unqualified':continue
                        assert not row.get('qualification_started_unix') and row['status']=='excluded_before_model_scoring'
                        if key in outcomes:
                            assert outcomes[key]['exclusion_reasons']==row['exclusion_reasons'];continue
                    assert key not in outcomes
                    if row['status']=='unqualified':missing.append(key);continue
                    assert row['model_api_calls']==row['api_tokens']==0
                    assert row['status'] in ('qualified_single_container_offline','excluded_before_model_scoring')
                    public={**identity,'status':row['status'],'evidence_run_id':r.name,'evidence_archive_sha256':proof['archive_sha256']}
                    if prior:public['prior_failed_attempt']=prior
                    if row.get('source_sha256'):public['source_sha256']=row['source_sha256']
                    if row.get('qualification_started_unix'):
                        assert row.get('qualification_finished_unix')
                        public['runtime_attempted']=True
                    else:public['runtime_attempted']=False
                    if row.get('image_cache'):public['image_cache']=row['image_cache']
                    if row.get('official_grader_result'):public['official_grader_result']=row['official_grader_result']
                    if row['status']=='qualified_single_container_offline':
                        result=row['official_grader_result'];cache=row['image_cache']
                        assert result['passed'] and result['determinate_official_grader_observed']
                        assert [c['name'] for c in result['controls']]==['baseline','reference1','reference2']
                        assert [c['verdict'] for c in result['controls']]==[0,1,1]
                        if domain=='swe':assert result['native_interactive_environment_probe']['git_commit_count_one_and_no_remotes']
                        else:assert result['source_tree_unchanged']
                        if cache.get('reused_independently_cli_verified_source_archive'):
                            assert cache['remote_whole_source_sha_checked_before_load'] and cache['remote_imported_configuration_id_verified'] and cache['no_format_conversion']
                        else:
                            cli=read(r/('image-cli-'+key+'.json'))
                            assert cli['outer_sha256']==cache['sha256'] and cli['oss_cli_full_readback_verified'] and cache['image_id'] in cli['image_config_ids'] and (cli.get('all_image_blob_sha256_verified') or cli.get('all_oci_blob_sha256_verified'))
                    else:
                        assert row.get('exclusion_reasons')
                        public['exclusion_reasons']=row['exclusion_reasons']
                        public['exclusion_kind']='runtime_technical_or_control_failure' if public['runtime_attempted'] else 'static_capability_exclusion'
                        public['counts_as_model_failure']=False
                    outcomes[key]=public
    recovered=set()
    for r in sorted(WORK.glob('verse-phase2a-source-recovery-*')):
        if not (r/'task.json').exists():continue
        if not (r/'cli_verified_receipt.json').exists():missing.append(r.name);continue
        proof=archive(r);evidence.append(proof);data=read(r/'verified_metadata/compatibility_matrix.json')
        requested=data['requested_case_ids'];planned=read(r/'plan.json')['source_manifest']['compatibility_selection']['case_ids']
        assert isinstance(requested,list) and requested and len(requested)==len(set(requested)) and sorted(requested)==sorted(planned)
        assert data['scope']=='all' and data['partition']=={'domain':'swe','shard':0,'shards':1}
        lookup={row['case_id']:row for row in data['rows']};assert set(lookup)==set(expected)
        if any(key not in outcomes for key in requested):
            missing.append(r.name+':original_full_archive_consistency_gate_pending');continue
        for key in requested:
            assert key not in recovered and key in outcomes
            prior=outcomes[key];row=lookup[key];assert prior['domain']==row['domain']=='swe'
            assert all(row[k]==v for k,v in expected[key].items())
            assert prior['status']=='excluded_before_model_scoring' and 'official_grader_result' not in prior
            assert any(reason.startswith(('Public source unavailable:','Verified public source image unavailable','public_task_image_pull_failed')) for reason in prior['exclusion_reasons']),'Only pre-model source acquisition failures can receive this recovery'
            assert row['source_sha256']==prior['source_sha256'] and row['model_api_calls']==row['api_tokens']==0
            assert row.get('qualification_started_unix') and row.get('qualification_finished_unix')
            public={**expected[key],'source_sha256':row['source_sha256'],'status':row['status'],'runtime_attempted':True,'evidence_run_id':r.name,'evidence_archive_sha256':proof['archive_sha256'],'prior_pre_model_source_failure':{k:prior[k] for k in ['evidence_run_id','evidence_archive_sha256','exclusion_reasons']}}
            if row.get('image_cache'):public['image_cache']=row['image_cache']
            if row.get('official_grader_result'):public['official_grader_result']=row['official_grader_result']
            if row['status']=='qualified_single_container_offline':
                result=row['official_grader_result'];cache=row['image_cache']
                assert result['passed'] and result['determinate_official_grader_observed'] and [x['name'] for x in result['controls']]==['baseline','reference1','reference2'] and [x['verdict'] for x in result['controls']]==[0,1,1]
                assert result['native_interactive_environment_probe']['git_commit_count_one_and_no_remotes']
                assert cache['reused_independently_cli_verified_source_archive'] and cache['remote_whole_source_sha_checked_before_load'] and cache['remote_imported_configuration_id_verified'] and cache['no_format_conversion']
            else:
                assert row['status']=='excluded_before_model_scoring' and row.get('exclusion_reasons')
                public.update(exclusion_reasons=row['exclusion_reasons'],exclusion_kind='runtime_technical_or_control_failure',counts_as_model_failure=False)
            outcomes[key]=public;recovered.add(key)
    rows=sorted(outcomes.values(),key=lambda x:(x['domain'],x['role'],x['instance_id']))
    summary={'fixed_original_pool':len(expected),'covered':len(rows),'unresolved':len(expected)-len(rows),'qualified':sum(x['status']=='qualified_single_container_offline' for x in rows),'excluded':sum(x['status']=='excluded_before_model_scoring' for x in rows),'bounded_source_recovery_cases':len(recovered),'full_coverage':len(rows)==len(expected) and not missing,'by_domain':{},'missing_evidence':missing,'model_api_calls':0,'api_tokens':0}
    for domain in ('swe','tb'):
        subset=[x for x in rows if x['domain']==domain]
        summary['by_domain'][domain]={'covered':len(subset),'qualified':sum(x['status']=='qualified_single_container_offline' for x in subset),'excluded':sum(x['status']=='excluded_before_model_scoring' for x in subset),'static_excluded':sum(x.get('exclusion_kind')=='static_capability_exclusion' for x in subset)}
        summary['by_domain'][domain]['by_role']={role:{'covered':sum(x['role']==role for x in subset),'qualified':sum(x['role']==role and x['status']=='qualified_single_container_offline' for x in subset),'excluded':sum(x['role']==role and x['status']=='excluded_before_model_scoring' for x in subset)} for role in ('train','val')}
    result={'schema':'verse-offline-compatibility-freeze/v1','upstream_commit':'d8ff0adab0cf82e13d7878f84ff84f823cb2f6c9','summary':summary,'outcomes_canonical_sha256':sha(rows),'rows':rows,'archive_evidence':evidence,'evaluator_only_visibility':True,'optimizer_mount_forbidden':True,'includes_original_sealed_test_ids':False,'selection_uses_model_scores':False,'exclusions_are_not_model_scores':True}
    (WORK/'qualification_aggregate_progress.json').write_text(json.dumps(result,indent=2,ensure_ascii=False)+'\n')
    if args.write_final:
        assert summary['full_coverage'],'Missing verified outcomes; refuse final freeze'
        assert all(summary['by_domain'][d]['qualified']>0 for d in ('swe','tb'))
        for name,value in [('compatibility_freeze.json',result),('qualified_tasks.json',[x for x in rows if x['status']=='qualified_single_container_offline']),('excluded_tasks.json',[x for x in rows if x['status']=='excluded_before_model_scoring'])]:
            target=PUBLIC/name;assert not target.exists(),'Final freeze is immutable; review a new named version instead'
            target.write_text(json.dumps(value,indent=2,ensure_ascii=False)+'\n')
    print(json.dumps(summary,ensure_ascii=False))


if __name__=='__main__':main()
