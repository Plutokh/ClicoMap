"""Municipal decision panels over a replayed record, never a second calculator."""
from html import escape

import pandas as pd
import plotly.graph_objects as go
import streamlit as st

from clicomap.reporting.municipal_brief import present,number,REFERENCES
from .theme import palette,style_fig


def _heading(index,title,detail):
    st.markdown('<div class="cw-panel-head"><span>'+escape(index)+'</span><div role="heading" aria-level="3" class="cw-panel-title">'+escape(title)+'</div></div><div class="cw-panel-detail">'+escape(detail)+'</div>',unsafe_allow_html=True)


def _line(label,text):
    st.markdown('<div class="cw-fact"><b>'+escape(label)+'</b><span>'+escape(text)+'</span></div>',unsafe_allow_html=True)


def render(review):
    b=present(review);result=review['result'];doc=result['document'];p=palette()
    history=review['observations']
    with st.container(key='cw_board'):
        st.markdown('<div class="cw-board-top"><div><span class="cw-board-kicker">지역 정책 · 의사결정 브리프</span><div role="heading" aria-level="2" tabindex="-1" class="cw-board-title">'+escape(b['region'])+' <span>정책 검토 보드</span></div></div><span class="cw-record">계산 기록 '+escape(b['record_id'])+'</span></div>',unsafe_allow_html=True)
        st.markdown('<div class="cw-context-strip"><span>평가기간 <b>'+escape(b['period'])+'</b></span><span>배출 재고 <b>'+str(b['inventory_year'])+'년</b></span><span>가격 기준 <b>'+str(b['price_year'])+'년</b></span><span>판단 기준 <b>'+escape(b['objective'])+'</b></span></div>',unsafe_allow_html=True)
        st.caption('동시 적용 목표 · '+b['target_note'])
        st.markdown('<div class="cw-decision"><div class="cw-decision-label">'+escape(b['decision_label'])+' <span class="cw-assumption-tag">'+escape(b['basis_label'])+'</span></div><strong>'+escape(b['headline'])+'</strong><p>'+escape(b['decision_note'])+'</p></div>',unsafe_allow_html=True)
        tiles=[('비교 예산',b['budget_label'],'절감액 차감 전 총지출 기준'),
               ('후보·제약 충족',f"{b['feasible_count']} / {b['policy_count']}개",f"판정 보류 {b['pending_count']}개 · 입력 조건 내 비교"),
               ('물질 효과 입력',b['coverage_label'],'정책×물질 중 계산 가능 항목 · 신뢰도 점수 아님'),
               ('과거 관측',f"{b['history_days']:,}일" if b['history_available'] else '자료 확인 필요',b['history_period']+' · 정책효과와 별도')]
        st.markdown('<div class="cw-board-tiles">'+''.join('<div><span>'+escape(a)+'</span><strong>'+escape(v)+'</strong><small>'+escape(n)+'</small></div>' for a,v,n in tiles)+'</div>',unsafe_allow_html=True)
        left,right=st.columns([1.05,1],gap='small')
        with left,st.container(border=True,key='cw_panel_species'):
            _heading('01','공동 배출 변화','정책 하나의 물질별 결과 · t · 증가와 미평가도 함께 확인')
            st.dataframe(pd.DataFrame(b['species']),hide_index=True,width='stretch',height=310,row_height=27)
            st.caption('↓ 감축 · ↑ 증가 · 물질 사이의 톤수는 더하지 않습니다. PM 입경과 BC는 서로 중첩됩니다.')
            if b['increases']:st.warning('배출 증가 확인: '+' / '.join(b['increases']))
        with right,st.container(border=True,key='cw_panel_costs'):
            _heading('02','정책별 비용과 제약','총지출과 순현재비용을 구분해 후보를 비교합니다')
            fig=go.Figure()
            for field,label,color in [('총지출_백만원','총지출',p['accent']),('순현재비용_백만원','순현재비용','#95a4b5')]:
                known=[r for r in b['candidates'] if r[field] is not None]
                if known:fig.add_bar(y=[r['후보'] for r in known],x=[r[field] for r in known],name=label,orientation='h',marker_color=color,
                    hovertemplate='%{y}<br>'+label+' %{x:,.3f} 백만원<extra></extra>')
            if b['budget'] is not None:fig.add_vline(x=b['budget'],line_dash='dot',line_color='#c18432',annotation_text='비교 예산')
            if fig.data:
                fig.update_layout(height=178,barmode='group',margin=dict(l=0,r=10,t=20,b=5),legend=dict(orientation='h',y=1.25),xaxis_title='백만원',yaxis=dict(autorange='reversed'))
                st.plotly_chart(style_fig(fig),theme=None,width='stretch',key='cw_board_cost_chart',config={'displayModeBar':False})
            else:st.info('후보별 초기비·운영비·절감액 근거를 입력하면 비용 비교가 표시됩니다.')
            table=pd.DataFrame(b['candidates']).drop(columns=['대표물질','감축_t'])
            for col in ('총지출_백만원','순현재비용_백만원'):table[col]=table[col].map(lambda v:'비용 근거 필요' if pd.isna(v) else number(v))
            table=table.rename(columns={'총지출_백만원':'총지출 (백만원)','순현재비용_백만원':'순현재비용 (백만원)'})
            st.dataframe(table,hide_index=True,width='stretch')
            st.caption(b['budget_note'])
        left,right=st.columns([1.65,1],gap='small')
        with left,st.container(border=True,key='cw_panel_history'):
            _heading('03','지역의 과거 관측','실관측 집계 · 이번 정책의 예상 감축량·효과 검증과 구분')
            if b['history_available']:
                months=b['history_months']
                fig=go.Figure(go.Scatter(x=[m['month']+'-01' for m in months],y=[m['pm25'] for m in months],
                    mode='lines+markers',connectgaps=False,name='관측 일값의 월별 평균',line=dict(color=p['accent'],width=2),marker=dict(size=4),
                    customdata=[[m['valid_days'],m['expected_days'],m['station_min'],m['station_max']] for m in months],
                    hovertemplate='%{x|%Y-%m}<br>PM2.5 %{y:,.2f} µg/m³<br>유효일 %{customdata[0]} / %{customdata[1]}<br>집계 측정소 %{customdata[2]}–%{customdata[3]}<extra></extra>'))
                fig.update_layout(height=212,margin=dict(l=5,r=10,t=10,b=8),yaxis_title='PM2.5 (µg/m³)',xaxis_title=None)
                st.plotly_chart(style_fig(fig),theme=None,width='stretch',key='cw_board_history_chart',config={'displayModeBar':False})
                st.caption(f"{b['history_period']} · 유효 {b['history_days']:,}/{b['history_expected']:,}일 · 결측은 보간하지 않음. 측정소 구성·완결성과 기상이 달라질 수 있어 단순 전후 차이를 정책효과로 해석할 수 없습니다.")
                with st.expander('관측 완결성·원본 출처'):
                    st.dataframe([dict(월=m['month'],PM25_ug_m3='유효 관측일 없음' if m['pm25'] is None else number(m['pm25']),유효일=m['valid_days'],달력일=m['expected_days'],유효측정소_최소='집계 근거 없음' if m['station_min'] is None else str(m['station_min']),유효측정소_최대='집계 근거 없음' if m['station_max'] is None else str(m['station_max']),전체보고소_최소='집계 근거 없음' if m['reporting_min'] is None else str(m['reporting_min']),전체보고소_최대='집계 근거 없음' if m['reporting_max'] is None else str(m['reporting_max'])) for m in months],hide_index=True,width='stretch')
                    st.caption('유효 측정소는 농도 평균에 기여한 측정소 수입니다. 전체 보고 측정소에는 유효 시간 부족으로 평균에서 제외된 곳이 포함될 수 있습니다.')
                    for note in history['notes']:st.caption(note)
                    st.json(history['source'],expanded=False)
                    st.dataframe(history['sources'],hide_index=True,width='stretch')
            else:
                st.info(history['reason'])
                st.caption('관측 부족은 정책 계산의 0 효과를 뜻하지 않습니다. 다른 지역·시도 평균으로 채우지 않습니다.')
        with right,st.container(border=True,key='cw_panel_actions'):
            _heading('04','실행 전 확인할 쟁점','담당자가 다음 검토·자료 요청에 바로 사용할 항목')
            for i,action in enumerate(b['actions'],1):_line(f'{i:02}',action)
            st.caption('집행 가능성·형평성은 아직 근거를 입력해 판정하지 않은 항목입니다. 임의 점수로 순위에 합산하지 않습니다.')
        cols=st.columns(3,gap='small')
        with cols[0],st.container(border=True,key='cw_panel_pathway'):
            _heading('05','효과가 연결되는 단계','배출 → 농도 → 노출 → 건강 → 사회적 편익')
            labels=dict(emissions='배출',concentration='농도',exposure='인구 노출',health='건강',welfare='후생·편익')
            for s in b['stages']:
                status={'conditional_complete':'조건부 계산','partial':'일부 물질 평가','missing':'추가 연결 필요'}.get(s['status'],s['status'])
                _line(labels[s['stage']]+' · '+status,s['reason'])
            if not b['stages']:st.caption('이전 단일 물질 기록입니다. 농도·노출·건강·편익을 포함한 통합 결과로 해석하지 않습니다.')
        with cols[1],st.container(border=True,key='cw_panel_economics'):
            _heading('06','예산과 경제성의 범위','지자체 재정부담과 사회 전체 비용·편익은 별도 관점')
            _line('현재 비용 계산',b['fiscal_note'])
            _line('할인·가격 기준',b['discount_note'])
            _line('사회적 B/C·NPV',b['economic_note'])
        with cols[2],st.container(border=True,key='cw_panel_evidence'):
            _heading('07','기준안과 근거','공개자료·사용자 입력·가정을 구별해 판단합니다')
            _line('공개 배출자료',b['baseline_note'])
            _line('정책 효과',b['effect_note'])
            _line('영향권',b['scope'])
        with st.expander('모든 입력 가정·평가 기준 참고'):
            table=pd.DataFrame(b['assumptions']).rename(columns=dict(label='항목',value='값',unit='단위',basis='구분',source='근거'))
            table['값']=table['값'].map(lambda v:'입력 근거 필요' if v is None or isinstance(v,float) and pd.isna(v) else str(v))
            st.dataframe(table,hide_index=True,width='stretch')
            st.caption('경제성·재무성·정책성의 구분을 참고한 사전 검토입니다. 정식 예비타당성조사를 대체하지 않습니다.')
            for title,url in REFERENCES:st.link_button(title,url)
            st.json(b['source_versions'],expanded=False)
        if b['stages']:
            from clicomap.planning.integrated_policy import joint_model_request
            import json
            with st.expander('공동 농도모형에 필요한 전달 자료'):
                st.caption('격자·시간·화학종·기상·검증 자료를 연결하기 위한 자료입니다. 현재 실행 가능한 농도모형 결과가 아닙니다.')
                st.download_button('공동 농도모형 전달 자료',json.dumps(joint_model_request(doc),ensure_ascii=False,indent=2),
                    'joint-model-request.json','application/json',key='cw_joint_request')
