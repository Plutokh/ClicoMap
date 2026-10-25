"""Company annual accounting references, never an allocated policy cash-flow model."""
from collections import defaultdict
from copy import deepcopy
from datetime import date,timedelta
import re

METRICS=('revenue','cost_of_sales','transport_cost','sga','operating_profit','nonoperating_income',
         'nonoperating_expenses','equity_method_income','tax','net_income','sga_utilities',
         'operating_cashflow','investing_cashflow','vehicle_acquisition_cashflow_as_printed',
         'asset_vehicle_additions','asset_vehicle_closing','asset_vehicle_grant_additions','asset_vehicle_grant_closing')
LIMITATIONS=[
    '선택 회사 전체의 일반기업회계기준 회계금액입니다. 특정 노선·구·차량군의 정책 예산·현금 지급과 구분합니다.',
    '영업비용은 매출원가와 판매관리비의 합입니다. 하위 운송원가를 다시 더하지 않으며 수도광열비를 버스 충전비로 전용하지 않습니다.',
    '차량운반구 취득은 자산 주석의 장부 증감입니다. 특정 전기버스 구매·충전소 공사·지급·VAT·차량 수의 원장은 미확보입니다.',
    '정부보조금은 자산 차감계정의 장부 증감이며 수령 현금·당기 보조금 수익·사회적 편익을 뜻하지 않습니다.',
    '현금흐름표의 차량 취득 행은 원문 부호를 보존합니다. 연도별 부호 표시가 달라 장부 취득액과 합치거나 절댓값을 정책 설치비로 쓰지 않습니다.',
    '순이익에는 지분법이익 등 영업외 항목과 세금이 포함됩니다. 회사 순이익·영업현금흐름을 차량 전환의 투자수익으로 귀속하지 않습니다.',
    '연간 명목 회계금액의 변화를 비교합니다. 물가·운행량·노선·차량구성·정산제도 변화를 보정한 정책 인과효과가 아닙니다.',
    '동일 노선명146번의2026인가표는 두 운영사를 포함합니다.2024회사 연료 보유대수와2025정산 이력을 날짜별 연료·연식 VKT로 연결할 수 없습니다.',
    '이 자료는 회고 참고입니다. 확보 묶음의 공시일을 함께 보존하며 정책 당시의 정보집합·미래 현금흐름·건강편익·NPV를 검증하지 않습니다.',
]


def _raw_value(raw,scale):
    text=''.join(raw.split())
    if text in ('','-','－','—'):return None
    negative=text.startswith('(') and text.endswith(')')
    if negative:text=text[1:-1]
    if not re.fullmatch(r'-?(?:\d+|\d{1,3}(?:,\d{3})+)',text):raise ValueError('원문 회계 수치를 확인하세요.')
    number=int(text.replace(',',''))
    return (-number if negative else number)*scale


def inspect_facts(facts):
    if facts.get('version')!=1 or not isinstance(facts.get('operator'),dict):raise ValueError('회사 회계 사실 계약을 확인하세요.')
    operator=facts['operator']
    if (operator.get('scope')!='whole_company_separate_financial_statements' or
        not isinstance(operator.get('id'),str) or not re.fullmatch(r'[a-z0-9_-]{1,80}',operator['id'])):
        raise ValueError('회사 전체 개별재무제표 범위를 확인하세요.')
    filings=facts['filings'];by_source={r['statement_source']:r for r in filings}
    if len(by_source)!=len(filings) or not by_source:raise ValueError('재무 공시 출처가 중복되었습니다.')
    for f in filings:
        if (type(f['year']) is not int or date.fromisoformat(f['filing_date']).isoformat()!=f['filing_date'] or
            f['statement_scope']!='separate_company' or f['accounting_basis']!='일반기업회계기준'):
            raise ValueError('회사·기간·회계기준을 확인하세요.')
    groups=defaultdict(list);per_filing=defaultdict(dict);ids=set()
    for r in facts['observations']:
        if not isinstance(r.get('metric'),str):raise ValueError('회계항목 이름을 확인하세요.')
        f=by_source.get(r['source_id']);scale=1000 if r['metric'].startswith('asset_') else 1
        if (f is None or r['metric'] not in METRICS or r['year'] not in (f['year'],f['year']-1) or
            r['id'] in ids or r['scale']!=scale or r['unit']!=('천원' if scale==1000 else '원') or
            any(type(r[k]) is not int or r[k]<0 for k in ('table_index','row_index','column_index','unit_table_index')) or
            not isinstance(r['raw'],str) or (r['value_krw'] is not None and type(r['value_krw']) is not int) or
            r['value_krw']!=_raw_value(r['raw'],scale)):
            raise ValueError('회사 회계 원문 셀·단위·부호가 다릅니다.')
        ids.add(r['id']);key=(r['source_id'],r['year'])
        if r['metric'] in per_filing[key]:raise ValueError('같은 공시·연도·회계항목이 중복되었습니다.')
        per_filing[key][r['metric']]=r['value_krw'];groups[(r['year'],r['metric'])].append(r)
    expected={(s,y) for s,f in by_source.items() for y in (f['year'],f['year']-1)}
    if set(per_filing)!=expected or any(set(m)!=set(METRICS) for m in per_filing.values()):
        raise ValueError('당기·전기의 회계항목이 누락되었습니다.')
    identities=[]
    for (source,year),m in sorted(per_filing.items()):
        operating=m['revenue']-m['cost_of_sales']-m['sga']-m['operating_profit'] if all(m[k] is not None for k in ('revenue','cost_of_sales','sga','operating_profit')) else None
        net=m['operating_profit']+m['nonoperating_income']-m['nonoperating_expenses']-m['tax']-m['net_income'] if all(m[k] is not None for k in ('operating_profit','nonoperating_income','nonoperating_expenses','tax','net_income')) else None
        if operating not in (None,0) or net not in (None,0):raise ValueError('원문 손익계산 항목의 합계가 다릅니다.')
        identities.append(dict(source_id=source,year=year,operating_identity_difference_krw=operating,net_income_identity_difference_krw=net))
    overlap=[]
    for (year,key),rows in sorted(groups.items()):
        if len(rows)>1:overlap.append(dict(year=year,metric=key,observation_ids=[r['id'] for r in rows],
            values_krw=[r['value_krw'] for r in rows],agree=len({r['value_krw'] for r in rows})==1))
    signs={r['value_krw']<0 for r in facts['observations'] if r['metric']=='vehicle_acquisition_cashflow_as_printed' and r['value_krw'] is not None}
    return dict(source_fact_count=len(ids),unique_year_metric_count=len(groups),
        overlap_checks=overlap,income_identity_checks=identities,
        missing_amount_markers=sum(r['value_krw'] is None for r in facts['observations']),
        cashflow_sign_presentation_varies=len(signs)>1)


