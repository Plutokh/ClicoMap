"""Keep welfare, distribution and historical questions distinct from tonne goals."""
import re
from .scope_waivers import affirmative_tail,has_waiver


TAXES = r'부가\s*가치세|부가세|취득세|법인세|세금|조세'
TRANSFERS = r'이전\s*(?:지출|비용|지급)'


def declines_metric(text, end):
    if affirmative_tail(text,end):return True
    tail=text[end:]
    direct=re.match(r'\s*(?:은|는|을|를|이|가|도)?\s*(?:필요\s*없(?:고|어요|습니다|으니)|묻지\s*않(?:고|을게요|겠습니다))',tail)
    if not direct or re.search(r'["“”「」『』]',text):return False
    return not re.search(r'아니|단정|취소|동의하지|말아',tail[direct.end():direct.end()+60])


def wants_metric(text, pattern):
    return any(not declines_metric(text,m.end()) for m in re.finditer(pattern,text,re.I))


def extract(text):
    def positive(pattern):return wants_metric(text,pattern)
    if positive(r'불평등|형평성|지역\s*간\s*격차'):return 'equity'
    health=positive(r'건강\s*(?:편익|피해|효과|영향)|주민\s*건강(?:\s*(?:편익|피해|효과|영향))?|(?:병원|요양시설).{0,20}보호|고령자.{0,20}우선')
    exposure=positive(r'노출.{0,15}(?:최소|줄|우선)') and not re.search(r'실내|공기청정|CADR|환기',text,re.I)
    if health or exposure:return 'health'
    if positive(r'사회\s*전체.{0,20}(?:비용|이득|입장)|사회적\s*(?:비용|편익|경제성)|보조금.{0,30}이중\s*계산'):return 'social_cost'
    if positive(TAXES) and positive(TRANSFERS):return 'social_cost'
    if positive(r'지난\s*\d+\s*년|작년[^.!?\n]{0,120}효과|지난겨울|사업\s*전후|실제\s*효과.{0,10}검증|기온.{0,15}풍향.{0,10}보정|대조군|인과\s*(?:효과|기여|검증)|사업[^.!?\n]{0,80}(?:때문|효과라고)'):return 'observations'
    emission=re.search(r'배출량(?:만|\s*기준으로만)|배출\s*감축량만',text)
    if emission:
        if re.search(r'하지\s*말|아니|부족|안\s*(?:돼|되)|않',text[emission.end():emission.end()+45]):return 'criteria_recheck'
        return 'emissions_only'
    if has_waiver(text,r'건강\s*(?:편익|피해|효과|영향)') and re.search(r'NOx|질소산화물|PM2.5|배출',text,re.I):return 'emissions_only'
    return None


PROMPTS={
 'criteria_recheck':('배출량만으로 판단하지 않겠다는 요청을 유지하겠습니다. 함께 평가할 기준이 건강편익·사회적 비용·지역 간 형평성·관측 검증 중 무엇인지 알려주세요. 기준이 확인되기 전에는 이전의 배출량 순위를 다시 추천하지 않습니다.',
                    '단일 배출량 기준을 거절한 뒤 예산을 바꾸어도 그 거절을 지우지 않습니다.'),
 'health':('질문하신 기준은 주민 건강·취약시설 보호입니다. 현재 배출량이 가장 큰 대안을 건강 피해가 가장 적은 대안으로 자동 추천할 수 없습니다. 배출원 위치·운전시간, 계절별 농도 반응, 시설별 이용 인구·체류시간과 건강 기저위험을 연결해야 합니다. 먼저 보호할 시설·인구와 기간을 정하면 확보한 자료와 부족한 자료를 구분해 검토하겠습니다.',
           '배출량→농도→노출→건강의 연결 근거가 필요하며, 감축 톤수를 건강 최적화로 대체하지 않습니다.'),
 'equity':('질문하신 지역 간 형평성은 총 감축 톤수와 다른 의사결정 기준입니다. 동네별 인구·취약도·기저 노출과 정책별 수혜·부담 분포, 지역별 최소 보호 기준 또는 격차 목표가 필요합니다. 현재 연결된 두 정책의 총량 순위를 형평성 우선안으로 제시하지 않겠습니다. 비교할 동네와 우선 보호할 집단을 알려주세요.',
           '형평성 제약·수혜 분포가 연결되지 않은 모델의 총량 최대화를 대신 제시하지 않습니다.'),
 'social_cost':('질문하신 사회 전체의 경제성과 공공지원금 지출은 구분해야 합니다. 보조금은 사회 안의 이전지출이므로 실제 설치·운영 자원비용에 다시 더하지 않습니다. 사회적 경제성에는 같은 기간·가격 기준의 실제 설치·운영비, 연료·전력 절감, 건강·탄소 편익과 기회비용이 필요합니다. 현재 지원단가만으로 사회적 B/C나 NPV를 계산할 수 없습니다. 비교할 사업과 현금흐름 자료를 알려주세요.',
                '보조금 지출을 사회적 순비용 또는 수익으로 치환하지 않습니다.'),
 'observations':('질문하신 과거 관측과 사업 전후 검증을 미래의 투자기간으로 바꾸지 않겠습니다. 먼저 지역과 실제 사업 시행일, 관측 기간을 확인해야 합니다. 보유 PM2.5 관측 추이는 결과 근거 화면에 연결할 수 있지만 정책 인과효과를 뜻하지 않습니다. 기상·다른 배출원·측정소 변화·유사 지역 대조군을 함께 비교해야 정책 기여를 검증할 수 있습니다. 어느 지역에서 언제 시행한 사업인가요?',
                 '관측 추세와 인과효과 검증, 미래 시나리오 계산을 구분합니다.'),
}


def clarification(fields, *, question=''):
    context = fields.get('decision_context')
    if context == 'social_cost' and wants_metric(question, TAXES):
        return dict(
            prompt=('**사회적 경제성** · 설비·시공·운영에 쓰이는 자원비용을 계산합니다. 분석 범위 안에서 이전되는 '
                    '부가가치세와 보조금은 이전지출로 따로 표시합니다.\n\n'
                    '**사업자·지자체의 재무와 재정** · 각 주체의 실제 납부 세금, 환급액, 지급하거나 받은 보조금을 '
                    '별도 항목으로 기록합니다.\n\n'
                    '[KDI 공공기관 예비타당성조사 경제성 분석](https://pimac.kdi.re.kr/guide/15989_2.pdf#page=208) · '
                    '[재무성 분석](https://pimac.kdi.re.kr/guide/15989_2.pdf#page=292)'),
            choices=[], reason='동일한 지출의 경제적 자원비용과 지급 주체별 현금흐름을 구분합니다.',
        )
    item=PROMPTS.get(context)
    if item:return dict(prompt=item[0],choices=['주민 건강편익을 우선할게요','사회적 비용·편익을 비교할게요','지역 간 형평성을 우선할게요'] if fields.get('decision_context')=='criteria_recheck' else ['배출량 기준으로만 별도 검토할게요'],reason=item[1])
    return None
