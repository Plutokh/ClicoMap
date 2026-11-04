from clicomap.assistant.conversation import respond
from clicomap.assistant.pathway_edits import PUBLIC
from portfolio_support import resources

BASE='서울 강남구에서2027년1월부터2년간 버스와 보일러를 첫해1억원, 둘째해2억원으로 단계적으로 지원해줘. '
CASES={
 'scoped_lag':'버스 효과 지연6개월.',
 'different_lags':'버스 효과 지연6개월, 보일러 효과 지연2개월.',
 'common_lag':'두 정책 모두 효과 지연6개월.',
 'disjoint_installs':'버스는 매년1·3·5월에만 설치하고 보일러는 매년2·4월에만 설치해줘.',
 'no_carry':'남은 예산은 다음 연차로 이월하지 마.',
 'earmarks':'첫해 버스 예산8천만원, 보일러 예산2천만원은 용도를 바꾸지 마.',
 'performance_branch':'첫해 성과를 확인하고 참여율이70% 미만이면 다음해 전체 예산을 절반으로 줄여줘.',
 'shared_source':'두 정책의 감축량이 겹칠 수 있으니 같은 배출원 상한을 적용해줘.',
 'nonincrease':'NOx 감축을 최대화하되 SOx는 증가하면 안 돼.',
 'existing_stock':'이미 설치한 버스 장치10대는 계속 쓰고 신규 지원도 함께 비교해줘.',
 'stock_limits':'버스 신규 적격 재고는 총3대, 보일러 신규 적격 재고는 총60대야.',
 'duty_participation':'보일러는 전체 기간 참여율50%, 버스는 매년6~8월 가동률0%로 해줘.'}


def ask(s,text):return respond(s,text,resources(),today='2026-11-04')


def ready(name):
    s=ask(None,BASE+CASES[name])
    assert PUBLIC in s['clarification']['choices'],s['clarification']
    s=ask(s,PUBLIC);assert s['result'],s['clarification']
    return s
