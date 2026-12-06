"""Compact annual-evidence views; never substitute public effects for a new project."""
from urllib.parse import urlsplit

import plotly.graph_objects as go
import streamlit as st

from clicomap.data_access.regional_iam import load_regional_iam
from clicomap.planning.regional_iam import published_assessment
from clicomap.reporting.regional_iam import rows, export
from .compact_review_board import _panels, _table
from .theme import style_fig


def _downloads(assessment, observations):
    bundle=export(assessment,observations)
    cols=st.columns(3)
    cols[0].download_button('평가 근거 보고서',bundle['html'],'regional-iam-evidence.html','text/html',key='iam_html',width='stretch',on_click='ignore')
    cols[1].download_button('권역별 계산표',bundle['csv'],'regional-iam-results.csv','text/csv',key='iam_csv',width='stretch',on_click='ignore')
    cols[2].download_button('입력·출처·관측 원장',bundle['json'],'regional-iam-evidence.json','application/json',key='iam_json',width='stretch',on_click='ignore')


def _sources(evidence):
    for source in evidence['sources']+evidence['reused_sources']:
        if urlsplit(source['url']).scheme in ('https','http'):
            st.link_button(source.get('title',source['id']),source['url'])


def _public_body(evidence,observations,assessment,region,key,*,health_first=False,history_first=False,secondary_downloads=False):
    names={r['id']:r['name'] for r in evidence['regions']}
    included=lambda code:region=='ALL' or code==region
    shown=[r for r in assessment['rows'] if included(r['region'])]
    def exposure():
        from .policy_concentration_map import open_public_case

        st.caption('공동 정책 묶음의 연평균 변화 · 개별 사업 감축량의 비례 계수가 아닙니다.')
        selected=[r for r in evidence['regions'] if included(r['id'])]
        fig=go.Figure()
        for field,label in [('delta_pm25_area_ug_m3','지역 평균 농도'),('delta_pm25_pwc_ug_m3','인구가중 노출')]:
            fig.add_bar(x=[r['name'] for r in selected],y=[-r[field] for r in selected],name=label)
        fig.update_layout(barmode='group',height=165,yaxis_title='PM2.5 감소 (µg/m³)',margin=dict(l=5,r=5,t=5,b=5),legend=dict(orientation='h',y=-.25))
        st.plotly_chart(style_fig(fig),theme=None,width='stretch',key='iam_exposure_chart',config={'displayModeBar':False})
        st.button('공개 사례를 지도에서 보기', key='cw_iam_open_map', on_click=open_public_case, args=(region,))
    def health():
        note,details=st.columns([3,1]);note.caption('65세 이상 뇌혈관 사망 한 항목 · 실제 회피 사망 관측치가 아닙니다.')
        with details.popover('계산 범위·감도',width='stretch'):
            st.write('농도·인구·기저 사망률을 고정하고 역학계수만 바꾼 범위입니다. 전체 정책효과의 95% 신뢰구간이 아닙니다.')
            st.write('2022 기상의 노출 변화가 2024 인구에서도 지속된다고 가정합니다. 전국 사망률·전 연령 노출을 고령자에게 이전합니다.')
            _table([r for r in rows(assessment) if region=='ALL' or r['권역']==names[region]])
            for line in assessment['limits']:st.write('• '+line)
        _table([{'권역':names[r['region']],'조건부 회피 사망(명/년)':r['avoided_deaths']['central'],
            '낮은 계수(명/년)':r['minimum_avoided_deaths'],'높은 계수(명/년)':r['maximum_avoided_deaths'],
            '조건부 편익(억원/년·2024가격)':r['benefit_pv_million_krw']['central']/100} for r in shown],height=155,row_height=22)
    def history():
        count=sum(r['station_count'] for r in observations['coverage'] if included(r['region']))
        note,details=st.columns([3,1]);note.caption(f'2019–2022 · 공통 측정소 코드 {count}개 · 48개월 · 정책 인과효과와 별도')
        with details.popover('관측 근거',width='stretch'):
            st.write('매년 유효일 75%, 매월 50%, 하루 18시간 이상. 연구의 462개소와 동일한 집합이 아닙니다. 이 추세로 정책 인과효과나 모형 관측 재현을 검증하지 않습니다.')
            _table([dict(권역=names[r['region']],공통측정소=r['station_count']) for r in observations['coverage'] if included(r['region'])])
            _table([r for r in observations['monthly'] if included(r['region'])])
            for line in observations['notes']:st.write('• '+line)
            st.json(dict(sources=observations['sources'],selection=observations['selection']),expanded=False)
        fig=go.Figure()
        for code,name in names.items():
            if not included(code):continue
            selected=[r for r in observations['monthly'] if r['region']==code]
            fig.add_scatter(x=[r['month'] for r in selected],y=[r['observed_pm25_ug_m3'] for r in selected],name=name,mode='lines',connectgaps=False)
        fig.update_layout(height=145,yaxis_title='관측 PM2.5 (µg/m³)',margin=dict(l=5,r=5,t=5,b=5),legend=dict(orientation='h',y=-.3))
        st.plotly_chart(style_fig(fig),theme=None,width='stretch',key='iam_observed_chart',config={'displayModeBar':False})
    def validation():
        def performance():
            _table([dict(권역=names.get(r['region'],'전국'),측정소=r['sites'],관측=r['observed_ug_m3'],모사=r['modeled_ug_m3'],
                NMB_pct=r['nmb_pct'],NME_pct=r['nme_pct'],R=r['r'],문헌기준=r['criteria_passed'],엄격목표=r['goal_passed']) for r in assessment['validation']],height=150,row_height=18)
        def boundaries():
            _table([dict(단계='대기모형 관측 재현',확인상태='원 연구 보고값 · 독립 재계산 전'),
                dict(단계='정책 농도 변화',확인상태='같은 기상·경계의 공동 모사 · 실제 인과효과 미검증'),
                dict(단계='노출 → 건강',확인상태='국내 코호트 계수 · 지역 이전·장기 지속 가정'),
                dict(단계='계산 일관성',확인상태='단위·연령·기간·중복·부호·감도 조합 검사'),
                dict(단계='신규 사업 적용',확인상태='사업과 일치하는 대기모형 실험 필요')],height=145,row_height=20)
        def criteria():
            st.write('원 연구 Table 1의 462개소: 기준 |NMB|<30%, NME<50%, R>0.40; 목표 |NMB|<10%, NME<35%, R>0.70. 전국 NMB 13%는 기준을 만족하지만 엄격한 목표는 미충족입니다. 질산염 편차도 별도 확인이 필요합니다.')
        _panels([('모형의 관측 재현',performance),('적용 단계',boundaries),('검증 기준',criteria)],key+'_validation',bounded=False)
    def evidence_panel():
        st.write(evidence['title'])
        st.caption('NOx·SOx·NH3·VOC·직접 PM2.5의 공동 변화, 2차 생성·지역 간 수송을 포함한 원 연구의 공동 시나리오입니다.')
        _table([dict(물질=k,공동감축량_t=v) for k,v in evidence['chemistry']['emission_reduction_tonnes'].items()])
        for line in evidence['limitations']:st.write('• '+line)
        _sources(evidence)
        if secondary_downloads:
            with st.popover('전체 공개 사례의 원장 받기'):
                st.caption('5개 권역 전체의 참고 원장입니다. 이번 질문의 선택 권역 결과는 아래 보고서 받기에 보존합니다.')
                _downloads(assessment,observations)
    panels=[('농도·노출',exposure),('건강·편익',health),('과거 관측',history),('검증 현황',validation),('근거·가정',evidence_panel)]
    if history_first:
        panels[:3]=[('과거 관측',history),('공개 연구 농도·노출',exposure),('공개 연구 건강·편익',health)]
    elif health_first:panels[0],panels[1]=panels[1],panels[0]
    _panels(panels,key)


