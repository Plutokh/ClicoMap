import json

import pandas as pd
import pytest

from clicomap.assistant.conversation import respond
from clicomap.assistant.conversation_models import validate_result
from clicomap.assistant.structured_retry import checklist, to_question
from clicomap.reporting.calculation_record import build
from clicomap.reporting.regional_traffic import inventory


QUESTION = '서울 구로구와 금천구가 공동으로 차량을 규제할 때 한쪽만 하는 것보다 얼마나 효과가 커요?'
RATE = '도로 차량 활동량을 두 구 모두 15% 줄인다고 가정해요.'
REGIONS = [dict(code=code,name=name) for code,name in (
    ('11530','서울특별시 구로구'),('11545','서울특별시 금천구'),
    ('11560','서울특별시 영등포구'),('31140','울산광역시 남구'),('26290','부산광역시 남구'),
)]
CAPSS = pd.DataFrame([
    dict(sgg_code='11530',year=2023,sector='도로이동오염원',nox_tpy=365,pm25_tpy=3.65,sox_tpy=0),
    dict(sgg_code='11545',year=2023,sector='도로이동오염원',nox_tpy=730,pm25_tpy=7.3,sox_tpy=0),
    dict(sgg_code='11530',year=2023,sector='비산먼지',nox_tpy=36500),
    dict(sgg_code='11530',year=2022,sector='도로이동오염원',nox_tpy=600),
    dict(sgg_code='11560',year=2023,sector='도로이동오염원',nox_tpy=500),
])
RESOURCES = dict(regions=REGIONS,capss=CAPSS)


def ask(text,state=None,*,resources=RESOURCES,**kwargs):
    return respond(state,text,resources,today='2026-11-21',**kwargs)


def work(state):
    result = state['result']
    validate_result(json.loads(json.dumps(result)))
    return result['document']['work']


def ready():
    return ask(RATE,ask('2일입니다.',ask(QUESTION)))


def test_pair_survives_clarification_and_compares_same_pollutant_only():
    opening = ask(QUESTION)
    assert opening['route']=='regional_traffic'
    assert [a['code'] for a in opening['fields']['areas']]==['11530','11545']
    assert opening['pending_recheck']['keys']==['days','activity']
    assert work(opening)['data']['NOx']['annual']==[365,730]
    two_days = ask('2일입니다.',opening)
    assert two_days['pending_recheck']['keys']==['activity']
    complete = ask(RATE,two_days)
    rows = work(complete)['data']
    assert rows['NOx']['solo']==[300,600] and rows['NOx']['total']==900
    assert rows['NOx']['extra']==[600,300]
    assert rows['PM2.5']['solo']==pytest.approx([3,6])
    assert rows['SOx']['total']==0 and rows['PM10']['total'] is None
    assert len(rows)==9
    values,equations,outputs = build(complete['result'])
    assert values[0].label=='서울특별시 구로구' and values[1].label=='서울특별시 금천구'
    assert equations[-1].expression=='300 + 600 ≈ 900kg'
    assert outputs[-1].expression=='구로구 대비 600kg · 금천구 대비 300kg'


def test_joint_changes_only_stated_regime_and_can_perform_worse():
    result = ask('공동 시행 때만 구로구 도로 활동 감소율 10%, 금천구 도로 활동 감소율 2%로 바꿔줘.',ready())
    rows = work(result)['data']['NOx']
    assert rows['solo']==[300,600] and rows['joint']==pytest.approx([200,80])
    assert rows['total']==pytest.approx(280) and rows['extra']==pytest.approx([-20,-320])
    assert '감소' in result['result']['summary']
    detail = ask('PM2.5로',result)
    assert detail['fields']['pollutant']=='PM2.5' and detail['fields']['joint_pct']==result['fields']['joint_pct']
    undone = ask('공동 시행 효과 가정 해제',detail)
    assert 'joint_pct' not in undone['fields']
    assert work(undone)['data']['PM2.5']['total']==pytest.approx(9)


