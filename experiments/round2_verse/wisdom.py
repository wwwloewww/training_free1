"""Extract and cross-check the exact upstream seed payload, offline on Linux."""
from pathlib import Path
import ast
import hashlib
import json
import os
import sys
import types


def constants(path, names):
    tree=ast.parse(Path(path).read_text());out={}
    for n in tree.body:
        if isinstance(n,ast.Assign):
            for t in n.targets:
                if isinstance(t,ast.Name) and t.id in names:out[t.id]=ast.literal_eval(n.value)
    assert set(out)==set(names)
    return out


def main():
    assert sys.platform=='linux'
    up=Path('/code/patched');out=Path('/output/wisdom');out.mkdir()
    driver=constants(up/'verse/evolution/driver.py',['_VERIFIED_CODE_RULE','_LENSES'])
    intervener=constants(up/'verse/evolution/intervener.py',['PROBE_WISDOM'])
    # Only constant imports are stubbed; _seed_equipment itself is the pinned function.
    old={name:sys.modules.get(name) for name in ['verse.evolution.driver','verse.evolution.intervener']}
    for name,values in [('verse.evolution.driver',driver),('verse.evolution.intervener',intervener)]:
        m=types.ModuleType(name)
        for k,v in values.items():setattr(m,k,v)
        sys.modules[name]=m
    from verse.evolution.meta_teacher import _seed_equipment,MetaTeacher
    payload=_seed_equipment()
    assert set(payload)=={'prompt.md','search.md'}
    assert payload['prompt.md']==intervener['PROBE_WISDOM'].strip()+'\n\n'+driver['_VERIFIED_CODE_RULE'].strip()+'\n'
    assert payload['search.md']=='\n---\n'.join(suffix.strip() for _,suffix in driver['_LENSES'])+'\n'
    for name,text in payload.items():(out/name).write_text(text)
    (out/'verse_mh.yaml').write_bytes((up/'verse/configs/self_teacher/verse_mh.yaml').read_bytes())
    (out/'literal_constants.json').write_text(json.dumps({**intervener,**driver},ensure_ascii=False,indent=2)+'\n')
    rows=[]
    os.environ['VERSE_ROLE']='optimizer'
    config=json.loads(Path('/code/config.json').read_text())
    for name,arm in config['arms'].items():
        mt=MetaTeacher({'self_edit':arm['self_edit'],'seed_wisdom':arm['seed_wisdom']},str(out/name),{'model':'coach_qwen'},{'model':'solver_qwen'})
        if name=='I_textbook_generic':
            prompt=Path('/code/generic_coach.txt').read_text();mt.ws.apply([{'path':'prompt.md','content':prompt}],0,'frozen generic initial equipment')
        assert mt.self_edit==arm['self_edit']
        actual={p:mt.ws.read(p) for p in ['prompt.md','search.md','notes.md']}
        if name=='I0_aware_verse':assert all(v=='' for v in actual.values())
        if name=='I_textbook_verse_seed':assert actual['prompt.md']==payload['prompt.md'] and actual['search.md']==payload['search.md'] and actual['notes.md']==''
        if name=='I_textbook_generic':assert actual['prompt.md']==Path('/code/generic_coach.txt').read_text() and actual['search.md']==actual['notes.md']==''
        rows.append({'arm':name,'self_edit':mt.self_edit,'seed_wisdom':mt.seed_wisdom,'initial_files_sha256':{p:hashlib.sha256(s.encode()).hexdigest() for p,s in actual.items()},'skills':mt.ws.skills(),'executable_teacher_code':mt.ws.teacher_code()})
    (out/'seed_wisdom_evidence.json').write_text(json.dumps({'upstream_commit':'d8ff0adab0cf82e13d7878f84ff84f823cb2f6c9','actual_seed_equipment_matches_literal_extraction':True,'seed_files':{k:{'sha256':hashlib.sha256(v.encode()).hexdigest(),'bytes':len(v.encode())} for k,v in payload.items()},'notes_and_skills_empty':True,'arms':rows,'model_api_calls':0,'tokens':0,'original_pinned_source_files_sha256':json.loads(Path('/code/original_manifest.json').read_text())['files'],'selected_adapted_file_hashes':{name:hashlib.sha256((up/name).read_bytes()).hexdigest() for name in ['verse/configs/self_teacher/verse_mh.yaml','verse/evolution/meta_teacher.py','verse/evolution/driver.py','verse/evolution/intervener.py']}},ensure_ascii=False,indent=2)+'\n')
    print(json.dumps({'seed_payload_exact':True,'control_initializations_verified':3,'model_api_calls':0}))

if __name__=='__main__':main()
