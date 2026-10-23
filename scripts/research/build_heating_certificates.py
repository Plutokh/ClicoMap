"""Freeze public certification tables; keep test conditions and metric bases separate."""
from hashlib import sha256
from html.parser import HTMLParser
import json
from pathlib import Path
import re

ROOT = Path(__file__).resolve().parents[2]
RAW = ROOT/'clicomap/data/raw/heat_certificates_2026-10-23'
OUT = ROOT/'data/heating_certificates/2026-10-23'
EXPECTED = {
    'kea_heatpump_export.xls':'5b19ea49c5762152d72da672e9969e6dd011602ce3889023b616fe8fde6361cc',
    'kea_boiler_export.xls':'434790cbe98d2f62648f668d95e51522fff25efae0a754ff8ef07976e9ab4f27',
    'kea_heatpump_list.html':'d175ed07780dc051a7f3c4f7afbd8598a317213e7f56c2e52734d47ba579b04e',
    'kea_boiler_list.html':'7b8b4be38ecd3ef474948817b52d87723bb8966d74da678f3ae34c741c2a90ec',
    'kea_regulation_2026.pdf':'02c2045aa465443b39cbadf5f431af2f36544d8a0a5277075a346c20d7b2990c',
    'kea_regulation_2026_notice.html':'1e1ac511ca0ac6ccee3e552306a0205e956b6a9af4d8504db969282ee9b4702d',
}
HEADERS = ['번호','인증번호','모델명','업체명','시험기관명','품목명','용량','용량_수치','효율','효율_수치',
    '제품특징','형식','우편번호','주소','대표전화번호','인증일자','인증만료일자']


class Table(HTMLParser):
    def __init__(self):
        super().__init__(); self.rows=[]; self.row=None; self.cell=None
    def handle_starttag(self,tag,attrs):
        if tag=='tr': self.row=[]
        elif tag in ('th','td') and self.row is not None: self.cell=[]
        elif tag=='br' and self.cell is not None: self.cell.append('\n')
    def handle_data(self,data):
        if self.cell is not None: self.cell.append(data)
    def handle_endtag(self,tag):
        if tag in ('td','th') and self.row is not None and self.cell is not None:
            self.row.append(' '.join(''.join(self.cell).split())); self.cell=None
        elif tag=='tr' and self.row is not None:
            if self.row: self.rows.append(self.row)
            self.row=None


def table(name):
    parser=Table(); parser.feed((RAW/name).read_bytes().decode('euc-kr'))
    assert parser.rows[1] == HEADERS
    assert all(len(r)==17 for r in parser.rows[2:])
    return parser.rows[2:]


def efficiency(text):
    """A heat-input rate or an unlabelled model-specific % is not HHV efficiency."""
    m=re.search(r'열효율\(총발열량기준\)\[%\]\s*:\s*(\d+(?:\.\d+)?)',text)
    if m is None:
        m=re.search(r'^(\d+(?:\.\d+)?)%\(총발열량\s*기준\)',text)
    return float(m[1])/100 if m and 0<float(m[1])<=100 else None


def dump(name,value):
    p=OUT/name; body=(json.dumps(value,ensure_ascii=False,indent=2,allow_nan=False)+'\n').encode()
    if p.exists() and p.read_bytes()!=body:
        raise ValueError('동결 자료가 달라 새 버전이 필요합니다: '+name)
    if not p.exists(): p.write_bytes(body)


