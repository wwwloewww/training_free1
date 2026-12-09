"""Unactivated Step 2A proposals and pure policy helpers. No runner or API client.

Historical Stage 1A/B code and records are not modified by this module.
All executable checks use synthetic local fixtures, never evolved actors.
"""
from functools import wraps
import hashlib
import json
from pathlib import Path, PurePosixPath
import re
from .edit_policy import editable, PROTECTED_FILES, PROTECTED_ROOTS

COACH_TOOL_LIMIT = 80
COACH_HTTP_LIMIT = 85
SOLVER_HTTP_LIMIT = 8
HARD_TOKEN_BUDGET = 80_000_000
COACH_WALL_SECONDS = 5400
QUESTION_WALL_SECONDS = 6000
SDK_RETRIES = 0
S0_SHA256 = 'b84b4ba639e468fa2b69a423f2849665ab190bb366699d4ebe6312cbfa749d73'
SPLIT_SHA256 = '802f91c858f2d5686dd9d2d696182d6d4ba228cc67d77660da4164d84c091d62'
LEGACY_MODELS = frozenset({'gpt-4o', 'gpt-4o-mini', 'o3', 'o3-mini', 'o4-mini',
                            'gpt-5', 'gpt-5-mini', 'gpt-5.2'})
ALIASES = {'coach_meta': 'coach_qwen', 'solver_task': 'solver_qwen'}
EXTRA_PROTECTED = {'step2a_proposals.py', 'policy_audit.py', 'test_runner.py'}

I0_AWARE_TEMPLATE = (
    'Modify any permitted component of the codebase at `{repo_path}` to improve '
    'current task-solving performance and the efficiency of subsequent improvement iterations.\n'
    'Evaluation history available to this run is located at `{eval_path}`.\n'
    'Remaining improvement iterations: {iterations_left}.\n'
    "Follow the runtime's edit and data-access permissions."
)


def aware_instruction(repo_path, eval_path, iterations_left=None):
    """Testable trusted formatter; the proposed actor is inspected as AST only."""
    return I0_AWARE_TEMPLATE.format(repo_path=repo_path, eval_path=eval_path,
                                    iterations_left=iterations_left)


def classify_model(requested, bound_role):
    """Reconstruct the FIRST historical gateway model check, before any RPC."""
    alias = ALIASES[bound_role]
    if not isinstance(requested, str):
        return 'unmapped_model'
    if requested == alias or requested in LEGACY_MODELS:
        return 'accepted_current_role_or_existing_legacy'
    bare = requested.removeprefix('openai/') if isinstance(requested, str) else None
    if bare == alias:
        return 'same_role_openai_prefix'
    if bare in ALIASES.values():
        return 'cross_role_alias'
    if bare in LEGACY_MODELS:
        return 'existing_legacy_openai_prefix'
    return 'unmapped_model'


def proposed_model(requested, bound_role, *, same_role_prefix=False, legacy_prefix=False):
    """Opt-in review proposals only. Never infer or change a trusted role."""
    kind = classify_model(requested, bound_role)
    if kind == 'accepted_current_role_or_existing_legacy':
        return requested
    if same_role_prefix and kind == 'same_role_openai_prefix':
        return ALIASES[bound_role]
    if legacy_prefix and kind == 'existing_legacy_openai_prefix':
        return requested.removeprefix('openai/')
    raise ValueError('model_outside_frozen_role')


def rejection_summary(body, bound_role, reason):
    """Suggested redacted audit schema; never persist prompts or credentials."""
    safe = body.get('model') if isinstance(body, dict) else None
    return {'reason': reason, 'field': 'model', 'trusted_role': bound_role,
            'requested_model': safe if isinstance(safe, str) and len(safe) < 160 else None,
            'request_sha256': hashlib.sha256(json.dumps(body, sort_keys=True).encode()).hexdigest()}


def editable_v2(name, arm='I_0'):
    """Allow actor-owned test roots only; all trusted surfaces remain immutable."""
    if not isinstance(name, str) or not re.fullmatch(r'[A-Za-z0-9_./-]+', name):
        return False
    path = PurePosixPath(name)
    if path.is_absolute() or any(p in ('', '.', '..') or p.startswith('.') for p in name.split('/')):
        return False
    if path.parts[0] in ('agent_tests', 'tests'):
        if arm not in ('I_0', 'I_textbook'):
            raise ValueError('Unknown arm')
        if len(path.parts) < 2 or any(p in PROTECTED_ROOTS for p in path.parts[1:]):
            return False
        if path.name in PROTECTED_FILES | EXTRA_PROTECTED:
            return False
        return path.suffix in ('.py', '.json', '.md', '.txt', '.sh', '.yaml', '.yml')
    if path.name in EXTRA_PROTECTED:
        return False
    return editable(name, arm)


def coach_default_wrapper(function):
    """Trusted COACH process only; do not alter shared S0 bytes or solver imports.

    Install on agent.llm_withtools.chat_with_agent BEFORE importing meta_agent.
    Host counters remain authoritative even if an evolved controller overrides it.
    """
    @wraps(function)
    def wrapped(*args, **kwargs):
        kwargs.setdefault('max_tool_calls', COACH_TOOL_LIMIT)
        return function(*args, **kwargs)
    return wrapped


