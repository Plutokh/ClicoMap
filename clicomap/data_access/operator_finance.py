"""Original DART cells and Seoul route metadata; no policy allocation or cash inference."""
from copy import deepcopy
from collections import Counter
from html.parser import HTMLParser
import json
from pathlib import Path
import re
from urllib.parse import urlsplit, parse_qs
from .paths import REPOSITORY
from .replay_predictions import digest, code_digest
from clicomap.utils.file_revision import file_revision

FOLDER=Path('data/operator_finance/2026-10-26')
REVIEW_FILES=('source_manifest.json','facts.json','validation.json','route_crosscheck.json')
OPERATOR=dict(id='samwha',name='삼화상운',legal_name='삼화상운 주식회사',
              scope='whole_company_separate_financial_statements')
REUSED_FOLDER=Path('data/bus_operations/2026-10-25')
REUSED_FILES=('source_manifest.json','validation.json','fleet_fuel.json','raw/route-distance.xlsx','raw/route-days.parquet','raw/fleet-fuel.xlsx')


class Tables(HTMLParser):
    """Preserve literal cells and unit/period context without evaluating page scripts."""
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.tables=[];self.contexts=[];self.table=None;self.row=None;self.cell=None;self.recent=''
    def handle_starttag(self,tag,attrs):
        if tag=='table':
            if self.table is not None:raise ValueError('중첩 재무 표는 별도 검토가 필요합니다.')
            self.table=[];self.contexts.append(self.recent[-1000:])
        elif self.table is not None and tag=='tr':self.row=[]
        elif self.row is not None and tag in ('td','th'):self.cell=[]
    def handle_data(self,text):
        self.recent=(self.recent+' '+text)[-1200:]
        if self.cell is not None:self.cell.append(text)
    def handle_endtag(self,tag):
        if tag in ('td','th') and self.cell is not None:
            self.row.append(' '.join(''.join(self.cell).split()));self.cell=None
        elif tag=='tr' and self.row is not None:
            self.table.append(self.row);self.row=None
        elif tag=='table' and self.table is not None:
            self.tables.append(self.table);self.table=None


def norm(text):
    return ''.join(text.split())


def amount(raw,scale=1):
    """A dash is a source marker, not a fabricated zero; parentheses retain sign."""
    value=norm(raw)
    if value in ('','-','－','—'):return None
    negative=value.startswith('(') and value.endswith(')')
    if negative:value=value[1:-1]
    if not re.fullmatch(r'-?(?:\d+|\d{1,3}(?:,\d{3})+)',value):
        raise ValueError('재무 원문 숫자 형식을 확인하세요: '+raw)
    result=int(value.replace(',',''))
    return (-result if negative else result)*scale


def label(text):
    text=re.sub(r'\(주석[^)]*\)','',norm(text))
    return re.sub(r'^[ⅠⅡⅢⅣⅤⅥⅦⅧⅨⅩⅪⅫIVX]+[.．]','',text)


INCOME={
    'revenue':'매출액','cost_of_sales':'매출원가','transport_cost':'운송원가',
    'sga':'판매비와관리비','operating_profit':'영업이익',
    'nonoperating_income':'영업외수익','nonoperating_expenses':'영업외비용',
    'equity_method_income':'지분법이익','tax':'법인세비용(수익)','net_income':'당기순이익',
    'sga_utilities':'수도광열비',
}
CASH={
    'operating_cashflow':'영업활동으로인한현금흐름',
    'investing_cashflow':'투자활동으로인한현금흐름',
    'vehicle_acquisition_cashflow_as_printed':'차량운반구의취득',
}