def main():
    OUT.mkdir(parents=True,exist_ok=True)
    sources=[]
    for name,expected in EXPECTED.items():
        p=RAW/name; raw=p.read_bytes()
        receipt=json.loads(Path(str(p)+'.source.json').read_text(encoding='utf-8'))
        assert sha256(raw).hexdigest()==receipt['sha256']==expected and len(raw)==receipt['bytes']
        locator=('PDF152~153쪽, 인쇄303~306쪽, 부속22의 표2~5' if name.endswith('.pdf') else
            'HTML 원문 표; .xls 내보내기는 실제 euc-kr HTML, 시트·수식 없음' if name.endswith('.xls') else '공식 제품목록 또는 규정공지')
        sources.append(dict(id=name,path=p.relative_to(ROOT).as_posix(),sha256=expected,bytes=len(raw),
            url=receipt['url'],request_method=receipt['method'],retrieved_at_utc=receipt['retrieved_at_utc'],locator=locator,
            title='한국에너지공단 '+name,status='공식 공개 인증 보고·규정; 현장 운전계량 아님'))
    heatpumps=[]
    for index,r in enumerate(table('kea_heatpump_export.xls'),3):
        values=re.search(r':\s*(\d+\.\d+/\d+\.\d+/\d+\.\d+/\d+\.\d+/\d+\.\d+)$',r[8])
        assert values and r[8]==r[9]
        c=[float(v) for v in values[1].split('/')]
        cap=re.fullmatch(r'난방정격능력\[W\]\s*:\s*(\d+)',r[6]); assert cap
        heatpumps.append(dict(id='hp-'+r[1],certificate_id=r[1],model=r[2],manufacturer=r[3],test_agency=r[4],
            cooling_eer=c[0],heating_cop=dict(zip(('heating1','heating2','defrost','low_temperature'),c[1:])),
            reported_rated_heating_capacity_w=int(cap[1]),condition_capacities_w=None,
            type=r[11],certified=r[15],expires=r[16],source_id='kea_heatpump_export.xls',html_table_row=index,
            raw_capacity=r[6],raw_efficiency=r[8],status='공단 인증목록의 제품 보고 시험값; 원시험성적서 미확보'))
    boilers=[]
    for index,r in enumerate(table('kea_boiler_export.xls'),3):
        eta=efficiency(r[8]); water=r[11].startswith('온수|')
        boilers.append(dict(id='boiler-'+r[1],certificate_id=r[1],model=r[2],manufacturer=r[3],test_agency=r[4],
            hhv_efficiency=eta,raw_capacity=r[6],raw_efficiency=r[8],raw_features=r[10],type=r[11],
            warm_water=water,comparison_eligible=water and eta is not None,
            exclusion='온수 범위·명시된 양의 HHV효율 확인' if water and eta is not None else
                '증기 등 열매 경계가 달라 온수 전환 비교 제외' if not water else '입열률·0·미표시 효율은 HHV 열효율로 적용 불가',
            certified=r[15],expires=r[16],source_id='kea_boiler_export.xls',html_table_row=index))
    assert len(heatpumps)==11 and len(boilers)==499
    assert len({r['id'] for r in heatpumps})==11 and len({r['id'] for r in boilers})==499
    conditions=[
        dict(id='heating1',label='난방정격1',air_dry_c=7,air_wet_c=6,inlet_water_c=40,outlet_water_c=45,water_flow='정격 유량 결정'),
        dict(id='heating2',label='난방정격2',air_dry_c=7,air_wet_c=6,inlet_water_c=None,outlet_water_c=55,water_flow='난방정격 유량 적용'),
        dict(id='defrost',label='난방제상',air_dry_c=2,air_wet_c=1,inlet_water_c=40,outlet_water_c=None,water_flow='난방정격 유량 적용'),
        dict(id='low_temperature',label='난방저온',air_dry_c=-15,air_wet_c=None,inlet_water_c=None,outlet_water_c=45,water_flow='난방정격 유량 적용'),
    ]
    for c in conditions:
        c.update(source_id='kea_regulation_2026.pdf',locator='PDF152쪽 오른쪽 인쇄304쪽 표3',
            interpretation='원문 - 는 미지정으로 보존. 다른 시험조건 간 온도보간·계절COP 미산출.')
    records=dict(schema_version=1,heatpumps=heatpumps,boilers=boilers,conditions=conditions,
        source_scope='공단2026-10-23 취득 스냅샷. 인증목록의 보고 효율·COP이며 현장연간 계량·제품 우열 검증 아님.',
        coverage=dict(heatpump_list_count=11,heatpump_export_count=11,boiler_list_count=500,boiler_export_count=499,
            boiler_coverage_complete=False,boiler_count_conflict='목록500건과 내보내기499건 불일치 원인 미확정. 전체 모집단·완전조사 주장 금지.'),
        exclusions=['냉방 EER를 난방 COP로 사용하지 않음. 규정 최소기준3.2/2.7/2.6/2.0을 제품 측정값으로 쓰지 않음.',
            '보일러 입열률120~133%·효율0·기종참조만 있는 %를 HHV효율로 자동 채우지 않음.',
            '상세 인증서 조회에서 확보한 것은 보고서 뷰어HTML뿐이며 시험성적서·조건별 실제용량은 미확보.'],
        limitations=['동일 열량은 동일 온도·압력·시간의 열서비스를 보장하지 않음. 온수 열등급·부하 충족은 별도 사용자 확인.',
            'COP는 시험조건별 제품 보고값. 건물 분포·외기 시계열·제어·축열·분배손실·계절성·열화는 미반영.',
            '조건 간 출수·입수 조건도 달라 외기온도만의 곡선으로 보간하거나 단순 평균해 연간COP로 쓰지 않음.',
            '정격 능력만 확보했고 저온·제상 실제 능력과 원시험성적서는 미확보. 설비 대수·최대부하 충족 자동 판정 금지.',
            '보일러는 HHV 효율 보고값을 일정하게 전용하는 가정. 노후 현장 효율·부분부하곡선 아님.',
            '발전소 과거 연간 원단위는 전국·지역 공급·추가수요의 한계배출계수가 아님. 선택 시 명시적 대용 시나리오.',
            '실제 설치·증분유지비·요금청구·계절수요 미확보. 조건부 에너지비와 투자 순편익을 구분.',
            '기준 보일러 NOx 계수·양쪽 부대전력이 없으면 순배출 미산출. 발전소 TSP를 PM2.5로 사용하지 않음.'])
    dump('records.json',records); dump('source_manifest.json',dict(schema_version=1,sources=sources))
    dump('audit.json',dict(outputs={n:sha256((OUT/n).read_bytes()).hexdigest() for n in ('records.json','source_manifest.json')},
        source_hashes={s['id']:s['sha256'] for s in sources},quality=dict(heatpump_records=11,boiler_records=499,
            eligible_warm_water_boilers=sum(r['comparison_eligible'] for r in boilers),actual_site_cost_records=0,
            actual_seasonal_cop_records=0,source_format='HTML exports (.xls), not binary workbooks',duplicate_certificates=0)))
    print('동결: 히트펌프11개·보일러499개·난방조건4개·공개원문6개')


if __name__=='__main__': main()
