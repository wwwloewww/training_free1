"""Trusted prewarm of explicit official grader dependencies, on Nebula only.

Original official tests and reference solutions never enter a build context.
Only literal pinned package requirements and a pinned uv installer version are
accepted. Unsupported setup is reported, never rewritten or silently skipped.
"""
from pathlib import Path
import hashlib
import json
import re
import shlex
import sys


def prepare(task,image,row,folder,checked,root):
    assert sys.platform=='linux'
    task=Path(task);runner=next((task/p for p in ('run-tests.sh','tests/test.sh') if (task/p).is_file()),None)
    if runner is None:raise ValueError('official_runner_missing')
    text=runner.read_text();versions=re.findall(r'https://astral\.sh/uv/([0-9]+\.[0-9]+\.[0-9]+)/install\.sh',text)
    requirements=[];unsupported=[]
    for command in re.findall(r'(?m)^\s*(?:uv\s+pip|python(?:3)?\s+-m\s+pip|pip(?:3)?)\s+install\s+([^\n]+)',text):
        args=shlex.split(command)
        if not args or any(not re.fullmatch(r'[A-Za-z0-9_.-]+(?:\[[A-Za-z0-9_,.-]+\])?==[A-Za-z0-9_.+-]+',x) for x in args):unsupported.append(command)
        else:requirements.extend(args)
    receipt={'original_test_runner_sha256':hashlib.sha256(runner.read_bytes()).hexdigest(),'official_test_script_modified':False,'literal_pinned_requirements':sorted(set(requirements)),'unsupported_install_commands':unsupported,'uv_versions':versions,'network_none_during_grading':True}
    if not requirements or len(set(versions))!=1 or unsupported:
        receipt['prewarm']='not_supported_by_literal_dependency_contract'
        (folder/'grader_cache_recipe.json').write_text(json.dumps(receipt,indent=2)+'\n')
        return image
    metadata=json.loads(checked('original_task_image_configuration',['image','inspect',image],folder).stdout)[0]
    original_user=(metadata.get('Config') or {}).get('User') or ''
    receipt['original_image_user']=original_user
    if original_user not in ('','0','root','0:0','root:root'):
        receipt['prewarm']='nonroot_official_image_requires_separate_dependency_volume_review'
        (folder/'grader_cache_recipe.json').write_text(json.dumps(receipt,indent=2)+'\n')
        return image
    version=versions[0];requirements=sorted(set(requirements));context=Path(root)/'grader-build-contexts'/row['case_id'];context.mkdir(parents=True);context.chmod(0o755)
    # Package tooling/caches only. No task prompt, test code, reference or IDs in layers.
    install=shlex.join(['uv=='+version,*requirements]);req=shlex.join(requirements)
    docker=(
        'FROM '+image+'\nUSER 0\n'
        'RUN apt-get update && apt-get install -y --no-install-recommends curl ca-certificates && rm -rf /var/lib/apt/lists/*\n'
        'RUN python3 -m pip install --no-cache-dir --index-url https://mirrors.aliyun.com/pypi/simple '+install+'\n'
        'ENV UV_DEFAULT_INDEX=https://mirrors.aliyun.com/pypi/simple\n'
        'RUN mkdir -p /root/.local/bin && ln -sf /usr/local/bin/uv /root/.local/bin/uv && printf \'export PATH="/root/.local/bin:$PATH"\\n\' > /root/.local/bin/env && uv venv /tmp/verse-grader-cachewarm && uv pip install --python /tmp/verse-grader-cachewarm/bin/python '+req+' && rm -rf /tmp/verse-grader-cachewarm\n'
        'ENV UV_OFFLINE=1 PIP_NO_INDEX=1\n'
    )
    (context/'Dockerfile').write_text(docker);(folder/'grader_cache.Dockerfile').write_text(docker)
    empty=Path(root)/'empty-builder-sys';empty.mkdir(exist_ok=True);empty.chmod(0o755)
    tag='verse-grader-cache-'+row['case_id']
    checked('official_grader_dependency_cache_build',['build','--isolation=oci','--network=host','--runtime=crun','-v',str(empty)+':/sys:ro','-f',str(context/'Dockerfile'),'-t',tag,str(context)],folder,1200)
    receipt.update(prewarm='literal_pinned_packages_cached_in_private_evaluator_image',recipe_sha256=hashlib.sha256(docker.encode()).hexdigest(),target_actor_image_separate_from_evaluator_cache=True,reference_or_test_files_in_build_context=False)
    (folder/'grader_cache_recipe.json').write_text(json.dumps(receipt,indent=2)+'\n')
    return tag
