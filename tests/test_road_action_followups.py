from pathlib import Path

import pandas as pd
import pytest
from streamlit.testing.v1 import AppTest

from clicomap.dashboard.policy_process_cases import load
from clicomap.dashboard.road_action_followups_view import timeline
from clicomap.data_access import road_action_followups
from scripts.research.build_cleanroad_followups import match_action


def test_published_notice_registration_and_repeat_counts_reconcile():
    rows, study = road_action_followups.load_followups()
    matched = rows.loc[rows.status.eq('matched')]
    assert len(rows) == 118 and int(rows.completed_at.notna().sum()) == 80
    assert len(matched) == 26 and matched.lag_days.median() == pytest.approx(52.43541667)
    assert rows.status.value_counts().to_dict() == study['total']['status']
    assert rows.loc[rows.status.eq('completion_date_only'), 'registration_lag_hours'].isna().all()
    assert rows.loc[~rows.status.eq('matched'), 'after_pm10'].isna().all()
    assert matched.lag_days.between(0, 90, inclusive='right').all()
    assert (matched.after_km-matched.before_km).abs().le(matched.before_km.mul(.01).clip(lower=.02)+1e-9).all()
    assert matched.difference.eq(matched.after_pm10-matched.pm10).all()
    case = matched.iloc[0]
    fig = timeline(case)
    assert list(fig.data[0].y) == [217, 47.]
    assert pd.Timestamp(fig.layout.shapes[0].x0) == pd.Timestamp('2026-01-15 13:00')


def test_replay_requires_same_direction_and_length_and_leaves_date_only_missing():
    action = pd.Series(dict(quarter='q1', notice='1', province='경기', district='오산시', road='궐리사로',
                            measured_date='2026-01-14', pm10=217, alert_at='2026-01-14 13:40',
                            planned_at='2026-01-15 07:00', completed_at='2026-01-15 13:00',
                            page='1', source_sha256='a', alert=pd.Timestamp('2026-01-14 13:40'),
                            complete=pd.Timestamp('2026-01-15 13:00')))
    rows = [
        ('2026-01-14', '13:38', 'A', 'B', .8, 217),
        ('2026-01-16', '08:00', 'B', 'A', .8, 99),
        ('2026-01-17', '08:00', 'A', 'B', .85, 90),
        ('2026-01-18', '08:00', 'A', 'B', .81, 47),
    ]
    measurements = pd.DataFrame(rows, columns=['date', 'time', 'start', 'end', 'km', 'pm10'])
    measurements['stamp'] = pd.to_datetime(measurements.date+' '+measurements.time)
    measurements = measurements.assign(province=action.province, district=action.district, road=action.road, temp=8, humidity=30)
    result = match_action(action, measurements, action.to_frame().T)
    assert (result['status'], result['after_at'], result['after_pm10']) == ('matched', '2026-01-18 08:00:00', 47)
    assert match_action(action, measurements.iloc[:3], action.to_frame().T)['status'] == 'repeat_distance_changed'
    action['completed_at'], action['complete'] = '2026-01-15', pd.NaT
    result = match_action(action, measurements, action.to_frame().T)
    assert result['status'] == 'completion_date_only' and 'after_at' not in result


def test_case_navigation_retains_matched_and_unregistered_notices():
    app = AppTest.from_string('from clicomap.dashboard.policy_process_cases import render\nrender()', default_timeout=25).run()
    case = next(row for row in load() if row['id'] == 'cleanroad_followups_2026')
    app.selectbox[0].set_value(case).run()
    assert not app.exception
    assert [m.value for m in app.metric] == ['118건', '80건', '26건']
    assert any('49.0일 뒤 47' in caption.value for caption in app.caption)
    assert len(app.get('plotly_chart')) == 1
    app.selectbox(key='cw_road_action_period').set_value('2분기').run()
    assert [m.value for m in app.metric] == ['30건', '21건', '7건']
    ledger, _ = road_action_followups.load_followups()
    missing = int(ledger.index[ledger.quarter.eq('q2') & ledger.status.eq('completion_unregistered')][0])
    app.selectbox(key='cw_road_action_record_2분기').set_value(missing).run()
    assert not app.exception and not app.get('plotly_chart')
    assert any('완료 등록 없음' in info.value for info in app.info)


def test_loader_detects_tampering_and_accepts_platform_line_endings(monkeypatch, tmp_path):
    origin = Path(road_action_followups.DATA)
    path = tmp_path/'matched-actions.csv'
    path.write_bytes((origin/path.name).read_bytes().replace(b'\r\n', b'\n').replace(b'\n', b'\r\n'))
    report = 'action-match-results.json'
    (tmp_path/report).write_bytes((origin/report).read_bytes())
    monkeypatch.setattr(road_action_followups, 'DATA', tmp_path)
    assert len(road_action_followups.load_followups()[0]) == 118
    path.write_bytes(path.read_bytes()+b'drift')
    with pytest.raises(ValueError, match='변경'):
        road_action_followups.load_followups()
