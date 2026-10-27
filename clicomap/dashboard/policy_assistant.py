"""Question → explicit conditions → deterministic results → portable report."""
from copy import deepcopy
from datetime import date, timedelta

import streamlit as st

from clicomap.planning.contracts import PlanningInputs
from clicomap.planning.documents import dumps, fingerprint
from clicomap.reporting.assistant_report import (freeze_result, summary, report_html,
                                                metrics_csv, display_value, STATUS)
from . import planning_data as data

EXAMPLE = '서울 강남구에서 차량통행을 이틀 간 규제한다고 했을 때 드는 비용과 건강 편익 알려줘'
MODEL_NOTES = [
    '육상전력: 나라호2019~2023년 전력·요금 기록을 먼저 확인합니다. 같은 전력량의 발전기 비교는 저부하점·정격연비·제조사 부분부하곡선 전용 가정을 분리합니다. 연료율은 출력×구간보간 연비로 부하에 단순 비례하지 않지만,NOx는 별도 고정계수이며 PM2.5·건강편익·전체 운영비는 미연결입니다.',
    'VOC 용제 전환: 공개 사업의 연도·코호트별 산정값과 표시 입력 재계산을 구분합니다. 별도 시나리오는 L×g/L 또는kg×함유질량%로 구한 VOC량에 명시한 공기배출분율을 곱하는 선형 물질수지입니다. VOC총량을 비선형 대기화학·PM2.5/오존·건강 반응으로 자동 변환하지 않습니다.',
    '조리매연: 국내5음식점의 장치 전후 농도쌍과 발표 제거율을 회차별로 보존합니다. 별도 물질수지는 발생량×후드포집×덕트전달×장치제거의 분율 곱셈이며,일반 비선형 조리·유지관리 반응모델이 아닙니다. 연결 식탁 수를 포집률로 쓰지 않고 실외농도·건강·실제비용은 미확보로 둡니다.',
    '도로 청소: 국내 수거 관측의 미사·청소차거리·부피입도와 재비산 배출을 구분합니다. 별도 건조 포장도로 시나리오는 노면미사^0.91×전체통행 평균중량^1.02의 미국 경험식 전용 가정이며, 수거량을 배출감축으로 자동 변환하거나 살수·재축적·국내 인과효과를 추정하지 않습니다.',
    '난방 용량 검토: 구간별 일정 부하에서 기종의 보고 능력·대수로 공급 상한을 두고 보조열원·미공급열을 나눕니다. 능력/전력쌍의 등가운전 가정이며 실제 비선형 부분부하·날씨 예측은 아닙니다. 양쪽이 전체 수요를 충족할 때만 동일서비스 에너지비 차이를 표시합니다.',
    '액비순환 실증 검토: 같은 국내 시설의 가을 감축·여름 증가 관측과 가을 환기3구간을 나누어 조회합니다. 조건 사이 보간·일반 감축률은 없으며,활동량 확장은 명시한 두수·시간의 비례 가정입니다. 다른 계절·구간에는 자동 전용하지 않습니다.',
    '돈사 관측·조건 비교: 같은 기준의 실제 유량과 유입/배기 농도 차를 구간별로 곱해 적분합니다. NH3의 온도·압력 기준을 명시하며 농도감소를 질량감축으로 치환하지 않습니다. 사료·설비 개입의 인과효과나2차PM 반응 예측은 미연결입니다.',
    '실내 정화 운전: 외기·환기·유효CADR·발생원·체류 여부가 달라지는 구간의 지수해와 시간적분을 이어 계산합니다. 평균CADR의 단순 비율 계산과 다르며 완전혼합·구간별 일정 조건의 가정입니다. 국내 실험공간의 체적은 명시적으로 선택할 때만 대용 연결합니다.',
    '히트펌프 난방 전환: 인증목록의 조건별 COP와 온수보일러 HHV효율에 유효열량 보존식을 적용합니다. COP의 역수 관계를 사용하며, 시험조건을 일반 날씨곡선·현장 연간COP로 보간하지 않습니다. 부대전력·가격·배출 근거가 부족한 순비용·순배출은 미산출로 남깁니다.',
    '산업용 보일러 부하 비교: 2015년 LB-800 검사사본6점의 범위 내 구간 선형 보간입니다. 같은 열공급 비교의 효율은 사용자 가정이며 일반 비선형 연소모델·현장 감축 검증과 구분합니다.',
    '차량군 방식: 검토된 차종·연료·제작연월·기온별 속도 함수에 실제 또는 명시한 대용 주행거리를 연결합니다. 속도별 VKT 가중 합·열화·물질별 장치 효율을 적용하며 열간 배기관 NOx·PM2.5만 산출합니다.',
    '배출량: 연간 도로 NOx 재고를 일별로 균등 배분하고 대상 비중·제외율·준수율·주행 감소·시간대 활동 비중을 곱합니다. 각 비율에는 비례하는 산술 모형이며 교통망 시뮬레이션이 아닙니다.',
    '일정: 실제 시행일과 운영시간을 반영합니다. 시간대 활동 비중은 운영시간/24와 다르므로 별도 근거가 필요합니다. 우회 운행·혼잡·속도·대체 교통의 반응은 자동 추정하지 않습니다.',
    '농도: 참고 건강평가의 배출→PM2.5 변환은 검증되지 않은 선형 가정입니다. NOx와 PM2.5의 대기화학을 재현하지 않습니다.',
    '건강: 당일·전일 평균 농도와 지수형 위험함수를 적용하고 종료 다음 날 지연효과를 포함합니다. 함수가 비선형이어도 입력 농도 가정의 실증 타당성이 확보되는 것은 아닙니다.',
    '정책 적용의 정밀도를 높이려면 차량군별 활동·속도·배출계수, 실제 준수율·우회량, 정책에 대응하는 검증된 대기모형, 지역별 단기 건강·비용 자료가 필요합니다.',
]


