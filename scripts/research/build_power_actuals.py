"""Freeze public 2025 plant records with HWPX cell coordinates and blanks.

Read-only originals. No PDF/HWPX code or external entities are executed. The
small, manually reviewed cost-plan extract is not a receipt or a field result.
"""
from decimal import Decimal
from hashlib import sha256
import json
from pathlib import Path
import xml.etree.ElementTree as ET
from zipfile import ZipFile

ROOT=Path(__file__).resolve().parents[2]
RAW=ROOT/'clicomap/data/raw/site_cost_followup_2026-10-23'
OUT=ROOT/'data/power_actuals/2026-10-23'
NS={'hp':'http://www.hancom.co.kr/hwpml/2011/paragraph'}


def hwpx_cells(path):
    with ZipFile(path) as archive:
        info=archive.getinfo('Contents/section0.xml')
        if info.file_size>2_000_000:raise ValueError('Unexpected HWPX section size')
        root=ET.fromstring(archive.read(info))
    table=root.find('.//hp:tbl',NS)
    if table is None:raise ValueError('HWPX table is missing')
    cells=[];grid={}
    for row in table.findall('./hp:tr',NS):
        for cell in row.findall('./hp:tc',NS):
            addr=cell.find('./hp:cellAddr',NS).attrib;span=cell.find('./hp:cellSpan',NS).attrib
            r,c=int(addr['rowAddr']),int(addr['colAddr'])
            rs,cs=int(span['rowSpan']),int(span['colSpan'])
            text=''.join(t.text or '' for t in cell.findall('.//hp:t',NS)).strip()
            entry=dict(row=r,column=c,row_span=rs,column_span=cs,text=text)
            cells.append(entry)
            for ri in range(r,r+rs):
                for ci in range(c,c+cs):
                    if (ri,ci) in grid:raise ValueError('Overlapping HWPX cells')
                    grid[(ri,ci)]=entry
    return cells,grid


def freeze(name,value):
    payload=(json.dumps(value,ensure_ascii=False,indent=2,sort_keys=True,allow_nan=False)+'\n').encode('utf-8')
    path=OUT/name
    if path.exists():
        if path.read_bytes()!=payload:raise ValueError('Frozen output differs: '+name)
    else:path.write_bytes(payload)
    return sha256(payload).hexdigest()


