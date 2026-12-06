"""Expose applicable policy models from a public-support portfolio decision."""

import re

from .conversation_state import retain_turn


_LOOKUP = re.compile(r'(?:다른|추가|더\s*다양한|더\s*많은)\s*(?:사업|정책|대안)|비교\s*후보를?\s*(?:늘|넓)|버스.{0,20}보일러.{0,12}말고')
_EXPLAIN = re.compile(r'(?:선택|추천|선정|배분)(?:한|된|의)?\s*(?:이유|근거)|(?:정책\s*제안|배분|추천안).{0,10}자세히')
_NAMED_EDIT = re.compile(r'산업\s*방지시설|도로\s*(?:먼지|청소)|가동\s*조정|항만|육상\s*전력|도료|운행\s*제한|'
                         r'\d[\d,.]*\s*(?:만원|억원|kg|톤|대)\s*(?:으로|로)',re.I)


def options(result):
    """Link to calculations that have a clear metric, cost scope and required inputs."""
    if not result or result.get('kind')!='portfolio':
        return ()
    req=result['document']['request']
    place,start,years=req['region_name'],req['start'],req['years']
    return (
        dict(name='산업 집진시설·도로 청소', output='직접 PM10 감축량, 설치·운영비, 월별 집행',
             needs='총사업비 한도와 현장 가동·물량. 공개자료 대용값으로 예비 비교 가능',
             question=(f'새 질문. {place}에서 {start[:7]}부터 {years}년간 총사업비 예산으로 산업 방지시설과 '
                       '도로 먼지 저감을 함께 비교해줘. 국내 공개자료로 직접 PM10 감축량을 최대화하고 싶어.')),
        dict(name='차량 운행제한·사업장 가동조정', output='단기 직접 배출 변화, 초기비·일 운영비',
             needs='시행일, 규제 대상과 감축률 또는 활동 변화, 비용',
             question=(f'새 질문. {place}에서 단기 차량 운행제한과 사업장 가동조정을 비교해줘. '
                       '직접 NOx 감축과 총지출을 보고 싶어.')),
        dict(name='도료·용제 대체와 방지장치', output='도료 대체의 VOC 함유량·방출량, 방지장치의 추가 저감',
             needs='기준·대안 사용량과 함유량, 설치하는 방지장치의 포집·산화 효율',
             question=(f'새 질문. {place}의 도장 공정에서 수성도료로 바꾸는 경우와 폐가스 산화장치도 도입하는 '
                       '경우의 VOC 감소를 비교해줘.')),
        dict(name='항만 육상전력·예인선 전동화', output='항만 사업의 초기·운영비, 전력 연결의 순NOx',
             needs='대상 항만과 선박, 접안·접속 시간, 전기 부하와 견적',
             question='새 질문. 항만에서 선박 육상전력과 예인선 전동화의 초기비와 연간 운영비를 3년 기준으로 비교해줘.'),
    )


def try_respond(state, text):
    result=state.get('result')
    plans=options(result)
    if not plans or not (_LOOKUP.search(text) or _EXPLAIN.search(text)) or _NAMED_EDIT.search(text):
        return None
    from clicomap.reporting.portfolio_selection import explain

    message=[]
    if _EXPLAIN.search(text) and (detail:=explain(result)):
        message.append(f"**현재 배분의 근거** · {detail['primary']} 순감축 {detail['total_kg']:,.3f}kg · 예산 잔액 {detail['remaining']:,}원")
        for row in detail['rows']:
            reasons=' · '.join(detail['constraints'][row['id']]) or '대안별 효과와 비용을 함께 비교'
            message.append(f"- **{row['name']}** {row['quantity']:,}대 · 지원예약액 {row['cost']:,}원 · "
                           f"감축 기여 {row['contribution_kg']:,.3f}kg · {reasons}")
    message.extend(('', '현재 사업 외에는 다음을 검토할 수 있어요.', ''))
    message.extend(f'- **{plan["name"]}** {plan["output"]}. 필요한 조건은 {plan["needs"]}입니다.' for plan in plans)
    answer=retain_turn(state,text,'\n'.join(message).lstrip())
    answer['clarification']=dict(prompt='어떤 사업을 추가로 검토할까요?',choices=[plan['question'] for plan in plans],
                                reason='사업비와 지원금, 직접 배출과 농도·건강 효과는 각 사업의 조건으로 계산합니다.')
    return answer
