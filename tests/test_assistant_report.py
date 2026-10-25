from copy import deepcopy
import csv
import io
import pytest
from assistant_support import spec, inputs
from clicomap.assistant.engine import evaluate_request
from clicomap.reporting.assistant_report import freeze_result, summary, report_html, metrics_csv


def test_requested_scope_matches_actual_metrics_in_all_exports_and_keeps_old_records():
    result=evaluate_request(spec(),inputs());old=freeze_result(result,{})
    record=freeze_result(result,{},requested_targets=['public_cost','health','investment'])
    assert 'answer_scope' not in old and '요청한 결과와 현재 답변 범위' not in report_html(old)
    assert [row['status'] for row in record['answer_scope']['items']]==['conditional','missing','missing']
    assert '공공 집행비만' in summary(record) and '미산출' in summary(record)
    assert '요청한 결과와 현재 답변 범위' in report_html(record)
    rows=list(csv.DictReader(io.StringIO(metrics_csv(record).decode('utf-8-sig'))))
    coverage=[row for row in rows if row['항목'].startswith('답변 범위:')]
    assert len(coverage)==3 and coverage[0]['값']==''
    assert '더 필요한 자료' in coverage[0]['산정 기준'] and '합성 견적' in coverage[0]['출처']
    assert old['result']==record['result']


def test_scope_semantics_and_text_escaping_survive_saved_record_checks():
    from clicomap.reporting.assistant_report import checked
    from clicomap.planning.documents import fingerprint
    result=evaluate_request(spec()|dict(cost_source='<script>unsafe</script>'),inputs())
    record=freeze_result(result,{},requested_targets=['public_cost'])
    assert '<script>unsafe</script>' not in report_html(record)
    assert '&lt;script&gt;unsafe&lt;/script&gt;' in report_html(record)
    record['answer_scope']['items'][0]['status']='available'
    payload={key:record[key] for key in ('result','interpretation','answer_scope')};record['content_hash']=fingerprint(payload)
    with pytest.raises(ValueError,match='답변 범위'):checked(record)


def test_scope_code_provenance_is_copied_and_covered_by_the_record_hash():
    from clicomap.reporting.assistant_report import checked
    source={'contract_version':1,'code_sha256':{'synthetic-producer.py':'a'*64}}
    record=freeze_result(evaluate_request(spec(),inputs()),{},requested_targets=['health'],answer_scope_source=source)
    source['contract_version']=99
    assert record['answer_scope_source']['contract_version']==1 and checked(record)
    record['answer_scope_source']['code_sha256']['synthetic-producer.py']='b'*64
    with pytest.raises(ValueError,match='변경'):checked(record)


def test_question_context_trace_is_frozen_escaped_and_not_invented_for_old_records():
    import json
    from clicomap.reporting.question_context import fragment
    context=dict(version=1,resolved_mode='followup',question_goal='scenario',inherited_fields=dict(
        target_group='<script>unsafe</script>',start='2026-11-02',region_name='합성 서울'))
    result=evaluate_request(spec(),inputs());record=freeze_result(result,{'context':context})
    before=fragment(context);assert before==fragment(json.loads(json.dumps(context,sort_keys=True)))
    assert '<script>unsafe</script>' not in report_html(record) and '&lt;script&gt;unsafe&lt;/script&gt;' in report_html(record)
    assert '질문 맥락과 조건의 출발점' in report_html(record)
    context['inherited_fields']['start']='2040-01-01'
    assert record['interpretation']['context']['inherited_fields']['start']=='2026-11-02'
    old=freeze_result(result,{})
    assert '질문 맥락과 조건의 출발점' not in report_html(old)


def test_same_frozen_results_summary_html_csv_and_escaping():
    result = evaluate_request(spec() | {'question': '<script>alert(1)</script>'}, inputs())
    record = freeze_result(result, {'interpreter': 'local'})
    result['metrics'][0]['value'] = 1000000
    assert '0.8 t' in summary(record)
    html = report_html(record)
    assert '<script>alert(1)</script>' not in html
    assert '&lt;script&gt;alert(1)&lt;/script&gt;' in html
    assert '가정에 따른 산출' in html and '미산출' in html
    rows = list(csv.DictReader(io.StringIO(metrics_csv(record).decode('utf-8-sig'))))
    assert next(r for r in rows if r['항목'] == '기간 NOx 배출 감축량')['값'] == '0.8'
    assert next(r for r in rows if r['항목'] == '회피 사망 기대값')['값'] == ''


def test_modified_record_rejected():
    record = freeze_result(evaluate_request(spec(), inputs()), {})
    record['result']['metrics'][1]['value'] += 10
    for renderer in (summary, report_html, metrics_csv):
        with pytest.raises(ValueError, match='변경'):
            renderer(record)
