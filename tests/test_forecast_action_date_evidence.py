import csv
from copy import deepcopy
from io import StringIO

from clicomap.assistant.conversation import respond
from clicomap.assistant.forecast_action_rule_question import DATE_LIST, _dates, resolve
from clicomap.assistant.forecast_policy_budget_question import CONFIRM_LAST
from clicomap.dashboard.forecast_action_source_view import export
from clicomap.reporting.forecast_action_rule_replay import CUSTOM, date_evidence
from portfolio_support import resources


def test_dangjin_changed_date_explains_signal_and_spend_separately(monkeypatch):
    opening = (
        '충남 당진시 2026년 1월부터 4월까지 보관 예측으로 PM2.5 35µg/m³ 초과일 대응. '
        '차량 운행제한 일당 2천만원, 도로 살수 일당 800만원. 도로 살수 발동 기준 55µg/m³ 이상. '
        '차량 운행제한은 평일에만, 도로 살수는 주말에만 시행해줘. 같은 날 여러 조치 시행, 차량 운행제한 우선. '
        '이틀 전 관측까지, 예산 5억원, Timestral과 최신 관측 유지 모형 비교. '
        '분할 지급: 2026-01-01 2억원, 2026-03-01 3억원. 예측 상한 기준. '
        '차량 운행제한은 최신 관측 유지, 도로 살수는 Timestral로 비교해줘.'
    )
    inputs = resources()
    inputs['regions'].append(dict(code='44270', name='충청남도 당진시'))
    state = respond(None, opening, inputs, today='2026-11-09')
    assert state['result'], state['clarification']
    frozen = deepcopy(state['result'])

    def unexpected(*args, **kwargs):
        raise AssertionError('Date explanations use the same sealed forecasts and policy')

    monkeypatch.setattr('clicomap.reporting.regional_forecast.build', unexpected)
    monkeypatch.setattr('clicomap.assistant.provider.request_json', unexpected)

    def ask(question):
        nonlocal state
        state = respond(state, question, inputs, today='2026-11-09', use_llm=True, config=object())
        assert state['result'] == frozen
        return state['messages'][-1]['content']

    def view():
        return resolve(frozen['document'], state['forecast_context']['replay_choice'])

    ask('3억 2천만 원으로 비교해줘')
    ask(CONFIRM_LAST)
    ask('공통 최신 관측 유지와 달라진 날')
    answer = ask('3월 28일에는 왜 달라졌어?')
    assert '실측 PM2.5는 39.03' in answer and '55µg/m³ 이상' in answer
    assert '47.3203' in answer and '55.7324' in answer and '경보 기준 미충족' in answer
    status, value, _ = view()
    assert (status, value['reference'], value['result']['budget']) == ('dates', 'persistence', 320_000_000)
    assert len(value['rows']) == 1
    entries = list(csv.DictReader(StringIO(export(status, value, '당진').decode('utf-8-sig'))))
    water = next(row for row in entries if row['조치'] == '도로 살수')
    assert water['사용 가능 관측일'] == '2026-03-26'
    assert water['공통 실측 분류 기준'] == '35µg/m³ 초과' and water['조치 발동 기준'] == '55µg/m³ 이상'
    assert water['공통 집행 가능액(원)'] == '' and water['조치별 집행 가능액(원)'] == '16000000'
    assert water['공통 동의 수'] == '' and float(water['공통 경보 값(µg/m³)']) < 55
    assert float(water['조치별 경보 값(µg/m³)']) > 55
    assert water['조치 하루 비용(원)'] == '8000000' and water['조치 변경 근거'] == '경보 기준 미충족'

    answer = ask('2026-04-05 근거 보기')
    assert '집행 가능액 0원이 하루 비용 8,000,000원보다 적었습니다' in answer
    assert '미충족' not in answer
    status, value, _ = view()
    row, = value['rows']
    evidence = date_evidence(value['result'], value['reference'], row, 'water')
    assert evidence['cause'] == 'budget'
    assert all(evidence[side]['forecast'] > 55 for side in ('before', 'after'))
    assert evidence['before']['available'] == 16_000_000 and evidence['after']['available'] == 0

    assert '시행한 조치가 같습니다' in ask('2026-03-27 근거 보여줘')
    assert '관측·보관 예보가 없습니다' in ask('2026-12-01 근거 보여줘')
    assert '달력에 있는 날짜' in ask('2026년 2월 30일에는 왜 바뀌었어?')
    assert '3일의 조치' in ask(DATE_LIST)
    assert len(view()[1]['rows']) == 3


def test_yearless_date_prompts_and_agreement_records_votes_instead_of_a_forecast():
    def day(date, votes, status, available):
        return dict(date=date, observed=58, observed_event=True, latest_observation_date=date,
                    actions={'water': status}, action_cash={'water': {'available_krw': available}} if available else {},
                    votes={'water': votes})

    old = [day('2025-04-05', 1, 'rule', None), day('2026-04-05', 1, 'rule', None)]
    new = [day('2025-04-05', 2, 'responded', 8), day('2026-04-05', 2, 'responded', 8)]
    result = dict(
        required=2, action_triggers={'water': '55µg/m³ 이상'},
        budget_request={'actions': [dict(action='water', daily_cost_krw=8)]},
        variants={'point': dict(daily=old, rules={'water': 'point'}),
                  CUSTOM: dict(daily=new, rules={'water': 'upper'})},
    )
    status, _, choices = _dates(result, 'point', '04-05')
    assert status == 'prompt' and choices == ('2025-04-05 근거 보기', '2026-04-05 근거 보기')
    status, value, _ = _dates(result, 'point', '2026-04-05')
    assert status == 'dates'
    proof = date_evidence(result, 'point', value['rows'][0], 'water')
    assert proof['before']['forecast'] is None and proof['after']['forecast'] is None
    assert proof['before']['votes'] == 1 and proof['after']['votes'] == proof['after']['required'] == 2
