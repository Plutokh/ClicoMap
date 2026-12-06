"""Report the heat, fuel, source mass and indoor concentration as separate calculations."""

from functools import lru_cache
import json
from pathlib import Path

from clicomap.planning.documents import fingerprint
from clicomap.planning.wood_heating import (
    FIELDS, INDOOR, JOINT_FACTORS, K2DE, KIND, NAMES, WATER_HEAT_PER_PERCENT, WOOD_DRY_LHV, compare, uses_pellet_model_efficiency,
)
from .shore_cost_boundary import format_value as n
from .worked_model import EquationValue


SOURCES = {
    'wood_factor': ('화목 난로 국내 배출 실험 · 박성규 외, 표 5', 'https://doi.org/10.15531/KSCCR.2015.6.1.49'),
    'pellet_factor': ('펠릿 보일러 국내 배출 실험 · 박성규 외, 표 5', 'https://doi.org/10.15531/KSCCR.2015.6.1.41'),
    'pellet_lhv': ('국립산림과학원 목재제품 품질기준 · 부속서 11 표 1', 'https://www.law.go.kr/LSW/flDownload.do?flSeq=157932493'),
    'wood_lhv': ('VTT 목재연료 품질 지침 · 부록 5 식 및 부록 10 표 1 장작', 'https://sarjaweb.vtt.fi/julkaisut/muut/2015/VTT-M-04712-15.pdf'),
    'wood_moisture_wet': ('목재연료 난방기기 사용자 가이드 · 37쪽 KS M ISO 17225-5', 'https://www.goesan.go.kr/DATA/bbs/190/0E96B311-3FCD-50F3-A9A6-18642B9E0A77.pdf'),
    'pellet_capex': ('산림청 목재펠릿 연소기 등록 제품 현황 · 2025-11-06 기준, 1·3쪽', 'https://www.paju.go.kr/user/board/BD_board.view.do?bbsCd=1022&q_ctgCd=4063&seq=20260323111403485'),
    'observations': ('에어코리아 시간자료 · 2024년 12월 나주 빛가람동 336141', 'https://www.airkorea.or.kr/web/last_amb_hour_data?pMENU_NO=123'),
    'station': ('에어코리아 나주 빛가람동 도시대기 측정소 설치 고시', 'https://www.airkorea.or.kr/web/board/1/86/?pMENU_NO=21&page=64'),
    'indoor': ('실내 입자 동역학 · Nazaroff 2004', 'https://doi.org/10.1111/j.1600-0668.2004.00286.x'),
}
REFERENCE_BASIS = {'wood_factor':'국내 장작난로 연소 실험의 대용계수 · 가구 굴뚝 실측 별도',
                   'pellet_factor':'국내 펠릿 보일러 실험의 대용계수 · 시험 연료 수분 13.2%',
                   'pellet_lhv':'주거용 펠릿 수령 상태의 순발열량 품질 하한 · 실제 로트 대용',
                   'wood_lhv':'적용한 습량 함수율과 건조 장작 공개 범위 중간값으로 산출 · 현장 발열량 시험 별도',
                   'wood_moisture_wet':'사용자가 선택한 KS 장작 등급의 습량 함수율 상한 · 현장 수분 계측 별도',
                   'pellet_capex':'2025-11-06 등록표의 K-2DE 변경 후 보급가 · 현장 견적·실지급 별도'}
METHOD = '같은 유효 난방열을 기준으로 연료와 전력을 평형시키고, 현장 배출·전력 공급 배출·실내농도를 각각 계산합니다.'
LIMITS = ['굴뚝에서 배출되는 1차 PM2.5 질량과 측정소 농도는 단위와 범위가 다릅니다. 마을 농도 변화를 계산하려면 현지 분산 근거가 필요합니다.',
          '전환 가구를 곱한 결과는 동일 평균 조건을 적용한 참여 가구 합계입니다. 마을의 전체 배출원이나 모든 가구의 실측 감축과 구분합니다.',
          '실내 값은 명시한 완전혼합 조건의 평균 농도 또는 시간적분입니다. 외기·환기 조건을 고정하고 실내발생률 차이를 적용합니다.',
          '변동비와 설치비를 따로 나타냅니다. 배선 증설비까지 포함하려면 본체 설치비 견적과 배선 별도비가 필요합니다.']


