"""Source-bound explanations that do not replace a quantitative request."""
from .conversation_state import archive_result

from copy import deepcopy
import re

VERSION='policy_explanation_v1'
SOURCES={
    'nair':('국가미세먼지정보센터 · 대기오염물질','https://www.air.go.kr/contents/view.do?contentsId=10&menuId=42'),
    'epa':('EPA · PM2.5 전구물질 지침(2019)','https://www.epa.gov/sites/default/files/2019-05/documents/transmittal_memo_and_pm25_precursor_demo_guidance_5_30_19.pdf'),
    'epa_scenario':('EPA · 대기질 정책의 모형 평가 지침','https://nepis.epa.gov/Exe/ZyPURL.cgi?Dockey=P100W5V2.TXT'),
    'epa_roads':('US EPA · 포장도로 배출계수','https://www.epa.gov/sites/default/files/2020-10/documents/13.2.1_paved_roads.pdf'),
    'kdi':('KDI · 이전비용·경제성 용어','https://infrainfo.kdi.re.kr/pv/intrcn/termIntrcn.do'),
    'seoul_road':('서울연구원 · 미세먼지 저감 위한 도로청소 개선방안(2019)','https://www.si.re.kr/bbs/view.do?key=2024100039&pstSn=1904230008'),
    'road_cleaning_2023':('환경부 · 집중관리도로 청소 전후 측정(2023)','https://epts.kdi.re.kr/archive/frwdHist/view2?EPIC_NUM=237859'),
    'keco_road_measurement':('한국환경공단 · 도로 재비산먼지 이동측정','https://www.keco.or.kr/web/lay1/S1T166C1022/contents.do'),
    'epa_sensor_siting':('US EPA · 대기 센서 설치 위치와 병행측정','https://www.epa.gov/air-sensor-toolbox/guide-siting-and-installing-air-sensors'),
}
CARDS={
    'precursor_conversion':dict(
        answer='SOx·NOx·암모니아·VOC 감축량을 초미세먼지 감축량으로 같은 비율로 환산하거나 그대로 더할 수 없습니다. 2차 입자 생성은 주변 성분과 기상에 따라 달라집니다. 직접 PM2.5 배출과 농도 변화를 구분해야 합니다.',
        action='물질별 배출 변화와 함께 증가하거나 미평가된 물질을 각각 비교할 수 있습니다.',
        needed='공간·계절별 배출 변화, 기상·성분 관측, 적용 범위를 검증한 화학수송 모형 또는 반응함수',
        boundary='현재 이 설명은 해당 지역의 2차 생성·농도 효과를 계산하거나 현장 효과를 검증한 결과가 아닙니다.',sources=('nair','epa')),
    'joint_concentration':dict(
        answer='두 조치의 합산 가능성은 기준, A만 시행, B만 시행, A·B 동시 시행을 같은 기상·지역·시간에서 비교해 판단합니다. 전구물질이 함께 변하면 2차 입자 생성 반응도 달라질 수 있습니다.',
        action='각 경우의 개선량은 기준 농도에서 해당 농도를 뺀 값입니다. 동시 시행 개선량에서 두 개별 개선량의 합을 빼면 상호작용을 확인할 수 있습니다. 차이가 모형 불확실성보다 작을 때 합산 근사를 검토할 수 있습니다.',
        needed='배출원별 전후 배출량, 계절별 기상과 배경농도, 동일한 조건에서 비교한 네 가지 농도와 그 불확실성',
        boundary='여기서는 비교 방법을 안내합니다. 질문에 나온 사업장의 실제 농도 개선량은 네 가지 결과가 있어야 판단할 수 있습니다.',
        sources=('epa','epa_scenario')),
    'observation_mass_boundary':dict(
        answer='측정소 농도와 지역 전체 배출량은 단위와 공간 범위가 다릅니다. PM10 관측만으로 시 전체 PM2.5 배출 감축 톤수를 바로 정할 수 없습니다.',
        action='과거 관측은 같은 측정소·기간과 유효자료 범위를 확인해 배경 정보로 비교합니다.',
        needed='동일 경계의 PM10·PM2.5 관측, 사업 전후 활동과 배출계수, 기상·배경농도·대조지역',
        boundary='관측 변화만으로 정책의 인과효과를 확정하지 않습니다.',sources=('nair',)),
    'combined_heat_measures':dict(
        answer='보일러 교체와 단열은 같은 난방 수요를 함께 줄일 수 있어, 각각 원래 연료량에서 구한 절감액을 단순히 더하면 중복될 수 있습니다. 단열 후 필요한 열량을 먼저 정하고 새 보일러의 효율을 적용하는 방식으로 결합 기준안을 계산해야 합니다.',
        action='현재 보일러 모형의 동일 열서비스 기준을 확인할 수 있습니다. 단열 효과를 임의 비율로 채우지는 않습니다.',
        needed='기존·단열 후 난방 열량, 같은 발열량 기준의 전후 효율, 변동부하·반동과 설치·운영비',
        boundary='이는 모형의 열수지 해석이며 해당 현장의 결합 효과를 측정한 결과가 아닙니다.',sources=()),
    'public_transfer_boundary':dict(
        answer='보조금은 지자체의 지출이자 수혜자의 수입입니다. 사회 전체 경제성에서는 같은 사회 안의 이전지출과 설치·운영에 쓰이는 자원비용을 구분해 이중 계산을 피합니다. 그렇다고 지자체의 재정 부담이나 행정비용이 0이라는 뜻은 아닙니다.',
        action='공공지원 예약액과 민간부담·전체 사업비의 확보 범위를 따로 확인합니다.',
        needed='주체별 연도별 현금흐름, 설치·운영 자원비용과 연료 절감, 중복 없는 편익과 같은 가격·할인 기준',
        boundary='지원금만으로 B/C나 사회적 순편익을 만들지 않으며 정식 예비타당성조사를 대신하지 않습니다.',sources=('kdi',)),
    'road_collection_boundary':dict(
        answer='청소차가 수거한 먼지 무게를 대기 중 PM2.5 배출 감축량과 같다고 볼 수는 없습니다. 입경별 구성과 실제 다시 날리는 비율이 다르고, 청소 과정이나 차량 운행에서 배출이 추가될 수도 있습니다.',
        action='수거량·청소거리와 대기 배출 변화를 구분하고, 입자 질량에는 직접 측정한 값을 사용합니다. 모형 검증의 공개 사례에서 제4차 계절관리제의 도로 PM10 측정과 시도별 청소거리를 확인할 수 있습니다.',
        needed='청소 전후 같은 도로의 입자 부하·교통량·기상, 추가 청소거리와 차량 배출, 비교 가능한 대조기간',
        boundary='서울 연구의 수거·입도 자료는 특정 도로의 조사이며 다른 지역의 정책 인과효과나 주민 건강편익을 직접 검증하지 않습니다.',sources=('seoul_road','road_cleaning_2023','epa_roads')),
    'road_treatment_transfer':dict(
        answer='다른 포장에 시험 결과를 그대로 적용하기는 어렵습니다. 약제가 묻은 노면의 입자 부하, 교통량·차종, 강우와 건조 상태가 달라지면 약효와 지속 기간도 달라질 수 있습니다.',
        action='같은 약제·살포량을 사용해 새 포장에서 전후를 비교하고, 가능하면 같은 시간에 살포하지 않은 유사 구간을 함께 측정하세요.',
        needed='포장 종류와 상태, 살포량·시각, 시간별 재비산 PM10과 배경 농도, 교통·강우·노면 수분',
        boundary='공단의 이동측정값은 재비산 PM10 농도입니다. 다른 포장의 PM2.5나 배출 감축률로 환산할 수 없습니다.',
        sources=('keco_road_measurement','epa_roads')),
    'paired_sensor_comparability':dict(
        answer='두 지점의 값은 같은 시간과 입경, 평균 시간으로 맞춰 나란히 볼 수 있습니다. 센서 높이와 위치가 다르면 센서 자체의 차이와 실제 장소의 차이를 관측값만으로 구분하기 어렵습니다.',
        action='학교 이용자의 노출을 보려면 실제 활동 위치를 대표하는 지점을, 현장 배출 영향을 보려면 같은 높이에서 배출원 쪽과 배경 쪽을 함께 봅니다. 기기 편차는 같은 위치·높이에서 동시에 재어 먼저 확인합니다.',
        needed='각 센서의 높이·위치·기종, 측정 시각·입경·평균 시간·유효자료, 습도·풍향, 가능하면 기준기기와 같은 위치에서 잰 자료',
        boundary='한 지점의 농도를 다른 지점의 주민 노출이나 사업의 인과효과로 바로 해석하지 않습니다.',sources=('epa_sensor_siting',)),
}


