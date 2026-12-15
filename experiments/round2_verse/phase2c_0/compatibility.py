"""Evaluate one shard with original SWE 0/1/1 controls and verified OSS images."""
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile

from phase2b_rev8_resume.task_cache import ImageCache, restore_members
from worker import read, write


def reason_for(result):
    if result['passed']:
        return None
    detail = result.get('exclusion_reason', '')
    reasons = {
        'official_reference_or_baseline_controls_not_discriminative': 'official_controls_not_0_1_1',
        'missing_official_swe_fields': 'official_required_fields_missing',
        'missing_official_test_nodes': 'official_test_nodes_missing',
        'missing_official_reference_patch': 'official_reference_patch_missing',
        'official_test_patch_failed': 'official_test_patch_incompatible',
        'no_parsed_official_tests_or_required_parser_missing': 'official_tests_unparseable',
    }
    return reasons.get(detail, 'trusted_runtime_or_grader_error')


def load_readback(images, identity, payload):
    """Use the CLI-verified archive as input to the inherited checked loader."""
    locations = images.private['image_get']
    original = locations[identity]
    locations[identity] = payload.as_uri()
    try:
        return images.load(identity)
    finally:
        locations[identity] = original


def run(root, output, cfg, progress):
    cases = read(root/'private-shard.json')
    assert len(cases) == len({case['case_id'] for case in cases})
    assert all(case['pool']=='id_test110' for case in cases)
    source = cfg['records']
    name = 'output/id110_records.private.json'
    records = json.loads(restore_members(source['get'], source, {name:source['member']})[name])
    usable = {case['case_id']:case for case in cases if case['image_status'] in ('verified','uploaded')}
    images = ImageCache(root, cfg, {'cases':usable})
    from readback import fetch, install, verify_oci
    cli = install(root,cfg['oss_tool']) if 'oss_tool' in cfg else None
    results = []
    for case in cases:
        identity = case['case_id']
        progress(step='prepare_case', completed_cases=len(results), total_cases=len(cases))
        if identity not in usable:
            result = {'case_id':identity, 'language':case['language'],'controls':[],
                      'qualified':False, 'reason':case['source_reason'],
                      'status':case['image_status'], 'model_api_calls':0, 'api_tokens':0}
            results.append(result)
            write(output/'id110_compat_rows.private.json',results)
            continue
        folder = output/'cases'/identity
        folder.mkdir(parents=True)
        record = records[case['instance_id']]
        record_bytes = json.dumps(record,ensure_ascii=False).encode()
        whole_image_verified = case['image_status'] == 'verified'
        try:
            if not whole_image_verified:
                assert cli is not None
                progress(step='verify_image_readback')
                with tempfile.TemporaryDirectory(prefix='readback-',dir=root) as temporary:
                    payload = fetch(cli,cfg['image_get'][identity],Path(temporary))
                    try:
                        proof = verify_oci(payload,case['image_cache'])
                    except AssertionError as error:
                        raise ValueError('OSS CLI image digest or OCI descriptor mismatch') from error
                    proof['podman_input_source'] = 'same_oss_cli_readback_file'
                    write(folder/'image_cli_readback.json',proof)
                    whole_image_verified = True
                    progress(step='load_verified_image')
                    image = load_readback(images,identity,payload)
            else:
                progress(step='load_verified_image')
                image = images.load(identity)
            with tempfile.TemporaryDirectory(prefix='record-',dir=root) as temporary:
                file = Path(temporary)/'record.json'
                file.write_bytes(record_bytes)
                file.chmod(0o600)
                spec = Path(temporary)/'case.json'
                write(spec, {
                    'case_id':identity,'domain':'swe','role':'compatibility_only','instance_id':case['instance_id'],
                    'image_id':image, 'staging':str(folder/'grader'),'engine_config':str(root/'engine-config.json'),
                    'source_sha256':hashlib.sha256(record_bytes).hexdigest(),'record_file':str(file),
                })
                progress(step='official_controls')
                with (folder/'driver.private.log').open('w') as log:
                    env = {**os.environ,'PYTHONPATH':str(root)+':'+str(root/'patched')}
                    subprocess.run([sys.executable,'-B',str(root/'compat_case.py'),'--case',str(spec)],
                                   env=env,check=True,stdout=log,stderr=log,timeout=5650)
            actual = read(folder/'grader/case_result.json')
            verdicts = [trial['verdict'] for trial in actual['controls']]
            assert actual['model_api_calls'] == actual['api_tokens'] == 0
            reason = reason_for(actual)
            assert actual['passed'] == (verdicts == [0,1,1])
            status = 'qualified' if not reason else 'unresolved' if reason == 'trusted_runtime_or_grader_error' else 'excluded'
            result = {'case_id':identity,'language':case['language'],'status':status,'qualified':actual['passed'],
                      'controls':verdicts,'reason':reason,'wall_seconds':actual['wall_seconds'],
                      'model_api_calls':0,'api_tokens':0}
        except (OSError, subprocess.SubprocessError, RuntimeError, ValueError) as error:
            result = {'case_id':identity,'language':case['language'],'status':'unresolved','qualified':False,
                      'controls':[],'reason':'trusted_worker_' + type(error).__name__,'model_api_calls':0,'api_tokens':0}
        finally:
            images.release()
        result['image_cli_full_readback_verified'] = whole_image_verified
        results.append(result)
        write(output/'id110_compat_rows.private.json',results)
    if cli is not None:
        cli.unlink()
    progress(step='compatibility_finished', completed_cases=len(results), total_cases=len(cases))
