"""User-visible planning journeys: purpose, alternatives, recovery and sharing."""
from copy import deepcopy

import pytest
from streamlit.testing.v1 import AppTest

from planning_support import ROOT, doc


def select_mode(app, mode):
    app.radio(key='pw_mode').set_value(mode).run()
    assert not app.exception
    return app


def key(app, name):
    return f'{app.radio(key="pw_mode").value}_{name}'


def register_policy(app, reduction=20.):
    app.slider(key=key(app, 'rp_reduction')).set_value(reduction)
    app.slider(key=key(app, 'rp_coverage')).set_value(100.)
    app.run()
    app.button(key=key(app, 'rp_submit')).click().run()
    assert not app.exception


def download(app, name):
    return next(item for item in app.get('download_button') if item.key == name)


def test_default_purpose_and_only_selected_workflow_widgets(app):
    fresh = AppTest.from_file(str(ROOT / 'clicomap/app.py'), default_timeout=90).run()
    assert not fresh.exception
    # The public entry is now conversational; the existing advanced workspace
    # remains available through the same top-level navigation.
    fresh.radio(key='view_mode').set_value('Scenario').run()
    assert not fresh.exception
    assert fresh.radio(key='pw_mode').value == 'long_term'
    assert [h.value for h in fresh.subheader if h.value[:1] in '1234'] == [
        '1. 투자 지역·평가연도와 현황', '2. A/B 투자 대안 구성',
        '3. 연도별·누적 결과 비교',
    ]
    assert [tab.label for tab in fresh.tabs if tab.label.startswith(('①', '②', '③'))] == [
        '① 지역·기간 선택', '② 정책·실행 비율 입력', '③ 효과·근거 비교',
    ]
    assert [tab.label for tab in fresh.tabs[1].tabs[1:]] == ['예산 내 정책 찾기', '정책 비교']
    assert download(fresh,'pw_save')
    assert any('5개 연도' in c.value for c in fresh.caption)
    assert set(fresh.selectbox(key=key(fresh, 'rp_kind')).options) == {'전기차 전환', '사업장 저감시설 도입'}
    assert not any(item.key == 'pw_start_date' for item in fresh.date_input)
    assert not any(item.key == 'pw_rate_A' for item in fresh.number_input)
    select_mode(fresh, 'short_term')
    assert set(fresh.selectbox(key=key(fresh, 'rp_kind')).options) == {'차량 2부제', '사업장 일시 가동제한'}
    assert any('최대 30일' in c.value for c in fresh.caption)
    assert not any(item.key in ('pw_year', 'pw_end_year') for item in fresh.selectbox)
    assert not any((getattr(item, 'key', None) or '').startswith('long_term_rp_') for item in fresh)


def test_b_can_be_enabled_before_policy_selection_and_empty_b_is_explicit(app):
    select_mode(app, 'long_term')
    assert app.toggle(key='pw_b_enabled').value is False
    app.toggle(key='pw_b_enabled').set_value(True).run()
    assert not app.exception
    assert 'B안' in app.selectbox(key=key(app, 'rp_package')).options
    assert any('빈 B안은 추가 조치 없음' in item.value for item in app.caption)
    nodes = list(app)
    assert nodes.index(app.toggle(key='pw_b_enabled')) < nodes.index(app.selectbox(key=key(app, 'rp_package')))
    app.selectbox(key=key(app, 'rp_package')).set_value('regional_policies_b').run()
    register_policy(app)
    assert len(doc(app, 'long_term')['draft']['plans']['B']) == 1
    assert doc(app, 'long_term')['draft']['plans']['A'] == []
    assert any('B안 · 등록 정책 1개' in item.value for item in app.markdown)
    app.button(key='pw_calculate').click().run()
    assert {r['plan'] for r in doc(app, 'long_term')['calculation']['records']} == {'A', 'B'}