def _accept_question(question, regions, use_llm,context_mode='new'):
    from clicomap.assistant.language import interpret
    prior = deepcopy(st.session_state.get('assistant_intake'))
    if prior:
        old_question=st.session_state.get('assistant_question','')
        prior['question_goal']=st.session_state.get('assistant_goal_'+fingerprint(old_question),prior.get('question_goal','scenario'))
        if prior['question_goal']=='historical_review' and st.session_state.get('qh_question')==old_question:
            for target,key in [('region','qh_region'),('start','qh_start'),('days','qh_days')]:
                value=st.session_state.get(key)
                if value is None:prior['fields'].pop(target,None)
                else:prior['fields'][target]=value.isoformat() if target=='start' else value
    connection=st.session_state.get('assistant_llm_connection')
    extra={'llm_config':connection} if connection is not None else {}
    intake = interpret(question, regions, previous=prior, use_llm=use_llm,context_mode=context_mode,**extra)
    context=intake['context']
    if context['resolved_mode']=='new' or context['scope_changed'] or context['calendar_unresolved']:
        prefixes=('as_','vc_','bl_','hc_','hd_','du_','ck_','vl_','iq_','ff_','fi_','sp_','proposal_','qh_')
        for key in list(st.session_state):
            if key.startswith(prefixes):del st.session_state[key]
        if context['resolved_mode']=='new':st.session_state.pop('assistant_emissions_method',None)
    st.session_state['assistant_intake'] = intake
    st.session_state['assistant_question'] = question
    st.session_state['assistant_goal_'+fingerprint(question)]=intake['question_goal']
    st.session_state['assistant_record'] = None
    st.session_state['bl_record'] = None
    st.session_state['bl_confirmed'] = False
    st.session_state['hc_record'] = None
    st.session_state['hc_confirmed'] = False
    st.session_state['hd_record'] = None
    st.session_state['hd_confirmed'] = False
    st.session_state['du_record'] = None
    st.session_state['du_confirmed'] = False
    st.session_state['ck_record'] = None
    st.session_state['ck_confirmed'] = False
    st.session_state['vl_record'] = None
    st.session_state['vl_confirmed'] = False
    st.session_state['iq_record'] = None
    st.session_state['iq_confirmed'] = False
    st.session_state['ff_record'] = None
    st.session_state['ff_confirmed'] = False
    st.session_state['fi_record'] = None
    st.session_state['fi_confirmed'] = False
    st.session_state['sp_record'] = None
    st.session_state['sp_confirmed'] = False
    for field in ('region', 'start', 'days', 'target_group', 'target_share', 'restriction', 'compliance'):
        if field not in intake['fields']:
            st.session_state['as_' + field] = '' if field == 'target_group' else None
    for field, value in intake['fields'].items():
        if field == 'start' and value:
            value = date.fromisoformat(value)
        if field=='days' and intake['question_goal']=='historical_review' and value>30:value=None
        st.session_state['as_' + field] = value
    # Switching policy mechanisms must not retain an executable vehicle result.
    if intake['policy_kind'] != 'vehicle_restriction':
        st.session_state['assistant_record'] = None