def parse_statement(text,source_id,current_year):
    parser=Tables();parser.feed(text);tables=parser.tables
    if norm(tables[0][0][0])!=norm(OPERATOR['legal_name']):raise ValueError('재무제표 회사가 다릅니다.')
    for index,year in ((1,current_year),(2,current_year-1)):
        whole=norm(' '.join(' '.join(r) for r in tables[index]))
        if f'{year}년01월01일' not in whole or f'{year}년12월31일' not in whole:
            raise ValueError('당기·전기 회계기간을 확인하세요.')
    income=[i for i,t in enumerate(tables) if t and any(r and label(r[0])=='매출액' for r in t)
            and any(r and label(r[0])=='영업이익' for r in t)]
    cash=[i for i,t in enumerate(tables) if t and any(r and label(r[0])=='영업활동으로인한현금흐름' for r in t)]
    assets=[i for i,t in enumerate(tables) if t and {'기초금액','취득','감가상각비','기말금액'}<={norm(c) for c in t[0]}
            and any(r and norm(r[0])=='차량운반구' for r in t)
            and any(r and norm(r[0])=='정부보조금' for r in t)]
    if len(income)!=1 or len(cash)!=1 or len(assets)!=2:raise ValueError('수록 재무 표의 고유한 경계를 확인하세요.')
    observations=[]

    def add(key,year,table_index,row_index,column,scale,unit_table):
        row=tables[table_index][row_index];raw=row[column]
        observations.append(dict(id=f'{source_id}:{year}:{key}',metric=key,year=year,
            raw=raw,value_krw=amount(raw,scale),source_id=source_id,table_index=table_index,
            row_index=row_index,column_index=column,label=row[0],scale=scale,
            unit='원' if scale==1 else '천원',unit_table_index=unit_table))

    for table_index,mapping in ((income[0],INCOME),(cash[0],CASH)):
        unit_table=table_index-1
        if '(단위:원)' not in norm(' '.join(' '.join(r) for r in tables[unit_table])):
            raise ValueError('손익·현금흐름 표의 원 단위를 확인하세요.')
        for key,wanted in mapping.items():
            found=[(i,r) for i,r in enumerate(tables[table_index]) if r and label(r[0])==wanted]
            if len(found)!=1:raise ValueError('재무 항목을 고유하게 찾지 못했습니다: '+key)
            row_index,row=found[0]
            values=[i for i,v in enumerate(row[1:],1) if v!='']
            if len(values)!=2:raise ValueError('당기·전기 금액 열을 확인하세요: '+key)
            for year,column in zip((current_year,current_year-1),values):add(key,year,table_index,row_index,column,1,unit_table)
    for table_index,year in zip(assets,(current_year,current_year-1)):
        unit_table=table_index-1
        if '(단위:천원)' not in norm(' '.join(' '.join(r) for r in tables[unit_table])):
            raise ValueError('유형자산 주석의 천원 단위를 확인하세요.')
        context=norm(parser.contexts[unit_table])
        terms=list(re.finditer(r'[12]\)(당기|전기)',context))
        if not terms or terms[-1].group(1)!=('당기' if year==current_year else '전기'):
            raise ValueError('유형자산 주석의 당기·전기 순서를 확인하세요.')
        header=[norm(c) for c in tables[table_index][0]]
        for row_name,prefix in (('차량운반구','vehicle'),('정부보조금','vehicle_grant')):
            found=[i for i,r in enumerate(tables[table_index]) if r and norm(r[0])==row_name]
            if len(found)!=1:raise ValueError('유형자산·보조금 행 경계를 확인하세요.')
            for column_name,suffix in (('취득','additions'),('기말금액','closing')):
                add('asset_'+prefix+'_'+suffix,year,table_index,found[0],header.index(column_name),1000,unit_table)
    return observations


def parse_documents(raw_folder):
    raw_folder=Path(raw_folder);observations=[];filings=[]
    for year in (2023,2024,2025):
        source_id=f'samwha-{year}-statements'
        main=(raw_folder/f'samwha-{year}-main.html').read_text('utf-8')
        found=re.search(r'<title>삼화상운/감사보고서/(\d{4})\.(\d{2})\.(\d{2})</title>',main)
        if found is None:raise ValueError('DART 회사·발행일을 확인하세요.')
        filing_date='-'.join(found.groups())
        audit=(raw_folder/f'samwha-{year}-audit.html').read_text('utf-8')
        if '삼화상운' not in audit or '감사의견' not in audit:raise ValueError('감사의견 원문을 확인하세요.')
        observations.extend(parse_statement((raw_folder/f'samwha-{year}-statements.html').read_text('utf-8'),source_id,year))
        filings.append(dict(year=year,filing_date=filing_date,main_source=f'samwha-{year}-main',
            statement_source=source_id,audit_source=f'samwha-{year}-audit',
            accounting_basis='일반기업회계기준',statement_scope='separate_company',audit_body_available=True))
    return dict(version=1,operator=deepcopy(OPERATOR),filings=filings,observations=observations)


def revisions(repository=REPOSITORY):
    root=Path(repository)
    return tuple(file_revision(root/FOLDER/name) for name in REVIEW_FILES)+tuple(
        file_revision(p) for p in sorted((root/FOLDER/'raw').glob('*')))+tuple(
        file_revision(root/f'clicomap/{part}/operator_finance.py') for part in ('data_access','planning','reporting'))+tuple(
        file_revision(root/REUSED_FOLDER/name) for name in REUSED_FILES)