def test_multiple_policies_copy_edit_compare_and_share(app):
    select_mode(app, 'long_term')
    register_policy(app)
    app.selectbox(key=key(app, 'rp_kind')).set_value('사업장 저감시설 도입').run()
    register_policy(app, 30.)
    app.button(key='pw_copy_b').click().run()
    assert app.toggle(key='pw_b_enabled').value is True
    for plan in ('A', 'B'):
        assert any(f'{plan}안 · 등록 정책 2개' in item.value for item in app.markdown)
    app.button(key='edit_regional_policies_b_1').click().run()
    app.slider(key=key(app, 'rp_reduction')).set_value(40.).run()
    assert app.button(key='pw_calculate').disabled
    assert any('수정 취소' in item.value for item in app.info)
    app.button(key=key(app, 'rp_submit')).click().run()
    app.button(key='pw_calculate').click().run()
    current = doc(app, 'long_term')
    assert current['draft']['plans']['A'][1]['reduction_pct'] == 30.
    assert current['draft']['plans']['B'][1]['reduction_pct'] == 40.
    local = {r['plan']: r for r in current['calculation']['records'] if r['region'] == current['draft']['region']}
    assert local['B']['reduction_tonnes'] > local['A']['reduction_tonnes'] > 0
    assert not download(app, 'pw_save').proto.disabled
    assert not download(app, 'pw_report').proto.disabled
    assert not download(app, 'pw_detailed_report').proto.disabled
    assert not app.button(key='pw_prepare_daily').disabled
    assert not any('미계산' in item.value for item in app.caption)
    assert not any('정책 변경 · 다시 계산 필요' in item.value for item in app.caption)
    before = deepcopy(current['calculation'])
    app.button(key='delete_regional_policies_b_1').click().run()
    assert doc(app, 'long_term')['calculation'] == before
    assert any('정책 변경 · 다시 계산 필요' in item.value for item in app.caption)
    assert download(app, 'pw_report').proto.disabled
    assert app.button(key='pw_prepare_daily').disabled
    if app.button(key='pw_calculate').disabled:
        app.button(key='pw_clear_pending').click().run()
    app.button(key='pw_calculate').click().run()
    assert not download(app, 'pw_report').proto.disabled


def test_pending_new_policy_recovery_keeps_registered_plans_and_snapshot(app):
    select_mode(app, 'long_term')
    register_policy(app)
    app.button(key='pw_calculate').click().run()
    before = deepcopy(doc(app, 'long_term'))
    app.slider(key=key(app, 'rp_reduction')).set_value(35.).run()
    assert app.button(key='pw_calculate').disabled
    assert download(app, 'pw_save').proto.disabled
    assert download(app, 'pw_report').proto.disabled
    assert any('편집 전 등록 정책' in c.value for c in app.caption)
    app.button(key='pw_clear_pending').click().run()
    assert doc(app, 'long_term') == before
    assert app.slider(key=key(app, 'rp_reduction')).value == 0.
    assert not app.button(key='pw_calculate').disabled
    assert not download(app, 'pw_save').proto.disabled


@pytest.mark.parametrize('mode', ['long_term', 'short_term', 'research'])
def test_b_toggle_preserves_each_modes_draft_and_calculation(app, mode):
    select_mode(app, mode)
    if mode == 'research':
        app.number_input(key='pw_rate_A').set_value(10.).run()
    else:
        if mode == 'short_term':
            app.selectbox(key=key(app, 'rp_kind')).set_value('사업장 일시 가동제한').run()
        register_policy(app)
    app.button(key='pw_copy_b').click().run()
    app.button(key='pw_calculate').click().run()
    before = deepcopy(doc(app, mode))
    app.toggle(key='pw_b_enabled').set_value(False).run()
    assert doc(app, mode)['draft']['plans']['B'] == before['draft']['plans']['B']
    assert doc(app, mode)['calculation'] == before['calculation']
    assert download(app, 'pw_report').proto.disabled
    other = 'long_term' if mode != 'long_term' else 'short_term'
    select_mode(app, other)
    assert not app.toggle(key='pw_b_enabled').value
    select_mode(app, mode)
    assert not app.toggle(key='pw_b_enabled').value
    app.toggle(key='pw_b_enabled').set_value(True).run()
    assert doc(app, mode) == before
    assert not download(app, 'pw_report').proto.disabled
