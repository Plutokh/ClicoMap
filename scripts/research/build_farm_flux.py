"""Freeze visually reviewed source cells and limited intervention references.

The39x24 matrix was extracted with pdfplumber from the public supplement and
visually checked on PDF pages2–5. It is embedded to avoid a runtime PDF dependency.
"""
from datetime import datetime
from hashlib import sha256
import json
from pathlib import Path
from zipfile import ZipFile
import xml.etree.ElementTree as ET

ROOT=Path(__file__).resolve().parents[2]
OUT=ROOT/'data/farm_flux/2026-10-24'
SOURCES=[('clicomap/data/raw/agri_followup_2026-10-24/commercial_2023.xml', 'e30d96065f87a0b3c411da00b4661a2eea3dff56c5bc217ed81b726eb538a10c', '장성 상업돈사 관측 연구 (2023)'), ('clicomap/data/raw/agri_followup_2026-10-24/animals-13-03347-s001.zip', 'ea2f47719dea26824325c05cb407935e2c762f05293fe07bf6e26ca919a0d0ac', '장성 측정별 보충자료 (공개 NLM,2023)'), ('clicomap/data/raw/agri_followup_2026-10-24/PMC10649674.1-metadata.json', '1515ac68e86f8d30a0b658a76e101df6b9f85733f62e134724ac54324eef1dac', 'NLM 공개자료 버전·이용조건 메타데이터'), ('clicomap/data/raw/agri_followup_2026-10-24/groundchannel_2025.xml', '43f6eb011909f31aebd390d0f029907002d79f1d9d6e8da7291e4ce1de963672', '국내 지하채널 돈사 계절 관측 (2025)'), ('clicomap/data/raw/agri_followup_2026-10-24/animals-15-01892-s001.zip', '6d42791ee1216324f3e51feb53f4e376503aa18eab028774029ffddaa2f880dc', '지하채널 돈사 보충자료 (공개 NLM,2025)'), ('clicomap/data/raw/agri_followup_2026-10-23/nias_lowprotein_2024.html', '021221803d561217b2d8558fc6964ed75108c8e973613808396d0b7a8052cdf6', '국립축산과학원 저단백 사료 공식 안내 (2024)'), ('clicomap/data/raw/agri_followup_2026-10-23/nias_lowprotein_2024.hwpx', '3a77b3626f698fb272289257d3c12202359f8c960475512375b00014d13393f4', '국립축산과학원 저단백 사료 실험 (2024)'), ('clicomap/data/raw/agri_followup_2026-10-23/snu_phasefeed_2016.html', 'ce70f883eba036580d46a268d4515f6a25efb76a15374923a65599076b65c704', '국내 단계별 사료·질소수지·비용 실험 (2016)')]
TABLE_ROWS=[
    (2, 1, '20.05.21 313 23 3394 23.6 54.5 27.9 60.0 0.00 35.03 20.63 10.88 13.87 322.72 184.27 134.68 13.87 0.91 287.69 0.03 163.65 0.02 123.81 0.01'),
    (2, 2, '20.06.05 421 33 16617 29.2 57.4 31.2 55.4 0.36 196.22 127.00 27.60 1.76 291.28 n/a 105.61 1.40 0.33 95.06 0.03 n/a n/a 78.01 0.03'),
    (2, 3, '20.06.16 421 44 11601 27.3 52.7 29.1 60.9 0.12 80.02 37.63 18.38 2.31 253.63 70.02 51.65 2.19 0.36 173.61 0.04 32.39 0.01 33.28 0.01'),
    (2, 4, '20.06.23 421 51 16617 30.7 50.3 30.0 55.1 0.22 102.02 30.13 16.63 1.54 246.97 100.69 n/a 1.32 0.31 144.95 0.05 70.56 0.02 n/a n/a'),
    (2, 5, '20.08.20 383 47 18728 34.8 56.6 32.7 66.6 0.15 58.22 23.38 16.00 1.41 144.16 87.77 58.87 1.26 0.36 85.94 0.04 64.40 0.03 42.87 0.02'),
    (2, 6, '20.08.28 383 55 17582 32.8 67.2 32.1 71.7 0.00 35.96 17.91 7.73 1.33 72.76 53.78 22.84 1.33 0.36 36.79 0.01 35.87 0.01 15.12 0.01'),
    (2, 7, '20.09.24 403 26 4399 26.0 56.6 27.6 70.4 0.01 42.93 15.00 4.67 10.81 145.39 71.49 31.14 10.80 0.71 102.46 0.01 56.49 0.01 26.47 0.00'),
    (2, 8, '20.10.06 404 38 2950 19.7 46.0 29.6 76.0 0.00 38.49 30.36 24.40 8.81 968.38 377.48 86.04 8.81 0.40 929.89 0.06 347.13 0.02 61.64 0.00'),
    (2, 9, '20.10.22 389 54 2771 17.5 64.7 28.1 77.5 0.00 188.17 124.00 34.86 7.56 645.88 436.12 121.54 7.56 0.33 457.71 0.03 312.12 0.02 86.68 0.01'),
    (2, 10, '20.11.05 389 68 2546 16.3 31.0 26.8 68.9 0.00 41.18 30.43 10.71 6.07 727.38 353.50 165.44 6.07 0.25 686.20 0.04 323.08 0.02 154.73 0.01'),
    (3, 1, '21.02.18 307 63 934 -1.0 64.2 27.2 81.1 0.00 62.55 32.50 9.75 5.79 400.60 252.51 70.28 5.79 0.12 338.05 0.01 220.01 0.01 60.53 0.00'),
    (3, 2, '21.03.11 374 28 2030 15.9 39.3 28.7 67.3 0.02 109.01 73.13 43.38 0.59 467.59 284.03 218.29 0.57 0.02 358.58 0.02 210.90 0.01 174.91 0.01'),
    (3, 3, '21.03.30 374 47 2935 18.1 33.1 28.1 76.3 0.00 358.84 244.88 41.88 5.07 974.07 733.80 164.70 5.07 0.25 615.24 0.04 488.92 0.03 122.82 0.01'),
    (3, 4, '21.04.14 374 62 2876 14.8 35.8 28.0 69.3 0.00 199.51 146.30 91.67 6.63 469.87 480.77 167.20 6.63 0.32 270.37 0.02 334.47 0.02 75.53 0.01'),
    (3, 5, '21.05.13 389 35 14109 29.0 46.0 30.6 67.8 0.00 59.91 40.00 20.00 1.89 424.77 240.62 93.40 1.89 0.41 364.86 0.12 200.62 0.06 73.40 0.02'),
    (3, 6, '21.06.09 351 55 17604 31.1 52.6 31.6 56.4 0.00 67.57 33.17 19.50 0.39 327.31 195.95 106.83 0.39 0.12 259.74 0.11 162.78 0.07 87.33 0.04'),
    (3, 7, '21.07.29 351 63 24540 33.8 52.0 33.5 63.0 0.00 60.19 30.00 16.33 0.61 n/a 266.22 74.44 0.61 0.25 n/a n/a 236.22 0.14 58.11 0.04'),
    (3, 8, '21.09.15 353 62 6576 30.1 55.1 29.6 55.1 0.00 48.44 19.14 5.86 0.79 498.12 187.56 107.51 0.79 0.09 449.69 0.07 168.42 0.03 101.65 0.02'),
    (3, 9, '21.09.30 353 77 5545 27.3 57.4 28.8 63.7 1.36 52.85 19.43 11.29 2.67 446.22 202.56 86.11 1.30 0.12 393.38 0.05 183.13 0.03 74.83 0.01'),
    (3, 10, '21.10.19 376 46 1154 16.4 62.2 28.7 81.2 0.00 55.75 26.38 14.25 6.30 345.56 243.22 106.56 6.30 0.12 289.80 0.01 216.85 0.01 92.31 0.00'),
    (4, 1, '20.05.21 1059 153 91112 24 54 29 42 0.00 35.03 20.63 10.88 8.64 403.29 n/a 103.60 8.64 4.52 368.26 0.28 n/a n/a 92.73 0.07'),
    (4, 2, '20.06.05 1059 168 196555 29 57 31 48 0.36 196.22 127.00 27.60 1.08 676.65 209.20 n/a 0.72 0.80 480.43 0.78 82.20 0.13 n/a n/a'),
    (4, 3, '20.06.16 1064 177 129717 27 53 29 62 0.12 80.02 37.63 18.38 1.53 229.94 139.33 n/a 1.41 1.03 149.91 0.16 101.70 0.11 n/a n/a'),
    (4, 4, '20.06.23 1040 151 178445 31 50 30 52 0.22 102.02 30.13 16.63 0.88 n/a 120.81 291.34 0.66 0.67 n/a n/a 90.69 0.14 274.71 0.41'),
    (4, 5, '20.08.20 1085 135 289327 35 57 32 63 0.15 58.22 23.38 16.00 0.33 67.11 52.85 n/a 0.18 0.28 8.89 0.02 29.48 0.07 n/a n/a'),
    (4, 6, '20.08.28 1085 143 218592 33 67 32 72 0.00 35.96 17.91 7.73 0.51 70.04 57.70 40.08 0.51 0.61 34.08 0.06 39.79 0.07 32.36 0.06'),
    (4, 7, '20.09.10 1065 134 95282 26 70 29 66 0.00 71.97 27.14 13.57 2.01 129.57 74.46 53.76 2.01 1.08 57.60 0.05 47.32 0.04 40.19 0.03'),
    (4, 8, '20.10.22 1169 134 42410 18 65 26 67 0.00 188.17 124.00 34.86 4.15 344.44 243.56 115.00 4.15 0.93 156.27 0.05 119.56 0.04 80.14 0.03'),
    (4, 9, '20.11.05 1271 137 42286 16 31 25 55 0.00 41.18 30.43 10.71 6.49 414.23 294.22 134.45 6.49 1.34 373.05 0.11 263.79 0.08 123.73 0.04'),
    (4, 10, '21.02.18 1340 158 20827 -1 64 26 64 0.00 62.55 32.50 9.75 19.22 1876.91 1164.37 393.09 19.22 1.98 1814.36 0.25 1131.87 0.15 383.34 0.05'),
    (4, 11, '21.03.11 1306 124 39024 16 39 26 48 0.02 109.01 73.13 43.38 9.78 980.41 593.75 344.37 9.77 1.82 871.40 0.23 520.62 0.14 301.00 0.08'),
    (5, 1, '21.03.30 1206 144 44950 18 33 26 42 0.00 358.84 244.88 41.88 6.54 769.68 535.65 168.98 6.54 1.51 410.84 0.13 290.77 0.09 127.11 0.04'),
    (5, 2, '21.04.14 1236 129 38960 15 36 26 50 0.00 199.51 146.30 91.67 20.54 1489.12 758.91 190.49 20.54 4.05 1289.61 0.36 612.62 0.17 98.82 0.03'),
    (5, 3, '21.06.09 1182 139 208269 31 53 31 62 0.00 67.57 33.17 19.50 1.15 319.44 129.75 78.12 1.15 1.20 251.87 0.39 96.58 0.15 58.62 0.09'),
    (5, 4, '21.07.21 1182 188 226800 34 46 34 57 0.00 47.52 20.78 14.83 1.58 n/a 178.01 103.94 1.58 1.78 n/a n/a 157.23 0.26 89.10 0.15'),
    (5, 5, '21.07.29 1182 139 300608 34 52 33 62 0.00 60.19 30.00 16.33 1.18 n/a 380.48 129.68 1.18 1.76 n/a n/a 350.48 0.78 113.35 0.25'),
    (5, 6, '21.09.15 1127 133 116986 30 55 30 61 0.00 48.44 19.14 5.86 6.33 467.11 170.67 96.00 6.33 3.91 418.68 0.38 151.52 0.14 90.14 0.08'),
    (5, 7, '21.09.30 1127 148 71013 27 57 29 63 1.36 52.85 19.43 11.29 8.32 307.52 n/a 112.15 6.96 2.63 254.68 0.14 n/a n/a 100.87 0.06'),
    (5, 8, '21.10.19 1182 166 36689 16 62 27 57 0.00 62.55 26.38 14.25 17.18 415.74 382.41 153.01 17.18 3.32 353.19 0.10 356.03 0.10 138.76 0.04'),
]