def _metrics(assessment,region):
    shown=[r for r in assessment['rows'] if region=='ALL' or r['region']==region]
    with st.container(key='cw_compact_result_summary'):
        cols=st.columns(3)
        cols[0].metric('조건부 회피 사망 / 년',f"{sum(r['avoided_deaths']['central'] for r in shown):,.2f}명",help='65세 이상 뇌혈관 사망 한 항목. 실제 회피 사망 관측치가 아닙니다.')
        cols[1].metric('조건부 연간 편익 · 2024 가격',f"{sum(r['benefit_pv_million_krw']['central'] for r in shown)/100:,.2f}억원",help='가치 이전에 따른 조건부 화폐 환산. 실제 사업비와 연결한 B/C가 아닙니다.')
        cols[2].metric('건강 계산 범위','65세 이상',help='뇌혈관질환 I60–I69 사망 한 항목. 전체 질환·어린이·단기 영향으로 확장하지 않습니다.')


def render_evidence(state=None,*,bundle=None):
    try:
        evidence,observations=bundle if bundle is not None else load_regional_iam()
        assessment=published_assessment(evidence)
    except (OSError,ValueError,KeyError,TypeError):
        st.warning('지역 대기·건강 자료의 버전과 지문을 확인하지 못했습니다. 기존 정책 비용·배출 비교는 계속 사용할 수 있습니다.')
        return
    names={r['id']:r['name'] for r in evidence['regions']}
    current = (state or {}).get('result') or {}
    project = current.get('kind')=='regional_iam' and current.get('document',{}).get('context',{}).get('mode')=='project'
    code=str((state or {}).get('fields',{}).get('region') or '')
    initial=next((r['id'] for r in evidence['regions'] if code[:2] in r['sgg_prefixes']),'전체')
    title,select=st.columns([3,2],vertical_alignment='center')
    with select.popover('수용 권역 선택',width='stretch'):
        options=['전체',*names]
        chosen=st.selectbox('살펴볼 수용 권역',options,index=options.index(initial),format_func=lambda x:names.get(x,'5개 권역 합계 · 제주 제외'),key='iam_receptor')
    region='ALL' if chosen=='전체' else chosen
    with title:
        if project:
            st.subheader('과거 관측과 공개 연구 · '+names.get(region,'5개 권역'))
            st.caption('권역 단위의 참고 자료입니다. 현재 사업의 농도와 건강 영향을 계산하려면 사업 조건에 맞는 대기모형 결과가 필요합니다.')
        else:
            st.subheader('공개 연간 사례 · '+names.get(region,'5개 권역 합계'))
            st.caption('2019–2022 정책 묶음 · 2022 기상·2024 인구 이전 가정 · 신규 사업에 미적용')
    if not project:
        _metrics(assessment,region)
    _public_body(evidence,observations,assessment,region,'cw_iam_evidence_'+assessment['seal']+('_project' if project else ''),history_first=project)
    _downloads(assessment,observations)


