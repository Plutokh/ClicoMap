"""Compute normalized exhaust mass and replay a separate public case."""
from math import isfinite

from clicomap.data_access import poultry_ventilation as case
from clicomap.planning.documents import fingerprint


KIND = 'exhaust_balance'
RELATIVE = '전후 배출 계산'
PUBLISHED = '공개 계절별 농도·배출계수'
VENTILATION = '공개 환기량 원표'
METHOD = ('시간당 순배출 = 같은 기준의 (배기 농도 − 입기 농도) × 환기량. '
          '여러 급기·배기 경로는 배기의 농도×유량 합계에서 급기의 합계를 뺍니다. '
          '기간 총량은 시간 구간마다 배출률×시간을 더합니다.')
SOURCE = dict(title='Kim 외 · 평창 산란계사 계절별 조사 · 표 1~3',url=case.SOURCE)
CASE_LIMITS = [
    '평창의 터널식 무창 산란계사 한 곳에서 계절별로 얻은 공표값입니다. 계절 비교에는 온도와 사육 조건 등 다른 변화도 포함됩니다.',
    '농도는 연구진의 공표 관측이고, 배출계수는 연구진의 산정값입니다. 계절별 계수는 연율이며 각 계절에 실제 배출한 총 kg을 뜻하지 않습니다.',
    '시각별 입기·배기 농도, 유량 및 유효 가동 자료를 확보하지 못했습니다. 각 계절의 평균 농도와 일부 유량만 곱해 원래의 배출계수를 재산정하지 않습니다.',
    '여름 첫 환기량 칸의 원문 표기는 121.600입니다. 환기량 원표는 참고로 표시하고 시나리오 계산에는 사용하지 않습니다.',
]
RELATIVE_LIMITS = [
    '기준 배출률이 양수이고 농도는 입기 농도를 반영한 순농도라는 조건으로 비교합니다. 배경 농도를 무시하려면 현장 확인이 필요합니다.',
    '농도·환기량·시간 비율은 질문에서 지정한 조건입니다. 필터나 덕트의 실제 제거 효과, 다른 배기구로 이동한 양, 주변 농도는 현장 자료가 필요합니다.',
]


def _metric(label,value,unit,basis):
    return dict(label=label,value=value,unit=unit,basis=basis)


def _input(label,value,unit,basis,source):
    return dict(label=label,value=value,unit=unit,basis=basis,source=source)


def _case_tables(species):
    index = case.SPECIES.index(species)
    rows, ventilation = [], []
    for season,(period,concentrations,factors,flows) in case.SEASONS.items():
        rows.append({'계절':season,'공표 기간':period,'농도':concentrations[index],
                     '농도 단위':case.CONCENTRATION_UNITS[index],'배출계수':factors[index],'계수 단위':case.FACTOR_UNIT})
        ventilation.append({'계절':season,'첫째(cfm)':flows[0],'둘째(cfm)':flows[1],'셋째(cfm)':flows[2]})
    return {PUBLISHED:rows,VENTILATION:ventilation}


def _ratio(fields,key):
    value = fields.get(key)
    if value is not None and (type(value) not in (int,float) or not isfinite(value) or not (value==0 or 1e-8<=value<=100)):
        raise ValueError('전후 비율은 기준의 0~100배 범위에서 확인합니다.')
    return value


def _zero_rows(concentration,flow,duration):
    rate = 0. if 0 in (concentration,flow) else None if None in (concentration,flow) else round(concentration*flow*100,8)
    values = [('시간당 배출률',rate,'순농도 배수 × 환기량 배수')]
    if duration is not None:
        total = 0. if duration==0 else None if rate is None else round(rate*duration,8)
        values.append(('기간 총배출량',total,'시간당 배출률 배수 × 가동시간 배수'))
    available = [(label,value,formula) for label,value,formula in values if value is not None]
    summary = ' · '.join(f'{label} 기준 대비 {value:.4g}%' for label,value,_ in available)+'입니다.'
    if rate is None:
        summary += ' 가동 중 시간당 배출률을 비교하려면 환기량과 순농도가 필요합니다.'
    elif duration is None:
        summary += ' 가동시간이 주어지면 기간 총량도 계산할 수 있습니다.'
    return summary, available


