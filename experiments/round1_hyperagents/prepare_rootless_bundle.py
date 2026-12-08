"""Generate a minimal, credential-free CPU image build context."""
from pathlib import Path
import argparse
import hashlib
import json
import shutil
from infra.oss import BUCKET, PREFIX, sign

ROOT = Path(__file__).resolve().parents[2]
SOURCE = ROOT / 'experiments/round1_hyperagents'
parser = argparse.ArgumentParser()
parser.add_argument('--run-id', required=True)
parser.add_argument('--stage',choices=['1A','1B'],default='1A')
args = parser.parse_args()
if not args.run_id.replace('-', '').isalnum():
    raise ValueError('Invalid run ID')
target = ROOT / 'work/rootless_bundle'
target.mkdir(parents=True, exist_ok=True)
source_files = {}
for src, name in (
    (SOURCE / 'nebula_preflight/rootless.py', 'rootless.py'),
    (SOURCE / 'nebula_preflight/userns_exec.py', 'userns_exec.py'),
    (SOURCE / 'nebula_preflight/cluster.json', 'cluster.json'),
    (SOURCE / 'Dockerfile.cpu', 'Dockerfile.cpu'),
    (SOURCE / 'Dockerfile.offline', 'Dockerfile.offline'),
    (SOURCE / 'requirements-cpu.txt', 'requirements-cpu.txt'),
    (SOURCE / 'containers-stage1a.conf', 'containers-stage1a.conf'),
    (SOURCE / 'container_probe.py', 'container_probe.py'),
    (SOURCE / 'container_firewall.py', 'container_firewall.py'),
    (SOURCE / 'firewall.py', 'firewall.py'),
):
    shutil.copyfile(src, target / name)
    source_files[name] = {'source':str(src.relative_to(ROOT)), 'sha256':hashlib.sha256(src.read_bytes()).hexdigest()}
identity = ROOT / 'work/cpu_base/identity.json'
if identity.exists():
    record = json.loads(identity.read_text())
    key = PREFIX + 'assets/' + record['archive_sha256'] + '/python312-amd64.oci.tar'
    run_key = PREFIX + ('stage1b/' if args.stage=='1B' else 'stage1a/') + args.run_id + '/'
    transfer = {'base_get': sign('GET', key), 'base_sha256':record['archive_sha256'],
                'config_digest':record['config_digest'],
                'report_put':sign('PUT', run_key + 'worker_report.json', 'application/json')}
    dependencies = ROOT / 'work/cpu_base/dependencies.json'
    if dependencies.exists():
        dep = json.loads(dependencies.read_text())
        dep_key = PREFIX + 'assets/' + dep['archive_sha256'] + '/linux_site.tar.gz'
        transfer.update(dependencies_get=sign('GET',dep_key), dependencies_sha256=dep['archive_sha256'])
    private = target / 'private-transfer.json'
    private.write_text(json.dumps(transfer))
    private.chmod(0o600)
    plan = {
        'base_object':'oss://' + BUCKET + '/' + key,
        'report_object':'oss://' + BUCKET + '/' + run_key + 'worker_report.json'}
    if dependencies.exists():
        plan['dependencies_object'] = 'oss://' + BUCKET + '/' + dep_key
    (ROOT / 'work/cpu_base/oss-plan.json').write_text(json.dumps(plan, indent=2))
    plans = ROOT / 'work/plans'
    plans.mkdir(parents=True, exist_ok=True)
    (plans / (args.run_id + '.json')).write_text(json.dumps(plan, indent=2))
manifest = {'run_id':args.run_id,'files':source_files}
if identity.exists():
    manifest['base_sha256'] = record['archive_sha256']
    if dependencies.exists():
        manifest['dependencies_sha256'] = dep['archive_sha256']
(target / 'source-manifest.json').write_text(json.dumps(manifest,indent=2))
print('Prepared credential-free rootless build context')