@lru_cache(maxsize=1)
def _station():
    path = Path(__file__).resolve().parents[2]/'data/wood_heating/bichgaram-2024-12.json'
    return json.loads(path.read_text(encoding='utf-8'))


def _row(label,value,unit,expression,basis='확정 조건의 시나리오'):
    return dict(label=label,value=value,unit=unit,basis=basis,expression=f'{expression} = {n(value)} {unit}')


def _costs(fields, work):
    rows = []
    for alt,values in work['arms'].items():
        if values['savings'] is None:
            if alt=='pellet' and values['fuel_cost'] is not None:
                rows.append(_row('가구당 펠릿 연료비',values['fuel_cost'],'원',f"{n(values['mass'])} × {n(fields['pellet_price'])}",
                                 '펠릿 사용량의 연료비 · 보조전력 별도'))
            continue
        avoided_cost=f"{n(values['displaced'])} × {n(fields['wood_price'])}"
        terms = []
        if alt=='pellet':
            terms.append(f"{n(values['mass'])} × {n(fields['pellet_price'])}")
        if values['power']:
            terms.append(f"{n(values['power'])} × {n(fields['electric_price'])}")
        new_cost = f"({' + '.join(terms) or '0'})"
        if values['savings']<0:
            rows.append(_row(f'{NAMES[alt]} 가구당 변동비 증가',-values['savings'],'원',f'{new_cost} − {avoided_cost}'))
        else:
            rows.append(_row(f'{NAMES[alt]} 가구당 변동비 절감',values['savings'],'원',f'{avoided_cost} − {new_cost}'))
    if work['base_cost'] is not None and not rows:
        rows.append(_row('기준 가구당 장작비',work['base_cost'],'원',f"{n(work['wood'])} × {n(fields['wood_price'])}"))
    return rows


def _masses(fields, work):
    rows = []
    homes = fields.get('households')
    for alt, values in work['arms'].items():
        if values['site'] is None:
            continue
        label = NAMES[alt]
        term = f"{n(values['displaced'])} × {n(fields['wood_factor'])}"
        if alt=='pellet' and values['mass']:
            term += f" − {n(values['mass'])} × {n(fields['pellet_factor'])}"
        divide = f'({term}) ÷ 1,000'
        net = " − " + n(values['grid']) if values['grid'] is not None else ''
        if homes is not None:
            rows.append(_row(f'{label} 전환 가구의 현장 PM2.5 감축',values['site']*homes,'kg',f"{divide} × {n(homes)}",
                             '입력한 참여 가구 합계 · 동일 평균조건'))
        else:
            rows.append(_row(f'{label} 가구당 현장 PM2.5 감축',values['site'],'kg',divide,'직접 1차 굴뚝 배출의 차이'))
        if values['net'] is not None and values['power']:
            rows.append(_row(f'{label} 가구당 PM2.5 순감축 · 전력 포함',values['net'],'kg',divide+net,'같은 물질의 소비단 전력계수 포함'))
    if work['baseline'] is not None and not rows:
        rows.append(_row('기준 가구당 장작난로 PM2.5 배출',work['baseline'],'kg',
                         f"{n(work['wood'])} × {n(fields['wood_factor'])} ÷ 1,000",'장작 활동량과 직접 배출계수'))
    return rows


def _indoor_rows(fields, indoor):
    if not indoor:
        return []
    label = NAMES[fields['indoor_alt']]
    reduction = _row(f'{label} 실내 평균 PM2.5 감소',indoor['reduction'],'µg/m³',
                     f"{n(indoor['base'])} − {n(indoor['alt'])}",'동일 시간·외기·환기 조건의 지수해')
    integral = _row('실내 비교 시간의 농도×시간 감소',indoor['integral'],'µg·h/m³',
                    f"{n(indoor['reduction'])} × {n(fields['indoor_hours'])}",'비교 공간에 이 시간 동안 머무는 조건')
    return [reduction,integral]


