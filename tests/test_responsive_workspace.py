from copy import deepcopy
import sqlite3

import pandas as pd
import pytest


def test_analysis_scope_uses_actual_result_region_and_condition_not_initial_question():
    from clicomap.dashboard.history_scope import label
    result=dict(kind='forecast_review',document=dict(region_name='부산 강서구',start='2026-03-01',end='2026-03-31',display_intent='decision',
        input_clock=dict(horizon=2),decision=dict(event='absolute',threshold=40.,operator='ge',rule='upper')))
    text=label(result)
    assert '부산 강서구' in text and '2026-03-01–2026-03-31' in text and '상한 40이상' in text and '자료 하루 지연' in text
    assert label(dict(kind='pathway',document=dict(request=dict(start='2027-01-01',months=24)),inputs=[dict(label='지역',value='서울 강남구')])).startswith('서울 강남구 · 2027-01-01 · 24개월')


def test_legacy_history_gets_searchable_scope_metadata_without_rewriting_frozen_payload(tmp_path):
    from clicomap.dashboard.conversation_history import HistoryStore,new_id,_pack
    path=tmp_path/'old.sqlite3';owner,thread,analysis=new_id(),new_id(),new_id()
    payload=dict(state=dict(result=dict(kind='forecast_review',document=dict(region_name='부산 강서구',start='2026-03-01',end='2026-03-31',display_intent='accuracy'))))
    frozen=_pack(payload)
    with sqlite3.connect(path) as db:
        db.execute('CREATE TABLE threads(owner TEXT,id TEXT,title TEXT,created TEXT,updated TEXT,payload BLOB,PRIMARY KEY(owner,id))')
        db.execute('CREATE TABLE analyses(owner TEXT,id TEXT,thread_id TEXT,title TEXT,saved TEXT,revision INTEGER,payload BLOB,PRIMARY KEY(owner,id))')
        db.execute('INSERT INTO threads VALUES(?,?,?,?,?,?)',(owner,thread,'울산 남구 질문','old','old',frozen))
        db.execute('INSERT INTO analyses VALUES(?,?,?,?,?,?,?)',(owner,analysis,thread,'예측 검토','old',1,frozen))
    store=HistoryStore(path);records=store.analyses(owner,'부산')
    assert len(records)==1 and records[0]['question']=='울산 남구 질문' and records[0]['scope'].startswith('부산 강서구')
    with sqlite3.connect(path) as db:
        assert db.execute('SELECT payload FROM analyses').fetchone()[0]==frozen
        assert len(db.execute('PRAGMA table_info(analyses)').fetchall())==7
        assert db.execute('SELECT COUNT(*) FROM analysis_scopes').fetchone()[0]==1
    assert store.analyses(new_id())==[]


def test_event_graph_highlights_only_false_alarm_dates_for_the_selected_clock():
    from clicomap.dashboard.regional_forecast_answer import series_figure
    dates=pd.date_range('2026-03-01',periods=3)
    frame=pd.DataFrame([dict(region='26440',horizon=h,date=d,observed=[45.,20.,40.][i],predicted=30.,lower=10.,upper=50.,
        selected=i!=1,event=i!=1,onset=i==0,alert_point=False,alert_upper=(h==1 or i!=0),alert_lower=False) for h in [1,2] for i,d in enumerate(dates)])
    fig=series_figure(frame,highlight=dict(view='false_alarms',rule='upper',horizon=2))
    assert list(fig.data[-1].x)==[dates[1]] and list(fig.data[-1].y)==[20.]
    assert '이틀 전 자료 오탐'==fig.data[-1].name
    assert list(fig.data[-2].x)==[dates[0],dates[2]]
    with pytest.raises(ValueError):series_figure(frame,highlight=dict(view='probability',rule='upper',horizon=1))
