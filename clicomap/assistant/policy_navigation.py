"""Give a concrete next step when a question falls outside a calculation route."""
import re


PARKING_DEMAND = re.compile(r'주차\s*요금|환승\s*주차|공영\s*주차장')


# Each entry describes a decision boundary, not a coefficient or a finding.
TOPICS = (
    ('공사장·도로 먼지', r'공사장|공사 차량|개발공사|복구\s*공사|세륜|덤프트럭\s*덮개|청소차|도로\s*(?:먼지|청소)|노면|진공\s*청소|살수|비산먼지|야적장|운동장\s*먼지|먼지\s*(?:저감|억제)제',
     '청소·세륜·살수는 시행 구간의 PM10·PM2.5와 작업량으로 비교할 수 있습니다.',
     '시행 구간·면적, 청소거리 또는 흙 이동량, 같은 조건에서 잰 전후 입자부하'),
    ('사업장·산업공정', r'사업장|산업단지|산업\s*공정|공장|산단|제철|집진|방지시설|탈질|굴뚝|저장탱크|도금|주물|산업용',
     '굴뚝 농도·배출가스량·가동시간을 곱해 물질별 배출량을 맞춰야 합니다. 생산량이 다르면 제품당 배출과 총배출을 각각 비교합니다.',
     '시설명 또는 공정, 전후 같은 기준의 배출구 농도·배출가스량·가동시간'),
    ('소각·폐기물', r'소각\s*(?:장|시설|로|기)|폐기물|쓰레기|종량제',
     '반입량과 소각량, 외부 위탁량을 맞춘 뒤 굴뚝 배출과 지출을 비교합니다.',
     '시설명, 처리량·가동시간, 위탁 지급액, 배출구 농도와 유량'),
    ('발전·에너지', r'발전(?:소|기|량)?|석탄|전력망|폐열|산업용\s*열',
     '대상 설비에서 줄어든 배출과 그 전력·열을 다른 곳에서 만들며 생긴 배출을 같이 봅니다.',
     '호기별 가동·발전량, 대체 전력·열 공급원, 물질별 배출계수'),
    ('항만·선박', r'항만|(?:부산|인천|울산|평택|제주|군산|목포|포항)항|선박|선석|정박|부두|예인선|육상전력|야드트랙터',
     '정박 선박과 하역장비, 출입 차량의 운행량을 각각 확인합니다. 육상전력을 쓰면 전력 공급에서 생기는 배출도 포함할 수 있습니다.',
     '항만·선석, 실제 접안·장비 가동시간, 연료 또는 전력 사용량'),
    ('주차·환승 수요', PARKING_DEMAND.pattern,
     '주차요금 수입과 운행 배출을 따로 비교합니다. 환승으로 줄어든 승용차 주행과 주변 골목으로 옮겨 간 주차의 추가 주행·공회전을 함께 봅니다.',
     '주차장별 기존 요금, 평일·주말 입차 대수, 시행 전후 환승·주차 위치와 주행거리'),
    ('차량·장비', r'버스|차량|승용차|화물차|트럭|지게차|굴착기|오토바이|공회전|운행제한|우회|2부제|조기폐차|전기차',
     '대상 차종별 실제 주행·가동이 얼마나 달라지는지부터 확인합니다. 우회 운행과 장치 설치 후 조기폐차처럼 효과가 겹치는 경우도 확인합니다.',
     '차종·연료·연식, 대상 대수와 실제 주행거리, 시행시간과 대체 운행'),
    ('난방·건물', r'난방|보일러|히트펌프|열펌프|단열|장작|난로|창호',
     '같은 난방량을 공급하는 데 필요한 연료·전력과 설치·운영비를 비교합니다.',
     '대상 가구 또는 건물, 기존 난방 사용량과 효율, 대안의 사용량 또는 성능'),
    ('VOC·유기용제', r'VOC|용제|도장|도료|세탁소|인쇄소|활성탄|증기\s*회수',
     '제품에 든 VOC와 공기 중 실제 방출을 구분합니다. 기준·대안 사용량과 함유량만 있어도 제품 물질수지를 계산할 수 있습니다.',
     '기준·대안의 사용량과 함유량, 공기 방출을 보려면 회수율 또는 배출분율'),
    ('농축산·야외 소각', r'축산|축사|분뇨|돈사|양돈|농가|비료|퇴비|볏짚|액비|감귤\s*가지|영농|농업\s*부산물|논밭|(?:노천|야외)\s*소각|암모니아',
     '분뇨 저장·처리와 비료 살포, 농업 부산물 소각은 배출을 만드는 활동과 계절이 서로 다릅니다.',
     '축종·처리량 또는 비료량·살포일, 적용 방식과 비교 가능한 배출계수'),
    ('생활배출·노출 보호', r'조리|음식점|식당|직화|숯불|노점|공기정화|공기청정|필터\s*교체|교실|보행자\s*노출',
     '오염원을 줄이는 조치와 시설 이용자의 노출을 줄이는 조치는 각각 배출과 노출 지표로 확인합니다.',
     '배출원·시설 유형, 운영시간, 이용 인구와 실내외 관측'),
)

