from copy import deepcopy
from csv import DictReader
from io import StringIO

from streamlit.testing.v1 import AppTest

from clicomap.assistant.conversation import respond
from clicomap.assistant.conversation_models import MODELS
from clicomap.assistant.integrated_policy_tradeoff_question import BACK, OPEN, requested, scope_for
from clicomap.dashboard import conversation_workspace as ui
from clicomap.dashboard.conversation_history import snapshot
from clicomap.planning.integrated_policy import assess, validate
from clicomap.reporting.integrated_policy_tradeoff import build, export
from municipal_support import comparison, context, resources


def _assess(targets=None):
    candidates = []
    for name, nox, sox, cost in (('A', 10, 30, 7), ('B', 20, 10, 5), ('C', 50, None, 4),
                                 ('D', 10, 5, 12), ('E', 90, 90, 25), ('F', None, 15, 8), ('baseline', 0, 0, 0)):
        candidates.append(dict(id=name, name=name, policy='vehicle_restriction', active_days=2,
                               investment=cost, operating=0., savings=0., source='synthetic fixture',
                               effects={species: dict(method='rate', reduction_pct=rate, source='specified rate')
                                        for species, rate in (('NOx', nox), ('SOx', sox)) if rate is not None}))
    request = dict(question='synthetic comparison', region='11680', region_name='서울 강남구', base_year=2023,
                   start='2026-11-10', days=2, years=1, discount_pct=3., price_year=2026, budget_million=20.,
                   primary_pollutant='NOx', minimum_tonnes_by_pollutant=targets or {}, objective='max_reduction', group='short',
                   confirmed=True, candidates=candidates, source_note='synthetic fixture', boundary_note='same area and period')
    return assess(resources()['capss'], request)


def test_partial_evidence_and_hard_constraints_are_distinct_from_pareto_dominance():
    doc = _assess()
    report = build(doc, ['NOx', 'SOx'], 'net')
    rows = {row['name']: row for row in report['rows']}
    assert report['frontier'] == [1, 2]
    assert rows['C']['status'] == 'pending' and rows['C']['issues'] == ['SOx 배출 감축량']
    assert rows['D']['status'] == 'dominated' and rows['D']['better'] == [1, 2]
    assert rows['E']['status'] == 'excluded' and rows['E']['issues'] == ['총지출 예산']
    assert rows['F']['status'] == 'pending' and 'baseline' not in rows
    assert build(doc, ['NOx', 'SOx'], 'net', 'SOx')['best'] == [1]
    assert build(doc, ['NOx', 'SOx'], 'net', 'cost')['best'] == [2]
    assert [row['status'] for row in doc['candidates'] if row['name'] == 'F'] == ['unknown']
    assert next(row for row in build(doc, ['SOx'], 'gross')['rows'] if row['name'] == 'F')['status'] == 'dominated'
    held = build(_assess({'PM2.5': 0}), ['SOx'], 'gross')
    assert not held['frontier'] and 'PM2.5 목표' in held['rows'][0]['issues']
    rows = list(DictReader(StringIO(export(doc, report).decode('utf-8-sig'))))
    assert len(rows) == 12 and sum(bool(row['비용(백만원)']) for row in rows) == 6
    assert next(row for row in rows if row['후보'] == 'C' and row['물질'] == 'SOx')['순감축량(t)'] == ''
    assert validate(doc) == doc


def test_read_only_phrase_keeps_cost_kinds_and_skips_changes_or_health_requests():
    scope = requested('SOx와 NOx 감축량을 총지출과 비교해줘', None)
    assert scope == dict(pollutants=['SOx', 'NOx'], basis='gross', priority=None)
    assert requested('SOx 감축 우선', scope)['priority'] == 'SOx'
    assert requested('NOx·SOx와 총지출 및 순현재비용 절충 비교', None)['basis'] is None
    assert requested('PM2.5 농도 감소와 비용 절충 비교', scope) is None
    assert requested('예산 8천만원으로 NOx와 SOx 비용 비교', scope) is None
    assert requested('SOx 1kg 목표와 NOx 감축량 비용 비교', scope) is None
    assert requested('NOx 톤당 비용과 SOx 감축량을 함께 비교', scope) is None
    assert requested('SOx와 CO2와 VOC의 감축 비용을 함께 비교', None)['unsupported'] == 'CO2'


