"""Reproducible model, sources and display rows for a coating process scenario."""

from copy import deepcopy
import re

from clicomap.planning.coating_references import applied
from clicomap.planning.coating_oxidizer import FUEL_SPECIES, SCENARIOS, compare
from clicomap.planning.documents import fingerprint


KIND = 'coating_oxidizer'
METHOD = ('같은 기준 생산량의 방지 전 VOC에 생산량 변화와 제어 효율을 적용합니다. '
          '첫해 순차 도입은 월 생산량이 일정하다는 가정 아래 단계별 연간값을 기간 비율로 합산합니다. '
          '건조 가스와 산화장치의 추가 보조가스는 대안별 계량 경계에서 따로 비교합니다.')
SOURCES = (
    ('US EPA · 표면 도장 공정 배출량 산정', 'https://nepis.epa.gov/Exe/ZyPURL.cgi?Dockey=P101GJ20.txt'),
    ('US EPA · 열산화장치 성능 확인', 'https://www.epa.gov/air-emissions-monitoring-knowledge-base/monitoring-control-technique-thermal-oxidizer'),
)

_FUEL_QUESTION = re.compile(r'건조|보조\s*(?:가스|연료)|연료|연소|배출계수|CO[2₂]|NOx|\bCO\b|(?<!폐)가스(?!\s*산화)', re.I)


def focus_for(result):
    request=result['adapter_request']
    for statement in reversed(request['question'].splitlines()):
        if request['fields'].get('fuel_requested') and _FUEL_QUESTION.search(statement):
            return 'fuel'
        if re.search(r'제품\s*당|원단위|생산량',statement):
            return 'intensity'
        if re.search(r'성분\s*자료|도료만.{0,30}(?:개월|생산\s*비중)|도료를\s*먼저|순차\s*도입',statement):
            return 'voc'
    return 'voc'


def shown(value):
    return f'{value:,.6f}'.rstrip('0').rstrip('.') if value is not None else '입력 필요'


