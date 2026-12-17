"""Compact entry points and the trace of the result currently on screen."""
from html import escape

import streamlit as st


EXAMPLES = {
    '사업 설계': (
        ('예산 안에서 여러 정책 조합하기', '서울 강남구에서 1년간 예산 1억원으로 전체 정책 중 직접 PM10을 가장 많이 줄일 조합을 추천해줘. 단일 사업과도 비교해줘.'),
        ('산업·도로·생활 배출에 예산 배분', '서울 금천구에서 내년 대기질 사업비 7억 원으로 공사장 먼지, 노후 트럭, 세탁소 중 어디부터 검토할까요?'),
        ('육상전력과 장비 전동화 비교', '부산항에서 육상전력과 하역장비 전동화 중 어떤 쪽에 먼저 투자할까요? 선석과 장비의 사용시간도 고려해 주세요.'),
        ('축산시설을 단계적으로 개선', '홍성군에서 분뇨 저장조 덮개를 첫해 10곳, 둘째 해 20곳에 설치할 때 비용과 암모니아 감축을 월별로 보고 싶어요.'),
    ),
    '효과 계산': (
        ('자동차 도장용 도료의 VOC', '인천 남동구에서 도료 1,000L를 450g/L에서 180g/L로 바꾸면 VOC가 얼마나 달라져요?'),
        ('차량 제한과 공장 가동조정', '울산 남구에서 이틀 동안 차량 운행제한과 사업장 가동조정의 질소산화물 감축과 비용을 비교해 주세요.'),
        ('방지시설 가동 전후 비교', '울산 남구 공장의 집진기 교체 전후 굴뚝 먼지가 18에서 7mg/㎥가 됐어요. 가동시간이 다르면 감축량은 어떻게 구하죠?'),
    ),
    '집행 일정': (
        ('연차별 예산과 설치 시차', '서울 강남구 보일러 지원을 3년간 첫해 1억원, 둘째 해 2억원, 셋째 해 3억원으로 단계적으로 확대하면 비용과 효과가 어떻게 달라져?'),
        ('산업과 난방 사업의 단계별 집행', '서울 강남구에서 2년 동안 첫해 1억원, 둘째 해 2억원으로 사업장 방지시설과 친환경 보일러를 함께 검토해줘. NOx와 PM2.5 목표 및 시공 가능 물량을 고려해줘.'),
        ('도로 먼지 저감제의 반복 살포 비교', '광주 북구에서 민원도로 12km에 먼지저감제를 뿌립니다. 같은 4km를 세 번 처리하는 안과 12km를 한 번 처리하는 안을 비교해주세요.'),
    ),
    '과거 자료': (
        ('실제로 지급한 소각장 운영비', '양평군 소각장 2024년 처리량과 실제 결산 운영비를 같이 보여주세요.'),
        ('시설 가동과 월별 굴뚝 관측', '청주 광역소각장 2025년 1월과 2월의 처리량과 질소산화물 실측을 보여주세요. 빠진 날짜도 표시해 주세요.'),
        ('도로청소 전후 현장 측정', '대전 유성구에서 2022년 도로청소 전후에 미세먼지 관측값은 어떻게 달라졌나요?'),
        ('고농도 예측을 실제 관측과 대조', '2025년 2월 서울 강남구에서 이틀 연속 고농도를 하루 전에 얼마나 맞혔는지 실측과 비교해 주세요.'),
    ),
    '지역 영향': (
        ('배출에서 지역 농도까지', '인천 남동구에서 공장 먼지와 선박의 황산화물을 함께 줄이면 주민이 마시는 초미세먼지가 얼마나 달라질까요?'),
        ('산업시설 주변의 주민 노출', '충남 당진시에서 학교 주변 공장을 먼저 지원하는 안과 큰 굴뚝부터 지원하는 안은 어린이 노출에 어떤 차이가 있나요?'),
        ('정책의 건강 영향과 근거', '서울 강남구에서 난방 연료를 바꾸면 건강편익까지 계산할 수 있나요? 과거 관측이 있는지도 알려주세요.'),
    ),
}


def draft(question):
    st.session_state['cw_message'] = question
    st.session_state['cw_example_draft'] = question
    if st.session_state.get('cw_home_guide'):
        st.session_state['cw_home_guide'] = False
    focus_composer()


def focus_composer():
    st.session_state['cw_next_view'] = '대화'
    st.session_state['cw_focus_composer'] = True


def budget_period_caption(result):
    """Present the recorded budget and time window together."""
    if result['kind'] not in ('portfolio','calendar'):
        return ''
    from clicomap.assistant.short_comparison import money_text

    request = result['document']['request']
    budget = request.get('budget_krw')
    fields = result['adapter_request']['fields']
    if budget is None:
        return ''
    if result['kind']=='calendar' and fields.get('calendar_end'):
        period = f"{request['start']} ~ {request['end']}"
    elif (months := fields.get('period_months')) is not None:
        period = f'{months:g}개월'
    elif (years := fields.get('years')) is not None:
        period = f'{years:g}년'
    elif request.get('start') and request.get('end'):
        period = f"{request['start']} ~ {request['end']}"
    else:
        return ''
    return f'계산에 적용한 예산 {money_text(budget/1_000_000)} · 평가 기간 {period}'


