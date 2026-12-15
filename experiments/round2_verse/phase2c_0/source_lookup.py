"""Select the fixed ID110 records from the byte-verified public data cache."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile

from worker import get, read, write


def normalize(value):
    if isinstance(value, dict):
        return {key: normalize(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [normalize(item) for item in value]
    return value.isoformat() if hasattr(value, 'isoformat') else value


def resolve(root, output, cfg):
    from verse.runtime.swe_judge import _as_instance, _image_name

    pool = read(root / 'private-id110.json')
    assert len(pool) == len({row['instance_id'] for row in pool}) == 110
    assert all(row['pool'] == 'id_test110' for row in pool)
    selected = {row['instance_id']: dict(row) for row in pool}
    records = {}
    with tempfile.TemporaryDirectory(prefix='id110-', dir=root) as temporary:
        folder = Path(temporary)
        wheel = folder / cfg['reader']['filename']
        wheel.write_bytes(get(cfg['reader']))
        subprocess.run([sys.executable, '-m', 'pip', 'install', '--no-index', '--no-deps',
                        '--target', str(folder / 'site'), str(wheel)], check=True, capture_output=True, timeout=120)
        sys.path.insert(0, str(folder / 'site'))
        import duckdb
        with duckdb.connect(':memory:', config={'threads': 4, 'allow_unsigned_extensions': False}) as db:
            for i, spec in enumerate(cfg['datasets']):
                source = folder / f'source-{i}.parquet'
                source.write_bytes(get(spec))
                ids = sorted(selected)
                placeholders = ','.join('?' for _ in ids)
                cursor = db.execute('SELECT * FROM read_parquet(?) WHERE instance_id IN (' + placeholders + ')',
                                    [str(source), *ids])
                columns = [description[0] for description in cursor.description]
                for raw in cursor.fetchall():
                    record = normalize(dict(zip(columns, raw)))
                    task_id = record['instance_id']
                    assert task_id in selected
                    if task_id in records and record != records[task_id]:
                        raise ValueError('Official task record conflict across cached files')
                    records[task_id] = record
    for task_id, row in selected.items():
        record = records.get(task_id)
        inst = _as_instance(record)
        if record is None or inst is None:
            row['source_exclusion'] = 'pinned_source_record_missing' if record is None else 'official_required_fields_missing'
            continue
        image = _image_name(inst)
        if '/' not in image:
            raise ValueError('Official registry reference shape mismatch')
        if ':' not in image.rsplit('/', 1)[-1]:
            image += ':latest'
        if not image.startswith('docker.io/'):
            image = 'docker.io/' + image
        row['image_reference'] = image
    write(output / 'id110_plan.private.json', list(selected.values()))
    write(output / 'id110_records.private.json', records)
    write(output / 'id110_source_summary.json', {'total': 110, 'records_found': len(records),
          'valid_registry_references': sum('image_reference' in row for row in selected.values()),
          'dataset_source_sha256': [spec['sha256'] for spec in cfg['datasets']],
          'model_api_calls': 0, 'api_tokens': 0})
