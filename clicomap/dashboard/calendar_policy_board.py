"""Purpose-first panels for the same sealed calendar assessment and past observations."""
from html import escape
import pandas as pd
import plotly.graph_objects as go
import streamlit as st
from clicomap.reporting.calendar_policy import present_review
from clicomap.reporting.policy_portfolio import number
from .municipal_result_board import _heading
from .adaptive_result_board import _lineage,_table
from .theme import style_fig


def render(review):
    b=present_review(review);doc=review['result']['document'];r=doc['request'];best=b['best'];history=review['observations']
    with st.container(key='cw_board'):
        st.markdown('<div class="cw-board-top"><div role="heading" aria-level="2" class="cw-board-title">'+escape(b['title'])+'</div><span class="cw-record">계산 기록 '+escape(b['record_id'])+'</span></div>',unsafe_allow_html=True)
        st.info(b['summary']);st.caption(r['start']+'~'+r['end']+' · 활동 시작 '+doc['unit_response']['calendar']['active_start']+' · 실제 달력의 월별 활동량')
        if b['adverse_effects']:
            warnings=[row['물질']+' '+row['범위']+' 최대 '+number(row['최대_증가_kg'])+'kg 증가' for row in b['adverse_effects']]
            st.warning('함께 확인할 배출 변화: '+', '.join(warnings)+'. 설정한 계수와 활동량에 따른 직접 배출 계산이며 현장 실측이나 대기농도 변화가 아닙니다.')
        diagnostic=bool(best and doc.get('diagnostic_plan_id')==best['id'])
        cols=st.columns(3)
        cols[0].metric('목표 미달 참고안 지원예약액' if diagnostic else '조건부 대표안 지원예약액' if r['mode']=='feasibility' else '최소 필요 지원예약액' if r['mode']=='min_cost' else '지정 실행안 지원예약액' if r['mode']=='fixed_effect' else '우선안 지원예약액','판정 보류' if best is None else number(best['public_cost_krw']/10000)+'만원')
        cols[1].metric('공공지원 예산 상한','목적별 한도로 검토' if r['budget_krw'] is None and b['funds'] else '미입력' if r['budget_krw'] is None else number(r['budget_krw']/10000)+'만원')
        third='예산 부족액' if r['mode']=='min_cost' else '예산 잔액'
        amount=None if best is None or r['budget_krw'] is None else best['budget_gap_krw'] if r['mode']=='min_cost' else r['budget_krw']-best['public_cost_krw']
        if diagnostic:
            missed=next((row for row in b['targets'] if row['판정']=='미충족'),None)
            cols[2].metric('목표 부족량' if missed is None else missed['물질']+' 목표 부족량','판정 보류' if missed is None else number(missed['부족량_t']*1000)+'kg')
        else:cols[2].metric(third,'한도 미입력' if r['budget_krw'] is None else '판정 보류' if amount is None else number(amount/10000)+'만원')
        if best and 'fail' in best['constraint_flags'].values():st.warning('입력 제약을 충족하지 않는 항목이 있습니다. 지정한 실행 대수를 임의로 줄이거나 예산 부족을 숨기지 않았습니다.')
        with st.container(border=True,key='cw_calendar_plans'):
            _heading('A',b['purpose'],'연결한 기술·단가 안의 설계 비교 · 현재 지원 적격 재고와 총사업비 확인 전')
            if b['targets']:_table(b['targets'])
            _table(b['plans'])
            if doc['complete_menu_optimal'] is False:st.warning('필수 물질의 효과가 없는 후보가 있어 계산 가능한 일부 후보만 비교했습니다. 미평가 후보의 가능성은 확인 전입니다.' if r['mode']=='feasibility' else '필수 물질의 효과가 없는 후보가 있어 계산 가능한 일부 후보만 비교했습니다. 전체 연결 후보의 최적해를 검증한 결과가 아닙니다.')
            st.caption('지원금은 일회 반영하며6개월이라고 절반으로 나누지 않습니다. 표시된 유지관리 예약액은 전체 운영비가 아닙니다. 기본2005-06 차량군의 현재 차령·등록·장착 적합성과 관내 재고를 확인해야 합니다.')
        if b['funds']:
            with st.container(border=True,key='cw_calendar_funds'):
                _heading('A2','목적별 재원 한도와 사용예약액','총예산과 별도 충족 · 서로 전용하지 않은 계산 · 실제 잔여 재원 확인 전')
                _table([row for row in b['funds'] if best and row['대안']==best['name']] or b['funds'])
                with st.expander('다른 대안의 재원별 한도·부족액'):_table(b['funds'])
        if diagnostic:st.warning('현재 재원으로는 요청한 목표를 충족하지 못했습니다. 표시안은 가능한 감축량을 확인하는 참고안이며 최소 필요 지원규모가 아닙니다.')
        left,right=st.columns([3,2])
        with left,st.container(border=True,key='cw_calendar_effects'):
            _heading('B','9종 물질의 공동 배출 변화','계절별 이용 분포·속도 경우의 대조 · 통계적 신뢰구간 아님')
            if best:_table([row for row in b['effects'] if row['대안']==best['name']])
            else:_table(b['effects'])
            with st.expander('다른 대안의 모든 물질 보기'):_table(b['effects'])
            st.caption('직접 NOx 감축을 지역 PM2.5 농도·건강편익으로 자동 환산하지 않습니다. 알려지지 않은 물질은0이 아닙니다.')
            if b.get('inventory_components'):
                st.info('SOx·VOC·NH3는 전후 같은 기본계수·부피 기준 일치·추가 방지처리0을 별도 동의한 연료량 기반 시나리오입니다. 실제 교체 전후 효과와 구분합니다.')
                with st.expander('추가한3종 물질의 대당 계수와 질량수지'):_table(b['inventory_components'])
        with right,st.container(border=True,key='cw_calendar_history'):
            _heading('C','과거 관측과 자료 완결성','정책 후 예측과 분리한 지역 농도의 배경 자료')
            months=history['monthly']
            if months:
                frame=pd.DataFrame(months);fig=go.Figure(go.Scatter(x=frame['month'],y=frame['pm25'],mode='lines+markers',connectgaps=False))
                fig.update_layout(height=230,yaxis_title='PM2.5 (µg/m³)',margin=dict(l=5,r=5,t=10,b=5))
                st.plotly_chart(style_fig(fig),theme=None,width='stretch',key='cw_calendar_past_chart',config={'displayModeBar':False})
                st.caption(f"유효 일값 {sum(m['valid_days'] for m in months):,} / {sum(m['expected_days'] for m in months):,}일")
            st.caption(history['reason'])
            for note in history['notes']:st.caption(note)
        with st.container(border=True,key='cw_calendar_energy'):
            _heading('D','계절별 연료량·변동비 절감','동일 열서비스의 효율 비교 · 지원금·전체 운영비와 별도')
            if best:
                _table([row for row in b['energy'] if row['대안']==best['name']])
                rows=b['monthly'];x=[f"{row['year']}-{row['month']:02}" for row in rows];q=best['quantities'][1]
                fig=go.Figure()
                for key,label in [('seasonal_reference_gas_m3','전국 월별 비중 전용'),('uniform_reference_gas_m3','일별 균등 사용 가정')]:
                    fig.add_trace(go.Scatter(x=x,y=[q*row[key] for row in rows],name=label,mode='lines+markers'))
                fig.update_layout(height=240,yaxis_title='기준 보일러 가스 (m³)',margin=dict(l=5,r=5,t=10,b=5))
                st.plotly_chart(style_fig(fig),theme=None,width='stretch',key='cw_calendar_energy_chart',config={'displayModeBar':False})
            st.caption('전국2025잠정 가정용 에너지 비중을 연간 가스 부피에 전용한 두 이용 시나리오입니다. 관내 계량기·기상보정 난방 부하·보장된 범위가 아닙니다. 가스 변동단가를 입력하면 같은 부피 단위라는 가정 아래 변동비만 표시합니다.')
            with st.expander('대당 월별 활동량과 모든 대안의 연료 계산'):_table(b['monthly']);_table(b['energy'])
        with st.container(border=True,key='cw_calendar_evidence'):
            _heading('E','질문 해석·공개자료·대용값·가정','동일 계산 기록으로 대화 이력과 보고서를 복원합니다')
            _lineage(review)
            from clicomap.reporting.portfolio_evidence import cost_components,components
            _table(cost_components(doc))
            with st.expander('부분 효과·모든 입력과 한계'):
                _table(components(doc));_table(review['result']['inputs'])
                for line in review['result']['limitations']:st.write('• '+line)
                for source in [*doc['source_snapshot']['catalog']['sources'],doc['source_snapshot']['profile']['source']]:st.link_button(source['title'],source['url'])
                if b.get('inventory_components'):
                    source=doc['source_snapshot']['inventory_fuel_facts']['source'];st.link_button(source['title']+' · 주거용 LNG 표2-5',source['url'])