def parse_route_crosscheck(root,folder):
    import openpyxl
    import pandas as pd
    root,folder=Path(root),Path(folder)
    cells=list(openpyxl.load_workbook(folder/'raw/authorizations-2026.xlsx',read_only=True,data_only=True).active.values)
    expected=('업체명','노선\n번호','유형','기점','종점','인가\n대수','운행\n대수','예비\n대수','인가\n거리','운행\n시간','총운행\n횟수','최소','최대','첫차\n시간','막차\n시간')
    if cells[0]!=expected:raise ValueError('인가표 원문 열을 확인하세요.')
    selected=[dict(source_row=i,company=r[0],route=str(r[1]),type=r[2],start=r[3],end=r[4],
        authorized_vehicles=r[5],operating_vehicles=r[6],reserve_vehicles=r[7],
        authorized_distance_as_published=r[8],authorized_trips_as_published=r[10])
        for i,r in enumerate(cells[1:],2) if str(r[1])=='146']
    if len(selected)!=2 or {r['company'] for r in selected}!={'삼화상운','흥안운수'}:
        raise ValueError('146번 공동운영 원문을 확인하세요.')
    old=root/REUSED_FOLDER
    validation=json.loads((old/'validation.json').read_text('utf-8'))
    normalized=old/'raw/route-days.parquet'
    if digest(normalized)!=validation['normalized']['sha256']:raise ValueError('재사용 정산 원장을 확인하세요.')
    frame=pd.read_parquet(normalized,filters=[('route','==','146')])
    ratios=Counter(round(float(r.distance_as_published/r.trips),8) for r in frame.itertuples())
    stocks=json.loads((old/'fleet_fuel.json').read_text('utf-8'))
    stock_rows=[r for r in stocks['companies'] if r['company'] in ('삼화상운','흥안운수')]
    raw=list(openpyxl.load_workbook(old/'raw/fleet-fuel.xlsx',read_only=True,data_only=True).active.values)
    for r in stock_rows:
        if list(raw[r['source_row']-1][1:])!=[r['company'],r['cng'],r['hydrogen'],r['electric'],r['total']]:
            raise ValueError('재사용 연료 보유량 원문 셀이 다릅니다.')
    return dict(version=1,route='146',authorization_snapshot='2026-01',date_precision='month_not_exact_effective_date',
        authorization_source='authorizations-2026',authorization_rows=selected,
        settlement_period=dict(start=frame.date.min(),end=frame.date.max(),days=len(frame)),
        settlement_ratio_counts=[dict(distance_value_per_trip=k,days=v) for k,v in sorted(ratios.items())],
        settlement_source_header='운행거리(m)',authorization_source_header='인가거리',authorization_unit_explicitly_stated=False,
        inference='인가거리 수치57.2와 정산거리/건수57.2가 일치하나2026스냅샷이며 원본 거리단위 확인을 대신하지 않음.',
        fuel_stock_date=stocks['as_of'],fuel_stock_rows=stock_rows,
        same_period_vehicle_fuel_age_vkt_available=False,actual_fuel_invoices_available=False,
        automatic_numeric_policy_input=False,
        limitations=['2026년 공동 운영사를2025년 일별 회사별 운행비중으로 전용하지 않음.',
                    '인가·운행 대수는 특정시점 행정대수이며 연평균 가동·취득 대수가 아님.',
                    '회사 전체 회계비용을146번·특정연료·차량1대로 배분할 근거는 미확보.'])


def load_reference(operator_id,repository=REPOSITORY):
    if operator_id!=OPERATOR['id']:raise ValueError('확보한 회사 회계자료를 선택하세요.')
    root=Path(repository).resolve();folder=root/FOLDER
    data={Path(n).stem:json.loads((folder/n).read_text('utf-8')) for n in REVIEW_FILES}
    manifest=data['source_manifest'];sources=manifest['sources']
    expected={f'samwha-{y}-{part}' for y in (2023,2024,2025) for part in ('main','statements','audit')}|{'authorizations-page','authorizations-2026','cashless-2026'}
    if (any(v.get('version')!=1 for v in data.values()) or len(sources)!=len(expected) or
        {s['id'] for s in sources}!=expected or data['validation']['sources']!=sources or
        data['validation']['reused_sources']!=manifest['reused_sources']):
        raise ValueError('회사 재무 검토 자료 형식을 확인하세요.')
    for source in sources:
        path=(root/source['path']).resolve();url=urlsplit(source['url'])
        if (source.get('method')!='GET' or url.scheme!='https' or url.hostname not in ('dart.fss.or.kr','news.seoul.go.kr') or
            not path.is_relative_to((folder/'raw').resolve()) or
            digest(path)!=source['sha256'] or path.stat().st_size!=source['bytes']):
            raise ValueError('회사 재무 원문 경로·출처·해시를 확인하세요.')
    reused=manifest['reused_sources']
    if len(reused)!=len(REUSED_FILES) or {r['path'] for r in reused}!={(REUSED_FOLDER/n).as_posix() for n in REUSED_FILES}:
        raise ValueError('재사용 원문·검수 원장의 목록을 확인하세요.')
    for source in reused:
        path=(root/source['path']).resolve()
        if not path.is_relative_to((root/REUSED_FOLDER).resolve()) or digest(path)!=source['sha256'] or path.stat().st_size!=source['bytes']:
            raise ValueError('재사용 원문·검수 해시가 다릅니다.')
    if parse_documents(folder/'raw')!=data['facts']:raise ValueError('회사 재무 원문 셀과 검토 값이 다릅니다.')
    if parse_route_crosscheck(root,folder)!=data['route_crosscheck']:raise ValueError('인가·정산·보유량 원문과 교차 검토가 다릅니다.')
    source=dict(version=1,recorded_on=manifest['recorded_on'],verified_sources=deepcopy(sources),
        verified_reused_sources=deepcopy(reused),
        review_sha256={name:digest(folder/name) for name in REVIEW_FILES},
        code_sha256={f'clicomap/{part}/operator_finance.py':code_digest(root/f'clicomap/{part}/operator_finance.py')
                     for part in ('data_access','planning','reporting')})
    return dict(version=1,facts=data['facts'],validation=data['validation'],route_crosscheck=data['route_crosscheck'],source_version=source)
