"""Build ID110 aggregates and a reproducible, disjoint split proposal."""
from collections import Counter, defaultdict
import hashlib
import json

from .common import PUBLIC, ROOT, SOURCE_RUN, WORK, read, sha, write
from .cutoff import CUTOFF
from .prepare import pool

SEED = 'Phase2C-Cell1-draft-v1'


def private_verified(run, name):
    path = run/'verified_metadata'/name
    index = read(run/'verified_archive_member_sha256.json')
    assert sha(path) == index['output/'+name]['sha256']
    return read(path)


def split_proposal(rows, verified, expected, transfer_excluded):
    phase2a = ROOT/'results/round2_verse/phase2a_preflight/compatibility_freeze.json'
    fixed = read(phase2a)['rows']
    source = {name:{row['instance_id'] for row in fixed if row['domain']=='swe' and row['role']==name
                     and row['status']=='qualified_single_container_offline'} for name in ('train','val')}
    assert len(source['train']) == 73 and len(source['val']) == 37 and not source['train'] & source['val']
    all_old_swe = {row['instance_id'] for row in fixed if row['domain']=='swe'}
    all_new_ids = {row['instance_id'] for row in rows}
    assert not all_old_swe & all_new_ids
    old = read(ROOT/'work/round2_verse/phase2b/extended_pool_source.json')
    ood = {row['instance_id'] for row in old['cases'] if row['pool']=='ood_0726'}
    assert len(ood) == 107 and not all_new_ids & ood
    qualified = {outcome['case_id'] for outcome in verified if outcome['status']=='qualified'}
    by_lang = defaultdict(list)
    for row in rows:
        if row['case_id'] in qualified:
            by_lang[row['language']].append(row['instance_id'])
    targets = {key:[] for key in ('train','val','eval')}
    for language, subset in sorted(by_lang.items()):
        values = sorted(subset,key=lambda value:hashlib.sha256((SEED+'|'+language+'|'+value).encode()).hexdigest())
        train_end = len(values)//2
        val_end = train_end+len(values)//5
        for key, group in (('train',values[:train_end]),('val',values[train_end:val_end]),('eval',values[val_end:])):
            targets[key].extend(group)
    partitions = {'source_train':sorted(source['train']),'source_val':sorted(source['val']),
                  **{'cell1_target_'+key:sorted(value) for key,value in targets.items()}}
    all_partitions = [item for values in partitions.values() for item in values]
    assert len(all_partitions)==len(set(all_partitions))
    assert len(qualified) == len(set().union(*map(set,targets.values())))
    full = {outcome['case_id'] for outcome in verified} == expected and not any(
        outcome['status']=='unresolved' for outcome in verified)
    secret = {'schema':'phase2c-split-proposal/v1','partitions':partitions,'seed_phrase':SEED,
              'complete_pool':full and not transfer_excluded,'complete_available_pool':full,
              'draft_only':True, 'heldout_mount_policy':'Separate trusted grader input; no actor mount or optimizer visibility.'}
    private = WORK/'split.private.json'
    private.touch(mode=0o600,exist_ok=True)
    write(private,secret)
    write(PUBLIC/'phase2c_split_proposal.json', {
        'status':('draft_complete_with_transfer_exclusions' if transfer_excluded else 'draft_complete')
                 if full else 'provisional_incomplete',
        'source_swe':{'train':73,'val':37}, 'cell1_target':{role:len(group) for role,group in targets.items()},
        'domain':'SWE-Python ID test110','partition_algorithm':'Within each language, sort by SHA-256 of frozen seed, language, and official ID. Assign floor(50%) to train, floor(20%) to validation, and the rest to isolated evaluation.',
        'zero_overlap_check':'Require uniqueness within each partition, pairwise disjointness by official instance ID, and no overlap with any original Phase 2A SWE record or deferred OOD pool.',
        'zero_overlap_verified':True,'source_freeze_sha256':sha(phase2a),'private_split_sha256':sha(private),
        'compatibility_eligibility':'Official single-container 0/1/1 only. No model scores inform partitioning.',
        'evaluation_vault_design':{
            'store':'Separate private read-only object and grader-only mount for each held-out partition.',
            'actor_or_optimizer_access':False,
            'draft_partition_usable_for_execution':False,
        },
        'actual_evaluation_authorized':False,'model_api_calls':0,'api_tokens':0,
        'extension_cases_source_transfer_excluded':len(transfer_excluded),
    })


