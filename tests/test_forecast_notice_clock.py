import csv
from io import StringIO

from streamlit.testing.v1 import AppTest

from clicomap.assistant.forecast_notice_clock_question import BACK, requested
from clicomap.planning.forecast_advance_commitment import Terms
from clicomap.reporting.forecast_notice_clock import counterfactual, export


def test_clock_scope_requires_notice_context_and_never_accepts_a_budget_edit():
    origin = {'notice_scope': {'notice_operation': {}},
              'forecast_operation_pair': {'case': 3, 'models': ['timestral_pm', 'boosted_pm']}}
    assert requested('하루 일찍 판단하면?', None) is None
    assert requested('하루 일찍 판단하면? 예산은 8억원으로', origin) is None
    first = requested('하루 일찍 판단하면?', origin)
    assert first['clock_scope']['notice_clock'] == {'case': 3, 'models': ['timestral_pm', 'boosted_pm'],
                                                   'action': None, 'mode': None}
    direct = requested('도로 살수 전날과 이틀 전 관측 예보로 대응 비교해줘', origin)
    assert direct['clock_scope']['notice_clock']['action'] == 'water'
    assert direct['clock_scope']['notice_clock']['mode'] == 'observation'
    assert requested('후보 7번', direct)['clock_scope']['notice_clock']['case'] == 7
    assert requested('시점 비교 예보: Timestral 예산 8억으로 바꿔줘', direct) is None
    assert requested('시점 비교 예보: Timestral', direct)['clock_scope']['notice_clock']['models'] == ['timestral_pm']
    assert requested(BACK, direct) == {'back': True}


def test_counterfactual_respects_information_availability_and_only_changes_one_action():
    terms = {'traffic': Terms(2, 10, 5), 'water': Terms(1, 4, 2, refund_delay_days=3)}
    clocks = {'traffic': 2, 'water': 1}
    observation = counterfactual(clocks, terms, 'water', 'observation')
    assert observation['clocks'] == {'traffic': 2, 'water': 2} and observation['terms'] == terms
    assert counterfactual(clocks, terms, 'water', 'commitment')['both']
    both = counterfactual(clocks, terms, 'water', 'both')
    assert both['terms'] == {'traffic': terms['traffic'], 'water': Terms(2, 4, 2, refund_delay_days=3)}
    assert both['clocks'] == observation['clocks']
    commitment = counterfactual(observation['clocks'], terms, 'water', 'commitment')
    assert commitment == dict(both, clock_before=2)
    assert '전날 관측' in counterfactual(clocks, terms, 'traffic', 'observation')['prompt']
    assert '더 앞당길 수 없습니다' in counterfactual(clocks, terms, 'traffic', 'commitment')['prompt']
    assert clocks == {'traffic': 2, 'water': 1} and terms['water'].lead_days == 1


def test_single_screen_can_open_dated_evidence_and_export_it(monkeypatch):
    def row(clock, status, spending):
        return dict(signal=50 if clock==1 else 55, ledger=dict(decision_day='2026-01-02', as_of=f'2026-01-0{3-clock}',
                    status=status, spent_krw=spending, hold_krw=4, refund_krw=0))

    timing = dict(case=3, budget=500, high=7, action='water', mode='observation', recheck=True, clock_before=1, has_target=False,
                  clock_after=2, lead_before=1, lead_after=1,
                  models=[dict(name='Timestral PM', before=dict(high=1,ordinary=2,spent_krw=40),
                               after=dict(high=2,ordinary=2,spent_krw=48))],
                  changed=[dict(day='2026-01-03', action='water', model='Timestral PM', observed=61., high=True,
                                before=row(1,'rule',0), after=row(2,'responded',8))])
    rows = list(csv.DictReader(StringIO(export(timing).decode('utf-8-sig'))))
    assert [row['판정'] for row in rows] == ['경보 기준 미충족', '시행']
    assert [row['마지막 사용 관측'] for row in rows] == ['2026-01-02','2026-01-01']
    monkeypatch.setattr('clicomap.dashboard.forecast_notice_clock_view.resolve',
                        lambda *_: ('result',dict(budget=500,clock_review=timing),()))
    app = AppTest.from_string('import streamlit as st\n'
                              'from clicomap.dashboard.forecast_notice_clock_view import render\n'
                              'render(st.session_state.doc, st.session_state.choice, "case")',
                              default_timeout=60)
    app.session_state['doc'] = dict(region_name='당진', start='2026-01-01', end='2026-01-03')
    app.session_state['choice'] = {'clock_scope': {}}
    app.run()
    assert not app.exception
    assert [item.label for item in app.get('download_button')] == ['시점 차이 CSV']
    assert list(app.dataframe[0].value.columns) == ['예보','고농도일','평상시','순집행액']
    app.segmented_control[0].set_value('달라진 날').run()
    assert not app.exception
    assert list(app.dataframe[0].value.columns) == ['조건','확정일 / 관측일','예보값','판정','순집행액']
