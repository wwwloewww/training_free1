"""Source-only deterministic patch builder; no upstream imports or execution."""
from pathlib import Path
import argparse
import ast
import hashlib
import json
import shutil
import subprocess

PIN='d8ff0adab0cf82e13d7878f84ff84f823cb2f6c9'

def replace_defs(text, replacements):
    lines=text.splitlines(keepends=True); tree=ast.parse(text); edits=[]
    for node in tree.body:
        if isinstance(node,(ast.FunctionDef,ast.AsyncFunctionDef)) and node.name in replacements:
            edits.append((node.lineno-1,node.end_lineno,replacements[node.name].rstrip()+'\n'))
    assert len(edits)==len(replacements)
    for start,end,body in reversed(edits):lines[start:end]=[body]
    return ''.join(lines)

def main():
    p=argparse.ArgumentParser();p.add_argument('--upstream',type=Path,required=True);p.add_argument('--output',type=Path,required=True);a=p.parse_args()
    assert subprocess.check_output(['git','-C',str(a.upstream),'rev-parse','HEAD']).decode().strip()==PIN
    assert not a.output.exists()
    files=subprocess.check_output(['git','-C',str(a.upstream),'ls-files','-z']).decode().split('\0')
    for name in filter(None,files):
        if any(part.startswith('.') for part in Path(name).parts) or not (name.startswith('verse/') or name in ('LICENSE','README.md','pyproject.toml')):
            continue
        dst=a.output/name;dst.parent.mkdir(parents=True,exist_ok=True);shutil.copy2(a.upstream/name,dst)
    ex=a.output/'verse/runtime/executor.py';text=ex.read_text()
    replacements={
      '_chat':'''def _chat(url, model, messages, max_tokens=4096, timeout=300, temperature=0.0, n=1):
    from verse.runtime.bailian_adapter import request_chat
    return request_chat(url, model, messages, max_tokens, timeout, temperature, n)''',
      '_vllm_base':'''def _vllm_base(model_id, body=None, salt=0):
    from verse.runtime.bailian_adapter import binding, validate_model
    alias, base, _ = binding()
    validate_model(model_id, alias)
    if salt != 0:
        raise ValueError("Replica rotation and automatic retries are disabled")
    return base''',
      '_invoke_vllm':'''def _invoke_vllm(base, model_id, body):
    from verse.runtime.bailian_adapter import request_messages
    value = request_messages(model_id, body, base=base, max_retries=0)
    u = value['usage']; _tok_add(u['input_tokens'], u['output_tokens'])
    return value''',
      '_invoke_bedrock':'''def _invoke_bedrock(model_id, region, body, *, max_retries=0):
    value = _invoke_bedrock_raw(model_id, region, body, max_retries=max_retries)
    return "\\n".join(x['text'] for x in value['content'] if x['type'] == 'text')''',
      '_invoke_bedrock_raw':'''def _invoke_bedrock_raw(model_id, region, body, *, max_retries=0):
    from verse.runtime.bailian_adapter import request_messages
    value = request_messages(model_id, body, max_retries=max_retries)
    u = value['usage']; _tok_add(u['input_tokens'], u['output_tokens'])
    return value''',
    }
    for name in ('_botocore_session','_bedrock_client','_to_converse','_from_converse'):
        replacements[name]='def '+name+'(*args, **kwargs):\n    raise RuntimeError("BEDROCK_CONVERSE_DISABLED_NO_FALLBACK")'
    text=replace_defs(text,replacements)
    text=text.replace('"""Executor episode loop (native tool calling) and LLM transport.', '"""Patched transport: all model paths require the local metering broker.\n\nHistorical upstream module description follows for diff traceability.\nExecutor episode loop (native tool calling) and LLM transport.',1)
    ex.write_text(text)
    src=Path(__file__).parent
    shutil.copyfile(src/'adapter.py',a.output/'verse/runtime/bailian_adapter.py')
    chroot=a.output/'verse/runtime/chroot_exec.py';text=chroot.read_text();tree=ast.parse(text);future=[n for n in tree.body if isinstance(n,ast.ImportFrom) and n.module=='__future__'];pos=(future[-1].end_lineno if future else tree.body[0].end_lineno)
    lines=text.splitlines(keepends=True);lines.insert(pos,'\nraise RuntimeError("CHROOT_EXEC_DISABLED_REQUIRES_ROOT_AND_LACKS_ISOLATION")\n');chroot.write_text(''.join(lines))
    # The engine wrapper enforces isolation; unsafe chroot selection is refused even before import.
    swe=a.output/'verse/runtime/swe_env.py';text=swe.read_text();tree=ast.parse(text)
    cls=next(n for n in tree.body if isinstance(n,ast.ClassDef) and n.name=='SWEChrootSession');init=next(n for n in cls.body if isinstance(n,ast.FunctionDef) and n.name=='__init__')
    lines=text.splitlines(keepends=True);lines.insert(init.lineno,'        raise RuntimeError("CHROOT_BACKEND_DISABLED")\n');swe.write_text(''.join(lines))
    # Direct monolithic execution would share optimizer/executor module state.
    driver=a.output/'verse/evolution/driver.py';text=driver.read_text();tree=ast.parse(text)
    future=[n for n in tree.body if isinstance(n,ast.ImportFrom) and n.module=='__future__']
    pos=(future[-1].end_lineno if future else tree.body[0].end_lineno)
    lines=text.splitlines(keepends=True);lines.insert(pos,'\nif __name__ == "__main__":\n    raise RuntimeError("MONOLITHIC_DRIVER_DISABLED_USE_REVIEWED_SEPARATE_PROCESS_LAUNCHER")\n');driver.write_text(''.join(lines))
    # Teacher code is never loaded in an executor/driver process.
    mt=a.output/'verse/evolution/meta_teacher.py';text=mt.read_text()
    text=text.replace('BaseHooks, HookedRuntime, HookLoadError, audit_hooks_source, load_hooks)', 'BaseHooks, HookedRuntime as _UpstreamHookedRuntime, HookLoadError, audit_hooks_source, load_hooks as _upstream_load_hooks)')
    anchor='# Optimizer harness size limits'
    guard='def load_hooks(src, max_chars=65536):\n    if os.environ.get("VERSE_ROLE") != "optimizer":\n        raise RuntimeError("OPTIMIZER_HOOKS_REQUIRE_SEPARATE_OPTIMIZER_PROCESS")\n    from verse.runtime.phase2a_isolation import audit_text\n    if audit_text("teacher_code/hooks.py", src):\n        raise ValueError("OPTIMIZER_ASSET_STATIC_AUDIT_REJECTED")\n    return _upstream_load_hooks(src, max_chars=max_chars)\n\n\n'
    guard += 'class HookedRuntime(_UpstreamHookedRuntime):\n    def __init__(self, src, *args, **kwargs):\n        if os.environ.get("VERSE_ROLE") != "optimizer":\n            raise RuntimeError("OPTIMIZER_HOOKS_REQUIRE_SEPARATE_OPTIMIZER_PROCESS")\n        from verse.runtime.phase2a_isolation import audit_text\n        if audit_text("teacher_code/hooks.py", src):\n            raise ValueError("OPTIMIZER_ASSET_STATIC_AUDIT_REJECTED")\n        super().__init__(src, *args, **kwargs)\n\n\n'
    assert text.count(anchor)==1;text=text.replace(anchor,guard+anchor)
    anchor='        for e in edits:\n            rel = self._rel(e.get("path", ""))'
    gate='        from verse.runtime.phase2a_isolation import audit_text\n        for edit in edits:\n            if not edit.get("delete") and audit_text(self._rel(edit.get("path", "")), edit.get("content", "") or "", banned_strings):\n                return "PHASE2A_STATIC_ASSET_AUDIT_REJECTED"\n'
    assert text.count(anchor)==1;text=text.replace(anchor,gate+anchor);mt.write_text(text)
    shutil.copyfile(src/'isolation.py',a.output/'verse/runtime/phase2a_isolation.py')
    shutil.copyfile(src/'abc.schema.json',a.output/'verse/runtime/abc.schema.json')
    manifest={str(p.relative_to(a.output)):hashlib.sha256(p.read_bytes()).hexdigest() for p in a.output.rglob('*') if p.is_file()}
    (a.output/'PATCH_MANIFEST.json').write_text(json.dumps({'upstream':PIN,'files':manifest},indent=2)+'\n')
    print(json.dumps({'prepared_files':len(manifest),'upstream':PIN,'upstream_executed':False}))

if __name__=='__main__':main()
