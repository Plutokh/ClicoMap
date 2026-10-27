"""Long-term history uses annual adoption and expenditure instead of daily shocks."""
from .evidence_notes import caption as evidence_caption
import pandas as pd
import plotly.graph_objects as go
from plotly.subplots import make_subplots
import streamlit as st
from clicomap.data_access.paths import DataPaths
from clicomap.data_access.long_term_history import ROOT,CONTEXT_FIELDS,cases_for_region,annual_context,case_matches_region
from clicomap.data_access.regional_policy_evidence import (ROOT as REGIONAL_ROOT,EMISSION_FIELDS,
    load_combined_bundle,load_analysis,annual_actual_rows,emission_context)
from clicomap.utils.file_revision import file_revision
from . import theme


@st.cache_data(max_entries=12,show_spinner=False)
def _load(manifest_revision,reviewed_revision,regional_manifest_revision,regional_reviewed_revision,
          observation_revision,weather_revision,capss_revision,region,capss_correction_revision=None):
    bundle=load_combined_bundle()
    obs=pd.read_parquet(observation_revision[0],filters=[('sgg_code','==',region)])
    weather=pd.read_parquet(weather_revision[0],filters=[('sgg_code','==',region)])
    years=range(min(row['year'] for row in bundle['records']),max(row['year'] for row in bundle['records'])+1)
    context=annual_context(obs,weather,region,years)
    from clicomap.data_access.capss_inventory import read_inventory
    capss=read_inventory(capss_revision,capss_correction_revision,region=region)
    if capss is None:
        raise ValueError('연도별 배출자료가 없습니다. CAPSS 자료를 준비해 주세요.')
    result=pd.concat([context,emission_context(capss,region,years)],ignore_index=True)
    result.attrs['capss_2020']=capss.attrs.get('capss_2020',{})
    return bundle,result


def render(region,names=None):
    st.html('''<style>
    [role="dialog"]:has(.st-key-pw_long_history_chart){max-height:calc(100dvh - 64px);overflow-y:auto;}
    [role="dialog"]:has(.st-key-pw_long_history_chart) [data-testid="stVerticalBlock"]{gap:.55rem;}
    </style>''')
    paths=DataPaths.from_environment()
    try:
        bundle,context=_load(file_revision(ROOT/'manifest.json'),file_revision(ROOT/'reviewed.json'),
            file_revision(REGIONAL_ROOT/'manifest.json'),file_revision(REGIONAL_ROOT/'reviewed.json'),
            file_revision(paths.processed/'pm25_sgg_daily.parquet'),file_revision(paths.processed/'weather_sgg_daily.parquet'),
            file_revision(paths.processed/'capss_sector_yearly.parquet'),region,file_revision(paths.capss_correction))
    except (OSError,ValueError,KeyError) as exc:
        st.info(f'장기 시행 근거를 확인할 수 없습니다: {exc}');return
    cases=cases_for_region(bundle,region);by_id={row['id']:row for row in cases}
    if context.attrs.get('capss_2020',{}).get('notice'):
        st.caption(context.attrs['capss_2020']['notice'])
    key='pw_long_history_case_'+region
    if key not in st.session_state and st.session_state.get('_'+key) in by_id:
        st.session_state[key]=st.session_state['_'+key]
    selected=st.selectbox('살펴볼 장기 시행 사례',list(by_id),format_func=lambda key:by_id[key]['name'],key=key)
    st.session_state['_'+key]=selected
    case=by_id[selected];local=case_matches_region(case,region)
    name=(names or {}).get(region,region)
    if local and case.get('region_codes'):
        evidence_caption(f'{name} · {case["period"].replace("~","–")} · 과거 지역 경계')
    else:
        evidence_caption(f'시행 자료: {case["scope"].replace("~","–")} · {case["period"].replace("~","–")} / 농도·기상: {name}')
    if not local:st.info(f'{name}에 직접 대응하는 시행 실적은 아직 없습니다. 아래는 {case["scope"]} 참고 사례입니다.')
    elif case.get('region_codes'):evidence_caption('같은 지역 경계의 자료 · 정책 단독 효과 미검증')
    else:evidence_caption(f'- 시행 실적은 {case["scope"]}, 농도·기상은 선택한 시군구입니다. 서로 같은 공간 범위의 인과 비교가 아닙니다.')
    records=pd.DataFrame(bundle['records']);records=records.loc[records.case_id.eq(selected)]
    actual=pd.DataFrame(annual_actual_rows(bundle,selected))
    fields={**bundle['fields'],**CONTEXT_FIELDS,**EMISSION_FIELDS}
    options=[field for field in actual.field.unique() if actual.loc[actual.field.eq(field),'year'].nunique()>1]
    options += [field for field in CONTEXT_FIELDS if field!='pm25' and context.loc[context.field.eq(field),'value'].notna().any()]
    options += [field for field in EMISSION_FIELDS if context.loc[context.field.eq(field),'value'].notna().any()]
    factor_key='pw_long_history_factors_'+selected
    if factor_key not in st.session_state:
        saved=st.session_state.get('_'+factor_key,case['default_fields'])
        st.session_state[factor_key]=[f for f in saved if f in options]
    factors=st.multiselect('연도별로 함께 볼 변수',options,format_func=lambda f:f'{fields[f][0]} ({fields[f][1]})',
        max_selections=3,key=factor_key)
    st.session_state['_'+factor_key]=list(factors)
    chart_fields=['pm25',*factors]
    fig=make_subplots(rows=len(chart_fields),cols=1,shared_xaxes=True,vertical_spacing=.07,
        subplot_titles=[f'{fields[f][0]} · {fields[f][1]}' for f in chart_fields])
    for i,field in enumerate(chart_fields,1):
        rows=context.loc[context.field.eq(field)] if field in CONTEXT_FIELDS or field in EMISSION_FIELDS else actual.loc[actual.field.eq(field)]
        values=rows.set_index('year').value.reindex(range(2020,2026))
        scope=name if field in CONTEXT_FIELDS or field in EMISSION_FIELDS else case['scope']
        fig.add_trace(go.Scatter(x=values.index,y=values,name=fields[field][0],mode='lines+markers',connectgaps=False,
            hovertemplate=f'{scope}<br>%{{x}}년: %{{y:,.2f}} {fields[field][1]}<extra></extra>'),row=i,col=1)
    fig.update_layout(height=165+45*len(factors),showlegend=False,margin=dict(l=35,r=15,t=25,b=20))
    fig.update_yaxes(nticks=3,tickfont=dict(size=10))
    fig.update_xaxes(dtick=1)
    st.plotly_chart(theme.style_fig(fig),width='stretch',key='pw_long_history_chart')
    if selected=='seoul_ev':
        evidence_caption('- 2023 실제 보급 지출: 당해예산 1,268.39억원 + 전년도 이월 327.74억원(국비 포함). 관리·인건비 2.14억원은 별도입니다.')
    if selected=='incheon_seo_industry':
        st.markdown('**서구 자체 구비 집행: 2023년 9.477억원 → 2024년 3.275억원**')
        evidence_caption('- 국비·인천시비를 합친 공공 집행은 각각 42.648억원·14.739억원입니다. 민자·기타 재원과 사회적 자원 비용은 별도입니다.')
    evidence_caption('- 연도별 값이며 일별로 보간하지 않습니다. 빈 구간은 자료 부족입니다.\n\n'
        '- 농도·기상 연평균은 해당 연도 유효일이 달력 일수의 75% 이상일 때 표시합니다. 공식 연보 인증 통계와는 구분합니다.\n\n'
        '- 함께 움직였다는 사실만으로 정책 효과를 확정할 수 없습니다.')
    if any(f in EMISSION_FIELDS for f in factors):
        evidence_caption('- CAPSS는 2018~2023 배출 인벤토리입니다. 농도 실측이나 해당 지원사업의 감축량과 다르며 이후 연도는 외삽하지 않습니다.')
    _render_regional_diagnostics(region,case,local)
    with st.expander('실제 집행·계획·출처 확인',expanded=False):
        table=records.copy();table['항목']=table.field.map(lambda f:fields[f][0]);table['단위']=table.field.map(lambda f:fields[f][1])
        table['구분']=table.status.map({'actual':'실적','target':'목표','budget':'편성예산'})
        table['집계 기간']=table.apply(lambda r:f'{r.period_start} ~ {r.period_end}' if pd.notna(r.get('period_start')) else str(r.year),axis=1)
        st.dataframe(table[['year','항목','value','단위','구분','집계 기간']].rename(columns={'year':'연도','value':'값'}),hide_index=True,width='stretch')
        for note in case['limitations']:st.markdown('- '+note)
        evidence_caption('- 미확보: '+ ' · '.join(bundle['missing']))
        for source_id in records.source_id.unique():
            source=bundle['sources'][source_id]
            st.markdown(f'- [{source["title"]}]({source["url"]}) · {source["locator"]}')
        st.download_button('장기 시행 실적·계획 원장 (CSV)',table.to_csv(index=False).encode('utf-8-sig'),
            file_name='clicomap-long-term-history.csv',key='pw_long_history_csv')


