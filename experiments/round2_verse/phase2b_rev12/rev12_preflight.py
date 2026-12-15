"""Statically verify the effective timeout and credential-order boundaries."""
import ast
from pathlib import Path


def timeout_contract(package):
    package = Path(package)
    coordinator = ast.parse((package / 'rev12_coordinator.py').read_bytes())
    round_method = next(node for node in ast.walk(coordinator)
                        if isinstance(node, ast.FunctionDef) and node.name == 'run_round')
    actual_limits = {}
    for node in ast.walk(round_method):
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == '_actor':
            role = ast.literal_eval(node.args[0])
            episode = node.args[1]
            fields = dict(zip((ast.literal_eval(k) for k in episode.keys), episode.values))
            actual_limits[role] = ast.literal_eval(fields['wall_seconds'])
    assert actual_limits == {'optimizer': 14400, 'outer_meta': 3600}
    actor = ast.parse((package / 'rev12_actor.py').read_bytes())
    rpc = next(node for node in actor.body if isinstance(node, ast.FunctionDef) and node.name == 'rpc')
    writes = [node for node in ast.walk(rpc) if isinstance(node, ast.Assign)
              and any(isinstance(t, ast.Attribute) and t.attr == 'timeout' for t in node.targets)]
    assert len(writes) == 1 and ast.literal_eval(writes[0].value) == 10800
    condition = next(node for node in rpc.body if isinstance(node, ast.If))
    assert condition.body == writes and not condition.orelse
    assert ast.unparse(condition.test) == "tool == 'validation_aggregate'"
    request = next(node for node in ast.walk(rpc) if isinstance(node, ast.Attribute) and node.attr == 'request')
    assert writes[0].lineno < request.lineno
    coordinator_source = (package / 'rev12_coordinator.py').read_text()
    backend_source = (package / 'experiment_backend.py').read_text()
    assert "episode.get('wall_seconds',1800)" in coordinator_source and "'wall_seconds':3300" in backend_source
    return {**actual_limits, 'validation_aggregate_RPC_seconds': 10800,
            'executor_swe_seconds': 3300, 'executor_imo_seconds': 1800, 'only_targeted_RPC_changed': True}


def paid_lifecycle(source):
    main = next(node for node in ast.parse(source).body
                if isinstance(node, ast.FunctionDef) and node.name == 'main')
    original = next(node for node in main.body if isinstance(node, ast.Assign)
                    and any(getattr(target, 'id', None) == 'original_rows' for target in node.targets))
    block = next(node for node in main.body if isinstance(node, ast.Try) and node.finalbody)
    assert original.value.value is None and original.lineno < block.lineno

    def position(snippet):
        return next(i for i, node in enumerate(block.body) if snippet in ast.get_source_segment(source, node))

    assert position('budget = Rev12Epoch(') + 1 == position('dispatch_smoother = DispatchSmoother(1.0)')
    assert position('dispatch_smoother = DispatchSmoother(1.0)') + 1 == position('original_rows = budget.db.execute(')
    assert position('original_rows = budget.db.execute(') < position('private_key, public_key = keypair()')
    guard = next(node for node in ast.walk(block)
                 if isinstance(node, ast.If) and ast.unparse(node.test) == 'original_rows is not None')
    assert 'historical_ledger_rows_unchanged.json' in ast.get_source_segment(source, guard)
    return {'initial_none': True, 'snapshot_before_keypair': True, 'finally_guard': True}
