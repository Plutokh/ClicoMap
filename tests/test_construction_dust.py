from copy import deepcopy

import pytest

from clicomap.assistant.conversation import exports, respond
from clicomap.assistant.conversation_models import validate_result
from clicomap.assistant.structured_retry import checklist
from clicomap.reporting.calculation_record import build
from clicomap.reporting.model_implementation import method_for


REGIONS = [{'name':'서울특별시 마포구','code':'11440'}, {'name':'서울특별시 강남구','code':'11680'}]
SCHOOL = '서울 마포구입니다. 재개발 현장이 초등학교 담장 근처에 있습니다. '
MASS = '서울 마포구 공동주택 건축 공사의 비산먼지 총배출을 계산해주세요. 착공면적 2,000m².'


def ask(text,state=None,**options):
    return respond(state,text,{'regions':REGIONS},today='2026-11-22',**options)


def result(state):
    return validate_result(state['result'])


def test_public_factors_and_opt_in_standard_with_user_override():
    first = ask(MASS)
    assert first['pending_recheck']['keys']==['months']
    assert not result(first)['metrics']
    assert len([row for row in result(first)['inputs'] if '공개 참고값' in row['basis']])==3
    ready = ask('CAPSS 7개월 적용',first)
    assert [x['value'] for x in result(ready)['metrics']]==pytest.approx([345.8,34.58,504])
    assert method_for(result(ready))=='construction_dust'
    assert '2,000 × 7 × 0.0247 = 345.8 kg' in [row.expression for row in build(result(ready))[1]]
    assert 'articleId=491' in exports(result(ready))['html']
    changed = ask('토공 기간 4개월',ready)
    assert [x['value'] for x in result(changed)['metrics']]==pytest.approx([197.6,19.76,288])
    assert not result(changed)['document']['work']['standard']
    assert any(row['label']=='토공 기간' and row['basis']=='사용자 입력' for row in result(changed)['inputs'])
    assert any(spec.key=='months' and value==7 and '공개 참고값' in status
               for spec,value,status in checklist(ready,REGIONS))
    invalid = deepcopy(result(changed))
    invalid['metrics'][0]['value'] = 0
    with pytest.raises(ValueError,match='일치하지'):
        validate_result(invalid)


def test_multiple_school_intents_keep_measured_vs_assumed_separate():
    control = ask(SCHOOL+'살수와 임시 방진막 중 등하교 시간 주민 노출을 먼저 줄일 방법을 검토해주세요.')
    with_window = ask('학생은 오전 8시부터 9시 사이 가장 많아요.',control)
    assert with_window['fields']['school']==[480,540]
    assert not result(with_window)['metrics']
    delayed = ask('공사 시간 자체를 두 시간 늦추면 평소와 어떤 차이가 생기나요?',with_window)
    assert delayed['pending_recheck']['keys']==['work']
    calculated = ask('07:30부터 10:30까지',delayed)
    assert [x['value'] for x in result(calculated)['metrics']]==[60,0]
    assert '09:30–12:30' in build(result(calculated))[1][1].expression
    crossed = ask('작업시간 23:00~24:00.',calculated)
    assert crossed['result']==calculated['result']
    assert '자정' in crossed['messages'][-1]['content']
    sensors = ask(SCHOOL+'학교 측정기와 현장 측정기 높이가 달라서 비교 가능한지 알고 싶어요.')
    measured = ask('학교 측정기 높이 1.5m, 현장 측정기 높이 4m.',sensors)
    assert result(measured)['metrics'][0]['value']==2.5
    endpoints = ask(SCHOOL+'교실 밖 농도, 운동장 노출, 현장 총배출을 나눠서 표시해주세요.')
    assert not result(endpoints)['metrics']
    assert len(result(endpoints)['tables']['지표별 필요한 근거'])==3


def test_site_change_does_not_copy_missing_activity():
    old = ask('CAPSS 7개월 적용',ask(MASS))
    new = ask('지역은 서울 강남구',old)
    assert new['fields']['region'].endswith('강남구')
    assert 'area' not in new['fields']
    assert not result(new)['metrics']
    indoor = ask('실내 공기청정기로 실내 PM2.5가 얼마나 줄까요?',old)
    assert indoor['route']!='construction_dust'
