"""Show observed dates and decisions either side of a budget boundary."""
import csv
from io import StringIO

import streamlit as st

from clicomap.assistant.forecast_notice_budget_edge_input import BACK
from clicomap.planning.forecast_decision import RESPONSE_ACTIONS

from .forecast_advance_view import STATUS
from .forecast_policy_budget_view import _table, _won


def export(edge, settings, payment_day):
    stream = StringIO(newline='')
    writer = csv.writer(stream)
    writer.writerow(['구분', '후보', '공지일 조합', '충족 구간 번호', '증액 지급일', '최소 고농도 대응일', '최대 평상시 대응일',
                     '예보', '시행일', '조치', '관측 농도(µg/m³)', '실측 고농도일', '비교 전 예산(원)', '비교 후 예산(원)',
                     '전 고농도 대응일', '후 고농도 대응일', '전 평상시 대응일', '후 평상시 대응일', '전 충족', '후 충족',
                     '전 순집행액(원)', '후 순집행액(원)', '전 판정', '후 판정', '전 확정 전 잔액(원)', '후 확정 전 잔액(원)',
                     '전 시행 전 잔액(원)', '후 시행 전 잔액(원)', '전 확정일 환급 대기액(원)', '후 확정일 환급 대기액(원)',
                     '전 시행일 환급 대기액(원)', '후 시행일 환급 대기액(원)', '전 마지막 사용 관측일', '후 마지막 사용 관측일'])
    header = (edge['case'], ' / '.join(edge['dates']), edge['interval'], payment_day, settings.min_high, settings.max_ordinary)
    for model in edge['comparisons']:
        before, after = model['before'], model['after']
        changes = [*edge['amounts'], *(side[key] for key in ('high', 'ordinary', 'feasible', 'spent_krw') for side in (before, after))]
        writer.writerow(['예보 요약', *header, model['label'], None, None, None, None, *changes, *([None] * 12)])
        for row in model['rows']:
            detail = [row['day'], RESPONSE_ACTIONS[row['action']], row['observed'], row['high']]
            old, new = row['before'], row['after']
            fields = ('decision_available_krw', 'service_available_krw', 'decision_pending_refund_krw',
                      'service_pending_refund_krw', 'as_of')
            daily = [STATUS[old['status']], STATUS[new['status']], *(side.get(key) for key in fields for side in (old, new))]
            writer.writerow(['일별 조치', *header, model['label'], *detail, *changes, *daily])
    return stream.getvalue().encode('utf-8-sig')


def _days(row, key):
    return f'{row["before"][key]} → {row["after"][key]}일'


def render(review, edge, identity):
    from .conversation_workspace import _queue
    from .forecast_notice_funding_view import _constraints, _edge_label
    from .forecast_notice_search_view import _action_labels
    from .forecast_record_selection import from_widget, prepare, remember

    settings, payment = review['settings'], review['budget_review']['payment_day']
    st.caption(f'공지 후보 {edge["case"]}번 · {_edge_label(edge)}')
    years = len({day[:4] for day in edge['dates']}) > 1
    notices = zip(_action_labels(review['notices']), edge['dates'], strict=True)
    st.caption('공지일 · ' + ' / '.join(f'{label} {day if years else day[5:]}' for label, day in notices))
    st.caption(f'{_constraints(settings)} · 추가액 지급 {payment}')
    options = ('바뀐 조치', '예보별 목표')
    panel = st.segmented_control('예산 경계 보기', options, default=options[0], label_visibility='collapsed',
                                 key='notice_edge_panel_' + identity)
    models = edge['comparisons']
    if panel == '예보별 목표':
        _table([{'예보': item['label'], '고농도': _days(item, 'high'), '평상시': _days(item, 'ordinary'),
                 '목표': ' → '.join('충족' if item[key]['feasible'] else '미충족' for key in ('before', 'after'))}
                for item in models], label='앞뒤 예산의 예보별 목표 충족')
    else:
        index = next(i for i, model in enumerate(models) if model['limiting'])
        if len(models) > 1:
            key = 'notice_edge_model_' + identity
            values = {i: model['model'] for i, model in enumerate(models)}
            preferred = prepare(identity, 'model', key, values)
            if preferred is not None:
                index = preferred
            index = st.selectbox('날짜 근거를 볼 예보', range(len(models)), index=index, label_visibility='collapsed',
                                 format_func=lambda i: models[i]['label'] + (' · 목표 판정 변경' if models[i]['limiting'] else ''),
                                 key=key, on_change=from_widget, args=(identity, 'model', key, values))
        remember(identity, model=models[index]['model'])
        changes = models[index]['rows']
        if changes:
            years = len({row['day'][:4] for row in changes}) > 1
            _table([{'시행일·조치': f'{row["day"] if years else row["day"][5:]} · {RESPONSE_ACTIONS[row["action"]]}',
                     '관측': f'{row["observed"]:g}', '앞뒤 판정': f'{STATUS[row["before"]["status"]]} → {STATUS[row["after"]["status"]]}'}
                    for row in changes[:3]], label='예산이 바꾼 날짜별 조치')
            st.caption(f'관측 단위 µg/m³ · 바뀐 조치 {len(changes)}건 · 잔액과 환급 내역은 CSV에 담았습니다.')
        else:
            st.caption('이 예보에서 판정이 바뀐 조치는 없습니다.')
    download, back = st.columns(2)
    download.download_button('CSV 저장', export(edge, settings, payment), 'forecast-notice-budget-edge.csv', 'text/csv',
                             key='notice_edge_csv_' + identity, on_click='ignore')
    back.button(BACK, key='notice_edge_back_' + identity, on_click=_queue, args=(BACK,))
