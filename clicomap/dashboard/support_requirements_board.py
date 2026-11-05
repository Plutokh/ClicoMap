"""Target-first decision panels; never recompute or imply an available field stock."""
from html import escape
import pandas as pd
import plotly.graph_objects as go
import streamlit as st
from clicomap.reporting.support_requirements import present_review
from clicomap.reporting.policy_portfolio import number
from .municipal_result_board import _heading
from .adaptive_result_board import _lineage,_table
from .theme import style_fig


def render(review):
    b=present_review(review);doc=review['result']['document'];r=doc['request'];best=b['best'];history=review['observations']
    with st.container(key='cw_board'):
        st.markdown('<div class="cw-board-top"><div role="heading" aria-level="2" class="cw-board-title">'+escape(b['region'])+' · 목표와 필요 지원규모</div><span class="cw-record">계산 기록 '+escape(b['record_id'])+'</span></div>',unsafe_allow_html=True)
        st.info(b['summary'])
        cols=st.columns(3)
        cols[0].metric('최소 필요 지원예약액','판정 보류' if best is None else number(best['public_cost_krw']/10000)+'만원',help='연결한 계수·가정의 설계 후보 안에서 비교. 전체 사업비와 관내 실행가능 예산은 별도 확인.')
        cols[1].metric('입력 예산 상한','미입력' if r['budget_krw'] is None else number(r['budget_krw']/10000)+'만원')
        cols[2].metric('예산 부족액','판정 보류' if best is None else '상한 미입력' if r['budget_krw'] is None else number(doc['budget_gap_krw']/10000)+'만원')
        if doc['budget_gap_krw']:st.warning('현재 예산 안에서는 산정된 목표를 달성할 수 없습니다. 필요 규모와 부족액을 함께 표시했습니다.')
        with st.container(border=True,key='cw_requirements_allocation'):
            _heading('A','목표 감축량의 필요 대수·지원규모','예산을 임의로 정하지 않고 필요한 지원액을 역산합니다')
            _table(b['targets']);_table(b['plans'])
            st.caption('미입력한 대수 상한은 가용 재고가 아닙니다. 기본2005-06 차량군은 현행 사업용 차령·등록·장착 적합성을 확인하지 않았습니다. 실제 정책 집행 전에 적격 차량·가구와 시공 능력을 확인해야 합니다.')
            if not b['complete_menu_optimal']:st.warning('필수 물질의 효과가 없는 후보를 배제했습니다. 원래 전체 후보의 최저 비용을 검증한 결과가 아닙니다.')
        left,right=st.columns([3,2])
        with left,st.container(border=True,key='cw_requirements_effects'):
            _heading('B','9종 물질의 공동 배출 변화','최소·최대는 설정한 속도 경우의 범위이며 통계적 신뢰구간이 아닙니다')
            _table(b['effects'])
            st.caption('계수가 없는 물질은0으로 처리하지 않습니다. 직접 NOx 감축량을 대기 PM2.5 농도·건강편익으로 바꾸지 않습니다.')
        with right,st.container(border=True,key='cw_requirements_history'):
            _heading('C','과거 관측과 자료 완결성','지역 농도의 배경을 확인하며 이번 정책효과의 검증과 구분합니다')
            months=history['monthly']
            if months:
                frame=pd.DataFrame(months)
                fig=go.Figure(go.Scatter(x=frame['month'],y=frame['pm25'],mode='lines+markers',connectgaps=False))
                fig.update_layout(height=240,yaxis_title='PM2.5 (µg/m³)',margin=dict(l=5,r=5,t=10,b=5))
                st.plotly_chart(style_fig(fig),theme=None,width='stretch',key='cw_requirements_history_chart',config={'displayModeBar':False})
                st.caption(f"유효 일값 {sum(m['valid_days'] for m in months):,} / {sum(m['expected_days'] for m in months):,}일")
            st.caption(history['reason'])
            for note in history['notes']:st.caption(note)
        with st.container(border=True,key='cw_requirements_evidence'):
            _heading('D','질문 해석·단가·현장 검증 항목','공개자료·대용값·가정을 분리하고 같은 계산 기록으로 보고서를 만듭니다')
            _lineage(review)
            from clicomap.reporting.portfolio_evidence import cost_components
            _table(cost_components(doc))
            with st.expander('모든 입력·가정과 적용 범위'):
                _table(review['result']['inputs'])
                for line in review['result']['limitations']:st.write('• '+line)
                for source in doc['source_snapshot']['catalog']['sources']:st.link_button(source['title'],source['url'])
