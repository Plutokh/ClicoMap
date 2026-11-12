"""Compact entry points and the trace of the result currently on screen."""
from html import escape

import streamlit as st


EXAMPLES = {
    '사업 설계': (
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
        ('도로청소 전후 현장 측정', '대전 유성구에서 2022년 도로청소 전후에 미세먼지가 실제로 얼마나 줄었어요?'),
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


FOLLOWUPS = {
    'comparison': ('예산을 바꾸고 싶어요', '평가기간을 바꾸고 싶어요'),
    'portfolio': ('예산을 바꾸고 싶어요', '평가기간을 바꾸고 싶어요'),
    'incinerator_reference': ('자료가 있는 날짜만 비교해 주세요', '자료를 받은 날짜와 공표 대상 연도를 보여주세요'),
    'stack_mass': ('교체 후 가동시간은 [시간 수]시간으로 바꿔줘', '교체 후 유량은 [유량]m³/h로 바꿔줘'),
    'voc': ('기준 배출분율 [전 비율]%, 대안 배출분율 [후 비율]%로 계산해줘', '대안 사용량을 [값·단위]로 바꿔주세요'),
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
    with st.container(key='cw_welcome'):
        st.markdown('<h2 class="cw-section-title">이런 질문으로 시작해 보세요</h2>', unsafe_allow_html=True)
        purpose = st.segmented_control('예시 분야', list(EXAMPLES), default='사업 설계', required=True,
                                      key='cw_example_purpose', label_visibility='collapsed')
        for index, (title, question) in enumerate(EXAMPLES[purpose]):
            st.button(title, key=f'cw_example_{index}', help=question, on_click=draft, args=(question,), width='stretch')


def render_context(state, regions):
    clarification = state.get('clarification') or {}
    scope = state.get('scope_guidance') or {}
    fields = state.get('fields', {})
    if state.get('route') == 'pathway':
        fields = fields.get('pathway_draft', {})
    from clicomap.assistant.conversation_parse import LABELS

    names = {'budget_million': '예산', 'days': '시행일', 'years': '기간', 'start': '시작',
             'portfolio_goal': '우선 물질', 'primary_pollutant': '우선 물질', 'year': '자료 연도'}
    units = {'budget_million': '백만 원', 'days': '일', 'years': '년'}
    facts = [(label, f'{value:g} {units.get(key, "")}'.strip() if isinstance(value, (int, float)) else str(value))
             for key, label in names.items() if (value := fields.get(key)) is not None]
    region_name = next((r['name'] for r in regions if r['code'] == fields.get('region')), None)
    if region_name:
        facts.insert(0, ('지역', region_name))
    if fields.get('sites'):
        facts.insert(0, ('시설 지역', ' · '.join(fields['sites'])))
    if fields.get('years') and isinstance(fields['years'], list):
        facts = [(label, ', '.join(map(str, fields['years'])) if label == '기간' else value) for label, value in facts]
    pending = (state.get('pending_recheck') or {}).get('keys', [])
    if scope.get('topics'):
        st.caption(' · '.join(scope['topics']))
    if scope.get('chosen_priority'):
        facts.insert(0, ('비교 기준', scope['chosen_priority']))
    if facts:
        st.html('<dl class="cw-review-facts">' + ''.join(
            f'<div><dt>{escape(label)}</dt><dd>{escape(value)}</dd></div>' for label, value in facts[:4]) + '</dl>')
    if pending:
        st.caption('확인할 조건 · ' + ' · '.join(LABELS.get(key, key) for key in pending[:3]))
    elif clarification:
        st.caption('아래 대화창에서 질문에 답하거나 조건을 추가할 수 있습니다.')
    if len(scope.get('topics', ()))>1 and not scope.get('chosen_priority'):
        from clicomap.assistant.policy_navigation import PRIORITIES

        for index, ((_, question), label) in enumerate(zip(PRIORITIES, ('배출 감축', '지자체 지출', '주민 노출'))):
            st.button(label, key=f'cw_scope_priority_{index}', on_click=draft, args=(question,), width='stretch')


def render_trace(result):
    """Read a sealed result without guessing missing inputs or renaming outcomes."""
    methods = {
        'portfolio': '대수·활동 변화 → 물질별 배출',
        'comparison': '정책별 활동·계수 → 공동 배출',
        'calendar': '시행일·물량 → 달력별 배출',
        'requirements': '감축 목표 → 물량·필요 지원액',
        'capacity': '단가·재원 한도 → 지원 가능 물량',
        'pathway': '예산·발주·가동 → 월별 비용·감축',
        'voc': '사용량 × 함유량 → 물질수지',
        'shore': '보조엔진·육상전력 → 배출·비용',
        'incinerator_reference': '가동·처리량·굴뚝·지출 대조',
        'industry_reference': '사업비·가동시간 → 공개 기준 재계산',
        'stack_mass': '농도 × 유량 × 시간 → 배출량',
        'road_treatment': '살포 일정 → 중복 제외 → 유효 거리·일',
        'road_observation': '지역·기간 → 동일 구간·방향 → 실제 측정값',
        'road_cleaning_study': '지역·차량·측정일 → 전후 관측 → 구간별 감소율',
        'road_hourly_case': '현장 농도·교통 → 같은 시각 대응 → 전후 변화 비교',
        'exhaust_balance': '입기·배기 농도 → 환기량 → 시간당·기간 배출',
        'forecast_review': '발행 당시 예측 ↔ 같은 날짜 관측',
        'forecast': '기준일 관측 → 다음 날 전망 범위',
        'regional_iam': '배출 → 농도 → 노출·건강',
        'indoor': '유입·환기·정화 → 실내 농도',
    }
    boundaries = {
        'incinerator_reference': '공개 기록 · 현장 정책효과 별도',
        'industry_reference': '공개 산정 · 현장 전용 범위 확인',
        'stack_mass': '사용자 입력 · 교체 인과효과 별도',
        'road_treatment': '사용자 가정 · 실측 PM 효과 별도',
        'road_observation': '공개 관측과 작업 등록 · 인과 판정 별도',
        'road_cleaning_study': '환경부 현장 측정 · 대조 구간 미확보',
        'road_hourly_case': '현장·측정소 관측 · 대조 구간 미확인',
        'exhaust_balance': '사용자 조건 · 평창 자료는 별도 참고',
        'forecast_review': '과거 검증 · 시행 효과 별도',
        'forecast': '예상 범위 · 발령 기준과 별도',
        'regional_iam': '농도·건강 적용 범위 확인',
        'voc': '함유량과 실제 공기 방출 구분',
    }
    kind = result['kind']
    if kind=='exhaust_balance' and result['document']['mode']=='published':
        methods[kind]='공표 농도·배출계수 → 동일 물질의 계절 대조'
        boundaries[kind]='단일 계사 관측 · 계절별 연율 배출계수'
    if kind not in methods:
        return
    inputs = result.get('inputs', [])
    visible_inputs = [f"{row['label']} {row['value']} {row.get('unit', '')}".strip()
                      for row in inputs if row.get('value') is not None and isinstance(row['value'], (str, int, float))]
    method = methods[kind]
    if kind == 'voc':
        request = result['document']['request']
        if request['mode'] == 'material_scenario' and len(request['segments']) == 1:
            row = request['segments'][0]
            units = {'mass': 'kg', 'volume': 'L'}
            amounts = [f"{row[side+'_quantity']:,.6g} {units[row[side+'_basis']]}" for side in ('base', 'policy')]
            fractions = [row[side+'_airborne_pct'] for side in ('base', 'policy')]
            visible_inputs = ['사용량 ' + ' → '.join(amounts), '배출분율 ' + (
                ' → '.join(f'{value:g}%' for value in fractions) if None not in fractions else '확인 필요')]
            method = '사용량 × 함유량 → 함유 VOC × 배출분율'
    stages = [
        ('검토 조건', ' · '.join(visible_inputs[:2]) or '요청한 지역·기간·정책'),
        ('근거', '계산에 사용한 값·출처' if inputs else '공개 기록과 적용 범위'),
        ('계산', method),
        ('판정 범위', boundaries.get(kind, '입력 조건의 비교 · 현장 검증 별도')),
    ]
    st.html('<ol class="cw-result-trace" aria-label="검토 조건부터 판정까지">' + ''.join(
        f'<li><span>{escape(label)}</span><strong>{escape(value)}</strong></li>' for label, value in stages) + '</ol>')
