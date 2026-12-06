"""Compare PDF lines selected for a calculation with its saved input values."""

from math import fsum, isclose
import re

from clicomap.assistant.report_attachment import (BUDGET_LABEL, SUPPORT_UNIT_LABEL, other_support_program, selected_rows,
                                                  support_report_year, support_row_for_year)
from clicomap.assistant.policy_dates import month_ranges

from .worked_model import EquationValue, _n


_REGION = re.compile(r'^(?:사업|시행|대상|평가)\s*(?:지역|시군구|위치)')
_TIME = re.compile(r'^(?:사업|시행|대상|평가)\s*기간|^시작\s*(?:일|월)|^사업\s*착수')
_DATES = re.compile(r'(?<!\d)(20\d{2})\s*(?:년\s*|-)(0?[1-9]|1[0-2])(?=\s*월|[^\d]|$)')
_LENGTH = re.compile(r'(?<!\d)(\d{1,3})\s*(개월|년)\s*(?:간|동안|$)')


def _budget(request, kind):
    if kind=='pathway':
        return fsum(request['budget_krw'])
    value=request.get('budget_million')
    if type(value) in (int,float):
        return value*1_000_000
    value=request.get('budget_krw')
    if value is None and kind=='capacity':
        value=request.get('boiler_fund_krw')
    return value if type(value) in (int,float) else None


def _period(request):
    start=request.get('start')
    if not isinstance(start,str):
        return None,None
    months=request.get('months')
    if months is None and request.get('group')!='short' and request.get('years'):
        months=request['years']*12
    return start[:7],months


def evidence(result):
    """Return only comparable selected rows, with status for each current value."""
    from clicomap.assistant.extraction_grounding import money_amounts
    from clicomap.assistant.region_intake import resolve

    adapter=(result or {}).get('adapter_request',{})
    rows=selected_rows(adapter.get('question'))
    if not rows:
        return ()
    request=result['document'].get('request')
    if not isinstance(request,dict):
        return ()
    budget=_budget(request,result['kind'])
    unit_support=request.get('unit_support_krw')
    start,months=_period(request)
    region,place=request.get('region'),request.get('region_name')
    proof=[]
    capacity=result['kind']=='capacity'
    program_year = support_report_year(adapter['question']) if capacity else None
    if capacity:
        from clicomap.assistant.report_attachment import annual_support_budget, support_plan_candidate

        if request.get('requested_quantity') is not None and (plan := support_plan_candidate(adapter['question'])):
            original = next(row for row in rows if plan['quote'] == f'{row.text} (보고서 {row.page}쪽)')
            quantity = request['requested_quantity']
            proof.append(dict(key='plan_quantity',page=original.page,text=original.text,label='당초 지원 계획',
                              value=f'{quantity:,}대',same=plan['value']==quantity))
        if budget is not None and (annual := annual_support_budget(adapter['question'])):
            original = next(row for row in rows if annual['quote'] == f'{row.text} (보고서 {row.page}쪽)')
            proof.append(dict(key='budget',page=original.page,text=original.text,label='예산',
                              value=_n(budget,0)+'원',same=isclose(annual['value']*1_000_000,budget,abs_tol=.01,rel_tol=0)))
    for row in rows:
        if budget is not None and BUDGET_LABEL.search(row.text):
            if capacity and (other_support_program(row,BUDGET_LABEL) or not support_row_for_year(row, program_year)):
                continue
            amounts=money_amounts(row.text)
            if len(amounts)==1:
                same=isclose(amounts[0]*1_000_000,budget,abs_tol=.01,rel_tol=0)
                proof.append(dict(key='budget',page=row.page,text=row.text,label='예산',value=_n(budget,0)+'원',same=same))
        elif type(unit_support) in (int,float) and SUPPORT_UNIT_LABEL.search(row.text):
            if capacity and (other_support_program(row,SUPPORT_UNIT_LABEL) or not support_row_for_year(row, program_year)):
                continue
            amounts=money_amounts(row.text)
            if len(amounts)==1:
                same=isclose(amounts[0]*1_000_000,unit_support,abs_tol=.01,rel_tol=0)
                proof.append(dict(key='unit_support',page=row.page,text=row.text,label='대당 지원금',
                                  value=_n(unit_support,0)+'원/대',same=same))
        elif isinstance(region,str) and isinstance(place,str) and _REGION.search(row.text):
            found,_=resolve(row.text,[dict(code=region,name=place)])
            proof.append(dict(key='region',page=row.page,text=row.text,label='지역',value=place,same=found==region))
        elif start and _TIME.search(row.text):
            spans=list(month_ranges(row.text))
            dates={date for date,_,_ in spans} if spans else {f'{year}-{int(month):02d}' for year,month in _DATES.findall(row.text)}
            periods={length for _,length,_ in spans} if spans else {int(count)*(12 if basis=='년' else 1) for count,basis in _LENGTH.findall(row.text)}
            if len(dates)==1:
                proof.append(dict(key='start',page=row.page,text=row.text,label='시작 월',value=start,same=start in dates))
            if months is not None and len(periods)==1:
                proof.append(dict(key='months',page=row.page,text=row.text,label='평가기간',value=f'{months}개월',same=months in periods))
    return tuple(proof)


