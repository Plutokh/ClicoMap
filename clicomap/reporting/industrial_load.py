"""Compare industrial load, control efficiency, and emitted mass on the same basis."""

from copy import deepcopy
from math import isfinite

from clicomap.planning.documents import fingerprint

from .worked_model import EquationValue, _n


MODE = 'industrial_load'
KIND = 'industry_provenance'
RESULTS = '가동시간 비교'
EVIDENCE = '입력과 근거'
LINKED = '원자료 링크가 있는 값'
LABELS = {
    'load_before': ('기준 가동률','%'), 'load_after': ('변경 가동률','%'),
    'eff_before': ('기준 제거율','%'), 'eff_after': ('변경 제거율','%'),
    'mass_before': ('기준 무처리 배출량','kg'), 'mass_after': ('변경 무처리 배출량','kg'),
}
PERIOD_NAMES = {'annual':'연간','monthly':'월간'}
SOURCES = (
    ('국립환경과학원 대기오염공정시험기준', 'https://www.law.go.kr/admRulLsInfoP.do?admRulSeq=2100000281328', '같은 배출구와 물질의 현장 농도·유량 측정 기준'),
    ('미국 EPA 방지시설 효율 및 배출량 산정 지침', 'https://www.epa.gov/sites/default/files/2015-08/documents/ii12.pdf', '유입·유출 질량과 제거율의 산정 관계'),
)


def period_conflict(fields):
    tags = {fields[key] for key in ('mass_before_period','mass_after_period') if key in fields}
    return len(tags)>1


def same_window(fields):
    both = fields.get('mass_before_period') in PERIOD_NAMES and fields.get('mass_before_period')==fields.get('mass_after_period')
    return not period_conflict(fields) and fields.get('same_period') is not False and bool(fields.get('same_period') or both)


def valid_input(key, value):
    return type(value) in (int,float) and isfinite(value) and 0<=value<=(100 if LABELS[key][1]=='%' else 1e12)


def assess(fields):
    """Apply measured or hypothetical inlet masses separately from removal rates."""
    for key, (label, _) in LABELS.items():
        if key in fields and not valid_input(key,fields[key]):
            raise ValueError(f'{label}의 값과 단위를 확인해 주세요.')
    left,right = (fields.get('load_'+side) for side in ('before','after'))
    eta0,eta1 = (fields.get('eff_'+side) for side in ('before','after'))
    mass0,mass1 = (fields.get('mass_'+side) for side in ('before','after'))
    load_ratio = right/left if left not in (None,0) and right is not None else None
    work = dict(load_ratio=load_ratio, load_pp=None if None in (left,right) else right-left,
                efficiency_pp=None if None in (eta0,eta1) or not fields.get('species') else eta1-eta0)
    if not same_window(fields) or not fields.get('species'):
        return work
    if mass0 is not None and mass1 is not None:
        ratio, basis = (mass1/mass0 if mass0 else None), 'entered'
    elif fields.get('proportional') and load_ratio is not None:
        ratio, basis = load_ratio, 'proportional'
        if mass0 is not None:
            mass1 = mass0*ratio
        elif mass1 is not None and ratio:
            mass0 = mass1/ratio
        elif mass1 and ratio==0:
            raise ValueError('변경 가동률 0%와 양의 무처리 배출량은 비례 가정에서 함께 적용할 수 없습니다.')
    else:
        return work
    if mass0==0:
        ratio = None
    work.update(mass0=mass0,mass1=mass1,ratio=ratio,mass_basis=basis)
    if ratio and eta0 is not None:
        # Compare the same unrounded values used in the reported ratios.
        raw = 100-(100-eta0)/ratio
        work.update(outlet_threshold=max(0., raw))
    if eta0 is not None and eta1 is not None:
        if ratio is not None:
            work.update(removed_ratio=ratio*eta1/eta0 if eta0 else None,
                        outlet_ratio=ratio*(100-eta1)/(100-eta0) if eta0<100 else None)
        if mass0 is not None and mass1 is not None:
            work.update(removed0=mass0*eta0/100,removed1=mass1*eta1/100,
                        outlet0=mass0*(100-eta0)/100,outlet1=mass1*(100-eta1)/100)
    return work


