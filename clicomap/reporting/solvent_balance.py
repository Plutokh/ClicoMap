"""Replay and present the sealed inputs and outputs of a solvent comparison."""

from copy import deepcopy

from clicomap.planning.documents import fingerprint
from clicomap.planning.solvent_balance import INPUTS, SIDES, compare


KIND = 'solvent_balance'
TITLE = '금속 세척 용제·VOC 연간 비교'
METHOD = '같은 1년 공정 경계에서 신규 VOC 투입과 기초·기말 재고 차를 더하고, 폐용제 반출과 기타 확인된 VOC 이동·제거를 뺍니다.'
SOURCES = (
    ('미국 EPA · 세정용제 배출 산정, 표 6.A-3', 'https://www.epa.gov/sites/default/files/2015-08/documents/iii06fin.pdf'),
    ('국가미세먼지정보센터 · 유기용제 사용 배출원', 'https://capss.air.go.kr/contents/view.do?contentsId=3&menuId=26'),
)
METRICS = {
    'emitted': '대기 배출 추정 VOC',
    'waste_kg': '외부 반출 폐용제 총량',
    'waste_voc': '반출 폐용제 중 VOC',
    'fresh': '신규 VOC 투입',
    'reuse_kg': '공정 안 재사용 용제',
    'jobs': '연간 세척 건수',
}
LIMITS = [
    '같은 공정 경계와 1년 단위입니다. 입력값은 사용자가 지정한 장부 또는 대안 조건입니다.',
    '대기 배출은 확인한 항목을 뺀 물질수지 잔차입니다. 누출·제품 잔류 등 누락된 경로가 있으면 대기 배출로 과대 해석될 수 있습니다.',
    '폐용제 총량은 물·불순물을 포함할 수 있습니다. VOC 질량은 분석한 질량분율 또는 별도 계량값을 적용합니다.',
    '공정 안에서 회수해 다시 쓰는 용제는 경계 내부 흐름으로 따로 표시합니다. 외부 위탁처의 배출은 평가 범위 밖입니다.',
    '세척 건수 방식에는 건당 외부에서 새로 투입한 VOC만 적용합니다. 국내 분류와 EPA 산정법은 계산 근거이며 현장 측정값은 별도입니다.',
]


def shown(value):
    return f'{value:,.6f}'.rstrip('0').rstrip('.') if value is not None else '입력 필요'


def change_text(reduction, unit=''):
    if reduction is None:
        return None
    if not reduction:
        return '변화 없음'
    return f'{shown(abs(reduction))}{unit} {"감소" if reduction > 0 else "증가"}'


def summarize(rows, reductions):
    lines = []
    for key in ('emitted', 'waste_kg', 'waste_voc', 'fresh', 'reuse_kg'):
        title = METRICS[key]
        if key in reductions:
            diff = change_text(reductions[key], 'kg')
            lines.append(f'{title} {shown(rows["base"][key])} → {shown(rows["policy"][key])}kg/년 ({diff})')
        elif key in ('emitted', 'fresh', 'waste_kg', 'reuse_kg'):
            pairs = [f'{name} {shown(rows[side][key])}kg/년' for side, name in SIDES.items() if rows[side][key] is not None]
            if pairs:
                lines.append(f'{title} ' + ' · '.join(pairs))
    return lines


def build(fields, question, pending=None):
    rows, reductions = compare(fields)
    metrics, inputs = [], []
    if 'region_name' in fields:
        inputs.append(dict(label='대상 지역', value=fields['region_name'], unit='', basis='사용자 지정', source='대화'))
    for side, name in SIDES.items():
        for key, (title, unit) in INPUTS.items():
            if key in rows[side]['inputs']:
                value = rows[side]['inputs'][key]
                if key == 'stock_same':
                    value = '동일 · 재고 차 0kg'
                inputs.append(dict(label=f'{name} {title}', value=value, unit=unit, basis='사용자 입력 · 현장 미검증', source='대화'))
        for key, title in METRICS.items():
            if rows[side][key] is not None:
                metrics.append(dict(label=f'{name} {title}', value=rows[side][key], unit='건/년' if key=='jobs' else 'kg/년',
                                    basis='입력 장부·대안 조건' if key != 'emitted' else '같은 1년의 물질수지 잔차'))
    for key, reduction in reductions.items():
        metrics.append(dict(label=METRICS[key]+' 감축분', value=reduction, unit='kg/년',
                            basis='기존 개방형 − 대안 밀폐형'))
    lines = summarize(rows, reductions)
    summary = '\n'.join(lines) if lines else '연간 장부의 비교 조건을 확인하고 있습니다.'
    overview = []
    for key, title in METRICS.items():
        if all(rows[side][key] is None for side in SIDES):
            continue
        base, policy = (rows[side][key] for side in SIDES)
        difference = None if None in (base, policy) else base-policy
        overview.append({'항목': title, **{SIDES[side]: rows[side][key] for side in SIDES},
                         '기존 대비 변화': change_text(difference), '단위': '건/년' if key == 'jobs' else 'kg/년'})
    detail = [{'대안': SIDES[side], '신규 VOC(kg/년)': row['fresh'], '기초−기말 VOC(kg)': row['stock'],
               '폐용제에서 반출한 VOC(kg/년)': row['waste_voc'], '기타 이동·제거 VOC(kg/년)': row['other'],
               '대기 배출 추정 VOC(kg/년)': row['emitted']} for side,row in rows.items()]
    doc = dict(version='solvent-balance-v1', rows=rows, reductions=reductions, method=METHOD,
               source_snapshot={'sources': [dict(title=name, url=url) for name,url in SOURCES]})
    result = dict(kind=KIND, title=TITLE, summary=summary, metrics=metrics, inputs=inputs, rows=[],
                  tables={'대안별 연간 비교': overview, '연간 VOC 흐름': detail}, limitations=LIMITS,
                  document=doc, adapter_request=dict(fields=deepcopy(fields), question=question, pending=pending))
    result['seal'] = fingerprint(result)
    return result


def validate_result(result):
    request = result['adapter_request']
    if build(request['fields'], request['question'], request['pending']) != result:
        raise ValueError('세척용제 입력과 저장된 계산 기록이 일치하지 않습니다.')