def dump(path,value):
    body=(json.dumps(value,ensure_ascii=False,indent=2,allow_nan=False)+'\n').encode('utf-8')
    if path.exists() and path.read_bytes()!=body:raise ValueError('Frozen output differs: '+str(path))
    path.write_bytes(body)


def build():
    sources=[]
    for relative,digest,title in SOURCES:
        p=ROOT/relative
        if sha256(p.read_bytes()).hexdigest()!=digest:raise ValueError('Original changed: '+relative)
        meta=json.loads(Path(str(p)+'.source.json').read_text(encoding='utf-8'))
        sources.append(dict(meta,id=p.name,path=relative,title=title,sha256=digest,bytes=p.stat().st_size))
    archive=ROOT/'clicomap/data/raw/agri_followup_2026-10-24/animals-13-03347-s001.zip'
    with ZipFile(archive) as z:pdf=z.read('animals-2669095-SI.pdf')
    if sha256(pdf).hexdigest()!='4e8523e264ce90621905ca88347f929df32f30db592c6c39b6b59d0d07f2164c':raise ValueError('Supplement PDF changed')
    observations=[]
    for page,row,raw in TABLE_ROWS:
        cells=raw.split()
        if len(cells)!=24:raise ValueError('Expected24 source columns')
        values=[None if x=='n/a' else float(x) for x in cells[1:]]
        group='piglet' if page<4 else 'growing-finishing'
        date=datetime.strptime(cells[0],'%y.%m.%d').date().isoformat()
        concentrations={}
        flags=[]
        for i,pollutant in enumerate(('NH3','TSP','PM10','PM2.5')):
            bg=values[7+i];ex=values[11+i];ec=values[15+i*2];ef=values[16+i*2]
            concentrations[pollutant]=dict(unit='ppm' if i==0 else 'µg/m³',background=bg,outlet=ex,
                reported_net=ec,reported_annualized_ef_kg_head_year=ef)
            if ex is not None and bg is not None and ec is not None and abs((ex-bg)-ec)>1e-7:
                flags.append(pollutant+': 표시 반올림값의 차분과 공표EC 차이;원문값 보존')
        for smaller,larger in [('PM10','TSP'),('PM2.5','PM10')]:
            a=concentrations[smaller]['outlet'];b=concentrations[larger]['outlet']
            if a is not None and b is not None and a>b:flags.append('배기 '+smaller+'>'+larger+';분획별 별도 측정·불확도 확인 필요')
        observations.append(dict(id=group+'-'+date,group=group,group_label='자돈' if page<4 else '육성·비육돈',
            date=date,animals=int(values[0]),age_days=int(values[1]),ventilation_m3_h=values[2],
            outdoor_temperature_c=values[3],outdoor_relative_humidity_pct=values[4],
            indoor_temperature_c=values[5],indoor_relative_humidity_pct=values[6],
            concentrations=concentrations,exact_measurement_hours=None,measured_pressure_kpa=None,
            source_assumed_pressure_kpa=100.4436,source_id='animals-13-03347-s001.zip',
            locator=dict(table='S1' if page<4 else 'S2',pdf_page=page,data_row_on_page=row),
            raw_cells=cells,quality_flags=flags,status='공개 논문 회차 평균;원시 시간별 관측 아님'))
    article=ET.parse(ROOT/'clicomap/data/raw/agri_followup_2026-10-24/groundchannel_2025.xml').getroot()
    table=article.find(".//table-wrap[@id='animals-15-01892-t003']")
    if table is None:raise ValueError('Seasonal table3 missing')
    seasonal=dict(source_id='groundchannel_2025.xml',locator='Table1/3;Methods2.1;SupplementS4/S5',
        labels=['여름2020','늦가을2019','겨울2019'],head=[171,161,176],days=[14,16,16],
        reported_ventilation_m3_h_head=[87.1,44.3,31.5],reported_nh3_ppm=[11.0,24.2,26.8],
        reported_nh3_g_day_au=[111.0,125.0,107.1],au_live_mass_kg=500,
        same_room=True,same_animals=False,intervention_control=False,
        note='같은 방의 다른 계절·사육군. 공표계절평균 곱으로 일별 배출을 재생하지 않음. 설치/운영 지급액 미확보.')
    references=[dict(id='nias-low-protein-2024',source_id='nias_lowprotein_2024.hwpx',
        outlet_nh3_ppm_control=[9.35,10.30,8.48],outlet_nh3_ppm_treatment=[4.07,6.08,5.46],
        reported_phase_reduction_pct=[56.48,40.94,35.64],reported_overall_reduction_pct=47,
        arithmetic_mean_phase_reduction_pct=sum([56.48,40.94,35.64])/3,
        treatment_protein_change_percentage_points=-4,head_per_room=48,room_count=2,days=83,
        ventilation_m3_h=None,nh3_mass_reduction_kg=None,actual_feed_paid_krw=None,
        reuse='공공누리2유형:출처표시·상업적 이용금지. 원문/이미지 외부 재배포 없음. 로컬 검토 사실·조건만 보존.',
        note='47%의 가중 정의·각 단계 시간 미확보. 세 단계 단순평균과 다르며 임의로 고치지 않음. 농도효율을 질량효율로 전용 금지.'),
        dict(id='snu-phase-feed-2016',source_id='snu_phasefeed_2016.html',locator='Table8 protein main effects',
        groups=['CON','P4','P5','LP5'],reported_13_week_feed_cost_krw_head=[87585,84230,87326,82023],
        reported_p_value=.55,cost_basis='당시 실험사료 비용 산정;현재가격·실제지급 검증 아님',
        nh3_emissions_measured=False,actual_feed_paid_krw=None,
        note='단백질 주효과 평균,에너지×단백질8개 조합 셀값 아님. 비용차이 통계적 유의성 미확인. 질소배설 Table6는 별도24두시험;NIAS2024농도시험과 같은 현장/돼지로 결합하지 않음.')]
    records=dict(schema='farm-flux-sources-v1',as_of='2026-10-24',site='전남 장성 상업 양돈장',
        observational_scope='2020-05~2021-10,자돈20회/육성비육19회,각6h이상 주간측정;정확한 회차시간과 시간별 원시값 미확보',
        observations=observations,seasonal_reference=seasonal,intervention_references=references,
        missing_fields=['회차별 정확한 측정시간','회차 안 동시 시간별 유량·농도 원시값','NH3환산T위치·유량 기준상태·수분 보정 상세',
            '실제 돈방유입 농도(본문 외기언덕 대용)','같은현장 개입 전후·비교군','같은현장 실제 설치·운영 지급액','NH3→2차PM 농도반응·건강자료'])
    manifest=dict(schema='farm-flux-manifest-v1',as_of='2026-10-24',sources=sources,
        archive_member=dict(source_id='animals-13-03347-s001.zip',name='animals-2669095-SI.pdf',bytes=len(pdf),sha256=sha256(pdf).hexdigest()),
        attribution='NIH NLM NCBI PMC Article Datasets와 원저자/학술지에 출처 표시.2026-10-24 수집시점 보존본;최신값 보장·기관 보증 아님.',
        no_paid_cost_or_causal_join=True)
    OUT.mkdir(parents=True,exist_ok=True)
    dump(OUT/'records.json',records);dump(OUT/'source_manifest.json',manifest)
    missing={p:sum(o['concentrations'][p]['outlet'] is None for o in observations) for p in ('NH3','TSP','PM10','PM2.5')}
    dump(OUT/'audit.json',dict(schema='farm-flux-audit-v1',observations=len(observations),group_counts={'piglet':20,'growing-finishing':19},
        missing_outlet_counts=missing,pm_fraction_inversions=sum(any('배기 ' in x for x in o['quality_flags']) for o in observations),
        source_pdf_visually_reviewed_pages=[2,3,4,5],
        outputs={n:sha256((OUT/n).read_bytes()).hexdigest() for n in ('records.json','source_manifest.json')}))
    print(json.dumps(dict(observations=len(observations),missing=missing),ensure_ascii=False))


if __name__=='__main__':build()
