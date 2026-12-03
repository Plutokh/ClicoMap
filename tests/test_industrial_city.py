from html import escape
import json

import pandas as pd
import pytest

from clicomap.assistant.conversation import respond
from clicomap.assistant.conversation_models import validate_result
from clicomap.assistant.structured_retry import checklist, to_question
from clicomap.reporting.calculation_record import build
from clicomap.reporting.industrial_city import CHOICES, GEOGRAPHY
from clicomap.reporting.conversation import exports


QUESTION = '수원시 전체에서 사업장 방지시설 효과를 구별로 비교하고 도시 합계도 보고 싶어요.'
FACTORS = '현재 배출 중 대상 비중 30%, 대상 배출의 추가 순감축률 20%로 계산해줘.'
WARD_NAMES = ('장안구','권선구','팔달구','영통구')
WARD_CODES = ('41111','41113','41115','41117')
REGIONS = [dict(code=code,name='경기도 수원시'+name) for code,name in zip(WARD_CODES,WARD_NAMES)]+[
    dict(code='45111',name='전라북도 전주시완산구'),dict(code='45113',name='전라북도 전주시덕진구')]
CAPSS = pd.DataFrame([
    *(dict(sgg_code=code,year=2023,sector='제조업 연소',nox_tpy=i*10,pm25_tpy=i/10)
      for i,code in enumerate(WARD_CODES)),
    dict(sgg_code='41111',year=2023,sector='에너지산업 연소',nox_tpy=50),
    dict(sgg_code='41117',year=2023,sector='에너지산업 연소',nox_tpy=20),
    dict(sgg_code='41111',year=2023,sector='생산공정',nox_tpy=None),
    dict(sgg_code='41111',year=2023,sector='도로이동오염원',nox_tpy=999),
    *(dict(sgg_code=code,year=2022,sector='제조업 연소',nox_tpy=20) for code in WARD_CODES),
    dict(sgg_code='45111',year=2023,sector='제조업 연소',nox_tpy=22),
    dict(sgg_code='45113',year=2023,sector='제조업 연소',nox_tpy=7),
])
RESOURCES = dict(regions=REGIONS,capss=CAPSS)


def ask(text,previous=None,resources=RESOURCES):
    return respond(previous,text,resources,today='2026-11-21')


def work(state):
    validate_result(json.loads(json.dumps(state['result'])))
    return state['result']['document']['work']


def ready():
    return ask(FACTORS,ask(CHOICES['manufacturing'],ask(QUESTION)))


def test_city_first_reply_publishes_partial_data_and_suggests_complete_sector():
    state = ask(QUESTION)
    assert state['route']=='industrial_city'
    scoped = work(state)
    assert [row['district'] for row in scoped['rows']]==list(WARD_NAMES)
    assert scoped['counts']==[6,12] and not scoped['complete']
    assert scoped['reported']==130 and scoped['total_effect'] is None
    assert scoped['rows'][1]['values']['에너지산업 연소'] is None
    assert scoped['rows'][0]['values']['제조업 연소']==0
    assert '전체 합계는 자료가 빠진' in state['result']['summary']
    assert state['clarification']['choices'][0]==CHOICES['manufacturing']
    assert escape(GEOGRAPHY['경기도 수원시']) in exports(state['result'])['html']


def test_complete_scope_multiplies_two_grounded_inputs_and_keeps_all_wards():
    state = ready()
    report = work(state)
    assert report['counts']==[4,4] and report['complete']
    assert report['reported']==60 and report['total_effect']==pytest.approx(3.6)
    assert [row['effect'] for row in report['rows']]==pytest.approx([0,.6,1.2,1.8])
    inputs,equations,outputs = build(state['result'])
    assert inputs[-1].expression=='30% × 20% · 1년'
    assert equations[0].expression=='0 + 10 + 20 + 30 ≈ 60t/년'
    assert equations[1].expression=='60t/년 × 30% × 20% × 1년 ≈ 3.6t'
    assert [row.expression for row in outputs[:2]]==['3.6 t/년','60 t/년']
    changed = ask('3년 동안',state)
    assert work(changed)['total_effect']==pytest.approx(10.8)
    assert changed['result']['metrics'][0]['unit']=='t/3년'
    assert ask('설비 제거효율 85%입니다',changed)['result']==changed['result']
    mixed = ask('현재 배출 중 대상 비중 50%, 설비 제거효율 85%, 추가 순감축률 20%',changed)
    assert mixed['result']==changed['result'] and '설계 효율' in mixed['clarification']['prompt']


def test_rate_scope_changes_require_reconfirmation_and_keep_other_fields():
    state = ask('3년 동안',ready())
    updated = ask('PM2.5로',state)
    assert updated['fields']['years']==3 and updated['fields']['scope']=='manufacturing'
    assert 'coverage' not in updated['fields'] and work(updated)['total_effect'] is None
    direct = ask('부문 전체 순감축률 5%로',updated)
    assert work(direct)['total_effect']==pytest.approx(.09)
    wider = ask(CHOICES['all'],direct)
    assert 'direct' not in wider['fields']
    confirm = ask('NOx로',wider)
    limited = ask('부문 전체 순감축률 5%로',confirm)
    assert work(limited)['total_effect']==pytest.approx(19.5)
    assert limited['result']['metrics'][0]['label']=='확인한 구·부문의 조건부 감축'
    assert '전체 합계는 자료가 빠진' in limited['result']['summary']
    moved = ask('전주시로 바꿔줘',limited)
    assert 'direct' not in moved['fields'] and len(moved['fields']['city']['districts'])==2


def test_explicit_reference_year_stays_in_city_route_and_keeps_unsupported_year_unknown():
    before = ready()
    changed = ask('배출 기준연도만 2022년으로 보여줘.',before)
    assert changed['route']=='industrial_city'
    assert work(changed)['reported']==80 and work(changed)['total_effect'] is None
    invalid = ask('기준연도 2024년으로',changed)
    assert work(invalid)['reported'] is None and invalid['pending_recheck']['keys']==['year']
    restored = ask('2023년입니다.',invalid)
    assert work(restored)['reported']==60 and restored['fields']['scope']=='manufacturing'


def test_structured_reconfirmation_one_missing_value_and_other_policy():
    before = ask('대상 배출 비중 30%입니다.',ask(CHOICES['manufacturing'],ask(QUESTION)))
    assert before['pending_recheck']['keys']==['net']
    result = ask('20%입니다.',before)
    assert work(result)['total_effect']==pytest.approx(3.6)
    form = to_question(checklist(result,REGIONS),dict(coverage=40,net=10))
    changed = ask(form,result)
    assert work(changed)['total_effect']==pytest.approx(2.4)
    joined = ask('대상 비중과 추가 순감축률을 각각 35%, 10%로 바꿔줘.',changed)
    assert work(joined)['total_effect']==pytest.approx(2.1)
    below_year = ask('6개월 동안',joined)
    assert below_year['result']==joined['result'] and '온전한 연수' in below_year['clarification']['prompt']
    q = '수원 장안구 내일 PM2.5 농도를 알려줘.'
    assert ask(q,changed)['route']==ask(q)['route']!='industrial_city'