GUIDE_EXAMPLE = ('도장 공정에서 용제를 바꾸면 공기 중 VOC 방출이 얼마나 줄어요? '
                 'VOC 용제 기존 사용량 1,000L, 신규 사용량 1,200L, 기존 함유량 500g/L, 신규 함유량 200g/L.')
PRACTICE_QUESTION = GUIDE_EXAMPLE + ' 양쪽 공기배출분율 80%로 계산해줘.'
PRACTICE_FOLLOWUP = '신규 사용량을 1,500L로 바꿔줘.'


def start_guide(example=False):
    if example or not st.session_state.get('cw_guide_seen'):
        st.session_state['cw_guide_active'] = True
    if example:
        draft(PRACTICE_QUESTION)
    else:
        focus_composer()


def finish_guide():
    st.session_state.pop('cw_guide_active', None)
    st.session_state.pop('cw_guide_first_revision', None)
    st.session_state['cw_guide_seen'] = True


def guide_followup_complete(state):
    from clicomap.assistant.conversation_state import result_revision

    first = st.session_state.get('cw_guide_first_revision')
    return first is not None and result_revision(state) > first


def guide_step(key, title, instruction, *, complete=False):
    if not st.session_state.get('cw_guide_active'):
        return
    with st.container(key='cw_guide_'+key, horizontal=True, vertical_alignment='center'):
        st.html(
            '<p class="cw-guide-step" role="status"><span aria-hidden="true">↓</span>'
            f'<strong>{escape(title)}</strong> {escape(instruction)}</p>'
        )
        st.button('가이드 마치기' if complete else '가이드 끄기', key='cw_guide_end_'+key,
                  type='tertiary', on_click=finish_guide)


FOLLOWUPS = {
    'comparison': ('예산을 바꾸고 싶어요', '평가기간을 바꾸고 싶어요'),
    'portfolio': ('예산을 바꾸고 싶어요', '평가기간을 바꾸고 싶어요'),
    'incinerator_reference': ('자료가 있는 날짜만 비교해 주세요', '자료를 받은 날짜와 공표 대상 연도를 보여주세요'),
    'stack_mass': ('교체 후 가동시간은 [시간 수]시간으로 바꿔줘', '교체 후 유량은 [유량]m³/h로 바꿔줘'),
    'voc': ('기존 배출분율 [비율]%, 신규 배출분율 [비율]%로 계산해줘', '신규 사용량을 [값·단위]로 바꿔주세요'),
    'road_treatment': ('약제 유효 기간은 [일수]일입니다.', 'A안 일정: [일차], B안 일정: [일차]',
                       'km당 살포비 [금액]원, 회당 별도 출동비 [금액]원'),
    'road_observation': ('2025년만 보여주세요.', '전체 기간으로 보여주세요.', '도로 목록을 보여주세요.'),
    'road_cleaning_study': ('같은 조사에서 서울 전체를 보여주세요.', '조사 전체를 청소차 유형별로 보여주세요.'),
    'road_hourly_case': ('동작대로 중앙차로와 비교해줘', '06시 관측도 포함해줘', '측정소 시각을 +1시간 옮겨줘'),
    'exhaust_balance': ('순농도 30% 감소로 봐줘', '가동시간 20% 감소도 적용해줘', '평창 산란계사 PM2.5 겨울과 여름 공개자료를 보여줘'),
}


def render_followups(kind):
    prompts = FOLLOWUPS.get(kind)
    if not prompts:
        return
    with st.popover('다음 질문',width='stretch'):
        for index, prompt in enumerate(prompts):
            st.button(prompt, key=f'cw_followup_{index}', on_click=draft, args=(prompt,), width='stretch')


def render_examples():
    questions = (
        '울산 남구에서 예산 1억 원으로 산업 방지시설과 도로청소를 어떻게 조합하면 PM10을 가장 많이 줄일 수 있나요?',
        dict(EXAMPLES['효과 계산'])['자동차 도장용 도료의 VOC'],
        dict(EXAMPLES['과거 자료'])['도로청소 전후 현장 측정'],
    )
    with st.container(horizontal=True, horizontal_alignment='distribute', wrap=False, gap='small'):
        st.html('<h2>질문 예시</h2><p class="cw-home-hint">고른 질문을 입력창에서 수정할 수 있어요.</p>')
        with st.container(key='cw_home_more_examples', width='content'):
            with st.popover('다른 분야의 예시', key='cw_home_guide', type='tertiary', on_change='rerun'):
                with st.container(key='cw_welcome'):
                    purpose = st.segmented_control('예시 분야', list(EXAMPLES), default='사업 설계', required=True,
                                                  key='cw_example_purpose', label_visibility='collapsed')
                    for index, (title, question) in enumerate(EXAMPLES[purpose]):
                        st.button(title+' · 질문에 넣기', key=f'cw_more_example_{index}', on_click=draft,
                                  args=(question,), width='stretch')
    with st.container(key='cw_home_examples'):
        for index, question in enumerate(questions):
            st.button(question, key=f'cw_example_{index}', type='tertiary', on_click=draft,
                      args=(question,), width='stretch')


