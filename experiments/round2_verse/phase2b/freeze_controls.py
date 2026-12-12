"""Mac-safe AST/source review and metadata freezing. No model/test imports."""
from pathlib import Path
import ast
import copy
import hashlib
import json
import re

ROOT = Path(__file__).resolve().parents[3]
SOURCE = Path(__file__).parent
OUT = ROOT / 'results/round2_verse/phase2b_smoke'
UPSTREAM = ROOT / 'work/round2_verse/phase2a/upstream'


def constants(path, wanted):
    nodes = {}
    for node in ast.parse(path.read_text()).body:
        if isinstance(node, ast.Assign):
            for target in node.targets:
                if isinstance(target, ast.Name):nodes[target.id] = node.value
    def value(node):
        if isinstance(node, ast.Constant) and isinstance(node.value, str):return node.value
        if isinstance(node, ast.Name):return value(nodes[node.id])
        if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add):return value(node.left) + value(node.right)
        raise ValueError('Unexpected executable expression in prompt constant')
    return {name: value(nodes[name]) for name in wanted}


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    for name in ('control_start_spec_v2.json', 'fixed_g_hygiene_audit.json', 'generic_coach.txt'):
        if (OUT / name).exists():raise ValueError('Never replace a frozen control')
    config = json.loads((SOURCE / 'config.json').read_text())
    common = (SOURCE.parent / 'neutral_optimizer_contract.txt').read_bytes()
    assert hashlib.sha256(common).hexdigest() == '1dc5b030ea651218f0cec2362ede040fdc827999392cd9802405301c8fc3e3cc'
    generic = (SOURCE / 'generic_coach.txt').read_bytes()
    assert not re.search(rb'(?i)\bswe\b|terminal[ -]?bench|\bgit\b|python|pytest|\bimo\b|mathemat|proof|review|grading|rubric', generic)
    driver = UPSTREAM / 'verse/evolution/driver.py'
    values = constants(driver, ('_TASK_BRIEF_SELF', '_CODE_SECTION_SELF'))
    lines = []
    for name, text in values.items():
        for number, line in enumerate(text.splitlines(), 1):
            category = 'executor_interface_or_edit_contract' if re.search(r'harness|executor|submit|edit|hooks', line, re.I) else 'history_or_evidence_or_read_contract'
            lines.append({'component': name, 'line': number, 'text': line, 'classification': category,
                          'fixed_g_disposition': 'not injected; the shared neutral contract supplies the interface'})
    meta = UPSTREAM / 'verse/evolution/meta_teacher.py'
    tree = ast.parse(meta.read_text())
    method = next(n for n in ast.walk(tree) if isinstance(n, ast.FunctionDef) and n.name == '_equipment_prompt')
    for node in ast.walk(method):
        if isinstance(node, ast.Constant) and isinstance(node.value, str):
            for number, line in enumerate(node.value.splitlines(), 1):
                lines.append({'component': 'meta_teacher._equipment_prompt.literal', 'source_line': node.lineno, 'fragment_line': number,
                              'text': line, 'classification': 'self_edit_inducement' if re.search(r'self-authored|not written|meta-episode|where you do', line, re.I) else 'existing_guide_or_budget_text',
                              'fixed_g_disposition': 'entire native meta section omitted; exact approved guides injected separately as read-only'})
    shared = {'hard_token_budget_total': 20000000, 'substage_token_caps': config['substage_token_caps'],
              'rounds': 1, 'candidates_per_round': 1, 'sample_seed': config['sample_seed'],
              'executor_max_turns': 100, 'optimizer_max_turns': 60, 'outer_meta_max_turns': 30,
              'outer_meta_bash_cap': 30, 'message_caps_including_system': config['role_message_caps_including_system'],
              'max_output_tokens': 32768, 'temperature': 0, 'thinking_enabled': True, 'sdk_retries': 0,
              'probe_capabilities': config['probe_capabilities'], 'fix_probe_max': 3,
              'history': 'identical scalars and lineage; deterministic up to five training failures; no validation item information',
              'target_reset': 'fresh byte-and-mode S0 clone before every target or candidate evaluation',
              'no_dummy_calls_or_unused_budget_spending': True}
    arms = {}
    for arm in ('I0_aware_verse', 'I_textbook_verse_seed', 'I_textbook_generic'):
        arms[arm] = {'self_edit': arm == 'I0_aware_verse', 'seed_wisdom': arm == 'I_textbook_verse_seed',
                     'meta_teacher_section_present': False, 'task_brief': 'shared_neutral_contract',
                     'code_section': 'declared_executor_interface_only', 'shared_template': copy.deepcopy(shared),
                     'common_contract_sha256': hashlib.sha256(common).hexdigest(),
                     'guide_read_only': arm != 'I0_aware_verse'}
    spec = {**config, 'shared_phase2b_template': shared, 'arms': arms,
            'initial_prompt_assembly': {'implementation': 'experiments/round2_verse/phase2b/prompts.py',
                                       'common_contract_sha256': hashlib.sha256(common).hexdigest(),
                                       'generic_coach_sha256': hashlib.sha256(generic).hexdigest(),
                                       'seed_wisdom': {name: hashlib.sha256((ROOT/'results/round2_verse/phase2a_preflight/seed_wisdom'/name).read_bytes()).hexdigest() for name in ('prompt.md', 'search.md')}},
            'phase2a_source_and_result_files_modified': False}
    audit = {'schema': 'verse-fixed-g-hygiene/v1', 'source_commit': config['upstream_commit'],
             'source_sha256': {str(p.relative_to(UPSTREAM)): hashlib.sha256(p.read_bytes()).hexdigest() for p in (driver, meta)},
             'review_kind': 'explicit source and prompt-text review; not a claim of semantic proof by a regex',
             'native_fixed_g_budget_only_return_not_used_to_hide_seed_guides': True,
             'native_self_modification_sections_removed_for_fixed_g': True,
             'read_only_guides_retained_verbatim': True, 'common_contract_sha256': hashlib.sha256(common).hexdigest(),
             'generic_coach_sha256': hashlib.sha256(generic).hexdigest(), 'line_review': lines,
             'runtime_assembly_tests': 'pending remote 2B-0 gate; source review alone does not pass it',
             'model_api_calls': 0, 'api_tokens': 0}
    (OUT/'control_start_spec_v2.json').write_text(json.dumps(spec, indent=2)+'\n')
    (OUT/'fixed_g_hygiene_audit.json').write_text(json.dumps(audit, indent=2)+'\n')
    (OUT/'generic_coach.txt').write_bytes(generic)
    print(json.dumps({'frozen_control_arms': 3, 'reviewed_source_text_lines': len(lines), 'generic_coach_sha256': hashlib.sha256(generic).hexdigest(), 'runtime_gate_passed': False, 'model_api_calls': 0, 'api_tokens': 0}))


if __name__ == '__main__':main()
