"""One rendering of a frozen question coverage table, with escaped source text."""
from html import escape
from clicomap.planning.question_requirements import STATUS


def rows(scope):
    return [dict(요청항목=row['label'],현재상태=STATUS[row['status']],확인내용=row['finding'],적용범위=row['boundary'],
                 더필요한자료='; '.join(row['required_evidence'])) for row in scope['items']]


def fragment(scope):
    headers=['요청 항목','현재 상태','확인 내용','적용 범위','실제 정책 판단을 위해 필요한 자료']
    table=''.join('<tr>'+''.join('<td>'+escape(str(value))+'</td>' for value in row.values())+'</tr>' for row in rows(scope))
    return ('<h3>요청한 결과와 현재 답변 범위</h3><table><tr>'+''.join('<th>'+label+'</th>' for label in headers)+'</tr>'+table+
        '</table><p>'+escape(scope['note'])+'</p>')
