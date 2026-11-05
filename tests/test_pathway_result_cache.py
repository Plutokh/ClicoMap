from copy import deepcopy
import pytest
from funding_support import two
from clicomap.planning.pathway_service import assess
from clicomap.planning.documents import fingerprint
from clicomap.reporting.policy_pathways import result as present
from clicomap.dashboard import pathway_result_cache as cache


def test_same_content_is_replayed_once_and_changed_engine_bytes_invalidate(monkeypatch):
    from clicomap.reporting import policy_pathways as report
    cache._verified_bundle.clear();r=present(assess(two()),'합성 재원 검증')
    original=report.exports;calls=[]
    def counted(value):calls.append(value['seal']);return original(value)
    monkeypatch.setattr(report,'exports',counted)
    digest=fingerprint(r)
    one=cache._verified_bundle(r,('test-engine-1',),digest);two_bundle=cache._verified_bundle(deepcopy(r),('test-engine-1',),digest)
    assert one==two_bundle and len(calls)==1
    one['html']='mutated returned buffer'
    assert cache._verified_bundle(r,('test-engine-1',),digest)['html']!=one['html']
    cache._verified_bundle(r,('test-engine-2',),digest);assert len(calls)==2
    cache._verified_bundle.clear()


def test_changed_body_even_with_resealed_hash_cannot_reuse_verified_result():
    cache._verified_bundle.clear();r=present(assess(two()),'합성 재원 검증')
    cache.bundle(r)
    bad=deepcopy(r);bad['document']['fund_ledger'][0]['cash_krw']+=1
    bad['document']['seal']=fingerprint({k:v for k,v in bad['document'].items() if k!='seal'})
    bad['seal']=fingerprint({k:v for k,v in bad.items() if k!='seal'})
    with pytest.raises(ValueError):cache.bundle(bad)
    cache._verified_bundle.clear()


def test_changed_v5_response_code_invalidates_cached_numerical_replay(monkeypatch):
    from pathlib import Path
    from clicomap.planning import policy_pathways_v5 as v5
    cache._verified_bundle.clear();r0=two();pid=r0['policies'][0]['id']
    request=v5.wrap(r0,[dict(policy=pid,from_month=0,lag_months=0,ramp_months=0.,basis='합성 신규 발주 효과')])
    result=present(assess(request),'합성 발주별 효과 검증');cache.bundle(result)
    assert 'planning/policy_pathways_v5.py' in dict(cache.revision())
    original=v5.response;read=Path.read_bytes
    def changed_response(*a,**k):
        values=original(*a,**k);return {**values,'lag_months':values['lag_months']+1}
    def changed_code(path):
        value=read(path)
        return value+b'\n# changed response code' if path.name=='policy_pathways_v5.py' else value
    monkeypatch.setattr(v5,'response',changed_response)
    monkeypatch.setattr(Path,'read_bytes',changed_code)
    with pytest.raises(ValueError):cache.bundle(result)
    cache._verified_bundle.clear()
