"""Expose the inputs, monthly subtraction and scope of a coal dispatch comparison."""

from clicomap.planning.power_dispatch import SPECIES, compare, input_specs, month_label, months

from .shore_cost_boundary import format_value as n
from .worked_model import EquationValue


TITLE = '석탄발전 감발의 월별 굴뚝 배출 비교'
KOMIPO = dict(title='한국중부발전 호기별 월평균 굴뚝 농도',url='https://www.data.go.kr/data/15082977/fileData.do',
              locator='발전설비·호기·배출년월별 NOx·SOx 평균농도(ppm), 먼지 평균농도(mg/㎥)')
LIMITS = [
    '사용자가 제공한 같은 사업장·호기·월의 기준 및 감발 시나리오 배출 질량을 비교합니다. 감발률은 감축률로 환산하지 않습니다.',
    '다른 발전소의 대체발전, 대기농도, 건강영향은 이 계산의 범위 밖입니다.',
    '실제 관측과 정책 효과를 검증하려면 같은 시간대의 발전·배가스 자료와 비교 기준이 필요합니다. 선정 월의 차이를 다른 해로 확대하지 않습니다.',
]


def _pending(fields):
    selected = months(fields)
    scope = {'dispatch_site':'대상 발전소', 'dispatch_unit':'대상 호기 또는 전체 호기', 'dispatch_months':'시행 월'}
    known = {**fields,'dispatch_months':selected}
    keys = tuple(key for key in scope if not known.get(key))
    if keys:
        return keys, '비교할 '+', '.join(scope[key] for key in keys)+'를 알려주세요.'
    missing = [(key,label) for key,label in input_specs(fields) if key not in fields]
    if missing:
        keys,labels = zip(*missing)
        scope = ' · '.join(labels[:4])
        if len(labels)>4:
            scope += f' 외 {len(labels)-4}개'
        return keys, f'아직 없는 {scope}의 월 배출량을 kg으로 알려주세요. 이미 입력한 값은 적용합니다.'
    if not fields.get('dispatch_basis'):
        return ('dispatch_basis',), '기준과 감발 적용값이 모두 같은 발전소·호기와 월의 전체 굴뚝 배출량인가요?'
    return (),''


def build(fields,question):
    from clicomap.assistant.conversation_models import _envelope, _input, _metric

    selected = months(fields)
    species = fields.get('dispatch_species',SPECIES)
    rows,rankings = compare(fields)
    keys,prompt = _pending(fields)
    inputs = [_input(label,fields[key]) for key,label in (('region','검토 지역'),('dispatch_site','대상 발전소'),('dispatch_unit','대상 호기'))
              if key in fields]
    if selected:
        assumed = 'dispatch_months' not in fields
        inputs.append(_input('감발 시행 월',month_label(selected),basis='계절 범위 가정' if assumed else '사용자 입력',
                             source='겨울 기본 범위 · 12월부터 2월' if assumed else '질문·후속 응답'))
    inputs.append(_input('비교 물질','·'.join(species),basis='사용자 입력' if 'dispatch_species' in fields else '비교 기본값'))
    if 'dispatch_year' in fields:
        inputs.append(_input('평가 연도',fields['dispatch_year'],'년'))
    if fields.get('dispatch_basis'):
        inputs.append(_input('입력 범위 확인','같은 발전소·호기, 같은 월의 전체 굴뚝 배출','', '사용자 확인'))
    inputs.extend(_input(label,fields[key],'kg','사용자 입력 · 관측 여부 미검증') for key,label in input_specs(fields) if key in fields)
    proof = [dict(label=f"{r['month']}월 {r['species']} 순감축", expression=f"{n(r['before_kg'])} − {n(r['after_kg'])}",
                  value=r['avoided_kg'],before=r['before_kg'],after=r['after_kg']) for r in rows]
    metrics = [_metric(p['label'],p['value'],'kg','같은 월의 기준 − 감발 적용 · 사용자 입력') for p in proof]
    leaders = []
    for pollutant,rank in rankings.items():
        delta = rank['avoided_kg']
        if delta>0:
            leaders.append(f"{pollutant} 최대 감축은 {month_label(rank['months'])} {n(delta)}kg" + ('씩(공동)' if len(rank['months'])>1 else ''))
        else:
            leaders.append(f'{pollutant}는 입력한 시행 월에 감소 없음')
    if leaders:
        summary = '입력한 시나리오에서 '+' · '.join(leaders)+'.'
        if prompt:
            summary += ' 나머지 물질의 순위는 비교 월 자료를 모두 채우면 계산합니다.'
    elif rows:
        summary = '비교 가능한 월의 순감축량을 계산했습니다. 시행 월 자료가 모두 있을 때 물질별 최대 감축을 정합니다.'
    else:
        summary = f'{month_label(selected)}의 ' if selected else ''
        summary += '감발 시행 전후의 굴뚝 배출량을 물질별로 비교합니다.'
    sources = [KOMIPO] if any('보령' in fields.get(key,'') for key in ('region','dispatch_site')) else []
    tables = {}
    if proof:
        tables['월별 기준·감발 적용 비교'] = [dict(항목=p['label'],기준_kg=p['before'],감발적용_kg=p['after'],
                                             차이_kg=p['value'],대입식=p['expression']) for p in proof]
    if sources:
        tables['공개자료와 계산 입력'] = [dict(자료=KOMIPO['title'],범위=KOMIPO['locator'],
                                            계산='별도 참고 · 동일 호기·월 질량(kg)은 사용자 입력')]
        if not proof:
            summary += ' 한국중부발전 공개표에서 호기별 월평균 농도는 확인됩니다. 감축량 비교에는 같은 호기·월의 배출량(kg)이 필요합니다.'
    doc = dict(method=TITLE, dispatch_pending=[list(keys),prompt], dispatch_months=list(selected), dispatch_rows=rows,
               dispatch_proof=proof,dispatch_rankings=rankings,source_snapshot={'sources':sources})
    if prompt:
        doc['scope_pending'] = prompt
    return _envelope('coal_emissions',TITLE,summary,metrics,[],inputs,doc,LIMITS,
                     adapter_request={'fields':fields,'question':question},tables=tables)


def columns(result):
    doc = result['document']
    proof = doc['dispatch_proof']
    inputs = [EquationValue(row['label'],f"{row['value']} {row['unit']}".strip()) for row in result['inputs'] if row['unit']!='kg']
    if not proof:
        return inputs,[EquationValue('월별 순감축량','같은 호기·월의 기준 배출량 − 감발 적용 배출량')],[EquationValue('확인할 조건',doc['scope_pending'])]
    inputs.extend(EquationValue(p['label'],f"기준 {n(p['before'])} kg · 감발 적용 {n(p['after'])} kg") for p in proof)
    outputs = [EquationValue(p['label'],f"{n(p['value'])} kg") for p in proof]
    formulas = [EquationValue(p['label'],f"{p['expression']} = {n(p['value'])} kg") for p in proof]
    return inputs,formulas,outputs


def summary_columns(result, record):
    doc = result['document']
    if not doc['dispatch_proof']:
        return record
    labels = [f'{month}월 {species} 순감축' for species,rank in doc['dispatch_rankings'].items()
              for month in rank['months'][:2]]
    if not labels:
        labels = [p['label'] for p in doc['dispatch_proof'][:2]]
    shown = [[row for row in group if row.label in labels] for group in record]
    fields = result['adapter_request']['fields']
    scope = f"{fields['dispatch_site']} {fields['dispatch_unit']} · {month_label(doc['dispatch_months'])}"
    shown[0].insert(0,EquationValue('비교 범위',scope))
    return tuple(shown)
