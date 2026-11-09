import csv
import io

from clicomap.assistant.conversation import respond
from clicomap.assistant.forecast_policy_budget_question import COMPARE_TOP_UP, CONFIRM_LAST, CONFIRM_SHARED, KEEP_TOP_UP
from clicomap.dashboard.forecast_policy_budget_view import comparison_csv, csv_report
from clicomap.planning.forecast_budget_frontier import Day, Offer, Outcome, plateaus
from clicomap.planning.forecast_budget_review import compare_top_up, review
from portfolio_support import resources


QUESTION = ('울산 남구 2026년 1월부터 4월까지 보관 예측으로 공통 평가 기준 PM2.5 35µg/m³ 초과일 때 대응 일정을 비교해줘. '
            '차량 운행제한과 도로 살수. 차량 운행제한은 일당 2천만원, 도로 살수는 일당 800만원. '
            '도로 살수 발동 기준 55µg/m³ 이상. 하루 지연, 예측 상한 기준, 예산 5억원, Timestral만. '
            '같은 날 여러 조치 시행. 차량 운행제한 우선. 차량 운행제한은 평일에만, 도로 살수는 주말에만 시행해줘.')
RESERVE = '총예산 5억원 중 도로 살수 전용 재원 8천만원. 부족하면 공통 예산으로 보태줘.'
PAYOUT = ('분할 지급: 2026-01-01 공통 1억2000만원, 2026-01-01 도로 살수 전용 재원 4천만원, '
          '2026-03-01 공통 3억원, 2026-04-01 도로 살수 전용 재원 4천만원')
TARGET = '현재 예산 안에서 고농도일 2일 이상 대응하고 평상시 대응 12일 이하라면 최소 예산이 얼마야?'


def ask(state, text, **options):
    return respond(state, text, resources(), today='2026-11-09', **options)


def test_adjusting_the_final_shared_installment_preserves_later_reserved_cash_and_top_up_policy():
    days = [Day('1', False, (Offer('water', 6),)), Day('2', True, (Offer('water', 6),)),
            Day('3', True, (Offer('water', 4),))]
    reserved = [('1', 'water', 4), ('3', 'water', 4)]
    installments = [('1', 1), ('2', 4)]
    actual = plateaus(days, 9, 13, installments, reserved_releases=reserved)
    assert actual == [(9, 9, Outcome(1, 0, 4, (('shared', 0), ('water', 4)))),
                      (10, 13, Outcome(2, 0, 10, (('shared', 2), ('water', 8))))]
    only = plateaus(days, 9, 13, installments, reserved_releases=reserved, top_up=False)
    assert only == [(9, 13, Outcome(1, 0, 4, (('shared', 0), ('water', 4))))]


def test_comparing_the_same_budget_separates_funding_rules_and_feasibility():
    import pandas as pd
    from clicomap.planning.forecast_decision import DEFAULT, replay_portfolio

    days = ['2026-01-01', '2026-01-02', '2026-01-03']
    frame = pd.DataFrame(dict(date=pd.to_datetime(days), observed=[20, 45, 45], previous=[20, 20, 45],
                              predicted=[40, 40, 40], horizon=[1, 1, 1]))
    actions = [dict(action='water', daily_cost_krw=6, trigger=None),
               dict(action='traffic', daily_cost_krw=1, trigger=dict(threshold=100, operator='gt'))]
    releases = [dict(date=date, account=account, amount_krw=amount) for date, account, amount in (
        (days[0], 'shared', 1), (days[0], 'water', 4), (days[1], 'shared', 4), (days[2], 'water', 4))]
    funding = dict(reserves_krw={'water': 8}, top_up='dedicated')
    stats, daily = replay_portfolio(frame, DEFAULT, 13, 'point', actions, 'parallel', funding=funding, releases=releases)
    ids = dict(model='archive', rule='point', plan_id='joint_reserved')
    replay = dict(request=dict(budget_krw=13, rules=['point'], actions=actions, allocation='parallel', funding=funding, releases=releases),
                  scenarios=[dict(**ids, **stats, label='보관 예보', plan='전용액 적용')], daily=[dict(**ids, **day) for day in daily])
    data = compare_top_up(replay, 'point', 2, 0)
    assert not data['confirmed'] and [case['top_up'] for case in data['cases']] == [True, False]
    allow, restrict = [case['rows'][0] for case in data['cases']]
    assert (allow['first_budget'], restrict['first_budget']) == (12, None)
    assert [row['by_method_at_cap']['보관 예보'].events for row in (allow, restrict)] == [2, 1]
    exported = list(csv.DictReader(io.StringIO(comparison_csv(data, '합성 사례').decode('utf-8-sig'))))
    assert {row['같은 총예산(원)'] for row in exported} == {'13'}
    assert {row['공통 보충']: row['최소 총예산(원)'] for row in exported} == {'허용': '12', '제한 · 기존': ''}


