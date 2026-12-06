"""Explain throughput, dry-mass conversion and same-basis NH3 outputs."""

from clicomap.planning.manure_basis import BASES, METHOD_SOURCE, REFERENCE, assess

from .worked_model import EquationValue, _n


TONNE_LABEL = {'wet':'습톤','dry':'건조톤'}


def build_ratio(fields, question):
    from clicomap.assistant.conversation_models import _envelope, _input, _metric

    before, after = fields['annual_operating_days'], fields['alternative_days']
    if any(type(days) is not int or not 0<=days<=366 for days in (before,after)):
        raise ValueError('기준과 대안의 실제 가동일은 각각 0~366일이어야 합니다.')
    change = ((after/before)-1)*100 if before else None
    metrics = [_metric('조건부 연간 총량 변화',change,'%','일 처리량·수분·공정·계수 동일')] if change is not None else []
    result = _n(change,4)+'%' if change is not None else '기준 0일로 비율 미산출'
    scope = '하루 처리량과 공정 배출량이 0보다 크고, 하루 처리량·수분·공정과 계수가 같을 때의 비교입니다.'
    summary = f'연간 가동일 {before}일 → {after}일에서 총량 변화는 {result}입니다. '+scope
    inputs = [_input('기준 실제 가동일',before,'일/년'),_input('대안 실제 가동일',after,'일/년')]
    record = {'방법':'같은 조건의 가동일 비율','기준(일/년)':before,'대안(일/년)':after,'총량 변화율(%)':change}
    doc = dict(method='(대안 가동일 ÷ 기준 가동일 − 1) × 100',source_snapshot={'sources':[]},
               manure_ratio=dict(before=before,after=after,change=change))
    return _envelope('annual_activity','실제 가동일 변경에 따른 조건부 비율',summary,metrics,[],inputs,doc,
                     [scope,'하루 처리량과 공정 계수를 확인하면 연간 절대량을 구할 수 있습니다.'],
                     adapter_request=dict(fields=fields,question=question),tables={'가동일 비교':[record]})


def extension(fields, annual):
    from clicomap.assistant.conversation_models import _input, _metric

    result = assess(fields,annual)
    basis, factor = fields.get('mass_basis'), fields.get('nh3_factor')
    profile = fields.get('moisture_profile')
    moisture = result['moisture_pct']
    before, *alternative = result['rows']
    sources = []
    inputs = []
    metrics = []
    basis_name = BASES.get(basis,'기준 미지정')
    if basis:
        inputs.append(_input('처리량의 원래 질량 기준',basis_name))
    if moisture is not None:
        sources.append(METHOD_SOURCE)
        provenance = '습중량 기준 수분함량 사용자 입력'
        url = METHOD_SOURCE['url']
        if profile:
            provenance = f'국내 공개 자료 대용 · {profile} 슬러리(고액분리 전)'
            url = REFERENCE['url']
            sources.append(REFERENCE)
        elif fields.get('moisture_input')=='solids':
            provenance = '사용자 입력 총고형물(습중량 %)을 100에서 뺀 값'
        inputs.append(_input('적용 수분함량',moisture,'% 습중량',provenance,url))
    if factor:
        name = 'NH₃ 배출' if factor['kind']=='emission' else 'NH₃ 감축'
        inputs.append(_input(name+' 원단위',factor['kg_per_tonne'],'kg/'+TONNE_LABEL[factor['basis']],
                             '사용자 제시 동일 공정 계수 · 현장 적합성 별도 확인'))
    else:
        name = 'NH₃'
    if alternative:
        inputs.append(_input('대안의 연간 실제 가동일',alternative[0]['days'],'일/년',
                             '일수만 바꾸고 일 처리량·질량 기준·공정 계수 유지 가정'))
    table = []
    for row in result['rows']:
        table.append({'시나리오':row['label'],'실제 가동일(일/년)':row['days'],
                      '입력 기준 처리량(톤/년)':row['activity_kg']/1000,'입력 질량 기준':basis_name,
                      '습중량(톤/년)':None if row['wet_kg'] is None else row['wet_kg']/1000,
                      '건조중량(톤/년)':None if row['dry_kg'] is None else row['dry_kg']/1000,
                      name+'(kg/년)':row['nh3_kg']})
    detail = ''
    if before['dry_kg'] is not None and basis=='wet':
        dry = before['dry_kg']/1000
        metrics.append(_metric('기준 건조물량',dry,'톤/년'))
        detail += f' 수분 {_n(moisture,3)}%를 적용한 기준 건조물은 {_n(dry,4)}톤/년입니다.'
        if profile:
            detail += f' 수분은 국립축산과학원의 {profile} 슬러리 대용값입니다.'
    elif before['wet_kg'] is not None and basis=='dry':
        wet = before['wet_kg']/1000
        metrics.append(_metric('기준 습중량',wet,'톤/년'))
        detail += f' 수분 {_n(moisture,3)}%를 적용한 기준 습중량은 {_n(wet,4)}톤/년입니다.'
    if before['nh3_kg'] is not None:
        metrics.append(_metric('기준 '+name,before['nh3_kg'],'kg/년','사용자가 제시한 공정 계수의 산정'))
        detail += f" {BASES[factor['basis']]} 1톤당 {_n(factor['kg_per_tonne'],6)}kg을 적용한 연간 {name}량은 {_n(before['nh3_kg'],4)}kg입니다."
    if alternative:
        after = alternative[0]
        if after['nh3_kg'] is not None:
            metrics.append(_metric('대안 '+name,after['nh3_kg'],'kg/년','일수만 바꾸는 가정'))
            detail += f" 대안 {after['days']}일은 {_n(after['nh3_kg'],4)}kg/년입니다."
        if result['day_ratio'] is not None and before['activity_kg']>0:
            change = (result['day_ratio']-1)*100
            detail += f" 하루 처리량을 유지했을 때 연간 처리량은 {change:+.2f}% 달라집니다."
        if before['nh3_kg'] is not None and before['nh3_kg']==0:
            detail += ' 기준 NH₃량이 0kg이므로 상대 변화율은 산정할 수 없습니다.'
    return dict(result=result,inputs=inputs,metrics=metrics,summary=detail,sources=sources,table=table)


