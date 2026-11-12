import pyarrow as pa
from streamlit.testing.v1 import AppTest


def test_observed_input_view_shows_all_variants_costs_and_scope_without_replacing_center():
    app=AppTest.from_string("from clicomap.dashboard.next_day_pm import render_comparison\nrender_comparison('2026년 5~10월 · 서울 잠정자료','Timestral 입력 검토')").run(timeout=30)
    assert not app.exception
    rows=pa.ipc.open_stream(pa.BufferReader(app.dataframe[0].proto.arrow_data.data)).read_all().to_pylist()
    assert len(rows)==5 and rows[0]['P80 초과 포함']=='38/82' and rows[3]['P80 초과 포함']=='43/82'
    assert any('전일 PM 대용값' in c.value and '후향 비교' in c.value for c in app.caption)
    costs=pa.ipc.open_stream(pa.BufferReader(app.dataframe[2].proto.arrow_data.data)).read_all().to_pylist()
    assert len(costs)==5 and costs[0]['중앙값(ms)']==24.85 and costs[3]['중앙값(ms)']==74.46
    assert len(app.get('download_button'))==1


def test_full_period_input_view_keeps_default_outlook_and_no_ignored_season_selector():
    app=AppTest.from_string("from clicomap.dashboard.next_day_pm import render\nrender([{'code':'11680','name':'서울 강남구'}])").run(timeout=30)
    assert not any(widget.key=='outlook_compare_view' for widget in app.selectbox)
    app.toggle(key='outlook_open_models').set_value(True).run(timeout=30)
    app.selectbox(key='outlook_compare_view').set_value('Timestral 입력 검토').run(timeout=30)
    app.selectbox(key='outlook_compare_period').set_value('2026년 5~10월 · 서울 잠정자료').run(timeout=30)
    assert not app.exception and not any(s.key=='outlook_seoul_season' for s in app.selectbox)
    assert app.metric[0].value=='17.1 µg/m³' and app.metric[1].value=='8.9–35.9 µg/m³'
    assert any('82건/12일' in c.value for c in app.caption)
