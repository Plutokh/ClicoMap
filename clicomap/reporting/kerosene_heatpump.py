"""Report the provenance and numeric steps of a kerosene heat conversion."""

import json
from pathlib import Path

from clicomap.assistant.conversation_models import _envelope, _input, _metric
from clicomap.planning.documents import fingerprint
from clicomap.planning.kerosene_heatpump import (
    FIELDS, HEATING_NOX, HEATING_VALUE, INVENTORY, KIND, REFERENCE, SEGMENTS, dispatch, fuel_inventory,
)
from .shore_cost_boundary import format_value as n
from .worked_model import EquationValue


ROOT = Path(__file__).resolve().parents[2] / 'data/kerosene_heatpump/2026-11-22'
FUEL = dict(title='에너지법 시행규칙 별표 · 등유의 총·순발열량',
            url='https://www.law.go.kr/LSW/flDownload.do?bylClsCd=110201&flSeq=156772313')
OIL_NOX = dict(title='대기환경보전법 시행규칙 별표 10 · 실내등유 난방시설',
               url='https://www.law.go.kr/LSW/flDownload.do?flSeq=171402911')
PUMP = dict(title='LG 폴란드 Therma V R32 Split · HU091MR U44 + HN091MR NK5 (Hydro Box), 11쪽',
            url='https://www.lg.com/content/dam/channel/wcms/pl/business/download/airsolution/LG-ThermaV-R32_Split_Pompy-ciepla-23_20240321_222937495_.pdf#page=11')
OIL_PRICE = dict(title='한국석유공사 오피넷 · 실내등유 C004 가격 조회', url='https://www.opinet.co.kr/user/custapi/openApiInfoDtl.do?apiId=7')
POWER_PRICE = dict(title='한국전력 · 주택용 전기요금표', url='https://home.kepco.co.kr/kepco/front/html/CY/E/E/CYEEHP00101.html')
BASIS = {'lhv': '저위발열량 기준', 'hhv': '고위발열량 기준'}
METHOD = {
    'dispatch': '시간대별 난방부하를 히트펌프와 보조 보일러에 배분하고, 같은 난방열을 공급하는 등유 기준안과 비교합니다.',
    'inventory': '같은 달의 구매량과 재고 차이에서 난방 외 연료를 빼고, 발열량과 보일러 효율을 적용합니다.',
}
LIMITS = {
    'dispatch': ['한파 관측 일수는 외기 맥락입니다. 구간별 난방시간·평균 부하·효율은 별도 조건입니다.',
                 '가구 비용은 난방 변동비입니다. 설치·기본요금·누진 구간 및 개별 청구서는 실제 조건을 별도로 확인해야 합니다.',
                 '배출량 비교는 같은 물질의 현장 연소와 소비단 전력 공급 범위입니다. 지역 대기농도와 건강편익은 별도 모의가 필요합니다.'],
    'inventory': ['구매량과 재고는 같은 정산 월과 탱크 기준으로 입력합니다. 현장 보일러 효율은 사용자 조건입니다.'],
}
EXTRA = {'annual_confirmed': '한파와 일반 난방시간의 연간 집계 범위',
         'grid': '연도별·같은 물질의 소비단 전력 배출계수'}


def field_label(key):
    return EXTRA.get(key) or FIELDS[key][0]


def _row(label, value, unit, expression, basis='확정 조건의 계산'):
    return dict(label=label, value=value, unit=unit, basis=basis,
                expression=f'{expression} ≈ {n(value)} {unit}')


def _inventory_rows(fields, work):
    if not (value := work['inventory']):
        return []
    purchase, opening, closing, nonheat = (n(fields[key]) for key in INVENTORY[:4])
    return [_row('정산 월 등유 난방 사용량', value['litres'], 'L', f'{purchase} + {opening} − {closing} − {nonheat}'),
            _row('정산 월 유효 난방열', value['heat'], 'kWh',
                 f"{n(value['litres'])} × {HEATING_VALUE[fields['basis']]} ÷ 3.6 × {n(fields['eta'])}%")]


