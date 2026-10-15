"""Offline checks against lost totals, ambiguous headers and overlapping VKT."""
import hashlib
import json

import openpyxl
import pandas as pd
import pytest

from scripts.research.acquire_road_update_inputs import audit_fleet, audit_vkt, checked_source, TYPES, USES, REGIONS


@pytest.fixture
def fleet_files(tmp_path):
    csv = tmp_path / 'fleet.csv'
    headers = ['기준일자', '시도_코드', '시군구_코드', '동_코드', '연료_코드', '시도명',
               '사용본거지 시군구', '읍면동(행정동)', '연료']
    headers += [t + (f'.{i}' if i else '') for i in range(3) for t in TYPES] + ['계']
    rows = [['202608', '11', '11110', '11110101', 'd', '서울', '종로구', '동1', '경유'] + list(range(1, 13)) + [78],
            ['202608', '11', '11110', '11110102', 'd', '서울', '종로구', '동2', '경유'] + [1] * 12 + [12]]
    pd.DataFrame(rows, columns=headers).to_csv(csv, index=False, encoding='cp949')
    xlsx = tmp_path / 'fleet.xlsx'
    book = openpyxl.Workbook()
    for i, use in enumerate(USES):
        book.active.cell(7, 6 + i * 4, use)
        for j, vehicle in enumerate(TYPES):
            book.active.cell(8, 6 + i * 4 + j, vehicle)
    book.save(xlsx)
    return csv, xlsx


def test_fleet_group_mapping_preserves_disjoint_counts(fleet_files):
    data, audit = audit_fleet(*fleet_files)
    assert data.registered_vehicles.sum() == audit['vehicles'] == 90
    assert audit['duplicate_keys'] == audit['row_balance_failures'] == 0
    assert data.loc[data.use.eq('영업용') & data.vehicle_type.eq('화물'), 'registered_vehicles'].item() == 12
    assert not audit['emissions_share_ready']


@pytest.mark.parametrize('corruption', ['duplicate', 'total', 'negative', 'fraction', 'missing'])
def test_fleet_bad_rows_cannot_be_promoted(fleet_files, corruption):
    csv, xlsx = fleet_files
    frame = pd.read_csv(csv, encoding='cp949', dtype=str)
    if corruption == 'duplicate':
        frame = pd.concat([frame, frame.iloc[[0]]])
    else:
        field, value = {'total': ('계', '1'), 'negative': ('승용', '-1'),
                        'fraction': ('승용', '1.5'), 'missing': ('연료', None)}[corruption]
        frame.loc[0, field] = value
    frame.to_csv(csv, index=False, encoding='cp949')
    with pytest.raises(ValueError):
        audit_fleet(csv, xlsx)


def test_unconfirmed_group_headers_rejected(fleet_files):
    csv, xlsx = fleet_files
    book = openpyxl.load_workbook(xlsx)
    book.active.cell(7, 6, '불명')
    book.save(xlsx)
    with pytest.raises(ValueError, match='grouped header'):
        audit_fleet(csv, xlsx)


def test_vkt_preserves_zero_and_marks_aggregate_overlap(tmp_path):
    layout = '<rMateGrid>' + ''.join(f'<DataGridColumn dataField="{r}" headerText="{r}"/>' for r in REGIONS) + '</rMateGrid>'
    record = dict(YEAR='2023', CAR_USE_NM='전체', CAR_CLS_NM='계', FUEL_CLS_NM='경유', **{r: 31 for r in REGIONS})
    record['SEOUL'] = 0
    path = tmp_path / 'vkt.json'
    path.write_text(json.dumps([record]), encoding='utf-8')
    data, audit = audit_vkt(path, 2023, layout)
    assert len(data) == 18 and data.aggregate_row.all()
    assert data.loc[data.region_field.eq('SEOUL'), 'source_zero'].item()
    assert audit['zero_cells'] == 1 and audit['unit'] == 'km/vehicle/day'
    assert not audit['district_resolution']
    path.write_text(json.dumps([record, record]), encoding='utf-8')
    with pytest.raises(ValueError, match='Duplicate'):
        audit_vkt(path, 2023, layout)
    path.write_text(json.dumps([record]), encoding='utf-8')
    with pytest.raises(ValueError, match='wrong-year'):
        audit_vkt(path, 2024, layout)


def test_changed_source_bytes_rejected(tmp_path):
    path = tmp_path / 'source.csv'
    path.write_bytes(b'a,b\n1,2\n')
    url, page = 'https://example.test/source.csv', 'https://example.test/'
    meta = dict(sha256=hashlib.sha256(path.read_bytes()).hexdigest(), bytes=path.stat().st_size,
                request_url=url, source_page=page, kind='data', form=None, http_status=200)
    path.with_name(path.name + '.source.json').write_text(json.dumps(meta), encoding='utf-8')
    assert checked_source(tmp_path, path.name, url, page, 'data', None)['sha256'] == meta['sha256']
    path.write_bytes(b'a,b\n99,2\n')
    with pytest.raises(ValueError, match='changed'):
        checked_source(tmp_path, path.name, url, page, 'data', None)