def _joint_emissions(work, alternatives):
    rows = []
    for pollutant,(wood_factor,pellet_factor) in JOINT_FACTORS.items():
        for alt in alternatives:
            arm = work['arms'].get(alt) or {}
            displaced = arm.get('displaced')
            after = 0. if alt=='electric' else arm.get('mass')
            known = displaced is not None and after is not None
            effect = (displaced*wood_factor-(after*pellet_factor if alt=='pellet' else 0.))/1000 if known else None
            terms = f'{n(displaced)} × {n(wood_factor)}' if known else ''
            if known and alt=='pellet':
                terms += f' − {n(after)} × {n(pellet_factor)}'
            rows.append({'물질':pollutant,'대안':NAMES[alt],'장작 대용(g/kg)':wood_factor,
                         '펠릿 대용(g/kg)':pellet_factor if alt=='pellet' else '전기 난방 현장 연소 없음',
                         '직접 감소(kg/가구)':effect,
                         '대입식':f'({terms}) ÷ 1,000 = {n(effect)} kg' if known else '기준 장작 또는 대안 연료량 필요'})
    return rows


def _observations(tables):
    site = _station()
    counts = [(row['night'],[value for value in row['hourly'] if value is not None]) for row in site['nights']]
    valid = sum(len(vals) for _,vals in counts)
    total = sum(sum(vals) for _,vals in counts)
    if valid!=site['valid'] or total!=site['total'] or site['expected']!=8*len(counts):
        raise ValueError('보관한 관측 집계와 시간별 자료가 일치하지 않습니다.')
    tables['빛가람동의 밤별 관측'] = [{'시작일':day,'유효 시간':len(vals),'결측 시간':8-len(vals),
                                    '유효시간 평균(µg/m³)':round(sum(vals)/len(vals),3) if vals else None} for day,vals in counts]
    return _row('빛가람동 야간 관측 PM2.5 평균',total/valid,'µg/m³',f'{n(total)} ÷ {valid}',
                '관측 유효시간 평균 · 결측 제외 · 농촌 정책효과와 별도'), site


