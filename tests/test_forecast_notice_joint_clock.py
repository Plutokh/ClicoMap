import csv
from io import StringIO

from streamlit.testing.v1 import AppTest

from clicomap.assistant.conversation import respond
from clicomap.assistant.forecast_action_rule_question import resolve as action_resolve
from clicomap.assistant.forecast_notice_clock_question import BACK, JOINT, pair_command, requested
from clicomap.assistant.forecast_notice_response_weight_input import resolve
from clicomap.planning.documents import fingerprint
from clicomap.reporting.forecast_notice_joint_clock import SCENARIOS, export, interaction
from portfolio_support import ADVANCE_OPENING, resources


PAIR_QUESTION = '차량 운행제한과 도로 살수의 판단 시점을 각각 바꿀 때와 함께 바꿀 때 비교해줘'


def test_pair_intake_does_not_turn_a_policy_edit_into_a_comparison():
    origin = {'notice_scope': {'notice_operation': {}},
              'forecast_operation_pair': {'case': 3, 'models': ['timestral_pm', 'boosted_pm']}}
    assert requested(PAIR_QUESTION + ' 예산은 8억으로 바꿔줘', origin) is None
    scope = requested(PAIR_QUESTION, origin)
    settings = scope['clock_scope']['notice_clock']
    assert settings['joint'] and settings['actions'] == ['traffic','water']
    assert settings['mode'] is None and settings['case'] == 3
    explicit = requested('차량 운행제한과 도로 살수 예보 관측 시점을 함께 비교해줘',origin)
    assert explicit['clock_scope']['notice_clock']['mode'] == 'observation'
    assert requested(pair_command(['water','traffic']),scope)['clock_scope']['notice_clock']['actions'] == ['water','traffic']
    single = requested('도로 살수 전날과 이틀 전 예보로 대응 비교',scope)
    assert not single['clock_scope']['notice_clock'].get('joint')
    assert requested(BACK,scope) == {'back':True}


