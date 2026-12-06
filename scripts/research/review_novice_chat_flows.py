"""Identify which conversational responses merit a closer review."""

import argparse
from collections import Counter
import csv
import json
from pathlib import Path


def _text(value):
    return ' '.join(str(value or '').split())


def _changed_fields(previous, current):
    before, after = previous.get('fields', {}), current.get('fields', {})
    return sorted(key for key in before.keys() | after.keys() if before.get(key) != after.get(key))


def _live_receipt(current, checks):
    receipts = current['receipts']
    http = [code for receipt in receipts for code in receipt['http']]
    valid = any(receipt.get('status') == 'schema_valid' and 200 in receipt['http'] for receipt in receipts)
    if any(code >= 400 for code in http):
        checks.append('HTTP 응답 오류 기록')
    if current.get('accepted_ai_inputs') and valid:
        return '실호출 입력 채택'
    if current.get('extracted') == 'local_fallback':
        checks.append('실호출 후 로컬 대체')
        return '로컬 대체'
    if current.get('extracted') == 'llm_rejected':
        checks.append('AI 조건 불승인')
        return 'AI 입력 보류'
    if valid:
        return '실호출 성공 · 채택 없음'
    if any(receipt['http_attempts'] for receipt in receipts):
        return '실호출 입출력 미확인'
    if receipts:
        return '실호출 이전 중단'
    return '호출 없는 규칙 처리'


def review(local_rows, live_cases):
    live = {(row['id'], row['step']): row for case in live_cases for row in case}
    local = {(row['id'], row['step']): row for row in local_rows}
    if len(local) != len(local_rows) or len(live) != sum(map(len, live_cases)):
        raise ValueError('중복된 질문 기록이 있습니다.')
    if any(key not in local or row['question'] != local[key]['question'] for key, row in live.items()):
        raise ValueError('Groq 실행과 로컬 실행의 원문이 다릅니다.')
    provider_counts, inspection_counts = Counter(), Counter()
    by_step, by_topic = {}, {}
    records = []
    for baseline in local_rows:
        identifier, step = baseline['id'], baseline['step']
        current = live.get((identifier, step)) or baseline
        has_live = (identifier, step) in live
        previous_key = identifier, step - 1
        previous = (live if has_live else local).get(previous_key)
        clarification = current.get('clarification') or {}
        checks = []
        if current['status'] == '실행 오류':
            checks.append('실행 오류')
        if clarification and not _text(clarification.get('prompt')):
            checks.append('확인 질문 비어 있음')
        if current['status'] == '범용 안내':
            checks.append('범용 안내')
        changes = _changed_fields(previous, current) if previous else []
        if previous and current['status'] != '실행 오류':
            previous_clarification = previous.get('clarification') or {}
            prompt = _text(clarification.get('prompt'))
            answer = _text(current.get('answer'))
            same_prompt = prompt and prompt == _text(previous_clarification.get('prompt'))
            same_answer = answer and answer == _text(previous.get('answer'))
            if same_prompt:
                checks.append('확인 질문 반복 · 일부 조건 갱신' if changes else '확인 질문 반복 · 조건 변화 없음')
            elif same_answer:
                checks.append('답변 반복 · 일부 조건 갱신' if changes else '답변 반복 · 조건 변화 없음')
            if previous.get('kind') and not current.get('route') and not clarification and not current.get('kind'):
                checks.append('계산 후 맥락 이탈 검토')
        if has_live:
            mode = _live_receipt(current, checks)
            if (current.get('route'), current.get('kind')) != (baseline.get('route'), baseline.get('kind')):
                checks.append('실호출·로컬 경로 차이')
        else:
            mode = '실호출 미점검'
        provider_counts[mode] += 1
        inspection_counts.update(checks)
        by_step.setdefault(step, Counter())[mode] += 1
        by_topic.setdefault(current['topic'], Counter())[mode] += 1
        records.append(dict(id=identifier, topic=current['topic'], step=step, question=current['question'],
                            answer=current.get('answer', ''), state=current['status'], route=current.get('route'),
                            kind=current.get('kind'), failure=current.get('failure_code') or current.get('error_type'),
                            provider=mode, prompt=clarification.get('prompt', ''),
                            choices=' / '.join(clarification.get('choices') or ()),
                            updated=', '.join(changes), previous_answer=previous.get('answer', '') if previous else '',
                            fields=json.dumps(current.get('fields', {}), ensure_ascii=False),
                            baseline_answer=baseline.get('answer', '') if has_live else '',
                            checks=' / '.join(checks)))
    summary = dict(cases=len({row['id'] for row in records}), turns=len(records),
                   followups=sum(row['step'] > 1 for row in records), live_turns=len(live),
                   provider=dict(provider_counts), inspection=dict(inspection_counts),
                   provider_by_step=by_step, provider_by_topic=by_topic,
                   reviewed_automatically='선별 기준은 재확인·반복·채택 여부 확인용입니다. 답변의 의미 품질 판단은 질문과 함께 검토합니다.')
    return records, summary


def _read(path):
    data = path.read_bytes()
    # An ongoing Groq audit may still be writing its last record.
    complete_lines, _, _ = data.rpartition(b'\n')
    return [json.loads(line) for line in complete_lines.split(b'\n') if line.strip()]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('local', type=Path)
    parser.add_argument('output', type=Path)
    parser.add_argument('--groq', type=Path)
    args = parser.parse_args()
    local = _read(args.local/'turns.jsonl')
    live = _read(args.groq/'cases.jsonl') if args.groq else []
    records, summary = review(local, live)
    args.output.mkdir(parents=True, exist_ok=True)
    with (args.output/'flows.csv').open('w', encoding='utf-8-sig', newline='') as stream:
        writer = csv.DictWriter(stream, fieldnames=list(records[0]))
        writer.writeheader()
        writer.writerows(records)
    (args.output/'flow-summary.json').write_text(json.dumps(summary, ensure_ascii=False, indent=2)+'\n', encoding='utf-8')
    print(json.dumps(summary, ensure_ascii=False))


if __name__ == '__main__':
    main()