METRICS = (
    ('load_pp','가동률 변화','%p'), ('load_ratio','가동률 배수','배'),
    ('efficiency_pp','방지시설 제거율 변화','%p'), ('outlet_threshold','배출량을 늘리지 않는 최소 제거율','%'),
    ('removed_ratio','포집·제거량 배수','배'), ('outlet_ratio','굴뚝 배출량 배수','배'),
    ('removed0','기준 포집·제거량','kg'), ('removed1','변경 포집·제거량','kg'),
    ('outlet0','기준 굴뚝 배출량','kg'), ('outlet1','변경 굴뚝 배출량','kg'),
)


def next_input(fields,work):
    if 'load_before' not in fields or 'load_after' not in fields:
        return '기준과 변경 가동률을 각각 %로 알려주세요.'
    if not fields.get('species'):
        return '어떤 물질의 효과를 비교할까요? 예를 들어 총먼지, PM10 또는 NOx입니다.'
    if 'eff_before' not in fields or 'eff_after' not in fields:
        if 'eff_before' not in fields and 'eff_after' not in fields:
            return '두 가동 조건의 방지시설 질량 제거율을 각각 알려주세요. 같은 물질의 전단·후단 농도와 유량으로 확인할 수 있습니다.'
        side = '기준' if 'eff_before' not in fields else '변경'
        return f'{side} 가동 조건의 {fields["species"]} 질량 제거율은 몇 %인가요?'
    if period_conflict(fields):
        return '기준과 변경의 배출량에 연간과 월간 집계가 섞였습니다. 같은 길이의 기간으로 맞춘 두 값을 알려주세요.'
    if not same_window(fields):
        return '두 경우의 무처리 배출량을 같은 길이의 기간으로 비교할까요? 예를 들어 각각 1년입니다.'
    if 'mass_basis' not in work:
        if fields.get('proportional') and work['load_ratio'] is None:
            return '기준 가동률이 0%이면 가동률 비례로 환산할 수 없습니다. 같은 기간의 전후 무처리 배출량을 각각 알려주세요.'
        return '두 조건의 무처리 배출량을 알려주세요. 가동률에 무처리 배출이 비례한다는 가정을 선택해 배수만 비교할 수도 있습니다.'
    return None


