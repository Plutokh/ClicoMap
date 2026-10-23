"""Read immutable public workbooks/HTML and freeze a versioned reconciliation."""
from datetime import date
from hashlib import sha256
from html import unescape
import json
from pathlib import Path
import re
import sys

import openpyxl
from openpyxl.utils.datetime import from_excel

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from clicomap.data_access.field_costs import load_field_costs

RAW = ROOT / 'clicomap/data/raw/field_costs_2026-10-23'
OUT = ROOT / 'data/field_settlements/2026-10-23'
EXPECTED = {
    'kdhc_payments_2020.xlsx': '2f1aea353368d7540b08ee32533e9b8a9c3abd303143e0b2335528243b62016d',
    'kdhc_payments_2022.xlsx': '7c05195c10d4dac79deca806c7080d37fad53807fff7fe55b713de7ad0419fe8',
    'kdhc_payments_2023.xlsx': 'ff4ad79ed6445c5e40d9175c7cb0b81c4d5cca653659b6a0197d60441f961901',
    'envinfo_yongin_2023.html': '2172fd9e9a71f9420797c804b47ec2d580c065fe514b2e332ea8f9605a2186c5',
    'envinfo_yongin_2024.html': 'acf099a57bf91b6ad87619e37a72be6e3828da8b084af87c759e3aeee16713ec',
    'kdhc_plb_main_bidlist.json': '3e56738859ea8a3d5aafb99b15deda9f4464a9b477c194838473b070fbccc26a',
    'kdhc_plb_main_bidview.json': 'f84c90438b637cfdb1c4d58c6640f257d7b555b890559473bb77cad789553c92',
    'kdhc_plb_extra_bidlist.json': '277b9a36777a33ca3c05eede1848a46e91e45859bf8fbb6e3d708aab3ef55296',
    'kdhc_plb_extra_bidview.json': '871980968cd7290eab34eb6d9b89f39cfd841cce35a49af86c7bcff18edf4ce2',
}


def dump(name, value):
    body = (json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False) + '\n').encode()
    target = OUT / name
    if target.exists():
        if target.read_bytes() != body:
            raise ValueError('Frozen evidence differs: ' + name)
    else:
        target.write_bytes(body)


def original(name, title, locator, page=None):
    p = RAW / name
    b = p.read_bytes()
    receipt = json.loads(Path(str(p) + '.source.json').read_text(encoding='utf-8'))
    digest = sha256(b).hexdigest()
    if digest != receipt['sha256'] or len(b) != receipt['bytes'] or (name in EXPECTED and digest != EXPECTED[name]):
        raise ValueError('Source digest changed: ' + name)
    return dict(id=name, title=title, locator=locator, path=p.relative_to(ROOT).as_posix(), sha256=digest,
                bytes=len(b), url=receipt['url'], source_page=page or receipt['url'],
                request_method=receipt['method'], request_json=receipt.get('request_json'),
                retrieved_at_utc=receipt['retrieved_at_utc'], status='확보한 공식 공개 원문')


def sheet_rows(year, wanted):
    name = f'kdhc_payments_{year}.xlsx'
    book = openpyxl.load_workbook(RAW / name, read_only=True, data_only=False)
    try:
        if len(book.sheetnames) != 1 or book.epoch.date() != date(1899, 12, 30):
            raise ValueError('Workbook sheet/date basis changed')
        sheet = book.active
        header = [c.value for c in next(sheet.iter_rows(min_row=4, max_row=4, max_col=9))]
        assert header == ['순번', '구분' if year == 2020 else '계약종류', '담당부서', '계약명', '계약상대자', '계약일자', '준공일자', '계약금액(원)', '준공금액(원)']
        cohort = sheet['A3' if year == 2020 else 'A2'].value
        assert str(year) in cohort and '준공일' in cohort
        found = []
        for rownum in wanted:
            cells = next(sheet.iter_rows(min_row=rownum, max_row=rownum, max_col=9))
            assert all(c.data_type != 'f' for c in cells)
            v = [c.value for c in cells]
            assert all(type(v[n]) is int and v[n] >= 0 for n in (7, 8))
            found.append(dict(source_id=name, sheet=sheet.title, cell_range=f'A{rownum}:I{rownum}',
                row=rownum, title=v[3], provider=v[4], department=v[2], kind=v[1],
                contract_start=from_excel(v[5], book.epoch).date().isoformat(),
                contract_end=from_excel(v[6], book.epoch).date().isoformat(),
                contract_amount_krw=v[7], completion_amount_krw=v[8],
                original_cells={c.coordinate:c.value for c in cells},
                amount_type='공식 공개 준공금액',
                cash_paid_krw=None, vat_basis=None, actual_annual_om_krw=None,
                actual_incremental_om_krw=None, yongin_allocated_installation_krw=None,
                date_basis='준공일 기준 공개목록; 계약·준공일자는 Excel 1900 체계 일련번호. 실제 측정 수행일·대금지급일 아님'))
        return found
    finally:
        book.close()


