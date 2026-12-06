import pyarrow as pa
from streamlit.testing.v1 import AppTest


def test_comparison_discloses_mean_error_gain_and_high_event_loss_together():
    app=AppTest.from_string("from clicomap.dashboard.next_day_pm import render_comparison\nrender_comparison('2026년 5~10월 · 서울 잠정자료','경량 관측모형')").run(timeout=30)
    assert not app.exception
    rows=pa.ipc.open_stream(pa.BufferReader(app.dataframe[0].proto.arrow_data.data)).read_all().to_pylist()
    assert len(rows)==5 and rows[0]['평균오차']>rows[1]['평균오차']
    assert rows[0]['P80 초과 포함']=='28/82' and rows[1]['P80 초과 포함']=='25/82'
    assert any('고농도 포함은 악화' in c.value and '기본 모형은 유지' in c.value for c in app.caption)
    assert len(app.get('download_button'))==1


def test_full_period_only_comparison_preserves_default_outlook_and_hides_unused_season():
    app=AppTest.from_string("from clicomap.dashboard.next_day_pm import render\nrender([{'code':'11680','name':'서울 강남구'}])").run(timeout=30)
    assert not any(widget.key=='outlook_compare_view' for widget in app.selectbox)
    app.toggle(key='outlook_open_models').set_value(True).run(timeout=30)
    app.selectbox(key='outlook_compare_view').set_value('경량 관측모형').run(timeout=30)
    app.selectbox(key='outlook_compare_period').set_value('2026년 5~10월 · 서울 잠정자료').run(timeout=30)
    assert not app.exception and not any(s.key=='outlook_seoul_season' for s in app.selectbox)
    assert app.metric[0].value=='17.1 µg/m³' and app.metric[1].value=='8.9–35.9 µg/m³'
    assert any('2026년5~10월' in c.value and '82건/12일' in c.value for c in app.caption)
