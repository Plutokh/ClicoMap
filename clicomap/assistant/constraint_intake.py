"""Pending-constraint ledger: literal requirements are not proxy consent."""
import re
from .scope_waivers import has_waiver

CONDITIONS={
 'ozone':('오존(O3) 조건',r'(?<![A-Za-z0-9])O3(?![A-Za-z0-9])|오존','배출→광화학·기상·농도 반응과 NO 적정 효과의 검증'),
 'carbon':('탄소·온실가스 조건',r'(?<![A-Za-z0-9])CO2(?![A-Za-z0-9])|이산화탄소|온실가스','연료·전력 상류 및 배출계수와 같은 경계의 탄소 원장'),
 'so2':('SO2·이산화황 조건',r'(?<![A-Za-z0-9])SO2(?![A-Za-z0-9])|이산화황','SOx와 SO2의 질량·표기 기준 대응과 해당 기술의 계수'),
 'staffing':('인력 상한',r'(?:전담\s*)?인력.{0,20}(?:명\s*뿐|명\s*(?:한도|이내|이하)|채용.{0,8}불가)|추가\s*인력.{0,12}불가','정책별 준비·집행·유지관리의 인시·인일과 가용 인력'),
 'legislation':('조례·법 개정 제한',r'조례.{0,25}개정.{0,15}(?:어렵|불가|제외)|개정.{0,12}조례.{0,12}(?:어렵|불가|제외)','후보별 법적 실행 요건과 기존 권한·행정 절차'),
 'noise':('소음 제약',r'소음.{0,25}(?:늘|증가|기준|한도|제외|금지)','기술별 운전 소음·시간대·수용체 및 허용 기준'),
 'ownership':('사업 대상 소유 범위',r'(?:구청|시청|지자체|공공기관).{0,12}소유.{0,15}(?:만|한정)|공공\s*시설\s*만|공공\s*시설\s*(?:의|보유|소속)?\s*차량|공공\s*차량\s*만|(?:시청|구청|지자체|공공기관)\s*(?:의|보유|소속|업무용)?\s*(?:차량|자동차)|관용차|공용차','지원 대상·시설 소유·운영 주체별 적격 후보와 실제 보유량'),
 'private_cost':('민간 부담 한도',r'(?:민간.{0,18}부담|자부담).{0,18}(?:0\s*원|없어야|없이|이하|한도)','공공지원금과 별도의 자부담·전체 운영비·민간 분담표'),
 'equity_budget_share':('보호 지역 최소 예산 비중',
    r'(?:학교\s*주변|취약\s*(?:지역|계층)|농촌|동네|지역별)[^.!?\n]{0,30}(?:예산|지원금|보조금|배정액)[^.!?\n]{0,16}(?:최소\s*\d+(?:\.\d+)?\s*%|\d+(?:\.\d+)?\s*%\s*이상)',
    '보호할 지역의 경계, 지역별 배정액과 총예산의 범위, 사업별로 집행할 지역과 감축 효과'),
 'space':('설치 공간 제약',r'(?:설치\s*)?공간.{0,16}(?:전혀\s*없|없어|없습|불가|제한)','장치별 필요 공간·부지·접속 설비와 현장 배치'),
 'electric_capacity':('공동 전력 인입 용량',r'(?:전력\s*인입|변압기|공동\s*전력\s*설비).{0,22}(?:초과|넘지|상한|한도|부족)','시간대별 기존 부하와 각 정책의 최대 전력, 사용 가능한 인입·변압 용량'),
 'vehicle_support':('차량 지원사업 제외',r'차량\s*지원\s*사업.{0,18}(?:할\s*수\s*없|불가|제외)|차량\s*지원.{0,15}불가능','차량 장치 후보 제외와 고정 물량의 충돌 여부'),
 'vehicle_scope':('차량 정책 수단 확인',r'(?!)','차량 교체·배출저감장치·운행제한 중 검토할 정책과 대상 차종'),
 'vehicle_other':('명시한 조기폐차 정책',r'(?!)','조기폐차 대상·배출 효과·비용의 근거와 해당 계산모형'),
 'traffic_reduction_required':('통행량 감소 요구',r'(?:통행|운행)\s*(?:을|를|은|는)?\s*(?:줄이지|감축하지)\s*않으면\s*(?:안|어렵|곤란|불가)','정책별 실제 통행량·준수율·우회와 기준 대비 변화'),
}

RELEASE_ALIASES={'ozone':r'O3|오존','carbon':r'CO2|이산화탄소|온실가스','so2':r'SO2|이산화황',
 'staffing':'인력','legislation':'조례','noise':'소음','ownership':'소유','private_cost':r'민간\s*부담',
 'space':r'설치\s*공간|공간','electric_capacity':r'전력\s*인입\s*(?:용량|제약)|변압기\s*용량',
 'vehicle_support':r'차량\s*지원\s*제약',
 'equity_budget_share':r'(?:보호\s*지역|취약\s*지역|학교\s*주변|지역별)\s*(?:최소\s*)?(?:예산|지원금|예산\s*비중)\s*(?:제약|조건)?',
 'vehicle_scope':r'차량\s*정책\s*수단','vehicle_other':r'조기\s*폐차\s*정책',
 'traffic_reduction_required':r'통행량\s*감소\s*(?:요구|조건)'}


def actions(text):
    text=text.translate(str.maketrans('₀₁₂₃₄₅₆₇₈₉','0123456789'))
    pending=set();removed=set()
    for key,(label,pattern,need) in CONDITIONS.items():
        if has_waiver(text,RELEASE_ALIASES[key]):removed.add(key);continue
        matches=list(re.finditer(pattern,text,re.I))
        if not matches:continue
        if key in ('ozone','carbon','so2'):
            # A display request alone is not a binding feasibility condition.
            binding=any(re.search(r'최소|이상|이하|늘(?:어나)?지|늘(?:어나)?면|증가하지|증가하면|금지|제약|조건|감축|줄',text[max(0,m.start()-10):m.end()+45]) for m in matches)
            if not binding:continue
        pending.add(key)
    from .vehicle_policy_intake import unspecified_improvement,scrappage_requested
    if unspecified_improvement(text):pending.add('vehicle_scope')
    if scrappage_requested(text):pending.add('vehicle_other')
    return pending,removed


def clarification(keys):
    active=[(key,CONDITIONS[key]) for key in sorted(keys)]
    if not active:return None
    items='; '.join(label+' — '+need for key,(label,pattern,need) in active)
    return dict(prompt='말씀하신 제약 중 현재 계산에 아직 연결되지 않은 조건이 있습니다: '+items+'. 이 조건을 무시한 채 최적안·조건 충족으로 표시하지 않겠습니다. 관련 현장 자료를 보완하거나 이번 계산에서 제외할 조건을 명시해 주세요. 일반적인 대용값 사용 동의로 이 제약을 해제하지 않습니다.',
        choices=[],reason='추출할 수 있는 입력과 실제 계산에 반영한 제약을 구분합니다.')
