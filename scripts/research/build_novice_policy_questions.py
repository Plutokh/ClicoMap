"""Build the 1,000-question policy workflow corpus from authored scenarios."""
import argparse
from collections import Counter
import csv
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[2]
if __name__ == '__main__':
    sys.path.insert(0, str(ROOT))

from scripts.research.audit_novice_policy_flow import questions


DATA = ROOT / 'data/evaluations/2026-11-12'
INTENTS = ('대안·기준 설정', '조건 변경', '공개자료·검증', '결과 해석·설명')


def scenarios(path):
    topic = ''
    for number, line in enumerate(path.read_text(encoding='utf-8-sig').splitlines(), 1):
        if line.startswith('# '):
            topic = line[2:]
        elif line.strip():
            fields = [item.strip() for item in line.split('|')]
            if not topic or len(fields) != 7 or not all(fields):
                raise ValueError(f'{path.name} {number}행의 분야 또는 질문을 확인해 주세요.')
            location, situation, *prompts, followup = fields
            yield topic, location, situation, prompts, followup


def build(directory, output, csv_path):
    original = directory / 'novice-flow-200.txt'
    prior = list(questions(original))
    authored = list(scenarios(directory / 'novice-flow-scenarios.psv'))
    distribution = Counter(row[0] for row in authored)
    if len(prior) != 200 or len(distribution) != 40 or set(distribution.values()) != {5}:
        raise ValueError('기존 200개 질문과 신규 40분야 200개 상황을 확인해 주세요.')
    export = [(topic, '', '', '기존 질문', turns) for topic, turns in prior]
    lines = original.read_text(encoding='utf-8-sig').rstrip().splitlines()
    previous = None
    for number, (topic, location, situation, prompts, followup) in enumerate(authored, 1):
        if topic != previous:
            lines.append('# '+topic)
            previous = topic
        for index, (intent, prompt) in enumerate(zip(INTENTS, prompts)):
            first = f'{location}입니다. {situation} {prompt}'
            turns = [first, followup] if index == 0 else [first]
            lines.append('|'.join(turns))
            export.append((topic, f'S{number:03d}', location, intent, turns))
    if len(export) != 1000 or len({' '.join(turns[0].split()) for *_, turns in export}) != 1000:
        raise ValueError('독립된 첫 질문 1,000개를 확인해 주세요.')
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text('\n'.join(lines)+'\n', encoding='utf-8', newline='\n')
    if csv_path:
        csv_path.parent.mkdir(parents=True, exist_ok=True)
        with csv_path.open('w', encoding='utf-8-sig', newline='') as stream:
            writer = csv.writer(stream)
            writer.writerow(['번호', '분야', '상황 번호', '지역', '질문 목적', '첫 질문', '후속 질문'])
            for number, (topic, scenario, region, intent, turns) in enumerate(export, 1):
                writer.writerow([f'U{number:03d}', topic, scenario, region, intent, turns[0], ' | '.join(turns[1:])])
    print(f'{len(export)} questions / {sum(len(turns)-1 for *_, turns in export)} follow-ups')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--directory', type=Path, default=DATA)
    parser.add_argument('--output', type=Path, default=DATA / 'novice-flow-1000.txt')
    parser.add_argument('--csv', type=Path)
    args = parser.parse_args()
    build(args.directory, args.output, args.csv)
