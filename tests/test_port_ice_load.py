from copy import deepcopy

import pytest

from clicomap.assistant import provider
from clicomap.assistant.conversation import exports, respond
from clicomap.assistant.conversation_models import validate_result
from clicomap.assistant.structured_retry import checklist, to_question
from clicomap.reporting.calculation_record import build
from clicomap.reporting.model_implementation import method_for
from clicomap.reporting.port_ice_load import summary_columns


REGIONS = [{'code':'46110','name':'전라남도 목포시'},{'code':'46840','name':'전라남도 무안군'}]
INTRO = '전남 목포시입니다. 어선이 접안한 새벽에만 얼음 제조와 하역에 전기를 많이 씁니다. '
OPEN = INTRO+'디젤 장비 교체와 전력 설비 보강을 같은 전력 부하 조건으로 비교해주세요.'
SEASON = '성수기는 10월부터 이듬해 1월입니다.'
PEAK = '성수기 월 공통 전력량 10,000kWh/월, 비수기 월 공통 전력량 2,000kWh/월, 공통 동시 최대 부하 160kW.'
EQUIPMENT = ('장비 교체안 계통 공급 비중 100%, 장비 교체안 계통 가용전력 180kW, 장비 교체안 월 기본료 20만원/월, '
             '장비 교체안 비수기 월 유지비 10만원/월, 장비 교체안 기타 연간 운영비 90만원/년, 장비 교체안 투자비 4천만원.')
GRID = ('전력 보강안 계통 공급 비중 75%, 전력 보강안 계통 동시 최대 부하 100kW, 전력 보강안 계통 가용전력 200kW, '
        '전력 보강안 디젤 가용전력 80kW, 전력 보강안 월 기본료 40만원/월, 전력 보강안 비수기 월 유지비 15만원/월, '
        '전력 보강안 기타 연간 운영비 120만원/년, 전력 보강안 투자비 6천만원.')
RATES = '성수기 전력량 단가 140원/kWh, 비수기 전력량 단가 110원/kWh, 발전 경유 사용 원단위 0.28L/kWh, 경유 단가 1500원/L, 평가기간 3년.'
IDLE = INTRO+'하역이 없는 계절에 유지비가 계속 들면 경제성이 어느 정도 떨어져요?'
EVIDENCE = INTRO+'월별 전력 고지서와 실제 장비 가동시간 중 무엇을 같이 확인해야 하나요?'
FUND = INTRO+'투자비를 항만 사용자와 지자체 부담으로 나눠 보고 싶어요.'


def ask(text,state=None,**options):
    return respond(state,text,{'regions':REGIONS},today='2026-11-22',**options)


def work(state):
    return validate_result(state['result'])['document']['work']


def scenario():
    return ask(RATES,ask(GRID,ask(EQUIPMENT,ask(PEAK,ask(SEASON,ask(OPEN))))))


def test_year_rollover_uses_same_load_and_checks_coincident_kw():
    base=ask(OPEN)
    assert base['route']=='port_ice_load'
    assert base['pending_recheck']['keys']==['start','end']
    final=scenario()
    data=work(final)
    assert data['months']==[10,11,12,1] and data['annual']==56_000
    assert [row['월'] for row in final['result']['tables']['대표월 부하'][:5]]==[10,11,12,1,2]
    a,b=data['plans'].values()
    assert a['capacity_ok'] and b['capacity_ok']
    assert (a['grid_margin'],b['grid_margin'],b['diesel_margin'])==(20,100,20)
    assert (a['annual_cost'],b['annual_cost'],b['fuel'])==pytest.approx((11_460_000,18_600_000,3920))
    assert (a['total'],b['total'])==pytest.approx((74_380_000,115_800_000))
    assert '41,420,000 원' in final['result']['summary']
    result=final['result']
    inputs,steps,outputs=summary_columns(result,build(result))
    assert any('10월, 11월, 12월, 1월' in row.expression for row in inputs)
    assert any('4 × 10,000 + 8 × 2,000 = 56,000 kWh' in row.expression for row in steps)
    assert any('41,420,000 원' in row.expression for row in outputs)
    assert not final.get('pending_recheck')
    assert method_for(result)=='port_ice_load' and 'boardNo=2651' in exports(result)['html']
    invalid=deepcopy(result)
    invalid['metrics'][0]['value']=0
    with pytest.raises(ValueError,match='일치하지'):
        validate_result(invalid)
    infeasible=ask('장비 교체안 계통 가용전력 120kW.',final)
    assert work(infeasible)['plans']['equipment']['capacity_ok'] is False
    assert '공급 여력이 부족' in infeasible['result']['summary']
    assert '보강안과 교체안의 총비용 차이' not in [row['label'] for row in infeasible['result']['metrics']]