def context_facts(state, regions):
    """Show the confirmed scope while the conversation waits for another input."""
    from clicomap.assistant.conversation_parse import SPECIES_KEYS

    fields = state.get('fields', {})
    if issues := state.get('input_questions'):
        from clicomap.assistant.active_reply import calculation_inputs

        fields = calculation_inputs(fields,issues)
    if state.get('route') == 'vehicle_funding':
        from clicomap.planning.vehicle_funding import CHARGER, SPECS

        facts = [('지역', fields['place']['name'])] if 'place' in fields else []
        facts.extend((label, f'{fields[key]:,} {unit}') for key, (label, unit, _) in SPECS.items() if key in fields)
        if scope := fields.get('charger_scope'):
            facts.append(('공사비 부담 범위', CHARGER[scope]))
        return facts
    if state.get('route')=='carbon_replacement':
        from clicomap.planning.carbon_replacement import INPUTS

        facts=[('지역',fields['place'])] if 'place' in fields else []
        facts.extend((label,f'{fields[key]:,g} {unit}') for key,(label,unit,*_) in INPUTS.items() if key in fields)
        return facts
    if state.get('route')=='printing_voc':
        from clicomap.planning.printing_voc import MATERIALS, SIDES, label

        facts = [('지역',fields['place'])] if 'place' in fields else []
        if 'printing_site_count' in fields:
            facts.append(('사용량 집계 범위',f"인쇄소 {fields['printing_site_count']}곳"))
        if 'period' in fields:
            facts.append(('장부 집계 기간',fields['period']))
        for material in MATERIALS:
            for side in SIDES:
                key=f'{material}_{side}_quantity'
                if key in fields:
                    facts.append((label(key),f"{fields[key]:,g} {fields[key+'_unit']}"))
        return facts
    if state.get('route')=='exhaust_balance' and fields.get('mode')=='relative':
        from clicomap.assistant.exhaust_balance_question import RATIO_LABELS

        pending = set((state.get('pending_recheck') or {}).get('keys',()))
        facts = [(label,f'기준의 {fields[key]:,.8g}배'+(' · 적용값 재확인 중' if key in pending else ''))
                 for key,label in RATIO_LABELS.items() if key in fields]
        facts.extend((RATIO_LABELS[key],'기준 대비 비율 입력 필요') for key in RATIO_LABELS if key in pending and key not in fields)
        return facts
    if state.get('route')=='city_boiler_capacity':
        facts = [('지역', fields['region_name'])] if 'region_name' in fields else []
        if (budget := fields.get('city_budget_krw')) is not None:
            facts.append(('입력한 시비 한도', f'{budget:,}원'))
        elif (budget := fields.get('stated_budget_krw')) is not None:
            facts.append(('입력한 예산 · 재원 범위 확인 중', f'{budget:,}원'))
        if (unit := fields.get('stated_unit_krw')) is not None:
            basis = {'city':'가구당 시비 부담액','total':'가구당 전체 지원금','all_city':'가구당 전체 지원금 · 전액 시비'}
            facts.append((basis.get(fields.get('unit_basis'),'가구당 금액 · 부담 범위 확인 중'), f'{unit:,}원'))
        if (share := fields.get('city_share_pct')) is not None:
            facts.append(('시비 분담률', f'{share}%'))
        if (year := fields.get('program_year')) is not None:
            facts.append(('사업 공고', f'{year}년'))
        return facts
    if state.get('route')=='industry_provenance':
        if fields.get('mode')=='industrial_load':
            from clicomap.reporting.industrial_load import LABELS

            return [(label,f'{fields[key]:g} {unit}') for key,(label,unit) in LABELS.items() if key in fields]
        return [(name,str(value)) for name,value in
                (('지역',fields.get('region',{}).get('name')),('시설 유형',fields.get('facility')),
                 ('기준 가동시간',fields.get('old_hours')),('변경 가동시간',fields.get('new_hours'))) if value is not None]
    if state.get('route') == 'industry_reference':
        facts = [('공개 시설 유형', fields['facility'])] if fields.get('facility') else []
        for key, title, unit in (
                ('installation_krw', '확인한 총설치비', '원'),
                ('hours_per_year', '확인한 연간 가동시간', '시간'),
                ('requested_years', '확인한 평가기간', '년')):
            if (value := fields.get(key)) is not None:
                amount = f'{value:,.5f}'.rstrip('0').rstrip('.')
                facts.append((title, f'{amount} {unit}'))
        if fields.get('species'):
            facts.append(('검토 물질', ' · '.join(fields['species'])))
        return facts
    if state.get('route')=='stack_mass':
        from clicomap.assistant.stack_mass_question import BASIS_CONFIRMATION
        from clicomap.assistant.stack_measurements import FIELDS, field_unit

        facts = [('검토 물질',fields['pollutant'])] if fields.get('pollutant') else []
        boundary = fields.get('evaluation')=='hours_boundary'
        for side,period in (('before','교체 전'),('after','교체 후')):
            values = []
            for key,(label,_,_,_) in FIELDS.items():
                if boundary and (side=='after' and key=='hours' or fields.get('same_flow') and key=='flow'):
                    continue
                field = f'{side}_{key}'
                if (value:=fields.get(field)) is not None:
                    values.append(f'{label} {value:,.12g} {field_unit(fields,field)}')
            if values:
                facts.append((period,' · '.join(values)))
        if fields.get('matched_basis'):
            facts.append(('농도·유량 측정 기준','전후 동일 · 사용자 확인'))
        elif (state.get('pending_recheck') or {}).get('origin')==BASIS_CONFIRMATION:
            facts.append(('농도·유량 측정 기준','확인 대기'))
        return facts
    pending_period = None
    if state.get('route') == 'pathway':
        from clicomap.assistant.pathway_horizon import duration_edit, standalone_duration_request

        wording = fields.get('pending_pathway_edit') or ''
        if standalone_duration_request(wording):
            count = duration_edit(wording)
            if count is not None and 1 <= count <= 120 and float(count).is_integer():
                pending_period = int(count)
        fields = fields.get('pathway_draft', {})
    if state.get('route') == 'forecast':
        context = state.get('forecast_context', {})
        fields = {**fields, **context.get('replay_fields', {})}
        if 'region' not in fields and context.get('region'):
            fields['region'] = context['region']
    facts = []
    region_name = fields.get('region_name') or next((row['name'] for row in regions if row['code'] == fields.get('region')), None)
    if region_name:
        facts.append(('지역', region_name))
    if pending_period is not None:
        value = f'{pending_period//12}년' if pending_period % 12 == 0 else f'{pending_period}개월'
        facts.append(('변경 요청 기간', f'{value} · 확인 중'))
    if state.get('route')=='shore_load':
        fleet = fields.get('fleet_count')
        aggregate = fleet or fields.get('fleet_aggregate')
        if fields.get('berth_only'):
            facts.append(('평가 범위','정박 선박의 육상전력'))
        if fleet:
            facts.append(('선박 수',f"{fields.get('port_name','')} {fleet:,.0f}척".strip()))
        if 'load' in fields:
            basis={'electric':'전기 부하','shaft':'축출력'}.get(fields.get('load_basis'),'기준 확인 필요')
            facts.append(('평균 부하',f"{fields['load']:,.10g} kW · {basis}"))
        if 'hours' in fields:
            hours=f"{fields['hours']:,.10g}시간"
            if fields.get('demand_mode'):
                if aggregate:
                    hours += ' · '+('척당' if fields.get('hours_fleet_scope')=='per_vessel' else '선박 전체 합계')
                if fields.get('hours_scope')=='annual_total':
                    hours+=' · 연간 합계'
                facts.append(('접안 중 전력 사용시간',hours))
            else:
                basis={'actual':'실제 접속이라고 입력','scenario':'가능시간 시나리오'}.get(fields.get('hours_basis'),'실제 접속 여부 확인 필요')
                facts.append(('접속시간',f"{hours} · {basis}"))
        if 'shore_hours' in fields:
            basis='실제라고 입력' if fields.get('connection_basis')=='actual' else '별도 입력'
            if aggregate:
                basis+=' · '+('척당' if fields.get('shore_hours_fleet_scope')=='per_vessel' else '선박 전체 합계')
            facts.append(('육상전력 접속시간',f"{fields['shore_hours']:,.10g}시간 · {basis}"))
        elif fields.get('connection_basis')=='all_scenario':
            facts.append(('육상전력 접속시간','전체 사용시간에 접속하는 가정'))
        if 'aggregate_hours_pending' in fields:
            facts.append(('선박군 합산 시간',f"{fields['aggregate_hours_pending']:,.10g} 선박·시간 · 용도 확인 중"))
        if 'connection_rate_pct' in fields:
            facts.append(('접안시간 대비 접속률',f"{fields['connection_rate_pct']:,.10g}% · 사용자 가정"))
        if 'tariff_krw_kwh' in fields:
            facts.append(('전력량 단가',f"{fields['tariff_krw_kwh']:,.10g}원/kWh · 사용자 입력"))
        return facts
    if state.get('route')=='participation_cases':
        from clicomap.assistant.participation_question import CASES

        if 'total' in fields:
            facts.append(('대상 사업장',f"{fields['total']:,.0f}곳"))
        cases=' · '.join(f'{label} {fields[key]:,.0f}곳' for key,(label,_) in CASES.items() if key in fields)
        if cases:
            facts.append(('참여 시나리오',cases))
        return facts
    if state.get('route')=='transit_demand' and fields.get('periods'):
        facts.append(('통행 구분',' · '.join(fields['periods'])))
    if state.get('route')=='boundary_traffic':
        for side in ('a','b'):
            if side in fields:
                facts.append(('비교 지역',fields[side]['name']))
        for key,title in (('days','평가 일수'),('species','직접 배출 물질'),('observation_date','검지기 관측일')):
            if key in fields:
                facts.append((title,str(fields[key])))
        return facts
    if state.get('route')=='shared_asset':
        for key in ('area_a','area_b'):
            if key in fields:
                facts.append(('참여 도시',fields[key]['name']))
        if 'days' in fields:
            facts.append(('운영 일수',f"{fields['days']:.0f}일"))
        if 'share_a' in fields and 'area_a' in fields:
            facts.append(('공동비 부담률',f"{fields['area_a']['short']} {fields['share_a']:g}%"))
        return facts
    if state.get('route')=='neighbor_pm':
        for key,title in (('city_seosan','비교 지역'),('city_dangjin','비교 지역'),('season','요청 시기'),('wind','제외 방향')):
            if fields.get(key):
                facts.append((title,fields[key]))
        if fields.get('period'):
            facts.append(('비교 기간',' ~ '.join(fields['period'])))
        return facts
    if state.get('route')=='forecast_availability':
        if 'region' in fields:
            facts.append(('예보 대상 지역',fields['region']['name']))
        for key,name in (('target_date','예보 대상일'),('observation_date','관측 집계일')):
            if key in fields:
                facts.append((name,fields[key]))
        return facts
    if state.get('route') == 'annual_budget':
        from clicomap.planning.annual_budget import OPERATING, label
        from clicomap.reporting.annual_budget import n

        for key in ('capex_limit','opex_limit'):
            if key in fields:
                facts.append((label(key),n(fields[key])+'원'))
        if 'basis' in fields:
            facts.append((label('basis'),OPERATING[fields['basis']]))
        if 'start' in fields:
            facts.append((label('start'),fields['start']))
        return facts
    if state.get('route') == 'firm_allocation':
        from clicomap.planning.firm_allocation import DENOMINATORS,FIELDS
        from clicomap.reporting.firm_allocation import n

        for key,unit in (('share','%'),('firm_cap','원'),('budget','원'),('years','년')):
            if key in fields:
                facts.append((FIELDS[key],n(fields[key])+unit))
        if 'denominator' in fields:
            facts.append(('배분율의 분모',DENOMINATORS[fields['denominator']]))
        return facts
    if state.get('route') == 'shared_power':
        from clicomap.planning.shared_power import field_spec
        from clicomap.reporting.shared_power import n

        if 'species' in fields:
            facts.append(('감축 물질',fields['species']))
        for key in ('limit','budget','days','day:ship_cap','night:ship_cap','day:base','night:base'):
            if key in fields:
                label,unit=field_spec(key)
                facts.append((label,n(fields[key])+unit))
        return facts
    if state.get('route') == 'shared_stack':
        from clicomap.planning.shared_stack import OPERATIONS
        from clicomap.reporting.shared_stack import num,period

        if 'species' in fields:
            facts.append(('평가 물질',fields['species']))
        if 'scope' in fields:
            facts.append(('평가 기간',period(fields)))
        for key,title in (('baseline','기준 배출량'),('upper','배출량 상한')):
            if key in fields:
                facts.append((title,num(fields[key])+'kg'))
        if 'shared' in fields:
            facts.append(('공통 대상',num(fields['shared'])+'%'))
        if 'operation' in fields:
            facts.append(('가동 조건',OPERATIONS[fields['operation']]))
        return facts
    if state.get('route') == 'joint_targets':
        from clicomap.planning.joint_targets import SCOPES,unpack
        from clicomap.reporting.joint_targets import n

        budgets=fields.get('budget_cases')
        if budgets:
            numbered=len(set(budgets))<len(budgets)
            facts.append(('비교 예산 한도',' · '.join(f'{index}번 안 {n(amount)}원' if numbered else n(amount)+'원'
                                                    for index,amount in enumerate(budgets,1))))
        for key,title,unit in (('budget','예산','원'),('years','평가 기간','년'),('site_cap','사업장 상한','곳')):
            if key in fields and not (key=='budget' and budgets):
                facts.append((title,n(fields[key])+unit))
        _,targets,floors,pending=unpack(fields)
        result=state.get('result') or {}
        work=result.get('document',{}).get('work',{})
        scoped=work.get('case_profiles') and result.get('adapter_request',{}).get('fields')==fields
        if scoped:
            targets=work['targets']
        if targets:
            facts.append(('공통 최소 감축 목표' if scoped else '최소 감축 목표',' · '.join(f'{q} {n(v)}kg' for q,v in targets.items())))
        if floors:
            facts.append(('필수 후보',' · '.join(f'{name} ≥ {n(value)}' for name,value in floors.items())))
        if 'scope' in fields:
            facts.append(('비용 범위',SCOPES[fields['scope']]))
        return facts
    if state.get('route') == 'cross_endpoint':
        from clicomap.planning.cross_endpoint import BASE_LABELS,FOCUSES,SCOPES
        from clicomap.reporting.cross_endpoint import shown

        facts.extend((title,f'{shown(fields[key],4)} {unit}') for key,(title,unit) in BASE_LABELS.items() if key in fields)
        if 'scope' in fields:
            facts.append(('비용 범위',SCOPES[fields['scope']]))
        if 'focus' in fields:
            facts.append(('우선 화면',FOCUSES[fields['focus']]))
        return facts
    if state.get('route') == 'asset_lifecycle':
        from clicomap.data_access.lifecycle_references import DISCOUNT, PPS_ASSETS
        from clicomap.planning.asset_lifecycle import field_spec
        from clicomap.reporting.asset_lifecycle import shown

        recurring = ('annual_om','annual_savings') if fields.get('fixed_cashflow') else ()
        for key in ('horizon','life','a_life','b_life','discount','initial',*recurring,'demolition_year','price_year','residual'):
            if key in fields:
                name,unit=field_spec(key)
                facts.append((name,f'{shown(fields[key],4)} {unit}'))
            elif item := PPS_ASSETS.get(fields.get(key+'_reference')):
                facts.append((field_spec(key)[0],f'{item[1]}년 · 조달청 {item[0]} 참고'))
        if fields.get('discount_reference'):
            facts.append(('실질 할인율',f"{DISCOUNT['percent']:g}% · 예타 지침 참고"))
        if fields.get('perspective') == 'city':
            scopes = ('confirmed',) if 'annual_savings' in fields else ('confirmed','costs')
            status = '시비 범위 확인됨' if fields.get('city_flows') in scopes else '시비 범위 확인 필요'
            facts.append(('비용 부담 범위', status))
        return facts
    if state.get('route') == 'alley_policy':
        from clicomap.assistant.alley_policy_question import relevant
        from clicomap.planning.alley_policy import INPUTS
        from clicomap.reporting.alley_policy import shown

        for key in [key for key in relevant(fields) if key in fields][:4]:
            title,unit=INPUTS[key]
            facts.append((title,f'{shown(fields[key])} {unit}'))
        return facts
    if state.get('route') == 'cooking_ventilation':
        from clicomap.assistant.cooking_ventilation_question import relevant
        from clicomap.planning.cooking_ventilation import INPUTS
        from clicomap.reporting.cooking_ventilation import shown

        for key in [key for key in relevant(fields) if key in fields][:4]:
            title,unit=INPUTS[key]
            facts.append((title,f'{shown(fields[key])} {unit}'))
        return facts
    if state.get('route') == 'laundry_voc':
        from clicomap.planning.laundry_voc import SPECS
        from clicomap.reporting.laundry_voc import shown

        keys = {'cost': ('washer_count','dryer_count','waste'), 'evidence': ('base_purchase_l','policy_purchase_l'),
                'operation': ('policy_l','working_share','incremental_recovery'), 'material': ('base_l','policy_l')}
        for key in keys.get(fields.get('mode'), ()):
            if key in fields:
                title, unit = SPECS[key]
                facts.append((title, f'{shown(fields[key])} {unit}'))
        return facts
    if state.get('route') == 'market_electrification':
        from clicomap.planning.market_electrification import FUELS, SPECS
        from clicomap.reporting.market_electrification import n

        keys = ('ledger_sites','purchases') if fields.get('focus')=='ledger' else ('sites','earlier_days','days','load')
        if fields.get('ledger_fuel') in FUELS and fields.get('focus')=='ledger':
            facts.append(('장부 연료',FUELS[fields['ledger_fuel']]))
        for key in keys:
            if key in fields:
                name,unit,_ = SPECS[key]
                facts.append((name,f'{n(fields[key])} {unit}'))
        if fields.get('focus') in ('cost','days') and 'fees' in fields:
            facts.append(('월 기본요금','별도' if fields['fees']=='separate' else '포함'))
        return facts
    if state.get('route') == 'cooking_program':
        from clicomap.planning.cooking_program import INPUTS, SCOPES
        from clicomap.reporting.cooking_program import shown

        if 'scope' in fields:
            facts.append(('예산 범위',SCOPES[fields['scope']]))
        if 'program_year' in fields and 'program_round' in fields:
            from clicomap.planning.cooking_program_notices import ROUND_LABELS

            facts.append(('선택한 공고',f"{fields['program_year']}년 {ROUND_LABELS[fields['program_round']]}"))
        for key in ('eligible','budget','unit_grant','filter_y','effect_sites'):
            if key in fields:
                name,unit=INPUTS[key]
                facts.append((name,f'{shown(fields[key])} {unit}'))
        return facts
    if state.get('route') == 'solvent_balance':
        from clicomap.planning.solvent_balance import SIDES, compare
        from clicomap.reporting.solvent_balance import shown

        rows, _ = compare(fields)
        for side, name in SIDES.items():
            values = [('신규 VOC', rows[side]['fresh']), ('외부 폐용제', rows[side]['waste_kg']), ('내부 재사용', rows[side]['reuse_kg'])]
            details = ' · '.join(f'{label} {shown(value)}kg/년' for label,value in values if value is not None)
            if details:
                facts.append((name, details))
        return facts
    if state.get('route') == 'coating_oxidizer':
        from clicomap.assistant.coating_oxidizer_intake import LABELS
        from clicomap.reporting.coating_oxidizer import shown

        groups = (
            ('기존 도료', ('base_generated_kg_y', 'base_volume_l', 'base_content_g_l', 'base_release_pct')),
            ('전환 도료', ('coating_generated_kg_y', 'coating_volume_l', 'coating_content_g_l', 'coating_release_pct')),
            ('방지·포집 성능', ('baseline_control_pct', 'capture_pct', 'destruction_pct', 'online_pct')),
            ('생산량·일정', ('phase_months', 'reference_units', 'growth_pct')),
            ('공정별 가스', ('base_dryer_gas_y', 'both_dryer_gas_y', 'both_oxidizer_gas_y')),
        )
        for title, keys in groups:
            conditions = [f'{label} {shown(fields[key])} {unit}' for key in keys if key in fields for label, unit in (LABELS[key],)]
            if conditions:
                facts.append((title, ' · '.join(conditions)))
        return facts
    if state.get('route') in ('voc', 'road_treatment'):
        def number(value):
            return f'{value:,.6f}'.rstrip('0').rstrip('.')

        if state['route'] == 'voc':
            from clicomap.data_access.voc_paint_references import PAINT_REFERENCES
            from clicomap.assistant.voc_intake import VOLUME_FIELD, VOLUME_LABELS

            if fields.get('voc_basis')!='mass' and (reference:=fields.get(VOLUME_FIELD)):
                facts.append(('함유량·사용량의 부피 기준',VOLUME_LABELS.get(reference,'재확인 필요')))
            for side, label in (('base', '기준 도료·용제'), ('policy', '대안 도료·용제')):
                details = []
                if (quantity := fields.get(side+'_quantity', fields.get('quantity'))) is not None:
                    unit = fields.get(side+'_quantity_unit', fields.get('quantity_unit', ''))
                    details.append(f'사용량 {number(quantity)} {unit}'.rstrip())
                if (content := fields.get(side+'_content')) is not None:
                    basis=fields.get(side+'_content_basis',fields.get('voc_basis'))
                    unit = {'volume': 'g/L', 'mass': '질량%'}.get(basis, '')
                    details.append(f'함유량 {number(content)} {unit}'.rstrip())
                elif paint := PAINT_REFERENCES.get(fields.get(side+'_content_ref')):
                    details.append(f"{paint['name']} {paint['content_g_l']:g} g/L · 시험 참고값")
                if (fraction := fields.get(side+'_airborne')) is not None:
                    details.append(f'공기배출분율 {number(fraction)}%')
                if (density:=fields.get(side+'_density')) is not None:
                    details.append(f'제품 밀도 {number(density)} kg/L')
                if details:
                    facts.append((label, ' · '.join(details)))
        else:
            if (length := fields.get('total_km')) is not None:
                facts.append(('도로 전체 길이', number(length)+' km'))
            if (duration := fields.get('duration')) is not None:
                facts.append(('회당 유효 기간 · 가정', number(duration)+'일'))
            for option in 'AB':
                plan = fields.get(option, {})
                if {'km', 'visits'} <= plan.keys():
                    text = f"{number(plan['km'])} km/회 · {plan['visits']}회"
                    if days := plan.get('days'):
                        text += ' · '+', '.join(map(str, days[:8]))+'일차'
                        if len(days) > 8:
                            text += f' 외 {len(days)-8}회'
                    facts.append((option+'안 살포 조건', text))
            from clicomap.planning.road_treatment_cost import MATERIAL_INPUTS

            material = [f'{label} {number(fields[key])} {unit}' for key, (label, unit, _) in MATERIAL_INPUTS.items() if key in fields]
            if material:
                facts.append(('확인한 약품비 조건', ' · '.join(material)))
    if fields.get('sites'):
        facts.append(('시설 지역', ' · '.join(fields['sites'])))
    if fields.get('municipal_partners'):
        facts.append(('공동 참여 지역', ' · '.join(fields['municipal_partners'])))
    window = fields.get('window') or fields.get('assessment_window')
    if window is None and fields.get('start') and fields.get('calendar_end'):
        window = [fields['start'], fields['calendar_end']]
    if window:
        facts.append(('평가 기간', ' ~ '.join(window)))
    if state.get('route') == 'industrial_waste_heat':
        if place := fields.get('place', {}).get('name'):
            facts.append(('대상 지역', place))
        for key, label in (('window_hours','전체 평가시간'), ('hours','수요시간'),
                           ('stopped','공급 중단시간'), ('overlap','수요와 중단의 겹침')):
            if key in fields:
                facts.append((label, f'{fields[key]:,g}시간'))
    for pollutant, key in SPECIES_KEYS.items():
        if isinstance(target := fields.get(key+'_minimum_tonnes'), (int, float)):
            facts.append((pollutant+' 최소 감축량', f'{target*1000:,g} kg'))
    if funds := fields.get('annual_budgets'):
        annual = sorted((int(year), amount) for year, amount in funds.items() if isinstance(amount, (int, float)))
        facts.extend((f'{year+1}년차 예산', f'{amount:,.0f}원') for year,amount in annual)
    if isinstance(threshold := fields.get('threshold'), dict):
        from clicomap.planning.forecast_decision import DEFAULT, label

        facts.append(('대응 농도 기준', 'PM2.5 '+label({**DEFAULT, **threshold})))
    scoped = {
        'per_alert_budget_krw': ('발령일별 예산 한도', '원'), 'budget_krw': ('전체 예산', '원'),
        'round_trip_km': ('회당 왕복거리', 'km'), 'trips': ('평가 기간의 운행 횟수', '회'),
        'rate_krw_km': ('계약 단가', '원/km'), 'outage_minimum_units': ('정전 시 최소 가동', '대'),
        'simultaneous_ships_max': ('동시접속 상한', '척'), 'work_shift_scope': ('근무 범위', ''),
        'population_scope': ('대상 집단', ''), 'missing_forecast_days': ('예보 누락일', ''),
        'shared_cost_split': ('공동 부담 조건', ''),
        'project_cost_excl_opex_krw': ('운영비 제외 가정 · 사업비', '원'),
        'geographic_scope': ('사업 범위', ''), 'drying_gas_scope': ('가스 계량 범위', ''),
    }
    for key, (label, unit) in scoped.items():
        value = fields.get(key)
        if value is not None:
            if state.get('route')=='transit_demand' and key=='budget_krw':
                label='제시 예산'
            amount = (f'{value:,.0f}' if unit=='원' else f'{value:,g}') if isinstance(value,float) else f'{value:,}' if isinstance(value,int) else value
            facts.append((label, f'{amount} {unit}'.strip()))
    names = {'budget_million': '예산', 'days': '시행일', 'years': '기간', 'start': '시작',
             'portfolio_goal': '우선 물질', 'primary_pollutant': '우선 물질', 'year': '자료 연도'}
    units = {'budget_million': '백만 원', 'days': '일', 'years': '년'}
    reduction_goal = (
        state.get('route') == 'portfolio' and fields.get('objective') == 'max_reduction'
        and fields.get('portfolio_goal') in SPECIES_KEYS and fields.get('execution_mode') != 'fixed'
        and fields.get('view_purpose') != 'feasibility'
    )
    for key, label in names.items():
        value = fields.get(key)
        if value is None or window and key in ('start', 'years'):
            continue
        if reduction_goal and key == 'portfolio_goal':
            facts.append(('검토 목표', f'{value} 감축량 최대'))
            continue
        if reduction_goal and key == 'primary_pollutant' and value == fields['portfolio_goal']:
            continue
        if key == 'years' and pending_period is not None:
            label = '기존 평가기간'
        if isinstance(value, (int, float)):
            value = f'{value:g} {units.get(key, "")}'.strip()
        if isinstance(value, list):
            value = ', '.join(map(str, value))
        facts.append((label, str(value)))
    if state.get('route') == 'portfolio':
        caps = [f'{label} {fields[key]:g}대' for key,label in
                (('bus_capacity','버스'),('boiler_capacity','보일러')) if fields.get(key) is not None]
        if caps:
            facts.append(('후보 물량 상한', ' · '.join(caps)))
    return facts


