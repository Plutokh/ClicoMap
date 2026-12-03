from copy import deepcopy
import json

import pytest

from clicomap.assistant.conversation import respond
from clicomap.assistant.conversation_models import validate_result
from clicomap.assistant.grounded_reply import applied_ai_inputs
from clicomap.reporting.calculation_record import build
from clicomap.reporting.conversation import exports
from clicomap.reporting.industrial_provenance import EVIDENCE, LINKED, RESULTS
from clicomap.reporting.model_input_policy import rows


PREFIX='광주 광산구입니다. 공장 집진기 사업 보고서에 모델의 적용 범위를 써야 합니다. '
OPEN=PREFIX+'사용자가 준 가동시간과 출처에서 가져온 배출계수를 구분해서 내보낼 수 있나요?'
FILTER='원자료 링크가 있는 값만 먼저 보여주세요.'
TIME='가동시간을 3천에서 4천 시간으로 바꿨을 때 계산 결과만 새로 갱신해주세요.'
COMPARE='여과집진 공개 참고값으로 보고서 평균 설치비를 쓰고, 연간 기준 5년 동안 봐줘.'
VARIANT='가동시간을 4,500시간으로 바꿔줘.'
SCOPE='현장 관측치인지 대용값인지 원래 답변과 보고서가 같은지 확인해주세요.'
PARTICULATE='PM2.5로 볼게요.'
RESOURCES={'regions':[dict(code='29200',name='광주광역시 광산구'),dict(code='44270',name='충청남도 당진시')]}


def talk(*questions, state=None, **options):
    for q in questions:
        state=respond(state,q,RESOURCES,today='2026-11-19',**options)
    return state


def test_public_links_are_distinct_from_site_measurements_and_hours():
    from scripts.research.audit_novice_policy_flow import first_screen

    first=talk(OPEN,FILTER)['result']
    assert first['document']['primary']==LINKED and first['metrics']==[]
    source_rows=first['tables'][LINKED]
    assert len(source_rows)==3 and all(row['원자료'].startswith('https://') for row in source_rows)
    assert first_screen(first)=='scope_only'
    pair=talk(PREFIX+TIME)['result']
    assert pair['document']['primary']==RESULTS and pair['document']['projection'] is None
    assert pair['metrics'][0]['value']==pytest.approx(100/3)
    assert build(pair)[1][0].expression=='(4,000 − 3,000) ÷ 3,000 × 100'
    assert first_screen(pair)=='with_substitution'
    assert pair['tables'][RESULTS][0]['단위']=='시간'
    assert all(row['구분']=='현장 근거 필요' and row['원자료']=='' for row in pair['tables'][EVIDENCE] if row['값']=='미확보')
    assert talk(PREFIX+SCOPE)['result']['metrics']==[]
    assert talk(PREFIX+'정책 추천의 근거와 아직 확인할 항목을 나란히 보여주세요.')['route']=='industry_provenance'


def test_reference_calculation_only_changes_hours_and_uses_the_same_output_for_report():
    state=talk(OPEN,TIME,COMPARE)
    result=state['result']
    p=result['document']['projection']
    assert p['left']==pytest.approx(5.1204649415) and p['right']==pytest.approx(p['left']*4/3)
    assert p['factor']==111.5 and p['cost']==78645443 and p['years']==5 and p['lifetime']==13
    assert '111.5 × (78,645,443 ÷ 10억) × (4,000 ÷ 1,976) × (5 ÷ 13)'==build(result)[1][-1].expression
    changed=talk(VARIANT,state=state)
    assert changed['fields']=={**state['fields'],'new_hours':4500}
    updated=changed['result']['document']['projection']
    assert updated['left']==p['left'] and updated['right']==pytest.approx(p['left']*1.5)
    scoped=talk(SCOPE,state=changed)['result']
    assert scoped['tables']==changed['result']['tables']
    assert '공개 표본 평균 · 대용' in {row['처리 방식'] for row in rows(scoped)}
    packet=exports(scoped)
    assert '7.68' in packet['html'] and 'https://www.data.go.kr/data/15032227/fileData.do' in packet['html']
    validate_result(json.loads(packet['json']))


def test_confirm_annual_basis_and_do_not_infer_pm_or_site_mass():
    state=talk(OPEN,TIME,'여과집진 공개 참고값으로 보고서 평균 설치비와 5년 동안 봐줘.')
    assert state['result']['document']['projection'] is None and '연간 가동시간인가요' in state['clarification']['prompt']
    annual=talk('연간 기준',state=state)
    assert annual['result']['document']['projection']
    pm=talk(PARTICULATE,state=annual)
    assert pm['fields']['species']=='PM2.5' and pm['result']['document']['projection'] is None
    assert 'PM2.5 감축 계수는 확인되지 않았습니다' in pm['result']['summary']
    site=talk('현장 실측값만 보여줘.',state=annual)
    assert site['result']['document']['projection'] is None and 'average' not in site['fields']
    assert any(row['값']=='미확보' for row in site['result']['tables'][EVIDENCE])
    assert talk('연간 가동시간 9,000시간으로 바꿔줘.',state=annual)['result'] is None


def test_groq_sees_only_original_input_candidates(monkeypatch):
    from clicomap.assistant import industrial_provenance_question

    checks=[]
    def accept(question, candidates, prompt, config):
        assert all(row['quote'] in question for row in candidates)
        assert all('projection' not in row and 'metrics' not in row for row in candidates)
        checks.append(sorted(row['key'] for row in candidates))
        return candidates
    monkeypatch.setattr(industrial_provenance_question,'select',accept)
    state=talk(OPEN,TIME,COMPARE,VARIANT,use_llm=True,config=object())
    assert checks==[['region'],['new_hours','old_hours'],['annual','average','facility','reference','years'],['new_hours']]
    assert applied_ai_inputs(state)==1 and 'ai_reply' not in state
    result=deepcopy(state['result'])
    result['metrics'][1]['value']+=1
    with pytest.raises(ValueError):
        validate_result(result)