def classify(text):
    n=re.sub(r'\s+','',text).lower()
    if re.search(r'먼지저감제|먼지억제제|약제',n) and re.search(r'포장종류|다른포장|다른노면',n) and re.search(r'적용|옮겨|전용',n):
        return 'road_treatment_transfer'
    if re.search(r'센서|측정기',n) and re.search(r'높이|운동장.{0,30}정문',n) and re.search(r'비교가능|비교할수|어느걸|어느쪽|값이다르|높이가달',n):
        return 'paired_sensor_comparability'
    if re.search(r'도로청소|청소차|도로먼지|수거한먼지|먼지수거',n) and re.search(r'무게|수거량|수거한|다시날리|재비산|순효과|대기중|배출감축량이라고',n):
        return 'road_collection_boundary'
    pm=bool(re.search(r'미세먼지|먼지|pm2\.?5|초미세',n))
    precursor=bool(re.search(r'sox|황산화|nox|질소산화|암모니아|nh3|용제|voc|2차생성',n))
    if (pm or precursor) and re.search(r'농도(?:효과|개선|감소|변화)',n) and re.search(r'동시|같이|함께|두조치',n) and re.search(r'더해도|합쳐도|합산|그대로더',n):
        return 'joint_concentration'
    boundary=(bool(re.search(r'pm10',n)) and pm and bool(re.search(r'계산해도|같은지표|줄인것으로|어떻게다른',n))) or (pm and bool(re.search(r'농도|관측소|ug/m3|µg/m3|㎍',n)) and '배출' in n and bool(re.search(r'환산|어떻게다른|같은지표',n)))
    if boundary:return 'observation_mass_boundary'
    judgement=bool(re.search(r'같은비율|같은양|같은질량|단순히더|더하면|더해도|합쳐도|그대로|합산|항상|바로줄|왜|어떤자료|보고하면|보고해도|줄인것으로',n))
    if precursor and judgement and (pm or bool(re.search(r'암모니아|nh3',n)) and bool(re.search(r'nox|질소산화',n))):return 'precursor_conversion'
    if '보일러' in n and re.search(r'단열|창호',n) and re.search(r'두번계산|중복계산|이중계산|더해도|더하면|중복.*피하',n):return 'combined_heat_measures'
    if re.search(r'보조금|지원금|국비|구비',n) and re.search(r'사회|이전지출|이전비용',n) and re.search(r'이유|설명|왜|무슨차이|이중계산|0원|다더하면',n):return 'public_transfer_boundary'
    return None


