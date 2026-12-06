"""One proof row per saved coating or fuel outcome, with the calculation replayed."""

from math import fsum, isclose

from clicomap.planning.coating_references import applied, resolved
from clicomap.planning.coating_oxidizer import FUEL_SPECIES, OXIDIZER_INPUTS, SCENARIOS, generation

from .coating_oxidizer import focus_for, shown as n
from .worked_model import EquationValue


KG = 'kg/첫해'
GAS = 'm³/첫해'


def _entry(label, inputs, expression, computed, saved, unit):
    if not isclose(computed, saved, rel_tol=1e-9, abs_tol=1e-7):
        raise ValueError(f'{label} 대입 결과와 저장된 분석 값이 다릅니다.')
    value=f'{n(saved)}{unit}' if unit=='%' else f'{n(saved)} {unit}'
    return (EquationValue(label,inputs),EquationValue(label,f'{expression} = {value}',value),
            EquationValue(label,value,value))


def _material(fields, assumptions, side):
    value=generation(fields,side)
    if side+'_generated_kg_y' in fields:
        return f'{n(value)} kg/년 · 방지 전 직접 입력',n(value)
    v,c,f=(fields[side+'_'+key] for key in ('volume_l','content_g_l','release_pct'))
    provenance=' · AP-42 참고값' if side+'_release_pct' in assumptions else ''
    return f'{n(v)} L/년 · {n(c)} g/L · {n(f)}% 공기배출{provenance}',f'{n(v)} × {n(c)} ÷ 1,000 × {n(f)}%'


def columns(result):
    original=result['adapter_request']['fields']
    assumptions=applied(original)
    fields=resolved(original)
    rows={row['key']:row for row in result['document']['rows']}
    base=rows['existing']
    prior=fields.get('baseline_control_pct')
    coating_control=fields.get('coating_control_pct',prior)
    capture,destruction,online=(fields.get(k) for k in OXIDIZER_INPUTS)
    growth=1+fields.get('growth_pct',0)/100
    months=fields.get('phase_months')
    entries=[]
    for side,material in (('base','기존'),('coating','전환')):
        if (gross:=generation(fields,side)) is not None:
            label=f'{material} 도료 방지 전 VOC'
            source,expression=_material(fields,assumptions,side)
            entries.append(_entry(label,source,expression,gross,gross,'kg/년'))
    new_effect=None
    if None not in (capture,destruction,online):
        new_effect=capture/100*destruction/100*online/100
        provenance=' · 산화효율 EPA 설계 참고값' if 'destruction_pct' in assumptions else ''
        label='신설 장치 전체 저감률'
        entries.append(_entry(label,f'포집 {n(capture)}% · 산화 {n(destruction)}% · 가동 {n(online)}%{provenance}',
                              f'{n(capture)}% × {n(destruction)}% × {n(online)}%',new_effect*100,new_effect*100,'%'))
    model={
        'existing':('base',1,prior/100 if prior is not None else None),
        'coating':('coating',growth,coating_control/100 if coating_control is not None else None),
        'oxidizer':('base',growth,new_effect),
        'both':('coating',growth,new_effect),
    }
    for key,row in rows.items():
        if (voc:=row['voc_kg']) is None:
            continue
        label=SCENARIOS[key]+' VOC'
        if key in model:
            side,scale,rate=model[key]
            gross=generation(fields,side)
            source=f'방지 전 {n(gross)}kg/년 · 생산 × {n(scale)} · 전체 저감 {n(rate*100)}%'
            release=side+'_release_pct'
            if release in assumptions:
                source+=f' · 공기배출 {n(fields[release])}% AP-42 참고값'
            if fields.get('scope_requested') and 'coverage_pct' in fields:
                source+=f' · 자료 {n(fields["coverage_pct"])}%'
            entries.append(_entry(label,source,f'{n(gross)} × {n(scale)} × (1 − {n(100*rate)}%)',gross*scale*(1-rate),voc,KG))
        else:
            first,second=(rows[arm]['voc_kg'] for arm in ('coating','both'))
            share=fields.get('phase_output_share_pct')
            if share is not None and share not in (0,100):
                expression=f'{n(first)} × {n(share)}% + {n(second)} × {n(100-share)}%'
                source=f'도료만 {n(first)}kg/년 × 생산 {n(share)}% · 두 조치 {n(second)}kg/년 × 생산 {n(100-share)}%'
                entries.append(_entry(label,source,expression,first*share/100+second*(100-share)/100,voc,KG))
            elif months in (0,12) or share in (0,100):
                use_first=share==100 if share is not None else months==12
                only=first if use_first else second
                source=f'도료만 {months:g}개월 · 두 조치 {12-months:g}개월'
                if share is not None:
                    source += f' · 도료만 생산 {n(share)}%'
                entries.append(_entry(label,source,f'{n(only)} × 100%',only,voc,KG))
            else:
                expression=f'({n(first)} × {n(months)} + {n(second)} × {n(12-months)}) ÷ 12'
                source=f'도료만 {n(first)}kg/년 × {months:g}개월 · 두 조치 {n(second)}kg/년 × {12-months:g}개월'
                entries.append(_entry(label,source,expression,(first*months+second*(12-months))/12,voc,KG))
        if (gain:=row['reduction_kg']) is not None:
            original_mass=base['voc_kg']
            entries.append(_entry(SCENARIOS[key]+' VOC 감축',f'기존 {n(original_mass)}kg · 대안 {n(voc)}kg',
                                  f'{n(original_mass)} − {n(voc)}',original_mass-voc,gain,KG))
        if fields.get('intensity_requested') and (per_unit:=row['grams_per_unit']) is not None:
            units=row['units']
            entries.append(_entry(SCENARIOS[key]+' 제품당 VOC',f'배출 {n(voc)}kg · 생산 {n(units)}개',
                                  f'{n(voc)} × 1,000 ÷ {n(units)}',voc*1000/units,per_unit,'g/개'))
    entries.extend(_fuel_entries(fields,rows))
    if entries:
        return tuple(list(group) for group in zip(*entries,strict=True))
    return ([EquationValue('검토 범위',result['title'])],
            [EquationValue('계산에 필요한 값','도료 또는 공정별 가스의 기준·대안을 확인합니다.')],
            [EquationValue('현재 결과',result['summary'])])


