"""Source-bound explanations that do not replace a quantitative request."""
from .conversation_state import archive_result

from copy import deepcopy
import re

VERSION='policy_explanation_v1'
EARLY_SCOPE_CARDS = frozenset({'work_shift_forecast', 'forecast_vote_inputs', 'forecast_vote_missing',
                               'wildfire_evacuation', 'wildfire_care_facility', 'manure_scrubber_opex',
                               'joint_municipal_costs', 'coastal_project_boundary', 'coastal_project_cost',
                               'coastal_project_selected', 'coating_oxidizer_schedule', 'drying_gas_separate',
                               'activity_log_gaps', 'activity_log_sources'})
ACTIVITY_LOG = r'(?:운행|출장|가동|작업)(?:기록|일지|원장|결과|표|여부)|청소차(?:일지|기록|운행표)'
LOG_GAP = r'빈칸|비어|누락|결측|기록(?:이|은)?없|0일로|미기록'
LOG_MISSING_DAYS = r'기록(?:이|은)?없는날(?:에)?만.{0,12}결측'
LOG_COST = r'정비일|휴차일|미운행일'
LOG_COUNT = r'따로(?:세|집계|계수)|각각(?:세|집계|계수)'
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
    'eea_manure':('EMEP/EEA · 분뇨 관리 배출량 산정','https://www.eea.europa.eu/en/analysis/publications/emep-eea-guidebook-2023/part-b-sectoral-guidance-chapters/3-agriculture/3-b-manure-management-2023'),
    'unece_ammonia':('UNECE · 농업 암모니아 저감 지침','https://unece.org/environment-policy/publications/framework-code-good-agricultural-practice-reducing-ammonia'),
    'epa_piles':('US EPA · 골재 취급·야적 배출 산정','https://gaftp.epa.gov/ap42/ch13/s024/final/c13s02-4.pdf'),
    'epa_wind':('US EPA · 산업 현장 바람 침식 산정','https://gaftp.epa.gov/ap42/ch13/s025/final/c13s02-5.pdf'),
    'epa_cooking':('US EPA · 조리 방식별 배출량 산정','https://nepis.epa.gov/Exe/ZyPURL.cgi?Dockey=P1016YFV.txt'),
    'eea_machinery':('EMEP/EEA · 비도로 장비 배출량 산정','https://www.eea.europa.eu/en/analysis/publications/emep-eea-guidebook-2023/part-b-sectoral-guidance-chapters/1-energy/1-a-combustion/1-a-4-non-road-1'),
    'wildfire_evacuations':('행정안전부 · 산불 행동요령','https://safekorea.go.kr/safekorea-kor/acts/nacts/action-guide.do?actsHeaderTitle=%EC%82%B0%EB%B6%88&category=forestFires&menuSn=4'),
    'wildfire_exposure':('US EPA · 산불 연기와 보건 대응','https://nepis.epa.gov/Exe/ZyPURL.cgi?Dockey=P100YCTE.txt'),
    'epa_scrubber':('US EPA · 습식 세정기 점검과 평가','https://nepis.epa.gov/Exe/ZyPURL.cgi?Dockey=50000KBR.TXT'),
    'epa_oxidizer':('US EPA · 열산화장치 운전과 배출 확인','https://www.epa.gov/air-emissions-monitoring-knowledge-base/monitoring-control-technique-thermal-oxidizer'),
}
CARDS={
    'independent_answer_review':dict(
        answer='같은 질문·입력·자료 버전으로 답을 받은 뒤 질문 적합성, 수치 오차, 재현 가능성을 따로 채점하세요. 질문 적합성은 지역·기간·물질·비용 경계와 후속 조건을 지켰는지 봅니다.',
        action='기대 수치를 아는 사례는 원자료나 독립 계산과 대조하고 절대차·단위를 기록합니다. 기대 수치가 없는 사례는 지원 범위, 필요한 확인 질문, 명시한 가정을 검사하고, 비교 가능한 숫자가 생기면 따로 채점합니다.',
        needed='모델·자료 버전, 질문과 후속 순서, 실제 실행한 답과 계산 기록, 비교 기준으로 고정한 출처',
        boundary='외부 AI는 실제 실행해서 응답을 받은 문항만 비교표에 넣습니다. 실행하지 않은 문항은 별도 표시하고 점수의 분모에서 뺍니다.',sources=()),
    'shared_throughput':dict(
        answer='같은 원료를 컨베이어로 옮긴 뒤 운반차에 싣는다면 처리량은 한 번 기록합니다. 배출량은 컨베이어 이송, 차량 주행처럼 실제 먼지가 발생한 작업별로 활동량과 배출계수를 곱해 더합니다.',
        action='기준안과 대안에서 작업별 출발점과 도착점을 적고, 운송 배출계수에 상하차 먼지가 이미 포함돼 있으면 그 항목을 다시 합산하지 않습니다.',
        needed='물량의 이동 경로, 작업별 처리량·차량거리·배출계수, 각 계수에 포함된 작업의 범위',
        boundary='총 처리량과 작업별 배출량을 각각 기록해야 같은 물량에 적용한 여러 조치의 감축을 검산할 수 있습니다.',sources=()),
    'moisture_weight_basis':dict(
        answer='수분이 젖은 총중량의 비율이라면 건조 중량 = 젖은 중량 × (1 − 수분 비율)입니다. 수분이 건조 중량 기준으로 적혀 있다면 건조 중량 = 젖은 중량 ÷ (1 + 수분 비율)을 씁니다.',
        action='운반비는 실제 적재 중량과 운행거리로 계산합니다. 건조물 기준 배출계수에는 건조 중량을 넣습니다. 수거 자료의 단위와 계수의 분모를 먼저 맞춰주세요.',
        needed='젖은 수거 중량, 같은 시료의 수분율과 표기 기준, 건조 중량 기준의 배출계수',
        boundary='수분율을 측정하지 않은 물량은 건조 중량의 범위를 구하려면 적용 가능한 수분율 자료가 필요합니다.',sources=()),
    'aggregate_stockpile':dict(
        answer='골재를 싣고 내릴 때의 먼지와 야적 더미 표면에서 바람에 날리는 먼지를 따로 계산합니다. 높이 제한을 적용하면 노출 면적과 더미 표면의 국지 풍속이 함께 달라질 수 있습니다.',
        action='같은 날의 물량과 기상 조건을 기준으로 기존 배치와 높이 제한안을 비교합니다. 각 안에서 상하차·야적 표면·장비 통행 배출을 합산한 뒤 두 안의 차이를 구합니다.',
        needed='전후 더미의 높이·노출 면적과 재배치 방식, 작업량, 현장 풍속·돌풍, 골재의 수분과 입도',
        boundary='한 더미를 여러 곳으로 나누면 노출 면적도 달라질 수 있습니다. 전후 형상과 풍속이 있어야 높이 제한의 감축량을 판단할 수 있습니다.',
        sources=('epa_piles','epa_wind')),
    'aggregate_missing_weather':dict(
        answer='풍속과 골재 수분을 기록한 날은 관측 조건으로 계산하고, 기록이 없는 날은 별도로 표시합니다. 인근 관측소의 풍속을 쓰는 경우에는 관측소와 현장의 지형·높이 차이를 확인해 대용값으로 표시합니다.',
        action='결측일은 유사 작업의 수분율 범위를 사용한 민감도와, 자료가 있는 날만 남긴 결과를 함께 제시할 수 있습니다. 돌풍으로 생기는 표면 침식은 별도 조건으로 평가합니다.',
        needed='일자별 현장 풍속·돌풍과 골재 수분, 인근 관측소 위치·높이, 강수·살수와 더미 표면 교란 기록',
        boundary='대용 범위까지 근거가 없는 날은 전체 기간의 정밀 감축량을 합산할 때 계산할 수 있는 날짜와 구분합니다.',
        sources=('epa_piles','epa_wind')),
    'engine_replacement_priority':dict(
        answer='고정식과 이동식 장비 각각의 운전시간과 평균 출력에서 먼저 연간 일을 한 양(kWh)을 구합니다. 여기에 같은 부하에서의 기존 장비와 교체 장비 배출계수 차이(g/kWh)를 적용하면 연간 감축량을 비교할 수 있습니다.',
        action='비상 펌프는 시험가동과 비상가동을 따로 기록하세요. 고정식과 이동식 장비의 감축량과 교체·운영비를 대조하고, 펌프의 필수 대기 용량을 확인합니다.',
        needed='장비별 연료·정격출력·실부하·연간 가동시간과 교체 장비 유형, 물질별 배출계수, 설치·운영비',
        boundary='가동시간이 긴 장비를 우선 검토할 수 있습니다. 최종 순위는 단위 가동당 배출 차이와 예산, 비상 업무 조건에 따라 달라집니다.',
        sources=('eea_machinery',)),
    'engine_outage_reserve':dict(
        answer='정전 중에도 필요한 펌프 가동은 교체안이 충족해야 할 조건입니다. 전원이 끊겼을 때도 필요한 유량과 양정을 낼 수 있는 장비가 남는 조합만 비용·배출을 비교합니다.',
        action='기동 가능 전력원이 무엇인지, 기존 비상 전원으로 몇 대를 얼마 동안 가동할 수 있는지 알려주세요. 정전·시험 운전 시간을 평상시 운전과 따로 적용합니다.',
        needed='정전 때 필요한 최소 가동 대수·유량·시간, 장비별 전원과 기동부하, 발전기·배터리 또는 독립 연료 장비의 실제 가용성',
        boundary='연간 배출이 적은 교체안이라도 정전 조건을 충족하는지는 장비와 전원 자료가 있어야 확인할 수 있습니다.',
        sources=()),
    'cooking_measurement_scope':dict(
        answer='배기덕트 한 곳의 측정값은 그 매장과 측정한 조리 조건을 대표합니다. 제과점과 튀김점은 장비·처리량·배기와 포집률이 다를 수 있어 매장 유형별로 확인해야 합니다.',
        action='매장별 같은 시간대 농도와 배기 유량을 곱해 덕트 배출률을 구하고 영업시간에 맞춰 합산합니다. 지원 전후의 실외 배출에 후드에 잡히지 않은 부분도 포함할지 정합니다.',
        needed='조리 장비별 가동시간과 식재료 처리량, 전후 배기 유량·입자 농도·포집 효율, 설치비와 관리비',
        boundary='해외 조리 계수는 계산 방법의 참고입니다. 국내 제과점과 튀김점에 적용할 값은 해당 장비나 비교 가능한 국내 측정에서 확인합니다.',
        sources=('epa_cooking',)),
    'manure_scrubber_opex':dict(
        answer='전기료는 팬·순환펌프 각각의 평균 소비전력(kW)에 운전시간과 전기 단가를 곱해 합산합니다. 폐수 처리비는 세정액 순환량이 아니라 실제로 배출해 처리한 양과 처리단가를 곱합니다.',
        action='먼저 전기와 폐수 처리비를 각각 계산하고, 약품·보충수·정비비를 운영비에 추가합니다. 암모니아 감축량은 같은 시간의 입·출구 농도와 기체 유량으로 별도 계산합니다.',
        needed='팬·펌프 실측 전력 또는 가동 부하와 운전시간, 전기 단가, 실제 폐수 처리량·처리 단가, 약품과 정비 비용',
        boundary='습식 세정기 운전 자료는 항목과 산식을 설정하는 데 참고합니다. 실제 돈사의 단가는 해당 계약과 가동 기록을 적용합니다.',sources=('epa_scrubber',)),
    'thermal_oxidizer_effect':dict(
        answer='열산화장치의 VOC 감축은 입·출구에서 같은 운전 조건으로 측정한 VOC 질량의 차이입니다. 가스 사용량과 NOx·CO·CO₂는 VOC 감축과 별도로 전후 변화를 기록합니다.',
        action='공장마다 실측 가스 사용, 회수열 운전, 기동·정상운전·우회 여부를 나누면 한 공장의 평균을 다른 공장에 적용하는 오차를 줄일 수 있습니다.',
        needed='장치별 입·출구 농도와 유량, 가동시간, 실제 연료 계량과 열회수, NOx·CO 등 배출 측정',
        boundary='산화장치 유형이나 설치 대수만으로 사업장의 가스 소비 증가량을 정하기 어렵습니다.',sources=('epa_oxidizer',)),
    'coating_oxidizer_schedule':dict(
        answer='수성도료를 먼저 적용한 기간에는 바뀐 도료의 VOC 발생량을 계산합니다. 산화장치가 가동되기 시작한 뒤에는 그 발생량 중 실제로 포집된 양에 장치의 처리효율을 적용합니다.',
        action='동시에 바꾸는 안과 도료를 먼저 바꾸는 안의 적용일을 각각 써 주세요. 같은 연도 안에서 기존 상태, 도료만 적용, 둘 다 적용한 기간의 배출을 합산합니다.',
        needed='두 방식의 도료 사용량·VOC 함유량·공기배출분율, 포집율과 산화효율, 장치 시운전·정상가동 일자, 계측한 연료 사용량',
        boundary='장치 성능은 도료 변경 후 농도·운전 조건에 따라 달라질 수 있어 기존 조건의 효율을 적용할 때는 그 근거가 필요합니다.',sources=('epa_oxidizer',)),
    'drying_gas_separate':dict(
        answer='건조 공정의 가스는 산화장치의 보조 연료와 따로 기록합니다. 각각 시행 전후 사용량을 비교한 뒤 전체 가스 변화는 두 항목의 차이를 더합니다.',
        action='건조와 산화장치 각각의 가스 단위·계량 기간·가동시간을 알려주세요. 열회수가 건조용 가스를 줄인 경우는 건조 항목에서 한 번만 반영합니다.',
        needed='건조와 산화장치의 전후 계량, 두 공정의 정상가동 일정, 회수열이 반영된 계량 경계, 가스단가',
        boundary='가스 사용량은 연소 비용·배출을 검토하는 입력입니다. VOC 감축은 도료와 포집·산화의 물질수지에서 계산합니다.',sources=('epa_oxidizer',)),
    'shredding_effect_timing':dict(
        answer='올해 파쇄비는 실제 지출 연도에, 감축은 파쇄 덕분에 원래 태웠을 물량이 발생하지 않은 다음 농번기에 기록합니다.',
        action='올해는 계약액·실지출·파쇄 건조중량을, 다음 농번기는 시행하지 않았을 때 태웠을 추정 물량과 실제 소각량을 적습니다. 두 물량의 차이와 해당 물질 배출계수로 감축량을 구합니다.',
        needed='실제 비용 지급일, 파쇄 대상 건조 중량, 소각을 대신한 양과 기준 농번기, 물질별 배출계수',
        boundary='파쇄한 모든 물량이 원래 소각될 물량이었는지 확인해야 하며, 연도별 비용과 감축을 다른 시점에 기록할 수 있습니다.',sources=()),
    'joint_municipal_costs':dict(
        answer='공동 장비의 전체 운영비를 먼저 구하고, 각 도시가 실제로 내는 금액과 각 지역의 감축 효과를 별도 열에 둡니다. 비용을 낸 지역과 감축이 생긴 지역이 달라도 전체 사업비를 한 번만 합산합니다.',
        action='공통비와 도시별 직접 부담 비용을 분리하세요. 공통비를 절반씩 나누는 경우 그 금액을 각 시에 반씩 적용하고, 각 도시의 추가 운행비는 부담한 곳에 더합니다.',
        needed='공동 운영협약의 분담 비율, 공통 항목과 시별 직접비, 각 지역의 실제 장비 운행과 동일 기준의 배출·농도 변화',
        boundary='배출 감축량과 거주지역의 농도·수혜는 지표가 다르므로 각각 추적합니다.',sources=('kdi',)),
    'coastal_project_boundary':dict(
        answer='구 전체 사업과 해수욕장 주변 사업은 평가 경계를 먼저 구분합니다. 부산 전체 평균이나 구 단위 관측은 배경을 보는 데 쓰고, 사업 시행 구간의 농도는 인근 현장 자료와 대조합니다.',
        action='해수욕장 주변의 대상 도로·시설과 거리 범위인지, 해당 구 전체 사업인지 알려주세요. 같은 날짜·시간대의 구역 내 관측과 도시 평균값을 비교할 수 있습니다.',
        needed='공고의 사업 지점과 행정·현장 경계, 측정소 위치·계측 시각, 지역 기상·교통 및 함께 비교할 지점',
        boundary='도시 평균을 해변 주변 사업의 관측값이나 감축량으로 그대로 적용하기 어렵습니다.',sources=('epa_sensor_siting',)),
    'coastal_project_cost':dict(
        answer='먼저 공고가 해당 구 전체와 해수욕장 주변 중 어느 범위인지 확인합니다. 사업비에 운영비가 빠져 있으면 운영 연도별 추가 비용을 따로 더해야 합니다.',
        action='설치·설계·부대공사 중 이미 포함된 항목과 미포함 항목을 계약서에서 확인하세요. 운영 인력·전기·소모품·유지보수 비용을 같은 평가 기간으로 정리하고 기존 사업과 겹치는 지출을 배제합니다.',
        needed='정확한 사업 구역과 비용 내역서, 포함 항목·부가세·가격 기준, 연간 운영일수와 시설 수명, 영업·유지 계약 단가',
        boundary='운영비가 빠져 있다는 가정입니다. 운영 항목과 평가 기간이 확인되면 전체 비용을 함께 비교할 수 있습니다.',sources=('kdi',)),
    'coastal_project_selected':dict(
        answer='해수욕장 인근 구간을 대상으로 좁혔습니다. 관광 교통 조치는 같은 기간에 현장 통행량, 대체 교통이나 우회 경로, 배출과 비용을 비교합니다.',
        action='해수욕장 이름과 대상 도로의 시작·끝, 검토할 요일과 시간대를 알려주세요. 같은 날 인근 측정소의 관측도 대조할 수 있습니다.',
        needed='사업 경계와 규제·대체수단, 해당 구간의 시간대별 교통량·차종, 집행비와 우회 구간',
        boundary='해수욕장의 정확한 위치와 도로 구간이 확인되면 해당 구간의 자료를 적용할 수 있습니다.',sources=()),
    'woody_residue_transport':dict(
        answer='일괄 수거는 운반과 외부 처리 비용, 현장 파쇄는 파쇄 장비·작업 비용과 남은 물량의 운반비를 같은 기간으로 비교합니다.',
        action='차량 km당 계약이면 왕복거리 × 운행 횟수 × km당 단가로 계산합니다. 회당 계약이면 회당 계약단가에 횟수를 곱합니다. 배출은 차량 운행과 현장 파쇄에서 발생한 먼지를 각각 확인합니다.',
        needed='왕복거리, 연차별 실운행 횟수 또는 수거량·적재량, 운반 계약 단가, 파쇄 가동시간·비용과 배출 조건',
        boundary='운반 거리만으로 실제 운반비 또는 감축량을 결정할 수 없습니다.',sources=()),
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
    'road_frequency':dict(
        answer='하루 한 번을 세 번으로 늘리면 작업 횟수는 세 배입니다. 같은 도로를 반복 청소하면 작업 사이에 먼지가 얼마나 다시 쌓이는지에 따라 회차별 효과가 달라집니다. 다른 구간까지 넓히는 경우에는 실제 추가 청소 거리를 계산합니다.',
        action='같은 노선을 한 번 더 도는지, 별도 노선을 추가하는지와 함께 대상 구간과 평가 기간을 알려주세요.',
        needed='회차별 작업 구간·시간, 청소 전후 도로 먼지와 교통량·강우, 차량의 추가 배출과 운영비',
        boundary='시 전체의 효과를 내려면 대상 도로와 각 구의 실제 작업을 같은 기간으로 합산해야 합니다.',
        sources=('seoul_road','road_cleaning_2023','epa_roads')),
    'flood_road_cleaning':dict(
        answer='침수 뒤 처음 수거한 퇴적물에 먼지가 몰렸다면 작업일을 늘려도 수거량과 대기 중 PM10 저감량이 같은 비율로 늘지는 않습니다.',
        action='일자별 수거량과 청소 직후 노면에 남은 입자량을 나란히 봅니다. 청소 사이에 다시 쌓인 먼지를 교통과 재강우 조건에서 확인하고 하루 추가 작업의 비용과 효과를 비교합니다.',
        needed='정확한 구간과 침수·강우 날짜, 날짜별 작업거리·수거량, 청소 전후 재비산 PM10과 교통량',
        boundary='수거한 흙의 무게는 노면에서 수거한 양입니다. 대기로 올라가는 입자량은 같은 조건의 관측이나 배출 산정 근거가 필요합니다.',
        sources=('seoul_road','epa_roads')),
    'car_free_boundary':dict(
        answer='규제 구간의 길을 목록으로 만들고, 검토할 두 구역의 전체 도로에서 그 목록을 빼면 규제에서 빠진 도로를 확인할 수 있습니다. 그중 우회 차량이 늘어난 도로는 주변 영향 구간으로 표시합니다.',
        action='검토할 두 구역의 명칭이나 도로 경계, 주말 차량 제한 공고를 알려주세요. 교차로와 구간의 시작·끝을 맞추면 규제 대상·제외·우회 구간을 구분할 수 있습니다.',
        needed='도로 구간 ID 또는 양쪽 교차로, 적용 날짜와 시간, 교통량 및 우회 경로',
        boundary='구 전체의 도로가 이미 규제 대상이라고 가정하지 않습니다.', sources=()),
    'road_weather_schedule':dict(
        answer='강우로 쉬는 날은 추가 운행일에서 빼고, 출근 시간 전까지 실제 돌 수 있는 노선과 회차만 포함합니다. 같은 노선의 연속 작업과 다른 노선 추가는 각각 계산할 수 있습니다.',
        action='검토할 날짜 범위와 출근 전 작업 가능 시간(예: 05:00~07:00), 회당 실제 작업 거리나 소요시간을 알려주세요.',
        needed='운행 취소에 쓰는 강우 기준 또는 실제 취소일, 노선별 작업 거리와 소요시간, 같은 조건에서 측정한 재비산 PM10',
        boundary='일정이 성립하는지와 실제 PM10 감축량을 따로 확인합니다.',sources=('seoul_road','epa_roads')),
    'shore_berth_priority':dict(
        answer='부두 주변 NOx를 줄이는 게 우선이면 실제로 육상전력으로 대체할 수 있는 보조엔진 가동을 선박별로 비교합니다. 선박별 접속 가능 시간 × 그 시간의 평균 축출력 × 같은 부하의 NOx 배출계수로 대체량을 계산합니다.',
        action='컨테이너선과 관공선 각각의 접속 가능 시간, 보조엔진 부하 또는 평균 축출력, 운전 조건의 NOx 배출계수를 알려주세요.',
        needed='선박별 접안 일정, 실제 연결·전환 시간, 부하별 NOx 계수, 선석의 동시 공급 가능 용량',
        boundary='지역 밖 전력 공급의 배출까지 비교하려면 같은 시간대의 소비단 전력 배출계수도 적용합니다.',sources=()),
    'shore_time_tariff':dict(
        answer='심야 단가는 전기비를 바꿉니다. 부두 주변 NOx 감축량은 그 시간에 실제로 대체한 보조엔진 가동에 따라 달라집니다. 비용 대비 감축을 비교할 때는 시간대별 사용량에 해당 시간의 요금을 곱해 더합니다.',
        action='선박별 접속 가능 시간과 주간·심야 적용 단가를 알려주세요. 절대 감축량 순위와 감축 1kg당 비용 순위를 따로 계산할 수 있습니다.',
        needed='시간대별 사용 전력, 요금 적용 시간과 기준연도, 대체 연료비, 연결 설비의 용량과 접속비',
        boundary='기본·수요 요금과 설치비가 확인되면 운전 변동비와 별도로 적용합니다.',sources=()),
    'shared_electrical_capacity':dict(
        answer='같은 설비를 쓰는 사업은 시간대별 기존 부하에 선박·차량 등 사업별 추가 부하를 합쳐 인입 용량과 대조합니다. 시점마다 가용 kW 안에 드는 조합을 골라야 하므로, 하루 총 전력량만으로는 동시 시행 가능성을 판정하기 어렵습니다.',
        action='선박 접속과 차량 충전의 시간대별 예상 부하, 기존 부하, 계약 또는 변압기 허용 용량을 알려주세요. 시행 가능한 조합을 먼저 정한 뒤 같은 기간 NOx 감축량과 비용을 비교할 수 있습니다.',
        needed='동시 최대부하와 시간대별 여유, 충전·접속 시간 조정 가능 범위, 조치별 NOx 감축량과 단가',
        boundary='비용과 배출 효과를 보더라도 이 시설의 전력 조건은 시간대별 자료로 확인해야 합니다.',sources=()),
    'shore_simultaneous_cap':dict(
        answer='주어진 시간대에는 접속 선박 수와 전력 용량을 둘 다 확인합니다. 선박 수가 한도 이내더라도 선박 연결과 차량 충전의 동시 전력이 인입 용량을 넘을 수 있습니다.',
        action='평일 낮의 시간 범위, 두 척의 접속 전력과 체류 시간, 같은 시간 차량 충전 부하와 기존 부하를 알려주세요.',
        needed='선석별 입출항 시간·접속 kW, 차량별 충전 kW·시간, 기존 부하와 인입 계약 용량, 두 조건의 검토 기간',
        boundary='연간 총 kWh에서 동시 선박 한도나 최대 부하를 환산할 수 없습니다.',sources=()),
    'freight_distance_priority':dict(
        answer='화물차를 주행거리 순으로 교체할 때는 장거리 그룹과 나머지 그룹의 연간 주행거리를 따로 계산합니다. 그룹별 대수 × 연간 운행일수 × 운행일당 거리 × 차량별 배출계수 차이를 합산하면 두 지원안의 직접 배출 변화를 비교할 수 있습니다.',
        action='장거리 그룹과 나머지 그룹의 평균 주행거리와 운행일수, 기존 차량의 연료·연식·차종을 알려주세요.',
        needed='그룹별 주행기록·차량구성, 같은 운행 조건의 차량 배출계수, 실제 교체율과 대당 지원금',
        boundary='브레이크·타이어와 도로먼지, 전력 공급 배출을 포함할지 정하면 그 항목의 자료를 별도로 적용합니다.',sources=()),
    'freight_operating_days':dict(
        answer='연간 운행일수는 차량 한 대의 연간 주행거리를 계산하는 데 씁니다. 주행거리를 운행일당 평균으로 확인했다면 운행일수만 곱합니다. 달력일 평균으로 집계된 거리라면 집계 기준을 먼저 맞춰야 합니다.',
        action='장거리 우선 대상과 나머지 차량의 운행일당 평균 거리와 기존 차량의 연료·연식을 알려주세요.',
        needed='그룹별 거리와 일수의 집계 기준, 차량 구성과 같은 운행 조건의 배출계수',
        boundary='단기 정책 시행 일수와 차량이 연간 실제 운행한 일수를 구분합니다.',sources=()),
    'fertilizer_nitrogen_basis':dict(
        answer='같은 질소 공급량에서 비교하려면 제품 무게를 제품별 질소 함량으로 환산하고, 작물과 살포 시기·방법별로 휘산한 질소의 비율을 적용해야 합니다. 밑거름을 흙으로 덮는 효과와 비료 제품을 바꾸는 효과는 같은 시비량과 조건의 자료에서 비교합니다.',
        action='봄철 대상 필지의 면적, 질소 시비량, 비료 제품과 살포 뒤 흙을 덮기까지 걸리는 시간을 알려주세요.',
        needed='필지·작물별 적용 질소량, 제형과 덮는 방식에 해당하는 배출계수, 동일 시기의 기상·토양 조건',
        boundary='감축량은 투입 질소량에 맞춰 비교하며 제품 1kg당 결과를 그대로 비교하면 공급량 차이가 섞입니다.',sources=()),
    'manure_chain_support':dict(
        answer='저단백 사료는 분뇨로 나오는 질소를 줄이고, 저장조 덮개는 저장 단계의 암모니아 휘산을 줄입니다. 두 조치를 함께 할 때는 사료 변경 후 저장조에 들어오는 질소에 덮개의 저감효과를 적용합니다.',
        action='사료만, 덮개만, 두 조치를 함께 할 때의 같은 기간 비용과 암모니아 감축을 각각 비교합니다. 비용이 가장 낮은 단일안과 감축 1kg당 비용이 낮은 안을 구분합니다.',
        needed='돼지 사육 규모와 사료 전후 질소 배설량, 저장 방식과 덮개 적용률·휘산계수, 사료비 차이와 덮개 설치·운영비',
        boundary='저장 단계에서 남은 질소는 살포 단계에도 영향을 주므로 농장 전체 효과를 보려면 그 단계까지 확인합니다.',
        sources=('eea_manure', 'unece_ammonia')),
    'manure_production_floor':dict(
        answer='같은 출하량을 유지하는 생산 조건을 먼저 적용합니다. 사료만, 덮개만, 동시 시행 각각에서 기준 생산량을 충족하는 안의 암모니아 감축량과 비용을 비교합니다.',
        action='같은 기간의 기준 출하 두수나 출하 중량과 허용 차이를 정하고, 사료 전후 증체량·사료 섭취량·질소 배설량을 함께 확인합니다.',
        needed='기간별 기준 생산량과 생산 단위, 기존·대안 사료의 영양 배합 및 생산 성적, 저장 단계의 휘산·비용',
        boundary='사료의 단백질 비율만으로 같은 생산량이나 농장 전체 감축을 확정할 수 없습니다.',sources=('eea_manure','unece_ammonia')),
    'fertilizer_season_scope':dict(
        answer='첫해 비교 대상에서 여름철 논을 제외하고, 두 대안 모두 같은 봄철 필지와 살포일만 집계합니다. 이후 해에 여름철 논을 포함할지는 별도 조건입니다.',
        action='첫해에 포함할 작물·필지 면적과 해당 필지의 봄철 질소 시비량을 알려주세요.',
        needed='계절별 대상 면적, 작물별 질소 시비량, 각 제형과 살포 방식에 맞는 휘산 계수',
        boundary='이번 비교는 합의한 필지의 활동과 배출만 집계합니다.',sources=()),
    'exposure_presence':dict(
        answer='주민등록 인구는 주민 규모를 파악하는 출발점입니다. 학교 학생·교직원과 노인시설 이용자가 도로 주변의 어느 곳에 얼마나 오래 머무는지 따로 확인해야 합니다. 같은 지역에 등록됐더라도 실제 시설 이용 시간은 다를 수 있습니다.',
        action='시설별 이용 인원과 시간, 시간대별 농도를 맞춰 사람·시간으로 가중합니다. 주민, 학생, 노인시설 이용자를 따로 비교하고 겹치는 인원은 필요한 범위에서 대조합니다.',
        needed='시설 위치·이용 인원·체류시간, 같은 시간대의 실외 농도, 실내 노출을 볼 경우 환기·침투 조건',
        boundary='등록 인구만 확보되면 거주 인구 규모를 먼저 보고하고, 시설별 노출 비교에 필요한 자료를 추가합니다.',sources=()),
    'work_shift_forecast':dict(
        answer='전날 일평균 예보로 조정 기준을 넘긴 날짜를 찾을 수 있습니다. 그중 실제 근무가 있는 날을 세려면 근무표와 날짜를 맞춰야 합니다.',
        action='평일에 실제 오전 근무가 배정된 날짜와 시간을 알려주세요. 일평균 기준을 넘긴 근무일 수와 오전 근로자 노출은 각각 계산합니다.',
        needed='조정 대상 근무표, 공휴일 포함 여부, 당시 전날 발행한 일별 예보나 보관 재현값, 오전 노출을 보려면 시간별 농도와 작업 장소',
        boundary='일평균 예상값은 오전 시간대 농도를 뜻하지 않습니다. 실제 현장 조정일을 확인하려면 조치 기록도 필요합니다.', sources=()),
    'forecast_vote_inputs':dict(
        answer='같은 지역·대상 날짜·발행 시점으로 세 예보를 맞춘 뒤 기준을 넘긴 예보가 두 개 이상인 날을 셉니다. 어떤 세 예보를 사용할지 먼저 정해야 합니다.',
        action='예보 또는 모델 세 개의 이름을 알려주세요. 점예측과 구간 상한을 섞어서 사용할 경우 어떤 값이 경보 조건인지도 같이 확인합니다.',
        needed='세 예보의 자료원, 대상일과 발행시각, 확정 기준, 해당 날짜의 각 예보 존재 여부',
        boundary='예측 자료가 없는 날은 별도 기록하고 예측이 기준 이하였던 날로 집계하지 않습니다.', sources=()),
    'forecast_vote_missing':dict(
        answer='모델별 예측이 누락된 날짜는 날짜별 표에서 별도 표시합니다. 세 예보로 계산하는 비교에서는 세 값이 모두 있는 날만 분모에 넣습니다.',
        action='비교할 세 예보의 이름을 알려주세요. 각 날짜의 확인된 예보 수와 비어 있는 모델 이름을 표시할 수 있습니다.',
        needed='모델별 발행 시점과 대상일 원장, 그 기간에 누락된 모델·날짜, 누락일에 별도로 적용할 운영 규칙이 있는지',
        boundary='현장에서 두 개만 도착했을 때에도 판단할지 정하면, 완전한 세 예보 비교와 그 운영 규칙을 따로 평가할 수 있습니다.', sources=()),
    'wildfire_evacuation':dict(
        answer='미세먼지 고농도 대응은 농도와 사람의 노출 변화를 봅니다. 산불 대피는 여기에 화재 확산, 이동시간, 이동 수단과 수용 인원을 함께 확인합니다.',
        action='대피 대안의 비용과 노출은 비교하되, 화재 위험과 이동 가능 시간은 별도 조건으로 적용합니다.',
        needed='공식 위험구역·대피계획, 인구와 시설 분포, 이동시간·수용력, 연기 농도와 체류시간, 지원 인력과 차량 비용',
        boundary='사업 검토 결과는 해당 지역의 공식 대피 안내와 구분합니다.', sources=('wildfire_evacuations','wildfire_exposure')),
    'wildfire_care_facility':dict(
        answer='요양시설은 일반 주민과 별도로 검토합니다. 입소자와 근무자의 수, 이동 지원이 필요한 인원, 대피 준비와 이동시간을 시설별로 기록합니다.',
        action='시설별 대피 차량과 인력, 수용할 시설의 여유, 도착까지 의료·돌봄을 유지할 수 있는 조건을 알려주세요.',
        needed='시설별 입소 인원·이동 지원 수준, 이동 수단·수용시설과 소요시간, 이동·대기·대피 장소의 연기 노출',
        boundary='일반 주민의 평균 이동시간이나 농도를 시설 입소자에게 그대로 적용하면 지원 수요를 과소평가할 수 있습니다.',
        sources=('wildfire_evacuations','wildfire_exposure')),
    'schoolyard_surface':dict(
        answer='운동장 마감 변경은 같은 활동에서 발생하는 먼지의 양을 바꿉니다. 사용시간 조정은 먼지가 발생하는 활동량을 바꿉니다. 같은 면적·계절·이용 조건에서 활동량과 활동당 배출계수를 각각 적용하면 두 안을 비교할 수 있습니다.',
        action='마감별 배출 자료와 현재·대안의 이용 시간표를 알려주세요. 수업과 방과후활동의 이용을 따로 기록하면 영향이 드러납니다.',
        needed='표면 재료와 노면 상태, 이용 면적·활동시간, 마감과 기상에 맞는 먼지 측정 또는 배출계수',
        boundary='주변 농도나 학생 노출까지 비교하려면 같은 시간대 측정과 이동 경로를 함께 확인합니다.',sources=()),
    'schoolyard_access':dict(
        answer='방과후활동은 유지하고 바꿀 수 있는 시간이나 마감만 후보에 넣습니다. 현재와 바뀐 이용 시간표를 같은 면적·기상으로 맞추면 제한이 실제로 줄인 활동과 다른 시간으로 옮긴 활동을 구분할 수 있습니다.',
        action='반드시 유지할 시간과 조정 가능한 시간, 현재 활동 장소와 이동할 장소를 알려주세요.',
        needed='필수 수업·방과후 시간, 대상 면적과 대체 공간, 활동 시 노면 상태와 먼지 자료',
        boundary='이용시간이 다른 곳으로 옮겨가는 경우에는 그 공간에서 발생하는 먼지와 이용자 노출도 함께 비교합니다.',sources=()),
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
    'activity_log_gaps':dict(
        answer='운행일지의 빈 칸은 결측으로 남깁니다. 미운행이 확인된 날은 0회로 기록하고, 실제 작업이 확인된 날은 운행 횟수·거리·시간을 집계합니다.',
        action='차량과 날짜가 같은 작업일지·운행기록을 맞추고, 확인된 운영일·미운행일·결측일을 함께 표시합니다.',
        needed='대상 차량·기간, 날짜별 작업 여부, 공휴일·정비 등 미운행 확인 기록',
        boundary='작업 총량을 추정할 때 확인된 날의 합계와 기록 범위를 함께 제시합니다.', sources=()),
    'activity_log_sources':dict(
        answer='계약서는 작업 범위·예정 회차·대가를 확인합니다. GPS 기록은 운행 시간과 도로 경로를 확인합니다. 기사 근무일지의 차량·작업 내용과 시간은 실제 청소 작업을 확인하는 데 씁니다.',
        action='차량번호·날짜·시간을 맞춰 운행과 청소 작업을 구분합니다. 작업 장치나 작업자가 기록한 작업 여부가 있으면 함께 대조합니다.',
        needed='차량별 계약 범위, GPS 경로, 기사 업무·작업일지와 계약 이행 확인 자료',
        boundary='실제 작업이 확인된 구간과 시간만 청소 효과의 활동량에 연결합니다.', sources=()),
}


