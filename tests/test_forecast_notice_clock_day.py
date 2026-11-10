import csv
from io import StringIO

from streamlit.testing.v1 import AppTest

from clicomap.assistant.forecast_notice_clock_day_question import command, requested, select_day, variant_for
from clicomap.reporting.forecast_notice_clock_day import export, summarize


def test_dated_followup_recognizes_scope_and_requires_an_actual_date():
    parsed = requested('비선형 회귀 기준 동시 변경안에서 2월 14일 도로 살수는 왜 시행하지 않았어?')
    assert parsed == dict(parts=[2,14],action='water',model='boosted_pm',variant='changed')
    assert requested('기존안에서 그날 예산이 부족했어?',parsed) == dict(parsed,variant='base')
    assert requested('그날은 왜 시행하지 않았어?')['parts'] == []
    assert requested('2월 14일은 왜 예산이 부족했어? 예산을 8억으로 변경',parsed) is None
    assert requested(command('2026-02-14','water','Timestral PM')) == dict(
        parts=[2026,2,14],action='water',model='timestral_pm',variant=None)
    observations = {'2025-02-14':(50.,True),'2026-02-14':(61.,True)}
    assert select_day(observations,parsed)[0] is None
    assert select_day(observations,dict(parsed,parts=[2026,2,14]))[0]=='2026-02-14'
    assert variant_for(dict(parsed,variant='water'),True,('traffic','water'))=='second'
    assert variant_for(dict(parsed,variant='base'),False,'water')=='before'


def test_focused_view_exposes_the_true_stage_amount_and_keeps_the_other_variants():
    day = '2026-02-14'
    base = dict(signal=61.,trigger='55µg/m³ 이상',observed=61.3,
                ledger=dict(status='rule',spent_krw=0,decision_day='2026-02-13',as_of='2026-02-13'))
    funds = dict(date=day,accounts=('shared',),required_krw=4_000_000,available_krw=3_000_000,
                 paid_krw=200_000_000,unreleased_krw=300_000_000,held_other_krw=0,
                 held_self_krw=4_000_000,pending_refund_krw=0,spent_krw=193_000_000)
    changed = dict(base, ledger=dict(status='service_release',spent_krw=2_000_000,decision_day='2026-02-12',
                                     as_of='2026-02-12',cash_evidence=dict(service=funds)))
    report = dict(evidence_day=day,day_observed=61.3,case=3,budget=500_000_000,
                  day_focus=dict(model=None,side='after',action='water'),action='water',
                  models=[dict(model='boosted_pm',name='비선형 회귀',day_records={'water':dict(before=base,after=changed)})])
    content = summarize(report)
    assert '시점 변경안' in content and '4,000,000원이 필요했고 3,000,000원을 쓸 수' in content
    assert '300,000,000원' in content
    rows = list(csv.DictReader(StringIO(export(report).decode('utf-8-sig'))))
    assert [row['변경안'] for row in rows]==['기존','시점 변경안']
    assert rows[1]['확인 단계']=='시행 직전' and rows[1]['가용액(원)']=='3000000'
    assert rows[0]['판정']=='경보 기준 미충족'

    app = AppTest.from_string('import streamlit as st\n'
                              'from clicomap.dashboard.forecast_notice_clock_day_view import render\n'
                              'render(st.session_state.report, "case")',default_timeout=60)
    app.session_state['report'] = report
    app.run()
    assert not app.exception
    assert list(app.dataframe[0].value['추가 필요 / 가용'])==['잔액 확인 없음','4,000,000원 / 3,000,000원']
    assert [item.label for item in app.get('download_button')]==['날짜 근거 CSV']
