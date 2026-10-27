"""Explain the frozen language-intake context, separately from confirmed inputs."""
from html import escape

LABELS=dict(region='지역 코드',region_name='지역',start='시작일',days='일수',target_group='차량군',
    target_share='대상 배출 비중 (%)',restriction='주행 감소율 (%)',compliance='준수율 (%)',excluded='면제 비율 (%)',
    time_share='시간대 활동 비중 (%)',daily_start_hour='운영 시작 시',daily_end_hour='운영 종료 시')


def description(context):
    if not context:return ''
    if not isinstance(context,dict) or context.get('version')!=1:return '이 기록의 질문 맥락 버전은 별도 확인이 필요합니다.'
    if context['resolved_mode']=='new':
        return '새 질문으로 해석했습니다. 이전 질문의 날짜·일수·정책 가정을 이어 쓰지 않았습니다.'
    return ('이전 관측 비교의 지역·기간을 바탕으로 수정했습니다. 차량 비율은 이어 쓰지 않습니다.' if context['question_goal']=='historical_review' else
            '이전 차량규제 조건 중 명시적으로 바꾸지 않은 문장 조건을 이어 썼습니다. 계산 화면의 비용·참고 가정도 확인하세요.')


def rows(context):
    if not isinstance(context,dict) or context.get('version')!=1 or not isinstance(context.get('inherited_fields'),dict):return []
    values=context['inherited_fields']
    return [dict(이어쓴문장조건=LABELS[key],값=str(values[key])) for key in LABELS if key in values and (key!='region' or 'region_name' not in values)]


def fragment(context):
    if not context:return ''
    table=rows(context)
    body=('<table><tr><th>문장 해석에서 이어 쓴 조건</th><th>값</th></tr>'+''.join('<tr><td>'+escape(row['이어쓴문장조건'])+'</td><td>'+escape(row['값'])+'</td></tr>' for row in table)+'</table>') if table else ''
    return '<h3>질문 맥락과 조건의 출발점</h3><p>'+escape(description(context))+'</p>'+body+'<p>문장 해석 단계의 후보 조건입니다. 실제 계산·관측 조회에 확정한 지역·기간·가정은 이 보고서의 요청 기록에서 따로 확인합니다.</p>'