def mixed(text):
    n=re.sub(r'\s+','',text).lower()
    direct=r'비교도|비교해|비교하고|계산해줘|계산해주세요|최대화|최소화|추천해|골라줘|찾아줘|제안해줘|평가해줘|산정해|추정해|구해줘|우선순위|계획을짜|방안을|몇가구|몇대를|어디에.{0,15}(?:쓰|투자).{0,15}(?:좋|적절)|얼마나(?:아낄|줄어)'
    numeric=r'(?:\d+(?:\.\d+)?(?:kg|톤|억원|만원|m3|대|가구)|(?:한|두|세|네)대).{0,20}(?:줄여줘|알려줘|비교|계산)'
    adjustment=r'(?:예산|기간|지역|목표|한도|설치|단가|물량).{0,40}(?:바꿔|변경|늘려|줄여|수정|추가|제외)'
    selection=r'(?:정책|대안|조합|사업).{0,25}(?:가능한지|찾아|골라|고르|선택|추천|실행).{0,15}(?:확인|알려|줘|해)'
    return bool(re.search('|'.join((direct,numeric,adjustment,selection)),n))


def render(card):
    entry=CARDS[card]
    text=entry['answer']+'\n\n'+entry['action']+'\n\n더 필요한 자료: '+entry['needed']+'.\n\n'+entry['boundary']
    if entry['sources']:text+='\n\n근거: '+', '.join('['+SOURCES[s][0]+']('+SOURCES[s][1]+')' for s in entry['sources'])
    return text


def explain_only(state,text,card):
    from .conversation import new_state
    s=deepcopy(state or new_state())
    archive_result(s)
    s['result']=None;s['revision']+=1
    if card=='combined_heat_measures' and not s.get('route') and not s.get('question'):
        # Preserve this combined-policy scope through parameter-only followups.
        s['fields']['execution_scope']='outside_supported_menu'
        s['explanation_only_scope']='combined_heat_measures'
    s['messages'].extend([dict(role='user',content=text),dict(role='assistant',content=render(card))]);s['messages']=s['messages'][-40:]
    s['explanation']=dict(version=VERSION,card=card,numeric_request_preserved=False)
    if s.get('clarification'):s['clarification']['reason']='위 설명은 기존 계산 조건을 변경하지 않았습니다. 이전 확인을 이어서 선택할 수 있습니다.'
    return s
