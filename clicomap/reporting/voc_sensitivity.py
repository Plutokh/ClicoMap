"""Coating VOC sensitivity with separately identified gas-control inputs."""

from math import isfinite

from clicomap.planning.coating_oxidizer import control_fraction, generation

from .worked_model import EquationValue, _n


KIND = 'voc_sensitivity'
LABELS = {
    'volume_l': ('연간 도료 사용량','L/년'), 'content_g_l': ('기준 VOC 함유량','g/L'),
    'release_pct': ('공기배출분율','%'), 'capture_pct': ('VOC 포집률','%'),
    'efficiency_pct': ('장치 자체 VOC 제거율','%'), 'online_pct': ('배출량 기준 가동분율','%'),
    'alternative_content': ('대안 VOC 함유량','g/L'), 'alternative_efficiency': ('대안 장치 자체 VOC 제거율','%'),
}
DEVICES = {'dust':'입자 먼지만 제거하는 집진기', 'gas':'VOC 가스 처리장치', 'carbon':'활성탄 흡착장치',
           'thermal':'열산화장치', 'rto':'축열식 열산화장치(RTO)', 'rco':'축열식 촉매산화장치(RCO)'}
DUST_CHOICE = '입자 먼지만 제거하는 집진기입니다'
GAS_CHOICE = 'VOC 가스 처리장치가 있습니다'
RELEASE_CHOICE = '도료 VOC 전량 방출 가정 적용'
CARBON_CHOICE = 'EPA 활성탄 자체 제거율 95~99%로 비교'
RTO_CHOICE = 'RTO 공개 설계 효율 95~99% 적용'
RCO_CHOICE = 'RCO 공개 설계 효율 90~99% 적용'
METHOD = '같은 사용량과 공정 조건에서 도료 함유량과 장치 자체 제거율을 한 번에 하나씩 바꿔 VOC 배출의 차이를 비교합니다.'
BALANCE = {'title':'미국 EPA EIIP 7장 · 도장 공정의 물질수지와 포집·제거','url':'https://nepis.epa.gov/Exe/ZyPURL.cgi?Dockey=P101GJ20.txt'}
MATERIAL = {'title':'미국 EPA AP-42 4.2.2.1 · 방지 전 도장 VOC 전량 방출 가정',
            'url':'https://www.epa.gov/sites/default/files/2020-10/documents/c4s02_2a.pdf'}
CARBON = {'title':'미국 EPA 방지시설 비용 매뉴얼 · Carbon Adsorbers 1장',
          'url':'https://www.epa.gov/sites/default/files/2018-10/documents/final_carbonadsorberschapter_7thedition.pdf'}
REGENERATIVE = {'title':'미국 EPA-452/F-03-021 · 축열식 산화장치 설계 효율',
                'url':'https://nepis.epa.gov/Exe/ZyPURL.cgi?Dockey=P1008OH5.TXT'}
EFFICIENCY_REFERENCES = {
    'carbon': dict(label='활성탄', bounds=(95,99), choice=CARBON_CHOICE, source=CARBON),
    'rto': dict(label='RTO', bounds=(95,99), choice=RTO_CHOICE, source=REGENERATIVE),
    'rco': dict(label='RCO', bounds=(90,99), choice=RCO_CHOICE, source=REGENERATIVE),
}


def efficiency_reference(fields):
    device = fields.get('device')
    if fields.get(f'{device}_ref'):
        return EFFICIENCY_REFERENCES.get(device)


def _percent_range(reference):
    lower, upper = reference['bounds']
    return f'{lower}~{upper}%'


def format_value(value):
    if type(value) not in (int,float):
        return str(value)
    return f'{value:,.4g}' if 0<abs(value)<1 else _n(value)


def effective(inputs):
    fields = inputs.copy()
    if fields.get('release_ref') and 'release_pct' not in fields:
        fields['release_pct'] = 100
    return fields