def build(fields, question):
    from clicomap.assistant.conversation_models import _envelope, _input, _metric

    work = compare(fields)
    inputs, tables, source_ids = [], {}, []
    costs,masses,indoors = _costs(fields,work),_masses(fields,work),_indoor_rows(fields,work['indoor'])
    project = []
    for alt, value in work['project'].items():
        formula = n(fields[alt+'_capex'])
        if alt=='electric' and fields.get('include_wiring'):
            formula += f" + {n(fields['wiring'])}"
        basis = REFERENCE_BASIS['pellet_capex'] if alt=='pellet' and fields.get('pellet_capex_ref') else '입력한 설치 견적의 범위'
        project.append(_row(f'{NAMES[alt]} 가구당 설치비',value,'원',formula,basis))
    retained = []
    if fields.get('retain') and work['retained'] is not None:
        if 'retained_pct' in fields:
            expr = f"{n(work['wood'])} × {n(fields['retained_pct'])}%"
        elif 'retained_kg' in fields:
            expr = n(fields['retained_kg'])
        else:
            expr = ' × '.join(n(fields[key]) for key in ('cold_days','cold_hours','cold_feed'))
        retained.append(_row('가구당 추운 날에 계속 쓰는 장작',work['retained'],'kg',expr,'같은 장작 성상과 난로 효율을 적용한 가정'))
        for alt,full in work['full'].items():
            partial = work['arms'][alt]
            if full['site'] is not None and partial['site'] is not None:
                retained.append(_row(f'{NAMES[alt]} 가구당 현장 감축 감소',full['site']-partial['site'],'kg',
                                     f"{n(full['site'])} − {n(partial['site'])}",'완전 전환의 감축량에서 장작 병행안의 감축량 차감'))
    if work['arms'] and fields.get('focus')!='night':
        tables['같은 난방열의 연료·비용·배출'] = [
            {'범위':note,'대안':NAMES[key],'대체열(kWh/가구)':r['heat'],'펠릿(kg/가구)':r['mass'],'전력(kWh/가구)':r['power'],
             '현장 감축(kg/가구)':r['site'],'전력 공급 배출(kg/가구)':r['grid'],'순감축(kg/가구)':r['net'],
             '변동비 절감(원/가구)':r['savings']} for note,arms in (('입력 전환안',work['arms']),('완전 전환 대조',work['full'])) for key,r in arms.items()]
    if fields.get('joint_experiment') and fields.get('focus')!='night':
        source_ids.extend(('wood_factor','pellet_factor'))
        tables['물질별 현장 직접 배출 · 국내 시험 대용'] = _joint_emissions(work,fields['alternatives'])
    if work['indoor'] and fields.get('focus')!='night':
        z=work['indoor']
        source_ids.append('indoor')
        tables['실내 대입 · 완전혼합 한 공간'] = [
            {'구분': label,'발생과 유입의 합(µg/m³·h)': forcing,'손실률(1/h)':z['loss'],'시간 평균(µg/m³)':z[phase]}
            for label,forcing,phase in zip(('기준','대안'),z['forcing'],('base','alt'),strict=True)]
    obs, site = (None,None)
    if fields.get('observations'):
        obs, site = _observations(tables)
        source_ids.extend(('observations','station'))
    indoor_mass = [r for r in masses if fields.get('indoor_alt') and r['label'].startswith(NAMES[fields['indoor_alt']]) and '현장' in r['label']]
    other_mass = [r for r in masses if r not in indoor_mass]
    order = {'indoor':[indoors[:1],indoor_mass,indoors[1:],other_mass,retained,costs,project],
             'retained':[retained,masses,costs,project,indoors], 'cost':[project,costs,masses,retained,indoors],
             'mass':[masses,retained,costs,project,indoors], 'night':[[obs] if obs else []]}
    rows = [r for group in order[fields.get('focus','cost')] for r in group]
    if obs and fields.get('focus')!='night':
        rows.append(obs)
    if fields.get('focus')!='night' and work['wood'] is not None and 'wood_kg' not in fields:
        rows.append(_row('가구당 기준 장작량 환산',work['wood'],'kg',f"{n(fields['base_hours'])} × {n(fields['feed'])}",'사용시간과 투입량의 사용자 가정'))
    if fields.get('focus')!='night' and work['heat'] is not None:
        rows.append(_row('가구당 기준 유효 난방열',work['heat'],'kWh',f"{n(work['wood'])} × {n(fields['wood_lhv'])} × {n(fields['wood_eta'])}% ÷ 3.6"))
    if fields.get('focus')!='night' and fields.get('wood_lhv_ref'):
        moisture = n(fields['wood_moisture_wet'])
        rows.append(_row('장작 습량 기준 순발열량',fields['wood_lhv'],'MJ/kg',
                         f'{n(WOOD_DRY_LHV)} × (1 − {moisture}%) − {n(WATER_HEAT_PER_PERCENT)} × {moisture}',REFERENCE_BASIS['wood_lhv']))
    if fields.get('focus')!='night' and fields.get('pellet_model_ref'):
        source_ids.append('pellet_capex')
        eta = K2DE['hhv_efficiency_pct']
        using_hhv = 'pellet_hhv' in fields and uses_pellet_model_efficiency(fields)
        inputs.append(_input('K-2DE 정격 난방출력',K2DE['heating_kw'],'kW','공개 등록 · 실제 난방 부하 별도',SOURCES['pellet_capex'][1]))
        inputs.append(_input('K-2DE 총발열량 기준 효율',eta,'%',
                             '공개 등록 시험 · 난방 시나리오 대용' if using_hhv else '공개 등록 시험 · 값 확인용',SOURCES['pellet_capex'][1]))
        if using_hhv and (pellet := work['arms'].get('pellet')) and pellet['heat'] is not None:
            rows.append(_row('가구당 펠릿 연료량 · K-2DE',pellet['mass'],'kg',
                             f"{n(pellet['heat'])} × 3.6 ÷ ({n(fields['pellet_hhv'])} × {n(eta)}%)",'공개 정격 시험 효율과 사용자 연료 총발열량'))
    if rows:
        tables['숫자를 대입한 식'] = [{'항목':r['label'],'대입식':r['expression'],'범위':r['basis']} for r in rows]
    for key,(label,unit) in FIELDS.items():
        if key not in fields or site and fields.get('focus')=='night' and key!='place':
            continue
        basis = '사용자 입력'
        source = '질문·후속 응답'
        if fields.get(key+'_ref'):
            source_ids.append(key)
            basis,source = REFERENCE_BASIS[key], SOURCES[key][1]
        elif key=='electric_cop' and fields.get('resistance'):
            basis = '실내 전기저항 발열의 공급단 환산 가정'
        inputs.append(_input(label,fields[key],unit,basis,source))
    if site:
        inputs.extend(_input(label,value,unit,'빛가람동 시간별 관측 · 온전한 30개 야간 창',SOURCES['observations'][1])
                      for label,value,unit in (('관측 기간',site['window'],''),('유효 시간',site['valid'],'시간'),
                           ('결측 시간',site['expected']-site['valid'],'시간'),('유효 시간농도의 합',site['total'],'µg/m³')))
    if rows and fields.get('focus')=='indoor' and work['indoor']:
        inputs.append(_input('실내 비교 대안',NAMES[fields['indoor_alt']]))
    sources = [dict(title=SOURCES[key][0],url=SOURCES[key][1],**({'sha256':site['source_sha256']} if key=='observations' else {}))
               for key in dict.fromkeys(source_ids)]
    metrics = [_metric(r['label'],r['value'],r['unit'],r['basis']) for r in rows[:3]]
    summary = ' · '.join(f"{r['label']} {n(r['value'])}{r['unit']}" for r in metrics) or METHOD
    if obs:
        summary += f". 빛가람동 관측은 {site['valid']:,}/{site['expected']:,}시간이며, 농촌 마을 정책효과를 구하려면 별도의 현장 자료가 필요합니다."
    limits = list(LIMITS)
    if fields.get('joint_experiment') and fields.get('focus')!='night':
        limits.append('공동 물질 표는 연료별 국내 연소 시험 대용입니다. NO는 원자료의 NO이며 NOx 합계와 구분합니다. 물질을 서로 합산하지 않고 전력공급·2차 생성·농도 변화는 포함하지 않습니다.')
    return _envelope(KIND,'장작난로 전환 · 난방비와 PM2.5',summary,metrics,rows,inputs,
                     dict(work=work,method=METHOD,source_snapshot=dict(sources=sources)),limits,
                     adapter_request=dict(fields=fields,question=question),tables=tables)