def test_offseason_fixed_cost_does_not_assume_no_load():
    start=ask(SEASON,ask(IDLE))
    assert start['pending_recheck']['keys']==['equipment_monthly_base','equipment_idle_om']
    partial=ask('교체안 월 기본료 20만원/월, 교체안 비수기 월 유지비 10만원/월.',start)
    final=ask('보강안 월 기본료 40만원/월, 보강안 비수기 월 유지비 15만원/월.',partial)
    data=work(final)
    assert data['quiet'] is None and data['annual'] is None
    assert [row['quiet_fixed'] for row in data['plans'].values()]==[2_400_000,4_400_000]
    assert '2,000,000 원' in final['result']['summary']
    assert any('8 × (400,000 + 150,000) = 4,400,000 원' in row.expression for row in build(final['result'])[1])
    assert not final.get('pending_recheck')


def test_public_range_and_funding_remain_distinct_from_site_inputs():
    start=ask('성수기 월 얼음 생산량 100톤/월, 성수기 월 제빙 외 전력량 2,000kWh/월.',ask(SEASON,ask(OPEN)))
    proxy=ask('FAO 온대 조각 얼음 제빙 참고값 적용.',start)
    assert work(proxy)['proxy_energy']==[7_000,8_000]
    assert work(proxy)['peak'] is None
    assert next(row for row in proxy['result']['inputs'] if row['label']=='제빙 설비 참고 범위')['source'].endswith('i1883e.pdf')
    assert any('100 × 50~60 + 2,000 = 7,000~8,000' in row.expression for row in build(proxy['result'])[1])
    chosen=ask('제빙 단일 원단위 55kWh/톤.',proxy)
    assert work(chosen)['peak']==7500
    measured=ask('성수기 월 공통 전력량 10,000kWh/월.',chosen)
    assert work(measured)['peak']==10000
    f=ask(FUND)
    ref=ask('공개 목포 북항 지원단지 사업비를 보여주세요.',f)
    assert '379억원' in ref['result']['summary'] and work(ref)['funding']['capital'] is None
    f=ask('대상 투자비 1억원, 항만 사용자 분담률 35%, 지자체 분담률 50%.',f)
    assert work(f)['funding']['unassigned']==15_000_000
    f=ask('국비 분담률 15%.',f)
    assert work(f)['funding']['split']=={'user_share':35_000_000,'city_share':50_000_000,'grant_share':15_000_000}
    for bad in ('항만 사용자 분담률 45%.','지역은 무안군입니다. 대상 투자비 1억 원/월.'):
        held=ask(bad,f)
        assert held['result']==f['result'] and held['fields']==f['fields']
    sourced=ask('전력 보강안의 투자비를 나눠 보고 싶어요.',scenario())
    assert work(sourced)['funding']['capital']==60_000_000 and not work(sourced)['funding']['split']


def test_bill_evidence_and_ambiguous_period_or_power_ask_again():
    informed=ask(EVIDENCE)
    assert informed['fields']['mode']=='evidence'
    assert not informed['result']['metrics'] and '요금적용전력' in informed['result']['summary']
    state=ask(SEASON,ask(OPEN))
    start_only=ask('성수기 시작 월 10월.',ask(OPEN))
    assert start_only['pending_recheck']['keys']==['end']
    assert work(ask('1월입니다.',start_only))['months']==[10,11,12,1]
    retry=to_question(checklist(state,REGIONS),{'peak_energy':7500})
    accepted=ask(retry,state)
    assert work(accepted)['peak']==7500
    for text in ('성수기는 3월부터 이듬해 6월입니다.','성수기 시작 월 13월.','공통 동시 최대 부하 100kWh.'):
        bad=ask(text,accepted)
        assert bad['result']==accepted['result'] and bad['fields']==accepted['fields']
    impossible=ask('공통 동시 최대 부하 1kW.',accepted)
    assert impossible['result']==accepted['result'] and '31일' in impossible['messages'][-1]['content']


def test_pending_start_month_and_new_peak_load_are_both_applied():
    initial=scenario()
    pending=ask('성수기는 9월 15일부터 이듬해 1월까지입니다. 성수기 월 공통 전력량을 12,000kWh/월로 바꿔줘.',initial)
    assert pending['pending_recheck']['keys']==['start'] and pending['result']==initial['result']
    after=ask('9월로 하고 성수기 월 공통 전력량은 13,000kWh/월로 바꿔줘.',pending)
    assert not after['clarification'] and work(after)['months']==[9,10,11,12,1]
    assert work(after)['peak']==13_000 and work(after)['annual']==79_000