def main():
    OUT.mkdir(parents=True,exist_ok=True)
    sources=[]
    titles={
        'komipo_emissions_index.html':'중부발전 대기오염물질 배출현황 공표 목록',
        'komipo_2026_detail.html':'중부발전2025 실적 공개 게시물 (2026-06-12)',
        'komipo_2025_mass.hwpx':'발전소 대기오염물질 배출량 현황(2025년)',
        'komipo_2025_concentration.hwpx':'발전소 대기오염물질 배출농도 현황(2025년)',
        'keco_best_practices2.pdf':'고효율 MPS 집진설비 사업계획서 샘플',
    }
    for name,title in titles.items():
        receipt=json.loads((RAW/(name+'.source.json')).read_text(encoding='utf-8'))
        if sha256((RAW/name).read_bytes()).hexdigest()!=receipt['sha256']:
            raise ValueError('Raw source hash differs: '+name)
        sources.append(dict(receipt,id=name,title=title,path=(RAW/name).relative_to(ROOT).as_posix()))
    cells,grid=hwpx_cells(RAW/'komipo_2025_mass.hwpx')
    ccells,_=hwpx_cells(RAW/'komipo_2025_concentration.hwpx')
    def value(r,c):
        entry=grid[(r,c)];text=entry['text']
        return dict(raw=text,value=None if text in ('','-') else float(Decimal(text.replace(',',''))),
                    missing_reason='공란' if text=='' else '원문 대시 (0으로 해석하지 않음)' if text=='-' else None,
                    source_cell=dict(row=entry['row']+1,column=entry['column']+1,
                                     row_span=entry['row_span'],column_span=entry['column_span']))
    plants=[]
    for r in range(2,13):
        name=grid[(r,0)]['text'];total=name=='합계'
        record=dict(id='komipo25_total' if total else 'komipo25_'+str(r-2),name=name,
                    scope='전사 합계' if total else '발전소 연간 집계',year=2025,published_date='2026-06-12',
                    source_id='komipo_2025_mass.hwpx',locator=f'1쪽 표 {r+1}행 (제목행 포함)',
                    generation_mwh=None,pm25_kg_mwh=None,
                    rounding_quantum_tonnes_gwh=.001,
                    boundary_review_required=total or name in ('서울복합','세종복합'),
                    boundary_note='전사 합계는 전국 계통계수가 아님' if total else
                    '전력·열 공급 및 배분 경계 추가 검토 대상; 비교에서 제외' if name in ('서울복합','세종복합') else
                    '발전량의 소내소비 포함·현장 공급 경계는 추가 확인 필요',
                    evidence_type='발전사 공개 연간 실적·원단위 (원시 TMS·발전량 독립 검증 아님)')
        for p,col in [('SOx',1),('NOx',3),('TSP',5),('all',7)]:
            record[p]=dict(mass_tonnes=value(r,col),intensity_tonnes_gwh=value(r,col+1))
        plants.append(record)
    if [r['name'] for r in plants]!=['보령기력','보령복합','신보령','신서천','제주기력','제주내연','제주복합','인천복합','서울복합','세종복합','합계']:
        raise ValueError('Unexpected plant names/order')
    reconciliations=[]
    for p in ('SOx','NOx','TSP','all'):
        known=[r[p]['mass_tonnes']['value'] for r in plants[:-1] if r[p]['mass_tonnes']['value'] is not None]
        known_sum=sum(known);reported=plants[-1][p]['mass_tonnes']['value']
        if known_sum!=reported:raise ValueError('Published mass sum differs: '+p)
        reconciliations.append(dict(pollutant=p,known_sum_tonnes=known_sum,reported_total_tonnes=reported,
                                     blank_or_dash_plants=sum(r[p]['mass_tonnes']['value'] is None for r in plants[:-1]),
                                     interpretation='수치가 있는 행의 합계 대조. 공란·대시를 물리적0으로 채우지 않음'))
    notes=[
        '자료는2025년 발전소별 연간 공개 실적이다. 전국 전력 가중평균·시간별 한계계수나 정책 인과효과는 미확보.',
        '원문 원단위 단위 톤/GWh는 수치상 kg/MWh와 같다. 소비단 kg/kWh로 쓸 때는1000으로 나누고 공급비를 한 번 적용.',
        '발전사 공표 원단위의 분모 원시 발전량·소내소비 포함 여부는 독립 대조하지 못했다. 열 공급·배분이 미확정인 검토 대상과 전사 합계는 자동 비교에서 제외.',
        '보령복합 NOx 배출량124톤과 공란 원단위를 각각 보존. 공란을0이나 전사 원단위로 대체하지 않음.',
        '원단위는 원문 각주에 따라 소수 넷째자리에서 반올림. 표기0.000은 무배출의 증거가 아님.',
        'TSP 총먼지는 PM2.5와 다른 종점이다. 발전소별 입경분율 미확보로 PM2.5를 임의 환산하지 않음.',
        '농도표 TSP 단위가 원문에 mg/Sm²로 표기됨. 임의로 mg/Sm³로 고치거나 농도×유량의 질량 계산에 사용하지 않음.',
        '제주내연 NOx 기준119와 평균141.9ppm이 함께 표기됨. 평균·기준·가동구간 정의를 추가 확인해야 하므로 이 표만으로 법규 위반을 판정하지 않음.',
        '다른 연도·지역의 난방·육상전력에 적용하는 값은 발전원·연도 전용 대용값이며 실제 해당 정책의 계통 배출계수가 아님.',
    ]
    # Narrow visible extract, reviewed from rendered PDF page2 (printed1).
    cost_plan=dict(id='mps_plan_2024',name='익명 수요공장 MPS 집진설비 사업계획',
        source_id='keco_best_practices2.pdf',locator='PDF2쪽 / 인쇄1쪽 사업계획요약',
        evidence_type='사업계획·예상효과',facility_id=None,facility_name_redacted=True,
        price_year=2024,vat_included=None,
        period='협약2024-06-18~11-30; 계획된 시험·사업 기간',
        complete_site_cost_ledger=False,paid_receipt_available=False,
        planned_total_krw=1397894000,planned_government_krw=978525000,planned_private_krw=419368000,
        funding_components_minus_total_krw=-1000,
        expected_dust_reduction_tonnes_year=154.5,
        expected_maintenance_saving_table_krw_year=347000000,
        expected_maintenance_saving_text_krw_year=340000000,
        expected_power_saving_krw_year=76000000,
        actual_installation_krw=None,actual_operating_krw_year=None,actual_dust_reduction_kg=None,
        limitations=['사업계획서의 예산·예상효과이며 설치 준공·정산·실제 운영 실적이 아님.',
                     '유지관리비 절감 표347백만원과 본문340백만원 불일치. 임의 선택·평균하지 않음.',
                     '지원금+민간부담이 총사업비보다1000원 적음. 원문 값을 자동 정정하지 않음.',
                     '익명 수요현장을 다른 기업·굴뚝 실적과 매칭하지 않음. 가려진 이름 복원 금지.',
                     '예상 먼지 감축을 PM2.5 감축으로 해석하지 않음. 전력비 절감액을 kWh로 역산할 요금·기간 원장 미확보.'])
    outputs={name:freeze(name,obj) for name,obj in [
        ('source_manifest.json',dict(sources=sources,failed_candidates=[
            dict(item='대한펄프 ID FAN 사례 보관본',reason='공개 보관본 연결 시간초과; 원문 미확보, 검색요약의 투자비·절감량은 채택하지 않음'),
            dict(item='남부발전 Air KOSPO 실적',reason='TLS 연결 실패; 원문 확보하지 못함. 인증서 검증을 끄지 않음')
        ])),('plant_records.json',dict(year=2025,published_date='2026-06-12',records=plants,
            reconciliations=reconciliations,limitations=notes)),
        ('source_cells.json',dict(mass=cells,concentration=ccells,coordinate_base=0)),
        ('cost_review.json',dict(records=[cost_plan],complete_site_cost_ledgers=0))]}
    freeze('audit.json',dict(schema=1,new_documents=len(sources),outputs=outputs,
        plant_rows=10,company_total_rows=1,nox_intensity_rows=9,pm25_intensity_rows=0,
        original_units_preserved=True,review='HWPX내 Preview/PrvImage.png와 표 셀좌표를 대조. PDF2쪽 계획·예상효과를 영상 확인.'))
    print(json.dumps(dict(outputs=outputs,plants=10,nox_intensities=9,pm25_intensities=0),ensure_ascii=False))


if __name__=='__main__':main()
