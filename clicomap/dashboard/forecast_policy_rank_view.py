"""Display the four frozen replays behind a strict policy-ranking reversal."""
from html import escape

import streamlit as st

from clicomap.planning.forecast_decision import RESPONSE_ACTIONS
from clicomap.planning.forecast_policy_rank_evidence import reversals, trace


STATUS = {'responded': '시행', 'rule': '경보 미충족', 'calendar': '운영일 제외',
          'release': '지급 전', 'budget': '예산 부족', 'daily_limit': '발령일별 한도 초과', 'priority': '우선순위'}


def render(replay, result, identity):
    options = reversals(result)
    if not options:
        st.info('고농도일 대응 순위가 반대로 바뀐 시행안 쌍은 없습니다. 동률은 역전으로 세지 않습니다.')
        return

    labels = {row['id']: row['label'] for row in result['records']}
    names = result['methods']

    def option_label(index):
        plans, methods = options[index]
        return f'{index + 1}. {names[methods[0]]} ↔ {names[methods[1]]} · {labels[plans[0]]} ↔ {labels[plans[1]]}'

    option = st.selectbox('순위가 바뀐 시행안·예보 조합', range(len(options)), format_func=option_label,
                          key='rank_replay_pair_' + identity, label_visibility='collapsed')
    plans, methods = options[option]
    try:
        details = trace(replay, result['rule'], plans, methods)
    except ValueError as exc:
        st.info(str(exc))
        return
    left, right = details['margins']
    st.caption(f'관측 기준 해당 {details["observed"]}일 · B안−A안 대응일 {left:+d}일 → {right:+d}일 · 순위 차이에 영향을 준 {len(details["changes"])}일')
    view = st.segmented_control('순위 역전 근거', ('날짜·이유', '기간 합계'), default='날짜·이유',
                                key='rank_replay_measure_' + identity, label_visibility='collapsed')
    columns = [{'예보': names[row['model']], '안': ('A', 'B')[i % 2]} for i, row in enumerate(details['scenarios'])]
    if view == '기간 합계':
        data = [{**base, '기준일 대응': row['events_served'], '기준 밖 대응': row['non_events_served'],
                 '가정 집행액(원)': row['spent_krw']}
                for base, row in zip(columns, details['scenarios'], strict=True)]
    else:
        index = st.selectbox('차이에 영향을 준 관측 기준일', range(len(details['changes'])),
                             format_func=lambda i: _date_label(details['changes'][i]),
                             key='rank_replay_day_' + identity + '_' + str(option), label_visibility='collapsed')
        day = details['changes'][index]
        data = [{**base, '경보값': row['forecast'], '조치 결과': _actions(row),
                 '집행 전 총잔액(원)': row['remaining_krw'] + row['spent_krw']}
                for base, row in zip(columns, day['entries'], strict=True)]
    with st.container(key='cw_replay_rank_grid'):
        st.dataframe(data, height=122, row_height=23, hide_index=True, width='stretch')
    st.html(_mobile_table(data, view == '기간 합계'))
    st.caption(f'A안 {labels[plans[0]]} · B안 {labels[plans[1]]}. 조치 결과는 당시 관측과 보관 예보로 가상 집행한 기록입니다.')


def _date_label(day):
    a, b = day['margins']
    return f'{day["date"]} · 관측 {day["observed"]:g}㎍/㎥ · B−A {a:+d} → {b:+d}'


def _actions(row):
    return ' · '.join(f'{RESPONSE_ACTIONS[action]} {STATUS[status]}' for action, status in row['actions'].items())


def _mobile_table(data, totals):
    heading = ('예보·안', '기준일 / 기준 밖', '집행액(원)') if totals else ('예보·안', '경보값 / 집행 전 잔액', '조치 결과')
    heads = ''.join(f'<th scope="col">{column}</th>' for column in heading)
    rows = []
    for item in data:
        title = escape(f'{item["예보"]} {item["안"]}')
        if totals:
            value = f'{item["기준일 대응"]}일 / {item["기준 밖 대응"]}일'
            detail = f'{item["가정 집행액(원)"]:,}'
        else:
            value = f'{item["경보값"]:.1f}㎍/㎥<br>{item["집행 전 총잔액(원)"]:,}원'
            detail = '<br>'.join(escape(action) for action in item['조치 결과'].split(' · '))
        rows.append(f'<tr><th scope="row">{title}</th><td>{value}</td><td>{detail}</td></tr>')
    return ('<div class="cw-tradeoff-mobile cw-replay-rank-mobile"><table aria-label="날짜별 시행안 근거">'
            f'<thead><tr>{heads}</tr></thead><tbody>{"".join(rows)}</tbody></table></div>')