def _render_regional_diagnostics(region,case,local):
    """Quick visible conclusion; larger audit tables remain optional."""
    if not local or not case.get('region_codes'):return
    try:
        audit=load_analysis()
    except (OSError,ValueError):return
    if region not in audit['targets']:return
    changes=pd.read_csv(REGIONAL_ROOT/'annual_changes.csv',dtype={'sgg_code':str})
    nearby=pd.read_csv(REGIONAL_ROOT/'neighbor_context.csv',dtype={'region':str})
    changes=changes.loc[changes.sgg_code.eq(region)&changes.year.isin([2023,2024])]
    nearby=nearby.loc[nearby.region.eq(region)&nearby.year.isin([2023,2024])]
    joined=changes.merge(nearby[['year','observed_change']],on='year',suffixes=('','_nearby'),validate='one_to_one')
    with st.expander('기상 조건·주변 지역 변화와 검증 범위',expanded=False):
        st.dataframe(joined[['year','paired_days','observed_change','weather_sum_change','unexplained_residual_change','observed_change_nearby']].rename(columns={
            'year':'연도','paired_days':'전년과 대응 유효일','observed_change':'실측 변화','weather_sum_change':'기상 조건부 설명 변화',
            'unexplained_residual_change':'설명되지 않은 변화','observed_change_nearby':'주변 실측 변화'}),hide_index=True,width='stretch')
        st.markdown('- 전년의 같은 월일끼리 비교한 평균 변화입니다(µg/m³). 윤일 제외·완전 대응일 75% 이상일 때만 표시합니다.\n'
            '- 설명되지 않은 변화에는 정책·역외 유입·생산·교통·모형 오차가 함께 남습니다. 정책 효과로 읽지 않습니다.\n'
            '- 주변은 75km 이내 가까운 최대 5개 지역입니다. 각 지역의 유효 대응일 기준 평균이며 미시행 대조군이나 인과적 파급효과가 아닙니다.')
        st.download_button('지역 시행 분석·자료 한계 (JSON)',(REGIONAL_ROOT/'readiness.json').read_bytes(),
            file_name='clicomap-regional-evidence-readiness.json',key='pw_regional_readiness_download')
