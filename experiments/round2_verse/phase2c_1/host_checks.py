"""Controller tests additional to the exact worker bundle."""
import pytest
from .pipeline import *
from .collect import replacement
from .test_preflight import sealed,Roles,Store


class Fixture(Roles):
    def invoke(self,role,**kw):
        if role=='optimizer':
            with pytest.raises(PermissionError):
                kw['executor']('outside_training',kw['h'])
            self.n=kw['number']
            (kw['h']/'memory.md').write_text('scoped change '+str(self.n))
            with self.lock:
                kw['db'].execute("insert into events values (?, 'settled')",(role,))
                self.calls.append(role)
            return dict(turns=1)
        return super().invoke(role,**kw)


@pytest.mark.parametrize('seed',SEEDS)
def test_real_split_rehearsal(tmp_path,seed):
    h=tmp_path/'seed'
    h.mkdir()
    (h/'.git').mkdir()
    g=tmp_path/'coach'
    g.mkdir()
    (g/'notes.md').write_text('base')
    f=Fixture(tmp_path)
    remote=Store()
    a=rehearse(tmp_path/'a',seed,h,g,0,f,remote,128,.8)
    b=rehearse(tmp_path/'b',seed,h,g,0,f,remote,128,.8)
    assert len(a)==6 and a==b and len(f.calls)==42
    assert not (tmp_path/'a'/f'seed-{seed}'/'h0/.git').exists()


def test_all_replacement_pools():
    rows,_,ids=plan()
    a=replacement([dict(row,outcome='head_mismatch') for row in rows])
    assert len(set(x['replacement'] for x in a['draft']))==32
    assert not {x['replacement'] for x in a['draft']}&{r['case'] for r in rows}


def test_h_rejects_protected(tmp_path):
    (tmp_path/'memory.md').write_text('fixture_validation_id')
    with pytest.raises(PermissionError):
        check_h(tmp_path,['fixture_validation_id'],[])


def test_live_adapter_rejected():
    with pytest.raises(PermissionError):
        ScopedRoles(object(),[],[],[],[])