PURPOSES = (
    (r'노출|건강|편익|천식|오존|측정소|농도|주변\s*(?:PM[- ]?(?:10|2\.5)|초미세먼지|미세먼지)', '농도·노출', '배출 변화와 관측 농도 사이에는 날씨·배경농도·대기 반응이 작용합니다. 농도나 건강 영향을 보려면 대상 지역·기간에 적용 가능한 별도 근거가 필요합니다.'),
    (r'실측|원자료|관측|전후|결측|검증|결산|지급|공개|비슷한\s*바람', '공개자료·현장 검증', '시설이나 측정소, 비교 기간을 맞추면 확보된 실측·집행자료를 확인할 수 있습니다. 관측이 비어 있는 날은 0으로 계산하지 않습니다.'),
    (r'예산|사업비|운영비|보조금|지원금|시비|수익|국비|얼마|경제|비용|돈|[0-9]\s*억', '예산·실행 가능성', '같은 기간의 설치비·운영비를 맞추고, 시군비·국비·민간 부담 중 어떤 예산에 맞출지 확인합니다.'),
    (r'계절|월별|늦|연도별|순서|주기|계속|먼저|기간|설치.{0,8}개월', '시행 일정', '발주·설치·실제 운영·효과가 시작되는 달을 구분하면 예산 지출과 효과가 다른 달에 생기는 계획을 검토할 수 있습니다.'),
    (r'예보|예측|고농도|놓치', '고농도 대응', '대응 규칙을 비교하려면 예보 발행 시각, 대상 날짜, 기준 농도와 당일 관측을 같은 지역에서 맞춰야 합니다.'),
    (r'감축|저감|줄이|줄어|효과', '배출 변화', '비교할 대안과 감축 지표를 정하면 시행 전후의 실제 활동과 물질별 배출을 확인할 수 있습니다.'),
)


PRIORITIES = (
    ('배출 변화', '배출 감축을 우선해서 비교하고 싶어요.'),
    ('예산·실행 가능성', '지자체 실제 지출을 기준으로 비교하고 싶어요.'),
    ('농도·노출', '주민 노출을 기준으로 비교하고 싶어요.'),
)


def open_burning(text):
    return bool(re.search(r'(?:노천|야외)\s*소각', text) or
                re.search(r'영농|농촌|농업\s*부산물|농작물|농경지|볏짚|논밭|과수원', text)
                and re.search(r'소각(?!\s*(?:장|시설|로|기))|태우', text))


def _specific_step(text, topics):
    if '차량·장비' in topics and re.search(r'배달.{0,15}(?:이륜차|오토바이)',text) and re.search(r'전환|교체',text):
        from .extraction_grounding import positive_species

        labels = {'NOx':'질소산화물'}
        species = '·'.join(labels.get(key,key) for key in dict.fromkeys(positive_species(text)))
        return ('대체되는 실제 주행거리에 기존과 전환 차량의 물질별 배출계수 차이를 적용합니다. '
                f'{species or "요청 물질"} 감축량은 각각 계산하고, 전환 대수와 실제 운행 대수는 구분합니다.',
                '전환 대안은 전기 이륜차인가요? 다른 차종이나 연료를 검토하신다면 알려주세요.')
    if '농축산·야외 소각' in topics and re.search(r'퇴비(?:의)?\s*야적장|퇴비\s*보관장',text) and re.search(r'지붕|덮개',text):
        return ('지붕 전후의 퇴비 저장단계 NH₃ 배출을 같은 기간과 처리량으로 비교합니다. '
                '축사 전체 감축률에는 함께 운영하는 축사·저장·처리 단계의 기준 배출량도 필요합니다.',
                '지붕 설치 전후의 퇴비 처리량이나 저장장 배출 측정 자료가 있나요?')
    if '주차·환승 수요' in topics:
        lots = re.search(r'주차장\s*(\d+)\s*(?:곳|개소)', text)
        note = f'공영주차장 {lots[1]}곳을 대상으로 보겠습니다. ' if lots else ''
        return (note+'정책 전후 같은 요일과 시간대를 맞추고, 실제 입차·환승 기록으로 요금에 따른 이용 변화를 확인할 수 있습니다.',
                '각 주차장의 기존·변경 요금과 평일·주말 입차 대수를 알고 계신가요?')
    if '농축산·야외 소각' in topics and re.search(r'저장조\s*(?:의\s*)?용량|저장\s*용량', text):
        return ('저장조 용량으로 시작할 수 있습니다. 실제 저장량은 용량과 평균 충전율로, 처리량은 반입·반출 기록으로 확인합니다. '
                '암모니아 비교에는 덮개 적용 전후의 개방 표면적과 저장 기간, 같은 조건의 배출계수가 필요합니다.',
                '농가별 저장조 용량과 평균 충전율을 알고 계신가요?')
    if '사업장·산업공정' in topics and re.search(r'(?:산화\s*장치|축열식\s*연소|RTO)', text, re.I):
        return ('VOC는 장치 입·출구의 농도와 유량, 가동시간으로 비교합니다. 보조 연료 사용량과 연소에서 생기는 NOx·CO도 함께 확인할 항목입니다.',
                '장치 종류와 설치 전후 가스 계량값이나 월별 가동시간이 있나요?')
    if '차량·장비' in topics and re.search(r'배차\s*간격', text) and re.search(r'같은\s*요일|요일별', text):
        return ('같은 노선·방향의 같은 요일과 시간대에서 연속 출발 기록 사이의 간격을 비교할 수 있습니다. '
                '실제 배차 간격을 보려면 운행 기록과 공휴일·감회 여부를 함께 확인합니다.',
                '노선과 비교할 두 기간, 출발 정류장을 알려주세요.')
    return None


