import json
from copy import deepcopy

import pytest

from clicomap.assistant import provider
from clicomap.assistant.conversation import respond
from clicomap.assistant.conversation_models import validate_result
from clicomap.assistant.grounded_reply import applied_ai_inputs
from clicomap.reporting.boundary_traffic import COST, DIRECTION, OBSERVATION
from clicomap.reporting.calculation_record import build as record
from clicomap.reporting.conversation import exports


REGIONS={'regions':[{'code':'11530','name':'서울특별시 구로구'},{'code':'11545','name':'서울특별시 금천구'}]}
PREFIX='서울 구로구입니다. 금천구와 인접한 통행로에서 두 자치구가 규제를 검토합니다. '
OPEN=PREFIX+'구로만 시행할 때와 두 구가 같이 시행할 때 배출 차이를 보고 싶어요.'
DIRECTIONS='같은 도로의 양방향은 구분해주세요.'
PAUSE=PREFIX+'한 구가 단속을 하루 쉬면 인접 구로 우회가 얼마나 늘어요?'
EVIDENCE=PREFIX+'교통량을 구 경계에서 한 번만 세려면 어떤 자료가 필요하나요?'
SPEND=PREFIX+'각 구의 지출과 광역 순감축을 따로 보여주세요.'
PERIOD='평가 3일, 물질 NOx.'
BASE_FORWARD='정방향: 중복 제거 대상 통행 1000대/일, 기존 구로구 2km, 기존 금천구 1km, 우회 구로구 0.5km, 우회 금천구 4km, 기존 계수 1g/km, 우회 계수 1.2g/km.'
BASE_REVERSE='금천구→구로구: 대상 통행 600대/일, 기존 구로구 1.25km, 기존 금천구 1.75km, 우회 구로구 3km, 우회 금천구 1km, 기존 계수 1g/km, 우회 계수 1.2g/km.'
RATES_FORWARD='정방향 구로구 단독: 통행 취소 10%, 우회 30%; 정방향 공동: 통행 취소 20%, 우회 10%.'
RATES_REVERSE='역방향 구로구 단독: 통행 취소 5%, 우회 25%; 역방향 공동: 통행 취소 15%, 우회 5%.'
RATES_B='정방향 금천구 단독: 취소 5%, 우회 40%; 역방향 금천구 단독: 취소 10%, 우회 20%.'
PRICES='구로구 직접비 100만원/일, 금천구 직접비 80만원/일, 공동비 30만원/일, 구로구 공동비 몫 10만원/일.'
READ='2025년 1월 22일 D-24, D-26 방향별 관측을 보여주세요.'
BASE=(OPEN,PERIOD,BASE_FORWARD,BASE_REVERSE,RATES_FORWARD,RATES_REVERSE)


def send(state,text,**opts):
    return respond(state,text,REGIONS,today='2026-11-18',**opts)


def run(*turns,**opts):
    state=None
    for text in turns:
        state=send(state,text,**opts)
    return state


def work(state):
    return state['result']['document']['work']


@pytest.mark.parametrize(('question','phrase'),[
    (OPEN,'첫 지역 단독 시행'),(PAUSE,'어느 지역이 단속을 쉬나요'),(EVIDENCE,'한 번만 셉니다'),(SPEND,'직접 단속비'),
])
def test_corpus_intents_keep_both_districts(question,phrase):
    state=send(None,question)
    assert state['route']=='boundary_traffic'
    assert tuple(state['fields'][key]['code'] for key in ('a','b'))==('11530','11545')
    assert phrase in state['messages'][-1]['content']


@pytest.mark.parametrize('question',[
    '서울 종로구입니다. 도심 두 구역 중 한 곳을 주말에 차 없는 거리로 운영합니다. 도로 외곽으로 통행이 몰려 버스 속도가 느려지는 경우도 반영해주세요.',
    '서울 은평구입니다. 정책 대상은 은평구인데 측정소는 인접 고양시가 더 가깝습니다. 행정 경계와 관측 영향 범위를 어떻게 대조하나요?',
])
def test_opening_does_not_grab_single_district_blocks_or_monitoring_boundary(question):
    assert send(None,question)['route']!='boundary_traffic'


def test_direction_paths_conserve_daily_flow_and_add_signed_increase():
    state=run(*BASE)
    w=work(state)
    assert w['plans']['base']['kg']==pytest.approx(14.4)
    assert w['plans']['a']['reduction']==pytest.approx(-1.8)
    assert w['plans']['both']['reduction']==pytest.approx(1.728)
    for rates in w['daily'].values():
        for direction,daily in rates.items():
            assert sum(daily[key] for key in ('retained','canceled','rerouted'))==state['fields'][direction+':flow']
            assert sum(row['kg'] for row in daily['areas'].values())==pytest.approx(daily['kg'])
    assert all(work(send(state,DIRECTIONS))['plans'][key]==w['plans'][key] for key in w['plans'])