def build(fields,question):
    work = assess(fields)
    inputs, evidence, metrics, results = [], [], [], []

    def evidence_row(label, value, unit, basis, use, url=''):
        inputs.append(dict(label=label,value=value,unit=unit,basis=basis,source=url or use))
        shown = _n(value,6) if type(value) in (int,float) else value
        evidence.append({'항목':label,'값':f'{shown} {unit}'.strip(),'구분':basis,'출처·용도':use,'원자료':url})

    if 'region' in fields:
        evidence_row('대상 지역',fields['region']['name'],'','사용자 지정','사업장 위치 범위')
    if 'species' in fields:
        evidence_row('대상 물질',fields['species'],'','사용자 지정','같은 물질로 비교')
    for key,(label,unit) in LABELS.items():
        if key in fields:
            tag = PERIOD_NAMES.get(fields.get(key+'_period'))
            evidence_row(label,fields[key],unit,'사용자 입력',(tag+' 합계 · ' if tag else '')+'현장 확인은 별도')
    if same_window(fields):
        tag = PERIOD_NAMES.get(fields.get('mass_before_period')) if fields.get('mass_before_period')==fields.get('mass_after_period') else None
        evidence_row('비교 기간',tag or '같은 길이의 기간','','사용자 확인','두 가동 조건에 동일한 기간 적용')
    if work.get('mass_basis')=='proportional':
        evidence_row('무처리 배출량','가동률에 비례','','사용자 가정','배출량 비율을 가동률의 비율로 적용')
    for title,url,use in SOURCES:
        evidence_row(title,'시험·산정 방법','','공개 방법론',use,url)
    for key,label,unit in METRICS:
        value = work.get(key)
        if value is not None:
            basis = '사용자 가정에 따른 계산' if work.get('mass_basis')=='proportional' and key not in ('load_pp','load_ratio','efficiency_pp') else '사용자 입력으로 계산'
            metrics.append(dict(label=label,value=value,unit=unit,basis=basis))
            results.append({'항목':label,'값':value,'단위':unit,'구분':basis})

    summary = '가동 조건별 제거율과 무처리 배출량을 확인합니다.'
    if work['load_pp'] is not None:
        summary = f"가동률은 {_n(fields['load_before'])}%에서 {_n(fields['load_after'])}%로 {work['load_pp']:+g}%p 바뀝니다."
    if work['efficiency_pp'] is None and None in (fields.get('eff_before'),fields.get('eff_after')):
        summary += ' 방지시설 제거 성능을 판단하려면 두 조건의 질량 제거율이 필요합니다.'
    elif work['efficiency_pp'] is not None:
        summary += f" 제거율은 {_n(fields['eff_before'])}%에서 {_n(fields['eff_after'])}%로 {work['efficiency_pp']:+g}%p 바뀝니다."
    if work.get('outlet0') is not None:
        summary += f" 굴뚝 배출은 {_n(work['outlet0'],5)}kg에서 {_n(work['outlet1'],5)}kg으로 바뀝니다."
    elif work.get('outlet_ratio') is not None:
        summary += f" 굴뚝 배출량은 기준의 {_n(work['outlet_ratio'],6)}배입니다."
    if work.get('outlet_threshold') is not None:
        summary += f" 굴뚝 배출량이 늘지 않으려면 변경 제거율이 {_n(work['outlet_threshold'],5)}% 이상이어야 합니다."
    if work.get('mass_basis')=='proportional':
        summary += ' 무처리 배출이 가동률에 비례한다고 가정했습니다.'
    tables = {RESULTS:results,EVIDENCE:evidence,LINKED:[row for row in evidence if row['원자료']]}
    response = dict(kind=KIND,title='공장 가동률과 방지시설 효과',summary=summary,inputs=inputs,metrics=metrics,rows=[],tables=tables,
                    limitations=['가동률은 설비 부하 또는 운영 현황 지표입니다. 제거율은 같은 물질의 질량 기준 입력을 사용합니다.',
                                 '방지시설을 지나지 않는 우회 배출과 비가동 중 배출이 있으면 전체 배출 평가에 따로 포함합니다.',
                                 '공개 자료는 시험·산정 방법의 근거입니다. 해당 사업장의 효율과 배출량은 현장 자료로 확인합니다.'],
                    document=dict(mode=MODE,method='무처리 배출량에 제거율 또는 잔여율을 곱해 포집량과 굴뚝 배출량을 각각 비교합니다.',
                                  primary=RESULTS if results else EVIDENCE,work=work,source_snapshot={'sources':[dict(title=title,url=url) for title,url,_ in SOURCES]}),
                    adapter_request=dict(fields=deepcopy(fields),question=question))
    response['seal'] = fingerprint(response)
    return response