@pytest.mark.parametrize(('wording','boundary'),[
    ('성수기 시작 월은 9월 15일부터로 바꿔줘.','start'),
    ('성수기 시작일은 9월 15일이고 종료 월은 1월입니다.','start'),
    ('성수기는 9월부터 이듬해 1월 15일까지입니다.','end'),
])
def test_partial_month_dates_are_not_implicitly_rounded(wording,boundary):
    initial=scenario()
    held=ask(wording,initial)
    assert '달 전체' in held['clarification']['prompt']
    assert held['fields']==initial['fields'] and held['result']==initial['result']
    assert held['pending_recheck']['keys']==[boundary]
    if boundary=='end':
        held=ask('성수기 시작 월은 9월입니다.',held)
        assert held['result']==initial['result'] and held['pending_recheck']['keys']==['end']
    accepted=ask('성수기 시작 월은 9월입니다.' if boundary=='start' else '성수기 종료 월은 1월입니다.',held)
    assert work(accepted)['months']==[9,10,11,12,1]
    assert work(accepted)['annual']==64_000


@pytest.mark.parametrize(('opening','correction','needed','peak','quiet'),[
    ('성수기는 9월 15일부터 이듬해 1월까지입니다. 성수기 월 공통 전력량을 12,000kWh/월로 바꿔줘.',
     '성수기는 9월부터 이듬해 1월까지입니다.',('start',),12_000,2_000),
    ('성수기는 9월부터 이듬해 1월 15일까지입니다. 비수기 월 공통 전력량은 3,000kWh/월로 바꿔줘.',
     '종료 월은 1월입니다.',('end',),10_000,3_000),
    ('성수기 시작일은 9월 15일이고 종료 월은 1월입니다. 성수기 월 공통 전력량은 12,000kWh/월입니다.',
     '9월이요. 성수기 월 공통 전력량 13,000kWh/월.',('start',),13_000,2_000),
    ('성수기는 9월 15일부터 이듬해 1월 15일까지입니다. 성수기 월 공통 전력량 12,000kWh/월.',
     '성수기는 9월부터 이듬해 1월까지입니다.',('start','end'),12_000,2_000),
])
def test_season_confirmation_replays_the_other_supplied_inputs(monkeypatch,opening,correction,needed,peak,quiet):
    from clicomap.dashboard.conversation_history import snapshot

    initial = scenario()
    received = []

    def accept(_prompt,payload,_schema,**_kwargs):
        rows = {row['key']:row for row in payload['source_inputs']}
        assert all(row['quote'] in payload['question'] for row in rows.values())
        assert all('15일' not in row['quote'] for row in rows.values())
        assert set(rows)=={'start','end','quiet_energy' if quiet==3_000 else 'peak_energy'}
        if peak==13_000:
            assert rows['peak_energy']['quote'] in correction and '12,000kWh' not in payload['question']
        received.append(rows)
        return {'input_ids':[row['id'] for row in rows.values()]}

    monkeypatch.setattr(provider,'request_json',accept)
    held = ask(opening,initial,use_llm=True,config=object())
    assert not received and held['fields']==initial['fields'] and held['result']==initial['result']
    assert tuple(held['pending_recheck']['keys'])==needed
    held = snapshot(held,{},held['messages'])['state']
    final = ask(correction,held,use_llm=True,config=object())
    assert len(received)==1 and final['extraction']['interpreter']=='compatible_llm'
    assert not final.get('pending_recheck')
    expected = 5*peak+7*quiet
    assert work(final)['months']==[9,10,11,12,1] and work(final)['annual']==expected
    assert (work(final)['peak'],work(final)['quiet'])==(peak,quiet)
    result = validate_result(final['result'])
    inputs,steps,outputs = summary_columns(result,build(result))
    assert any('9월, 10월, 11월, 12월, 1월' in row.expression for row in inputs)
    assert any(f'5 × {peak:,} + 7 × {quiet:,} = {expected:,} kWh' in row.expression for row in steps)
    assert any(f'{expected:,} kWh' in row.expression for row in outputs)


def test_season_draft_checks_rollover_and_does_not_cross_to_another_site():
    initial = scenario()
    opening = '성수기는 9월부터 이듬해 1월 15일까지입니다. 비수기 월 공통 전력량은 3,000kWh/월로 바꿔줘.'
    held = ask(opening,initial)
    invalid = ask('종료 월은 10월입니다.',held)
    assert invalid['result']==initial['result'] and invalid['fields']==initial['fields']
    assert invalid['pending_recheck']['keys']==['end'] and '이듬해' in invalid['clarification']['prompt']
    assert work(ask('1월이요.',invalid))['annual']==71_000

    changed = ask('지역은 무안군입니다. 성수기는 9월부터 이듬해 1월까지입니다.',held)
    assert changed['fields']['region']=='전라남도 무안군'
    assert 'quiet_energy' not in changed['fields'] and work(changed)['annual'] is None
    assert 'source_draft' not in changed.get('pending_recheck',{})


