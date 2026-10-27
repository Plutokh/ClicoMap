"""Portable assistant output rendered exclusively from a frozen calculation."""
from copy import deepcopy
import csv
from html import escape
import io

from clicomap.planning.documents import dumps, fingerprint

STATUS = {'data': '보유 자료', 'conditional': '가정에 따른 산출', 'missing': '미산출'}


def freeze_result(result, interpretation, *, historical_context=None,requested_targets=None,answer_scope_source=None):
    payload = dict(result=deepcopy(result), interpretation=deepcopy(interpretation))
    if historical_context is not None:
        from clicomap.planning.question_history import checked as checked_history
        payload['historical_context']=deepcopy(checked_history(historical_context))
    if requested_targets is not None:
        from clicomap.planning.question_requirements import road_answer_scope
        payload['answer_scope']=road_answer_scope(payload['result'],requested_targets,payload.get('historical_context'))
    if answer_scope_source is not None:
        if requested_targets is None or not isinstance(answer_scope_source,dict):raise ValueError('답변 범위와 작성 근거를 함께 확인하세요.')
        payload['answer_scope_source']=deepcopy(answer_scope_source)
    return dict(schema_version=1, application='ClicoMap Assistant', **payload,
                content_hash=fingerprint(payload))


def checked(record):
    if record.get('schema_version') != 1 or record.get('application') != 'ClicoMap Assistant':
        raise ValueError('정책 도우미 결과 형식을 확인해 주세요.')
    payload=dict(result=record['result'], interpretation=record['interpretation'])
    if 'historical_context' in record:payload['historical_context']=record['historical_context']
    if 'answer_scope' in record:payload['answer_scope']=record['answer_scope']
    if 'answer_scope_source' in record:payload['answer_scope_source']=record['answer_scope_source']
    if fingerprint(payload) != record.get('content_hash'):
        raise ValueError('결과 기록이 변경되었습니다. 다시 계산해 주세요.')
    if 'answer_scope' in record:
        from clicomap.planning.question_requirements import road_answer_scope
        if not isinstance(record['answer_scope'],dict):raise ValueError('답변 범위 기록 형식을 확인하세요.')
        if record['answer_scope']!=road_answer_scope(record['result'],record['answer_scope'].get('requested_targets'),record.get('historical_context')):
            raise ValueError('답변 범위와 실제 계산 기록이 다릅니다.')
    return record['result']


def display_value(metric):
    value = metric['value']
    if value is None:
        return '미산출'
    return f'{value:,.6g} {metric["unit"]}'


def summary(record):
    result = checked(record)
    spec = result['request']
    metrics = {r['key']: r for r in result['metrics']}
    sentences = [f'{spec["region_name"]}에서 {spec["start"]}부터 {spec["days"]}일간 '
                 f'{spec["target_group"]} 운행을 제한하는 조건을 계산했습니다.']
    if record.get('answer_scope'):
        from clicomap.planning.question_requirements import STATUS as SCOPE_STATUS
        sentences.extend(row['label']+': '+SCOPE_STATUS[row['status']]+'. '+row['finding']+' '+row['boundary'] for row in record['answer_scope']['items'])
        sentences.append('정책의 실제 인과효과나 전체 사회적 비용을 확정한 결과가 아닙니다.')
        return '\n\n'.join(sentences)
    labels = [('emission_reduction', 'NOx 배출 감축량'), ('public_cost', '공공 집행비'),
              ('avoided_cases', '회피 사망 기대값'), ('health_benefit', '건강위험 감소의 금전 환산')]
    for key, label in labels:
        metric = metrics[key]
        sentences.append(f'{label}: {display_value(metric)} ({STATUS[metric["status"]]}).')
    sentences.append('정책의 실제 인과효과나 전체 사회적 비용을 확정한 결과가 아닙니다.')
    return '\n\n'.join(sentences)


