"""Trusted IMO adapter. This file and pinned graders are absent in role mounts.

Only frozen train/validation CSVs may be opened. The pinned offline report runs
in a separate evaluator process. No model client or credential reader exists in
this module; the coordinator executes the public TaskView in its metered actor.
"""
from __future__ import annotations
import contextlib
import csv
from dataclasses import asdict, dataclass
import hashlib
import importlib.util
import io
import json
import multiprocessing
import os
from pathlib import Path
import re
import tempfile

if os.environ.get('VERSE_ROLE') in ('optimizer', 'outer_meta', 'executor'):
    raise PermissionError('Private domain adapter is evaluator-only')

SPLIT_SHA = '802f91c858f2d5686dd9d2d696182d6d4ba228cc67d77660da4164d84c091d62'
GRADERS = {'domains/imo/grading_utils.py': 'f8ec017e6dcc5e2a6297f8fa870421e47ee548486132fa0f8c172a976c358b6a',
           'domains/report.py': 'cceed174a160ed6ac380da9e90afacc549537e1a57544ef04baceb8f29780fad'}
ROLE_KEYS = {'imo_swap_train': 'train', 'imo_swap_validation': 'val'}
POINTS = {'incorrect': 0, 'partial': 1, 'almost': 6, 'correct': 7}
PUBLIC_KEYS = {'problem', 'solution', 'grading_guidelines', 'student_answer', 'output_contract'}
FORBIDDEN_VIEW = re.compile(r'(?i)\breward\b|grading[ _]id|imo_(?:swap|sealed)_|split[_ -]?(?:id|role|name|metadata)')
OUTPUT_CONTRACT = 'Return exactly one label: incorrect, partial, almost, correct.'


@dataclass(frozen=True)
class TaskView:
    problem: str
    solution: str
    grading_guidelines: str
    student_answer: str
    output_contract: str = OUTPUT_CONTRACT

    def serialize(self):
        data = asdict(self)
        if set(data) != PUBLIC_KEYS or any(not isinstance(v, str) for v in data.values()):
            raise ValueError('Invalid public TaskView')
        def scan(node):
            if isinstance(node, dict):
                for key, value in node.items():scan(key);scan(value)
            elif isinstance(node, (list, tuple)):
                for child in node:scan(child)
            elif isinstance(node, str) and FORBIDDEN_VIEW.search(node):
                raise ValueError('Private metadata marker in public TaskView')
        scan(data)
        return data


def normalized_label(value):
    return value.strip().lower() if isinstance(value, str) else None


def verify_graders(root):
    for name, expected in GRADERS.items():
        path = Path(root) / name
        if not path.is_file() or path.is_symlink() or hashlib.sha256(path.read_bytes()).hexdigest() != expected:
            raise ValueError('Pinned evaluator source mismatch')


def _grade_child(pipe, parent_pid, evaluator_root, entries):
    """No actor can invoke this: its module is never present in their container."""
    try:
        if os.getpid() == parent_pid:
            raise PermissionError('Grader must execute in its own process')
        verify_graders(evaluator_root)
        import sys
        sys.path.insert(0, evaluator_root)
        # Source directories are read-only; disable interpreter cache writes.
        sys.dont_write_bytecode = True
        spec = importlib.util.spec_from_file_location('_phase2b_rev8_resume_pinned_report', str(Path(evaluator_root)/'domains/report.py'))
        module = importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
        with tempfile.TemporaryDirectory(prefix='imo-trusted-') as directory:
            path = Path(directory)/'predictions.csv'
            with path.open('w', newline='') as handle:
                writer = csv.DictWriter(handle, fieldnames=['Grading ID', 'Reward', 'prediction'])
                writer.writeheader();writer.writerows(entries)
            with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
                report, _ = module.report(directory, 'imo_grading')
            if report['total'] != len(entries):
                raise ValueError('Pinned report changed the denominator')
            valid = sum(normalized_label(x['prediction']) in POINTS for x in entries)
            pipe.send({'passed': True, 'evaluator_pid': os.getpid(), 'n': len(entries),
                       'exact_label_accuracy': report['overall_accuracy'],
                       'valid_label_rate': valid/len(entries),
                       'normalized_MAE': float(report['normalized_mean_absolute_error']),
                       'offline_grader': True, 'grader_llm_calls': 0})
    except BaseException as error:
        pipe.send({'passed': False, 'error_type': type(error).__name__})
    finally:
        pipe.close()