def annotate(result, inputs):
    """Keep page citations beside the actual values while leaving outputs untouched."""
    matched=evidence(result)
    if not matched:
        return inputs
    grouped={}
    for row in matched:
        grouped.setdefault(row['key'],[]).append(row)
    budget_row=next((row for row in inputs if row.label in ('검토 예산','적용한 재원 한도')),None)
    source_rows=[]
    scope=[]
    for key,rows in grouped.items():
        first=rows[0]
        pages=', '.join(str(page)+'쪽' for page in dict.fromkeys(row['page'] for row in rows if row['same']))
        origins=', '.join(str(page)+'쪽' for page in dict.fromkeys(row['page'] for row in rows))
        status=f'보고서 {pages}과 일치' if pages else f'보고서 {origins}과 달라진 현재 값'
        if key=='budget':
            value=first['value']
            label=('요청 예산' if budget_row.expression!=value else budget_row.label) if budget_row else '검토 예산'
            source_rows.append(EquationValue(label,f'{value} · {status}'))
        elif key in ('unit_support', 'plan_quantity'):
            source_rows.append(EquationValue(first['label'],f"{first['value']} · {status}"))
        else:
            scope.append(f"{first['label']} {first['value']} · {status}")
    if scope:
        source_rows.append(EquationValue('보고서 평가 조건','\n'.join(scope)))
    request=result['document']['request']
    if request.get('provenance',{}).get('sector_reference'):
        source_rows.append(EquationValue('효과 근거','공개자료 기반 대용 추정 · 대상 현장의 감축 실측은 별도 확인'))
    skip={row.label for row in source_rows}
    return [*source_rows,*(row for row in inputs if row.label not in skip)]


def citations(result):
    located=selected_rows(((result or {}).get('adapter_request') or {}).get('question'))
    return [EquationValue('보고서 '+str(row.page)+'쪽 · 제출한 행',row.text) for row in located]


def lookup_rows(result):
    """Make the document-backed fields available to read-only input lookup."""
    grouped={}
    for row in evidence(result):
        grouped.setdefault(row['key'],[]).append(row)
    request=result['document']['request'] if grouped else {}
    actual_fields={'budget':'budget_million','unit_support':'unit_support_krw','plan_quantity':'boiler_quantity','start':'start','region':'region'}
    capacity=bool(result and result['kind']=='capacity')
    if capacity and request.get('budget_krw') is None and request.get('boiler_fund_krw') is not None:
        actual_fields['budget']='boiler_fund_krw'
    capacity_labels={'budget_million':'공공지원 합계 예산','boiler_fund_krw':'보일러 전용 재원','unit_support_krw':'적용 대당 지원금'}
    entries=[]
    for key,rows in grouped.items():
        same=any(row['same'] for row in rows)
        field=actual_fields.get(key)
        entries.append(dict(label='검토 예산' if key=='budget' else rows[0]['label'],value=rows[0]['value'],unit='',
            basis='보고서와 일치하는 현재 값' if same else '보고서와 달라진 현재 값',
            source=' · '.join(f"보고서 {row['page']}쪽 ‘{row['text']}’" for row in rows),selected_report=True,
            report_differs=not same,applied_field=field,alias=capacity_labels.get(field) if capacity else None))
    return entries
