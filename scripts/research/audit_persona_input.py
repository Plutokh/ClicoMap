"""Score authored intake expectations through the application's conversation entry point."""

import argparse
from collections import Counter
from hashlib import sha256
import json
from math import isclose
from pathlib import Path
from statistics import mean
import sys
from unittest.mock import patch
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from clicomap.assistant import provider
from clicomap.assistant.conversation import new_state, respond
from clicomap.assistant.conversation_models import validate_result
from clicomap.assistant.grounded_reply import PROVIDER_RETRY_ACTION, applied_ai_inputs, provider_retry, turn_extraction
from scripts.research.persona_input_cases import CASES, JOURNEY_MINIMUM, PERSONAS, PERSONA_MINIMUM, TODAY, WEIGHTS

MISSING = object()


def source_digest():
    digest = sha256()
    for path in sorted((ROOT / 'clicomap').rglob('*.py')):
        digest.update(path.relative_to(ROOT).as_posix().encode() + b'\0')
        digest.update(sha256(path.read_bytes()).digest())
    return digest.hexdigest()


def read_path(value, path):
    for part in path.split('.'):
        if isinstance(value, dict):
            value = value.get(part, MISSING)
        elif (isinstance(value, (list, tuple)) and part.removeprefix('-').isdecimal()
              and -len(value) <= int(part) < len(value)):
            value = value[int(part)]
        else:
            return MISSING
    return value


def equal(actual, expected):
    if actual is MISSING or expected is MISSING:
        return actual is expected
    if isinstance(actual, (int, float)) and isinstance(expected, (int, float)):
        if isinstance(actual, bool) or isinstance(expected, bool):
            return type(actual) is type(expected) and actual == expected
        return isclose(actual, expected, rel_tol=1e-9, abs_tol=1e-7)
    return actual == expected


def printable(value):
    return '<미입력>' if value is MISSING else value


def evaluate(turn, state, previous, receipts, *, live=False):
    checks = []
    result = state.get('result')
    old_result = previous.get('result')
    new_calculation = bool(result and (result.get('seal') != (old_result or {}).get('seal')))

    def check(group, path, actual, expected, *, critical=False):
        passed = equal(actual, expected)
        checks.append(dict(group=group, path=path, passed=passed, critical=critical and not passed,
                           expected=printable(expected), actual=printable(actual)))

    for path, expected in turn['inputs']:
        actual = read_path(state, path)
        check('inputs', path, actual, expected, critical=new_calculation and actual is not MISSING)
    for path in turn['retained']:
        old, current = read_path(previous, path), read_path(state, path)
        check('context', path, current is not MISSING and equal(current, old), True,
              critical=new_calculation and old is not MISSING)
    if turn.get('preserve_result'):
        check('context', '기존 계산 식별자', (result or {}).get('seal'), (old_result or {}).get('seal'),
              critical=new_calculation)
    if turn['pending']:
        keys = sorted((state.get('pending_recheck') or {}).get('keys', ()))
        check('followup', '추가 확인 항목', keys, sorted(turn['pending']))
    if field := turn.get('pending_field'):
        check('followup', '화면에서 요청한 입력', (state.get('clarification') or {}).get('field'), field)
    if turn['blocked']:
        check('result', '확인 전 새 계산', new_calculation, False, critical=True)
    for path, expected in turn['result']:
        actual = read_path(state, path)
        check('result', path, actual, expected, critical=new_calculation and actual is not MISSING and actual is not None)
    if result:
        try:
            validate_result(result)
        except (KeyError, ValueError, TypeError, OSError):
            valid = False
        else:
            valid = True
        check('evidence', '계산 기록 검증', valid, True, critical=True)
    answer = (state.get('messages') or [{}])[-1].get('content', '')
    check('evidence', '사용자에게 표시한 응답', bool(answer.strip()), True, critical=True)
    for term in turn['evidence']:
        check('evidence', f'답변의 수치·근거 {term}', term in answer, True)
    trace = turn_extraction(state)
    if live:
        failure = trace.get('failure_code') or (trace.get('interpreter') if trace.get('interpreter') in ('local_fallback', 'llm_rejected') else None)
        check('evidence', '공급자·원문 확인 오류', failure, None, critical=True)
        if keys := turn.get('ai_inputs'):
            check('inputs', 'AI 검증 후 적용한 입력', all(key in trace.get('applied_fields', {}) and
                  key in trace.get('ai_updates', {}) for key in keys) and 'schema_valid' in receipts, True, critical=True)
    return dict(question=turn['text'], route=state.get('route'), answer=answer, checks=checks,
                result_kind=(result or {}).get('kind'), pending=(state.get('pending_recheck') or {}).get('keys', []),
                new_calculation=new_calculation, applied_ai_inputs=applied_ai_inputs(state),
                interpreter=trace.get('interpreter', state.get('interpreter')),
                provider_receipts=list(receipts))


