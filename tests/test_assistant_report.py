from copy import deepcopy
import csv
import io
import pytest
from assistant_support import spec, inputs
from clicomap.assistant.engine import evaluate_request
from clicomap.reporting.assistant_report import freeze_result, summary, report_html, metrics_csv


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
