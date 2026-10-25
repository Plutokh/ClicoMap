"""Reproduce selected original monetary cells and cross-period route evidence."""
from pathlib import Path
from collections import defaultdict,Counter
import hashlib,json,sys
import openpyxl
import pandas as pd

ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT))
from clicomap.data_access.operator_finance import parse_documents,norm,FOLDER,parse_route_crosscheck
from clicomap.planning.operator_finance import inspect_facts

OUT=ROOT/FOLDER


def sha(path):return hashlib.sha256(path.read_bytes()).hexdigest()


def save(name,value):
    text=json.dumps(value,ensure_ascii=False,indent=2,allow_nan=False)+'\n'
    path=OUT/name
    if path.exists() and path.read_text('utf-8')!=text:raise ValueError('Frozen review differs: '+name)
    path.write_text(text,'utf-8',newline='\n')


def main():
    manifest=json.loads((OUT/'source_manifest.json').read_text('utf-8'))
    for s in manifest['sources']+manifest['reused_sources']:
        path=ROOT/s['path']
        if sha(path)!=s['sha256'] or path.stat().st_size!=s['bytes']:raise ValueError('Original differs: '+s['id'])
    facts=parse_documents(OUT/'raw')
    review=inspect_facts(facts)
    groups=defaultdict(list);per_filing=defaultdict(dict)
    for r in facts['observations']:
        groups[(r['year'],r['metric'])].append(r)
        per_filing[(r['source_id'],r['year'])][r['metric']]=r['value_krw']
    identities=[]
    for (source,year),m in sorted(per_filing.items()):
        operating=m['revenue']-m['cost_of_sales']-m['sga']-m['operating_profit']
        net=m['operating_profit']+m['nonoperating_income']-m['nonoperating_expenses']-m['tax']-m['net_income']
        if operating!=0 or net!=0:raise ValueError('Income identity differs: '+source)
        identities.append(dict(source_id=source,year=year,operating_identity_difference_krw=operating,net_income_identity_difference_krw=net))
    overlap=[]
    for (year,key),rows in sorted(groups.items()):
        if len(rows)>1:
            overlap.append(dict(year=year,metric=key,observation_ids=[r['id'] for r in rows],
                values_krw=[r['value_krw'] for r in rows],agree=len({r['value_krw'] for r in rows})==1))
    sheet=openpyxl.load_workbook(OUT/'raw/authorizations-2026.xlsx',read_only=True,data_only=True).active
    cells=list(sheet.values)
    expected=('업체명','노선\n번호','유형','기점','종점','인가\n대수','운행\n대수','예비\n대수','인가\n거리','운행\n시간','총운행\n횟수','최소','최대','첫차\n시간','막차\n시간')
    if cells[0]!=expected:raise ValueError('Route authorization schema differs')
    selected=[dict(source_row=i,company=r[0],route=str(r[1]),type=r[2],start=r[3],end=r[4],
                   authorized_vehicles=r[5],operating_vehicles=r[6],reserve_vehicles=r[7],
                   authorized_distance_as_published=r[8],authorized_trips_as_published=r[10])
              for i,r in enumerate(cells[1:],2) if str(r[1])=='146']
    if {r['company'] for r in selected}!={'삼화상운','흥안운수'} or len(selected)!=2:
        raise ValueError('146 multi-operator metadata differs')
    old=ROOT/'data/bus_operations/2026-10-25'
    validation=json.loads((old/'validation.json').read_text('utf-8'))
    original=old/'raw/route-distance.xlsx';normalized=old/'raw/route-days.parquet'
    if sha(normalized)!=validation['normalized']['sha256']:raise ValueError('Reused settlement panel differs')
    frame=pd.read_parquet(normalized,filters=[('route','==','146')])
    ratios=Counter(round(float(r.distance_as_published/r.trips),8) for r in frame.itertuples())
    stocks=json.loads((old/'fleet_fuel.json').read_text('utf-8'))
    stock_rows=[r for r in stocks['companies'] if r['company'] in ('삼화상운','흥안운수')]
    raw_stock=list(openpyxl.load_workbook(old/'raw/fleet-fuel.xlsx',read_only=True,data_only=True).active.values)
    for r in stock_rows:
        if list(raw_stock[r['source_row']-1][1:])!=[r['company'],r['cng'],r['hydrogen'],r['electric'],r['total']]:
            raise ValueError('Reused stock cells differ')
    cross=dict(version=1,route='146',authorization_snapshot='2026-01',date_precision='month_not_exact_effective_date',
        authorization_source='authorizations-2026',authorization_rows=selected,
        settlement_period=dict(start=frame.date.min(),end=frame.date.max(),days=len(frame)),
        settlement_ratio_counts=[dict(distance_value_per_trip=k,days=v) for k,v in sorted(ratios.items())],
        settlement_source_header='운행거리(m)',authorization_source_header='인가거리',
        authorization_unit_explicitly_stated=False,
        inference='인가거리 수치57.2와 정산거리/건수57.2가 일치하나2026스냅샷이며 원본 거리단위 확인을 대신하지 않음.',
        fuel_stock_date=stocks['as_of'],fuel_stock_rows=stock_rows,
        same_period_vehicle_fuel_age_vkt_available=False,actual_fuel_invoices_available=False,
        automatic_numeric_policy_input=False,
        limitations=['2026년 공동 운영사를2025년 일별 회사별 운행비중으로 전용하지 않음.',
                    '인가·운행 대수는 특정시점 행정대수이며 연평균 가동·취득 대수가 아님.',
                    '회사 전체 회계비용을146번·특정연료·차량1대로 배분할 근거는 미확보.'])
    if cross!=parse_route_crosscheck(ROOT,OUT):raise ValueError('Independent route review differs')
    save('facts.json',facts);save('route_crosscheck.json',cross)
    cash_signs=[dict(id=r['id'],year=r['year'],raw=r['raw'],value_krw=r['value_krw'])
                for r in facts['observations'] if r['metric']=='vehicle_acquisition_cashflow_as_printed']
    save('validation.json',dict(version=1,review=review,financial_years=sorted({r['year'] for r in facts['observations']}),
        source_fact_count=len(facts['observations']),unique_year_metric_count=len(groups),
        overlap_checks=overlap,income_identity_checks=identities,
        missing_amount_markers=sum(r['value_krw'] is None for r in facts['observations']),
        cashflow_vehicle_acquisition_presentation=cash_signs,
        cashflow_sign_presentation_varies=True,book_additions_are_verified_payments=False,
        authorization_nonempty_rows=sum(any(v is not None for v in r) for r in cells[1:]),
        sources=manifest['sources'],reused_sources=manifest['reused_sources']))
    print(json.dumps(dict(source_facts=len(facts['observations']),unique_year_metrics=len(groups),
        overlaps=len(overlap),conflicting_overlaps=sum(not r['agree'] for r in overlap),
        income_identity_checks=len(identities),route146_days=len(frame)),ensure_ascii=False))


if __name__=='__main__':main()
