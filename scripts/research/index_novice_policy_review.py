"""Join the frozen policy corpus, local/Groq receipts and individually reviewed cases."""
import argparse
from collections import Counter
import csv
from hashlib import sha256
import json
from pathlib import Path
import sys


INTENT_KEYS = ('A', 'B', 'C', 'D')
EXPECTATIONS = (
    '요청한 정책·제약·판단 기준을 확인하고 같은 범위의 대안을 비교한다. 순위를 낼 근거가 없으면 필요한 입력을 묻는다.',
    '명시된 변경 조건을 적용하고 기존 조건을 보존한다. 어떤 계산 단계나 자료가 달라지는지 보여준다.',
    '요청 지역·시설·날짜·물질에 맞는 원자료와 결측을 대조한다. 관측·추정·정책 효과의 근거를 구분한다.',
    '질문의 판단에 필요한 계산식, 단위, 출처와 해석 범위를 보여준다. 없는 근거는 추정으로 채우지 않는다.',
)
FOLLOWUP_EXPECTATION = '직전 질문의 조건을 이어받고 새로 바꾼 값만 반영한다. 모호하거나 확인 불가한 값은 재확인한다.'


def lines(path):
    return [line.split('|') for line in path.read_text(encoding='utf-8-sig').splitlines() if line.strip() and not line.startswith('#')]


def catalogue(directory, annotations):
    sys.path.insert(0, str(directory.resolve().parents[2]))
    from scripts.research.audit_novice_policy_flow import questions
    from scripts.research.build_novice_policy_questions import INTENTS, scenarios

    catalogue = list(questions(directory/'novice-flow-1000.txt'))
    if len(catalogue) != 1000 or len({turns[0] for _,turns in catalogue}) != 1000:
        raise ValueError('1,000개의 고유한 첫 질문이 필요합니다.')
    codes = dict(lines(annotations/'novice-flow-original-intents.psv'))
    seen, cases = Counter(), []
    choices = {key:(intent,expect) for key,intent,expect in zip(INTENT_KEYS,INTENTS,EXPECTATIONS)}
    for number,(topic,turns) in enumerate(catalogue[:200],1):
        key = codes[topic][seen[topic]]
        seen[topic] += 1
        purpose, expect = choices[key]
        cases.append((f'U{number:03d}', topic, '', '', purpose, expect, turns))
    if {topic:len(value) for topic,value in codes.items()} != dict(seen):
        raise ValueError('기존 질문의 주목적 기록 수가 다릅니다.')
    for number,(topic,region,situation,prompts,followup) in enumerate(scenarios(directory/'novice-flow-scenarios.psv'),1):
        for slot,(intent,expect,prompt) in enumerate(zip(INTENTS,EXPECTATIONS,prompts)):
            turns = [f'{region}입니다. {situation} {prompt}', *([followup] if slot==0 else [])]
            offset = len(cases)
            if catalogue[offset] != (topic,turns):
                raise ValueError(f'U{offset+1:03d}의 원문과 상황 기록이 다릅니다.')
            cases.append((f'U{offset+1:03d}', topic, f'S{number:03d}', region, intent, expect, turns))
    if len(cases) != 1000 or sum(len(case[-1])-1 for case in cases) != 220:
        raise ValueError('질문 및 후속 답변 수가 원문과 다릅니다.')
    return cases


def read_turns(path, expected, *, groq=False):
    if groq:
        records = [row for line in (path/'cases.jsonl').read_text(encoding='utf-8').splitlines() for row in json.loads(line)]
    else:
        records = [json.loads(line) for line in (path/'turns.jsonl').read_text(encoding='utf-8').splitlines()]
    indexed = {(row['id'],row['step']):row for row in records}
    if len(records) != len(indexed) or (not groq and set(expected)!=set(indexed)) or set(indexed)-set(expected):
        raise ValueError(f'{path.name}의 평가 문항이 중복되거나 다릅니다.')
    if any(row['question'] != expected[key] for key,row in indexed.items()):
        raise ValueError(f'{path.name}의 질문이 동결 원문과 다릅니다.')
    return indexed


def groq_status(row):
    if row is None:
        return '실행 대기'
    calls = row['receipts']
    if not any(call['http_attempts'] for call in calls):
        return '앱 내부 처리' if not calls else '호출 전에 종료'
    if any(call.get('status') != 'schema_valid' for call in calls):
        return 'Groq 오류 후 앱 내부 처리'
    if row.get('extracted') == 'local_fallback' or row.get('failure_code'):
        return 'Groq 응답 검토 후 앱 내부 처리'
    return 'Groq 응답 확인'


def recheck(key, row):
    fields, answer, kind = row['fields'], row['answer'], row['kind']
    cases = {
        ('U160', 1): (kind == 'incinerator_reference' and fields.get('sites') == ['영월', '양평']
                      and fields.get('compare_maintenance') and '0톤이라 톤당' in answer, '두 시설·비용 범위 확인'),
        ('U216', 1): (kind != 'incinerator_reference' and row['route'] != 'incinerator_reference', '소각장 오연결 해소 · 공정 계산 미연결'),
        ('U221', 1): (fields.get('daily', {}).get('measures') == ['dust_mg_m3', 'co_ppm'] and all(unit in answer for unit in ('mg/m³', 'ppm')),
                      '두 물질과 원단위 확인'),
        ('U581', 1): (kind == 'forecast_review' and '2025-02-01–2025-02-28' in answer, '같은 날짜의 연속 기간 확인'),
        ('U581', 2): (kind == 'forecast_review' and '2025-02-01–2025-02-28' in answer and '보간하지' in answer, '기간 보존·무보간 확인'),
        ('U589', 2): (kind == 'forecast' and '2026-03-05' in answer, '요청 대상일 확인'),
        ('U593', 2): (kind is None and '인근 지역으로 대신 채점하지 않습니다' in answer, '자료가 없는 범위 확인'),
    }
    if key in cases:
        condition, label = cases[key]
        return label if condition else '재검증 불일치'
    return ''