def _dispatch_rows(fields, work):
    title = '연간' if work['annual'] else '한파 구간'
    runs = tuple(work['segments'].values())
    if not (fuel := work['fuel']):
        if work.get('issue'):
            return [_row(f'{title} {label} 미충족 난방열', sum(row[key] for row in runs), 'kWh',
                         ' + '.join(n(row[key]) for row in runs))
                    for key, label in (('base_unmet','기준안'), ('unmet','전환안'))]
        return []
    if cost := work['cost']:
        cost_rows = [_row(f'{title} 가구 난방 변동비 감소', cost['base']-cost['hybrid'], '원',
                          f"{n(fuel['saved'])} × {n(fields['oil_price'])} − {n(fuel['electricity'])} × {n(fields['power_price'])}")]
    else:
        cost_rows = []
    pollutant = fields.get('pollutant')
    emissions = work['emissions']
    if fields.get('want_power') or fields.get('want_cost') and len(emissions) == 1:
        cost_rows.extend(_row(f'{year}년 전력 공급 {pollutant} 추가 배출', values['power'], 'kg',
                              f"{n(fuel['electricity'])} × {n(fields['grid'][year])} ÷ 1,000")
                         for year, values in emissions.items())
    reduction_rows = [_row(f'{year}년 계수 {title} {pollutant} 순감축', values['reduction'], 'kg',
                           f"({n(fuel['saved'])} × {n(fields['oil_factor'])} − {n(fuel['electricity'])} × {n(fields['grid'][year])}) ÷ 1,000")
                      for year, values in emissions.items()]
    if cost_rows or reduction_rows:
        return [*cost_rows, *reduction_rows]
    hv = HEATING_VALUE[fields['basis']]
    hp_heat = sum(row['hp'] for row in runs)
    electricity_terms = ' + '.join(f"{n(row['hp'])} ÷ {n(row['cop'])}" for row in runs)
    rows = [_row(f'{title} 등유 절감', fuel['saved'], 'L', f"{n(hp_heat)} ÷ ({hv} ÷ 3.6 × {n(fields['eta'])}%)"),
            _row(f'{title} 추가 전력', fuel['electricity'], 'kWh', f"{electricity_terms} + {n(fields['aux'])}")]
    if work.get('threshold') is not None:
        rows.append(_row(f'{pollutant} 순감축이 0인 소비단 전력 배출계수', work['threshold'], 'g/kWh',
                         f"{n(fuel['saved'])} × {n(fields['oil_factor'])} ÷ {n(fuel['electricity'])}"))
    return rows


def _source_context(fields, tables):
    if fields.get('place') != '강원특별자치도 춘천시':
        return []
    weather = json.loads((ROOT / 'chuncheon-101.json').read_text(encoding='utf-8'))
    tables['춘천 관측 · 일평균기온 −10℃ 이하'] = [
        {'연도': year, '관측일': row['present'], '결측일': row['missing'], '해당 일수': len(row['days']),
         '해당 날짜': ', '.join(row['days'])} for year, row in weather.items()]
    return [dict(title=f'기상청 춘천 101 · {year}년 일평균기온',
                 url=row['url'], sha256=row['sha256']) for year, row in weather.items()]


def _modeled_inputs(fields, mode, work):
    used = ('place', 'month', *INVENTORY) if mode == 'inventory' else tuple(key for key in FIELDS if
            key not in ('month', *INVENTORY[:4]) and (not key.startswith('regular_') or fields.get('annual')))
    inputs = []
    for key in used:
        if key not in fields:
            continue
        label, unit = FIELDS[key]
        value = fields[key]
        if key == 'grid':
            inputs.extend(_input(f'{year}년 소비단 전력 {fields["pollutant"]} 배출계수', factor, unit,
                                 '사용자 입력 · 연도별 조건') for year, factor in sorted(value.items()))
        elif key == 'oil_factor' and fields.get('oil_reference'):
            inputs.append(_input('등유 NOx 배출계수', HEATING_NOX, unit, '국내 공표 계수 대용 · 실내등유 난방시설, 황 0.001%', OIL_NOX['url']))
        else:
            show = BASIS[value] if key == 'basis' else ('가동' if value else '미가동') if key in ('backup','regular_backup') else value
            inputs.append(_input(label, show, unit, '사용자 입력'))
    if 'basis' in fields:
        inputs.append(_input('등유의 '+BASIS[fields['basis']].replace(' 기준',''), HEATING_VALUE[fields['basis']],
                             'MJ/L', '국내 공표 환산계수 · 보일러 효율과 같은 발열량 기준', FUEL['url']))
    for slot, row in work.get('performance', {}).items():
        for suffix, value in (('kw', row['kw']), ('cop', row['cop'])):
            label, unit = FIELDS[f'{slot}_{suffix}']
            inputs = [item for item in inputs if item['label'] != label]
            basis = '해외 제품 자료 대용 · 출수 35℃, 외기 구간 내 보간' if slot == 'cold' else '해외 제품 자료 대용 · 외기 7℃, 출수 35℃'
            inputs.append(_input(label, value, unit, basis, PUMP['url']))
    return inputs


