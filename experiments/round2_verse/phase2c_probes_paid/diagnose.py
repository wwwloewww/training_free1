"""Reconstruct packet order and byte differences from verified private evidence only."""
import io
import json
import tarfile

from .collect import REPORTS, digest, full_read, members
from .history import PUBLIC, RUN, read, write


def main():
    proof=read(RUN/'cli_verified_receipt.json')
    _,raw=full_read(proof,True)
    assert members(raw,proof)==proof['members']
    coaches=read(PUBLIC/REPORTS[0])
    swe=read(PUBLIC/REPORTS[2])
    with tarfile.open(fileobj=io.BytesIO(raw)) as t:
        def item(name):
            return json.load(t.extractfile('output/'+name))
        events=item('ledger_export.private.json')['events']
        spec=read(RUN/'bundle/cell3b_spec.json')
        for entry in coaches:
            for dialog in entry['dialogs']:
                role=dialog['role']
                rows=[r for r in events if r['stage']=='2C-P1' and r['model']==entry['model'] and r['role']==role]
                packets=[]
                differences=[]
                for row in rows:
                    obj=item('provider-responses/'+row['request_id']+'.json')
                    prompt=json.loads(obj['request']['messages'][1]['content'])
                    expected=prompt['content'].encode()
                    assert expected.endswith(b'\n')
                    calls=obj['response']['choices'][0]['message']['tool_calls']
                    names=[c['function']['name'] for c in calls]
                    assert set(names)<=set(spec['allowed_contract'][role])
                    packets.append(names)
                    for call in calls:
                        if call['function']['name'] in ('write_asset','write_executor_file'):
                            actual=json.loads(call['function']['arguments'])['content'].encode()
                            differences.append('exact' if actual==expected else 'missing_final_LF'
                                               if actual==expected[:-1] else 'other')
                assert dialog.get('packets',packets)==packets
                dialog.update(packets=packets,expected_packets=prompt['packets'],native_write_comparison=differences,
                              packet_sequence_exact=packets==prompt['packets'])
                assert dialog['file_bytes_exact']==(differences==['exact'])
                if dialog['error_type']=='PermissionError' and len(packets)==4 and packets!=prompt['packets']:
                    dialog['diagnostic']='four_packet_limit_without_submission'
        sandbox=item('sandbox.private.json')
        experiments=list(sandbox['created'])
        assert len(experiments)==11
        for i,row in enumerate(swe['synthetic_dialogs'],1):
            last=sandbox['observations'][experiments[i]]
            actor=item(f's/actors/{i:04d}-executor/output/actor_result.json')
            row.update(last_startup_state=last['state'], alive_at_last_startup_check=last['isAlive'],
                       pull_status=last['pull_status'], pull_rate_limit_signal=last['pull_rate_limited'])
            if row['calls_in_episode']==0:
                assert actor['status']=='stopped' and last['state']=='pending' and not last['isAlive']
                row.update(failure_scope='sandbox_startup_before_provider', model_failure=False,
                           underlying_cause='unconfirmed')
        swe['source_gate']='not_admitted' if swe['tool_closure_rate']<.9 else 'check_unknown_requests'
        swe['provider_free_startup_failures']=sum(r['calls_in_episode']==0 for r in swe['synthetic_dialogs'])
        assert swe['provider_free_startup_failures']==2 and swe['tool_closure_rate']==.8 and not swe['source_cases']
    write(PUBLIC/REPORTS[0],coaches)
    write(PUBLIC/REPORTS[2],swe)


if __name__=='__main__':
    main()