def section(s, marker):
    start = s.index(marker)
    return unescape(re.sub(r'\s+', ' ', re.sub('<[^>]*>', ' ', s[start:s.index('<!-- //', start)]))).strip()


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    old = load_field_costs()
    used_old = [f'envinfo_yongin_{y}.html' for y in range(2018, 2023)] + ['envinfo_exchangeEnergy.js',
        'kdhc_yongin_measurement_2022_detail.json', 'kdhc_yongin_measurement_2022_bidview.json']
    sources = [old['sources'][n] for n in used_old]
    annual = []
    for r in old['site']['annual']:
        annual.append(dict(year=r['year'], nox_t=r['nox_t'], sox_t=r['sox_t'], dust_t=r['pm_unresolved_t'],
            dust_basis='unresolved_PM', dust_label='먼지(PM), 입경 미확정', pm25_t=None,
            total_air_reported_t=r['total_air_reported_t'], energy_tj=r['energy_tj'], energy_display_tj=r['energy_display_tj'],
            energy_basis='공식 코드의 저장단위 변환·소수3자리 내림; 원시 정밀도 별도 보존',
            investment_status=r['investment_table_status'], source_id=r['source_id']))
    for year, expected in [(2023, (8.551, 720.047)), (2024, (4.989, 496.441))]:
        name = f'envinfo_yongin_{year}.html'
        s = (RAW / name).read_text(encoding='utf-8')
        assert '한국지역난방공사_용인지사' in s
        air = section(s, '<!-- 의무 14.')
        inv = section(s, '<!-- 의무 12.')
        masses = [float(v.replace(',', '')) for v in re.findall(r'(?:질소산화물\(Nox\)|황산화물\(SOX\)|먼지\(TSP\))\s+([\d.,]+)\s+ton', air)]
        assert len(masses) == 3 and masses == [expected[0], 0, 0] and '총배출량' not in air
        # Ignore obsolete commented-out conversion code; adopt the visible direct TJ field.
        visible = re.sub(r'<!--.*?-->', '', s, flags=re.S)
        cell = re.search(r'에너지 총량</th>\s*<td[^>]*>(.*?)</td>', visible, re.S)[1]
        tj = float(re.search(r'([\d.,]+)\s+TJ', re.sub('<[^>]*>', ' ', cell))[1].replace(',', ''))
        assert tj == expected[1]
        annual.append(dict(year=year, nox_t=masses[0], sox_t=masses[1], dust_t=masses[2], dust_basis='TSP',
            dust_label='먼지(TSP)', pm25_t=None, total_air_reported_t=None, energy_tj=tj, energy_display_tj=f'{tj:.3f}',
            energy_basis='원문 직접 표시 TJ·소수3자리; 주석의 숨은 원시값·예전 내림식을 적용하지 않음',
            investment_status='하이픈·0 아님' if inv.endswith(' -') else '공란·0 아님', source_id=name))
        sources.append(original(name, f'용인지사 {year}년 공개 환경정보', '의무8 에너지총량 직접TJ / 의무12 투자 / 의무14 NOx·SOx·TSP'))
    records = sheet_rows(2023, [102, 471]) + sheet_rows(2020, [210, 461, 567, 1036])
    ids = ['yongin_measure2022', 'yongin_maintenance2023', 'plb_main', 'plb_extra', 'dongbaek_measure2020q1', 'yongin_maintenance2020']
    for r, key in zip(records, ids):
        r['id'] = key
        r['site_scope'] = '용인지사' if key.startswith('yongin') else ('동백열원' if key.startswith('dongbaek') else '본사 발주·현장별 배분 미확보')
        r['annual_om_eligible'] = False
    measured = records[0]
    c = old['contracts']['contracts'][0]
    assert measured['title'] == c['title'] and measured['contract_end'] == c['contract_end']
    assert measured['provider'] == '주식회사한국환경연구소'
    assert (measured['contract_amount_krw'], measured['completion_amount_krw']) == (21260632, 18774723)
    measured.update(notice_no=c['notice_no'], po_no='306100-2022-PRS-005', unit_award_display_raw=c['award_amount_raw'],
        unit_award_display_krw=1822160, public_award_source_id='kdhc_yongin_measurement_2022_detail.json',
        match_type='동일 제목·지사·업체·종료일 맥락 대조, 공통 계약ID 없음',
        match_keys=['title', 'department/site', 'provider', 'contract_end'],
        scope='용인지사 온수보일러 대기오염물질 자가측정; 개별 버너 기술의 추가 측정비 여부 미확인',
        exclusion='계약기간이 2022~2023년에 걸침. 연간 실제비용·증분 O&M·지급일자별 현금흐름 미확보')
    for suffix, r in [('main', records[2]), ('extra', records[3])]:
        name = f'kdhc_plb_{suffix}_bidview.json'
        bid = json.loads((RAW / name).read_text(encoding='utf-8'))
        b = bid['bidInfo']; item = bid['bidItems'][0]
        assert b['case_nm'] == r['title'] and b['hope_dt'] == r['contract_end'].replace('-', '')
        assert item['item_qty'] == 1
        r.update(notice_no=b['bid_no'], po_no=b['po_no'], public_bid_source_id=name,
            match_type='동일 제목·발주부서·납기 맥락 대조; 현장별 배분 미확보', scope=b['content'],
            contract_set_quantity=item['item_qty'], quantity_unit=item['unit_nm'],
            burner_count=24 if suffix == 'extra' else None,
            exclusion='본사 총액계약을 용인 설치비로 전용·균등분배하지 않음. 현장별 호기·공사범위·정산 배분표 필요')
        sources.append(original(name, r['title'] + ' 공개 입찰상세', 'bidInfo.content / contract_way / bidItems.item_qty·unit'))
        sources.append(original(f'kdhc_plb_{suffix}_bidlist.json', r['title'] + ' 공개 입찰목록', '낙찰 상태 공고·원공고 구분'))
    records[4]['exclusion'] = '동백열원 2020년 1분기만 대상. 용인지사 2022~2023년 계약과 범위·기간이 달라 차액을 증분비용으로 계산하지 않음'
    for r in (records[1], records[5]):
        r['exclusion'] = '지사 전체 기계 정비범위. 버너·대기방지시설에 귀속한 증분 비중 미확보'
    for year in (2020, 2022, 2023):
        page = original(f'kdhc_payments_{year}_page.html', f'{year}년 준공 기준 공개목록 안내', '준공기준일 / 공개 첨부파일')
        sources.append(page)
        sources.append(original(f'kdhc_payments_{year}.xlsx', f'{year}년 준공 기준 계약·준공금액',
            '4행 머리글, H열 계약금액/ I열 준공금액; 준공일 기준·500만원 이상', page['url']))
    limits = [
        '준공금액은 공식 공개된 계약 완료 금액이며 지급일자별 현금 지급원장이 아니다. 부가세 포함 여부는 원문에서 확인되지 않았다.',
        '낙찰 단가·계약금액·준공금액·환경정보 총투자비는 같은 비용의 다른 단계·경계일 수 있어 합산하지 않는다.',
        '계약일·준공일이 실제 용역 수행일 전체를 나타내는지, 측정횟수·계절성·수량·기술별 귀속·기준안 비용은 미확보다.',
        '2023년부터 먼지는 TSP로 명시되고 합계행이 없다. 앞선 입경 미확정 PM과 직접 차이를 계산하지 않으며 PM2.5는 전 기간 미확보다.',
        '2023년부터 총에너지는 직접 표시 TJ를 채택했다. 지사 총에너지를 개별 버너 연료량·부분부하·인과 감축량으로 사용하지 않는다.',
        '공개 2025년 KDHC 검색 결과 없음은 배출량 0이 아니다. 2024년까지 확보한 시계열만 연결했다.',
        '2019~2020년 투자보고와 2022~2023년 측정비의 가격연도·기간·범위가 다르므로 검증된 동일기간 비용효과를 산출하지 않는다.',
    ]
    dump('records.json', dict(schema_version=1, annual=annual, contracts=records,
        selected_contract_id='yongin_measure2022', limitations=limits, scope='용인·동백 포함 지사와 본사 후보계약을 구분'))
    dump('source_manifest.json', dict(sources=sources, unavailable=[
        '버너별 실제 연료·부분부하·같은 운전조건의 배출 원계량', '본사 PLB 계약 현장별 호기·설치비 정산 배분',
        '계약 실측횟수·수량·수행일 및 지급일자별 현금원장', '기술별 증분 측정·정비·인건비·연료비와 기준안 비용',
        'PM2.5 직접 계측 및 농도·노출·건강편익 연결자료']))
    dump('audit.json', dict(outputs={n:sha256((OUT/n).read_bytes()).hexdigest() for n in ['records.json','source_manifest.json']},
        upstream_versions=old['versions'], profile=dict(annual_years=7, contract_records=6,
        contextual_measurement_match=1, exact_common_key_matches=0, actual_annual_om_records=0, source_files=len(sources)),
        workbook_analysis='read-only openpyxl in bundled Python; source cells have no formulas; no workbook edited'))
    print('연간7 / 계약6 / 원문', len(sources))


if __name__ == '__main__':
    main()