def validate_result(result):
    seal = fingerprint({key:value for key,value in result.items() if key!='seal'})
    if seal!=result['seal'] or seal!=build(**result['adapter_request'])['seal']:
        raise ValueError('장작난로 전환에 사용한 입력과 결과가 일치하지 않습니다.')
    return result


def columns(result):
    fields = result['adapter_request']['fields']
    metrics = result['metrics']
    allowed = None
    if fields.get('focus')=='indoor' and result['document']['work']['indoor']:
        allowed = {FIELDS[key][0] for key in (*INDOOR,'place','wood_factor','wood_kg','base_hours','feed','households',
                                             'retained_kg','retained_pct','cold_days','cold_hours','cold_feed')}
        if fields.get('indoor_alt')=='pellet':
            allowed.update(FIELDS[key][0] for key in ('wood_lhv','wood_moisture_wet','wood_eta','pellet_lhv','pellet_eta','pellet_hhv','pellet_factor'))
            allowed.add('K-2DE 총발열량 기준 효율')
        allowed.add('실내 비교 대안')
    groups = {}
    for item in result['inputs']:
        label, value, unit = (item[key] for key in ('label','value','unit'))
        if allowed and label not in allowed:
            continue
        group = ('실내 발생·환기' if '실내' in label or '공통' in label else '비용' if '단가' in label or '설치비' in label or '증설비' in label
                 else '배출계수' if '계수' in label else '관측 범위' if '시간농도' in label or label.startswith(('관측','결측','유효 시간')) else '대상·난방 조건')
        displayed = n(value) if type(value) in (int,float) else value
        tag = ''
        if item['source'].startswith('https://'):
            tag = ' (공개식 추정)' if label==FIELDS['wood_lhv'][0] else ' (공개)'
        groups.setdefault(group,[]).append(f'{label} {displayed}{unit}'+tag)
    applied = [EquationValue(group,' · '.join(values)) for group,values in groups.items()]
    if not metrics:
        return applied or [EquationValue('검토 범위',result['title'])], [EquationValue('수치 계산 보류',METHOD)], [
            EquationValue('확인할 조건','장작 사용량 또는 가동시간·시간당 투입량과 해당 비교에 필요한 추가 조건')]
    return applied, [EquationValue(r['label'],r['expression']) for r in result['rows'][:3]], [
        EquationValue(r['label'],f"{n(r['value'])} {r['unit']}") for r in metrics]