def score(case, rows):
    checks = [item for row in rows for item in row['checks']]
    dimensions = {}
    for name in WEIGHTS:
        items = [item for item in checks if item['group'] == name]
        if items:
            dimensions[name] = mean(item['passed'] for item in items)
    maximum = sum(WEIGHTS[name] for name in dimensions)
    points = round(100 * sum(WEIGHTS[name] * rate for name, rate in dimensions.items()) / maximum, 2)
    critical = sum(item['critical'] for item in checks)
    return dict(id=case['id'], persona=case['persona'], sector=case['sector'], holdout=case['holdout'],
                score=points, dimensions=dimensions, critical=critical,
                passed=points >= JOURNEY_MINIMUM and not critical, turns=rows)


def audit(cases, resources, connection=None, *, retry_transient=False):
    from clicomap.assistant.report_attachment import ReportRow, calculation_question, read_report

    original = provider.request_json
    records = []
    receipts = []

    def capture(*args, **kwargs):
        if connection is None:
            raise AssertionError('로컬 평가 중 모델 요청 발생')
        try:
            reply = original(*args, **kwargs)
        except provider.ProviderError as error:
            receipts.append(error.code)
            raise
        receipts.append('schema_valid')
        return reply

    with patch.object(provider, 'request_json', capture):
        for case in cases:
            state = new_state()
            rows = []
            for item in case['turns']:
                receipts.clear()
                before = state
                try:
                    question = item['text']
                    if selected := item.get('report_rows'):
                        question = calculation_question(question, [ReportRow(*row) for row in selected])
                    if attachment := item.get('attachment'):
                        name, pages, required = attachment
                        path = ROOT / 'tests' / 'fixtures' / name
                        parsed = read_report(path.read_bytes(), pages=pages)
                        selected = [row for row in parsed if row.text in required]
                        if len(selected) != len(required) or {row.text for row in selected} != set(required):
                            raise ValueError('PDF에서 평가에 필요한 모든 단위·행을 확인하지 못했습니다.')
                        question = calculation_question(question, selected)
                    state = respond(state, question, resources, today=TODAY,
                                    use_llm=connection is not None, config=connection)
                    first_pass = None
                    if (retry_transient and (retry := provider_retry(state))
                        and retry['failure_code'] in {'connection', 'timeout', 'http_rate_limit', 'http_unavailable'}):
                        first_pass = evaluate(item, state, before, receipts, live=True)
                        state = respond(state, PROVIDER_RETRY_ACTION, resources, today=TODAY, use_llm=True, config=connection)
                    row = evaluate(item, state, before, receipts, live=connection is not None)
                    if first_pass:
                        row['before_user_retry'] = first_pass
                except Exception as error:
                    row = dict(question=item['text'], route=None, answer='', pending=[], applied_ai_inputs=0,
                               provider_receipts=list(receipts), checks=[dict(group='result', path='실행', passed=False,
                                   critical=True, expected='정상 실행', actual=type(error).__name__)])
                rows.append(row)
            record = score(case, rows)
            records.append(record)
            print(f"{record['id']} {record['score']:6.2f} / 100  critical={record['critical']}", flush=True)
    groups = {key: [row for row in records if row['persona'] == key] for key in PERSONAS}
    personas = {}
    for key, group in groups.items():
        if not group:
            continue
        average = mean(row['score'] for row in group)
        applied = sum(bool(turn['applied_ai_inputs']) for record in group for turn in record['turns'])
        passed = all(row['passed'] for row in group) and average >= PERSONA_MINIMUM and (connection is None or applied > 0)
        personas[key] = dict(label=PERSONAS[key], journeys=len(group), score=round(average, 2),
                             applied_ai_turns=applied, passed=passed)
    turns = [turn for record in records for turn in record['turns']]
    return dict(mode='live' if connection else 'local', journeys=len(records), turns=len(turns), personas=personas,
                critical=sum(row['critical'] for row in records), provider=Counter(
                    value for turn in turns for value in turn['provider_receipts']),
                failed_assertions=sum(not item['passed'] for turn in turns for item in turn['checks']),
                applied_ai_turns=sum(bool(turn['applied_ai_inputs']) for turn in turns),
                user_retry_turns=sum('before_user_retry' in turn for turn in turns),
                recovered_turns=sum('before_user_retry' in turn and all(item['passed'] for item in turn['checks'])
                                    for turn in turns),
                passed=all(persona['passed'] for persona in personas.values()), cases=records)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('output', type=Path)
    parser.add_argument('--live', action='store_true')
    parser.add_argument('--retry-transient', action='store_true', help='Replay the product retry command once after a transient provider error')
    parser.add_argument('--config-root', type=Path, help='Path to the application checkout with machine-local settings')
    parser.add_argument('--strict', action='store_true', help='Require every authored assertion to pass')
    selection = parser.add_mutually_exclusive_group()
    selection.add_argument('--ids', nargs='+')
    selection.add_argument('--holdout', action='store_true')
    selection.add_argument('--development', action='store_true')
    args = parser.parse_args()
    if args.retry_transient and not args.live:
        parser.error('--retry-transient은 실제 모델 평가에서만 사용할 수 있습니다.')
    if args.output.exists():
        parser.error('기존 평가 결과를 보존하려면 새 파일 경로가 필요합니다.')
    cases = [case for case in CASES if (not args.ids or case['id'] in args.ids)
             and (not args.holdout or case['holdout']) and (not args.development or not case['holdout'])]
    if not cases or (args.ids and set(args.ids) != {case['id'] for case in cases}):
        parser.error('유효한 시나리오를 지정하세요.')
    if args.config_root:
        provider.LOCAL_CONFIG_PATH = args.config_root.resolve() / '.streamlit' / 'assistant.local.json'
    connection = provider.default_connection() if args.live else None
    if args.live and not connection:
        parser.error('활성 앱의 AI 연결 설정을 찾지 못했습니다.')
    from clicomap.dashboard.conversation_workspace import _resources

    protocol = Path(__file__).with_name('persona_input_cases.py')
    protocol_digest = sha256(protocol.read_bytes()).hexdigest()
    fixtures = {item['attachment'][0] for case in cases for item in case['turns'] if item.get('attachment')}
    def fixture_digests():
        return {name: sha256((ROOT / 'tests' / 'fixtures' / name).read_bytes()).hexdigest() for name in sorted(fixtures)}

    file_digests = fixture_digests()
    source = source_digest()
    resources, warnings = _resources()
    report = audit(cases, resources, connection, retry_transient=args.retry_transient)
    if args.strict:
        report['passed'] = report['passed'] and not report['failed_assertions']
    if source_digest() != source or sha256(protocol.read_bytes()).hexdigest() != protocol_digest or fixture_digests() != file_digests:
        raise RuntimeError('평가 실행 중 제품 코드, 시나리오 또는 첨부 원본이 변경되었습니다.')
    report.update(protocol_sha256=protocol_digest,
                  source_sha256=source, fixture_sha256=file_digests,
                  selection='holdout' if args.holdout else 'development' if args.development else 'selected' if args.ids else 'all',
                  strict=args.strict, resource_warnings=warnings,
                  live_host=urlsplit(connection.base_url).hostname if connection else None)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    with args.output.open('x', encoding='utf-8') as stream:
        json.dump(report, stream, ensure_ascii=False, indent=2, allow_nan=False)
        stream.write('\n')
    print(json.dumps({key: val for key, val in report.items() if key != 'cases'}, ensure_ascii=False))
    return int(not report['passed'])


if __name__ == '__main__':
    raise SystemExit(main())
