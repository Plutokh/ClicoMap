"""Long-term history uses annual adoption and expenditure instead of daily shocks."""
from .evidence_notes import caption as evidence_caption
import pandas as pd
import plotly.graph_objects as go
from plotly.subplots import make_subplots
import streamlit as st
from clicomap.data_access.paths import DataPaths
from clicomap.data_access.long_term_history import ROOT,CONTEXT_FIELDS,load_bundle,cases_for_region,annual_context
from clicomap.utils.file_revision import file_revision
from . import theme


@st.cache_data(max_entries=12,show_spinner=False)
def _load(manifest_revision,reviewed_revision,observation_revision,weather_revision,region):
    bundle=load_bundle()
    obs=pd.read_parquet(observation_revision[0],filters=[('sgg_code','==',region)])
    weather=pd.read_parquet(weather_revision[0],filters=[('sgg_code','==',region)])
    years=range(min(row['year'] for row in bundle['records']),max(row['year'] for row in bundle['records'])+1)
    return bundle,annual_context(obs,weather,region,years)


def render(region,names=None):
    st.html('''<style>
    [role="dialog"]:has(.st-key-pw_long_history_chart){max-height:calc(100dvh - 64px);overflow-y:auto;}
    [role="dialog"]:has(.st-key-pw_long_history_chart) [data-testid="stVerticalBlock"]{gap:.55rem;}
    </style>''')
    paths=DataPaths.from_environment()
    try:
        bundle,context=_load(file_revision(ROOT/'manifest.json'),file_revision(ROOT/'reviewed.json'),
            file_revision(paths.processed/'pm25_sgg_daily.parquet'),file_revision(paths.processed/'weather_sgg_daily.parquet'),region)
    except (OSError,ValueError,KeyError) as exc:
        st.info(f'장기 시행 근거를 확인할 수 없습니다: {exc}');return
    cases=cases_for_region(bundle,region);by_id={row['id']:row for row in cases}
    key='pw_long_history_case_'+region
    selected=st.selectbox('살펴볼 장기 시행 사례',list(by_id),format_func=lambda key:by_id[key]['name'],key=key)
    case=by_id[selected];local=str(region)[:2] in case['region_prefixes']
    name=(names or {}).get(region,region)
    evidence_caption(f'시행 자료: {case["scope"]} · {case["period"]} / 농도·기상: {name}')
    if not local:st.info(f'{name}에 직접 대응하는 시행 실적은 아직 없습니다. 아래는 {case["scope"]} 참고 사례입니다.')
    else:evidence_caption('- 시행 실적은 서울 전체, 농도·기상은 선택한 시군구입니다. 서로 같은 공간 범위의 인과 비교가 아닙니다.')
    records=pd.DataFrame(bundle['records']);records=records.loc[records.case_id.eq(selected)]
    actual=records.loc[records.status.eq('actual')]
    fields={**bundle['fields'],**CONTEXT_FIELDS}
    options=[field for field in actual.field.unique() if actual.loc[actual.field.eq(field),'year'].nunique()>1]
    options += [field for field in CONTEXT_FIELDS if field!='pm25' and context.loc[context.field.eq(field),'value'].notna().any()]
    factor_key='pw_long_history_factors_'+selected
    if factor_key not in st.session_state:st.session_state[factor_key]=[f for f in case['default_fields'] if f in options]
    factors=st.multiselect('연도별로 함께 볼 변수',options,format_func=lambda f:f'{fields[f][0]} ({fields[f][1]})',
        max_selections=3,key=factor_key)
    chart_fields=['pm25',*factors]
    fig=make_subplots(rows=len(chart_fields),cols=1,shared_xaxes=True,vertical_spacing=.07,
        subplot_titles=[f'{fields[f][0]} · {fields[f][1]}' for f in chart_fields])
    for i,field in enumerate(chart_fields,1):
        rows=context.loc[context.field.eq(field)] if field in CONTEXT_FIELDS else actual.loc[actual.field.eq(field)]
        values=rows.set_index('year').value.reindex(range(2020,2026))
        scope=name if field in CONTEXT_FIELDS else case['scope']
        fig.add_trace(go.Scatter(x=values.index,y=values,name=fields[field][0],mode='lines+markers',connectgaps=False,
            hovertemplate=f'{scope}<br>%{{x}}년: %{{y:,.2f}} {fields[field][1]}<extra></extra>'),row=i,col=1)
    fig.update_layout(height=140+70*len(factors),showlegend=False,margin=dict(l=35,r=15,t=25,b=20))
    fig.update_xaxes(dtick=1)
    st.plotly_chart(theme.style_fig(fig),width='stretch',key='pw_long_history_chart')
    if selected=='seoul_ev':
        evidence_caption('- 2023 실제 보급 지출: 당해예산 1,268.39억원 + 전년도 이월 327.74억원(국비 포함). 관리·인건비 2.14억원은 별도입니다.')
    evidence_caption('- 연도별 값이며 일별로 보간하지 않습니다. 빈 구간은 자료 부족입니다.\n\n'
        '- 농도·기상 연평균은 해당 연도 유효일이 달력 일수의 75% 이상일 때 표시합니다. 공식 연보 인증 통계와는 구분합니다.\n\n'
        '- 함께 움직였다는 사실만으로 정책 효과를 확정할 수 없습니다.')
    with st.expander('실제 집행·계획·출처 확인',expanded=False):
        table=records.copy();table['항목']=table.field.map(lambda f:fields[f][0]);table['단위']=table.field.map(lambda f:fields[f][1])
        table['구분']=table.status.map({'actual':'실적','target':'목표','budget':'편성예산'})
        st.dataframe(table[['year','항목','value','단위','구분']].rename(columns={'year':'연도','value':'값'}),hide_index=True,width='stretch')
        for note in case['limitations']:st.markdown('- '+note)
        evidence_caption('- 미확보: '+ ' · '.join(bundle['missing']))
        for source_id in records.source_id.unique():
            source=bundle['sources'][source_id]
            st.markdown(f'- [{source["title"]}]({source["url"]}) · {source["locator"]}')
        st.download_button('장기 시행 실적·계획 원장 (CSV)',table.to_csv(index=False).encode('utf-8-sig'),
            file_name='clicomap-long-term-history.csv',key='pw_long_history_csv')