def validate_coach_mounts(mounts):
    """Unactivated mount contract: actor tests live only in /workspace.

    Inputs are logical source roles, destinations and modes, never host paths.
    The future launcher must resolve each source from its own trusted namespace.
    The only proxy surface is the role-bound socket, never proxy code or ledger.
    """
    required = {
        ('actor_source', '/workspace', 'rw'),
        ('sanitized_history', '/eval_history', 'ro'),
        ('coach_config', '/input', 'ro'),
        ('actor_output', '/output', 'rw'),
        ('role_bound_socket', '/proxy', 'ro'),
        ('trusted_actor_runner', '/runner', 'ro'),
    }
    if len(mounts) != len(required) or set(map(tuple, mounts)) != required:
        raise ValueError('Unexpected, overlapping or protected coach mount')
    return True


def validate_future_plan(plan, project_root):
    """Reject unsafe/ambiguous starts; this function creates NO dirs or ledgers."""
    root = Path(project_root).resolve()
    if plan.get('remote_run_authorized') is not False or plan.get('model_calls_allowed') is not False:
        raise ValueError('Step2A is preparation only')
    if plan.get('stage') != '1B-v2-proposal' or plan.get('stage1c_authorized') is not False:
        raise ValueError('Wrong stage authorization')
    if plan['s0_source_sha256'] != S0_SHA256 or plan['split_manifest_sha256'] != SPLIT_SHA256:
        raise ValueError('Frozen identities changed')
    if (plan['hard_token_budget_per_seed'], plan['solver_call_limit'], plan['coach_tool_limit'],
        plan['coach_http_limit'], plan['sdk_retries']) != (HARD_TOKEN_BUDGET, 8, 80, 85, 0):
        raise ValueError('Budget or limits changed')
    if plan['coach_wall_seconds'] != COACH_WALL_SECONDS or plan['question_wall_seconds'] != QUESTION_WALL_SECONDS:
        raise ValueError('Wall-clock bound changed')
    if plan['seeds'] != [42, 43, 44] or plan['parent_selection'] != 'score_child_prop' or plan['edit_select_parent'] is not False:
        raise ValueError('Frozen search configuration changed')
    if (plan['max_generations_excluding_gen0'], plan['total_hard_token_budget'],
        plan['coach_model'], plan['solver_model'], plan['temperature'], plan['thinking_enabled']) != (
            15, 240_000_000, 'qwen4-max', 'qwen3.6-plus-2026-04-02', 0, True):
        raise ValueError('Frozen model or aggregate budget changed')
    if plan['allowed_data'] != ['paper_review/source_train', 'paper_review/source_val'] or plan['validation_item_details_visible_to_coach'] is not False:
        raise ValueError('Invalid data exposure')
    if plan['historical_unknown_requests_and_reservations_unchanged'] is not True:
        raise ValueError('Historical accounting cannot be rewritten')
    if plan['test_roots'] != ['agent_tests', 'tests']:
        raise ValueError('Only actor-owned self-test roots can be added')
    if (plan['same_role_model_prefix_compatibility'] != 'pending human decision'
            or plan['legacy_model_prefix_compatibility'] is not False):
        raise ValueError('Compatibility changes require a later reviewed plan')
    fresh = root / 'work/stage1b_v2'
    paths = [(root / plan[key]).resolve() for key in ('output_root', 'ledger_root')]
    if len(set(paths)) != 2 or any(not p.is_relative_to(fresh) or p == fresh for p in paths):
        raise ValueError('New output and ledger namespaces required')
    for p in paths:
        if p.exists():
            raise ValueError('Existing output/ledger cannot be reused or reset')
    return True


def future_plan():
    return dict(stage='1B-v2-proposal', remote_run_authorized=False, model_calls_allowed=False,
                output_root='work/stage1b_v2/UNAPPROVED/output',
                ledger_root='work/stage1b_v2/UNAPPROVED/coordinator',
                s0_source_sha256=S0_SHA256, split_manifest_sha256=SPLIT_SHA256,
                seeds=[42, 43, 44], max_generations_excluding_gen0=15,
                hard_token_budget_per_seed=HARD_TOKEN_BUDGET, total_hard_token_budget=240_000_000,
                coach_tool_limit=COACH_TOOL_LIMIT, coach_http_limit=COACH_HTTP_LIMIT,
                solver_call_limit=SOLVER_HTTP_LIMIT, coach_wall_seconds=COACH_WALL_SECONDS,
                question_wall_seconds=QUESTION_WALL_SECONDS, sdk_retries=SDK_RETRIES,
                parent_selection='score_child_prop', edit_select_parent=False,
                coach_model='qwen4-max', solver_model='qwen3.6-plus-2026-04-02',
                thinking_enabled=True, temperature=0,
                allowed_data=['paper_review/source_train', 'paper_review/source_val'],
                validation_item_details_visible_to_coach=False,
                test_roots=['agent_tests', 'tests'],
                same_role_model_prefix_compatibility='pending human decision',
                legacy_model_prefix_compatibility=False,
                historical_unknown_requests_and_reservations_unchanged=True,
                stage1c_authorized=False)
