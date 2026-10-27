"""Official2020 admission, known-bad quarantine and user-visible scope checks."""
from dataclasses import replace
from hashlib import sha256
import json
from pathlib import Path

import pandas as pd
import pytest

from clicomap.data_access.paths import DataPaths
from clicomap.data_access import capss_inventory as source, planning_inputs
from clicomap.planning.capss_inventory import BAD_WORKBOOK_SHA256,NOTICE,validate_request
from clicomap.utils.file_revision import file_revision

ROOT=Path(__file__).resolve().parents[1]
BUNDLE=ROOT/'data/capss_inventory/2026-10-27/inventory_2020.json'
REQUEST={'workflow':'emissions','base_year':2020}


@pytest.fixture(scope='module')
def admitted():
    return source.read_inventory(('absent',None,None),file_revision(BUNDLE))


def test_official_subtotals_keep_missing_cells_and_sea_separate(admitted):
    doc=source.read_bundle(file_revision(BUNDLE))
    assert len(admitted)==3056 and admitted.sgg_code.isna().sum()==1
    assert doc['source']['rows']==47152 and doc['source']['sha256']=='14f61a4b2c308a7fc7fb410cd04735e2b300060e377d4b38e605697790187f4d'
    assert admitted.nox_tpy.isna().sum()==1051
    assert admitted.nox_tpy_blank_cells.sum()==11928 and admitted.nox_tpy_zero_cells.sum()==4
    assert admitted.nox_tpy.sum()==pytest.approx(929227.3855222)
    assert admitted.quality_flag.eq('reported_inventory_subtotal').all()
    assert admitted.attrs['capss_2020']['physical_inventory_complete'] is False
    assert validate_request(REQUEST,admitted)==[NOTICE]


def legacy_file(tmp_path):
    frame=pd.DataFrame(dict(source_region=['합성 지역']*3,sgg_code=['11680']*3,year=[2019,2020,2021],
        sector=['도로이동오염원']*3,nox_tpy=[7.,999999.,9.],
        source_sha256=['a'*64,BAD_WORKBOOK_SHA256,'b'*64]))
    path=tmp_path/'legacy.parquet';frame.to_parquet(path)
    return path,frame


def test_overlay_changes_only2020_and_never_writes_legacy(tmp_path):
    path,old=legacy_file(tmp_path);before=path.read_bytes()
    frame=source.read_inventory(file_revision(path),file_revision(BUNDLE))
    kept=frame.loc[frame.year.ne(2020),old.columns].reset_index(drop=True)
    pd.testing.assert_frame_equal(kept,old.loc[old.year.ne(2020)].reset_index(drop=True),check_dtype=False)
    assert path.read_bytes()==before and len(frame.loc[frame.year.eq(2020)])==3056
    assert not frame.source_sha256.eq(BAD_WORKBOOK_SHA256).any()


def test_missing_correction_quarantines_known_bad_year_without_zero_filling(tmp_path):
    path,old=legacy_file(tmp_path)
    frame=source.read_inventory(file_revision(path))
    assert frame.year.tolist()==[2019,2021]
    with pytest.raises(ValueError,match='2019년과 본문이 중복'):validate_request(REQUEST,frame)
    with pytest.raises(ValueError,match='2019년과 본문이 중복'):validate_request(REQUEST,old)
    assert validate_request(REQUEST|{'base_year':2021},frame)==[]


@pytest.mark.parametrize('fault',['value','missing','duplicate','unit'])
def test_modified_bundle_cannot_be_admitted_even_with_new_internal_hash(tmp_path,fault):
    doc=json.loads(BUNDLE.read_bytes())
    if fault=='value':doc['rows'][0]['nox_tpy']=-1.
    elif fault=='missing':doc['rows'][0]['nox_tpy']=None
    elif fault=='duplicate':doc['rows'].append(doc['rows'][0])
    else:doc['unit']='kg/year'
    doc['content_hash']=sha256(source.canonical_bytes(doc)).hexdigest()
    path=tmp_path/'changed.json';path.write_bytes(source.canonical_bytes(doc))
    with pytest.raises(ValueError,match='검수 지문'):source.read_bundle(file_revision(path))