def aggregate():
    rows = pool()
    identifiers = {row['case_id'] for row in rows}
    cutoff = read(CUTOFF) if CUTOFF.exists() else None
    expected_tested = set(cutoff['available']) if cutoff else identifiers
    transfer_exclusions = cutoff['excluded'] if cutoff else {}
    assert expected_tested.isdisjoint(transfer_exclusions)
    assert expected_tested | transfer_exclusions.keys() == identifiers
    assignments = read(WORK/'id110_assignments.private.json')
    verified = []
    archives = []
    for run in sorted(WORK.glob('verse-phase2c0-id110-s??-v1')):
        if not (run/'cli_verified_receipt.json').is_file():
            continue
        receipt = read(run/'cli_verified_receipt.json')
        assert receipt['oss_cli_full_readback_verified'] and receipt['all_member_sha256_verified']
        meta = run/'verified_metadata/id110_compat_rows.private.json'
        if not meta.exists():
            continue
        outcomes = private_verified(run,'id110_compat_rows.private.json')
        expected = set(assignments[run.name])
        platform = read(run/'platform-check.json')
        state = read(run/'latest-status.json')
        assert state['artifact']['sha256'] == receipt['sha256']
        assert state['terminal'] and state['model_key_read'] is False
        if platform['status'] == 'SUCCESS':
            assert len(outcomes) == len(expected) and {row['case_id'] for row in outcomes} == expected
        else:
            assert {row['case_id'] for row in outcomes} <= expected
            outcomes = [{**row,'status':'unresolved','qualified':False,'reason':'shard_platform_failed'}
                        for row in outcomes]
        verified.extend(outcomes)
        archives.append({'run':run.name,'archive_sha256':receipt['sha256'],'covered':len(outcomes)})
    observed = [row['case_id'] for row in verified]
    assert len(observed)==len(set(observed)) and set(observed)<=expected_tested
    assert all(row['model_api_calls']==row['api_tokens']==0 for row in verified)
    assert all(row['status'] in ('qualified','excluded','unresolved') for row in verified)
    assert all(row['qualified'] == (row['status']=='qualified') for row in verified)
    assert all(row['controls']==[0,1,1] for row in verified if row['status']=='qualified')
    assert all(row['image_cli_full_readback_verified'] for row in verified if row['status']=='qualified')
    status = Counter(row['status'] for row in verified)
    categories = Counter(row['reason'] for row in verified if row['status']=='excluded')
    unresolved = Counter(row['reason'] for row in verified if row['status']=='unresolved')
    path = WORK/'id110_compatibility.private.json'
    path.touch(mode=0o600,exist_ok=True)
    write(path, {'coverage':verified,'worker_archives':archives,
                 'source_transfer_exclusions':transfer_exclusions})
    complete = set(observed)==expected_tested and not status['unresolved']
    write(PUBLIC/'swe_id110_compat.json', {
        'status':('complete_with_transfer_exclusions' if transfer_exclusions else 'complete')
                 if complete else 'incomplete',
        'total':110,'covered':len(verified),'qualified':status['qualified'],'excluded':status['excluded'],
        'unresolved': status['unresolved'],'not_run':110-len(verified),'exclusion_categories':dict(categories),
        'available_for_official_controls':len(expected_tested),'source_transfer_excluded':len(transfer_exclusions),
        'source_transfer_exclusion_categories':dict(Counter(row['last_receipt_reason']
                                                             for row in transfer_exclusions.values())),
        'accounted_for':len(observed)+len(transfer_exclusions),'all_110_tested':len(observed)==110,
        'unresolved_categories':dict(unresolved),'private_compatibility_list_sha256':sha(path),
        'verified_private_worker_archives':archives,'ood_prefetch_count':0,'model_api_calls':0,'api_tokens':0,
        'oss_cli_image_readbacks_verified':sum(row.get('image_cli_full_readback_verified',False) for row in verified),
    })
    split_proposal(rows, verified, expected_tested, transfer_exclusions)


if __name__ == '__main__':
    aggregate()