def build(fields, question):
    mode = fields['mode']
    inventory = mode == 'inventory'
    work = fuel_inventory(fields) if inventory else dispatch(fields)
    outputs = _inventory_rows(fields, work) if inventory else _dispatch_rows(fields, work)
    inputs = _modeled_inputs(fields, mode, work)
    tables = {}
    sources = [FUEL, *_source_context(fields, tables)]
    if not inventory:
        if any(fields.get(slot+'_reference') for slot in SEGMENTS):
            sources.append(PUMP)
            tables['해외 제조사 성능표 · 출수 35℃'] = [
                {'외기(℃)': t, '난방출력(kW)': kw, 'COP': cop} for points in REFERENCE.values() for t, kw, cop in points]
        if fields.get('oil_reference'):
            sources.append(OIL_NOX)
        if fields.get('want_cost'):
            sources.extend((OIL_PRICE, POWER_PRICE))
        if work['segments']:
            tables['시간대별 열·전력 수지'] = [dict(zip(
                ('구간', '난방시간(h)', '평균 부하(kW)', '가용 출력(kW)', 'COP', '요구열(kWh)', '히트펌프(kWh)',
                 '보조 등유(kWh)', '미충족(kWh)', '기준안 미충족(kWh)', '히트펌프 전력(kWh)'),
                (SEGMENTS[slot], *(row[key] for key in ('hours','load','kw','cop','heat','hp','backup','unmet','base_unmet','electricity')))))
                for slot, row in work['segments'].items()]
        if work['fuel']:
            fuel, cost = work['fuel'], work['cost'] or {}
            tables['가구 난방 변동비와 에너지'] = [
                {'구분': label, '등유(L)': fuel[key], '추가 전력(kWh)': power, **({'변동비(원)': cost[key]} if cost else {})}
                for label, key, power in (('등유 기준안', 'base', 0), ('전환안', 'hybrid', fuel['electricity']))]
        if work['emissions']:
            tables['연도별 현장 회피량과 전력 공급 배출'] = [
                {'계수 연도': year, '물질': fields['pollutant'], '등유 연소 회피(kg)': row['avoided'],
                 '전력 공급 추가(kg)': row['power'], '순감축(kg)': row['reduction']} for year, row in work['emissions'].items()]
    if outputs:
        tables['숫자를 대입한 식'] = [{'지표': row['label'], '대입식': row['expression']} for row in outputs]
    if work['missing']:
        tables['확인할 입력'] = [{'항목': field_label(key)} for key in work['missing']]
    summary = ' · '.join(f"{row['label']} {n(row['value'])}{row['unit']}" for row in outputs[:3])
    title = '월 등유 구매·재고와 유효 난방열' if inventory else '등유 난방 → 공기열 히트펌프'
    return _envelope(KIND, title, summary or METHOD[mode],
                     [_metric(row['label'],row['value'],row['unit'],row['basis']) for row in outputs], outputs, inputs,
                     dict(mode=mode,method=METHOD[mode],work=work,source_snapshot=dict(sources=sources)), LIMITS[mode],
                     adapter_request=dict(fields=fields,question=question),tables=tables)


def validate_result(result):
    request = result['adapter_request']
    actual = fingerprint({key: value for key, value in result.items() if key != 'seal'})
    if actual != result['seal'] or actual != build(request['fields'], request['question'])['seal']:
        raise ValueError('등유·히트펌프 계산의 입력 또는 수치가 저장값과 일치하지 않습니다.')


def columns(result):
    groups = {}
    for row in result['inputs']:
        label, value, unit = (row[key] for key in ('label','value','unit'))
        group = ('월 정산' if label.startswith(('월','난방 외')) else '열·운전' if label.startswith(('한파','일반','보조','추가 보조'))
                 else '단가·배출계수' if any(word in label for word in ('단가','배출계수')) else '지역·열 환산')
        ref = ' (공개)' if row['source'].startswith('https://') else ''
        shown = n(value) if type(value) in (int,float) else str(value)
        groups.setdefault(group,[]).append(f'{label} {shown}{unit}{ref}')
    applied = [EquationValue(group,' · '.join(values)) for group, values in groups.items()]
    result_rows = result['rows'][:3]
    if not result_rows:
        work = result['document']['work']
        return applied or [EquationValue('평가 범위',result['title'])], [EquationValue('수치 계산 보류',result['document']['method'])], [
            EquationValue('확인할 입력', work.get('issue') or ' · '.join(field_label(key) for key in work['missing'][:3]))]
    return applied, [EquationValue(row['label'], row['expression']) for row in result_rows], [
        EquationValue(row['label'], f"{n(row['value'])} {row['unit']}") for row in result_rows]