@pytest.mark.parametrize('column',['nox_tpy','nox_tpy_blank_cells'])
def test_loaded_values_and_blank_counts_are_bound_to_request(admitted,column):
    frame=admitted.copy(deep=True);frame.loc[0,column]=123456.
    with pytest.raises(ValueError,match='불러온 후 변경'):validate_request(REQUEST,frame)
    assert validate_request(REQUEST,admitted.iloc[::-1])==[NOTICE]


def test_alternate_roots_do_not_borrow_host_correction_and_cache_tracks_bundle(tmp_path,monkeypatch):
    from clicomap.dashboard import planning_data
    root=tmp_path/'inputs';root.mkdir();paths=DataPaths(root,tmp_path/'outputs')
    assert paths.capss_correction==root/'processed/capss_inventory_2020.json'
    monkeypatch.setenv('CLICOMAP_DATA_ROOT',str(root))
    monkeypatch.setattr(planning_inputs,'read_geography',lambda p:pd.DataFrame({'sgg_code':['11680']}))
    planning_data._load_inputs.clear();planning_data._load_geography.clear()
    assert planning_data.load_inputs()[1] is None
    paths.processed.mkdir();paths.capss_correction.write_bytes(BUNDLE.read_bytes())
    frame=planning_data.load_inputs()[1]
    assert len(frame)==3056 and validate_request(REQUEST,frame)==[NOTICE]
    paths.capss_correction.write_bytes(b'changed')
    with pytest.raises(ValueError,match='검수 지문'):planning_data.load_inputs()
    paths.capss_correction.unlink()
    assert planning_data.load_inputs()[1] is None
    planning_data._load_inputs.clear();planning_data._load_geography.clear()


def test_current_question_uses_corrected_road_value_and_scope_without_health_promotion(admitted):
    from assistant_support import inputs,spec
    from clicomap.assistant.engine import evaluate_request
    from clicomap.planning.documents import make_document,parse_document,dumps
    material=replace(inputs(),capss=admitted,versions={'response_model':'test_transport',
        'capss_inventory_2020':source.version(file_revision(BUNDLE))})
    request=spec()|dict(base_year=2020,start='2021-01-01',cost_fixed=None,cost_daily=None,cost_source='')
    result=evaluate_request(request,material)
    metrics={m['key']:m for m in result['metrics']}
    assert metrics['road_inventory']['value']==pytest.approx(1647.02455683)
    assert '보고값 소계' in metrics['road_inventory']['basis'] and 'fileId=289' in metrics['road_inventory']['source']
    assert metrics['emission_reduction']['value']==pytest.approx(1647.02455683*.4*2/365)
    assert metrics['public_cost']['value'] is None and metrics['avoided_cases']['value'] is None
    calc=result['calculation'];assert NOTICE in calc['conditions'] and calc['policy_effect_validated'] is False
    saved=make_document(calc['input'],calc)
    assert dumps(parse_document(dumps(saved),material.codes,[])[0]['calculation'])==dumps(calc)
    from clicomap.reporting.assistant_report import freeze_result,report_html,metrics_csv
    record=freeze_result(result,{})
    assert '공식 상세자료' in report_html(record) and '보고값 소계' in metrics_csv(record).decode('utf-8-sig')


def test_long_term_context_accepts_reported_scope_but_preserves_missing_and_source(admitted):
    from clicomap.data_access.regional_policy_evidence import emission_context
    rows=emission_context(admitted,'11680',[2020,2021]).set_index(['year','field'])
    road=rows.loc[(2020,'road_nox_tpy')]
    assert road.value==pytest.approx(1647.02455683) and road.status=='reported_inventory_subtotal'
    assert road.physical_inventory_complete==False and road.detail_blank_cells==0
    assert pd.isna(rows.loc[(2021,'road_nox_tpy'),'value'])


