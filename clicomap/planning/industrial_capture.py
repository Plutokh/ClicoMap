"""Mass balance for dust captured at a source and then sent through a filter."""

from math import isfinite


KIND = 'industrial_capture'
SAME = '기준과 대안의 방지 전 발생량 동일'
PROPORTIONAL = '원료 톤당 발생량을 같게 두고 이송량에 비례 적용'
MATCHED = '같은 입경·동시간·건조 표준 조건 확인'
RATE_KEYS = ('base_capture','alt_capture','base_filter','alt_filter')
MEASURE_KEYS = ('inlet_conc','outlet_conc','inlet_flow','outlet_flow')
SPECIES = ('총먼지','PM10','PM2.5')
INPUTS = {
    'base_g':('기준 방지 전 먼지 발생량','kg/년',0,1e12),
    'alt_g':('대안 방지 전 먼지 발생량','kg/년',0,1e12),
    'growth':('이송량 변화율','%',-100,1000),
    'base_capture':('기준 후드 포집률','%',0,100),
    'alt_capture':('개선 후드 포집률','%',0,100),
    'base_filter':('기존 집진기 제거율','%',0,100),
    'alt_filter':('개선 집진기 제거율','%',0,100),
    'inlet_conc':('집진기 입구 농도','mg/Sm³',0,1e9),
    'outlet_conc':('집진기 출구 농도','mg/Sm³',0,1e9),
    'inlet_flow':('집진기 입구 유량','Sm³/h',0,1e9),
    'outlet_flow':('집진기 출구 유량','Sm³/h',0,1e9),
}


def split(generated,capture_pct,filter_pct):
    """Partition mass at the hood and again at the filter inlet."""
    capture,efficiency = capture_pct/100,filter_pct/100
    captured = generated*capture
    uncaptured = generated*(1-capture)
    outlet = captured*(1-efficiency)
    return dict(generated=generated,captured=captured,uncaptured=uncaptured,collected=captured*efficiency,
                outlet=outlet,residual=uncaptured+outlet,capture_pct=capture_pct,filter_pct=filter_pct)


def _threshold(fields):
    """Evaluate a conditional comparison at one common filter efficiency."""
    if not {'growth','base_capture','alt_capture'}<=fields.keys():
        return None
    multiplier = 1+fields['growth']/100
    capture_change = multiplier*fields['alt_capture']/100-fields['base_capture']/100
    intercept = multiplier-1
    signs = (intercept,intercept-capture_change)
    if abs(capture_change)<1e-12:
        return dict(multiplier=multiplier,slope=0,endpoints=signs)
    return dict(multiplier=multiplier,slope=capture_change,endpoints=signs,crossing=100*intercept/capture_change)


def _alternative_mass(fields):
    base = fields.get('base_g')
    if 'alt_g' in fields:
        return fields['alt_g']
    if base is None:
        return None
    if fields.get('mass_basis')=='same':
        return base
    if fields.get('mass_basis')=='proportional' and 'growth' in fields:
        return base*(1+fields['growth']/100)
    return None


def assess(fields):
    if fields['mode'] not in ('comparison','measurement') or fields.get('species') not in (None,*SPECIES):
        raise ValueError('입자상 먼지의 입경과 계산 범위를 확인해 주세요.')
    for key,(label,unit,lower,upper) in INPUTS.items():
        if key not in fields:
            continue
        value = fields[key]
        if type(value) not in (int,float) or not isfinite(value) or not lower<=value<=upper or key.endswith('_flow') and value==0:
            raise ValueError(f'{label}의 값과 단위를 확인해 주세요.')
    if fields['mode']=='measurement':
        return measure(fields)
    work = {'scenarios':{}}
    if 'alt_g' not in fields and fields.get('mass_basis')!='same' and (result:=_threshold(fields)) is not None:
        work['threshold'] = result
    if not fields.get('species'):
        return work
    for key,g,c,e in (
        ('baseline',fields.get('base_g'),fields.get('base_capture'),fields.get('base_filter')),
        ('hood',_alternative_mass(fields),fields.get('alt_capture'),fields.get('base_filter')),
        ('joint',_alternative_mass(fields),fields.get('alt_capture'),fields.get('alt_filter')),
    ):
        if None not in (g,c,e):
            work['scenarios'][key] = split(g,c,e)
    return work


def measure(fields):
    if not fields.get('matched'):
        return {}
    work = {}
    for side in ('inlet','outlet'):
        c,q = fields.get(side+'_conc'),fields.get(side+'_flow')
        if None not in (c,q):
            work[side] = c*q/1_000_000
    if {'inlet','outlet'}<=work.keys() and work['inlet']>0:
        work['efficiency'] = 100*(1-work['outlet']/work['inlet'])
    return work


def missing(fields):
    if fields.get('basis_pending'):
        choices = [INPUTS[key][0] for key in fields['basis_pending']['keys']]
        return ['basis_field'], f"말씀하신 {fields['basis_pending']['value']:g}%는 어느 항목의 값인가요?", choices
    if fields['mode']=='measurement':
        keys = [key for key in MEASURE_KEYS if key not in fields]
        if keys:
            prompt = '포집된 흐름의 질량을 비교하려면 '+', '.join(f'{INPUTS[key][0]} ({INPUTS[key][1]})' for key in keys)+'이 필요합니다.'
            return keys,prompt,[]
        if not fields.get('matched'):
            return ['matched'],'입·출구 수치는 같은 먼지 입경, 같은 시간대, 같은 건조 표준 부피 기준인가요?', [MATCHED]
        return [],None,[]
    if fields.get('explain_only'):
        return [],None,[]
    keys = [key for key in ('base_capture','alt_capture','base_filter') if key not in fields]
    if fields.get('joint') and 'alt_filter' not in fields:
        keys.append('alt_filter')
    if 'species' not in fields:
        keys.append('species')
    if 'base_g' not in fields:
        keys.append('base_g')
    if 'alt_g' not in fields and not fields.get('mass_basis'):
        keys.append('mass_basis')
    if fields.get('mass_basis')=='proportional' and 'growth' not in fields:
        keys.append('growth')
    if not keys:
        return [],None,[]
    choices = ([SAME] if not fields.get('growth') else [PROPORTIONAL]) if 'mass_basis' in keys else []
    if 'mass_basis' in keys and 'growth' in fields:
        choices = [PROPORTIONAL,SAME]
    labels = {'species':'먼지 입경(PM10·PM2.5·총먼지)','mass_basis':'대안 발생량 또는 발생량 관계'}
    return keys,'절대 질량 비교에 필요한 입력은 '+', '.join(labels.get(key,INPUTS[key][0] if key in INPUTS else key) for key in keys)+'입니다.',choices