def render_context(state, regions):
    from clicomap.assistant.conversation_parse import LABELS

    clarification = state.get('clarification') or {}
    scope = state.get('scope_guidance') or {}
    facts = context_facts(state, regions)
    pending = (state.get('pending_recheck') or {}).get('keys', [])
    labels = LABELS
    if state.get('route') in ('facility_ranking','traffic_compliance','capss_basis','regional_traffic','industrial_city','stack_mass'):
        from clicomap.assistant.structured_retry import checklist

        labels = LABELS | {spec.key:spec.label for spec,_,_ in checklist(state,regions)}
        if state.get('route')=='stack_mass':
            labels['matched_basis']='전후 측정 기준 일치 여부'
    if state.get('route')=='facility_ranking':
        from clicomap.reporting.facility_ranking import BASES

        fields = state['fields']
        current = [('검토 지역',fields.get('place',{}).get('name')),
                   ('순위 기준',BASES.get(fields.get('basis'))),('배출물질',fields.get('pollutant'))]
        facts[0:0] = [(label,value) for label,value in current if value]
    if scope.get('topics'):
        st.caption(' · '.join(scope['topics']))
    if scope.get('chosen_priority'):
        facts.insert(0, ('비교 기준', scope['chosen_priority']))
    if facts:
        visible = 8 if state.get('route') == 'pathway' else 6 if state.get('route') in ('forecast','portfolio') else 4
        st.html('<dl class="cw-review-facts">' + ''.join(
            f'<div><dt>{escape(label)}</dt><dd>{escape(value)}</dd></div>' for label, value in facts[:visible]) + '</dl>')
    if pending:
        st.caption('확인할 조건 · ' + ' · '.join(labels.get(key, key) for key in pending[:3]))
    elif clarification:
        st.caption('아래 대화창에서 질문에 답하거나 조건을 추가할 수 있습니다.')
    if len(scope.get('topics', ()))>1 and not scope.get('chosen_priority'):
        from clicomap.assistant.policy_navigation import PRIORITIES

        for index, ((_, question), label) in enumerate(zip(PRIORITIES, ('배출 감축', '지자체 지출', '주민 노출'))):
            st.button(label, key=f'cw_scope_priority_{index}', on_click=draft, args=(question,), width='stretch')