def assess(inputs):
    fields = effective(inputs)
    device = fields.get('device')
    if device is not None and device not in DEVICES:
        raise ValueError('집진 장치가 먼지용인지, 가스상 VOC 처리용인지 알려주세요.')
    for key,(label,unit) in LABELS.items():
        if key in fields:
            value = fields[key]
            if type(value) not in (int,float) or not isfinite(value) or not 0 <= value <= (100 if unit=='%' else 1e10):
                raise ValueError(f'{label}의 값과 단위를 확인해 주세요.')
    if device=='dust' and any(fields.get(key,0) for key in ('efficiency_pct','alternative_efficiency')):
        raise ValueError('입자 집진율은 가스상 VOC 제거율에 넣을 수 없습니다. VOC 처리장치의 값을 따로 알려주세요.')
    for technology, reference in EFFICIENCY_REFERENCES.items():
        if fields.get(f'{technology}_ref') and device != technology:
            raise ValueError(f"이 장치 자체 제거율 참고 범위는 {reference['label']}에 적용합니다.")
    work = {}
    gross = generation({f'base_{key}':value for key,value in fields.items()}, 'base')
    if gross is None:
        return work
    work['gross'] = gross
    if device is None:
        return work
    if device=='dust':
        capture = online = rate = 0
    else:
        if not {'capture_pct','online_pct'}<=fields.keys():
            return work
        capture,online = fields['capture_pct'],fields['online_pct']
        rate = fields.get('efficiency_pct')
    if reference := efficiency_reference(fields):
        shares = [control_fraction(capture,efficiency,online) for efficiency in reference['bounds']]
        work[f'{device}_range'] = [gross*(1-share) for share in reversed(shares)]
        if gross>0:
            work[f'{device}_elasticity'] = [share/(1-share) for share in shares]
    if rate is None:
        return work
    removed = control_fraction(capture,rate,online)
    mass = gross*(1-removed)
    work.update(removed=removed, mass=mass)
    if mass>0 and rate>0:
        work['elasticity'] = removed/(1-removed)
    if 'alternative_content' in fields:
        alternate = generation({f'base_{key}':fields[key] for key in ('volume_l','release_pct')}
                               | {'base_content_g_l':fields['alternative_content']},'base')
        work['content_effect'] = (gross-alternate)*(1-removed)
    if 'alternative_efficiency' in fields:
        work['device_effect'] = gross*(control_fraction(capture,fields['alternative_efficiency'],online)-removed)
    return work


def missing(inputs):
    fields = effective(inputs)
    device = fields.get('device')
    if not device:
        return ['device'],'집진기가 먼지 알갱이만 거르는 장치인가요, 활성탄·열산화처럼 가스상 VOC도 처리하나요?', [DUST_CHOICE,GAS_CHOICE]
    material = [key for key in ('volume_l','content_g_l','release_pct') if key not in fields]
    if material:
        bullets = ', '.join(f'{LABELS[key][0]}({LABELS[key][1]})' for key in material)
        return material,f'계산에 필요한 {bullets}을 알려주세요.',[RELEASE_CHOICE] if material==['release_pct'] else []
    using_reference = efficiency_reference(fields)
    control = [key for key in ('capture_pct','online_pct','efficiency_pct') if key not in fields and
               not (key=='efficiency_pct' and using_reference)]
    if device!='dust' and control:
        bullets = ', '.join(LABELS[key][0] for key in control)
        candidate = EFFICIENCY_REFERENCES.get(device)
        choices = [candidate['choice']] if candidate and control==['efficiency_pct'] else []
        return control,f'가스상 VOC의 {bullets}을 %로 알려주세요. 시간 가동률을 쓰려면 시간당 발생량이 일정한지 확인해 주세요.',choices
    return [],None,[]