def columns(result):
    fields = result['adapter_request']['fields']
    if ratio := result['document'].get('manure_ratio'):
        before,after,change = (ratio[key] for key in ('before','after','change'))
        return [
            EquationValue('연간 실제 가동일',f'{before}일 → {after}일'),
            EquationValue('고정 가정','일 처리량·수분·공정 계수 유지'),
        ], [EquationValue('총량 변화율',f'({after} ÷ {before} − 1) × 100' if before else '기준 일수 0일')], [
            EquationValue('조건부 연간 총량 변화',f'{change:+.2f} %' if change is not None else '비율 미산출')]
    activity = result['document']['manure']
    factor = fields.get('nh3_factor')
    species = 'NH₃ 감축량' if factor and factor['kind']=='reduction' else 'NH₃ 배출량'
    basis = fields.get('mass_basis')
    moisture = activity['moisture_pct']
    before, *alternative = activity['rows']
    per_day = _n(fields['daily_throughput_kg'],6)
    inputs = [EquationValue('실제 가동 기준',f"{per_day} kg/가동일 · 기준 {before['days']}일/년" +
                            (f" · 대안 {alternative[0]['days']}일/년" if alternative else '')),
              EquationValue('처리량 질량 기준',BASES.get(basis,'자료 필요'))]
    if moisture is not None:
        provenance = ' · 국내 돼지 슬러리 대용값' if fields.get('moisture_profile') else ' · 사용자 입력'
        inputs.append(EquationValue('습중량 수분함량',f'{_n(moisture,5)}%'+provenance))
    if factor:
        inputs.append(EquationValue(species+' 원단위',f"{_n(factor['kg_per_tonne'],6)} kg/{TONNE_LABEL[factor['basis']]}"))
    equations = [EquationValue('기준 연간 처리량',f"{per_day} × {before['days']} = {_n(before['activity_kg'],5)} kg/년")]
    outputs = [EquationValue('기준 연간 처리량',f"{_n(before['activity_kg'],5)} kg/년")]
    if basis and moisture is not None:
        operand = 'dry_kg' if basis=='wet' else 'wet_kg'
        operator = '×' if basis=='wet' else '÷'
        label = '건조물량' if basis=='wet' else '습중량'
        equations.append(EquationValue('기준 '+label,
            f"{_n(before['activity_kg'],5)} {operator} (1 − {_n(moisture,5)}/100) ≈ {_n(before[operand],5)} kg/년"))
        outputs.append(EquationValue('기준 '+label,f"{_n(before[operand]/1000,5)} 톤/년"))
    if before['nh3_kg'] is not None:
        equations.append(EquationValue('기준 '+species,
            f"{_n(before['applicable_kg'],5)} ÷ 1,000 × {_n(factor['kg_per_tonne'],6)} ≈ {_n(before['nh3_kg'],5)} kg/년"))
        outputs.append(EquationValue('기준 '+species,f"{_n(before['nh3_kg'],5)} kg/년"))
        if alternative:
            after = alternative[0]
            equations.append(EquationValue('대안 '+species,
                f"{_n(after['applicable_kg'],5)} ÷ 1,000 × {_n(factor['kg_per_tonne'],6)} ≈ {_n(after['nh3_kg'],5)} kg/년"))
            outputs.append(EquationValue('대안 '+species,f"{_n(after['nh3_kg'],5)} kg/년"))
    elif alternative:
        after = alternative[0]
        equations.append(EquationValue('대안 연간 처리량',f"{per_day} × {after['days']} = {_n(after['activity_kg'],5)} kg/년"))
        outputs.append(EquationValue('대안 연간 처리량',f"{_n(after['activity_kg'],5)} kg/년"))
    return inputs,equations,outputs