def columns(result):
    """Show actual factors, the substituted equations and the same stored outputs."""
    fields = result['adapter_request']['fields']
    work = result['document']['work']
    given, equations, outputs = [], [], []

    def pair(stem, title, unit):
        values = (fields.get(stem+'_before'),fields.get(stem+'_after'))
        if any(value is not None for value in values):
            given.append(EquationValue(title,' → '.join('입력 필요' if value is None else _n(value)+unit for value in values)))

    pair('load','공정 가동률','%')
    pair('eff','질량 제거율','%')
    masses = []
    for index,side in enumerate(('before','after')):
        declared = fields.get('mass_'+side)
        if declared is not None:
            masses.append(_n(declared,6)+'kg (입력)')
        elif (value:=work.get('mass'+str(index))) is not None:
            known = work['mass'+str(1-index)]
            operator = '÷' if index==0 else '×'
            masses.append(f"{_n(value,6)}kg ({_n(known,6)} {operator} {_n(work['load_ratio'],6)})")
        else:
            masses.append('입력 필요')
    if masses != ['입력 필요','입력 필요']:
        given.append(EquationValue('무처리 배출량',' → '.join(masses)))
    if work.get('mass_basis')=='proportional':
        given.append(EquationValue('계산 가정','같은 기간 · 무처리 배출량은 가동률에 비례'))
    elif work.get('mass_basis')=='entered':
        given.append(EquationValue('기간과 물질','같은 길이 · '+fields['species']))
    if work['load_pp'] is not None:
        before,after = (_n(fields['load_'+side]) for side in ('before','after'))
        suffix = f" · {after} ÷ {before} = {_n(work['load_ratio'],6)}배" if work['load_ratio'] is not None else ''
        equations.append(EquationValue('가동률 변화',f"{after} − {before} = {_n(work['load_pp'])}%p"+suffix))
        outputs.append(EquationValue('가동률 변화',f"{work['load_pp']:+g}%p"))
    if work['efficiency_pp'] is not None:
        e0,e1 = (_n(fields['eff_'+side]) for side in ('before','after'))
        equations.append(EquationValue('제거율 변화',f"{e1} − {e0} = {_n(work['efficiency_pp'])}%p"))
        outputs.append(EquationValue('방지시설 제거율 변화',f"{work['efficiency_pp']:+g}%p"))
    if work.get('ratio') is not None:
        ratio = _n(work['ratio'],6)
        if work.get('outlet_threshold') is not None:
            threshold = _n(work['outlet_threshold'],5)
            equations.append(EquationValue('배출을 늘리지 않는 제거율',f"max(0, 100 − (100 − {_n(fields['eff_before'])}) ÷ {ratio}) ≈ {threshold}%"))
            outputs.append(EquationValue('배출을 늘리지 않는 최소 제거율',threshold+'%'))
        if work.get('outlet_ratio') is not None:
            outlet = _n(work['outlet_ratio'],6)
            equations.append(EquationValue('굴뚝 배출량 배수',f"{ratio} × (100 − {e1}) ÷ (100 − {e0}) ≈ {outlet}배"))
            outputs.append(EquationValue('굴뚝 배출량 배수',outlet+'배'))
    if work.get('outlet0') is not None:
        base,change = (_n(work[key],6) for key in ('mass0','mass1'))
        outputs.append(EquationValue('굴뚝 배출량',f"{_n(work['outlet0'],5)} → {_n(work['outlet1'],5)}kg"))
        equations.append(EquationValue('굴뚝 배출량(kg)',f"{base} × (100 − {e0}) ÷ 100 → {change} × (100 − {e1}) ÷ 100"))
    if work.get('removed0') is not None:
        amount = f"{_n(work['removed0'],5)} → {_n(work['removed1'],5)}kg"
        if work.get('removed_ratio') is not None:
            amount += ' · '+_n(work['removed_ratio'],6)+'배'
        outputs.append(EquationValue('포집·제거량',amount))
        equations.append(EquationValue('포집·제거량(kg)',f'{base} × {e0} ÷ 100 → {change} × {e1} ÷ 100'))
    elif work.get('removed_ratio') is not None:
        outputs.append(EquationValue('포집·제거량 배수',_n(work['removed_ratio'],6)+'배'))
        equations.append(EquationValue('포집·제거량 배수',f"{ratio} × {e1} ÷ {e0} ≈ {_n(work['removed_ratio'],6)}배"))
    if prompt := next_input(fields,work):
        outputs.append(EquationValue('추가 입력',prompt))
    return given or [EquationValue('공정 가동률','기준·변경 값을 확인 중')], equations or [EquationValue('굴뚝 배출량','무처리 배출량 × 잔여율')],outputs