def test_signed_reserved_replay_requires_the_matching_confirmation_and_exports_separate_accounts(monkeypatch):
    state = None
    for text in (QUESTION, RESERVE, PAYOUT):
        state = ask(state, text)
        assert state['result'], state['clarification']
    original = state['result']
    replay = original['document']['policy_replay']
    assert replay['request']['funding'] == dict(reserves_krw={'water': 80_000_000}, top_up='shared')
    assert replay['request']['releases'][-1]['date'] == '2026-04-01'

    def forbidden(*args, **kwargs):
        raise AssertionError('Budget review only uses the signed daily replay')

    monkeypatch.setattr('clicomap.reporting.regional_forecast.build', forbidden)
    monkeypatch.setattr('clicomap.assistant.provider.request_json', forbidden)
    no_target = ask(state, COMPARE_TOP_UP, use_llm=True, config=object())
    assert no_target['result']==original and '최소 며칠' in no_target['messages'][-1]['content']
    pair_pending = ask(no_target, '2일 이상, 평상시 12일 이하', use_llm=True, config=object())
    assert pair_pending['forecast_context']['replay_choice']['compare_top_up']
    assert '두 규칙을 비교' in pair_pending['messages'][-1]['content']
    pair = ask(pair_pending, CONFIRM_SHARED, use_llm=True, config=object())
    assert pair['result']==original and pair['revision']==state['revision']
    assert '허용 시' in pair['messages'][-1]['content'] and '제한 시' in pair['messages'][-1]['content']
    assert not ask(pair, KEEP_TOP_UP)['forecast_context']['replay_choice']['compare_top_up']
    pending = ask(state, TARGET, use_llm=True, config=object())
    assert '마지막 공통 지급액만' in pending['messages'][-1]['content']
    generic = ask(pending, CONFIRM_LAST)
    assert '마지막 공통 지급액만' in generic['messages'][-1]['content']
    complete = ask(pending, CONFIRM_SHARED, use_llm=True, config=object())
    assert complete['result'] == original and complete['revision'] == state['revision']
    data = review(replay, 'upper', 2, 12)
    assert data['final_payment'] == '2026-03-01' and data['lower'] == 200_000_000 and data['reserve_total'] == 80_000_000
    assert len(data['rows']) == 1 and '전용 재원' in data['rows'][0]['plan']
    first = data['rows'][0]['first_budget']
    assert first is not None and f'공통 예산 {first - 80_000_000:,}원' in complete['messages'][-1]['content']
    detail = list(data['rows'][0]['by_method'].values())[0]
    assert sum(dict(detail.funding_spent).values()) == detail.spent <= first
    rows = list(csv.DictReader(io.StringIO(csv_report(data, '울산 남구').decode('utf-8-sig'))))
    item = next(row for row in rows if row['구분']=='최소 예산에서의 가상 집행')
    assert item['최소 공통 예산(원)']==str(first - 80_000_000)
    assert item['금액을 바꾼 지급일']=='2026-03-01'
    assert item['가정 공통 집행액(원)']==str(dict(detail.funding_spent)['shared'])
    assert item['고정 전용액(조치별 원)']=='도로 살수=80000000'
    assert '2026-04-01 도로 살수=40000000' in item['고정 지급(날짜·재원·원)']
    assert '2026-03-01' not in item['고정 지급(날짜·재원·원)']
    followup = ask(complete, '평상시 대응 10일 이하로 바꿔줘')
    assert followup['result'] == original and followup['forecast_context']['replay_choice']['confirm_funding']


def test_the_reserved_budget_panel_confirms_and_displays_the_minimum(monkeypatch):
    from streamlit.testing.v1 import AppTest
    from clicomap.dashboard import conversation_workspace as ui

    monkeypatch.setattr(ui, '_settings', lambda: (None, False))
    monkeypatch.setattr(ui, '_resources', lambda: (resources(), []))
    app = AppTest.from_string('from clicomap.dashboard.conversation_workspace import render\nrender()', default_timeout=90).run()
    for text in (QUESTION, RESERVE, PAYOUT, TARGET):
        app.chat_input(key='cw_message').set_value(text).run()
        assert not app.exception
    next(item for item in app.button if item.label=='전용액 유지 · 공통액만 조정').click().run()
    assert not app.exception and any('2026-03-01 공통 지급액만 조정' in item.value for item in app.caption)
    table = next(item.value for item in app.dataframe if '최소 총예산' in item.value)
    assert len(table) == 1 and '공통' in table.iloc[0]['최소 총예산']
    next(item for item in app.button if item.label=='공통 보충 비교').click().run()
    assert not app.exception and any(item.value=='공통 보충 규칙 비교' for item in app.subheader)
    table = next(item.value for item in app.dataframe if '공통 보충' in item.value)
    assert table['공통 보충'].tolist()==['허용 · 기존', '제한']
    assert [item.label for item in app.get('download_button')]==['비교 결과 저장']
