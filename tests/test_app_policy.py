"""Streamlit app integration: real data route, policy input and output contract."""
from pathlib import Path
import sys

from streamlit.testing.v1 import AppTest


def test_scenario_flow(monkeypatch):
    root = Path(__file__).resolve().parents[1]
    sys.path.insert(0, str(root / 'clicomap'))
    # Do not require untracked user workbooks/derived data in a clean checkout.
    import pandas as pd
    from dashboard import regional_policy
    geo = regional_policy.boundaries().iloc[:3].copy()
    codes = geo.sgg_code.tolist()
    capss = pd.DataFrame({'sgg_code': codes, 'sector': ['도로이동오염원']*3, 'year': [2023]*3, 'nox_tpy': [100., 200., 300.]})
    pairs = [(a, b) for a in codes for b in codes if a != b]
    edges = pd.DataFrame(pairs, columns=['source_sgg', 'receptor_sgg']).assign(distance_km=10., bearing_deg=90., adjacent=False)
    monkeypatch.setattr(regional_policy, 'load_inputs', lambda: (geo, capss, edges, None))
    app = AppTest.from_file(str(root / 'clicomap' / 'app.py'), default_timeout=60).run()
    assert not app.exception
    app.radio(key='view_mode').set_value('Scenario').run()
    assert not app.exception
    assert any('전기차' in str(item.value) for item in app.subheader)
    button = next(b for b in app.button if b.label == '정책 추가')
    button.click().run()
    assert not app.exception
    assert len(app.session_state['regional_policies']) == 1
    assert len(app.dataframe) >= 2
    result = app.dataframe[-1].value
    assert result.delta_pm25.isna().all()
    assert (result.delta_emission_tpy < 0).any()
    assert set(result.result_status) == {'assumption_only'}