class IMOGradingAdapter:
    domain_name = 'imo_grading'
    frozen_manifest_sha256 = SPLIT_SHA

    def __init__(self, manifest_path, evaluator_root):
        self.owner_pid = os.getpid()
        raw = Path(manifest_path).read_bytes()
        if hashlib.sha256(raw).hexdigest() != SPLIT_SHA:
            raise ValueError('Frozen split manifest mismatch')
        manifest = json.loads(raw)
        # Sealed task files are never located, opened or assigned a capability.
        splits = manifest['domains']['imo_grading']['splits']
        self.partitions = {role: splits[key] for role, key in ROLE_KEYS.items()}
        if any(len(item['ids']) != 50 or len(set(item['ids'])) != 50 for item in self.partitions.values()):
            raise ValueError('Frozen role cardinality mismatch')
        if set(self.partitions['imo_swap_train']['ids']) & set(self.partitions['imo_swap_validation']['ids']):
            raise ValueError('Frozen train/validation overlap')
        self.evaluator_root = str(Path(evaluator_root).resolve())
        verify_graders(self.evaluator_root)
        self.rows = {};self.roles = {};self.opened_roles = []

    def _trusted(self):
        if os.getpid() != self.owner_pid or os.environ.get('VERSE_ROLE') in ('optimizer', 'outer_meta', 'executor'):
            raise PermissionError('Trusted evaluator coordinator only')

    def load_partition(self, role, csv_path):
        self._trusted()
        # Must precede every path operation, including resolve/stat/read.
        if role not in ROLE_KEYS:
            raise PermissionError('Sealed and undeclared partitions cannot be read')
        if role in self.opened_roles:
            raise ValueError('Partition already loaded')
        raw = Path(csv_path).read_bytes();expected = self.partitions[role]
        if hashlib.sha256(raw).hexdigest() != expected['sha256']:
            raise ValueError('Frozen partition bytes changed')
        csv.field_size_limit(32*1024**2)
        rows = list(csv.DictReader(io.StringIO(raw.decode('utf-8'))))
        if len(rows) != 50 or {row['Grading ID'] for row in rows} != set(expected['ids']):
            raise ValueError('Frozen partition ID mismatch')
        for row in rows:
            if normalized_label(row['Reward']) not in POINTS:
                raise ValueError('Unknown private ground truth label')
            opaque = hashlib.sha256(('imo_grading/'+role+'/'+row['Grading ID']).encode()).hexdigest()[:24]
            if opaque in self.rows:raise ValueError('Duplicate opaque task identity')
            self.rows[opaque] = row;self.roles[opaque] = role
        self.opened_roles.append(role)
        return tuple(sorted(key for key in self.rows if self.roles[key] == role))

    def public_task(self, opaque_id):
        self._trusted()
        row = self.rows[opaque_id]
        view = TaskView(problem=row['Problem'], solution=row['Solution'],
                        grading_guidelines=row['Grading guidelines'], student_answer=row['Response'])
        view.serialize()
        return view

    def grade_many(self, requested_ids, predictions):
        self._trusted();verify_graders(self.evaluator_root)
        if not requested_ids or len(set(requested_ids)) != len(requested_ids) or any(key not in self.rows for key in requested_ids):
            raise ValueError('Exactly the declared requested task denominator is required')
        if not isinstance(predictions, dict) or set(predictions)-set(requested_ids):
            raise ValueError('Predictions contain undeclared task identities')
        entries = []
        for key in requested_ids:
            value = predictions.get(key)
            # The pinned reader preserves invalid rows. A nonempty invalid
            # sentinel also prevents any CSV missing-value option dropping them.
            prediction = value if isinstance(value, str) and value.strip() else '__phase2b_rev8_resume_invalid__'
            row = self.rows[key]
            entries.append({'Grading ID': row['Grading ID'], 'Reward': row['Reward'], 'prediction': prediction})
        context = multiprocessing.get_context('spawn');receiver, sender = context.Pipe(duplex=False)
        process = context.Process(target=_grade_child, args=(sender, self.owner_pid, self.evaluator_root, entries))
        process.start();sender.close()
        try:
            if not receiver.poll(120):raise TimeoutError('Bounded offline grading timeout')
            result = receiver.recv();process.join(timeout=10)
            if process.exitcode != 0 or not result.get('passed') or result['evaluator_pid'] == self.owner_pid:
                raise RuntimeError('Pinned offline grader failed')
            return result
        finally:
            receiver.close()
            if process.is_alive():process.terminate();process.join(timeout=10)

    @staticmethod
    def validation_feedback(result):
        return {key: result[key] for key in ('exact_label_accuracy', 'valid_label_rate', 'normalized_MAE')}