def test_four_scenarios_under_the_same_budget_support_chat_and_a_single_result_screen(monkeypatch):
    data = resources()
    data['regions'].append(dict(code='44270', name='충청남도 당진시'))
    cache = {}

    def resolver(doc, choice):
        key = fingerprint(choice)
        if key not in cache:
            cache[key] = action_resolve(doc, choice)
        return cache[key]

    def ask(state, text):
        return respond(state, text, data, today='2026-11-10', use_llm=state is not None,
                       config=object() if state is not None else None, action_review_resolver=resolver)

    opening = ADVANCE_OPENING.replace('차량 운행제한은 이틀 전 관측까지','차량 운행제한은 전날 관측까지')
    opening = opening.replace('차량 운행제한 이틀 전 확정','차량 운행제한 전날 확정')
    state = ask(None, opening+' 환급은 취소 후 3일 뒤.')
    saved, revision = state['result'], state['revision']

    def forbidden(*args, **kwargs):
        raise AssertionError('The fixed-budget comparison uses the saved forecasts and local intake')

    monkeypatch.setattr('clicomap.assistant.provider.request_json', forbidden)
    monkeypatch.setattr('clicomap.reporting.regional_forecast.build', forbidden)
    for text in (
        '차량 운행제한은 3월 31일 중단한다고 3월 30일에 공지하고, 도로 살수는 4월 4일부터 5일까지 중단한다고 4월 4일에 공지하면?',
        '공지일 후보 비교: 차량 운행제한 3월 28일부터 31일까지, 도로 살수 4월 2일부터 4일까지. 고농도 최소 7일, 평상시 최대 23일',
        '같은 후보 예보별 비교',
        'Timestral과 비선형 회귀 중 더 정확한 쪽이 더 많이 대응했어?',
        '후보 3번',
    ):
        state = ask(state,text)
    origin = state['forecast_context']['replay_choice']
    question = ask(state,PAIR_QUESTION)
    assert '어떤 시점을' in question['messages'][-1]['content']
    impossible = ask(question,'예약 확정일을 하루 앞당겨 비교')
    assert '시행 2일 전 확정에 사용할 수 없습니다' in impossible['messages'][-1]['content']
    joint = ask(impossible,'예보와 예약 확정일을 함께 앞당겨 비교')
    choice = joint['forecast_context']['replay_choice']
    doc = saved['document']
    status, value, _ = resolve(doc,choice['clock_scope'],resolver)
    assert status=='result' and value['budget']==500_000_000
    report = value['clock_review']
    assert report['joint'] and report['actions']==('traffic','water') and report['case']==3
    assert joint['result']==saved and joint['revision']==revision and choice['clock_origin']==origin
    assert report['recheck'] and {item['lead_after'] for item in report['timings'].values()}=={2}
    assert [item['model'] for item in report['models']]==['timestral_pm','boosted_pm']
    assert all(tuple(model['scenarios'])==SCENARIOS and model['changed'] for model in report['models'])
    assert any(any(item['interaction'].values()) for item in report['models'])
    for model in report['models']:
        assert model['interaction']==interaction(model['scenarios'])
    for text, scenario in (('차량 운행제한 예보와 예약 확정일을 함께 앞당겨 비교','first'),
                           ('도로 살수 예보와 예약 확정일을 함께 앞당겨 비교','second')):
        one = ask(joint,text)
        _, evidence, _ = resolve(doc,one['forecast_context']['replay_choice']['clock_scope'],resolver)
        assert [item['after'] for item in evidence['clock_review']['models']]==[
            item['scenarios'][scenario] for item in report['models']]
    assert ask(joint,BACK)['forecast_context']['replay_choice']==origin
    episodes = ask(joint,'고농도 첫날과 이틀 안 대응을 비교해줘')
    episode_choice = episodes['forecast_context']['replay_choice']
    assert episode_choice['clock_origin'] == origin
    assert episode_choice['clock_scope']['notice_clock']['episode_view']
    assert episodes['result'] == saved and episodes['revision'] == revision
    assert '두 조치 함께' in episodes['messages'][-1]['content']
    assert '이틀 안 대응' in episodes['messages'][-1]['content']
    _, episode_value, _ = resolve(doc, episode_choice['clock_scope'], resolver)
    episode_report = episode_value['clock_review']
    assert episode_report['episodes']['totals'] == dict(first=10, within_two=10, continued=15)
    assert episode_report['episodes']['cases']['timestral_pm:base'] == dict(first=1, within_two=4, continued=8)
    assert episode_report['episodes']['cases']['boosted_pm:base'] == dict(first=2, within_two=5, continued=8)

    detail = ask(joint,'비선형 회귀에서 2월 14일 도로 살수는 왜 예산이 부족했어?')
    day_choice = detail['forecast_context']['replay_choice']
    assert day_choice['clock_origin']==origin and day_choice['clock_scope']['notice_amount']=='current'
    assert '두 조치 함께' in detail['messages'][-1]['content']
    assert '4,000,000원이 필요했고 3,000,000원을 쓸 수' in detail['messages'][-1]['content']
    _, focused, _ = resolve(doc,day_choice['clock_scope'],resolver)
    day_review = focused['clock_review']
    assert day_review['evidence_day']=='2026-02-14'
    assert [m['scenarios'] for m in day_review['models']]==[m['scenarios'] for m in report['models']]
    for model in day_review['models']:
        assert set(model['day_records']['water'])==set(SCENARIOS)
    prior = ask(detail,'기존안에서 그날은 왜 시행하지 않았어?')
    assert '4,000,000원이 필요했고 0원을 쓸 수' in prior['messages'][-1]['content']
    assert ask(detail,'시점 비교 요약으로 돌아가기')['forecast_context']['replay_choice']==choice
    missing = ask(joint,'그날은 왜 시행하지 않았어?')
    assert '어느 날' in missing['messages'][-1]['content']
    picked = ask(missing,'2월 14일')
    assert picked['forecast_context']['replay_choice']['clock_scope']['notice_clock']['day_focus']['parts']==[2,14]
    assert detail['result']==saved and detail['revision']==revision

    rows = list(csv.DictReader(StringIO(export(report).decode('utf-8-sig'))))
    totals = [row for row in rows if row['범위']=='요약']
    assert len(totals)==10 and all(row['총예산(원)']=='500000000' for row in totals)
    assert len(rows)-len(totals)==4*sum(len(row['changed']) for row in report['models'])
    assert '시행일' in rows[10] and None not in rows[10]
    assert not any(row['범위']=='요약' and row['환급 입금액(원)'] for row in rows)

    app = AppTest.from_string('import streamlit as st\n'
                              'from clicomap.dashboard.forecast_notice_joint_clock_view import render\n'
                              'render(st.session_state.report, "clock", "당진")',default_timeout=60)
    app.session_state['report'] = report
    app.run()
    assert not app.exception and len(app.dataframe[0].value)==4
    assert [button.label for button in app.get('download_button')]==['시점 조합 CSV']
    app.segmented_control[1].set_value('달라진 날').run()
    assert not app.exception and len(app.dataframe[0].value)==4
    app.session_state['report'] = episode_report
    app.segmented_control[1].set_value('고농도 흐름').run()
    assert not app.exception and app.dataframe[0].value['첫날 대응'].iloc[0]=='1/10'
    assert [button.label for button in app.get('download_button')]==['고농도 날짜 근거 CSV']
