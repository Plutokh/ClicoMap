"""Conservation, source applicability, interpolation boundaries and portable audit."""
from copy import deepcopy
from hashlib import sha256
import csv
import importlib.util
import io
import json
from pathlib import Path

import pytest

from clicomap.assistant.boiler import is_candidate, suggested_loads
from clicomap.data_access.boiler_load import BUNDLE, ROOT, load_boiler_load
from clicomap.planning.boiler_load import assess, operating_point
from clicomap.planning.documents import dumps
from clicomap.reporting.boiler_load import html_report, csv_report
from scripts.research.export_boiler_load import example_request


@pytest.fixture
def data():
    return load_boiler_load()


def test_sources_dates_units_applicant_claims_remain_separate(data):
    p = data['records']['profile']
    assert len(p['points']) == 6
    assert p['report_date'] == '2015-04-13'
    registry = p['registry_context']
    assert registry['cached_cells']['P230'] == '2020-02-21T00:00:00'
    assert registry['snapshot_date'] == '2026-02-13'
    assert registry['cached_cells']['R230'] == '유효'
    assert registry['cached_units'] == {'N230':'N㎥/hr','X230':'ton/hr'}
    assert registry['original_unit_formulas']['N230'].startswith('=IF(')
    assert p['reported_average']['nox_ppm'] == 30.2
    assert p['applicant_claim']['nox_ppm'] == 28.8
    assert p['applicant_claim']['removal_efficiency_percent'] == 60
    assert p['volume_temperature_pressure_basis'] is None
    for s in data['manifest']['sources']:
        path = ROOT / s['path']
        if path.exists():
            assert sha256(path.read_bytes()).hexdigest() == s['sha256']


def test_actual_loads_and_nonmonotone_response(data):
    p = data['records']['profile']
    assert operating_point(p, 103.5)['fuel_nm3_h'] == 684.5
    assert operating_point(p, 91.6)['nox_ppm_4pct_o2'] == 33.9
    assert operating_point(p, 91.6)['nox_ppm_4pct_o2'] > operating_point(p, 103.5)['nox_ppm_4pct_o2']
    point = operating_point(p, 100)
    assert point['status'] == '측정점 사이 구간 보간 대용값'
    assert point['lower_load'] == 91.6 and point['upper_load'] == 103.5
    assert point['nox_ppm_4pct_o2'] == pytest.approx(32.7)
    assert point['fuel_nm3_h'] == pytest.approx(661.4411764705883)
    assert operating_point(p, 53.4)['status'] == '검사사본 측정점'


@pytest.mark.parametrize('load',[50,0,-1,103.50001,True,float('nan'),float('inf'),None,'90'])
def test_forbid_extrapolation_and_invalid_load(data,load):
    with pytest.raises(ValueError):
        operating_point(data['records']['profile'],load)


def test_same_heat_conservation_equal_efficiency_not_fake_saving(data):
    doc = assess(data, example_request())
    assert doc['reference']['fuel_nm3'] == pytest.approx(4848.8)
    assert doc['alternative']['fuel_nm3'] == pytest.approx(4848.8)
    assert doc['alternative']['hours'] == pytest.approx(11.972345679012346)
    assert doc['savings']['fuel_nm3'] == 0
    assert doc['reference']['useful_heat_kwh'] == pytest.approx(46669.7)
    assert doc['alternative']['useful_heat_kwh'] == doc['reference']['useful_heat_kwh']
    assert doc['savings']['gas_cost_krw'] is None
    assert doc['savings']['nox_reduction_kg'] is None
    assert doc['savings']['health_benefit_krw'] is None
    assert doc['savings']['full_net_benefit_krw'] is None
    assert doc['validated_nonlinear_combustion_model'] is False


def test_efficiency_loss_signed_increase_and_zero_price(data):
    r = example_request(); r.update(alternative_efficiency=.85, gas_price_krw_nm3=1000, price_note='설명용 동일 단가 가정')
    d = assess(data,r)
    assert d['alternative']['fuel_nm3'] == pytest.approx(5134.023529411765)
    assert d['savings']['gas_cost_krw'] == pytest.approx(-285223.5294117647)
    assert d['reference']['useful_heat_kwh'] == d['alternative']['useful_heat_kwh']
    r['gas_price_krw_nm3'] = 0
    assert assess(data,r)['savings']['gas_cost_krw'] == 0
    assert assess(data,r)['savings']['actual_incremental_om_krw'] is None


