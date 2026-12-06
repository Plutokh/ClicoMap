"""Replay frozen public/synthetic questions with the app's real configured Groq interpreter."""
import argparse
from collections import Counter
from concurrent.futures import ThreadPoolExecutor, as_completed
from contextvars import ContextVar
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import subprocess
import sys
from threading import Event, Lock
import time
from urllib.error import HTTPError
from urllib.parse import urlsplit


ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from clicomap.assistant import provider
from clicomap.assistant.conversation import new_state, respond
from clicomap.assistant.conversation_models import validate_result
from clicomap.assistant.grounded_reply import applied_ai_inputs, turn_extraction
from clicomap.dashboard.conversation_workspace import _resources
from clicomap.planning.documents import fingerprint
from scripts.research.audit_novice_policy_flow import UNVERIFIED_RECORD, disposition, first_screen, followup_state, questions


CORPUS = ROOT/'data/evaluations/2026-11-12/novice-flow-1000.txt'
TODAY = '2026-11-12'
COLLECT = ContextVar('groq_receipts', default=None)


def utc():
    return datetime.now(timezone.utc).isoformat(timespec='seconds')


def source_digest():
    source = ROOT/'clicomap'
    paths = sorted(p for p in source.rglob('*.py') if p.is_file())
    digest = hashlib.sha256()
    for path in paths:
        digest.update(path.relative_to(ROOT).as_posix().encode('utf-8')+b'\0')
        digest.update(hashlib.sha256(path.read_bytes()).digest())
    return digest.hexdigest()


class Pace:
    def __init__(self, interval):
        self.interval = interval
        self.next_at = 0.
        self.lock = Lock()
        self.blocked = Event()

    def wait(self):
        with self.lock:
            if self.blocked.is_set():
                raise provider.ProviderError('http_authentication')
            time.sleep(max(0., self.next_at-time.monotonic()))
            self.next_at = time.monotonic()+self.interval


def install_receipts(pace):
    send = provider.urlopen
    request = provider.request_json

    def urlopen(req, *args, **kwargs):
        entry = COLLECT.get()
        if entry is None:
            return send(req, *args, **kwargs)
        pace.wait()
        entry['http_attempts'] += 1
        try:
            response = send(req, *args, **kwargs)
        except HTTPError as error:
            entry['http'].append(error.code)
            if error.code in (401, 403):
                pace.blocked.set()
            if error.code == 429:
                retry = (error.headers or {}).get('Retry-After', '')
                entry['retry_after'] = retry if retry.isdigit() else None
                with pace.lock:
                    pace.next_at = max(pace.next_at, time.monotonic()+max(10, int(retry) if retry.isdigit() else 0))
            raise
        entry['http'].append(response.status)
        return response

    def request_json(instructions, payload, schema, **kwargs):
        receipts = COLLECT.get()
        entry = {'http_attempts': 0, 'http': [], 'input_sha256': fingerprint(payload), 'started_at': utc()}
        if receipts is not None:
            receipts.append(entry)
        token = COLLECT.set(entry)
        start = time.perf_counter()
        try:
            result = request(instructions, payload, schema, **kwargs)
            entry.update(status='schema_valid', reply_sha256=fingerprint(result))
            return result
        except provider.ProviderError as error:
            entry['status'] = error.code
            raise
        finally:
            entry['elapsed_ms'] = round((time.perf_counter()-start)*1000)
            COLLECT.reset(token)

    provider.urlopen = urlopen
    provider.request_json = request_json


