from html import escape
import json

import pandas as pd
import pytest

from clicomap.assistant.conversation import new_state, respond
from clicomap.assistant.conversation_models import comparison, validate_result
from clicomap.assistant.structured_retry import checklist, to_question
from clicomap.reporting.calculation_record import build
from clicomap.reporting.capss_basis import RELEASES
from clicomap.reporting.conversation import exports


QUESTION = '울산 남구 사업장 가동조정에 쓰인 배출자료의 기준연도와 이번 적용연도가 다른 이유가 뭔가요?'
REGIONS = [{'code':'31140','name':'울산광역시 남구'}, {'code':'26440','name':'부산광역시 강서구'}]
CAPSS = pd.DataFrame([
    dict(sgg_code='31140',year=2023,sector='에너지산업 연소',nox_tpy=10,pm25_tpy=1,sox_tpy=0),
    dict(sgg_code='31140',year=2023,sector='제조업 연소',nox_tpy=20,pm25_tpy=2,sox_tpy=0),
    dict(sgg_code='31140',year=2023,sector='생산공정',nox_tpy=5,pm25_tpy=3,sox_tpy=0),
    dict(sgg_code='31140',year=2023,sector='도로이동오염원',nox_tpy=50),
    dict(sgg_code='31140',year=2023,sector='비산먼지',nox_tpy=111),
    dict(sgg_code='31140',year=2022,sector='에너지산업 연소',nox_tpy=22,pm25_tpy=2),
    dict(sgg_code='31140',year=2022,sector='제조업 연소',nox_tpy=32,pm25_tpy=4),
    dict(sgg_code='31140',year=2022,sector='생산공정',nox_tpy=12),
    dict(sgg_code='26440',year=2022,sector='도로이동오염원',nox_tpy=3),
])
RESOURCES = dict(capss=CAPSS,regions=REGIONS)
TODAY = '2026-11-21'


def ask(text, previous=None, resources=RESOURCES):
    return respond(previous,text,resources,today=TODAY)


def work(state):
    result = state['result']
    validate_result(json.loads(json.dumps(result,ensure_ascii=False)))
    return result['document']['work']


def test_new_review_connects_public_subtotal_before_policy_calendar():
    state = ask(QUESTION)
    assert state['route']=='capss_basis' and state['pending_recheck']['keys']==['application_year']
    assert work(state)['selected'][0]['subtotal']==35
    assert work(state)['year']==2023 and work(state)['release']=='2025-12-18'
    assert '새 검토의 공개 기준 후보' in state['result']['summary']
    applied = ask('2027년입니다.',state)
    assert work(applied)['gap']==4
    _, equations, outputs = build(applied['result'])
    assert [value.expression for value in equations]==['10 + 20 + 5 ≈ 35 t/년','2027 − 2023 = 4년']
    assert [value.expression for value in outputs]==['4 년','35 t/년']
    assert f'href="{escape(RELEASES[2023][1])}"' in exports(applied['result'])['html']


def test_followups_keep_policy_year_and_report_partial_and_explicit_zero():
    initial = ask('2027년 시행이라고 가정하면?',ask(QUESTION))
    assert work(initial)['gap']==4
    zero = ask('SOx만',initial)
    assert work(zero)['selected'][0]['subtotal']==0
    changed = ask('기준연도만 2022년으로 보여줘.',ask('PM2.5로',initial))
    assert changed['fields']['application_year']==2027
    assert work(changed)['gap']==5 and work(changed)['release']=='2024-12-16'
    assert work(changed)['selected'][0]['subtotal'] is None
    missing = ask('배출 기준연도 2024년으로 보여줘.',changed)
    assert missing['pending_recheck']['keys']==['base_year'] and work(missing)['gap'] is None
    newer = ask('2023년으로',missing)
    assert work(newer)['gap']==4
    assert work(newer)['selected'][0]['subtotal']==6


def test_year_and_exact_date_are_separate_and_release_is_checked():
    future_release = ask('시행연도 2024년으로 볼게요.',ask(QUESTION))
    assert '공표는 시행 시점 이후' in future_release['result']['summary']
    same_year = ask('시행연도 2025년으로 볼게요.',future_release)
    assert same_year['pending_recheck']['keys']==['application_start']
    same_day = ask('2025-12-18',same_year)
    assert '공표일과 시행일이 같습니다' in same_day['result']['summary']
    before = ask('시행일 2025-12-01',same_day)
    assert '공표는 시행 시점 이후' in before['result']['summary']
    after = ask('시행일 2025-12-19',before)
    assert '공표일은 시행일보다 앞섭니다' in after['result']['summary']
    invalid = ask('시행일 2025-02-30',after)
    assert invalid['result']==after['result'] and '달력에 있는' in invalid['clarification']['prompt']


def test_saved_comparison_reads_its_own_original_data():
    plan = dict(group='short',policy='industrial_operation',region='31140',base_year=2022,
                days=2,start='2026-12-20',industrial_activity_pct=10)
    original = comparison(plan,RESOURCES,'검산용 단기 가동조정',TODAY)
    previous = new_state()
    previous.update(route='comparison',fields=plan,result=original,revision=7)
    state = ask(QUESTION,previous,dict(RESOURCES,capss=CAPSS.loc[CAPSS.year==2023]))
    snapshot = state['result']['adapter_request']
    assert snapshot['saved']=={'revision':7,'start':'2026-12-20'}
    assert '저장 계산에 사용한 배출자료는 CAPSS 2022년' in state['result']['summary']
    assert work(state)['year']==2022 and work(state)['selected'][0]['subtotal']==66
    assert state['history'][-1]=={'revision':7,'result':original}
    recast = ask('시행연도 2027년으로 확인해줘.',state)
    assert recast['result']['adapter_request']['saved'] is None
    assert work(recast)['gap']==5
    assert state['result']['adapter_request']['saved']['revision']==7


def test_same_location_resolution_does_not_reuse_wrong_region_or_pollutant():
    state = ask('도로이동오염원으로',ask(QUESTION))
    assert work(state)['selected'][0]['subtotal']==50
    moved = ask('부산 강서구로 바꿔줘',state)
    assert work(moved)['year']==2022 and work(moved)['selected'][0]['subtotal']==3
    q = '부산 강서구 내일 PM2.5 농도를 알려줘.'
    assert ask(q,moved)['route']==ask(q)['route']!='capss_basis'


def test_no_region_checks_only_the_unresolved_scope():
    state = ask('사업장 가동조정 배출 기준연도와 정책 시행연도를 구분해줘.')
    assert state['pending_recheck']['keys']==['region']
    form = to_question(checklist(state,REGIONS),dict(region='울산 남구',application_year=2027))
    resolved = ask(form,state)
    assert work(resolved)['gap']==4
    assert work(resolved)['selected'][0]['subtotal']==35