def build(declared,question):
    from clicomap.assistant.conversation_models import _envelope, _input, _metric

    work = assess(declared)
    fields = effective(declared)
    inputs,metrics,rows = [],[],[]
    sources = [BALANCE]
    if 'place' in fields:
        inputs.append(_input('대상 지역',fields['place']['name']))
    if 'device' in fields:
        inputs.append(_input('장치 범위',DEVICES[fields['device']]))
    for key,(label,unit) in LABELS.items():
        if key in fields:
            if key=='release_pct' and key not in declared:
                inputs.append(_input(label,fields[key],unit,'공개 산정법 · 전량 방출 가정',MATERIAL['url']))
                sources.append(MATERIAL)
            else:
                inputs.append(_input(label,fields[key],unit))
    device = fields.get('device')
    reference = efficiency_reference(fields)
    if reference:
        inputs.append(_input(reference['label']+' 장치 자체 제거율',_percent_range(reference).removesuffix('%'),
                             '%','공개 장치 설계 참고 범위 · 현장 가정',reference['source']['url']))
        sources.append(reference['source'])
    summary = '도료 함유량은 장치에 들어가기 전 VOC를 바꾸고, 장치 효율은 포집돼 실제 처리되는 VOC에만 작용합니다.'
    if fields.get('device')=='dust':
        summary += ' 입력한 입자 집진기는 가스상 VOC 제거율을 적용하지 않습니다.'
    for key,label,unit in (('gross','방지 전 VOC','kg/년'),('mass','기준 VOC 배출','kg/년'),
                           ('content_effect','함유량 변경의 감축','kg/년'),('device_effect','장치 제거율 변경의 감축','kg/년')):
        if key in work:
            rows.append({'항목':label,'값':work[key],'단위':unit})
            if key!='gross' or 'mass' not in work:
                metrics.append(_metric(label,work[key],unit,'같은 공정·사용량의 조건부 계산'))
    if 'elasticity' in work:
        power = work['elasticity']
        label = '함유량' if power < 1-1e-12 else '장치 제거율' if power > 1+1e-12 else None
        summary += (f" 기준 배출은 {_n(work['mass'])}kg/년입니다. 기준점에서 두 입력을 같은 상대 비율로 조금 바꾸면 "
                    + (f'{label} 쪽의 영향이 더 큽니다.' if label else '영향 크기가 같습니다.'))
    elif 'mass' in work:
        explanation = ('기준 배출이 0이면 상대 변화율을 비교할 수 없습니다.' if work['mass']==0 else
                       '기준 장치 제거율이 0%여서 상대 변화 대신 대안의 배출량을 계산합니다.' if fields['device']!='dust' else '')
        summary += f" 기준 배출은 {format_value(work['mass'])}kg/년입니다. {explanation}".rstrip()
    if {'content_effect','device_effect'}<=work.keys():
        summary += (f" 입력한 대안으로는 함유량 변경 {_n(work['content_effect'])}kg/년, "
                    f"장치 제거율 변경 {_n(work['device_effect'])}kg/년 감축입니다. 음수는 배출 증가입니다.")
        difference = work['device_effect']-work['content_effect']
        if abs(difference)>1e-9:
            option = '장치 제거율' if difference>0 else '함유량'
            summary += f' 두 대안 중 {option} 변경의 배출량이 {format_value(abs(difference))}kg/년 더 적습니다.'
    if f'{device}_range' in work:
        lower,upper = work[f'{device}_range']
        value = f'{_n(lower)}~{_n(upper)}'
        label = reference['label']
        metrics.append(_metric(label+' 참고 배출 범위',value,'kg/년',f'장치 자체 제거율 {_percent_range(reference)} 가정'))
        summary += f' {label} 참고 범위의 배출은 {value}kg/년입니다.'
        if 'elasticity' not in work and (sensitivity:=work.get(f'{device}_elasticity')):
            if sensitivity[0]>1+1e-12:
                summary += ' 이 참고 범위에서는 같은 작은 상대 변화에 장치 제거율의 영향이 더 큽니다.'
            elif sensitivity[1]<1-1e-12:
                summary += ' 이 참고 범위에서는 같은 작은 상대 변화에 함유량의 영향이 더 큽니다.'
            else:
                summary += ' 두 변수가 같은 영향을 주는 지점이 이 범위에 있어 우위를 하나로 판단하기 어렵습니다.'
    limitations = [
        '같은 도료 사용량·부피 기준·발생분율과 같은 공정 조건의 비교입니다. 여러 도료를 섞을 때는 제품별 사용량과 함유량이 필요합니다.',
        '배출량 기준 가동분율은 전체 발생량 중 장치 가동 중에 발생한 몫입니다. 시간 비율만 알면 발생 강도가 일정할 때에만 대용할 수 있습니다.',
        '활성탄 95~99%는 공기 중 유입 VOC 500~2,000ppm에서 적절히 설계·운전·관리하는 장치의 자체 성능 참고값입니다. 시설 전체 효율, 현지 실측 및 통계적 신뢰구간과 구분합니다.',
        '기준점 민감도는 작은 상대 변화의 영향입니다. 큰 변경은 입력한 대안 수치를 각각 다시 대입합니다. 세척 용제·보조연료·2차 생성은 별도 자료가 필요합니다.',
    ]
    if reference and device in ('rto','rco'):
        limitations[2] = (
            f"{reference['label']} {_percent_range(reference)}는 장치 자체의 공개 설계 범위입니다. "
            '현장 성능은 유입 농도·물질·온도·체류시간에 따라 달라집니다. 포집률과 배출량 기준 가동분율은 현장 입력을 사용합니다. '
            '범위는 설계 시나리오로 표시합니다.'
        )
    return _envelope(KIND,'도장시설 VOC 민감도',summary,metrics,[],inputs,
        dict(method=METHOD,work=work,source_snapshot={'sources':sources}),
        limitations,
        adapter_request={'fields':declared,'question':question},tables={'단일 변수 변경':rows} if rows else {})


