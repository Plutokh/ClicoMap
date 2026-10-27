"""Freeze visually transcribed certificate points and read-only registry context."""
from datetime import datetime
from hashlib import sha256
import json
from pathlib import Path

import openpyxl

ROOT = Path(__file__).resolve().parents[2]
RAW = ROOT / 'clicomap/data/raw/field_costs_2026-10-23'
OUT = ROOT / 'data/boiler_load/2026-10-23'
SOURCES = {
    'venturi_lnb_KR101745427B1.pdf': ('43f694a6cd578188781faff19306cb23ff98f15100d9a99ab9f57ace12ece1ab',
        'KR101745427B1 등록특허 첨부 저녹스버너 검사결과서 사본', 'PDF18쪽 도면8, 결과서15A-10의 1~3절',
        '특허 첨부 검사결과서 사본; KECO 직접 배포 원본 미확보'),
    'keco_lnb_models_2026-02-13.xlsx': ('a5dcbe756723aa20535b2d7739fdf310f7ef36be14535ddc4645d34eac93a2ec',
        'KECO 저녹스버너 인정모델 현황 2026.2.', '저녹스버너 설치지원사업 인정모델!A230:Z230',
        '공식 목록의 2026-02-13 스냅샷; 현재 재검사 성능표 아님'),
    'keco_lnb_2026_page.html': ('7862d85da0b862584944082878427688646952fb480ff406d2a58d4c850251fa',
        '한국환경공단 저녹스버너 인정모델 현황 공지', 'article_seq=99079; 게시일2026-02-13, 첨부 XLSX 링크',
        '공식 공지; 목록의 게시 시점과 출처 확인'),
}