def classify(text, previous=None):
    n=re.sub(r'\s+','',text).lower()
    if re.search(r'새질문|처음부터', n):
        previous = None
    if re.search(ACTIVITY_LOG,n) or previous in ('activity_log_gaps','activity_log_sources'):
        if (len(re.findall(r'계약서|gps|근무일지|작업장치',n))>=2
                and re.search(r'증거|역할|구분|대조|무엇으로|뭘로',n)):
            return 'activity_log_sources'
        if re.search(LOG_GAP,n) and re.search(r'겠|확인|구분|표시|어떻|0일로|결측',n):
            return 'activity_log_gaps'
    if re.search(r'돈사|축사|양돈|축산', n) and '세정' in n and re.search(r'폐수|운영비|전기|전력', n):
        return 'manure_scrubber_opex'
    if previous in ('thermal_oxidizer_effect', 'coating_oxidizer_schedule', 'drying_gas_separate') and re.search(r'건조.{0,12}가스', n):
        return 'drying_gas_separate'
    if '산화장치' in n and '도료' in n and re.search(r'먼저|순서|동시에|한꺼번', n):
        return 'coating_oxidizer_schedule'
    if '산화장치' in n and re.search(r'도장|용제|voc', n) and re.search(r'가스|연료|nox|일산화탄소', n):
        return 'thermal_oxidizer_effect'
    if '파쇄' in n and '소각' in n and re.search(r'농번기|다음해', n) and re.search(r'올해|금년|연도별', n):
        return 'shredding_effect_timing'
    if previous == 'joint_municipal_costs' and re.search(r'공통비|분담|절반씩|부담', n):
        return 'joint_municipal_costs'
    if re.search(r'공동.{0,22}(?:운영|장비)', n) and re.search(r'비용|운행비|부담', n) and re.search(r'감축.*나타|수혜|다른지역', n):
        return 'joint_municipal_costs'
    if previous in ('coastal_project_boundary', 'coastal_project_cost', 'coastal_project_selected') and re.search(r'해수욕장|해변', n) and re.search(r'인근|주변', n) and re.search(r'구간만|근처만|주변만|한정', n):
        return 'coastal_project_selected'
    if re.search(r'해수욕장|해변', n) and re.search(r'구전체|전체구역|도시평균|현장자료', n) and re.search(r'사업|대상', n):
        return 'coastal_project_cost' if re.search(r'운영비.{0,8}(?:빠|제외|별도)', n) else 'coastal_project_boundary'
    if previous in ('wildfire_evacuation', 'wildfire_care_facility') and re.search(r'요양시설|요양원|요양병원', n):
        return 'wildfire_care_facility'
    if '산불' in n and '대피' in n and re.search(r'비용|건강|노출|평가', n):
        return 'wildfire_evacuation'
    if previous == 'work_shift_forecast' and re.search(r'평일|오전|오후|교대|근무', n):
        return 'work_shift_forecast'
    if re.search(r'근로자|근무', n) and re.search(r'전날예보|하루앞예보', n) and re.search(r'작업조정|근무조정', n):
        return 'work_shift_forecast'
    if previous in ('forecast_vote_inputs', 'forecast_vote_missing') and re.search(r'누락|결측|값이없|빠진날', n):
        return 'forecast_vote_missing'
    if (re.search(r'예보(?:세|3)개', n) and re.search(r'(?:세|3)개중(?:두|2)개', n) and '대응' in n
            and not re.search(r'timestral|회귀|기상선택|관측유지|총예산|일당', n)):
        return 'forecast_vote_inputs'
    if '침수' in n and '도로' in n and re.search(r'청소|수거량', n) and re.search(r'효과|비례', n):
        return 'flood_road_cleaning'
    if re.search(r'차없는거리|차량없는거리|보행전용', n) and re.search(r'빠진도로|제외구간|우회구간|제외된도로', n):
        return 'car_free_boundary'
    if re.search(r'골재|야적', n) or previous in ('aggregate_stockpile', 'aggregate_missing_weather'):
        if re.search(r'풍속|돌풍|수분', n) and re.search(r'기록하지않|빠진날|결측|자료가없|측정하지않', n):
            return 'aggregate_missing_weather'
        if re.search(r'더미|야적', n) and re.search(r'높이|배치|노출면적', n):
            return 'aggregate_stockpile'
    if previous in ('engine_replacement_priority', 'engine_outage_reserve') and re.search(r'정전|비상전원', n) and re.search(r'최소|가동|예비', n):
        return 'engine_outage_reserve'
    if re.search(r'고정식(?:엔진|장비|펌프)', n) and re.search(r'이동식(?:엔진|장비|펌프)', n) and re.search(r'교체|저공해|우선', n):
        return 'engine_replacement_priority'
    if re.search(r'배기덕트|후드', n) and re.search(r'제과점|튀김점|조리|매장', n) and re.search(r'한건|한곳|모든매장|대표', n):
        return 'cooking_measurement_scope'
    if re.search(r'파쇄', n) and re.search(r'수거|운반', n) and re.search(r'산림|나뭇가지|가지|잔재물', n):
        return 'woody_residue_transport'
    if previous == 'woody_residue_transport' and re.search(r'왕복(?:운반)?거리', n):
        return 'woody_residue_transport'
    benchmark = bool(re.search(r'외부(?:보고서|ai|모델)|다른ai|일반llm|chatgpt|claude', n))
    if benchmark and re.search(r'평가기준|재현가능성|수치오차|같은입력|동일질문|기대값|실제로실행', n):
        return 'independent_answer_review'
    if previous == 'independent_answer_review' and re.search(r'외부ai결과|실행한경우만|기대값을모르|수치오차', n):
        return 'independent_answer_review'
    if re.search(r'컨베이어|상하차|운반차', n) and re.search(r'같은물량|동일물량|물량을한번', n):
        return 'shared_throughput'
    if re.search(r'젖은|수분율|함수율', n) and re.search(r'건조연료|건조중량|건량기준|건조기준', n):
        return 'moisture_weight_basis'
    if re.search(r'먼지저감제|먼지억제제|약제',n) and re.search(r'포장종류|다른포장|다른노면',n) and re.search(r'적용|옮겨|전용',n):
        return 'road_treatment_transfer'
    if re.search(r'센서|측정기',n) and re.search(r'높이|운동장.{0,30}정문',n) and re.search(r'비교가능|비교할수|어느걸|어느쪽|값이다르|높이가달',n):
        return 'paired_sensor_comparability'
    if previous in ('road_frequency', 'road_weather_schedule') and re.search(r'비오는날|비가오|강우|출근시간전|출근전|우천',n):
        return 'road_weather_schedule'
    if re.search(r'청소차|도로청소|도로분진흡입차',n) and re.search(r'(?:번|회|횟수).{0,30}(?:늘|그만큼|비례|배로|배만큼)',n):
        return 'road_frequency'
    if previous in ('shore_berth_priority', 'shore_time_tariff') and re.search(r'한밤|심야|시간대',n) and re.search(r'단가|요금',n):
        return 'shore_time_tariff'
    if '육상전력' in n and re.search(r'먼저연결|우선연결|연결우선',n) and re.search(r'nox|질소산화물',n):
        return 'shore_berth_priority'
    if previous in ('shared_electrical_capacity', 'shore_simultaneous_cap') and re.search(r'동시접속|동시연결', n) and '척' in n:
        return 'shore_simultaneous_cap'
    if re.search(r'전력인입|변압기', n) and re.search(r'같은전력설비|동시|함께|조합', n) and re.search(r'용량|상한|한도', n):
        return 'shared_electrical_capacity'
    if previous in ('freight_distance_priority', 'freight_operating_days') and re.search(r'운행일|운행하는날|가동일',n):
        return 'freight_operating_days'
    if re.search(r'화물차|트럭',n) and re.search(r'전기차|전동화|전기화물차',n) and re.search(r'주행거리|장거리|먼저바꾸',n):
        return 'freight_distance_priority'
    if previous in ('fertilizer_nitrogen_basis', 'fertilizer_season_scope') and re.search(r'여름|봄철|가을|겨울',n) and re.search(r'제외|빼|한정',n):
        return 'fertilizer_season_scope'
    if re.search(r'비료|밑거름',n) and re.search(r'같은질소|질소공급량|질소투입량',n) and re.search(r'암모니아|nh3',n):
        return 'fertilizer_nitrogen_basis'
    if previous in ('manure_chain_support', 'manure_production_floor') and re.search(r'생산량|출하량|출하중량', n) and re.search(r'유지|같게|줄지', n):
        return 'manure_production_floor'
    if '저단백' in n and re.search(r'저장조.{0,12}덮개|분뇨.{0,12}덮개', n) and re.search(r'암모니아|nh3', n):
        return 'manure_chain_support'
    if '주민등록' in n and re.search(r'체류|학교|노인시설|노출', n) and re.search(r'충분|인구|이용', n):
        return 'exposure_presence'
    if previous in ('schoolyard_surface', 'schoolyard_access') and re.search(r'방과후|활동|사용시간', n) and re.search(r'못|없|제한|금지|유지', n):
        return 'schoolyard_access'
    if '운동장' in n and re.search(r'마감|표면|포장', n) and re.search(r'사용시간|방과후|활동시간|이용감소|이용제한', n) and '먼지' in n:
        return 'schoolyard_surface'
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


