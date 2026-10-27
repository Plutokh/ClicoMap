"""Question → supported service → constraints → finite recommendation → exports."""
from datetime import date
import pandas as pd
import streamlit as st
from clicomap.assistant.demo import suggest
from clicomap.planning.policy_demo import assess,SERVICES,OBJECTIVES
from clicomap.planning.documents import fingerprint,dumps
from clicomap.reporting.policy_demo import summary,rows,html_report,csv_report
from . import planning_data as data

EXAMPLE='울산 남구에서 예산5천만원 안에 이틀 동안 차량 운행제한과 사업장 가동조정을 비교해서 가장 많이 줄일 정책을 찾아줘'
LONG_EXAMPLE='울산 남구에서 향후3년 예산10억원으로 전기차 전환과 산업 저감시설의 경제성을 비교해줘'


def _initial(group,example=False):
    kinds=[k for k,v in SERVICES.items() if v['group']==group]
    return [dict(id=chr(65+i),name=SERVICES[k]['label'],policy=SERVICES[k]['label'],reduction_pct=[10.,20.][i] if example else None,
        active_days=2,investment=[5.,10.][i] if example else None,operating=[5.,8.][i] if example else None,
        savings=0. if example else None,source='설명용 가정 · 실제 사업비/실현효과 아님' if example else '') for i,k in enumerate(kinds)]