def dump(name, value):
    b = (json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False) + '\n').encode()
    p = OUT / name
    if p.exists() and p.read_bytes() != b:
        raise ValueError('기존 동결 근거와 다름: ' + name)
    if not p.exists():
        p.write_bytes(b)


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    sources = []
    for name, (digest, title, locator, status) in SOURCES.items():
        p = RAW / name
        raw = p.read_bytes()
        receipt = json.loads(Path(str(p) + '.source.json').read_text(encoding='utf-8'))
        if sha256(raw).hexdigest() != digest or receipt['sha256'] != digest or receipt['bytes'] != len(raw):
            raise ValueError('원문 SHA256·receipt 불일치: ' + name)
        sources.append(dict(id=name, title=title, locator=locator, status=status,
            path=p.relative_to(ROOT).as_posix(), sha256=digest, bytes=len(raw), url=receipt['url'],
            request_method=receipt['method'], retrieved_at_utc=receipt['retrieved_at_utc']))
    books = [openpyxl.load_workbook(RAW / 'keco_lnb_models_2026-02-13.xlsx', read_only=True, data_only=v) for v in (False, True)]
    try:
        f, b = [book['저녹스버너 설치지원사업 인정모델'] for book in books]
        assert [b[x].value for x in ('A230','D230','E230','M230','V230','W230','Y230','Z230')] == ['15A-10','LB-800','LNG',661.3,'DBHI-SS1000',10,208,7.891]
        assert b['P230'].value == datetime(2020,2,21) and b['Q230'].value == datetime(2027,2,27)
        assert b['R230'].value == '유효'
        cells = {c.coordinate:(c.value.isoformat() if isinstance(c.value, datetime) else c.value)
                 for row in b.iter_rows(min_row=230,max_row=230,max_col=26) for c in row}
        registry = dict(source_id='keco_lnb_models_2026-02-13.xlsx', sheet=b.title, cell_range='A230:Z230',
            snapshot_date='2026-02-13', cached_cells=cells,
            original_unit_formulas={x:f[x].value for x in ('N230','X230')},
            cached_units={x:b[x].value for x in ('N230','X230')},
            match='관리번호·모델·정격연료량·보일러 모델·용량 일치. 동일 형식의 적용범위만 확인.',
            limitation='2020년 성적발급일은 2015년 측정일을 대체하지 않음. 유효 표시는 목록 작성시점 기준. 현재 26열에 부하별 측정농도 없음.')
    finally:
        for book in books:
            book.close()
    rows = [
        ('100±5',103.5,684.5,32.2,10.6,3.4,230.7,10476,10.3),
        ('90±5',91.6,606.1,33.9,18.3,3.4,226.2,9160,10.0),
        ('80±5',77.3,511.2,32.2,17.4,3.5,212.7,8240,8.5),
        ('70±5',70.4,465.5,29.4,15.7,3.2,208.4,7892,9.0),
        ('60±5',61.2,405.0,27.6,14.9,3.7,203.6,6648,8.8),
        ('50±5',53.4,353.3,26.2,13.9,3.1,198.7,5150,9.0),
    ]
    keys = ('nominal_load_band','load_percent','fuel_nm3_h','nox_ppm_4pct_o2','co_ppm_4pct_o2',
        'measured_oxygen_percent','flue_temperature_c','feedwater_l_h','steam_pressure_kg_cm2')
    points = [dict(zip(keys, row), source_id='venturi_lnb_KR101745427B1.pdf', locator='18쪽 도면8, 2~3절',
        status='검사사본 측정값; 정상상태 시험점') for row in rows]
    assert max(abs(p['load_percent'] - p['fuel_nm3_h']/661.3*100) for p in points) < .1
    profile = dict(id='lb800-15a10-2015-copy', manufacturer='흥국공업(주)', model='LB-800', fuel='LNG',
        boiler_manufacturer='동보중공업', boiler_model='DBHI-SS1000', boiler_capacity_t_h=10,
        rated_fuel_nm3_h=661.3, report_id='15A-10', report_date='2015-04-13', criteria_date='2015-04-09',
        source_id='venturi_lnb_KR101745427B1.pdf', reference_oxygen_percent=4, points=points,
        reported_average=dict(nox_ppm=30.2, co_ppm=15.1, oxygen_percent=3.4),
        applicant_claim=dict(nox_ppm=28.8, removal_efficiency_percent=60, status='1절 신청업체 제시 내용; 측정 평균·전후 감축률 아님'),
        volume_temperature_pressure_basis=None, actual_efficiency_curve=None, measured_stack_flow_nm3_h=None,
        load_definition='원문 실제 측정부하율. 연료/정격연료×100과 0.1%p 이내 일치하나 유효열 부하·열효율을 의미한다고 단정하지 않음.',
        domain_percent=[53.4,103.5], registry_context=registry)
    records = dict(schema_version=1, profile=profile,
        transcription=dict(method='PDF18쪽 도면8 육안 확인 후 수기 전사. OCR 자동 추정 아님.',
            columns=len(keys), rows=6, signed_copy_date='2015-04-13', original_pdf_pages=18),
        exclusions=[
            '특허10쪽 자체시험 표1은 O2 단위 PPM 표기·본문 산소5% 설명이 있어 4% 검사표와 혼합하지 않음.',
            '본문의 성적서 도면7 안내와 실제 도면8 위치가 불일치. 도면8을 원문 위치로 사용.',
            '신청자 주장28.8ppm·60%와 측정표 평균30.2ppm은 서로 다른 항목.',
            '제조사 카탈로그의 용량별 그래프를 고정 기기의 부분부하 곡선으로 오독하지 않음.',
            '현장·호기 식별자가 없는 용인 설치 주장과 용인 투자비·중앙PLB24대 비용을 이 검사모델에 배분하지 않음.'],
        limitations=[
            '2015년 검사사본 한 기종의 6개 시험점. 반복성·측정불확도·다른 계절·다른 기종 검증 자료 없음.',
            '실제 부하53.4~103.5% 내 인접점 구간 선형 보간만 허용. 100%는 실측점103.5%와 구별되는 보간값.',
            '91.6%에서 NOx가103.5%보다 높음. 비단조 응답을 보존하며 일반 비선형 연소모델로 주장하지 않음.',
            '시험점의 연료량·농도를 입력 운전시간 동안 유지한다는 시나리오. 기동·정지·과도운전·습도·열화 미반영.',
            '같은 시간 비교는 같은 열공급량을 보장하지 않음. 같은 열공급 비교의 두 효율·발열량·체적상태 일치는 사용자 가정.',
            '효율이 같다면 같은 열공급량의 연료는 같고 저부하는 필요한 운전시간만 늘림.',
            'O2 보정된 ppm 농도 차이는 kg 감축률이 아님. 대응되는 건배기가스 유량·상태·질량환산 기준이 없어 질량 미산출.',
            'PM2.5·2차 생성·확산·노출·역학 경로가 없어 NOx농도를 미세먼지 건강편익으로 직접 환산하지 않음.',
            '연료비 차이는 동일 단가 가정에 따른 항목별 시나리오. 실제 설치비·증분운영비가 없어 총순편익·원/kg 미산출.'],
        missing_inputs=[dict(input=k, purpose=v, status='미확보') for k,v in [
            ('현장 식별자·기종 적용 확인','다른 현장으로의 전용 검증'),
            ('시간별 부하·기동정지·연료 계량','실제 운전기간 활동량과 시험점 가정 대체'),
            ('공급수·증기의 온도/압력/유량·엔탈피와 저위발열량','실제 유효열과 부하별 효율'),
            ('같은 건가스·표준상태·산소 기준의 배기가스 유량','NOx 질량 환산'),
            ('동일 현장 전후 NOx·활동량·대조조건','인과감축 검증'),
            ('동일 기기 실제 설치비·증분운영비·세금/가격연도','전체 비용과 투자 비교'),
            ('PM2.5와 전구물질 반응·확산·노출·건강 함수','농도·건강 편익')]])
    dump('records.json', records)
    dump('source_manifest.json', dict(schema_version=1, sources=sources))
    dump('audit.json', dict(outputs={n:sha256((OUT/n).read_bytes()).hexdigest() for n in ('records.json','source_manifest.json')},
        source_hashes={s['id']:s['sha256'] for s in sources}, quality=dict(unique_loads=6, observed_points=6,
            missing_stack_flow=6, missing_actual_efficiency=6, extrapolation_allowed=False,
            load_fuel_max_rounding_difference_pp=max(abs(p['load_percent']-p['fuel_nm3_h']/661.3*100) for p in points))))
    print('LB-800 검사사본6점·공식목록1행·원문3개 SHA256 확인')


if __name__ == '__main__':
    main()