def replay(case, resources, connection, baseline):
    identifier, topic, turns = case
    state, rows = new_state(), []
    for step, question in enumerate(turns, 1):
        receipts = []
        token = COLLECT.set(receipts)
        try:
            state = respond(state, question, resources, today=TODAY, use_llm=True, config=connection)
            result = state.get('result')
            if result:
                validate_result(result)
            metadata = turn_extraction(state)
            kind = (result or {}).get('kind')
            fields = state.get('fields') or {}
            local = baseline[identifier, step]
            record_status = None
            if result:
                try:
                    record_status = first_screen(result, state)
                except (OSError, ValueError, TypeError, KeyError, IndexError, StopIteration):
                    record_status = 'error'
            row = dict(id=identifier, topic=topic, step=step, question=question, status=disposition(state),
                       route=state.get('route'), kind=kind, fields=fields, answer=state['messages'][-1]['content'],
                       extracted=metadata.get('interpreter', state.get('interpreter')), conflicts=metadata.get('conflicts', []),
                       failure_code=metadata.get('failure_code'), result_seal=(result or {}).get('seal'), receipts=receipts,
                       accepted_ai_inputs=applied_ai_inputs(state),
                       accepted_ai_confirmation=bool(metadata.get('confirmed_choice')),
                       calculation_record=record_status,
                       rejected_ai_proposals=[{key: item.get(key) for key in ('key', 'quote', 'reason')}
                                              for item in metadata.get('proposals', ()) if item.get('status')=='rejected'],
                       local_route=local['route'], local_kind=local['kind'], local_fields_equal=fields==local['fields'],
                       **followup_state(state))
        except Exception as error:
            row = dict(id=identifier, topic=topic, step=step, question=question, status='실행 오류',
                       error_type=type(error).__name__, receipts=receipts)
        finally:
            COLLECT.reset(token)
        rows.append(row)
    return rows