def render_result(result, *, details_only=False):
    doc=result['document']
    if comparison:=doc.get('sensitivity'):
        _render_sensitivity(result,comparison)
        return
    if doc['context'].get('mode')=='public_case':
        region=doc['context']['selected_region']
        if not details_only:
            st.subheader(result['title'])
            st.caption('공개 공동 정책 묶음 · 조건부 연간 계산 · 현재 새 사업의 예측이나 인과효과 관측치가 아닙니다.')
            _metrics(doc['assessment'],region)
        _public_body(doc['evidence'],doc['observations'],doc['assessment'],region,'cw_iam_result_'+result['seal'],health_first=True,secondary_downloads=True)
    else:
        st.subheader(result['title'])
        context=doc['context']
        if context.get('evidence_review'):
            st.write(result['summary'])
            _table(result['tables']['이번 질문에 필요한 연결'],height=155,row_height=28)
            source=doc['method_source']
            st.link_button(source['title'],source['url'])
            return
        ozone=context.get('outcome_focus')=='ozone'
        if context.get('policy_handoff'):
            scope=' · '.join(' / '.join(context[key]) for key in ('region','period','implementation'))
            st.caption(scope)
        if ozone:
            st.caption('오존 농도의 반응은 일사·기상과 NOx·VOC 배경 수준에 따라 달라집니다.')
        else:
            st.caption('농도·건강 계산 보류 · 같은 지역과 기간의 정책 적용·미적용 대기모형 결과가 필요합니다.')
        def requirements():
            for row in result['tables']['이번 질문에 필요한 연결']:
                st.markdown(f"**{row['단계']}** · {row['현재상태']}")
                st.caption(row['필요자료'])
            if ozone:
                return
            from .analysis_sectors import CONCENTRATION_MAP_VIEW, open_view

            st.button('관련 권역의 과거 관측 보기',key='cw_project_public_observations',
                      on_click=open_view,args=('대기·건강',))
            st.button('별도 모의를 지도에서 보기',key='cw_project_concentration_map',
                      on_click=open_view,args=(CONCENTRATION_MAP_VIEW,))
        def scope():
            st.write(result['summary'])
            if rows:=result['tables'].get('이어받은 배출·비용 계산'):
                _table(rows,height=175,row_height=22)
            if schedule:=result['tables'].get('이전 분석의 지정 시행일'):
                _table(schedule,height=110)
            for line in result['limitations']:st.write('• '+line)
            if not ozone:
                st.write('대기·건강 참고 자료에서 공개 연구가 다룬 권역, 평가 기간, 대상 인구를 확인할 수 있습니다.')
        _panels([('필요 자료',requirements),('계산 범위',scope)],'cw_iam_deferred_'+result['seal'],bounded=False)


def _render_sensitivity(result,comparison):
    st.subheader(result['title'])
    st.write(result['summary'])
    document=result['document']
    evidence=document['evidence']
    variable=comparison['input']['key']
    names={'exposure':('인구가중 연평균 PM2.5','µg/m³'),'risk':('위험비','배/10µg/m³'),
           'valuation':('통계적 사망위험 가치','백만원/명 · 2024년 가격')}

    def compare():
        label,unit=names[variable]
        st.caption(f"{label} · {comparison['original']:,.4g} → {comparison['input']['value']:,.4g} {unit} · 사용자 가정")
        values=[]
        for row in result['tables']['건강 입력 민감도']:
            precision='+,.2f' if row['비교']=='변화' else ',.2f'
            values.append({key:format(value,precision) if isinstance(value,float) else value for key,value in row.items()})
        _table(values,height=132,row_height=24)
        st.caption('65세 이상 뇌혈관 사망 · 연간 중심값 · 회피 사망의 음수는 기대 사망 증가')

    def fixed():
        from clicomap.reporting.model_input_policy import rows as input_rows

        _table(input_rows(result),height=162,row_height=26)
        st.caption('시설의 감축량이나 예산을 바꿀 때는 해당 정책 조건에서 만든 농도 모의 쌍이 필요합니다.')

    def sources():
        for limitation in result['limitations'][-3:]:
            st.write(limitation)
        _sources(evidence)

    _panels([('가정 비교',compare),('고정 입력과 작용',fixed),('근거·범위',sources)],'cw_iam_sensitivity_'+result['seal'])
