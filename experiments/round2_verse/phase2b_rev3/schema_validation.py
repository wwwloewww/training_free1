"""Trusted schema validation in the pinned offline CPU interpreter."""
from pathlib import Path
import json
import time


def validate_in_cpu(source_root,asset,manifest):
    # The host coordinator does not depend on the platform Python's optional
    # packages. Execute the unchanged full validator in the same cached image
    # that passed the base contracts; no grader/task input is mounted here.
    from remote_tests import offline
    root=Path(source_root);folder=root/'output'/('schema-input-'+str(time.time_ns()));folder.mkdir()
    (folder/'manifest.json').write_text(json.dumps(manifest))
    code='import json;from isolation import validate_blocks;assert validate_blocks("/asset",json.load(open("/schema/manifest.json")))'
    result=offline(['-c',code],[(root,'/code','ro'),(Path(asset),'/asset','ro'),(folder,'/schema','ro')],
                   env=['PYTHONPATH=/code'],timeout=120)
    (folder/'stdout.txt').write_text(result.stdout);(folder/'stderr.txt').write_text(result.stderr)
    if result.returncode:raise ValueError('Pinned full ABC schema and byte coverage validation failed')
    return True
