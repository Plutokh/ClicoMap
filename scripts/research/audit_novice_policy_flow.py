"""Replay first-time policy questions and their scripted user follow-ups."""
import argparse
from collections import Counter
import csv
import hashlib
import json
from pathlib import Path
import sys
import time

ROOT = Path(__file__).resolve().parents[2]
UNVERIFIED_RECORD = frozenset({'error', 'incomplete_panel', 'missing_substitution'})


def questions(path):
    topic = ''
    for line in path.read_text(encoding='utf-8-sig').splitlines():
        if line.startswith('# '):
            topic = line[2:]
        elif line.strip():
            yield topic, line.split('|')


def disposition(state):
    if state.get('view_request') == '기록 비교':
        return '저장 분석 비교'
    if result := state.get('result'):
        if result['document'].get('scope_pending') or (
            result['kind'] in ('regional_iam','shore_cost_boundary','shore_utilization','shore_berth','road_distance_range',
                               'voc_sensitivity','stack_coverage','facility_ranking','traffic_compliance',
                               'capss_basis','regional_traffic','industrial_city','compost_control') and not result['metrics']
        ):
            return '계산 범위 기록'
        return '계산·공개 기록'
    if state.get('scope_guidance'):
        return '분야별 다음 단계'
    if state.get('route') == 'specialist':
        return '세부 화면 연결'
    if state.get('explanation') and not state.get('clarification'):
        return '근거 설명'
    if state['messages'][-1]['content'].startswith('예산 안에서 실행할 정책 조합을 찾거나, 감축 목표에 필요한 지원금과 단기 대응책을 비교할 수 있습니다.'):
        return '범용 안내'
    return '조건 확인·계산 범위 안내'


def followup_state(state):
    """Keep the application's actual confirmation and suggestion controls for review."""
    clarification = state.get('clarification') or {}
    guidance = state.get('scope_guidance') or {}
    return {
        'clarification': {key: clarification[key] for key in ('prompt', 'field', 'choices', 'reason') if key in clarification},
        'scope_guidance': {key: guidance[key] for key in ('prompt', 'choices', 'topics') if key in guidance},
    }