def validate_result(result):
    request = result['adapter_request']
    if build(request['fields'],request['question']) != result:
        raise ValueError('도장시설 VOC 민감도 기록이 입력과 일치하지 않습니다.')


def columns(result):
    declared = result['adapter_request']['fields']
    fields = effective(declared)
    work = result['document']['work']
    inputs = []
    if 'device' in fields or 'place' in fields:
        labels = [fields['place']['name']] if 'place' in fields else []
        if 'device' in fields:
            labels.append(DEVICES[fields['device']])
        inputs.append(EquationValue('공정과 장치',' · '.join(labels)))
    for keys,label in ((('volume_l','content_g_l'),'도료 사용량·함유량'),(('release_pct',),'공기배출분율'),
                       (('capture_pct','efficiency_pct','online_pct'),'포집·제거·가동'),
                       (('alternative_content','alternative_efficiency'),'변경 대안')):
        rendered = [f'{LABELS[key][0]} {format_value(fields[key])}{LABELS[key][1]}' for key in keys if key in fields]
        if rendered:
            basis = ' · 공개 전량 방출 가정' if keys==('release_pct',) and 'release_pct' not in declared else ''
            inputs.append(EquationValue(label,' · '.join(rendered)+basis))
    device = fields.get('device')
    reference = efficiency_reference(fields)
    if reference:
        inputs.append(EquationValue(reference['label']+' 장치 자체 제거율',_percent_range(reference)+' · 공개 설계 참고'))
    equations = []
    outputs = [EquationValue(row['label'],f"{format_value(row['value'])} {row['unit']}") for row in result['metrics']]
    if 'gross' in work:
        equations.append(EquationValue('방지 전 VOC',f"{_n(fields['volume_l'])} × {_n(fields['content_g_l'])} ÷ 1,000 × {_n(fields['release_pct'])}% = {_n(work['gross'])} kg/년"))
    if 'mass' in work:
        removed = ('0%' if fields['device']=='dust' else
                   ' × '.join(f'{_n(fields[key])}%' for key in ('capture_pct','efficiency_pct','online_pct')))
        equations.append(EquationValue('기준 VOC 배출',f"{_n(work['gross'])} × (1 − {removed}) = {_n(work['mass'])} kg/년"))
    if 'elasticity' in work:
        share = f"{_n(work['removed']*100)}%"
        equations.append(EquationValue('같은 상대 변화에 대한 민감도',f"함유량 1 · 장치 제거율 {share} ÷ (1 − {share}) = {_n(work['elasticity'])}"))
    if 'content_effect' in work:
        equations.append(EquationValue('함유량만 변경',f"{_n(fields['volume_l'])} × ({_n(fields['content_g_l'])} − {_n(fields['alternative_content'])}) ÷ 1,000 × {_n(fields['release_pct'])}% × {_n(100*(1-work['removed']))}% = {_n(work['content_effect'])} kg/년"))
    if 'device_effect' in work:
        capture,rate,online = (0,0,0) if fields['device']=='dust' else (fields['capture_pct'],fields['efficiency_pct'],fields['online_pct'])
        equations.append(EquationValue('제거율만 변경',f"{_n(work['gross'])} × {_n(capture)}% × ({_n(fields['alternative_efficiency'])}% − {_n(rate)}%) × {_n(online)}% = {_n(work['device_effect'])} kg/년"))
    if f'{device}_range' in work:
        formula = f"{_n(work['gross'])} × [1 − {_n(fields['capture_pct'])}% × ({_percent_range(reference)}) × {_n(fields['online_pct'])}%]"
        if device in ('rto','rco'):
            lower,upper = work[f'{device}_range']
            formula += f' = {_n(lower)}~{_n(upper)} kg/년'
        equations.append(EquationValue('공개 효율 범위 적용',formula))
        if 'elasticity' not in work and (sensitivity:=work.get(f'{device}_elasticity')):
            equations.append(EquationValue('같은 상대 변화에 대한 민감도',f"함유량 1 · 장치 제거율 {_n(sensitivity[0])}~{_n(sensitivity[1])}"))
    if prompt:=missing(declared)[1]:
        outputs.append(EquationValue('추가 입력',prompt))
    return inputs or [EquationValue('적용 범위','같은 도장 공정의 가스상 VOC')],equations or [EquationValue('비교 방법','함유량 × 사용량 → 포집·제거 전후 → 한 변수씩 다시 계산')],outputs