def build(directory, annotations, baseline_path, local_path, groq_path, output, *, groq_rerun=None):
    cases = catalogue(directory, annotations)
    expected = {(case[0],step):text for case in cases for step,text in enumerate(case[-1],1)}
    baseline, local = [read_turns(path, expected) for path in (baseline_path, local_path)]
    groq = read_turns(groq_path, expected, groq=True) if groq_path else {}
    if groq_rerun:
        rerun = read_turns(groq_rerun, expected, groq=True)
        if not set(rerun) <= set(groq):
            raise ValueError('Groq 추가 재검증의 대상이 전체 실행에 없습니다.')
        groq.update(rerun)
    reviews = {}
    for identifier, step, verdict, expect, note in lines(annotations/'novice-flow-review-notes.psv'):
        key = (identifier,int(step))
        if key in reviews or key not in expected or not all((verdict,expect,note)):
            raise ValueError(f'{identifier}의 의미 검토 기록을 확인해 주세요.')
        reviews[key] = (verdict,expect,note)
    output.mkdir(parents=True,exist_ok=True)
    status_counts = Counter()
    changed = []
    checked = Counter()
    with (output/'scenario-review.csv').open('w',encoding='utf-8-sig',newline='') as stream:
        writer = csv.writer(stream)
        writer.writerow(('질문 번호','차례','분야','상황 번호','지역','질문 목적','질문 원문','기대 동작','기준 버전 의미 판정','검토 기록','수정 후 확인',
                         '로컬 실행 유형','로컬 계산 경로','로컬 결과 종류','로컬 답변','로컬 해석 조건','Groq 연결 결과',
                         '실제 Groq 요청 수','Groq 실행 유형','Groq 계산 경로','Groq 결과 종류','Groq 답변','Groq 해석 조건','해석 조건 일치'))
        for identifier,topic,scenario,region,intent,expect,turns in cases:
            for step,text in enumerate(turns,1):
                key = (identifier,step)
                verdict, criterion, note = reviews.get(key, ('의미 검토 대기',expect if step==1 else FOLLOWUP_EXPECTATION,''))
                row = local[key]
                live = groq.get(key)
                live_record = live or {}
                live_fields = live_record.get('fields')
                connection = groq_status(live)
                check = recheck(key,row)
                if check:
                    checked[check] += 1
                status_counts[step,row['status'],connection] += 1
                if row != baseline[key]:
                    changed.append(dict(id=identifier,step=step,question=text,before=baseline[key],after=row))
                writer.writerow((identifier,step,topic,scenario,region,intent if step==1 else '후속 조건 확인',text,criterion,verdict,note,check,
                                 row['status'],row['route'],row['kind'],row['answer'],json.dumps(row['fields'],ensure_ascii=False),
                                 connection,sum(call['http_attempts'] for call in live_record.get('receipts', ())) if live else None,
                                 live_record.get('status'),live_record.get('route'),live_record.get('kind'),live_record.get('answer'),
                                 json.dumps(live_fields,ensure_ascii=False) if live_fields is not None else None,
                                 live_fields == row['fields'] if live_fields is not None else None))
    summary = dict(questions=len(cases),followups=len(expected)-len(cases),groups=len({case[1] for case in cases}),
                   reviewed_turns=len(reviews),semantic_review_remaining=len(expected)-len(reviews),local_changes=len(changed),rechecks=dict(checked),
                   local_errors=sum(row['status']=='실행 오류' for row in local.values()),groq_enabled_turns=len(groq),
                   groq_interpretation_counts=dict(Counter(groq_status(row) for row in groq.values())),
                   baseline_turns_sha256=sha256((baseline_path/'turns.jsonl').read_bytes()).hexdigest(),
                   local_turns_sha256=sha256((local_path/'turns.jsonl').read_bytes()).hexdigest(),
                   corpus_sha256=sha256((directory/'novice-flow-1000.txt').read_bytes().replace(b'\r\n',b'\n')).hexdigest(),
                   counts=[dict(turn=step,local=status,groq=connection,count=count) for (step,status,connection),count in sorted(status_counts.items())])
    for name,data in (('summary.json',summary),('local-changes.json',changed)):
        (output/name).write_bytes((json.dumps(data,ensure_ascii=False,indent=2,allow_nan=False)+'\n').encode())
    return summary


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('output',type=Path)
    parser.add_argument('baseline',type=Path)
    parser.add_argument('local',type=Path)
    parser.add_argument('--groq',type=Path)
    parser.add_argument('--groq-rerun',type=Path)
    parser.add_argument('--directory',type=Path,default=Path(__file__).resolve().parents[2]/'data/evaluations/2026-11-12')
    parser.add_argument('--annotations',type=Path)
    args = parser.parse_args()
    result = build(args.directory,args.annotations or args.directory,args.baseline,args.local,args.groq,args.output,groq_rerun=args.groq_rerun)
    print(json.dumps({key:value for key,value in result.items() if key!='counts'},ensure_ascii=False))