def test_equal_hours_is_not_equal_heat(data):
    r = example_request(); r.update(basis='equal_hours', reference_efficiency=None, alternative_efficiency=None,
        lhv_mj_nm3=None, efficiency_note='', lhv_note='')
    d = assess(data,r)
    assert d['alternative']['hours'] == d['reference']['hours'] == 8
    assert d['savings']['fuel_nm3'] == pytest.approx(1608.8)
    assert d['alternative']['useful_heat_kwh'] is None
    assert d['savings']['nox_concentration_ppm_4pct_o2'] == pytest.approx(6.3)
    assert d['savings']['nox_reduction_kg'] is None


@pytest.mark.parametrize('changes',[
    {'confirmed':False},{'confirmed':1},{'profile_use':None},{'site_note':' '},
    {'reference_hours':0},{'reference_hours':25},{'period_hours':10},
    {'reference_efficiency':None},{'reference_efficiency':0},{'alternative_efficiency':1.01},
    {'alternative_efficiency':True},{'lhv_mj_nm3':float('nan')},{'efficiency_note':''},{'lhv_note':''},
    {'gas_price_krw_nm3':-1},{'gas_price_krw_nm3':1000,'price_note':''},
    {'reference_hours':1e308,'period_hours':1e308},{'basis':'same_load'},
])
def test_input_contract_and_feasibility(data,changes):
    r = example_request(); r.update(changes)
    with pytest.raises(ValueError):
        assess(data,r)


def test_snapshot_isolation_portable_reports_and_replay(data):
    r = example_request(); r['question'] = '<script>alert(1)</script>'
    d = assess(data,r)
    html = html_report(d)
    assert '<script>alert(1)</script>' not in html and '&lt;script&gt;' in html
    assert '구간 선형 보간' in html and '감축 중량' in html and 'SHA256' in html
    rows = list(csv.DictReader(io.StringIO(csv_report(d).lstrip('\ufeff'))))
    assert json.loads(rows[0]['value_json']) == d
    assert len([r for r in rows if r['section']=='inspection_point']) == 6
    data['records']['profile']['points'][0]['nox_ppm_4pct_o2'] = 999
    assert d['profile_snapshot']['points'][0]['nox_ppm_4pct_o2'] == 32.2
    assert json.loads((BUNDLE/'boiler-load-review.json').read_text(encoding='utf-8')) == assess(load_boiler_load(),example_request())


def test_bundle_integrity_and_notebook_execution(tmp_path,data):
    for name in ('audit.json','records.json','source_manifest.json'):
        (tmp_path/name).write_bytes((BUNDLE/name).read_bytes())
    (tmp_path/'records.json').write_text('{}',encoding='utf-8')
    with pytest.raises(ValueError,match='해시'):
        load_boiler_load(tmp_path)
    note = json.loads((BUNDLE/'review.ipynb').read_text(encoding='utf-8'))
    code = [c for c in note['cells'] if c['cell_type']=='code']
    assert len(code)==3 and all(c['execution_count'] and c['outputs'] for c in code)
    scope = {}
    for cell in code:
        exec(compile(''.join(cell['source']),'<trusted-boiler-test>','exec'),scope)


def test_candidate_routing_does_not_infer_efficiency_or_site():
    assert is_candidate('보일러를 히트펌프로 바꾸면?')
    assert not is_candidate('강남구 차량 규제')
    assert suggested_loads('부하91.6%에서61.2%로') == (91.6,61.2)
    assert suggested_loads('효율90% 보일러') == (None,None)
    assert suggested_loads('보일러 효율91.6%에서61.2%로') == (None,None)
    assert suggested_loads('부하를 -90%에서61.2%로') == (-90.,61.2)


def test_collector_changed_source_preserved(tmp_path,monkeypatch):
    spec = importlib.util.spec_from_file_location('boiler_collector', ROOT/'scripts/research/collect_boiler_load.py')
    m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m)
    monkeypatch.setattr(m,'ROOT',tmp_path)
    s = dict(id='x',path='clicomap/data/raw/boiler/x.pdf',request_method='GET',url='https://example.test/x',
        sha256=sha256(b'old').hexdigest(),bytes=3,retrieved_at_utc='2026-10-23T00:00:00+00:00')
    bundle = tmp_path/'data/boiler_load/2026-10-23'; bundle.mkdir(parents=True)
    (bundle/'source_manifest.json').write_text(dumps(dict(sources=[s])),encoding='utf-8')
    class Response:
        content=b'new'; status_code=200
        def raise_for_status(self): pass
    import requests
    monkeypatch.setattr(requests,'get',lambda *args,**kwargs:Response())
    with pytest.raises(ValueError,match='달라'):
        m.main()
    assert not (tmp_path/s['path']).exists()
    assert len(list((tmp_path/'tmp/planning/boiler_load/collection').glob('*.candidate'))) == 1
