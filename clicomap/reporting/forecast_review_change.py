"""Verify the effects of edits to the calendar or observed concentration criterion."""

from datetime import date
from operator import ge, gt, le, lt

from clicomap.planning.documents import fingerprint
from clicomap.planning.forecast_input_clock import cutoff_window

OPERATORS={'gt':(gt,'초과'),'ge':(ge,'이상'),'lt':(lt,'미만'),'le':(le,'이하')}


def attach_calendar(result, previous_window):
    doc = result['document']
    horizon = doc.get('input_clock', {}).get('horizon',1)
    target_window = [doc['start'],doc['end']]
    if previous_window is not None:
        if len(previous_window)!=2 or date.fromisoformat(previous_window[0])>date.fromisoformat(previous_window[1]):
            raise ValueError('변경 전 예측 대상 기간을 확인해 주세요.')
        previous_window = list(previous_window)
    earlier = cutoff_window(previous_window,horizon) if previous_window else None
    current = cutoff_window(target_window,horizon)
    expression = ' ~ '.join(current)
    if earlier:
        expression = ' ~ '.join(earlier) + ' → ' + expression
    doc['calendar_review'] = dict(previous_window=previous_window,target_window=target_window,
                                  input_horizon=horizon,previous_input_window=list(earlier) if earlier else None,
                                  input_window=list(current))
    result['inputs'].append(dict(label='평가 기간별 달력상 자료 마감',value=expression,unit='',
                                 basis=f'각 대상일에서 {horizon}일을 뺀 마지막 관측일',source='선택한 예측의 자료 시점과 평가 기간'))
    result['summary'] = (f'대상일마다 {horizon}일을 빼면 달력상 마지막 관측일은 {expression}입니다. '
                         '실제 예보 발행 시각은 별도로 확인해야 합니다.\n\n'+result['summary'])
    return _seal(result)


def attach_counts(result, before):
    doc = result['document']
    focus = doc['focus']
    horizon = doc.get('input_clock',{}).get('horizon',1)
    rows = [row for row in doc['daily'] if row['model']==focus['reference'] and row.get('horizon',horizon)==horizon]
    after = {key:focus[key] for key in ('threshold','operator')}

    def count(criterion):
        compare, name = OPERATORS[criterion['operator']]
        threshold = criterion['threshold']
        n = sum(compare(row['observed'],threshold) for row in rows)
        return dict(**criterion,label=f'{threshold:g}µg/m³ {name}',count=n)

    base, changed = count(before),count(after)
    delta = changed['count']-base['count']
    doc['threshold_review'] = dict(base=base,changed=changed,valid_pairs=len(rows),difference=delta)
    tendency = f'{abs(delta)}건 감소' if delta<0 else f'{delta}건 증가' if delta else '변화 없음'
    result['summary'] = (f"같은 지역과 기간의 전체 {len(rows):,}개 유효 관측에서 **{base['count']}건 → {changed['count']}건**으로 바뀝니다. "
                         f"**{tendency}**입니다. 비교 기준은 {base['label']}와 {changed['label']}입니다.\n\n"+result['summary'])
    return _seal(result)


def _seal(result):
    result.pop('seal',None)
    result['seal'] = fingerprint(result)
    return result


def restore(expected, saved_document):
    change = saved_document.get('calendar_review')
    if change is not None:
        attach_calendar(expected,change['previous_window'])
    if saved_document.get('threshold_review'):
        from clicomap.planning.forecast_review_focus import compare_count_request

        before=compare_count_request(expected['adapter_request']['question'])
        if before is None:
            raise ValueError('변경 전 농도 기준을 원문에서 확인할 수 없습니다.')
        attach_counts(expected,before)
    return expected
