"""Execution quantities and explicit evidence in the municipal Results board."""
from html import escape
import pandas as pd
import plotly.graph_objects as go
import streamlit as st

from clicomap.reporting.municipal_brief import present,REFERENCES
from clicomap.reporting.policy_portfolio import number
from clicomap.reporting.portfolio_evidence import diagnostics,components,cost_components
from .municipal_result_board import _heading,_line
from .theme import palette,style_fig


def render(review):
    b=present(review);result=review['result'];doc=result['document'];u=doc['unit_response'];p=palette();history=review['observations']
    with st.container(key='cw_portfolio_board'):
        st.markdown('<div class="cw-board-top"><div><span class="cw-board-kicker">예산 · 실행 물량 · 단일·복합 정책</span><div role="heading" aria-level="2" class="cw-board-title">'+escape(b['region'])+' <span>정책 실행·조합 보드</span></div></div><span class="cw-record">계산 기록 '+escape(b['record_id'])+'</span></div>',unsafe_allow_html=True)
        st.markdown('<div class="cw-context-strip"><span>평가기간 <b>'+escape(b['period'])+'</b></span><span>판단 기준 <b>'+escape(b['goal'])+'</b></span></div>',unsafe_allow_html=True)
        st.markdown('<div class="cw-decision"><div class="cw-decision-label">현재 조건의 검토안 <span class="cw-assumption-tag">공개자료 + 명시한 가정</span></div><strong>'+escape(b['headline'])+'</strong><p>'+escape(b['summary'])+'</p></div>',unsafe_allow_html=True)
        tiles=[('공공지원 합계 예산',b['budget_label'],'지자체 자체재원·사회적 총비용과 별도'),('자동 실행 후보','2개 경로','정수 대수 선택 · 조합은 허용, 강제 아님'),('물질 효과 연결',b['coverage'],'정책×물질 계산 범위 · 신뢰도 점수 아님'),('과거 관측',f"{b['history_days']:,}일",b['history_period']+' · 정책효과와 별도')]
        st.markdown('<div class="cw-board-tiles">'+''.join('<div><span>'+escape(a)+'</span><strong>'+escape(v)+'</strong><small>'+escape(n)+'</small></div>' for a,v,n in tiles)+'</div>',unsafe_allow_html=True)
        st.caption('동시 제약 · '+b['constraints']+' · '+('복합 실행 허용' if doc['request']['allow_mix'] else '단일 정책만'))
        left,right=st.columns([1.2,1],gap='small')
        with left,st.container(border=True,key='cw_portfolio_plans'):
            _heading('01','실행 대수와 단일·복합 대안','같은 예산·기간·물량 상한에서 추가 실행 없는 기준안도 비교')
            kinds={'baseline':'기준','single':'단일','combination':'복합'}
            st.dataframe([dict(대안=('우선 · ' if a['id'] in doc['best_ids'] else '')+kinds[a['kind']]+f' {i+1}',
                버스_대=a['quantities'][0],보일러_대=a['quantities'][1],예약액_만원=a['public_cost_krw']/10000,
                잔액_만원=a['remaining_budget_krw']/10000,제약='충족' if a['feasible'] else '미충족') for i,a in enumerate(doc['candidates'])],hide_index=True,width='stretch')
            st.caption('만원 단위의 계획 지원예약액입니다. 유지관리 지원은 한 번 예약하며, 실제 전체 운영비·가구 자부담은 포함되지 않습니다.')
            failed=[t['role'] for t in doc['comparison_trials'] if not t['feasible']]
            if failed:st.info('현재 조건으로 성립하지 않은 비교: '+' / '.join(failed))
            fig=go.Figure()
            for plan in doc['candidates']:
                if not plan['feasible']:continue
                x=plan['minimum_reductions']['NOx'];y=plan['minimum_reductions']['PM2.5']
                if x is not None and y is not None:fig.add_scatter(x=[x],y=[y],mode='markers',name=plan['name'],marker=dict(size=11 if plan['id'] in doc['best_ids'] else 8),hovertemplate='NOx %{x:.4g}t<br>직접 PM2.5 %{y:.4g}t<extra>%{fullData.name}</extra>')
            fig.update_layout(height=200,showlegend=False,margin=dict(l=5,r=10,t=5,b=5),xaxis_title='NOx 순감축 (t)',yaxis_title='직접 PM2.5 순감축 (t)')
            st.plotly_chart(style_fig(fig),theme=None,width='stretch',key='cw_portfolio_tradeoffs',config={'displayModeBar':False})
            st.caption('명시한 속도 경우의 최소값입니다. 대표 대안들을 표시하며 전체 파레토 곡선이나 통계적 하한은 아닙니다.')
        with right,st.container(border=True,key='cw_portfolio_species'):
            _heading('02','동반 물질과 증가 여부','9개 물질 전체를 확인 · 감축률을 일괄 적용하지 않습니다')
            st.dataframe(b['matrix'],hide_index=True,width='stretch',height=330)
            st.caption('단위 t · ↓ 감축 / ↑ 증가. 알려진 효과도 현장 인과효과로 검증 전입니다. PM2.5·PM10·BC는 중첩될 수 있어 합산하지 않습니다.')
            st.warning('보일러 실험계수에서는 NOx·CO가 줄어도 여과성 PM2.5·PM10이 늘 수 있습니다. 이 증가를 그대로 반영합니다.')
            with st.expander('일부만 알려진 구성요소의 효과'):
                plans=[a for a in doc['candidates'] if a['kind']!='baseline']
                if plans:
                    labels={a['id']:f"대안 {doc['candidates'].index(a)+1} · 버스{a['quantities'][0]}대 / 보일러{a['quantities'][1]}대" for a in plans}
                    chosen=st.selectbox('구성요소를 확인할 대안',[a['id'] for a in plans],format_func=lambda key:labels[key],key='cw_portfolio_components_'+result['seal'][:12])
                    name=next(a['name'] for a in plans if a['id']==chosen)
                    partial=pd.DataFrame([row for row in components(doc) if row['대안']==name]).drop(columns=['대안'])
                    partial=partial.rename(columns={'알려진구성_최소_kg':'산정 최소 (kg)','알려진구성_최대_kg':'산정 최대 (kg)'})
                    for col in ('산정한정책','추가필요정책'):
                        for action,label in zip(u['actions'],('차량 장치','보일러')):partial[col]=partial[col].str.replace(action['name'],label,regex=False)
                    st.dataframe(partial.fillna('추가 근거 필요'),hide_index=True,width='stretch')
                else:st.info('현재 조건에서 추가 실행하는 대안이 없습니다.')
                st.caption('부분 합계는 포트폴리오 전체 효과나 하한이 아닙니다. 미평가 효과의 부호·크기를 모르므로 목표 충족·최적화에 사용하지 않습니다.')
        left,right=st.columns([1.3,1],gap='small')
        with left,st.container(border=True,key='cw_portfolio_history'):
            _heading('03','지역의 과거 관측','이전 관측 시계열과 예상 정책효과를 구별합니다')
            if history['available']:
                months=history['monthly'];fig=go.Figure(go.Scatter(x=[m['month']+'-01' for m in months],y=[m['pm25'] for m in months],connectgaps=False,mode='lines+markers',line=dict(color=p['accent'],width=2),name='PM2.5 관측 월평균'))
                fig.update_layout(height=210,margin=dict(l=5,r=10,t=5,b=5),yaxis_title='PM2.5 (µg/m³)')
                st.plotly_chart(style_fig(fig),theme=None,width='stretch',key='cw_portfolio_history_chart',config={'displayModeBar':False})
                st.caption(f"{b['history_period']} · 유효 {b['history_days']:,}/{b['history_expected']:,}일 · 결측 보간 없음. 기상·측정소 구성이 달라질 수 있어 전후 차이는 정책 인과효과가 아닙니다.")
                with st.expander('관측 완결성·출처'):
                    st.dataframe(months,hide_index=True,width='stretch');st.json(history['source'],expanded=False)
                    for note in history['notes']:st.caption(note)
            else:st.info(history['reason'])
        with right,st.container(border=True,key='cw_portfolio_method'):
            _heading('04','계산 방법과 비용 경계','비선형 물리계수와 정수 실행량 최적화를 구분')
            _line('차량','속도별 배출함수 × 연식 열화 × 주행거리 × 선정 장치 시험기준. 지원대상 차량 귀속이며 관내 도로 감축으로 한정되지 않음')
            _line('난방','같은 열서비스를 기준으로 연료량을 효율비로 조정한 뒤 물질별 실험계수로 전후 배출 산정')
            _line('단일·복합 선택','정수계획(MILP)으로 예산·물량·기간·물질별 목표를 동시에 확인. 연결한 후보 안의 최적해')
            _line('경제성','공공지원금+표시된 유지관리 예약액. 사회적 B/C·NPV·건강편익은 추가 자료 연결 필요')
        with st.container(border=True,key='cw_portfolio_gaps'):
            _heading('05','근거가 더 필요한 항목과 결과 영향','빈칸 대신 필요한 자료·현재 대용값·판단에 미치는 영향을 제공합니다')
            st.dataframe(diagnostics(doc),hide_index=True,width='stretch')
        with st.expander('실행 단위별 물리량·연도별 활동'):
            st.dataframe(cost_components(doc),hide_index=True,width='stretch')
            st.dataframe(u['yearly_unit_activity'],hide_index=True,width='stretch')
            st.dataframe(u['bus_detail'],hide_index=True,width='stretch');st.dataframe(u['boiler_detail'],hide_index=True,width='stretch')
            st.caption('활동량은 설치 준비 이후만 계산합니다. 차량 장치의3년/16만km 근거 범위 밖 주행은 감축에 추가하지 않습니다. 보일러 연료량은 달력일로 배분한 가정입니다.')
            if u['driving_clipped_at_warranty']:st.info('주행량 일부가16만km 한도를 초과하여 효과 산정에서 제외되었습니다.')
        with st.expander('모든 입력·공개자료·평가 단계'):
            st.dataframe(result['inputs'],hide_index=True,width='stretch')
            st.dataframe(result['stages'],hide_index=True,width='stretch')
            for note in doc['conditions']:st.caption(note)
            for source in doc['source_snapshot']['catalog']['sources']:
                st.link_button(source['title'],source['url']);st.caption('SHA256 '+source['sha256'])
            for title,url in REFERENCES:st.link_button(title,url)
            st.json(doc['versions'],expanded=False)
