"""Show observed starts and replayed operations in the selected result panel."""
import streamlit as st

from clicomap.reporting.forecast_episode_response import MEASURES, export, note

from .forecast_policy_budget_view import _table


def render(result, labels, context, budget, identity):
    if 'issue' in result:
        st.info(result['issue'])
        return
    totals = result['totals']
    rows = []
    for key, name in labels.items():
        counts = result['cases'][key]
        rows.append({'예보·변경안': name, **{label: f'{counts[metric]}/{totals[metric]}' if totals[metric] else '해당 없음'
                                           for metric, label in MEASURES.items()}})
    if not result['rows']:
        st.info('이 기간에 기준에 해당한 관측일이 없습니다.')
        return
    _table(rows, label='관측에서 확인한 시작과 지속 시점의 모의 대응')
    st.caption(note(result))
    st.download_button('고농도 날짜 근거 CSV', export(result, labels, context, budget), 'forecast-episode-response.csv',
                       'text/csv', on_click='ignore', key='episode_export_'+identity)
