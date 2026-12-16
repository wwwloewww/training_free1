"""Offline reconstruction of the first P0 repair attempt, using only synthetic data."""

from hashlib import sha256
import json
from pathlib import Path
import shutil
import tempfile

from dry_run import clean_h0, swe_provider, tools_for
from isolation import tree_manifest
from phase2b_rev8_resume.codec import decode, encode
from phase2b_rev8_resume.rev12_coordinator import audit_harness
from verse.workspace import HarnessWorkspace7


def reconstruct(events):
    assert len(events) == 6
    tools = tools_for('optimizer')
    messages = [{'role': 'user', 'content': json.dumps({'round': 1})}]
    with tempfile.TemporaryDirectory() as directory:
        seed = Path(directory) / 'seed'
        HarnessWorkspace7(str(seed)).init_blank('blank')
        legacy = shutil.copytree(seed, Path(directory) / 'legacy')
        clean = clean_h0(seed, tree_manifest(seed), Path(directory) / 'clean')
        for step, event in enumerate(events):
            body = encode('optimizer', 'coach_qwen', {
                'system': 'FIXTURE_INNER: Use the provided scoped tools.', 'messages': messages,
                'tools': tools, 'max_tokens': 32768, 'temperature': 0, 'thinking': {'type': 'enabled'},
            })
            assert sha256(json.dumps(body, sort_keys=True).encode()).hexdigest() == event['request_sha256']
            try:
                response = decode(swe_provider({**body, 'model': 'qwen4-max'}), tools)
            except RuntimeError as error:
                assert step == 5 and event['error_type'] == 'RuntimeError'
                assert str(error) == 'Unexpected fixture step; never retry'
                return {'matched_request_hashes': step + 1, 'legacy_git_only_rejection': True,
                        'clean_candidate_issues': 0, 'synthetic_step_overflow': step + 1}
            call, = response['content']
            messages.append({'role': 'assistant', 'content': response['content'],
                             'reasoning_content': response['reasoning_content']})
            if step == 0:
                assert call['name'] == 'write_executor_file' and call['input']['path'] == 'workflow.md'
                data = call['input']['content'].encode()
                for path in (legacy, clean):
                    (path / 'workflow.md').write_bytes(data)
                assert tree_manifest(legacy) == tree_manifest(clean)
                issues = audit_harness(legacy)
                assert issues and all(i['path'].startswith('.git/') for i in issues)
                assert not audit_harness(clean)
                result = {'written_bytes': len(data)}
            else:
                # The frozen actor converts rejected RPCs into these tool results.
                result = {'error_type': 'RuntimeError'}
            messages.append({'role': 'user', 'content': [{'type': 'tool_result', 'tool_use_id': call['id'],
                                                          'content': json.dumps(result), 'is_error': step != 0}]})
    raise AssertionError('Unexpected failure sequence')