def test_headless_loader_detects_correction_changed_during_read(tmp_path,monkeypatch):
    paths=DataPaths(tmp_path/'inputs',tmp_path/'outputs');paths.processed.mkdir(parents=True)
    paths.capss_correction.write_bytes(BUNDLE.read_bytes())
    monkeypatch.setattr(planning_inputs,'read_geography',lambda p:pd.DataFrame({'sgg_code':['11680']}))
    original=planning_inputs.read_tables
    def changing(revisions):
        result=original(revisions);paths.capss_correction.write_bytes(b'changed during read');return result
    monkeypatch.setattr(planning_inputs,'read_tables',changing)
    with pytest.raises(ValueError,match='파일이 변경'):planning_inputs.load_planning_inputs(paths)


def test_long_term_missing_inventory_uses_existing_unavailable_notice(monkeypatch):
    from clicomap.dashboard import long_term_history as ui
    monkeypatch.setattr(ui,'load_combined_bundle',lambda:dict(records=[dict(year=2020)]))
    monkeypatch.setattr(ui,'annual_context',lambda *args:pd.DataFrame())
    monkeypatch.setattr(ui.pd,'read_parquet',lambda *args,**kwargs:pd.DataFrame())
    missing=('missing',None,None)
    with pytest.raises(ValueError,match='연도별 배출자료가 없습니다'):
        ui._load.__wrapped__(*([missing]*7),'11680',missing)


def test_question_ui_allows_admitted2020_and_invalidates_changed_conditions(admitted,monkeypatch):
    from datetime import date
    from streamlit.testing.v1 import AppTest
    from clicomap.dashboard import planning_data
    from assistant_support import inputs
    material=replace(inputs(),capss=admitted,versions={'response_model':'synthetic_transport',
        'capss_inventory_2020':source.version(file_revision(BUNDLE))})
    geo=pd.DataFrame(dict(sgg_code=list(material.codes),sido_name=['서울특별시']*2,sgg_short_name=['종로구','강남구']))
    monkeypatch.setattr(planning_data,'load_inputs',lambda:(geo,material.capss,material.edges,None))
    monkeypatch.setattr(planning_data,'data_versions',lambda *a:material.versions)
    monkeypatch.setattr(planning_data,'input_revision',lambda:())
    monkeypatch.setattr(planning_data,'load_target_context',lambda:{})
    from clicomap.assistant import provider
    monkeypatch.setattr(provider,'configured',lambda:False)
    app=AppTest.from_string('from clicomap.dashboard.policy_assistant import render\nrender()',default_timeout=30).run()
    app.button(key='assistant_example').click().run()
    assert not app.exception and app.selectbox(key='as_base_year').value==2020
    assert any('보고값 소계' in c.value for c in app.caption)
    app.date_input(key='as_start').set_value(date(2021,1,1))
    app.text_input(key='as_target_group').set_value('전체 차량')
    for key,value in [('target_share',100.),('restriction',50.),('compliance',80.)]:
        app.number_input(key='as_'+key).set_value(value)
    app.text_area(key='as_source_note').set_value('합성 정책 비율·공간 연결 가정 · 공식 재고로 조건부 계산')
    app.checkbox(key='as_confirmed').check()
    next(b for b in app.button if b.label=='이 조건으로 계산하기').click().run()
    assert not app.exception and not app.error
    record=app.session_state['assistant_record']
    assert record['result']['calculation']['versions']['capss_inventory_2020']['bundle_sha256']==source.BUNDLE_SHA256
    assert {b.key for b in app.get('download_button')}>={'assistant_html','assistant_csv','assistant_json'}
    app.number_input(key='as_compliance').set_value(60.).run()
    assert 'assistant_html' not in {b.key for b in app.get('download_button')}
