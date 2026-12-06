import csv
from copy import deepcopy
from io import StringIO

from clicomap.assistant.conversation import respond
from clicomap.assistant.forecast_action_rule_question import resolve
from clicomap.dashboard.forecast_notice_search_view import export, scenario_question
from portfolio_support import ADVANCE_OPENING, resources


def test_notice_candidates_are_compared_on_common_archived_models_and_constraints(monkeypatch):
    data = resources()
    data['regions'].append(dict(code='44270', name='충청남도 당진시'))
    first = respond(None, ADVANCE_OPENING + ' 환급은 취소 후 3일 뒤.', data, today='2026-11-10')
    saved = deepcopy(first['result'])

    def unexpected(*args, **kwargs):
        raise AssertionError('Model combinations must use the already frozen archive')

    monkeypatch.setattr('clicomap.reporting.regional_forecast.build', unexpected)
    monkeypatch.setattr('clicomap.assistant.provider.request_json', unexpected)

    def ask(state, query):
        answer = respond(state, query, data, today='2026-11-10', use_llm=True, config=object())
        assert answer['result'] == saved
        status, value, _ = resolve(saved['document'], answer['forecast_context']['replay_choice'])
        assert status == 'advance', value
        return answer, value

    notices, _ = ask(first, '차량 운행제한은 3월 31일 중단한다고 3월 30일에 공지하고, '
                            '도로 살수는 4월 4일부터 5일까지 중단한다고 4월 4일에 공지하면?')
    saved_search, selected = ask(notices, '공지일 후보 비교: 차량 운행제한 3월 28일부터 31일까지, 도로 살수 4월 2일부터 4일까지. '
                                          '고농도 최소 12일, 평상시 최대 11일, 취소 비용 최소')
    assert selected['notice_search']['feasible'] == 12
    across, view = ask(saved_search, '같은 공지일 후보를 예보별로 비교해줘')
    constrained = view['notice_search']
    assert set(constrained['models']) == {'persistence', 'ridge_pm', 'boosted_pm', 'timestral_pm'}
    assert constrained['omitted'] == ['기존 기상 선택'] and constrained['feasible'] == 0
    updated, view = ask(across, '공지 후보에서 고농도 최소 8일, 평상시 최대 14일')
    result = view['notice_search']
    assert len(result['rows']) == result['feasible'] == 12
    assert all(row['feasible'] == all(model['feasible'] for model in row['by_model'].values()) for row in result['rows'])
    first_case = result['rows'][0]
    assert first_case['fee_krw'] == min(row['fee_krw'] for row in result['rows']) == 0
    assert first_case['high'] == min(row['high'] for row in first_case['by_model'].values())
    assert first_case['ordinary'] == max(row['ordinary'] for row in first_case['by_model'].values())
    assert first_case['spent_krw'] == max(row['spent_krw'] for row in first_case['by_model'].values())
    applied, _ = ask(updated, scenario_question(result['notices'], first_case['dates']))
    _, independent = ask(applied, '같은 공지 조건에서 예보별 결과를 비교해줘')
    for row in independent['model_review']['rows']:
        candidate = first_case['by_model'][row['model']]
        assert {key: candidate[key] for key in ('high', 'ordinary', 'spent_krw')} == row['after']
        assert candidate['fee_krw'] == row['cancellation']['retained']
    files = list(csv.DictReader(StringIO(export(result, view['amount']).decode('utf-8-sig'))))
    assert len(files) == (12 + 1) * 5
    assert {row['예보'] for row in files if row['구분'] == '1'} == {
        '예보별 최저·최고', 'Timestral PM', '선형 회귀', '비선형 회귀', '최신 관측 유지'}
    _, returned = ask(updated, '기준 예보 후보 비교')
    assert 'models' not in returned['notice_search'] and returned['notice_search']['settings'] == result['settings']
