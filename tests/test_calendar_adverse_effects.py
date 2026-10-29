from copy import deepcopy
import json
from pathlib import Path
import pytest
from clicomap.assistant.conversation_models import validate_result
from clicomap.reporting.calendar_policy import adverse_effects,exports_result


@pytest.fixture
def archived_result():
    path=Path(__file__).resolve().parent/'fixtures/feasibility_e71dad51f1ed.json'
    return json.loads(path.read_text('utf8'))


def test_existing_sealed_analysis_replays_and_reports_known_pm_increase(archived_result):
    assert archived_result['seal'].startswith('e71dad51f1ed')
    assert validate_result(archived_result)==archived_result
    rows=adverse_effects(archived_result['document'])
    pm=next(r for r in rows if r['물질']=='PM2.5')
    assert pm['범위']=='모든 설정 경우' and pm['최대_증가_kg']==pytest.approx(.026214476706392188)
    assert not any(r['물질'] in ('NOx','SOx','TSP','BC') for r in rows)
    bundle=exports_result(archived_result)
    assert '함께 확인할 물질 증가' in bundle['html'] and 'PM2.5' in bundle['html']
    assert '공동물질 증가 주의' in bundle['csv'].decode('utf-8-sig')
    assert validate_result(archived_result)==archived_result
    # Portable JSON intentionally sorts object keys. The sealed component
    # ordering must survive serialization without changing calculation meaning.
    sorted_copy=json.loads(json.dumps(archived_result,sort_keys=True,ensure_ascii=False))
    assert validate_result(sorted_copy)==archived_result


def test_mixed_cases_and_unknowns_are_not_reported_as_all_increasing(archived_result):
    doc=deepcopy(archived_result['document']);p=next(p for p in doc['candidates'] if p['id']==doc['display_plan_id'])
    p['minimum_reductions']['PM2.5']=-.001;p['maximum_reductions']['PM2.5']=.002
    assert next(row for row in adverse_effects(doc) if row['물질']=='PM2.5')['범위']=='일부 설정 경우'
    p['minimum_reductions']['PM2.5']=None;p['maximum_reductions']['PM2.5']=None
    assert not any(row['물질']=='PM2.5' for row in adverse_effects(doc))