def _proposal(text):
    from clicomap.assistant.policies import POLICY_IDEAS, proposal_document
    from clicomap.dashboard.policy_discovery import render as render_discovery
    render_discovery(text)
    st.info('이 정책의 작동 방식은 별도 검토가 필요합니다. 기존 차량 규제의 감축률로 자동 치환하지 않습니다.')
    st.caption('추가로 검토할 정책: ' + ' · '.join(POLICY_IDEAS))
    with st.form('assistant_proposal_form'):
        labels = dict(name='정책 이름', objective='달성하려는 목표', mechanism='정책 수단과 작동 방식',
                      target='대상 지역·차량·시설·집단', schedule='기간·요일·시간대',
                      exceptions='예외·면제 대상', rebound='우회·대체 이동·반동효과', evidence='효과·비용 근거와 보유 자료')
        details = {key: st.text_area(label, key='proposal_' + key, max_chars=2000)
                   for key, label in labels.items()}
        save = st.form_submit_button('정책 제안 정리하기')
    if save:
        try:
            st.session_state['assistant_proposal'] = proposal_document(text, details)
        except ValueError as exc:
            st.error(str(exc))
    proposal = st.session_state.get('assistant_proposal')
    if proposal and proposal.get('text') == text:
        st.write('추가 검토에 필요한 자료')
        for item in proposal['required_evidence']:
            st.write('• ' + item)
        st.download_button('정책 제안 JSON 다운로드', dumps(proposal), 'policy-proposal.json',
                           'application/json', key='assistant_proposal_download')