def test_first_message_can_carry_power_and_region_into_season_confirmation():
    opening = (OPEN+' 성수기는 9월 15일부터 이듬해 1월까지입니다. '
               '성수기 월 공통 전력량 12,000kWh/월, 비수기 월 공통 전력량 2,000kWh/월.')
    held = ask(opening)
    assert held['result'] is None and held['fields']=={} and held['pending_recheck']['keys']==['start']
    final = ask('9월로요.',held)
    assert final['fields']['region']=='전라남도 목포시'
    assert work(final)['annual']==74_000


def test_live_requires_confirmation_before_saving_season(monkeypatch):
    base=ask(OPEN)
    monkeypatch.setattr(provider,'request_json',lambda *_a,**_k:{'input_ids':[]})
    rejected=ask(SEASON,base,config=object(),use_llm=True)
    assert rejected['fields']==base['fields'] and rejected['result']==base['result']
    assert rejected['extraction']['interpreter']=='llm_rejected'

    def accept(_prompt,payload,_schema,**_kwargs):
        assert all(row['quote'] in payload['question'] for row in payload['source_inputs'])
        return {'input_ids':[row['id'] for row in payload['source_inputs']]}

    monkeypatch.setattr(provider,'request_json',accept)
    accepted=ask(SEASON,base,config=object(),use_llm=True)
    assert accepted['extraction']['interpreter']=='compatible_llm' and work(accepted)['months']==[10,11,12,1]


def test_named_bounds_preserve_scope_and_submit_both_values_together(monkeypatch):
    calls = []

    def accept(_prompt,payload,_schema,**_kwargs):
        calls.append(payload['source_inputs'])
        return {'input_ids':[row['id'] for row in calls[-1]]}

    monkeypatch.setattr(provider,'request_json',accept)
    options = dict(config=object(),use_llm=True)
    initial = scenario()
    changed = ask('시작은 11월, 끝은 다음 해 2월로 바꿔줘.',initial,**options)
    assert changed['extraction']['interpreter']=='compatible_llm'
    assert [row['key'] for row in calls[-1]]==['start','end']
    assert work(changed)['months']==[11,12,1,2] and work(changed)['annual']==56_000
    assert changed['history'][-1]['result']==initial['result']
    held = ask('성수기 시작을 10월로 바꾸고, 끝은 이듬해 3월 15일로 바꿔줘.',changed,**options)
    assert len(calls)==1 and held['result']==changed['result']
    assert held['pending_recheck']['keys']==['end']
    final = ask('종료는 3월이에요.',held,**options)
    assert final['extraction']['interpreter']=='compatible_llm'
    assert work(final)['months']==[10,11,12,1,2,3] and work(final)['annual']==72_000
    ambiguous = ask('그럼 종료는 같은 해 2월로, 시작은 11월로 바꿔줘.',final)
    assert ambiguous['result']==final['result'] and ambiguous['pending_recheck']['keys']==['end']
    wrong_year = ask('끝은 같은 해 2월.',final)
    assert wrong_year['result']==final['result'] and wrong_year['pending_recheck']['keys']==['end']


def test_peak_energy_source_is_explicit_and_calculation_record_replays():
    original = scenario()
    components = ask('성수기 월 얼음 생산량 100톤/월, 성수기 월 제빙 외 전력량 2,000kWh/월, 제빙 단일 원단위 55kWh/톤.',original)
    assert components['pending_recheck']['keys']==['peak_basis'] and work(components)['annual']==56_000
    edited = to_question(checklist(components,REGIONS),{'peak_basis':'components'})
    selected = ask(edited,components)
    assert selected['fields']['peak_energy']==10_000 and work(selected)['peak']==7500
    assert work(selected)['annual']==46_000
    result = selected['result']
    inputs,steps,outputs = summary_columns(result,build(result))
    assert [row.label for row in inputs]==[row.label for row in steps]==[row.label for row in outputs]
    assert '100 × 55 + 2,000 = 7,500 kWh/월' in [row.expression for row in steps]
    assert '4 × 7,500 + 8 × 2,000 = 46,000 kWh' in [row.expression for row in steps]
    assert any('다른 산정 기준' in row.get('basis','') for row in result['inputs'])
    meter = ask('기존 계량값으로 돌아가줘.',selected)
    assert work(meter)['annual']==56_000 and meter['fields']['ice_tonnes']==100
