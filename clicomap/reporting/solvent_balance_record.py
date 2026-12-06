"""Trace the amounts included in the annual residue for each alternative."""

from math import isclose

from clicomap.planning.solvent_balance import SIDES

from .solvent_balance import change_text, shown
from .worked_model import EquationValue


def equation(label, expression, actual, saved, unit='kg/년'):
    if not isclose(actual, saved, abs_tol=1e-8, rel_tol=1e-9):
        raise ValueError(f'{label} 대입 결과가 저장된 분석과 다릅니다.')
    value = shown(saved)+' '+unit
    return EquationValue(label, expression+' = '+value, value)


def _fresh_input(row):
    values, fresh = row['inputs'], row['fresh']
    if row['source']=='direct':
        return f'{shown(fresh)} kg/년 · 장부 VOC 질량', None, fresh
    cases = {
        'mass': ('fresh_kg', 'kg/년', 'fresh_pct', '%', 100),
        'volume': ('fresh_l', 'L/년', 'fresh_g_l', 'g/L', 1000),
        'activity': ('jobs', '건/년', 'per_job_g', 'g/건', 1000),
    }
    left, left_unit, right, right_unit, scale = cases[row['source']]
    a, b = values[left], values[right]
    expression = f'{shown(a)} × {shown(b)}%' if right_unit=='%' else f'{shown(a)} × {shown(b)} ÷ {scale:,}'
    return f'{shown(a)} {left_unit} × {shown(b)} {right_unit}', expression, a*b/scale


def columns(result):
    rows, reductions = (result['document'][key] for key in ('rows','reductions'))
    inputs, equations, outputs = [], [], []

    def add(title, applied, check, output=None):
        inputs.append(EquationValue(title, applied))
        equations.append(check)
        outputs.append(EquationValue(title, output if output is not None else check.analysis_value))

    def copied(title, applied, output, note='장부값 직접 적용'):
        add(title, applied, EquationValue(title, note+' · '+output, output))

    for side in SIDES:
        row = rows[side]
        values = row['inputs']
        short = '기존' if side=='base' else '대안'
        if row['fresh'] is not None:
            title = short+' 신규 VOC'
            applied, expression, computed = _fresh_input(row)
            if expression:
                add(title, applied, equation(title, expression, computed, row['fresh']))
            else:
                copied(title, applied, f'{shown(computed)} kg/년')
        if row['stock'] is not None:
            title = short+' 재고 차'
            if values.get('stock_same'):
                copied(title, '기초·기말 동일', '0 kg', '기초·기말 차')
            else:
                opening, closing = (values[key] for key in ('opening','closing'))
                add(title, f'{shown(opening)} → {shown(closing)} kg',
                    equation(title, f'{shown(opening)} − {shown(closing)}', opening-closing, row['stock'], 'kg'))
        if row['waste_voc'] is not None:
            title = short+' 반출 폐용제의 VOC'
            total, pct = row['waste_kg'], values.get('waste_pct')
            if total is not None and pct is not None and 'waste_voc' not in values:
                add(title, f'{shown(total)} kg/년 × {shown(pct)}%',
                    equation(title, f'{shown(total)} × {shown(pct)}%', total*pct/100, row['waste_voc']))
            else:
                amount = f"{shown(row['waste_voc'])} kg/년"
                copied(title, amount, amount, '폐용제 반출 없음' if total==0 else '폐용제 VOC 질량 직접 적용')
        if row['emitted'] is not None:
            title = short+' 대기 배출 추정 VOC'
            fresh, stock, waste, other = (row[key] for key in ('fresh','stock','waste_voc','other'))
            stock_eq = '0' if values.get('stock_same') else f"({shown(values['opening'])} − {shown(values['closing'])})"
            expression = f'{shown(fresh)} + {stock_eq} − {shown(waste)} − {shown(other)}'
            applied = f'투입 {shown(fresh)} + 재고 차 {shown(stock)} − 반출 {shown(waste)} − 기타 {shown(other)} kg/년'
            add(title, applied, equation(title, expression, fresh+stock-waste-other, row['emitted']))
    for key, title in (('emitted','대기 배출 추정 VOC 감축분'), ('waste_kg','외부 반출 폐용제 총량'),
                       ('waste_voc','반출 폐용제 중 VOC'), ('reuse_kg','공정 안 재사용 용제'),
                       ('jobs','연간 세척 건수'), ('fresh','신규 VOC 투입 변화')):
        before, after = (rows[side][key] for side in SIDES)
        if before is None and after is None or key in ('emitted','fresh','waste_voc') and key not in reductions:
            continue
        unit = '건/년' if key=='jobs' else 'kg/년'
        pairs = ' · '.join(f'{name} {shown(amount)}' for name,amount in (('기존',before),('대안',after)) if amount is not None)
        if before is None or after is None:
            copied(title, f'{pairs} {unit}', f'{pairs} {unit}')
            continue
        delta = before-after
        if key=='emitted':
            outcome = f'{pairs} · 감축분 {shown(delta)} {unit}'
        else:
            outcome = f'{pairs} {unit} · {change_text(delta)}'
        add(title, f'{pairs} {unit}', equation(title, f'{shown(before)} − {shown(after)}', delta, reductions.get(key,delta), unit), outcome)
    return inputs, equations, outputs


def summary_columns(result, full):
    from clicomap.assistant.solvent_balance_intake import ACTIVITY, REUSE

    request = result['adapter_request']
    fields = request['fields']
    latest = request['question'].rsplit('\n',1)[-1]
    names = ['기존 대기 배출 추정 VOC', '대안 대기 배출 추정 VOC', '대기 배출 추정 VOC 감축분',
             '외부 반출 폐용제 총량', '반출 폐용제 중 VOC', '기존 반출 폐용제의 VOC', '대안 반출 폐용제의 VOC']
    if REUSE.search(latest) or fields.get('reuse_requested') and not fields.get('activity_requested'):
        names = ['공정 안 재사용 용제', '반출 폐용제 중 VOC', *names[:3]]
    elif ACTIVITY.search(latest) or fields.get('activity_requested'):
        names = ['기존 신규 VOC', '대안 신규 VOC', '연간 세척 건수', *names[1:3]]
    rank = {name:i for i,name in enumerate(names)}
    order = sorted(range(len(full[0])), key=lambda i:rank.get(full[0][i].label,len(names)))
    return tuple([column[i] for i in order[:5]] for column in full)