def render(config=None,use_llm=False):
    st.subheader('예산과 목표에 맞는 후보 찾기')
    st.write('질문을 입력하고 같은 지역·기간의 후보를 비교하세요. 예산과 목표를 충족한 입력 후보 중 추천안을 찾습니다.')
    st.info('현재 비교 서비스: 단기 — 차량 운행제한·사업장 가동조정 / 장기 — 전기차 전환·산업 저감시설. NOx 감축량과 비용을 비교합니다.')
    st.caption('그 밖의 보일러·히트펌프·육상전력·실내 정화·VOC 등 세부 모델은 기존 정책 분석에서 조건별로 검토할 수 있습니다. 서로 다른 지표를 한 순위로 합치지 않습니다.')
    try:
        geo,capss,_,_=data.load_inputs()
        if geo is None or capss is None or capss.empty:raise ValueError('지역 배출자료가 없습니다.')
    except (OSError,ValueError,KeyError) as exc:st.info('비교 자료를 준비하세요: '+str(exc));return
    regions=[dict(code=r.sgg_code,name=r.sido_name+' '+r.sgg_short_name) for r in geo.itertuples()]
    a,b=st.columns(2)
    chosen=None
    if a.button('단기 예산 비교 예시',key='demo_short_example'):chosen=EXAMPLE
    if b.button('장기 경제성 비교 예시',key='demo_long_example'):chosen=LONG_EXAMPLE
    with st.form('demo_question_form'):
        question=st.text_area('비교하고 싶은 정책과 제약조건',max_chars=4000,key='demo_question_text',placeholder=EXAMPLE)
        submitted=st.form_submit_button('질문에서 비교 조건 찾기')
    if submitted and question.strip():chosen=question
    if chosen:
        try:
            intake=suggest(chosen,regions,use_llm=use_llm,config=config)
            for key in list(st.session_state):
                if key.startswith('dc_'):del st.session_state[key]
            st.session_state['demo_intake']=intake
            st.session_state.update(dc_confirmed=False,dc_source='',dc_minimum=None,dc_discount=3.,
                dc_base=int(max(capss.year)),dc_start=date(int(max(capss.year))+1,1,1),
                dc_first_year=int(max(capss.year))+1,dc_price_year=2026)
        except ValueError as exc:st.error(str(exc))
    intake=st.session_state.get('demo_intake')
    if not intake:st.caption('API 키 없이 예시나 자유 문장으로 시작할 수 있습니다. 효과·비용은 다음 단계에서 직접 확인합니다.');return
    st.write(intake['question'])
    st.caption('AI가 정리한 조건을 확인하세요.' if intake['interpreter']=='compatible_llm' else '질문에서 찾은 조건을 확인하세요. 필요한 내용은 직접 수정할 수 있습니다.')
    for warning in intake['warnings']:st.info(warning)
    fields=intake['fields']
    defaults=dict(group=fields.get('group'),region=fields.get('region'),days=fields.get('days',2),
        years=fields.get('years',3),budget=fields.get('budget_million'),objective=fields.get('objective','max_reduction'))
    for key,value in defaults.items():st.session_state.setdefault('dc_'+key,value)
    st.subheader('1. 비교 범위·목표 확인')
    a,b,c=st.columns(3)
    group=a.selectbox('평가 유형',['short','long'],index=None,format_func=lambda k:'단기 실행' if k=='short' else '장기 투자',key='dc_group')
    if group is None:
        st.info('지원하는 비교 분야가 문장에서 확정되지 않았습니다. 현재 서비스 중 검토할 단기/장기 유형을 직접 선택하세요. 다른 정책의 효과로 자동 치환하지 않습니다.')
        return
    names={r['code']:r['name'] for r in regions}
    region=b.selectbox('대상 시군구',list(names),index=None,format_func=names.get,key='dc_region')
    base=c.selectbox('CAPSS 배출 기준연도',sorted(map(int,capss.year.unique()),reverse=True),key='dc_base')
    if st.session_state.get('dc_rows_group')!=group:
        st.session_state['dc_rows_group']=group;st.session_state['dc_rows']=_initial(group)
        st.session_state['demo_editor_revision']=st.session_state.get('demo_editor_revision',0)+1
        st.session_state['dc_revision']=st.session_state['demo_editor_revision']
    a,b,c=st.columns(3)
    if group=='short':
        start=a.date_input('평가 시작일',value=date(base+1,1,1),key='dc_start')
        days=b.number_input('평가기간 일수',1,30,key='dc_days');years=1
    else:
        first=a.selectbox('평가 시작연도',list(range(base+1,base+6)),key='dc_first_year')
        st.session_state['dc_years']=min(st.session_state.get('dc_years',3),base+6-first)
        years=b.number_input('평가 연수',1,min(5,base+6-first),key='dc_years')
        start=date(first,1,1);days=1
    price=c.number_input('공통 가격연도',2000,2100,value=2026,key='dc_price_year')
    a,b,c=st.columns(3)
    budget=a.number_input('기간 전체 총지출 한도 (백만원)',min_value=0.,value=None,key='dc_budget')
    minimum=b.number_input('최소 NOx 감축 목표 (t)',min_value=0.,value=None,key='dc_minimum')
    discount=c.number_input('실질 할인율 (%)',0.,100.,value=3.,key='dc_discount')
    objective=st.selectbox('추천 기준',list(OBJECTIVES),format_func=OBJECTIVES.get,key='dc_objective')
    st.caption('시작일·기간·할인율은 확인용 출발값입니다. 연간 재고를 유지하는 조건부 비교이며 미래 배출 예보가 아닙니다. 예산은 절감액을 빼기 전 총지출입니다.')
    st.subheader('2. 후보와 비용 가정')
    st.caption('감축률은 부문 전체의 순감축 목표입니다. 전기차 대수·시설 보급률에서 실효과를 예측한 값이 아닙니다. 초기비용은1회, 반복비/절감은 단기에는 시행일당·장기에는 연간 백만원입니다. 빈칸은 미확보,0은 명시적 무비용 가정입니다.')
    if st.button('설명용 가정으로 두 후보 채우기',key='demo_fill_assumptions'):
        st.session_state['dc_rows']=_initial(group,True)
        st.session_state['dc_source']='설명용 가정 · 공공 집행비 관점의 조건부 비교 · 실제 사업비와 정책효과 미검증'
        if group=='short':
            for row in st.session_state['dc_rows']:row['active_days']=min(2,days)
        st.session_state['demo_editor_revision']=st.session_state.get('demo_editor_revision',0)+1
        st.session_state['dc_revision']=st.session_state['demo_editor_revision']
    allowed=[v['label'] for k,v in SERVICES.items() if v['group']==group]
    edited=st.data_editor(pd.DataFrame(st.session_state['dc_rows']),num_rows='dynamic',hide_index=True,
        key='dc_editor_'+str(st.session_state['dc_revision']),column_config={
            'id':st.column_config.TextColumn('후보ID'),'name':st.column_config.TextColumn('후보명'),
            'policy':st.column_config.SelectboxColumn('정책 종류',options=allowed),
            'reduction_pct':st.column_config.NumberColumn('부문 순감축 목표 (%)',min_value=0.,max_value=100.),
            'active_days':st.column_config.NumberColumn('시행일수(단기)',min_value=1,max_value=30,step=1),
            'investment':st.column_config.NumberColumn('초기비 (백만원)',min_value=0.),
            'operating':st.column_config.NumberColumn('반복 운영비 (백만원)',min_value=0.),
            'savings':st.column_config.NumberColumn('반복 절감액 (백만원)',min_value=0.),
            'source':st.column_config.TextColumn('비용·효과 근거/가정')})
    candidates=[]
    for row in edited.to_dict('records'):
        row={k:None if pd.isna(v) else v for k,v in row.items()}
        row['policy']={v['label']:k for k,v in SERVICES.items()}.get(row.get('policy'),row.get('policy'))
        if row.get('active_days') is not None and float(row['active_days']).is_integer():row['active_days']=int(row['active_days'])
        candidates.append(row)
    source=st.text_input('지역·기간·비용 관점과 적용 가정',key='dc_source',placeholder='예: 공공 집행비 관점, 동일 기준연도 불변가격, 실제 감축효과 미검증')
    confirmed=st.checkbox('예시·직접 입력한 효과와 비용은 가정이며, 추천은 입력 후보 안의 조건부 비교임을 확인했습니다.',key='dc_confirmed')
    request=dict(question=intake['question'],group=group,region=region,region_name=names.get(region,''),
        base_year=base,start=start.isoformat(),days=days,years=years,budget_million=budget,minimum_tonnes=minimum,
        discount_pct=discount,price_year=price,objective=objective,source_note=source,confirmed=confirmed,candidates=candidates)
    versions=data.data_versions('emissions',None)
    current=fingerprint(dict(request=request,versions=versions))
    if st.button('조건을 확인하고 후보 비교',type='primary',key='demo_calculate'):
        st.session_state.pop('dc_record',None)
        try:
            st.session_state['dc_record']=assess(capss,request,versions)
            st.session_state['dc_record_input']=current
        except (ValueError,TypeError,KeyError) as exc:st.error(str(exc))
    record=st.session_state.get('dc_record')
    if record:
        st.subheader('3. 후보 중 추천과 경제성 비교')
        if st.session_state.get('dc_record_input')!=current:st.info('조건이나 자료가 바뀌었습니다. 다시 비교하면 새 보고서를 받을 수 있습니다.');return
        st.write(summary(record))
        st.dataframe(rows(record),hide_index=True,width='stretch',column_config={
            'NOx감축_t':st.column_config.NumberColumn('NOx 감축량 (t)',format='%.3f'),
            '총지출_백만원':st.column_config.NumberColumn('총지출 (백만원)',format='%.2f'),
            '순현재비용_백만원':st.column_config.NumberColumn('순현재비용 (백만원)',format='%.2f'),
            '감축t당_백만원':st.column_config.NumberColumn('감축량당 비용 (백만원/t)',format='%.2f')})
        st.caption(record['limitation'])
        with st.expander('추천 이유·미산출·계산 근거'):
            st.write('먼저 예산·감축 목표를 확인하고, 충족한 후보 중 선택한 지표로 비교합니다. 동률이면 공동 추천합니다. 비용이 부족한 후보는 경제성 순위를 확정하지 않습니다.')
            st.write(record['cost_basis']);st.dataframe(record['baseline'],hide_index=True)
            st.write('배출-농도 반응·건강편익·전체 사회적 비용편익은 미산출입니다. 실제 지출·검증된 효과를 확보하면 가정 입력을 교체해 비교하세요.')
        a,b,c=st.columns(3)
        a.download_button('후보 비교 HTML',html_report(record),'policy-comparison.html','text/html',key='demo_html')
        b.download_button('후보 비교 CSV',csv_report(record),'policy-comparison.csv','text/csv',key='demo_csv')
        c.download_button('후보 비교 JSON',dumps(record),'policy-comparison.json','application/json',key='demo_json')
