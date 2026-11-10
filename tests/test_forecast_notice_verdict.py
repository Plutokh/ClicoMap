from clicomap.assistant.forecast_notice_operation_question import requested
from clicomap.reporting.forecast_notice_comparison_answer import answer


def test_forecast_lens_reads_followup_without_interpreting_policy_edits():
    parent = dict(action_rule_review={'view': 'advance', 'advance': {'notice_query': 'x', 'notice_search_query': 'y'}})
    first = requested('후보 3번에서 이틀 전 고농도일의 예보 범위 포함률이 더 높은 쪽이 더 많이 대응했어?', None, parent)
    assert (first['case'], first['skill_horizon'], first['skill_high'], first['skill_metric']) == (3, 2, True, 'coverage')
    old = dict(forecast_operation_pair=first, notice_scope={'notice_weight': True})
    follow = requested('그럼 전날 전체 관측일만 보면?', old)
    assert (follow['case'], follow['skill_horizon'], follow['skill_high'], follow['skill_metric']) == (3, 1, False, 'coverage')
    follow = requested('과소예측은?', old)
    assert (follow['case'], follow['skill_horizon'], follow['skill_high'], follow['skill_metric']) == (3, 2, True, 'underprediction')
    follow = requested('전날과 이틀 전 예보 둘 다 보면?', old)
    assert follow['skill_horizon'] is None and follow['skill_high']
    follow = requested('그럼 이틀 전 고농도일의 구간 점수는?', old)
    assert (follow['skill_horizon'], follow['skill_high'], follow['skill_metric']) == (2, True, 'interval')
    assert requested('차량 운행제한도 전날 관측으로 바꾸면 대응 차이?', old) is None
    assert requested('예산을 8억으로 바꾸고 이틀 전 포함률이 더 높은 쪽의 대응을 비교해줘', old) is None
    assert requested('2025년 전체도 비교해줘', old) is None


def _report(*, change=-1.25, second_change=2.5, second_served=5, second_range=(-0.1, 2.8)):
    def row(delta, bounds):
        return {'scores': {False: {'evidence': {'rows': [dict(metric='mae', change=delta, range=bounds, unit='µg/m³')]}}}}

    return {'case': 3, 'budget': 552_000_000, 'high': 12, 'changed': [None] * 4,
            'cases': [dict(name='Timestral PM', served=5, spending=60_000_000),
                      dict(name='비선형 회귀', served=second_served, spending=70_000_000)],
            'response_overlap': {'both': 3, 'first_only': 2, 'second_only': second_served - 3, 'neither': 10 - second_served},
            'skill': {1: row(change, (-2.0, -0.5)), 2: row(second_change, second_range)}}


def test_answer_distinguishes_a_reversal_and_equal_totals_with_different_dates():
    report = _report()
    text = answer(report, {})
    assert '공지를 바꾸' not in text
    assert '둘 다 대응한 날은 3일' in text and '비선형 회귀만 대응한 날은 2일' in text
    assert '1.25µg/m³ 낮았습니다' in text and '2.50µg/m³ 낮았습니다' in text
    assert '예보를 낸 시점에 따라 순서가 달랐습니다' in text
    assert '**주의사항** 이틀 전' in text
    assert '조치별 판정이나 비용이 달라진 기록 4건' in answer(report, {'view': 'dates'})


def test_answer_links_the_requested_metric_without_claiming_policy_impact():
    report = _report(second_served=7)
    text = answer(report, {'skill_horizon': 1})
    assert '다른 예보에서 더 많았습니다' in text and '**주의사항**' not in text
    text = answer(report, {'skill_horizon': 2})
    assert '해당 예보의 모의 대응일도 더 많았습니다' in text and '**주의사항**' in text
    assert '10,000,000원 적었습니다' in text
    report['skill'][2]['scores'][False]['evidence']['rows'].append(dict(metric='coverage', change=12.5, range=None, unit='%p'))
    text = answer(report, {'skill_horizon': 2, 'skill_metric': 'coverage'})
    assert 'Timestral PM 쪽이 12.50%p 높았습니다' in text and '**주의사항**' in text
    report['skill'].pop(2)
    assert '이 시행안이 사용한 예보는 전날 기준입니다' in answer(report, {'skill_horizon': 2})