_ADJUSTMENT = r'(?:예산|기간|지역|목표|한도|설치|단가|물량).{0,40}(?:바꿔|변경|늘려|줄여|수정|추가|제외)'


def mixed(text):
    n=re.sub(r'\s+','',text).lower()
    direct=r'비교도|비교해|비교하고|계산해줘|계산해주세요|최대화|최소화|추천해|골라줘|찾아줘|제안해줘|평가해줘|산정해|추정해|구해줘|우선순위|계획을짜|방안을|몇가구|몇대를|어디에.{0,15}(?:쓰|투자).{0,15}(?:좋|적절)|얼마나(?:아낄|줄어)'
    numeric=r'(?:\d+(?:\.\d+)?(?:kg|톤|억원|만원|m3|대|가구)|(?:한|두|세|네)대).{0,20}(?:줄여줘|알려줘|비교|계산)'
    selection=r'(?:정책|대안|조합|사업).{0,25}(?:가능한지|찾아|골라|고르|선택|추천|실행).{0,15}(?:확인|알려|줘|해)'
    return bool(re.search('|'.join((direct,numeric,_ADJUSTMENT,selection)),n))


def split_adjustment(text):
    """Keep a standalone explanation from setting the scope of a separate edit."""
    parts = re.split(r'(?<=[?？])\s*', text, maxsplit=1)
    if len(parts) != 2 or mixed(parts[0]):
        return None
    card = classify(parts[0])
    if card and re.match(rf'(?:(?:그리고|그럼|별개로)[,，]?)?{_ADJUSTMENT}', re.sub(r'\s+', '', parts[1])):
        return card, parts[1]
    return None


