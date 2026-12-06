"""Substitute the same slice masses and rates shown in the analysis."""

from math import fsum

from clicomap.planning.shared_stack import NAMES,OPERATIONS,ORDERS

from .shared_stack import num,period
from .worked_model import EquationValue,_matched


def _kg(title,expression,value,saved):
    checked=_matched(title,expression,value,saved,'kg',6)
    return EquationValue(title,expression+' = '+checked.analysis_value,checked.analysis_value)


def columns(result,order=None):
    fields=result['adapter_request']['fields']
    w=result['document']['work']
    if not w['computed']:
        return [],[EquationValue('계산 전에 확인할 조건',' '.join(w['questions']))],[]
    mass,segments,mode=(w[key] for key in ('baseline','segments','operation'))
    order=order or w['order']
    label='기준 배출 상한으로 계산' if w['cap_only'] else '기준 배출량'
    inputs=[EquationValue('지역과 기준',f"{fields['region_name']} · {fields['species']} · {period(fields)} · 원료 처리량 동일"),
            EquationValue(label,num(mass)+'kg'),
            EquationValue('공통·단독·대상 밖 비중',f"공통 {num(w['shares']['shared']*100)}% · 방지시설만 {num(w['shares']['a']*100)}% · "
                          f"연료 전환만 {num(w['shares']['b']*100)}% · 대상 밖 {num(w['shares']['unaffected']*100)}%"),
            EquationValue('조치별 단독 감축률',f"방지시설 {num(fields['a_eff'])}% · 연료 전환 {num(fields['b_eff'])}%"),
            EquationValue('가동 방식',OPERATIONS[mode])]
    if 'upper' in fields and not w['cap_only']:
        inputs[1]=EquationValue(label,f"{num(mass)}kg · 비교 상한 {num(fields['upper'])}kg")
    qualifier='감축 상한' if w['cap_only'] else '감축량'
    equations=[]
    outputs=[EquationValue(NAMES[key]+' 단독 '+qualifier,num(amount)+'kg') for key,amount in w['standalone'].items()]
    if mode=='joint':
        row=w['joint'][order]
        first,second=row['first'],row['second']
        a,b=(fields[key+'_eff']/100 for key in (first,second))
        r=row['second_rate']
        explicit=second+'_after_'+first in fields
        inputs.append(EquationValue('적용 순서와 후속 감축률',f'{ORDERS[order]} · {num(r*100)}%'
                                    +(' · 후속 입력' if explicit else ' · 단독률 유지 가정')))
        shared=mass*w['shares']['shared']
        equations.append(_kg('공통 대상 기준 배출',f"{num(mass)} × {num(w['shares']['shared'])}",shared,segments['shared']))
        equations.append(_kg('첫 조치 후 공통 잔여',f'{num(shared)} × (1 − {num(a)})',shared*(1-a),row['remaining_shared']))
        equations.append(_kg(NAMES[first]+' 기여',f"({num(shared)} + {num(segments[first])}) × {num(a)}",
                             fsum((shared,segments[first]))*a,row['attributed'][first]))
        remainder=row['remaining_shared']
        equations.append(_kg(NAMES[second]+' 기여',f'{num(segments[second])} × {num(b)} + {num(remainder)} × {num(r)}',
                             fsum((segments[second]*b,remainder*r)),row['attributed'][second]))
        groups=list(row['attributed'].values())
        equations.append(_kg('병행 '+qualifier,' + '.join(num(q) for q in groups),fsum(groups),row['removed']))
        equations.append(_kg('남는 배출량',f'{num(mass)} − {num(row["removed"])}',mass-row['removed'],row['remaining']))
        outputs.append(EquationValue(f'{ORDERS[order]} · {qualifier}',num(row['removed'])+'kg'))
        outputs.append(EquationValue('잔여 배출'+(' · 상한 조건' if w['cap_only'] else ''),num(row['remaining'])+'kg'))
        outputs.append(EquationValue('단독 합 − 병행',num(row['difference_from_sum'])+'kg'))
    else:
        for key,value in w['standalone'].items():
            scope=fsum((segments['shared'],segments[key]))
            fraction=fields[key+'_eff']/100
            equations.append(_kg(NAMES[key]+' 단독 '+qualifier,f"({num(segments['shared'])} + {num(segments[key])}) × {num(fraction)}",
                                 scope*fraction,value))
        if mode=='single':
            a,b=w['standalone'].values()
            equations.append(_kg('한 조치만 선택',f'max({num(a)}, {num(b)})',max(a,b),w['applied']))
        elif mode=='alternating' and w['applied'] is not None:
            a,b=w['standalone'].values()
            u,v=(fields[key+'_window']/100 for key in NAMES)
            inputs.append(EquationValue('교대 구간의 기준 배출 비중',f'방지시설 {num(u*100)}% · 연료 전환 {num(v*100)}%'
                                        +(' · 시간 균등 가정' if fields.get('window_basis_time') else '')))
            equations.append(_kg('교대 '+qualifier,f'{num(a)} × {num(u)} + {num(b)} × {num(v)}',fsum((a*u,b*v)),w['applied']))
        if w['applied'] is None:
            outputs.append(EquationValue('운영 조합',w['questions'][0]))
        else:
            outputs.append(EquationValue(w['selection']+' · '+qualifier,num(w['applied'])+'kg'))
            outputs.append(EquationValue('잔여 배출'+(' · 상한 조건' if w['cap_only'] else ''),num(w['remaining'])+'kg'))
    return inputs,equations,outputs