def run(corpus, output, *, expected_questions=200, check_records=False):
    from clicomap.assistant.conversation import new_state, respond
    from clicomap.assistant.conversation_models import validate_result
    from clicomap.dashboard.conversation_workspace import _resources

    cases = list(questions(corpus))
    if len(cases) != expected_questions or len({turns[0] for _, turns in cases}) != expected_questions:
        raise ValueError(f'중복 없는 첫 질문 {expected_questions}개가 필요합니다.')
    if not all(topic and all(part.strip() for part in turns) for topic, turns in cases):
        raise ValueError('모든 질문에 분야와 비어 있지 않은 문장이 필요합니다.')
    resources, warnings = _resources()
    output.mkdir(parents=True)
    summary = Counter()
    records = Counter()
    start = time.perf_counter()
    with (output / 'responses.csv').open('w', newline='', encoding='utf-8-sig') as csv_file, (output / 'turns.jsonl').open('w', encoding='utf-8') as json_file:
        writer = csv.writer(csv_file)
        writer.writerow(['번호', '분야', '대화 순서', '질문', '응답 유형', '계산 경로', '답변', '결과 유형', '계산 입력·해석 조건'])
        for index, (topic, turns) in enumerate(cases, 1):
            state = new_state()
            for step, question in enumerate(turns, 1):
                try:
                    state = respond(state, question, resources, today='2026-11-12')
                    result = state.get('result')
                    if result:
                        validate_result(result)
                    status = disposition(state)
                    answer = state['messages'][-1]['content']
                    fields = state.get('fields', {})
                    route = state.get('route')
                    flow = followup_state(state)
                except Exception as error:
                    result, status, fields, route = None, '실행 오류', {}, None
                    answer = f'{type(error).__name__}: {error}'
                    flow = {}
                summary[step, status] += 1
                case_id = f'U{index:03d}'
                kind = (result or {}).get('kind')
                record_status = None
                if check_records and result:
                    try:
                        record_status = first_screen(result, state, resources['regions'])
                    except (OSError, ValueError, TypeError, KeyError, IndexError, StopIteration) as error:
                        record_status = 'error'
                        flow['record_error'] = f'{type(error).__name__}: {error}'
                    records[kind, record_status] += 1
                writer.writerow([case_id, topic, step, question, status, route, answer, kind, json.dumps(fields, ensure_ascii=False)])
                json_file.write(json.dumps(dict(id=case_id, topic=topic, step=step, question=question, status=status, route=route, answer=answer, kind=kind, fields=fields, record_status=record_status, **flow), ensure_ascii=False) + '\n')
            if index % 20 == 0:
                print(f'{index}/{len(cases)} · {time.perf_counter() - start:.1f}s', flush=True)
    counts = {str(step): {status: count for (turn, status), count in summary.items() if turn == step} for step in sorted({turn for turn, _ in summary})}
    report = dict(questions=len(cases), followups=sum(len(turns) - 1 for _, turns in cases), counts=counts,
                  topic_counts=dict(Counter(topic for topic, _ in cases)),
                  corpus_sha256=hashlib.sha256(corpus.read_text(encoding='utf-8-sig').encode('utf-8')).hexdigest(),
                  live_api=False, warnings=warnings)
    if check_records:
        report['record_checks'] = {kind: {label: count for (found, label), count in records.items() if found == kind}
                                   for kind in sorted({kind for kind, _ in records})}
    (output / 'summary.json').write_text(json.dumps(report, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    print(json.dumps(report, ensure_ascii=False), flush=True)
    return report


def first_screen(result, state=None, regions=()):
    from clicomap.dashboard.model_implementation import _current_record_view
    from clicomap.reporting.calculation_record import build
    from clicomap.reporting.emission_review import columns as emission_columns, scope_for as emission_scope
    from clicomap.reporting.pathway_selection import explain_pathway
    from clicomap.reporting.portfolio_selection import explain
    from clicomap.reporting.worked_model import substitutions

    selection = explain(result)
    pathway = explain_pathway(result['document'], include_local_comparison=False) if result['kind'] == 'pathway' else None
    worked = substitutions(result) if not (selection or pathway) else None
    forecast = forecast_trace = None
    forecast_run = None
    if result['document'].get('policy_replay') and state:
        from clicomap.reporting.forecast_comparison_record import resolve

        forecast_run = resolve(result['document'], state.get('forecast_context') or {})
    if result['kind'] == 'forecast':
        from clicomap.dashboard.model_implementation import _forecast_case

        _, forecast, _, forecast_trace = _forecast_case(result, (), ())
    columns = build(result, worked=worked, selection=selection, pathway=pathway,
                    forecast_record=forecast, forecast_trace=forecast_trace, forecast_run=forecast_run)
    if scope := emission_scope(state or {}, result):
        columns = emission_columns(result, scope)
    (inputs, equations, outputs), _, _, _ = _current_record_view(result, columns, state, regions)
    if not (inputs and equations and outputs):
        return 'incomplete_panel'
    if equations[0].label == '계산 기록':
        return 'missing_substitution'
    if equations[0].label == '공표값 조회':
        return 'published_lookup'
    if (result['document'].get('scope_pending') or equations[0].label=='수치 계산 보류' or
            all(line.rsplit(' · ',1)[-1]=='산정 보류' for row in outputs for line in row.expression.splitlines()) or
            (not result['metrics'] and outputs[0].label=='추가 입력')):
        return 'scope_only'
    if equations[0].label == '현재 비교의 확인 질문':
        return 'pending_comparison'
    return 'with_substitution'


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('output', type=Path)
    parser.add_argument('--corpus', type=Path, default=ROOT / 'data/evaluations/2026-11-12/novice-flow-200.txt')
    parser.add_argument('--expected-questions', type=int, default=200)
    parser.add_argument('--check-records', action='store_true', help='Verify the first-screen sections for saved results')
    args = parser.parse_args()
    sys.path.insert(0, str(ROOT))
    report = run(args.corpus, args.output, expected_questions=args.expected_questions, check_records=args.check_records)
    gaps = any(set(counts) & UNVERIFIED_RECORD for counts in report.get('record_checks', {}).values())
    errors = any(counts.get('실행 오류') for counts in report['counts'].values())
    raise SystemExit(int(bool(gaps or errors)))
