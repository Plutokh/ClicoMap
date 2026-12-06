"""Show one archived day beside its simulated operating decisions."""
import streamlit as st

from clicomap.assistant.forecast_missed_day_question import review
from .forecast_policy_budget_view import _table, _won


def render(doc, group, focus, identity, queue):
    value = review(doc, group, focus)
    if 'prompt' in value:
        st.info(value['prompt'])
        options = value['choices']
        if options:
            for column, day in zip(st.columns(min(3, len(options))), options[:3], strict=True):
                column.button(day, on_click=queue, args=(day,), key=f'missed_day_{identity}_{day}')
        return
    st.caption(f'{value["plan"]} · 총예산 {_won(value["budget"])}')
    status = '기준일' if value['high'] else '기준 밖'
    st.caption(f'{value["day"]} 관측 {value["observed"]:.1f}µg/m³ ({status}) · 예보에 쓴 마지막 관측 {value["clock"]}')
    panel = '예보·예산'
    if value['records'][0]['actions']:
        panel = st.segmented_control('당일 근거 보기', ('예보·예산', '조치별 판정'), default=panel,
                                     label_visibility='collapsed', key='missed_day_panel_' + identity) or panel
    if panel == '조치별 판정':
        _table([{'예보 · 경보': row['label'], '조치': action['action'],
                 '발동 기준': action['threshold'], '판정': action['status']}
                for row in value['records'] for action in row['actions']], label='조치별 발동 기준과 판단')
        return
    _table([{'예보 · 경보': row['label'], '예보값(µg/m³)': f'{row["forecast"]:.1f}', '모의 판정': row['reason'],
             '집행 전 가용액': _won(row['available'])} for row in value['records']], label='해당일의 예보와 모의 집행 판단')
    if value['earmarked']:
        st.caption('가용액은 계정 전체 합계입니다. 조치별 판정에는 전용 재원과 공통 재원 조건을 적용했습니다.')