def _relative(fields):
    concentration = _ratio(fields,'concentration_ratio')
    flow = _ratio(fields,'flow_ratio')
    duration = _ratio(fields,'duration_ratio')
    rows, inputs, metrics = [], [], []
    for key,label,value in (('flow_ratio','환기량',flow),('concentration_ratio','순농도',concentration),('duration_ratio','가동시간',duration)):
        if value is not None:
            percent=round(value*100,8)
            inputs.append(_input(label,percent,'%','사용자 시나리오 · 기준 100%','질문·후속 입력'))
            rows.append({'단계':label,'기준 대비 (%)':percent,'계산 역할':'동일 단위에서 대안 ÷ 기준'})
    if fields.get('zero_cases_v2') and 0 in (concentration,flow,duration):
        summary, available = _zero_rows(concentration,flow,duration)
        for label,value,formula in available:
            metrics.append(_metric(label,value,'기준 대비 %',formula))
            rows.append({'단계':label,'기준 대비 (%)':value,'계산 역할':formula})
        return summary,metrics,inputs,{RELATIVE:rows}
    multiplier = (None if flow is None else flow*(1 if duration is None else duration))
    endpoint = '시간당 배출률' if duration is None else '기간 총배출량'
    if multiplier is None:
        summary = '순농도가 낮아져도 환기량 증가 폭이 더 크면 배출률은 늘 수 있습니다. '
        summary += '기준 대비 환기량을 알려주면 배출이 같아지는 농도와 가동시간의 조건을 비교할 수 있습니다.'
    elif multiplier == 0:
        summary = f'입력한 시나리오에서 {endpoint}은 0입니다. 환기량 또는 가동시간에 0을 입력했습니다.'
        metrics.append(_metric(endpoint,0.,'기준 대비 %','환기량 또는 가동시간 0'))
        rows.append({'단계':endpoint,'기준 대비 (%)':0.,'계산 역할':'환기량 또는 가동시간 0'})
    else:
        threshold = 100/multiplier
        metrics.append(_metric('배출이 같아지는 순농도',round(threshold,8),'기준 대비 %','100 ÷ 환기량 배수 ÷ 가동시간 배수'))
        summary = f'{endpoint}은 순농도가 기준의 {threshold:.4g}%보다 높으면 늘고, 낮으면 줄어듭니다.'
        rows.append({'단계':'배출이 같아지는 순농도','기준 대비 (%)':round(threshold,8),
                     '계산 역할':'100 ÷ 환기량 배수' + (' ÷ 가동시간 배수' if duration is not None else '')})
    if concentration is not None and flow is not None:
        rate = round(concentration*flow*100,8)
        metrics.append(_metric('시간당 배출률',rate,'기준 대비 %','순농도 배수 × 환기량 배수'))
        rows.append({'단계':'시간당 배출률','기준 대비 (%)':rate,'계산 역할':'순농도 배수 × 환기량 배수'})
        summary += f' 입력한 순농도로 계산한 시간당 배출률은 기준의 {rate:.4g}%입니다.'
        if duration is not None and multiplier != 0:
            total = round(rate*duration,8)
            metrics.append(_metric('기간 총배출량',total,'기준 대비 %','시간당 배출률 배수 × 가동시간 배수'))
            rows.append({'단계':'기간 총배출량','기준 대비 (%)':total,'계산 역할':'시간당 배출률 배수 × 가동시간 배수'})
            change = round(total-100,8)
            direction = '같습니다' if change==0 else f'{abs(change):.4g}% {"증가" if change>0 else "감소"}합니다'
            summary += f' 기간 총배출량은 기준의 {total:.4g}%로, {direction}.'
    if duration is None:
        summary += ' 가동시간이 달라지면 기간 총량을 비교할 때 시간 비율도 곱합니다.'
    return summary,metrics,inputs,{RELATIVE:rows}


def _published(fields):
    species = fields.get('pollutant','PM10')
    first,last = fields.get('from_season','겨울'),fields.get('to_season','여름')
    index = case.SPECIES.index(species)
    _, start_concentration,start_factor,_ = case.SEASONS[first]
    _, end_concentration,end_factor,_ = case.SEASONS[last]
    unit = case.CONCENTRATION_UNITS[index]
    concentration_change = (end_concentration[index]/start_concentration[index]-1)*100
    factor_change = (end_factor[index]/start_factor[index]-1)*100
    summary = (f'평창 산란계사 {first}→{last}의 {species} 공표 농도는 {start_concentration[index]:g} → '
               f'{end_concentration[index]:g} {unit} ({concentration_change:+.1f}%)입니다. 연구진이 산정한 배출계수는 '
               f'{start_factor[index]:g} → {end_factor[index]:g} {case.FACTOR_UNIT} ({factor_change:+.1f}%)입니다.')
    metrics = [_metric('공표 농도 변화',round(concentration_change,2),'%','공표 관측 · 계절 비교'),
               _metric('공표 배출계수 변화',round(factor_change,2),'%','연구진 산정값 · 계절 비교')]
    inputs = [_input('관측 시설',case.TITLE,'','단일 관측 시설','연구 방법'),
              _input('사육 규모',case.HEADS,'마리','연구 시설 조건','연구 방법'),
              _input('비교',f'{first} → {last} / {species}','','공표 계절 집계','표 2·3')]
    return summary,metrics,inputs,_case_tables(species)


def build(fields,question):
    mode = fields['mode']
    if mode not in ('relative','published') or fields.get('pollutant','PM10') not in case.SPECIES:
        raise ValueError('비교할 계산과 물질을 확인해 주세요.')
    published = mode=='published'
    summary,metrics,inputs,tables = (_published if published else _relative)(fields)
    if not published and fields.get('poultry'):
        tables.update(_case_tables(fields.get('pollutant','PM10')))
    sources = [SOURCE] if published or fields.get('poultry') else []
    result = dict(kind=KIND,title='평창 산란계사 · 계절별 배출 관측' if published else '배기 농도·환기량·가동시간',
                  summary=summary,metrics=metrics,inputs=inputs,rows=[],tables=tables,
                  document=dict(mode=mode,method=METHOD,source_snapshot={'sources':sources},
                                reference_region=case.REGION if published else None,
                                doi=case.DOI if sources else None),
                  limitations=[*([] if published else RELATIVE_LIMITS),*(CASE_LIMITS if sources else [])],
                  adapter_request=dict(fields=fields.copy(),question=question))
    result['seal']=fingerprint(result)
    return result


def validate_result(result):
    request=result['adapter_request']
    if build(request['fields'],request['question'])!=result:
        raise ValueError('농도·환기량 비교의 계산 또는 공표 자료와 일치하지 않습니다.')