def build(fields, question):
    from clicomap.assistant.coating_oxidizer_intake import LABELS

    work = compare(fields)
    assumptions = applied(fields)
    available = {row['key']: row for row in work}
    rows, metrics, fuel_rows, factors = [], [], [], []

    def metric(label, value, unit, basis):
        if value is not None:
            metrics.append(dict(label=label, value=value, unit=unit, basis=basis))

    for row in work:
        label = SCENARIOS[row['key']]
        rows.append({'대안': label, '공정 VOC 배출(kg/첫해)': row['voc_kg'], '기존 대비 감축(kg/첫해)': row['reduction_kg'],
                     '평가 생산량(개/첫해)': row['units'], '제품당 VOC(g/개)': row['grams_per_unit']})
        metric(label+' 공정 VOC', row['voc_kg'], 'kg/첫해', '입력 경계의 조건부 배출 질량')
        fuel_rows.append({'대안': label, '건조 가스(m³/첫해)': row['dryer_gas_m3'], '신설 장치 추가가스(m³/첫해)': row['oxidizer_gas_m3'],
                          '건조 가스 변화(m³/첫해)': row['dryer_delta_m3'], '검토 범위 가스 변화(m³/첫해)': row['net_gas_delta_m3']})
        if row['key'] in ('oxidizer','both','phased'):
            for name in FUEL_SPECIES:
                amounts = row['emissions'][name]
                if any(value is not None for value in amounts.values()):
                    factors.append({'대안': label, '물질': name, '산화장치 보조연료 배출(kg/첫해)': amounts['oxidizer'],
                                    '건조 가스 배출 변화(kg/첫해)': amounts['dryer_delta'], '비교 범위 순변화(kg/첫해)': amounts['combined_delta']})

    standalone = fields.get('oxidizer_only')
    target_key = 'oxidizer' if standalone else 'both'
    target_label = SCENARIOS[target_key]
    baseline, target = available['existing'], available[target_key]
    scope = ('성분자료가 있는 입력 범위' if fields.get('scope_requested') or 'coverage_pct' in fields else '입력한 도장 공정 범위')
    summary = scope+'의 첫해 비교입니다.'
    if target['voc_kg'] is not None:
        summary += f" {target_label} 시 공정 VOC는 {shown(target['voc_kg'])}kg입니다."
        if target['reduction_kg'] is not None:
            summary += f" 기준 대비 {shown(target['reduction_kg'])}kg 줄어듭니다." if target['reduction_kg'] >= 0 else f" 기준 대비 {shown(-target['reduction_kg'])}kg 늘어납니다."
    if (phased := available.get('phased')) and phased['voc_kg'] is not None:
        summary += f" 도료를 먼저 바꾸는 안의 첫해 VOC는 {shown(phased['voc_kg'])}kg입니다."
        if 'phase_output_share_pct' in fields:
            summary += f" 도료만 쓰는 기간에 연간 생산의 {shown(fields['phase_output_share_pct'])}%를 배정했습니다."
    if fields.get('intensity_requested') and None not in (baseline['grams_per_unit'], target['grams_per_unit']):
        summary += f" 제품당 배출은 기준 {shown(baseline['grams_per_unit'])}g에서 {target_label} {shown(target['grams_per_unit'])}g입니다."
    if target['oxidizer_gas_m3'] is not None:
        summary += f" {target_label}의 산화장치 추가가스는 {shown(target['oxidizer_gas_m3'])}m³입니다."
        if target['dryer_delta_m3'] is not None:
            summary += f" 건조 가스 변화는 {shown(target['dryer_delta_m3'])}m³입니다."
        elif standalone:
            summary += ' 공장 전체 가스 변화에는 건조 공정의 전후 계량이 더 필요합니다.'
    if fields.get('intensity_requested'):
        metric(target_label+' 제품당 VOC', target['grams_per_unit'], 'g/개', '입력 생산량으로 나눈 공정 배출')
    if fields.get('fuel_requested'):
        metric(target_label+' 산화장치 추가가스', target['oxidizer_gas_m3'], 'm³/첫해', '사용자 입력 · 현장 미검증')
        metric(target_label+' 건조 가스 변화', target['dryer_delta_m3'], 'm³/첫해', '사용자 입력의 대안−기준')
        for name in FUEL_SPECIES:
            if standalone:
                metric(f'{target_label} 보조가스 {name} 배출', target['emissions'][name]['oxidizer'],
                       'kg/첫해', '새 장치의 연료 계량과 배출계수 적용')
            metric(target_label+' 연료 '+name+' 순변화', target['emissions'][name]['combined_delta'],
                   'kg/첫해', '공정별 계량과 배출계수 적용')
        if (co2 := target['emissions']['CO2']['oxidizer']) is not None:
            summary += f' 보조연료에서 CO₂ {shown(co2)}kg이 추가로 배출됩니다.'
            if (net := target['emissions']['CO2']['combined_delta']) is not None:
                sign = '증가' if net > 0 else '감소' if net < 0 else '변화 없음'
                summary += (f' 건조 변화까지 포함하면 CO₂가 {shown(abs(net))}kg {sign}합니다.' if net
                            else ' 건조 변화까지 포함하면 CO₂의 순변화는 0kg입니다.')
        if standalone:
            pollutants = [f"{name} {shown(mass)}kg" for name in ('NOx','CO')
                          if (mass:=target['emissions'][name]['oxidizer']) is not None]
            if pollutants:
                summary += ' 보조연료 배출량은 '+' · '.join(pollutants)+'입니다.'
    if 'coverage_pct' in fields:
        summary += f" 성분자료 포함 생산 비중은 {shown(fields['coverage_pct'])}%입니다. 자료 범위 밖 배출은 별도 산정이 필요합니다."
    if assumptions:
        values = ', '.join(f'{LABELS[key][0]} {ref.percent}%' for key, ref in assumptions.items())
        summary += f' 공개자료를 참고해 가정한 값은 {values}입니다.'

    inputs = [dict(label='대상 지역', value=fields['region_name'], unit='', basis='질문에서 지정', source='질문')] if fields.get('region_name') else []
    inputs.extend(dict(label=label, value=fields[key], unit=unit, basis='사용자 입력 · 현장 미검증', source='질문과 후속 답변')
                  for key, (label, unit) in LABELS.items() if key in fields and type(fields[key]) is not bool)
    inputs.extend(dict(label=LABELS[key][0], value=ref.percent, unit='%', basis='공개 기술자료 · 조건부 참고값', source=ref.url)
                  for key, ref in assumptions.items())
    method=METHOD if 'phase_output_share_pct' not in fields else (
        '단계별 VOC는 도료만 적용하는 기간의 사용자 생산 비중으로 합산합니다. 가스는 각 공정의 연간 환산 계량을 개월 수로 배분합니다.')
    doc = dict(version='coating-oxidizer-v1', method=method, rows=work,
               source_snapshot={'sources': [dict(title=title, url=url) for title,url in SOURCES]})
    if assumptions:
        doc['source_snapshot']['sources'].extend(dict(title=ref.title, url=ref.url) for ref in dict.fromkeys(assumptions.values()))
    tables = {'도입 대안의 첫해 VOC': rows, '공정별 연료와 변화': fuel_rows}
    if factors:
        tables['연료 배출의 물질별 변화'] = factors
    limits = ['기존 공정은 신설 산화장치가 없습니다. 도료만 바꿀 때 기존 방지효과는 별도 입력이 없으면 기준의 전체 저감률을 적용합니다.',
              '신설 장치는 기존 처리를 대체하는 시나리오입니다. 새 장치 처리율은 포집률 × 산화효율 × 생산 중 가동률이며, 신설 적용 대안에 같은 장치 성능을 가정합니다.',
              '기준 생산량이 늘어나는 경우 VOC 원단위가 일정하다고 가정합니다. 가스는 대안별 입력량을 쓰며 생산량에 따라 자동 환산하지 않습니다.',
              '건조 변화와 신설 장치 추가가스가 모두 확보된 경우에만 연료 총변화를 계산합니다. 각 계수는 해당 공정·연료·계량 조건을 적용해야 합니다.',
              '자료가 있는 도료의 결과는 공장 전체로 확대하지 않습니다. 서로 다른 물질의 배출량은 개별 제시합니다.']
    limits.extend(ref.scope for ref in dict.fromkeys(assumptions.values()))
    if 'phase_output_share_pct' in fields:
        limits.append('도료만 적용하는 기간의 생산 비중은 VOC에 씁니다. 같은 비중을 연료 계량에 곱하지 않습니다.')
    title = '도장 산화장치 설치의 첫해 비교' if standalone else '도료 전환과 산화장치의 첫해 비교'
    result = dict(kind=KIND, title=title, summary=summary, metrics=metrics, inputs=inputs,
                  tables=tables, rows=[], limitations=limits, document=doc,
                  adapter_request=dict(fields=deepcopy(fields), question=question))
    result['seal'] = fingerprint(result)
    return result


def validate_result(result):
    request = result['adapter_request']
    if build(request['fields'], request['question']) != result:
        raise ValueError('도장 공정의 입력과 계산 기록이 일치하지 않습니다.')
