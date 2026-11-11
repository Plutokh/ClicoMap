import pyarrow as pa
from streamlit.testing.v1 import AppTest


def test_comparison_keeps_center_unchanged_and_discloses_missed_rise_and_costs():
    app=AppTest.from_string("from clicomap.dashboard.next_day_pm import render_comparison\nrender_comparison('2026년 5~10월 · 서울 잠정자료','미세조정 검토')").run(timeout=30)
    assert not app.exception
    rows=pa.ipc.open_stream(pa.BufferReader(app.dataframe[0].proto.arrow_data.data)).read_all().to_pylist()
    assert len(rows)==4 and len({r['평균오차'] for r in rows})==1
    assert {r['고농도 포함'] for r in rows}=={'38/82건','41/82건','49/82건'}
    assert any('기본 모형도 유지' in c.value for c in app.caption)
    assert any('25건/1개 날짜' in m.value and '포함된 것은 0건' in m.value for m in app.markdown)
    assert len(app.get('download_button'))==1


def test_comparison_does_not_offer_a_season_filter_it_would_ignore():
    app=AppTest.from_string("from clicomap.dashboard.next_day_pm import render\nrender([{'code':'11680','name':'서울 강남구'}])").run(timeout=30)
    assert not app.dataframe
    assert all(tab.label!='연구 비교' for tab in app.tabs)
    assert any('평균 절대오차 8.44' in c.value and '106/120일' in c.value for c in app.caption)
    app.toggle(key='outlook_open_models').set_value(True).run(timeout=30)
    app.selectbox(key='outlook_compare_view').set_value('미세조정 검토').run(timeout=30)
    app.selectbox(key='outlook_compare_period').set_value('2026년 5~10월 · 서울 잠정자료').run(timeout=30)
    assert not app.exception
    assert not any(s.key=='outlook_seoul_season' for s in app.selectbox)
    assert app.metric[0].value=='17.1 µg/m³' and app.metric[1].value=='8.9–35.9 µg/m³'
    assert any('2026년5~10월' in c.value and '82건/12일' in c.value for c in app.caption)
    app.toggle(key='outlook_open_models').set_value(False).run(timeout=30)
    assert not app.exception and not app.dataframe
