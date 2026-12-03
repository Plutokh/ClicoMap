"""Financial support-count panels, without an invented emissions horizon."""
from html import escape
import pandas as pd
import plotly.graph_objects as go
import streamlit as st
from clicomap.reporting.support_capacity import present_review,number
from .municipal_result_board import _heading
from .adaptive_result_board import _table
from .theme import style_fig


def render(review):
    b=present_review(review);history=review['observations'];p=b['requested_plan']
    with st.container(key='cw_board'):
        st.markdown('<div class="cw-board-top"><div role="heading" aria-level="2" class="cw-board-title">'+escape(b['region'])+' · 예산으로 지원할 수 있는 물량</div><span class="cw-record">계산 기록 '+escape(b['record_id'])+'</span></div>',unsafe_allow_html=True)
        st.info(b['headline'])
        cols=st.columns(3)
        cols[0].metric(b['quantity_label'],number(b['quantity'])+'가구분')
        cols[1].metric('상한 물량의 지원금',number(b['support_krw'])+'원')
        cols[2].metric('적용 한도 기준 잔액',number(b['remainder_krw'])+'원')
        st.caption('실제 수혜 가구 수·현재 신청 가능성 확인 전 · 전체 설치비와 구분')
        with st.container(border=True,key='cw_capacity_funds'):
            _heading('A','지원 물량과 재원','대당 '+number(b['unit_krw'])+'원 · '+b['rate_basis'])
            _table(b['allocations'])
            if p['quantity'] is not None:
                st.write('당초 계획 '+number(p['quantity'])+'가구 · 필요 지원금 '+number(p['required_support_krw'])+'원')
                gap=max((r['gap_krw'] for r in p['fund_gaps']),default=0)
                if gap:st.warning('당초 계획에 필요한 재원이 부족합니다. 계획 물량을 예산상 상한으로 덮어쓰지 않았습니다.')
                if p['eligible_quantity_gap']:st.warning('당초 계획이 사용자가 밝힌 적격 물량 상한을 초과합니다.')
        left,right=st.columns(2)
        with left,st.container(border=True,key='cw_capacity_applications'):
            _heading('B','신청·적격·당초 계획','신청 수를 실제 설치·지원 적격 수로 자동 간주하지 않음')
            _table(b['applications'])
        with right,st.container(border=True,key='cw_capacity_source'):
            _heading('C','실제 자료와 설계 가정','과거 공개 지원표와 현재 사업 상태를 구분')
            st.write(b['rate_basis'])
            st.link_button(b['source']['title'],b['source']['url'],width='stretch')
            st.caption('현재 공고·지원 자격·잔여 재원과 설치 견적은 별도 확인이 필요합니다.')
            with st.expander('가정과 실행 전 확인할 자료'):
                for note in b['conditions']:st.write(note)
        with st.expander('지역의 과거 관측 · 지원 물량과 별도 참고'):
            months=history['monthly']
            if months:
                frame=pd.DataFrame(months);fig=go.Figure(go.Scatter(x=frame['month'],y=frame['pm25'],mode='lines+markers',connectgaps=False))
                fig.update_layout(height=220,yaxis_title='PM2.5 (µg/m³)',margin=dict(l=5,r=5,t=10,b=5))
                st.plotly_chart(style_fig(fig),theme=None,width='stretch',key='cw_capacity_past_chart',config={'displayModeBar':False})
                st.caption(f"유효 일값 {sum(m['valid_days'] for m in months):,} / {sum(m['expected_days'] for m in months):,}일")
            st.caption(history['reason'])
            for note in history['notes']:st.caption(note)
        if review.get('interpretation'):
            with st.expander('해석한 조건이 계산에 전달된 과정'):_table(review['interpretation']['rows'])