def guidance(text, previous=None, *, region_known=False):
    """Keep the last named policy when the user only supplies a condition."""
    previous = previous or {}
    if (re.search(r'(?:먼지|배출|감축)\s*\d+(?:\.\d+)?(?![\d.])(?=\s|을|를|이|가|은|는|$)', text)
            and re.search(r'단위|물질',text) and re.search(r'불명확|모호|무슨\s*단위|확인\s*질문',text)):
        prompt='어떤 물질을 어떤 단위로, 어느 지역·기간에 줄이는 목표인가요?'
        detail=('먼저 PM10·PM2.5 중 어느 물질인지와 10의 단위를 확인합니다. '
                'kg·톤이면 배출 질량, µg/m³이면 공기 중 농도입니다. '
                '그다음 줄여야 할 양인지 시행 후 지켜야 할 상한인지와 기준 기간을 확인합니다.')
        return dict(topics=[],purpose='배출 변화',chosen_priority=None,prompt=prompt,answer=detail+'\n\n'+prompt)
    routing_text = re.sub(r'퇴비(?:의)?\s*야적장','퇴비 저장시설',text)
    topics = [label for label, pattern, _, _ in TOPICS if re.search(pattern, routing_text, re.I)]
    purposes = [(label, detail) for pattern, label, detail in PURPOSES if re.search(pattern, text)]
    if not topics:
        topics = previous.get('topics', [])
    if not purposes and previous.get('purpose'):
        purposes = [(label, detail) for _, label, detail in PURPOSES if label == previous['purpose']]
    if not topics and not purposes:
        return None
    purpose, detail = purposes[0] if purposes else ('사업 검토', '')
    stated_priority = next((label for label, example in PRIORITIES if example == text), None)
    if not stated_priority and purposes and re.search(r'우선|기준으로|가장\s*중요', text):
        stated_priority = purpose
    chosen = stated_priority or previous.get('chosen_priority')
    if chosen:
        purpose, detail = next(((label, body) for _, label, body in PURPOSES if label == chosen), (purpose, detail))
    if not topics and purpose == '배출 변화' and not re.search(r'정책|사업|미세먼지|배출', text):
        return None
    lines = []
    if open_burning(text):
        lines.append('논밭에서 태운 부산물은 실제 소각에 쓰인 건조 중량으로 따로 확인합니다. 파쇄기 대여와 단속을 비교하려면 각 조치로 피한 노천소각량과 집행비가 필요합니다.')
    for label, _, step, needs in TOPICS:
        if label in topics:
            lines.append(f'**{label}** · {step} 필요한 자료는 {needs}입니다.')
    specific = _specific_step(text,topics)
    if specific:
        detail, prompt = specific
    elif len(topics) > 1 and not chosen:
        prompt = '말씀하신 후보를 함께 검토할 때 가장 먼저 비교할 기준은 무엇인가요? 배출 감축, 지자체 지출, 주민 노출 중 하나를 골라 주셔도 됩니다.'
    elif topics:
        prompt = '검토할 시설·구간이나 가지고 계신 자료를 알려주세요.' if region_known else '대상 지역이나 시설·구간 이름을 알려주세요.'
    else:
        prompt = '비교할 사업이나 시설 이름을 알려주세요. 아직 후보가 없다면 대상 지역과 가장 중요한 성과부터 알려주세요.'
    answer = '\n\n'.join([*lines, *([detail] if detail else []), prompt])
    return dict(topics=topics, purpose=purpose, chosen_priority=chosen, prompt=prompt, answer=answer)
