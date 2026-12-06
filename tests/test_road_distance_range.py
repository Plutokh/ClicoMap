import json

import pytest

from clicomap.assistant.conversation import respond
from clicomap.assistant.conversation_models import validate_result
from clicomap.assistant.road_distance_range_question import CHOICES
from clicomap.assistant.structured_retry import checklist, to_question
from clicomap.reporting.calculation_record import build
from clicomap.reporting.conversation import exports
from clicomap.reporting.road_distance_range import COST_CHOICE, EFFECT_CHOICE, assess


QUESTION = '전주시에서 청소차 하루 평균 이동거리를 잘 몰라요. 30~60km로 두고 비용과 효과 범위를 볼 수 있나요?'
PUBLIC = '전주시 분진흡입차의 하루 작업거리와 PM10 감축, 비용을 공개 참고값으로 계산해줘.'
INPUTS = '청소 비중 60%, 운행 단가 2,000원/km, 하루 고정운영비 10만원, 재비산 PM10 감축계수 0.1kg/km입니다.'
NET = '순감축도 보고 싶어요. 작업주행 PM10 배출계수 20g/km, 공차주행 PM10 배출계수 5g/km입니다.'
REGIONS = [{'code':'45111','name':'전라북도 전주시완산구'},{'code':'45113','name':'전라북도 전주시덕진구'},
           {'code':'30200','name':'대전광역시 유성구'},{'code':'31140','name':'울산광역시 남구'}]


def ask(question,state=None,**options):
    return respond(state,question,{'regions':REGIONS},today='2026-11-21',**options)


def metrics(state):
    validate_result(json.loads(json.dumps(state['result'])))
    return {row['label']:row['value'] for row in state['result']['metrics']}


def test_city_range_cost_and_net_remain_same_in_analysis_and_calculation_record():
    opening = ask(QUESTION)
    assert opening['fields']['place']=={'name':'전북특별자치도 전주시','whole':True}
    assert opening['clarification']['choices']==list(CHOICES.values())
    partial = ask(CHOICES['total'],opening)
    assert partial['pending_recheck']['keys']==['share']
    cost = ask(INPUTS,partial)
    assert list(metrics(cost).values())==['160,000~220,000','1.8~3.6']
    assert '차량 자체 배출 차감 전' in cost['result']['summary']
    net = ask(NET,cost)
    assert list(metrics(net).values())==['160,000~220,000','1.8~3.6','1.38~2.76']
    assert build(net['result'])[2][-1].expression=='1.38~2.76 kg/일'
    workdays = ask('작업일수 20일로 바꿔줘.',net)
    assert list(metrics(workdays).values())==['3,200,000~4,400,000','36~72','27.6~55.2']
    assert any(row.expression=='(1.38 / 2.76) × 20일' for row in build(workdays['result'])[1])


def test_reference_values_keep_selected_area_and_yield_to_explicit_field():
    opening = ask(PUBLIC)
    assert metrics(opening)=={'하루 실제 청소 거리':'30~40'}
    assert opening['clarification']['choices']==[COST_CHOICE]
    partial = ask(COST_CHOICE,opening)
    assert partial['clarification']['choices']==[EFFECT_CHOICE]
    public = ask(EFFECT_CHOICE,partial)
    assert public['fields']['place']==opening['fields']['place']
    assert metrics(public)=={'임차비 대용':'1,019,291','재비산 PM10 감축 대용':'3.1159~4.1545'}
    assert 'data.go.kr' in exports(public['result'])['html']
    record = build(public['result'])
    assert '공개 매뉴얼' in record[0][1].expression
    assert any('56,061,000 ÷ 55' in row.expression for row in record[1])
    status = {field.key:label for field,value,label in checklist(public,REGIONS) if value is not None}
    assert all(status[key].startswith('공개 참고값') for key in ('distance','day_cost','avoided'))
    explicit = ask('일당 총비용 80만원, PM10 감축계수 200g/km입니다.',public)
    assert metrics(explicit)=={'입력 조건 운영비':'800,000','재비산 PM10 감축':'6~8'}
    assert explicit['result']['document']['references'].keys()=={'distance'}


def test_reference_vehicle_and_distance_boundaries_and_pending_form():
    general = ask('전주시 노면청소차 작업거리를 공개 자료로 비교해줘.')
    assert metrics(general)=={'하루 실제 청소 거리':'30~40'}
    assert not general['clarification']['choices']
    invalid = ask(EFFECT_CHOICE,general)
    assert '분진흡입차' in invalid['clarification']['prompt']
    assert metrics(invalid)==metrics(general)
    existing = ask('전주시에서 기존 분진흡입차 추가 운행 비용과 작업거리를 공개 참고값으로 계산해줘.')
    assert not existing['clarification']['choices']
    assert '임차' in ask(COST_CHOICE,existing)['clarification']['prompt']
    state = ask(CHOICES['total'],ask(QUESTION))
    wrong = ask('청소 비중 120%',state)
    assert 'share' not in wrong['fields']
    text = to_question(checklist(state,REGIONS),dict(share=60,cost_rate=2000,fixed=100_000,avoided=.1))
    assert list(metrics(ask(text,state)).values())==['160,000~220,000','1.8~3.6']
    assert not ask('청소 비중 60%, 공차 이동거리 5km',state)['fields'].get('share')
    smaller = assess(dict(distance=[30,60],basis='total',share=60,avoided=.1,work_emit=.2,travel_emit=.1))
    assert [row['net'] for row in smaller]==pytest.approx([-3,-6])


def test_initial_public_reference_and_choices_render_in_workspace(monkeypatch,tmp_path):
    from streamlit.testing.v1 import AppTest
    from clicomap.dashboard import conversation_workspace as ui
    from clicomap.dashboard.conversation_history import HistoryStore, new_id

    monkeypatch.setattr(ui,'_settings',lambda:(None,False))
    monkeypatch.setattr(ui,'_resources',lambda:({'regions':REGIONS},[]))
    owner = new_id()
    monkeypatch.setattr(ui,'browser_profile',lambda:dict(id=owner,persistent=True))
    monkeypatch.setattr(ui,'HistoryStore',lambda *args:HistoryStore(tmp_path/'history.sqlite3'))
    app = AppTest.from_string('from clicomap.dashboard.conversation_workspace import render\nrender()',default_timeout=35).run()
    app.chat_input(key='cw_message').set_value(PUBLIC).run()
    assert not app.exception and app.session_state['cw_view']=='결과'
    for choice in (COST_CHOICE,EFFECT_CHOICE):
        next(button for button in app.button if button.label==choice).click().run()
        assert not app.exception
    assert any(metric.value=='3.1159~4.1545 kg/일' for metric in app.metric)
