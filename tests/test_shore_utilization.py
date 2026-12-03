from copy import deepcopy

import pytest

from clicomap.assistant.conversation import respond
from clicomap.assistant.conversation_models import validate_result
from clicomap.assistant.shore_utilization_question import CHOICES
from clicomap.assistant.structured_retry import checklist, to_question
from clicomap.reporting.calculation_record import build
from clicomap.reporting.conversation import exports
from clicomap.reporting.shore_utilization import assess


QUESTION = '부산 강서구에서 육상전력 사용률이 낮으면 배출을 줄이기는 하는데 얼마부터 사업성이 생겨요?'
ANNUAL = '연간 최대 전환 전력량은 2GWh, 판매 단가 260원/kWh, 변동비 단가 160원/kWh, 연간 추가 고정운영비 4천만원입니다.'
INVESTMENT = '가격 기준 2026년, 순 초기투자비 6억원, 투자 평가기간 10년, 할인율 0%입니다.'
REGIONS = [{'code':'26440','name':'부산광역시 강서구'},{'code':'26350','name':'부산광역시 해운대구'}]


def ask(question,state=None,**options):
    return respond(state,question,{'regions':REGIONS},today='2026-11-21',**options)


def work(state):
    validate_result(state['result'])
    return state['result']['document']['work']


def operator():
    return ask(CHOICES['perspective']['operator'],ask(QUESTION))


def ready():
    return ask(INVESTMENT,ask(ANNUAL,ask(CHOICES['basis']['investment'],operator())))


def test_asks_perspective_and_denominator_and_calculates_annual_and_investment_values():
    first = ask(QUESTION)
    assert first['route']=='shore_utilization' and first['pending_recheck']['keys']==['perspective']
    assert not work(first) and '추가 입력'==build(first['result'])[2][0].label
    assert operator()['pending_recheck']['keys']==['basis']
    before = ask(ANNUAL,ask(CHOICES['basis']['investment'],operator()))
    assert before['pending_recheck']['keys']==['year'] and before['fields']['energy']==2_000_000
    calculated = ready()
    assert work(calculated)['threshold']==50
    assert work(calculated)['annual_total']==100_000_000
    variant = ask('전력량 이용률 30%로 봐줘.',calculated)
    outcome = work(variant)
    assert (outcome['energy_at_usage'],outcome['annual_net'],outcome['npv'])==(600_000,-40_000_000,-400_000_000)
    panels = build(variant['result'])
    assert any(row.expression=='100,000,000 ÷ (2,000,000 × 100) × 100 = 50%' for row in panels[1])
    assert [row.expression for row in panels[2]]==['50 %','-40,000,000 원/년','-400,000,000 원']
    assert 'epa.gov' in exports(variant['result'])['html']
    annual_only = ask(CHOICES['basis']['operations'],variant)
    assert work(annual_only)['threshold']==20 and 'npv' not in work(annual_only)


def test_fees_depend_on_perspective_and_price_year():
    full = ready()
    ship = ask('선사 기준으로 볼게요.',full)
    assert ship['pending_recheck']['keys']==['energy']
    assert not {'energy','fixed','capital','income_rate','cost_rate'}.intersection(ship['fields'])
    adjusted = ask('연간 최대 전환 전력량 2GWh, 선내 발전 회피단가 230000원/MWh, 육상전력 이용단가 180원/kWh, 연간 추가 고정운영비 1천만원, 순 초기투자비 0원입니다.',ship)
    assert work(adjusted)['threshold']==10
    change = ask('가격 기준 2027년으로 바꿔줘.',adjusted)
    assert change['pending_recheck']['keys']==['income_rate'] and not work(change)
    other = ask('부산 해운대구입니다.',full)
    assert other['pending_recheck']['keys']==['energy']
    assert other['fields']['region']['key']=='26350'


def test_visits_and_rate_units_are_not_interchangeable():
    state = ready()
    bad = ask('접안 횟수 30%만 쓰면 어떻게 돼요?',state)
    assert bad['result']==state['result'] and '접안 횟수' in bad['clarification']['prompt']
    mixed = ask('선내 발전 회피단가는 190원/kWh로 바꿔줘.',state)
    assert mixed['result']==state['result'] and '주체' in mixed['clarification']['prompt']
    current = ask('전력량 이용률을 60%로 높여줘.',state)
    assert work(current)['annual_net']==20_000_000
    uncertain = ask('이용률 60~70%로 봐줘.',state)
    assert 'usage' not in uncertain['fields']
    mismatch = ask('2025년 단가와 2026년 비용을 같이 적용해줘.',state)
    assert mismatch['result']==state['result'] and '같은 가격 기준' in mismatch['clarification']['prompt']


def test_capacity_and_nonpositive_unit_margin_outcomes():
    fields = ready()['fields']
    assert assess({**fields,'energy':1_000_000,'usage':100})['annual_net']==0
    outside = assess({**fields,'energy':500_000,'usage':100})
    assert outside['outcome']=='beyond_capacity' and outside['threshold']==200 and outside['annual_net']<0
    assert assess({**fields,'cost_rate':260})['outcome']=='no_break_even'
    assert assess({**fields,'fixed':0,'capital':0,'cost_rate':270})['outcome']=='only_zero'
    assert assess({**fields,'fixed':0,'capital':0,'cost_rate':260})['outcome']=='always_equal'
    assert assess({**fields,'discount':5})['threshold']==pytest.approx(58.85137249)
    forged = deepcopy(ready()['result'])
    forged['metrics'][0]['value']=51
    with pytest.raises(ValueError):
        validate_result(forged)


def test_structured_retry_sends_same_canonical_input():
    state = ask(CHOICES['basis']['operations'],operator())
    rows = checklist(state,REGIONS)
    prompt = to_question(rows,dict(energy=2_000_000,income_rate=260,cost_rate=160,fixed=40_000_000,year=2026))
    updated = ask(prompt,state)
    assert work(updated)['threshold']==20


def test_pending_region_renders_analysis_and_keeps_follow_up_available(monkeypatch,tmp_path):
    from streamlit.testing.v1 import AppTest
    from clicomap.dashboard import conversation_workspace as ui
    from clicomap.dashboard.conversation_history import HistoryStore, new_id

    monkeypatch.setattr(ui,'_settings',lambda:(None,False))
    monkeypatch.setattr(ui,'_resources',lambda:({'regions':REGIONS},[]))
    owner = new_id()
    monkeypatch.setattr(ui,'browser_profile',lambda:dict(id=owner,persistent=True))
    monkeypatch.setattr(ui,'HistoryStore',lambda *args:HistoryStore(tmp_path/'history.sqlite3'))
    app = AppTest.from_string('from clicomap.dashboard.conversation_workspace import render\nrender()',
                              default_timeout=35).run()
    app.chat_input(key='cw_message').set_value(QUESTION).run()
    assert not app.exception and app.session_state['cw_view']=='결과'
    assert len(app.chat_input)==1
    next(button for button in app.button if button.label==CHOICES['perspective']['operator']).click().run()
    assert not app.exception and any('초기 투자비까지' in row.value for row in app.caption)