def render(card):
    entry=CARDS[card]
    text=entry['answer']+'\n\n'+entry['action']+'\n\n더 필요한 자료: '+entry['needed']+'.\n\n'+entry['boundary']
    if entry['sources']:text+='\n\n근거: '+', '.join('['+SOURCES[s][0]+']('+SOURCES[s][1]+')' for s in entry['sources'])
    return text


def explain_only(state,text,card,regions=()):
    from .conversation import new_state
    s=deepcopy(state or new_state())
    archive_result(s)
    s['result']=None;s['revision']+=1
    if card=='combined_heat_measures' and not s.get('route') and not s.get('question'):
        # Preserve this combined-policy scope through parameter-only followups.
        s['fields']['execution_scope']='outside_supported_menu'
        s['explanation_only_scope']='combined_heat_measures'
    if not s['messages'] or card == 'coastal_project_selected':
        from .region_intake import resolve

        region, issue = resolve(text, regions)
        if region and not issue:
            s['fields']['region'] = region
    if card in ('work_shift_forecast', 'forecast_vote_inputs'):
        from .forecast_review_intake import period

        window, _ = period(text)
        if window:
            s['fields']['assessment_window'] = list(window)
    answer = render(card)
    if card == 'activity_log_gaps':
        wording = re.sub(r'\s+','',text)
        if re.search(LOG_MISSING_DAYS,wording):
            answer = '말씀하신 기준대로 기록이 없는 날을 결측으로 둡니다. 기록이 있는 날은 작업 여부를 확인해 분류합니다.\n\n'+answer
        elif re.search(LOG_COST,wording) and re.search(r'비용|지출',wording):
            answer = ('정비로 쉬었다고 확인된 날은 실제 운행일에서 제외합니다. 연료비 같은 운행 변동비는 운행거리·시간에 따라 다시 계산하고, '
                      '계약 고정비와 정비비는 각각 실제 계약·지출 조건을 적용합니다. 정비일과 비용 내역을 알려주시면 해당 항목을 검토할 수 있습니다.\n\n'+answer)
        elif re.search(LOG_COUNT,wording):
            answer = ('차량·날짜·작업 여부가 있는 표나 PDF를 첨부하거나 필요한 행을 붙여주세요. '
                      '같은 평가 기간의 확인 운행일·확인 미운행일·미확인일을 각각 셉니다.\n\n'+answer)
    if card == 'engine_outage_reserve':
        count = re.search(r'최소\s*(\d{1,6}|한|두|세)\s*대(?:는|를|가)?\s*가동', text)
        if count:
            units = {'한': 1, '두': 2, '세': 3}.get(count[1], count[1])
            s['fields']['outage_minimum_units'] = int(units)
            answer = f'정전 중 최소 {units}대 가동 조건을 기록했습니다. '+answer
    if card == 'shore_simultaneous_cap':
        ships = re.search(r'(\d+|한|두|세)\s*척(?:으로|만)?\s*제한', text)
        if ships:
            limit = int({'한': 1, '두': 2, '세': 3}.get(ships[1], ships[1]))
            s['fields']['simultaneous_ships_max'] = limit
            window = '평일 낮 ' if re.search(r'평일\s*낮', text) else ''
            answer = f'{window}동시접속 최대 {limit}척을 적용할 조건으로 기록했습니다. '+answer
    if card == 'work_shift_forecast' and re.search(r'평일\s*오전', text):
        s['fields']['work_shift_scope'] = '평일 오전'
        answer = '평일 오전 근무만 포함하도록 기록했습니다. '+answer
    if card == 'forecast_vote_missing':
        s['fields']['missing_forecast_days'] = '별도 표시'
    if card == 'wildfire_care_facility':
        s['fields']['population_scope'] = '요양시설 별도'
    if card == 'coastal_project_selected':
        s['fields']['geographic_scope'] = '해수욕장 인근 구간'
    if card == 'drying_gas_separate' and re.search(r'따로|별도', text):
        s['fields']['drying_gas_scope'] = '건조 공정 가스 별도 계량'
    if card == 'joint_municipal_costs':
        cities = list(dict.fromkeys(re.findall(r'(?<![가-힣])([가-힣]{2,5}시)(?=입니다|에서|에|[와과의]|\s|[.,]|$)', text)))
        if len(cities) == 2:
            s['fields']['municipal_partners'] = cities
        if re.search(r'공통\s*비용.{0,24}(?:절반|반반)\s*씩', text):
            s['fields']['shared_cost_split'] = '공통 비용의 50%씩'
            partners = '·'.join(s['fields'].get('municipal_partners', ())) or '두 도시'
            answer = f'공통 비용은 {partners}에서 50%씩 부담하는 조건으로 기록했습니다. '+answer
    if card == 'coastal_project_cost':
        from .extraction_grounding import find_money

        amount = find_money(text, '사업비')
        if amount is not None and 0 <= amount <= 10**8:
            cost = round(amount * 1_000_000)
            s['fields']['project_cost_excl_opex_krw'] = cost
            answer = f'사업비 {cost:,}원에 운영비가 빠져 있다고 가정해 검토합니다. '+answer
    s['messages'].extend([dict(role='user',content=text),dict(role='assistant',content=answer)]);s['messages']=s['messages'][-40:]
    s['explanation']=dict(version=VERSION,card=card,numeric_request_preserved=False)
    if s.get('clarification'):s['clarification']['reason']='위 설명은 기존 계산 조건을 변경하지 않았습니다. 이전 확인을 이어서 선택할 수 있습니다.'
    return s