def _conditions(intake, geo, capss):
    st.subheader('2. 계산 조건 확인')
    st.caption('빈 항목을 채워 주세요. 날짜·규제 강도는 임의로 채우지 않습니다. 비용을 비워 두면 미산출로 표시합니다.')
    fields = intake['fields']
    names = dict(zip(geo.sgg_code, geo.sido_name + ' ' + geo.sgg_short_name))
    for key, default in dict(region=None, start=None, days=None, target_group='', target_share=None,
                             restriction=None, compliance=None, excluded=0., daily_start_hour=0,
                             daily_end_hour=24, time_share=100.).items():
        st.session_state.setdefault('as_' + key, fields.get(key, default))
    with st.container(border=True,key='assistant_conditions'):
        a, b, c = st.columns(3)
        region = a.selectbox('시군구', list(names), index=None, format_func=names.get,
                             placeholder='지역을 선택하세요', key='as_region')
        start = b.date_input('시행 시작일', value=None, key='as_start')
        days = c.number_input('연속 시행 일수', min_value=1, max_value=30, value=None, step=1, key='as_days')
        target = st.text_input('대상 차량군', key='as_target_group', placeholder='예: 지역 내 도로 차량 전체', max_chars=200)
        a, b, c = st.columns(3)
        share = a.number_input('대상 차량의 도로 배출 비중 (%)', 0., 100., value=None, key='as_target_share')
        restriction = b.number_input('준수 차량의 주행 감소 (%)', 0., 100., value=None, key='as_restriction')
        compliance = c.number_input('규제 준수율 (%)', 0., 100., value=None, key='as_compliance')
        st.caption('차량 대수 비율과 배출 비중은 다를 수 있습니다. 2부제의 주행 감소도 실제 이행·대체 운행에 따라 달라집니다.')
        with st.expander('운영시간·제외 대상·배출 기준자료'):
            a, b = st.columns(2)
            excluded = a.number_input('대상 중 면제·제외 비율 (%)', 0., 100., key='as_excluded')
            time_share = b.number_input('운영시간대의 일일 주행 활동 비중 (%)', 0., 100., key='as_time_share')
            a, b = st.columns(2)
            hour_start = a.number_input('시작 시각', 0, 23, key='as_daily_start_hour')
            hour_end = b.number_input('종료 시각', 1, 24, key='as_daily_end_hour')
            years = sorted(map(int, capss.year.unique()), reverse=True)
            base_year = st.selectbox('CAPSS 재고 기준연도', years, key='as_base_year')
            st.caption('미래 시행일에도 위 재고를 기준으로 비교합니다. 최신 실시간 배출량 또는 미래 농도 예보가 아닙니다. 연간 재고는 일별 균등 배분입니다.')
            if base_year == 2020:
                notice=capss.attrs.get('capss_2020',{}).get('notice')
                if notice:st.caption(notice)
        source_note = st.text_area('대상 비중·주행 감소·준수율의 근거 또는 가정', max_chars=3000, key='as_source_note')
        with st.expander('공공 집행비 입력 · 실제 지출과 구분', expanded=True):
            a, b, c = st.columns(3)
            fixed = a.number_input('추가 준비비 (백만원)', min_value=0., value=None, key='as_cost_fixed')
            daily = b.number_input('시행일당 추가 운영비 (백만원)', min_value=0., value=None, key='as_cost_daily')
            price_year = c.number_input('비용 가격 기준연도', 2000, 2100, value=2024, key='as_price_year')
            cost_source = st.text_input('비용 근거·포함 범위 (0이면 제외·무비용 사유)', max_chars=2000, key='as_cost_source')
            st.caption('총액 = 준비비 + 일당 운영비 × 시행일. 입력 금액은 시나리오 가정으로 표시합니다. 타 지역 연간 예산을 이틀 비용으로 나누어 사용하지 않습니다. 민간 손실·전체 사회적 비용은 포함하지 않습니다.')
        health = st.checkbox('선형 농도 환산 가정에 따른 단기 건강 참고값 포함', key='as_health')
        st.caption('건강 참고값은 실제 정책효과가 아닙니다. 실제 농도반응 자료가 없으면 기본 결과는 미산출입니다.')
        from clicomap.data_access.population import population_context
        try:
            pop = population_context(region) if region else None
        except (OSError, ValueError, KeyError):
            pop = None
        if pop:
            st.caption(f'보유 인구자료: {names[region]} {pop["total"]:,}명 · {pop["reference_date"]} · {pop["source"]}')
        else:
            st.caption('선택 지역의 인구자료가 없으면 건강 참고값을 계산하지 않습니다.')
        transfer = st.number_input('배출 1,000 t/년 상당 감축당 PM2.5 감소 가정 (µg/m³)', 0., 100., value=1., key='as_pm_transfer')
        confirmed = st.checkbox('입력한 비율·비용·농도 환산이 적용 가정이며 실제 정책효과 검증과 다름을 확인했습니다.', key='as_confirmed')
        submitted = st.button('이 조건으로 계산하기', type='primary',key='assistant_calculate')
    spec = dict(region=region, region_name=names.get(region, ''), start=start.isoformat() if start else None,
                days=days, base_year=base_year, target_group=target, target_share=share,
                restriction=restriction, compliance=compliance, excluded=excluded, daily_start_hour=hour_start,
                daily_end_hour=hour_end, time_share=time_share, source_note=source_note,
                cost_fixed=fixed, cost_daily=daily, cost_source=cost_source, price_year=price_year,
                health_mode='illustrative' if health else 'none', population=float(pop['total']) if pop else None,
                population_source=(f'{pop["source"]} · {pop["reference_date"]} · {pop["source_url"]} · SHA256 {pop["source_hash"]}' if pop else ''),
                pm25_per_1000_tpy=transfer, assumptions_confirmed=confirmed,
                question=st.session_state.get('assistant_question', ''))
    if start and days:
        st.caption(f'시행기간: {start} ~ {start + timedelta(days=days - 1)} · {days}개 연속 달력일, 주말 포함')
    return spec, submitted


def _record_current(record,spec,historical_context,requested_targets):
    from clicomap.data_access.question_history import answer_scope_source
    return bool(record and fingerprint(spec)==fingerprint(record['result']['request']) and
        st.session_state.get('assistant_input_revisions')==data.input_revision() and
        fingerprint(record.get('historical_context'))==fingerprint(historical_context) and
        record.get('answer_scope',{}).get('requested_targets')==requested_targets and
        record.get('answer_scope_source')==answer_scope_source())