def metrics_csv(record):
    result = checked(record)
    stream = io.StringIO(newline='')
    writer = csv.writer(stream)
    writer.writerow(['항목', '값', '단위', '산출 상태', '산정 기준', '출처', '결과 해시'])
    for metric in result['metrics']:
        # Prevent text sources becoming spreadsheet formulas on opening CSV.
        def cell(value):
            value = str(value)
            return "'" + value if value.lstrip().startswith(('=', '+', '-', '@')) else value
        writer.writerow([cell(metric['label']), '' if metric['value'] is None else metric['value'],
                         cell(metric['unit']), STATUS[metric['status']], cell(metric['basis']),
                         cell(metric['source']), record['content_hash']])
    if record.get('answer_scope'):
        from clicomap.planning.question_requirements import STATUS as SCOPE_STATUS
        for row in record['answer_scope']['items']:
            writer.writerow([cell('답변 범위: '+row['label']),'','',SCOPE_STATUS[row['status']],
                cell(row['finding']+' '+row['boundary']+' 더 필요한 자료: '+'; '.join(row['required_evidence'])),
                cell('; '.join(row['evidence_refs'])),record['content_hash']])
    return ('\ufeff' + stream.getvalue()).encode('utf-8')


def report_html(record):
    result = checked(record)
    spec = result['request']
    def text(value):
        return escape(str(value))
    def bullets(values):
        return '<ul>' + ''.join(f'<li>{text(v)}</li>' for v in values) + '</ul>'
    rows = ''.join('<tr>' + ''.join(f'<td>{text(v)}</td>' for v in
        [m['label'], display_value(m), STATUS[m['status']], m['basis'], m['source']]) + '</tr>'
        for m in result['metrics'])
    calculation = result['calculation']
    from clicomap.reporting.detailed_report import detailed_report_html
    detailed = detailed_report_html(calculation, {spec['region']: spec['region_name']})
    historical=''
    from .question_requirements import fragment as scope_fragment
    from .question_context import fragment as context_fragment
    coverage=scope_fragment(record['answer_scope']) if record.get('answer_scope') else ''
    if record.get('historical_context') is not None:
        from clicomap.reporting.question_history import fragment
        context=record['historical_context'];selected=context['request']
        matches=all(selected.get(k)==spec.get(k) for k in ('region','start','days'))
        note='선택한 관측 조회의 지역·기간은 정책 요청과 일치합니다. 정책 인과효과 검증을 의미하지 않습니다.' if matches else '선택한 관측 조회는 정책 요청과 지역 또는 기간이 다릅니다. 별도 조회 근거이며 이 정책의 효과 검증으로 사용하지 않습니다.'
        historical='<p>'+text(note)+'</p>'+fragment(context)
    # Keep the existing standalone report as an escaped downloadable document
    # inside an iframe; neither template executes user HTML.
    return f'''<!doctype html><html lang="ko"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>ClicoMap 정책 질문 보고서</title><style>
body{{font-family:system-ui,sans-serif;max-width:1100px;margin:40px auto;padding:0 24px;color:#18302d;line-height:1.7}}
h1,h2{{color:#126454}}table{{border-collapse:collapse;width:100%;font-size:14px}}
td,th{{border:1px solid #ccdcd6;padding:10px;text-align:left;overflow-wrap:anywhere}}
pre{{white-space:pre-wrap;overflow-wrap:anywhere;background:#f3f7f5;padding:16px}}
iframe{{width:100%;height:900px;border:1px solid #ccdcd6}}@media print{{iframe{{display:none}}}}
</style><h1>정책 질문 분석 보고서</h1>
<p>{text(calculation['calculated_at'])} · 결과 해시 {text(record['content_hash'])}</p>
<h2>요청과 요약</h2><p>{text(spec.get('question', ''))}</p><pre>{text(summary(record))}</pre>{context_fragment(record['interpretation'].get('context'))}
{coverage}
{historical}
<h2>자료와 조건부 산출</h2><table><thead><tr><th>항목</th><th>결과</th><th>상태</th><th>기준</th><th>출처</th></tr></thead><tbody>{rows}</tbody></table>
<h2>적용 가정</h2>{bullets(result['assumptions'])}<h2>계산 방법</h2>{bullets(result['model'])}
<h2>해석 범위와 부족한 자료</h2>{bullets(result['limitations'])}
<h2>확정한 조건</h2><pre>{text(dumps(spec))}</pre>
<h2>자료 버전</h2><pre>{text(dumps(calculation['versions']))}</pre>
<h2>상세 계산 원장</h2><iframe title="상세 계산" srcdoc="{text(detailed)}" sandbox=""></iframe>
<details><summary>전체 계산 기록</summary><pre>{text(dumps(calculation))}</pre></details></html>'''