def test_pause_requests_area_then_actual_other_policy_not_a_guess():
    start=run(*BASE,PAUSE)
    assert '어느 지역이' in start['clarification']['prompt']
    waiting=send(start,'구로구')
    assert '금천구 단독 시행' in waiting['clarification']['prompt']
    assert work(waiting)['focus']=='both'
    state=send(waiting,RATES_B)
    w=work(state)
    assert w['plans']['pause']['schedule']=={'both':2,'b':1}
    assert w['plans']['pause']['reduction']==pytest.approx(.306)
    assert w['plans']['pause']['directions']['forward']['reroute_gain']==300
    assert w['plans']['pause']['directions']['reverse']['reroute_gain']==90
    assert '+390대' in state['messages'][-1]['content'] and '-1.422kg' in state['messages'][-1]['content']
    inputs,equations,outs=record(state['result'])
    assert any('1,000 × 10% × 2 + 1,000 × 40% × 1 = 600 대'==row.expression for row in equations)
    assert any('3.81 kg' in row.expression for row in equations)
    assert any(row.expression=='+390대' for row in outs)
    switched=send(state,'금천구 단속 중단 1일.')
    assert work(switched)['plans']['pause']['schedule']=={'both':2,'a':1}
    local=send(state,'역방향: 우회 금천구 0km.')
    assert work(local)['plans']['pause']['areas']['b']['detour_gain']==300
    assert '금천구를 지나는 우회는 **+300대**' in local['messages'][-1]['content']


def test_cost_split_reconciles_and_missing_share_is_not_an_expense_zero():
    state=run(*BASE,PAUSE,'구로구',RATES_B,SPEND)
    assert '공동비' in state['clarification']['prompt']
    result=send(state,PRICES)['result']
    table=result['tables'][COST]
    pause=next(row for row in table if row['시행안']=='단속 중단 포함')
    assert (pause['구로구 부담(원)'],pause['금천구 부담(원)'],pause['그중 공동비(원)'],pause['전체 지출(원)'])==(2_200_000,2_800_000,600_000,5_000_000)
    assert sum(pause[name] for name in ('구로구 부담(원)','금천구 부담(원)'))==pause['전체 지출(원)']
    state=send(state,PRICES.split(', 구로구 공동비')[0]+'.')
    cost=work(state)['plans']['pause']['cost']
    assert cost['total']==5_000_000 and cost['total_by_area']=={'a':None,'b':None}


def test_observed_incomplete_directions_never_become_target_volume():
    state=run(EVIDENCE,READ)
    result=state['result']
    validate_result(result)
    assert not result['tables'][DIRECTION] and not {'forward:flow','reverse:flow'} & state['fields'].keys()
    rows=result['tables'][OBSERVATION]
    assert len(rows)==4
    full=[row for row in rows if row['24시간 합계(대)'] is not None]
    assert [(row['검지기'],row['방향'],row['24시간 합계(대)'],row['원문 행']) for row in full]==[('D-24','유입',37000,6595)]
    assert any(row['검지기']=='D-26' and row['주소 기준 구']=='영등포구' for row in rows)
    assert any('37,000 대' in row.expression for row in record(result)[1])
    assert OBSERVATION in exports(result)['csv'].decode('utf-8-sig')
    validate_result(json.loads(exports(result)['json']))
    invalid=deepcopy(result)
    invalid['tables'][OBSERVATION][0]['24시간 합계(대)']=100
    with pytest.raises(ValueError,match='재현되지'):
        validate_result(invalid)


def test_reject_impossible_mix_and_clear_old_pollutant_coefficients():
    state=run(*BASE)
    reject=send(state,'정방향 공동: 취소 80%, 우회 50%.')
    assert '100%' in reject['clarification']['prompt']
    assert reject['fields']==state['fields']
    changed=send(state,'물질 PM2.5.')
    assert changed['fields']['species']=='PM2.5' and not changed['result']
    assert not any(key.endswith('_factor') for key in changed['fields'])


def test_provider_confirms_exact_candidates_before_applying(monkeypatch):
    omit=False

    def provider_stub(prompt,payload,schema,**opts):
        rows=payload['source_inputs']
        assert all(row['quote'] in payload['question'] for row in rows)
        return dict(input_ids=[row['id'] for row in (rows[:-1] if omit else rows)])

    monkeypatch.setattr(provider,'request_json',provider_stub)
    config=provider.Connection('https://api.groq.com/openai/v1','model','test')
    opts=dict(use_llm=True,config=config)
    accepted=run(*BASE,**opts)
    assert applied_ai_inputs(accepted)==5
    omit=True
    blocked=send(accepted,SPEND,**opts)
    assert blocked['extraction']['interpreter']=='llm_rejected'
    assert blocked['fields']==accepted['fields']