def render():
    st.title('질문으로 정책 비교하기')
    st.write('정책을 문장으로 설명하면 조건을 확인하고, 보유 자료에 기반한 계산과 참고 가정을 구분해 보고서로 정리합니다.')
    from .llm_settings import render as render_llm_settings
    connection=render_llm_settings()
    st.session_state['assistant_llm_connection']=connection
    use_llm=st.toggle('AI로 질문 이해하기',value=False,disabled=connection is None,key='assistant_use_llm',
        help='AI 연결 설정에서 연결 정보를 입력하세요. 질문의 조건을 정리하고 계산은 확인한 입력으로 수행합니다.')
    use_llm=bool(use_llm and connection is not None)
    if 'assistant_workflow' not in st.session_state and st.query_params.get('demo')=='1':
        st.session_state['assistant_workflow']='정책 후보·경제성 비교'
    def open_comparison():st.session_state['assistant_workflow']='정책 후보·경제성 비교'
    st.button('빠른 정책 비교 시작',key='assistant_open_comparison',on_click=open_comparison)
    flow=st.radio('분석 방식',['기존 정책 분석','정책 후보·경제성 비교'],horizontal=True,key='assistant_workflow')
    if flow=='정책 후보·경제성 비교':
        from .policy_demo import render as render_comparison
        render_comparison(connection,use_llm)
        return
    with st.expander('현재 계산 모델은 얼마나 정밀한가요?'):
        for note in MODEL_NOTES:
            st.write(note)
    geo = capss = edges = weather = None
    input_error = ''
    try:
        geo, capss, edges, weather = data.load_inputs()
        if capss is None or edges is None or capss.empty or edges.empty:
            input_error = '계산에 필요한 지역 배출자료와 공간자료를 먼저 준비해 주세요.'
    except (OSError, ValueError, KeyError) as exc:
        input_error = '계산 자료를 불러오지 못했습니다: ' + str(exc)
    regions = [] if geo is None else [dict(code=r.sgg_code, name=r.sido_name + ' ' + r.sgg_short_name) for r in geo.itertuples()]
    st.caption('현재 해석: ' + ('설정된 LLM' if use_llm else '로컬 문장 해석 · 지원 표현 밖의 조건은 직접 확인'))
    st.subheader('1. 정책 질문 입력')
    a,b,c,d = st.columns(4)
    if a.button('강남구 이틀 차량규제 예시', key='assistant_example'):
        _accept_question(EXAMPLE, regions, use_llm)
    if b.button('산업용 보일러 부하 비교 예시', key='assistant_boiler_example'):
        from clicomap.assistant.boiler import EXAMPLE as boiler_example
        _accept_question(boiler_example, regions, use_llm)
    if c.button('히트펌프 난방 전환 예시', key='assistant_heating_example'):
        from clicomap.assistant.heating import EXAMPLE as heating_example
        _accept_question(heating_example, regions, use_llm)
    if d.button('실내 청정 운전 예시', key='assistant_indoor_example'):
        from clicomap.assistant.indoor import EXAMPLE as indoor_example
        _accept_question(indoor_example, regions, use_llm)
    if st.button('돈사 암모니아 수지 예시', key='assistant_farm_example'):
        from clicomap.assistant.farm_flux import EXAMPLE as farm_example
        _accept_question(farm_example, regions, use_llm)
    if st.button('도로 청소 관측·재비산 예시',key='assistant_road_dust_example'):
        from clicomap.assistant.road_dust import EXAMPLE as road_dust_example
        _accept_question(road_dust_example,regions,use_llm)
    if st.button('조리매연 관측·포집·장치 예시',key='assistant_cooking_example'):
        from clicomap.assistant.cooking import EXAMPLE as cooking_example
        _accept_question(cooking_example,regions,use_llm)
    if st.button('VOC 도료·용제 전환 예시',key='assistant_voc_example'):
        from clicomap.assistant.voc import EXAMPLE as voc_example
        _accept_question(voc_example,regions,use_llm)
    if st.button('선박 육상전력 기록·비교 예시', key='assistant_shore_example'):
        from clicomap.assistant.shore_power import EXAMPLE as shore_example
        _accept_question(shore_example, regions, use_llm)
    with st.form('assistant_question_form', clear_on_submit=True):
        question = st.text_area('정책 질문 또는 조건 변경', placeholder=EXAMPLE, max_chars=4000, key='assistant_question_text')
        context_mode='auto'
        if st.session_state.get('assistant_intake'):
            context_mode=st.selectbox('이전 조건 처리',['auto','new','followup'],
                format_func=lambda value:{'auto':'자동 구분','new':'새 질문으로 시작','followup':'이전 조건 수정'}[value],key='assistant_context_mode')
            st.caption('새 질문은 이전 가정을 비웁니다. 나흘·준수율 변경 같은 후속 수정은 이어 쓸 수 있으며 아래에서 직접 확인합니다.')
        ask = st.form_submit_button('질문 해석하기')
    if ask and question.strip():
        try:
            _accept_question(question, regions, use_llm,context_mode=context_mode)
        except (ValueError, TypeError) as exc:
            st.error('질문을 확인해 주세요: ' + str(exc))
    intake = st.session_state.get('assistant_intake')
    if intake is None:
        st.info('예시를 누르거나 지역·정책·기간을 입력해 주세요. 다른 정책도 자유롭게 제안할 수 있습니다.')
        return
    st.write(st.session_state.get('assistant_question', ''))
    for message in intake['warnings']:
        st.info(message)
    from clicomap.reporting.question_context import description as context_description,rows as context_rows
    if intake.get('context'):
        st.caption(context_description(intake['context']))
        inherited=context_rows(intake['context'])
        if inherited:
            with st.expander('문장 해석에서 이어 쓴 조건'):
                st.table(inherited);st.caption('실제 계산·관측 조회의 확정 조건과 구분합니다. 지역이나 차량군이 바뀌면 이전 비율·비용 근거를 다시 입력해야 합니다.')
    from clicomap.assistant.language import default_question_goal
    goals=['scenario','historical_review']
    goal=st.radio('이번 질문의 목적',goals,index=goals.index(intake.get('question_goal',default_question_goal(st.session_state['assistant_question']))),
        format_func=lambda value:'계획·가정의 비용·효과 비교' if value=='scenario' else '지난 조치의 공고·관측 검토',
        key='assistant_goal_'+fingerprint(st.session_state['assistant_question']),horizontal=True)
    intake['question_goal']=goal
    st.caption('공고·발령의 과거 검토가 명확한 표현은 관측 검토를 추천합니다. 목적을 직접 바꿀 수 있으며 수치나 정책 조건을 자동 설정하지 않습니다.')
    # Preserve hidden values and re-send them before widgets mount again.
    prefixes=('as_','vc_','bl_','hc_','hd_','du_','ck_','vl_','iq_','ff_','fi_','sp_','proposal_',
        'assistant_boiler_route_','assistant_cooking_route_','assistant_voc_route_',
        'assistant_dust_route_','assistant_farm_route_','assistant_indoor_route_','assistant_shore_route_','answer_targets_')
    if goal=='historical_review':
        # Keep the editor's returned rows as new input data, never assign its widget state.
        for snapshot,rows,revision in [('ff_snapshot_rows','ff_rows','ff_revision'),
                                       ('iq_snapshot_segments','iq_segments','iq_editor_revision')]:
            if snapshot in st.session_state:
                st.session_state[rows]=st.session_state.pop(snapshot)
                st.session_state[revision]=st.session_state.get(revision,0)+1
    for key in list(st.session_state):
        ephemeral=(key.endswith(('_calculate','_example','_html','_csv','_json')) or
                   (key.startswith(('ff_editor_','iq_editor_')) and key.rsplit('_',1)[-1].isdigit()))
        if not ephemeral and (key.startswith(prefixes) or key=='assistant_emissions_method'):
            st.session_state[key]=st.session_state[key]
    from clicomap.assistant.shore_power import is_candidate as shore_candidate
    if goal == 'historical_review' and shore_candidate(st.session_state['assistant_question']):
        st.session_state['assistant_record'] = None
        from .shore_power import render as render_shore
        render_shore(st.session_state['assistant_question'], observations_only=True)
        return
    from .question_history import render as render_history
    from .question_requirements import select_targets,render as render_scope
    review_targets=select_targets(st.session_state['assistant_question'],'historical_review') if goal=='historical_review' else None
    historical_context=render_history(st.session_state['assistant_question'],intake,regions,review=goal=='historical_review',requested_targets=review_targets)
    if goal=='historical_review':
        st.session_state['assistant_record']=None
        if historical_context is None:st.info('지역·날짜·일수를 확인하거나 실제 공고 사례를 명시적으로 선택한 뒤 관측을 조회해 주세요.')
        st.caption('이 목적에서는 공고·관측 근거를 검토합니다. 실제 이행 강도·정책 인과효과·전체 비용·건강편익을 가정 계산으로 채우지 않습니다. 계획을 비교하려면 위에서 가정 비교를 선택하세요.')
        return
    from clicomap.assistant.cooking import is_candidate as cooking_candidate
    if cooking_candidate(st.session_state['assistant_question']):
        cooking_route=st.radio('조리매연 질문의 분석 경로',['장치 관측·포집 물질수지 검토','다른 정책 검토'],
            key='assistant_cooking_route_'+fingerprint(st.session_state['assistant_question']),horizontal=True)
        if cooking_route=='장치 관측·포집 물질수지 검토':
            from .cooking import render as render_cooking
            render_cooking(st.session_state['assistant_question'])
            return
    from clicomap.assistant.voc import is_candidate as voc_candidate
    if voc_candidate(st.session_state['assistant_question']):
        voc_route=st.radio('VOC 질문의 분석 경로',['사업 산정·용제 물질량 검토','대기반응·다른 정책 검토'],
            key='assistant_voc_route_'+fingerprint(st.session_state['assistant_question']),horizontal=True)
        if voc_route=='사업 산정·용제 물질량 검토':
            from .voc import render as render_voc
            render_voc(st.session_state['assistant_question'])
            return
    from clicomap.assistant.road_dust import is_candidate as road_dust_candidate
    if road_dust_candidate(st.session_state['assistant_question']):
        dust_route=st.radio('도로 청소 질문의 분석 경로',['수거 관측·건조 재비산 검토','다른 정책 검토'],
            key='assistant_dust_route_'+fingerprint(st.session_state['assistant_question']),horizontal=True)
        if dust_route=='수거 관측·건조 재비산 검토':
            from .road_dust import render as render_road_dust
            render_road_dust(st.session_state['assistant_question'])
            return
    if intake['policy_kind'] != 'vehicle_restriction':
        from clicomap.assistant.shore_power import is_candidate as shore_candidate
        if shore_candidate(st.session_state['assistant_question']):
            st.caption('이 경로는 질문 중 선박 육상전력 부분을 다룹니다. 항만 하역·차량·다른 정책의 효과를 함께 합산하지 않습니다.')
            shore_route = st.radio('육상전력 질문의 분석 경로', ['선박 전력·요금 기록과 발전기 비교', '다른 항만 정책 검토'],
                key='assistant_shore_route_'+fingerprint(st.session_state['assistant_question']), horizontal=True)
            if shore_route == '선박 전력·요금 기록과 발전기 비교':
                from .shore_power import render as render_shore
                render_shore(st.session_state['assistant_question'])
                return
        from clicomap.assistant.farm_flux import is_candidate as farm_candidate
        if farm_candidate(st.session_state['assistant_question']):
            farm_route=st.radio('돈사 질문의 분석 경로',['관측·조건별 배출 수지','다른 정책·필요자료 검토'],
                key='assistant_farm_route_'+fingerprint(st.session_state['assistant_question']),horizontal=True)
            if farm_route=='관측·조건별 배출 수지':
                from .farm_flux import render as render_farm
                render_farm(st.session_state['assistant_question'])
                return
        from clicomap.assistant.indoor import is_candidate as indoor_candidate
        if indoor_candidate(st.session_state['assistant_question']):
            indoor_route=st.radio('실내 질문의 분석 경로',['청정기·환기 운전 일정 비교','설치·다른 정책 검토'],
                key='assistant_indoor_route_'+fingerprint(st.session_state['assistant_question']),horizontal=True)
            if indoor_route=='청정기·환기 운전 일정 비교':
                from .indoor_schedule import render as render_indoor
                render_indoor(st.session_state['assistant_question'])
                return
        from clicomap.assistant.boiler import is_candidate
        from clicomap.assistant.heating import is_candidate as heating_candidate
        is_heating = heating_candidate(st.session_state['assistant_question'])
        if is_candidate(st.session_state['assistant_question']) or is_heating:
            route = st.radio('보일러 질문의 분석 경로', ['부하·운전조건 비교', '공기-물 히트펌프 전환', '설비 전환·다른 정책 검토'],
                index=1 if is_heating else 0, key='assistant_boiler_route_'+fingerprint(st.session_state['assistant_question']), horizontal=True)
            if route == '부하·운전조건 비교':
                from .boiler_load import render as render_boiler
                render_boiler(st.session_state['assistant_question'])
                return
            if route == '공기-물 히트펌프 전환':
                from .heating_certificates import render as render_heating
                render_heating(st.session_state['assistant_question'])
                return
        _proposal(st.session_state['assistant_question'])
        return
    if input_error:
        st.info(input_error)
        return
    method = st.radio('배출 계산 방식', ['정책 비율 입력', '차량군 주행·배출계수'], key='assistant_emissions_method', horizontal=True)
    if method == '차량군 주행·배출계수':
        from .vehicle_cohorts import render as render_cohorts
        requested_targets=select_targets(st.session_state['assistant_question'],'vehicle_cohort_scenario')
        if not requested_targets:return
        render_cohorts(intake, geo,requested_targets=requested_targets,historical_context=historical_context)
        return
    requested_targets=select_targets(st.session_state['assistant_question'],'road_scenario')
    if not requested_targets:return
    spec, submitted = _conditions(intake, geo, capss)
    from clicomap.planning.question_requirements import road_preflight
    if not submitted and not _record_current(st.session_state.get('assistant_record'),spec,historical_context,requested_targets):
        with st.expander('계산 전 요청 항목·입력 확인',expanded=True):
            render_scope(road_preflight(spec,requested_targets,historical_context))
    if submitted:
        try:
            from clicomap.assistant.engine import evaluate_request
            with st.spinner('조건과 자료를 검증하고 계산합니다…'):
                versions = data.data_versions('emissions', None)
                inputs = PlanningInputs(tuple(geo.sgg_code), versions, capss, edges, weather,
                                        target_context=data.load_target_context())
                result = evaluate_request(spec, inputs)
                from clicomap.data_access.question_history import answer_scope_source
                st.session_state['assistant_record'] = freeze_result(result, intake,historical_context=historical_context,requested_targets=requested_targets,
                    answer_scope_source=answer_scope_source())
                st.session_state['assistant_input_revisions'] = data.input_revision()
                intake['fields'] = {k: deepcopy(spec[k]) for k in intake['fields'].keys() | {
                    'region', 'region_name', 'start', 'days', 'target_group', 'target_share', 'restriction', 'compliance'}}
        except (ValueError, TypeError, KeyError) as exc:
            st.session_state['assistant_record'] = None
            st.error(str(exc))
    record = st.session_state.get('assistant_record')
    if record:
        stale = not _record_current(record,spec,historical_context,requested_targets)
        st.subheader('3. 요약과 보고서')
        if stale:
            st.warning('조건 또는 자료가 변경되었습니다. 다시 계산하면 새 보고서를 받을 수 있습니다.')
            return
        st.write(summary(record))
        if record.get('answer_scope'):render_scope(record['answer_scope'])
        st.dataframe([dict(항목=m['label'], 결과=display_value(m), 상태=STATUS[m['status']],
                           산정기준=m['basis'], 출처=m['source']) for m in record['result']['metrics']],
                     hide_index=True, width='stretch')
        with st.expander('적용 가정·모델·부족한 자료'):
            for key in ('assumptions', 'model', 'limitations'):
                for note in record['result'][key]:
                    st.write('• ' + note)
        a, b, c = st.columns(3)
        a.download_button('분석 보고서 HTML', report_html(record), 'policy-report.html', 'text/html', key='assistant_html')
        b.download_button('결과 CSV', metrics_csv(record), 'policy-results.csv', 'text/csv', key='assistant_csv')
        c.download_button('계산 기록 JSON', dumps(record), 'policy-result.json', 'application/json', key='assistant_json')
        st.caption('후속 질문 예: “나흘이면?”, “준수율을 70%로 바꾸면?” · 변경 조건을 확인한 뒤 다시 계산합니다.')
    with st.expander('추가 정책을 제안하고 싶어요'):
        extra = st.text_area('추가 정책 설명', max_chars=4000, key='assistant_extra_policy',
                             placeholder='예: 출퇴근 시간에 혼잡통행료를 부과하고 대중교통을 증편')
        _proposal(extra)
