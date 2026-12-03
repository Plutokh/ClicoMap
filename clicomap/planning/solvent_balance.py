"""Compare annual VOC balances inside a declared cleaning-process boundary."""

from math import fsum, isfinite


SIDES = {'base': '기존 개방형', 'policy': '대안 밀폐형'}
INPUTS = {
    'fresh_voc': ('신규 VOC 투입', 'kg/년'),
    'fresh_kg': ('신규 용제 투입', 'kg/년'),
    'fresh_pct': ('신규 용제 VOC 질량분율', '%'),
    'fresh_l': ('신규 용제 부피', 'L/년'),
    'fresh_g_l': ('신규 용제 VOC 함유량', 'g/L'),
    'jobs': ('연간 세척 건수', '건/년'),
    'per_job_g': ('건당 신규 VOC 투입', 'g/건'),
    'opening': ('기초 VOC 재고', 'kg'),
    'closing': ('기말 VOC 재고', 'kg'),
    'stock_same': ('기초·기말 VOC 재고 동일', ''),
    'waste_kg': ('외부 반출 폐용제 총량', 'kg/년'),
    'waste_pct': ('폐용제 VOC 질량분율', '%'),
    'waste_voc': ('반출 폐용제 중 VOC', 'kg/년'),
    'other_voc': ('기타 반출·제거 VOC', 'kg/년'),
    'reuse_kg': ('공정 안에서 재사용한 용제', 'kg/년'),
}
GROUPS = (
    (('fresh_voc',), ('fresh_kg', 'fresh_pct'), ('fresh_l', 'fresh_g_l'), ('per_job_g',)),
    (('opening', 'closing'), ('stock_same',)),
    (('waste_pct',), ('waste_voc',)),
)
FLAGS = {'activity_requested', 'reuse_requested', 'ledger_requested', 'outsourced'}
_STOCK_ASSUMPTIONS = {f'{side}_stock_same' for side in SIDES}


def merge(previous, updates):
    """Apply an explicitly supplied input basis in place of the earlier basis."""
    merged = {**previous, **updates}
    for side in SIDES:
        for choices in GROUPS:
            groups = [{f'{side}_{key}' for key in group} for group in choices]
            selected = [group for group in groups if group.intersection(updates)]
            if len(selected) > 1:
                raise ValueError(f'{SIDES[side]}에 같은 양을 계산하는 방식이 둘 이상 입력됐습니다. 적용할 방식 하나를 알려주세요.')
            if selected:
                for group in groups:
                    if group != selected[0]:
                        for key in group:
                            merged.pop(key, None)
    return merged


def validate(fields):
    for key, value in fields.items():
        if key in ('region', 'region_name'):
            if not isinstance(value, str) or not value.strip():
                raise ValueError('대상 지역을 확인해 주세요.')
            continue
        if key in FLAGS or key in _STOCK_ASSUMPTIONS:
            if value is not True:
                raise ValueError('확인한 연간 장부 조건을 알려주세요.')
            continue
        side, _, field = key.partition('_')
        if side not in SIDES or field not in INPUTS:
            raise ValueError('지원되는 세척 공정 입력을 확인해 주세요.')
        maximum = 100 if field.endswith('_pct') else 1e12
        if type(value) not in (int, float) or not isfinite(value) or not 0 <= value <= maximum:
            raise ValueError(f'{SIDES[side]} {INPUTS[field][0]} 수치의 범위를 확인해 주세요.')
        if field == 'jobs' and int(value) != value:
            raise ValueError('연간 세척 건수는 정수로 알려주세요.')
    for side in SIDES:
        for alternatives in GROUPS:
            if sum(any(f'{side}_{key}' in fields for key in group) for group in alternatives) > 1:
                raise ValueError(f'{SIDES[side]}의 같은 양에 입력 기준이 겹칩니다.')
        waste = fields.get(f'{side}_waste_kg')
        voc = fields.get(f'{side}_waste_voc')
        if waste is not None and voc is not None and voc > waste:
            raise ValueError(f'{SIDES[side]} 폐용제의 VOC 질량이 폐용제 전체 질량보다 큽니다. 두 값을 확인해 주세요.')


def _fresh(values):
    if 'fresh_voc' in values:
        return 'direct', values['fresh_voc']
    factors = (
        ('mass', 'fresh_kg', 'fresh_pct', 100),
        ('volume', 'fresh_l', 'fresh_g_l', 1000),
        ('activity', 'jobs', 'per_job_g', 1000),
    )
    for key, left, right, scale in factors:
        if {left, right} <= values.keys():
            return key, values[left] * values[right] / scale
    return None, None


def balance(fields, side):
    """Evaluate one alternative after annual inputs have been normalized."""
    values = {key: fields[f'{side}_{key}'] for key in INPUTS if f'{side}_{key}' in fields}
    source, fresh = _fresh(values)
    opening, closing = (values.get(key) for key in ('opening', 'closing'))
    stock = 0 if values.get('stock_same') else opening-closing if None not in (opening, closing) else None
    waste_total, waste_pct, waste_voc = (values.get(key) for key in ('waste_kg', 'waste_pct', 'waste_voc'))
    if waste_voc is None and waste_total is not None and (waste_total == 0 or waste_pct is not None):
        waste_voc = waste_total*(waste_pct or 0)/100
    other = values.get('other_voc')
    emitted = None
    if None not in (fresh, stock, waste_voc, other):
        emitted = fsum((fresh, stock, -waste_voc, -other))
        if emitted < -1e-8:
            raise ValueError(f'{SIDES[side]}의 반출·재고·제거 합계가 사용 가능한 VOC보다 큽니다. 단위와 연간 장부 범위를 확인해 주세요.')
        emitted = max(emitted, 0.)
    return dict(source=source, fresh=fresh, stock=stock, waste_kg=waste_total, waste_voc=waste_voc, other=other,
                reuse_kg=values.get('reuse_kg'), emitted=emitted, jobs=values.get('jobs'), inputs=values)


def compare(fields):
    validate(fields)
    rows = {side: balance(fields, side) for side in SIDES}
    before, after = rows.values()
    reductions = {key: before[key] - after[key] for key in ('fresh', 'waste_kg', 'waste_voc', 'emitted')
                  if None not in (before[key], after[key])}
    return rows, reductions
