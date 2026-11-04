import json

import numpy as np
import pandas as pd
import pytest
from streamlit.testing.v1 import AppTest

from clicomap.dashboard.next_day_pm import load_outlook,load_pm_only_study,load_runtime_study
from clicomap.data_access.paths import DataPaths
from scripts.research.validate_timestral_hybrid import combine


def test_frozen_rule_preserves_asymmetry_and_floor():
    low,high=combine([4,10],[[1,7,9],[8,10,19]])
    np.testing.assert_equal(low,[0,8])
    np.testing.assert_equal(high,[6,19])
    with pytest.raises(ValueError):
        combine([4],[[7,1,9]])


def test_data_isolation_and_gate(tmp_path):
    paths=DataPaths(tmp_path/'data',tmp_path/'output')
    with pytest.raises(FileNotFoundError):
        load_outlook(paths)
    directory=paths.processed/'timestral_hybrid'
    directory.mkdir(parents=True)
    (directory/'evaluation.json').write_text(json.dumps(dict(protocol={'version':'hybrid_pm25_holdout_v1'},demo_eligible=False)),encoding='utf-8')
    with pytest.raises(ValueError):
        load_outlook(paths)


def test_archive_join_point_and_history_boundary():
    forecasts,observations,result=load_outlook(DataPaths.from_environment())
    measured=observations.set_index(['region','date']).pm25
    keys=pd.MultiIndex.from_arrays([forecasts.region,forecasts.date-pd.Timedelta(days=1)])
    np.testing.assert_allclose(measured.reindex(keys),forecasts.previous)
    assert (forecasts.hybrid_lower<=forecasts.center).all() and (forecasts.center<=forecasts.hybrid_upper).all()
    assert forecasts.loc[forecasts.date.ge('2026-05-01'),'observed'].isna().all()
    assert result['by_period']['all']['hybrid']['n']==29471


def test_outlook_workspace_and_future_observation_toggle(monkeypatch):
    from clicomap.dashboard import conversation_workspace as ui
    monkeypatch.setattr(ui,'_settings',lambda:(None,False))
    monkeypatch.setattr(ui,'_resources',lambda:({'regions':[{'code':'11680','name':'서울 강남구'}]},[]))
    app=AppTest.from_string('from clicomap.dashboard.conversation_workspace import render\nrender()')
    app.query_params['view']='outlook'
    app.run(timeout=30)
    assert not app.exception and app.session_state['cw_view']=='내일 농도'
    assert app.metric[0].value=='17.1 µg/m³'
    assert app.metric[1].value=='8.9–35.9 µg/m³'
    assert not app.checkbox and len(app.get('plotly_chart'))==1
    app.selectbox(key='outlook_issue_11680').set_value(pd.Timestamp('2026-04-29').date()).run(timeout=30)
    assert not app.exception and app.checkbox and not app.checkbox[0].value
    app.checkbox[0].check().run(timeout=30)
    assert any('15.9 µg/m³' in box.value for box in app.info)


def test_research_comparison_period_and_warning_perspective():
    app=AppTest.from_string("from clicomap.dashboard.next_day_pm import render_comparison\nrender_comparison('2025년','고농도 경고')").run(timeout=30)
    assert not app.exception
    table=app.dataframe[0].value
    assert len(table)==4 and '경고 정밀도' in table
    assert any('공식 경보 기준이 아닙니다' in c.value for c in app.caption)


def test_provisional_seoul_comparison_is_separate_and_reports_sparse_high_event_counts(tmp_path):
    study=load_pm_only_study()
    assert study['no_model_promotion'] and not study['source_final_confirmed']
    m=study['metrics']['2026_May_Oct']['persistence']
    assert m['n']==4593 and m['high_n']==82 and m['high_event_dates']==12
    app=AppTest.from_string("from clicomap.dashboard.next_day_pm import render_comparison\nrender_comparison('2026년 5~10월 · 서울 잠정자료')").run(timeout=30)
    assert not app.exception and len(app.dataframe[0].value)==7
    assert set(app.dataframe[0].value['고농도 포함'])=={'51/82건','21/82건','20/82건','31/82건','38/82건'}
    assert any('기본 모형은 유지' in c.value for c in app.caption)
    (tmp_path/'paired_forecasts.parquet').write_bytes(b'changed')
    (tmp_path/'study.json').write_text(json.dumps(study),encoding='utf-8')
    with pytest.raises(ValueError,match='원장이 변경'):load_pm_only_study(tmp_path)


def test_compute_view_pairs_replayed_cost_with_skill_and_keeps_scope_explicit():
    runtime=load_runtime_study()
    assert runtime['result']['replay']['replayed'] and runtime['result']['no_model_promotion']
    assert all(c['requests']==216 and c['processes']==3 for c in runtime['result']['models'].values())
    app=AppTest.from_string("from clicomap.dashboard.next_day_pm import render_comparison\nrender_comparison('2026년 5~10월 · 서울 잠정자료','계산비용')").run(timeout=30)
    assert not app.exception
    table=app.dataframe[0].value
    assert len(table)==5 and '예측 P95(ms)' in table and '평균 오차' in table
    assert set(table['고농도 포함'])=={'51/82건','21/82건','20/82건','31/82건'}
    assert any('LLM·자료 조회·화면 대기시간은 제외' in c.value for c in app.caption)
    assert any('속도만으로 기본 모형을 바꾸지 않습니다' in c.value for c in app.caption)