def _fuel_entries(fields,rows):
    base=rows['existing']
    results=[]
    for key in ('oxidizer','both','phased'):
        if key not in rows:
            continue
        row=rows[key]
        name=SCENARIOS[key]
        ox, dryer, delta=(row[k] for k in ('oxidizer_gas_m3','dryer_gas_m3','dryer_delta_m3'))
        if ox is not None:
            if key=='phased':
                months=fields['phase_months']
                annual=rows['both']['oxidizer_gas_m3'] or 0
                inputs=f'{n(annual)}m³/년 · 장치 가동 적용 {12-months:g}개월'
                expression=f'{n(annual)} × {12-months:g} ÷ 12'
                computed=annual*(12-months)/12
            else:
                inputs=f'{n(ox)}m³/년 · 장치의 연간 환산 계량'
                expression=n(ox)
                computed=ox
            results.append(_entry(name+' 보조가스',inputs,expression,computed,ox,GAS))
        if delta is not None:
            former=base['dryer_gas_m3']
            results.append(_entry(name+' 건조 가스 변화',f'기존 {n(former)}m³ · 대안 {n(dryer)}m³',
                                  f'{n(dryer)} − {n(former)}',dryer-former,delta,GAS))
        if row['net_gas_delta_m3'] is not None:
            results.append(_entry(name+' 가스 순변화',f'건조 변화 {n(delta)}m³ · 보조 {n(ox)}m³',
                                  f'{n(delta)} + {n(ox)}',fsum((delta,ox)),row['net_gas_delta_m3'],GAS))
        for species in FUEL_SPECIES:
            factors=[fields.get(f'{source}_{species}_g_m3') for source in ('oxidizer','dryer')]
            amounts=row['emissions'][species]
            for suffix,amount,volume,factor in (('보조연료',amounts['oxidizer'],ox,factors[0]),
                                                ('건조 변화',amounts['dryer_delta'],delta,factors[1])):
                if amount is not None:
                    results.append(_entry(f'{name} {species} {suffix}',f'{n(volume)}m³ · {n(factor)}g/m³',
                                          f'{n(volume)} × {n(factor)} ÷ 1,000',volume*factor/1000,amount,KG))
            if (combined:=amounts['combined_delta']) is not None:
                numerator=f'({n(delta)} × {n(factors[1])} + {n(ox)} × {n(factors[0])}) ÷ 1,000'
                source=f"건조 {n(amounts['dryer_delta'])}kg · 보조 {n(amounts['oxidizer'])}kg"
                results.append(_entry(f'{name} {species} 순변화',source,numerator,
                                      fsum((amounts['dryer_delta'],amounts['oxidizer'])),combined,KG))
    return results


def summary_columns(result, all_columns):
    """Keep the requested outcomes before the full substitution ledger."""
    labels=[row.label for row in all_columns[0]]
    focus=focus_for(result)
    only=result['adapter_request']['fields'].get('oxidizer_only')
    target=SCENARIOS['oxidizer' if only else 'both']
    base,chosen,phased=('기존 공정 VOC',target+' VOC','도료 먼저 전환 VOC')
    if focus=='fuel':
        priority=[target+' '+item for item in ('VOC 감축','보조가스','가스 순변화','NOx 보조연료','CO 보조연료')] if only else []
        priority.extend((base,chosen))
        for species in FUEL_SPECIES:
            prefix=f'{target} {species}'
            priority.extend((prefix+' 보조연료',prefix+' 건조 변화',prefix+' 순변화'))
        priority.extend(target+' '+item for item in ('보조가스','건조 가스 변화','가스 순변화'))
    elif focus=='intensity':
        priority=[base,chosen,'기존 공정 제품당 VOC',target+' 제품당 VOC',phased]
    else:
        priority=['신설 장치 전체 저감률',base,chosen,phased,target+' VOC 감축']
    selected=[labels.index(label) for label in dict.fromkeys(priority) if label in labels]
    selected=(selected or list(range(len(labels))))[:5]
    return tuple([column[index] for index in selected] for column in all_columns)
