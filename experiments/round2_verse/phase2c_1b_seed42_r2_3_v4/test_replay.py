"""Static positives/negatives and byte-for-byte host replay without candidate execution."""
import gzip,io,tarfile,os
from pathlib import Path
import pytest
from isolation import DENIED,audit_text
from phase2b_rev8_resume import rev12_actor as actor, g_loader, codec
from phase2b_rev8_resume.rev12_coordinator import Coordinator,audit_harness
from types import SimpleNamespace
from contract import *

def test_audit():
    for text in ['Conversely, compare the data.', 'CONVERSELY', '（conversely）','Conversely.']:
        assert not audit_text('notes.md',text)
    for text in [*DENIED,'converse','client.Converse()', 'ConverseStream','converse_stream',
                 'invoke_converse','client.conversely()', 'Conversely, client.converse()', 'Conversely /tests',
                 'Conversely, use bedrock', 'Conversely, use https://example.invalid']:
        assert audit_text('notes.md',text)
    assert audit_text('teacher_code/hooks.py','# Conversely')
    assert audit_text('notes.md','Conversely hidden',banned_task_ids=['hidden'])

def test_actual_failure_variants(tmp_path):
    raw=Path(os.environ['PRIOR_WORKER']).read_bytes()
    with tarfile.open(fileobj=io.BytesIO(gzip.decompress(raw))) as t:
        name,=[n for n in t.getnames() if n.startswith('output/e/r3-') and n.endswith('optimizer/output/actor_result.json')]
        turns=json.load(t.extractfile(name))['records']
    def apply(edits):
        for f,text in edits.items():
            assert f in actor.HARNESS
            p=tmp_path/f
            p.parent.mkdir(exist_ok=True)
            p.write_text(text)
        assert not audit_harness(tmp_path)
    def edits(i):
        return {c['input']['path']:c['input']['content'] for c in turns[i-1]['response']['content'] if c.get('name')=='write_executor_file'}
    apply(edits(2))
    apply(edits(6))
    assert 'Conversely' in (tmp_path/'memory.md').read_text()
    apply(next(c['input']['edits'] for c in turns[6]['response']['content'] if c.get('name')=='training_fix_probe'))
    apply(edits(6))
    apply(edits(11))

def play(co,ep,broker,monkeypatch):
    replay=broker.replay
    cap=broker.issue('optimizer')
    system=json.loads(replay.wire[0][0])['messages'][0]['content']
    # Use the archived post-hook system text. No model-generated hooks run locally.
    monkeypatch.setattr(g_loader,'load',lambda *a:SimpleNamespace(system_prompt=lambda _:system))
    def target(args,asset=False):
        assert not asset and args['path'] in actor.HARNESS
        return co.proposal/args['path']
    monkeypatch.setattr(actor,'_file',target)
    class Boundary(BaseException):pass
    def model(alias,body):
        assert not replay.live
        native=codec.encode('optimizer',alias,body)
        return codec.decode(broker.send(cap,native),body['tools'])
    def rpc(tool,args):
        try:return Coordinator._tool(co,'optimizer',tool,args,ep)
        except Exception as err:raise AssertionError('replay rejected') from err
    def pending(tool,args,harness,execute):
        assert tool=='training_fix_probe' and not audit_harness(harness)
        assert broker.budget.summary()['model_api_calls']==1493 and broker.real_provider_calls==0
        raise Boundary
    monkeypatch.setattr(actor,'request_messages',model)
    monkeypatch.setattr(actor,'rpc',rpc)
    monkeypatch.setattr(replay,'original',pending)
    ep['expected_g_tree_sha256']='offline'
    mask=os.umask(0o022)
    try:
        with pytest.raises(Boundary):actor.optimizer_loop(ep,'optimizer')
    finally:os.umask(mask)
