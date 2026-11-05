"""A clear evidence-to-health view, separate from a user's new policy result."""
import pandas as pd
import plotly.graph_objects as go
import streamlit as st

from clicomap.data_access.regional_iam import load_regional_iam
from clicomap.planning.regional_iam import published_assessment
from clicomap.reporting.regional_iam import rows, export
from .theme import style_fig


def render(state=None, *, bundle=None, compact=False):
    if compact:
        from .compact_regional_iam import render_evidence
        render_evidence(state,bundle=bundle)
        return
    st.subheader('지역 대기 · 건강편익')
    st.caption('배출 변화 → 대기화학·수송 → 주민 노출 → 건강영향 → 화폐 환산')
    st.info('공개 연간 사례를 통해 계산과 근거를 확인하는 화면입니다. 현재 대화에서 설계한 새 정책의 농도·건강 예측과는 구분됩니다.')
    try:
        evidence, observations=bundle if bundle is not None else load_regional_iam()
        result=published_assessment(evidence)
    except (OSError,ValueError,KeyError,TypeError):
        st.warning('지역 대기·건강 자료의 버전과 지문을 확인하지 못했습니다. 기존 정책 비용·배출 비교는 계속 사용할 수 있습니다.')
        return
    st.markdown('**'+evidence['title']+'**')
    if state and state.get('result'):
        with st.container(border=True):
            st.markdown('**현재 질문에서 추가로 연결해야 할 자료**')
            st.write('정책별 배출의 위치·월·물질 구성과 일치하는 기준/대안 대기모형 출력, 해당 지역·연령의 인구와 기저 발생률이 필요합니다. 아래 과거 사례의 효과를 예산이나 감축량에 비례하여 대입하지 않습니다.')
    names={r['id']:r['name'] for r in evidence['regions']}
    code=(state or {}).get('fields',{}).get('region','')
    code=str(code or '')
    initial=next((r['id'] for r in evidence['regions'] if code[:2] in r['sgg_prefixes']),'전체')
    options=['전체',*names]
    region=st.selectbox('살펴볼 수용 권역',options,index=options.index(initial),format_func=lambda x:names.get(x,'5개 권역 합계 · 제주 제외'),key='iam_receptor')
    shown=[r for r in result['rows'] if region=='전체' or r['region']==region]
    cols=st.columns(3)
    cols[0].metric('조건부 회피 사망 / 년',f"{sum(r['avoided_deaths']['central'] for r in shown):,.2f}명")
    cols[1].metric('조건부 연간 편익 · 2024 가격',f"{sum(r['benefit_pv_million_krw']['central'] for r in shown)/100:,.2f}억원")
    cols[2].metric('건강 계산 범위','65세 이상',help='뇌혈관질환 I60–I69 사망 한 항목. 전체 건강편익이 아닙니다.')
    st.warning('국내 역학연구의 위험비를 적용한 조건부 예상값입니다. 실제 회피 사망 관측치가 아닙니다. 2022 기상의 노출 변화가 2024 인구에서도 지속된다고 가정하며, 전국 사망률·전 연령 노출을 고령자에게 이전합니다.')
    a,b=st.columns(2)
    with a,st.container(border=True):
        st.markdown('**대기농도와 주민 노출은 다릅니다**')
        regs=[r for r in evidence['regions'] if region=='전체' or r['id']==region]
        fig=go.Figure()
        for field,label in [('delta_pm25_area_ug_m3','지역 평균 농도 감소'),('delta_pm25_pwc_ug_m3','인구가중 노출 감소')]:
            fig.add_trace(go.Bar(x=[r['name'] for r in regs],y=[-r[field] for r in regs],name=label))
        fig.update_layout(barmode='group',height=290,yaxis_title='PM2.5 감소 (µg/m³)',legend=dict(orientation='h',y=-.2))
        st.plotly_chart(style_fig(fig),width='stretch',key='iam_exposure_chart')
        st.caption('원 연구 Figure 6의 표시값. 2019–2022 국내 정책 묶음 전체·2022 기상·연평균. 개별 정책의 한계효과 계수가 아닙니다.')
    with b,st.container(border=True):
        st.markdown('**불확실성을 나눠서 확인**')
        for r in shown:
            st.write(f"{names[r['region']]}: {r['minimum_avoided_deaths']:.2f}–{r['maximum_avoided_deaths']:.2f}명/년")
        st.caption('농도·인구·기저 사망률을 고정하고 역학계수만 바꾼 범위입니다. 대기모형 오차까지 포함한 정책효과 95% 신뢰구간이 아닙니다. 전체 편익의 감도 범위는 다운로드 원장에 별도로 보존합니다.')
        st.write('NOx·SOx·NH3·VOC·직접 PM2.5가 함께 바뀐 화학수송 모사입니다. 질산염·황산염·암모늄의 2차 생성과 지역 간 이동이 반영되어 있습니다.')
    st.dataframe(pd.DataFrame([r for r in rows(result) if region=='전체' or r['권역']==names[region]]),hide_index=True,width='stretch')
    with st.expander('검증은 어디까지 되었나요?',expanded=True):
        st.dataframe([{'단계':'대기모형 관측 재현','상태':'원 연구 보고값 확보 · 독립 재계산 전'},
            {'단계':'정책의 농도 변화','상태':'같은 기상·경계의 기준/대안 모사 · 실제 인과효과 미검증'},
            {'단계':'노출 → 건강','상태':'국내 코호트 계수 · 지역 이전 및 장기 지속 가정'},
            {'단계':'계산 일관성','상태':'단위·연령·기간·중복·부호·감도 조합 검사'},
            {'단계':'신규 지역 사업 적용','상태':'사업과 일치하는 추가 대기모형 실험 필요'}],hide_index=True,width='stretch')
        st.dataframe([dict(권역=names.get(r['region'],'전국'),측정소=r['sites'],관측평균=r['observed_ug_m3'],모사평균=r['modeled_ug_m3'],NMB_pct=r['nmb_pct'],NME_pct=r['nme_pct'],R=r['r'],문헌기준=r['criteria_passed'],더엄격한목표=r['goal_passed']) for r in result['validation']],hide_index=True,width='stretch')
        st.caption('원 연구 Table 1: 462개 측정소. 기준 |NMB|<30%, NME<50%, R>0.40; 목표 |NMB|<10%, NME<35%, R>0.70. 전국 NMB 13%는 기준을 만족하지만 더 엄격한 목표는 만족하지 않습니다. 질산염 성분은 별도 편차가 큽니다.')
    with st.container(border=True):
        st.markdown('**같은 시기의 과거 관측 · 정책효과와 별도**')
        fig=go.Figure()
        for k in names:
            if region!='전체' and region!=k:continue
            selected=[r for r in observations['monthly'] if r['region']==k]
            fig.add_trace(go.Scatter(x=[r['month'] for r in selected],y=[r['observed_pm25_ug_m3'] for r in selected],name=names[k],mode='lines',connectgaps=False))
        fig.update_layout(height=280,yaxis_title='관측 PM2.5 (µg/m³)')
        st.plotly_chart(style_fig(fig),width='stretch',key='iam_observed_chart')
        st.caption('2019–2022 공통 측정소 코드 213개 · 48개월. 매년 유효일 75%, 매월 50%, 하루 18시간 이상. 연구의 462개소와 동일한 집합이 아니며, 이 추세를 정책 효과 또는 모사 검증으로 사용하지 않습니다.')
        with st.expander('관측 포함 기준·출처'):
            st.dataframe([dict(권역=names[r['region']],공통측정소=r['station_count']) for r in observations['coverage']],hide_index=True)
            for note in observations['notes']:st.write('• '+note)
    with st.expander('자료·가정·다음 검증에 필요한 항목'):
        st.dataframe([dict(물질=k,공동감축량_t=v) for k,v in evidence['chemistry']['emission_reduction_tonnes'].items()],hide_index=True)
        for note in evidence['limitations']:st.write('• '+note)
        st.markdown('다음 검증에는 **지역·계절·전구물질별 독립 감축 실험**, 같은 위치·날짜의 **원시 관측/모사 쌍**, **연령별 인구·사망률**, 그리고 **정책 집행 실적과 비교지역 자료**가 필요합니다.')
        for source in evidence['sources']+evidence['reused_sources']:
            st.link_button(source.get('title',source['id']),source['url'])
    downloads=export(result,observations)
    cols=st.columns(3)
    cols[0].download_button('평가 근거 보고서',downloads['html'],'regional-iam-evidence.html','text/html',key='iam_html',width='stretch')
    cols[1].download_button('권역별 계산표',downloads['csv'],'regional-iam-results.csv','text/csv',key='iam_csv',width='stretch')
    cols[2].download_button('입력·출처·관측 원장',downloads['json'],'regional-iam-evidence.json','application/json',key='iam_json',width='stretch')