def compare(material,request,operator_id):
    facts=deepcopy(material['facts']);review=inspect_facts(facts)
    if material.get('version')!=1 or facts['operator'].get('id')!=operator_id:
        raise ValueError('선택 회사와 회계 자료가 다릅니다.')
    if material['validation'].get('review')!=review:raise ValueError('원문 회계 검토 기록과 재계산이 다릅니다.')
    if (not isinstance(request.get('region'),str) or not re.fullmatch(r'11\d{3}',request['region']) or
        type(request.get('days')) is not int or not 1<=request['days']<=366):
        raise ValueError('회사 참고자료를 연결할 서울 질문 기간을 확인하세요.')
    start=date.fromisoformat(request['start']);end=start+timedelta(days=request['days']-1)
    if start.isoformat()!=request['start']:raise ValueError('질문 시작일을 확인하세요.')
    groups=defaultdict(list)
    for r in facts['observations']:groups[(r['year'],r['metric'])].append(r)
    filings={f['statement_source']:f for f in facts['filings']};records=[]
    for year in sorted({r['year'] for r in facts['observations']}):
        metrics={};conflicts=[];sources=set()
        for key in METRICS:
            rows=groups[(year,key)];values={r['value_krw'] for r in rows};sources.update(r['source_id'] for r in rows)
            metrics[key]=next(iter(values)) if len(values)==1 else None
            if len(values)>1:conflicts.append(key)
        costs=None if any(metrics[k] is None for k in ('cost_of_sales','sga')) else metrics['cost_of_sales']+metrics['sga']
        previous=records[-1] if records and records[-1]['year']==year-1 else None
        change=None if costs is None or previous is None or previous['operating_expenses_krw'] is None else costs-previous['operating_expenses_krw']
        pct=None if change is None or previous['operating_expenses_krw']==0 else change/previous['operating_expenses_krw']*100
        first,last=date(year,1,1),date(year,12,31)
        overlap=max(0,(min(end,last)-max(start,first)).days+1)
        dates=sorted({filings[s]['filing_date'] for s in sources})
        records.append(dict(year=year,period_start=first.isoformat(),period_end=last.isoformat(),
            metrics_krw=metrics,operating_expenses_krw=costs,
            nominal_expenses_change_krw=change,nominal_expenses_change_percent=pct,
            overlapping_query_days=overlap,query_is_same_complete_year=start==first and end==last,
            earliest_bundle_filing_date=dates[0],latest_bundle_filing_date=dates[-1],
            earliest_bundle_filing_after_query_end=date.fromisoformat(dates[0])>end,
            conflicting_metrics=conflicts,actual_policy_cost_krw=None,actual_paid_vehicle_capex_krw=None,
            actual_fuel_and_charging_cost_krw=None,policy_investment_npv_krw=None))
    cross=deepcopy(material['route_crosscheck'])
    if cross.get('automatic_numeric_policy_input') is not False or cross.get('same_period_vehicle_fuel_age_vkt_available') is not False:
        raise ValueError('인가·보유대수와 일별 차량군 결합 경계를 확인하세요.')
    return dict(version=1,operator=deepcopy(facts['operator']),query=dict(region=request['region'],start=start.isoformat(),end=end.isoformat(),days=request['days']),
        evidence_stage='reported_accounting_amounts_not_policy_cash_payments',records=records,
        review=review,facts=facts,validation=deepcopy(material['validation']),route_crosscheck=cross,
        source_version=deepcopy(material['source_version']),
        automatic_numeric_policy_input=False,causal_policy_effect=None,limitations=deepcopy(LIMITATIONS))


def checked_context(context,request,operator_id):
    material={k:deepcopy(context[k]) for k in ('version','facts','validation','route_crosscheck','source_version')}
    if compare(material,request,operator_id)!=context:raise ValueError('회사 회계 비교의 근거·기간·합계·해석 범위가 다릅니다.')
    return context
