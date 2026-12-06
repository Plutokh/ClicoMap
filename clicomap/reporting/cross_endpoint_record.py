"""Show numerical substitutions that link a comparison to its saved rows."""

from math import fsum

from clicomap.planning.cross_endpoint import FOCUSES, POLICIES, SCOPES

from .cross_endpoint import shown,unit_for
from .worked_model import EquationValue,_matched


def _equation(label,expr,value,saved,unit,digits=3):
    comparison=_matched(label,expr,value,saved,unit,digits)
    return EquationValue(label,expr+' = '+comparison.analysis_value,comparison.analysis_value)


def _cost(name,row,fields,inputs,calculations):
    cost=row['cost']
    if cost is None:
        return
    amount=cost['value']
    if cost['method']=='direct':
        inputs.append(EquationValue(name+' 직접 입력 비용',shown(amount)+'원 현재가치'))
        calculations.append(EquationValue(name+' 비용 현재가치',shown(amount)+'원 · 직접 입력'))
        return
    initial,annual=(row['values'][key] for key in ('initial','annual'))
    r=fields['discount']/100
    factor=fsum((1+r)**-item['year'] for item in cost['rows'][1:])
    inputs.append(EquationValue(name+' 지출',f"초기 {shown(initial)}원 · 연 {shown(annual)}원"))
    calculations.append(_equation(name+' 비용 현재가치',f'{shown(initial)} + {shown(annual)} × {shown(factor,8)}',
                                  initial+annual*factor,amount,'원',0))


def columns(result):
    doc=result['document']['comparison']
    fields=result['adapter_request']['fields']
    inputs,equations,outputs=[],[],[]
    if area:=fields.get('region_name'):
        label='시나리오 지역' if fields.get('geo')=='assumed_city' else '평가 지역'
        inputs.append(EquationValue(label,area))
    years=fields.get('years')
    if {'years','discount','price_year','scope'} <= fields.keys():
        inputs.append(EquationValue('공통 가격·기간·관점',f"{shown(years)}년 · {int(fields['price_year'])}년 불변가격 · "
                                    f"실질 {shown(fields['discount'],4)}% · {SCOPES[fields['scope']]}"))
    focus=doc['focus']
    boundary=fields.get(focus+'_boundary')
    if boundary is not None:
        scope='공통 기준선·평가 경계' if boundary else '기준선 또는 평가 경계가 다름'
        inputs.append(EquationValue('효과 단가 비교 조건',scope+' · 사용자 확인'))
    for row in doc['rows'].values():
        name,raw,cost=(row[key] for key in ('title','values','cost'))
        _cost(name,row,fields,inputs,equations)
        if cost:
            outputs.append(EquationValue(name+' 비용 현재가치',shown(cost['value'])+'원'))
        value=row['metrics'].get(focus)
        if value is None:
            if focus!='cost':
                outputs.append(EquationValue(name+' '+FOCUSES[focus],'자료 미확보'))
            continue
        unit=unit_for(row,focus)
        if focus=='exposure':
            c,p=raw['delta_exposure'],raw['population']
            inputs.append(EquationValue(name+' 노출 입력',f"{shown(c,6)}µg/m³ · {shown(p)}명 · {raw['exposure_species']}"))
            equations.append(_equation(name+' 기간 노출 지표',f'{shown(c,6)} × {shown(p)} × {shown(years)}',c*p*years,value,unit))
        elif 'mass_y' in raw:
            annual=raw['mass_y']
            inputs.append(EquationValue(name+' 연간 직접 감축',f'{shown(annual,6)} {unit}/년'))
            equations.append(_equation(name+' 기간 직접 감축',f'{shown(annual,6)} × {shown(years)}',annual*years,value,unit))
        else:
            inputs.append(EquationValue(name+' 직접 감축 누계',f'{shown(value,6)} {unit} · 기간 입력'))
            equations.append(EquationValue(name+' 기간 직접 감축',f'{shown(value,6)} {unit} · 직접 입력'))
        ratio=row['ratios'][focus]
        outcome=f'{shown(value,6)} {unit}'
        if ratio is not None:
            calc=_equation(name+' 효과 단가',f"{shown(cost['value'],4)} ÷ {shown(value,6)}",
                           cost['value']/value,ratio,'원/'+unit,4)
            equations.append(calc)
            outcome+=f' · 단가 {calc.analysis_value}'
        outputs.append(EquationValue(name+' '+FOCUSES[focus],outcome))
    if focus=='cost' and doc['cost_gap'] is not None:
        a,b=(row['cost']['value'] for row in doc['rows'].values())
        equations.append(_equation('저공해차−노면 청소 비용',f'{shown(b,4)} − {shown(a,4)}',b-a,doc['cost_gap'],'원',0))
        outputs.append(EquationValue('저공해차−노면 청소 비용',shown(doc['cost_gap'])+'원'))
    if focus!='cost':
        order=doc['order']
        result_text=(POLICIES[order]+' 단가가 낮습니다.') if order in POLICIES else '단가가 같습니다.' if order=='equal' else doc['condition']
        outputs.append(EquationValue('공통 지표 비교',result_text))
    known=fields.get('missing_benefits') or any(row['benefit'] is not None for row in doc['rows'].values())
    if known:
        data=' · '.join(f"{row['title']} {shown(row['benefit'])}"+('원' if row['benefit'] is not None else '') for row in doc['rows'].values())
        outputs.append(EquationValue('화폐 편익 상태',data))
    for row in doc['rows'].values():
        if row['benefit'] is not None:
            inputs.append(EquationValue(row['title']+' 편익 현재가치',shown(row['benefit'])+'원 · 직접 입력'))
    if not equations:
        equations.append(EquationValue('확인할 계산 조건',result['adapter_request']['pending'] or '입력된 현재가치와 누계 값을 표시합니다.'))
    return inputs,equations,outputs