def test_chat_refinement_and_thread_history_use_the_same_validated_result(monkeypatch):
    state, data = comparison()
    saved = deepcopy(state['result'])

    def forbidden(*args, **kwargs):
        raise AssertionError('A view change does not need provider interpretation')

    model = MODELS['comparison']
    gateway = saved['adapter_request']

    def verify_saved(fields, snapshot, question, today):
        assert snapshot is not data
        assert (fields, question, today) == (gateway['fields'], gateway['question'], gateway['today'])
        return model(fields, snapshot, question, today)

    with monkeypatch.context() as patch:
        patch.setattr('clicomap.assistant.provider.request_json', forbidden)
        patch.setitem(MODELS, 'comparison', verify_saved)

        def ask(current, text):
            return respond(current, text, data, use_llm=True, config=object(), today='2026-10-28')

        opening = ask(state, OPEN)
        assert '어느 물질' in opening['messages'][-1]['content']
        missing = ask(opening, 'NOx와 SOx')
        assert 'SOx 배출 감축량' in missing['messages'][-1]['content']
        known = ask(missing, 'NOx만')
        assert '절충 후보' in known['messages'][-1]['content']
        ranked = ask(known, '총지출 우선')
        scope = scope_for(saved, ranked)
        assert scope['priority'] == 'cost' and scope['basis'] == 'gross'
        assert ranked['revision'] == state['revision'] and ranked['result'] == saved
        assert snapshot(ranked, {}, ranked['messages'])['state']['policy_tradeoff'] == scope
        back = ask(ranked, BACK)
        assert 'policy_tradeoff' not in back and back['result'] == saved
    edited = respond(ranked, '예산 5천만원', data, today='2026-10-28')
    assert 'policy_tradeoff' not in edited and edited['result']['seal'] != saved['seal']


def test_comparison_opens_from_the_policy_board_and_keeps_the_composer(monkeypatch):
    monkeypatch.setattr(ui, '_settings', lambda: (None, False))
    monkeypatch.setattr(ui, '_resources', lambda: (resources(), []))
    monkeypatch.setattr(ui, '_observed_context', lambda *args: context())
    app = AppTest.from_string('from clicomap.dashboard.conversation_workspace import render\nrender()', default_timeout=60).run()
    app.chat_input(key='cw_message').set_value('서울 강남구에서 이틀 동안 예산 2천만원으로 차량 운행제한과 사업장 가동조정을 비교해줘').run()
    next(button for button in app.button if button.label == '설명용 목표·비용 가정 사용').click().run()
    original = app.session_state['cw_state']['result']['seal']
    app.button(key='cw_open_policy_tradeoff').click().run()
    assert any('어느 물질' in node.value for node in app.info)
    app.chat_input(key='cw_message').set_value('NOx와 SOx').run()
    assert not app.exception and app.session_state['cw_state']['result']['seal'] == original
    assert list(app.dataframe[0].value.columns) == ['후보', 'NOx (t)', 'SOx (t)', '순현재비용 (백만원)', '판정']
    assert any(button.label == '감축·비용 비교 CSV' for button in app.get('download_button'))

    def low_memory(*args):
        raise MemoryError('simulated serialization pressure')

    monkeypatch.setattr('clicomap.dashboard.conversation_history.save_signature', low_memory)
    app.chat_input(key='cw_message').set_value('NOx만').run()
    assert not app.exception and app.session_state['cw_state']['result']['seal'] == original
    assert '자동 저장을 완료하지 못했습니다' in app.session_state['cw_history_error']
    assert 'SOx (t)' not in app.dataframe[0].value.columns