def summarize(rows):
    calls = [item for row in rows for item in row['receipts']]
    handled = lambda row: bool(row.get('accepted_ai_inputs'))
    statuses = Counter(call.get('status', 'unknown') for call in calls)
    bad_turns = [row for row in rows if row.get('failure_code') or row.get('extracted') in ('local_fallback', 'llm_rejected') or (
        row['receipts'] and not any(call.get('status') == 'schema_valid' for call in row['receipts']))]
    return dict(turns=len(rows), cases=len({row['id'] for row in rows}),
                turns_with_http=sum(any(x['http_attempts'] for x in row['receipts']) for row in rows),
                turns_without_http=sum(not any(x['http_attempts'] for x in row['receipts']) for row in rows),
                turns_with_valid_model_output=sum(any(x.get('status')=='schema_valid' and 200 in x['http'] for x in row['receipts']) for row in rows),
                http_attempts=sum(row['http_attempts'] for row in calls), provider_statuses=statuses,
                turns_with_unresolved_provider_failure=len(bad_turns),
                unresolved_provider_turns=[f"{row['id']}/{row['step']}" for row in bad_turns],
                turns_with_accepted_ai_inputs=sum(bool(row.get('accepted_ai_inputs')) for row in rows),
                turns_with_ai_confirmation=sum(bool(row.get('accepted_ai_confirmation')) for row in rows),
                turns_with_applied_ai=sum(handled(row) for row in rows),
                history_navigation=sum(row['status']=='저장 분석 비교' for row in rows),
                turns_reaching_result_with_ai=sum(row['status']=='계산·공개 기록' and handled(row) for row in rows),
                calculation_records=Counter(row['calculation_record'] for row in rows if row.get('calculation_record')),
                runtime_errors=sum(row['status']=='실행 오류' for row in rows),
                result_kind_changes=sum('local_kind' in row and row['kind']!=row['local_kind'] for row in rows),
                field_changes=sum(row.get('local_fields_equal') is False for row in rows))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('output', type=Path)
    parser.add_argument('local_audit', type=Path)
    parser.add_argument('--ids', nargs='+')
    parser.add_argument('--seed', type=Path, help='Reuse matching live receipts from a completed subset')
    parser.add_argument('--workers', type=int, choices=(1,2,3), default=2)
    parser.add_argument('--interval', type=float, default=2.25)
    parser.add_argument('--followups-first', action='store_true', help='Run complete multi-turn journeys before single turns')
    parser.add_argument('--config-root', type=Path, help='Checkout holding the machine-local AI settings')
    args = parser.parse_args()
    if not 0.5 <= args.interval <= 60:
        raise SystemExit('Groq 요청 간격을 확인해 주세요.')
    if args.config_root:
        provider.LOCAL_CONFIG_PATH = args.config_root.resolve()/'.streamlit'/'assistant.local.json'
    connection = provider.default_connection()
    if connection is None or urlsplit(connection.base_url).hostname != 'api.groq.com':
        raise SystemExit('Groq 설정을 확인할 수 없습니다.')
    original = [(f'U{i:03d}', topic, turns) for i,(topic,turns) in enumerate(questions(CORPUS),1)]
    original_turns = {(identifier, step): text for identifier, _, turns in original for step,text in enumerate(turns,1)}
    local_rows = [json.loads(line) for line in (args.local_audit/'turns.jsonl').read_text(encoding='utf-8').splitlines()]
    baseline = {(row['id'],row['step']): row for row in local_rows}
    if len(local_rows) != len(original_turns) or {key: row['question'] for key,row in baseline.items()} != original_turns:
        raise SystemExit('로컬 재생에서 동일한 질문·순서를 확인하지 못했습니다.')
    expected_ids = {case[0] for case in original}
    selected_ids = set(args.ids) if args.ids else expected_ids
    if selected_ids-expected_ids:
        raise SystemExit('선택한 문항 번호를 확인해 주세요.')
    selected = [case for case in original if case[0] in selected_ids]
    if args.followups_first:
        selected.sort(key=lambda case: -len(case[2]))
    resources, warnings = _resources()
    args.output.mkdir(parents=True, exist_ok=True)
    plan_path = args.output/'plan.json'
    head = subprocess.check_output(['git','rev-parse','HEAD'],cwd=ROOT,text=True).strip()
    plan = dict(provider='Groq', model=connection.model, today=TODAY, selected=sorted(selected_ids), revision=head,
                source_sha256=source_digest(),
                corpus_sha256=hashlib.sha256(CORPUS.read_bytes().replace(b'\r\n',b'\n')).hexdigest(),
                local_turns_sha256=hashlib.sha256((args.local_audit/'turns.jsonl').read_bytes()).hexdigest(), warnings=warnings)
    if plan_path.exists() and json.loads(plan_path.read_bytes()) != plan:
        raise SystemExit('기존 Groq 실행의 입력 또는 설정이 다릅니다.')
    plan_path.write_bytes((json.dumps(plan,ensure_ascii=False,indent=2)+'\n').encode())
    ledger = args.output/'cases.jsonl'
    if args.seed and not ledger.exists():
        previous_plan = json.loads((args.seed/'plan.json').read_bytes())
        previous_ids = set(previous_plan.pop('selected'))
        if previous_ids-selected_ids or previous_plan != {key:value for key,value in plan.items() if key!='selected'}:
            raise SystemExit('Groq 사전 시험의 실행 조건이 다릅니다.')
        ledger.write_bytes((args.seed/'cases.jsonl').read_bytes())
    saved = [json.loads(line) for line in ledger.read_text(encoding='utf-8').splitlines()] if ledger.exists() else []
    done = {rows[0]['id'] for rows in saved}
    all_rows = [row for rows in saved for row in rows]
    pace = Pace(args.interval)
    install_receipts(pace)
    with ledger.open('a', encoding='utf-8', newline='\n') as file, ThreadPoolExecutor(max_workers=args.workers) as pool:
        pending = [case for case in selected if case[0] not in done]
        for start in range(0,len(pending),args.workers):
            if pace.blocked.is_set():
                break
            futures = [pool.submit(replay,case,resources,connection,baseline) for case in pending[start:start+args.workers]]
            for future in as_completed(futures):
                rows = future.result()
                file.write(json.dumps(rows,ensure_ascii=False,allow_nan=False)+'\n')
                file.flush()
                all_rows.extend(rows)
                done.add(rows[0]['id'])
            if len(done)%20 < args.workers or len(done)==len(selected):
                print(json.dumps(summarize(all_rows),ensure_ascii=False), flush=True)
    summary = dict(expected_cases=len(selected), pending=sorted(selected_ids-done),
                   audited_build_unchanged=source_digest()==plan['source_sha256'], **summarize(all_rows))
    (args.output/'summary.json').write_bytes((json.dumps(summary,ensure_ascii=False,indent=2)+'\n').encode())
    print(json.dumps(summary,ensure_ascii=False), flush=True)
    return int(bool(summary['pending'] or summary['runtime_errors'] or not summary['audited_build_unchanged']
                    or summary['turns_with_unresolved_provider_failure']
                    or set(summary['calculation_records']) & UNVERIFIED_RECORD))


if __name__ == '__main__':
    raise SystemExit(main())