def test_calendar_exact_year_and_unsupported_schedule():
    state = ready()
    period = ask('2023-12-29부터 4일 동안 평일만 시행',state)
    assert work(period)['calendar']['active_dates']==['2023-12-29','2024-01-01']
    assert work(period)['calendar']['denominators']=={'365':1,'366':1}
    changed = ask('공휴일은 제외해줘.',period)
    assert changed['pending_recheck']['keys']==['week'] and work(changed)['calendar'] is None
    restored = ask('평일만 시행',changed)
    assert work(restored)['data']['NOx']['total']==work(period)['data']['NOx']['total']
    mismatched = ask('CAPSS 기준 2022년으로',period)
    assert mismatched['pending_recheck']['keys']==['year'] and not work(mismatched)['data']
    assert work(ask('2023년입니다.',mismatched))['data']['NOx']['total']==work(period)['data']['NOx']['total']


def test_individual_rates_and_one_pending_reply_do_not_spread_the_value():
    state = ask('구로구 도로 활동 감소율 10%입니다.',ask('2일입니다.',ask(QUESTION)))
    assert state['pending_recheck']['keys']==['activity_11545']
    focused = ask('20%입니다.',state)
    assert work(focused)['solo']==[10,20]
    form = to_question(checklist(focused,REGIONS),dict(activity_11545=30))
    assert work(ask(form,focused))['solo']==[10,30]
    different = ask('비교 지역 서울 영등포구와 금천구로 바꿔줘',focused)
    assert [a['code'] for a in different['fields']['areas']]==['11560','11545']
    assert not different['fields'].get('solo_pct') and work(different)['data']['NOx']['total'] is None


def test_qualified_duplicate_names_and_separate_boundary_model():
    same_name = ask('울산 남구와 부산 남구가 공동 차량 규제를 할 때 단독과 비교해줘.')
    assert [a['code'] for a in same_name['fields']['areas']]==['31140','26290']
    q = ('서울 구로구입니다. 금천구와 인접한 통행로에서 두 자치구가 규제를 검토합니다. '
         '구로만 시행할 때와 두 구가 같이 시행할 때 배출 차이를 보고 싶어요.')
    assert ask(q)['route']=='boundary_traffic'
    active = ready()
    blocked = ask('도로 경계 우회도 고려했어?',active)
    assert blocked['result']==active['result'] and '구간별 기준·시행 교통량' in blocked['messages'][-1]['content']
    assert ask('서울 구로구 내일 PM2.5 농도를 알려줘.',active)['route']!='regional_traffic'


@pytest.mark.parametrize('text',[
    '서울 구로구, 금천구에 동시에 차량 운행 제한을 걸면 효과가 얼마나 커요?',
    '서울 구로구랑 금천구 공동 차량 규제는 단독과 효과가 어떻게 달라요?',
])
def test_listed_district_aliases_keep_both_areas(text):
    state = ask(text)
    assert state['route']=='regional_traffic'
    assert [a['code'] for a in state['fields']['areas']]==['11530','11545']


def test_incomplete_detailed_bundle_does_not_mix_source_editions():
    fields = ask(QUESTION)['fields']
    partial = CAPSS[(CAPSS.sgg_code=='11530') & (CAPSS.year==2023)].copy()
    partial['nox_tpy'] = 10
    joint = dict(inventory=partial,version={'year':2023,'version':'detailed'})
    fallback = inventory(dict(RESOURCES,joint=joint),fields)
    assert [row['baseline'][0]['nox_tpy'] for row in fallback['source']]==[365,730]
    incomplete = RESOURCES['capss'].loc[RESOURCES['capss'].sgg_code=='11545']
    blocked = inventory(dict(RESOURCES,capss=incomplete,joint=joint),fields)
    assert blocked['source']==[] and not blocked['years']
