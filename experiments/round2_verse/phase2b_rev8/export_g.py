"""Read-only cumulative asset export, including failed outer attempts and modes."""
from pathlib import Path
import difflib
import hashlib
import json
import os
import stat
from isolation import tree_manifest


def export(root,initial_manifest,destination):
    root=Path(root);destination=Path(destination);old=initial_manifest['files'];current={};parts=[];files=[]
    for p in sorted(root.rglob('*')):
        if p.is_symlink():current[str(p.relative_to(root))]=p
        elif p.is_file():current[str(p.relative_to(root))]=p
    for name in sorted(set(old)|set(current)):
        p=current.get(name);before=b'';old_mode=old.get(name,{}).get('mode')
        # The only authorized initial g consists of four zero-byte files.
        if name in old and old[name]['sha256']!=hashlib.sha256(b'').hexdigest():raise PermissionError('Unexpected nonempty g0')
        if p is None:after=b'';mode=None;kind='deleted'
        elif p.is_symlink():after=os.readlink(p).encode();mode=0o120000;kind='symlink'
        else:after=p.read_bytes();mode=p.stat().st_mode&0o777;kind='regular'
        if name in old and p is not None and not after and old_mode==mode:continue
        parts.append('diff --git a/'+name+' b/'+name+'\n')
        if name not in old:parts.append('new file mode '+format(mode or 0,'06o')+'\n')
        elif p is None:parts.append('deleted file mode '+format(old_mode,'06o')+'\n')
        elif mode!=old_mode:parts.append('old mode '+format(old_mode,'06o')+'\nnew mode '+format(mode,'06o')+'\n')
        try:
            text=after.decode();parts.extend(difflib.unified_diff(before.decode().splitlines(True),text.splitlines(True),fromfile='g0/'+name,tofile='g1/'+name))
        except UnicodeError:parts.append('Binary payload preserved in the private asset archive; SHA follows in export metadata.\n')
        files.append({'path':name,'kind':kind,'bytes':len(after),'mode':mode,'sha256':hashlib.sha256(after).hexdigest(),
                      'non_whitespace_bytes':len(after.strip())})
    raw=''.join(parts).encode();destination.parent.mkdir(parents=True,exist_ok=True);destination.write_bytes(raw)
    try:identity=tree_manifest(root)['tree_sha256']
    except ValueError:identity=None
    result={'g0_all_empty':True,'complete_content_and_mode_diff_sha256':hashlib.sha256(raw).hexdigest(),'diff_bytes':len(raw),
        'changed_files':files,'g1_tree_sha256':identity,'source_tree_modified_by_export':False,
        'symlinks_recorded_without_following':True,'semantic_substantiveness_and_privacy_review':'required before public release'}
    destination.with_suffix('.export.json').write_text(json.dumps(result,indent=2)+'\n');return result
