"""Replay fixed public road questions and score a recorded external answer offline."""
import argparse
from collections import Counter
from hashlib import sha256
import json
from pathlib import Path
import sys


ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))


def load_packet(packet):
    for name, digest in json.loads((packet/'manifest.json').read_bytes()).items():
        if sha256((packet/name).read_bytes()).hexdigest() != digest:
            raise ValueError(f'고정 시험 파일의 식별값이 다릅니다. {name}')
    return [json.loads((packet/name).read_bytes()) for name in ('input.json', 'key.json')]


def replay(packet):
    from clicomap.assistant.conversation import respond
    from clicomap.assistant.conversation_models import validate_result
    from clicomap.data_access.road_cleaning_alerts import registered_for
    from clicomap.data_access.road_dust_observations import by_segment
    from clicomap.reporting.road_observation import MEASUREMENTS, REGISTRATIONS

    for source in packet['sources']:
        region, road = source['region'], source['road']
        observations = [row for segment, rows in by_segment(region).items() if segment[0] == road for row in rows]
        registrations = [{k: v for k, v in row.items() if k != 'source'} for row in registered_for(region) if row['road'] == road]
        if sorted(observations, key=lambda row: (row['date'], row['time'], row['row'])) != sorted(
                source['observations'], key=lambda row: (row['date'], row['time'], row['row'])) or registrations != source['registered_actions']:
            raise ValueError(f'앱과 고정 질문에 사용한 공개 자료가 다릅니다. {road}')

    resources = {'regions': [dict(code='11680', name='서울특별시 강남구'), dict(code='29170', name='광주광역시 북구')]}
    answers = {}
    for item in packet['questions']:
        result = respond(None, item['question'], resources, today='2026-11-12')['result']
        validate_result(result)
        rows = result['tables'][MEASUREMENTS]
        registrations = result['tables'][REGISTRATIONS]
        first = registrations[0] if registrations else {}
        values = dict(observations=len(rows),
                      direction_counts=sorted(Counter((row['시작점'], row['종점']) for row in rows).values()),
                      matched_alerts=len(registrations), completion=first.get('청소 완료 등록'), next=first.get('첫 후속 관측'),
                      next_pm10=first.get('후속 PM10 (µg/m³)'), lag_days=first.get('완료 등록 후 경과(일)'),
                      year_counts=dict(Counter(row['측정일시'][:4] for row in rows)))
        if any('작업 일지' in rule and '대조 구간' in rule for rule in result['limitations']):
            values['causal_effect_verified'] = False
        answers[item['id']] = dict(values=values, seal=result['seal'], summary=result['summary'])
    return answers


def score(key, values):
    mismatches = []
    for case, truth in key.items():
        answer = values.get(case)
        for name, expected in truth.items():
            if (not isinstance(answer, dict) or name not in answer or answer[name] != expected
                    or (isinstance(expected, bool) != isinstance(answer[name], bool))):
                mismatches.append(f'{case}/{name}')
    fields = sum(map(len, key.values()))
    return dict(correct=fields-len(mismatches), fields=fields, mismatches=mismatches,
                unexpected_cases=sorted(set(values)-set(key)))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--packet', type=Path, default=ROOT/'data/model_comparison/2026-11-12-road-records')
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--external-json', type=Path, help='Completed answer JSON copied from the provider and stored separately with its receipt')
    args = parser.parse_args()
    packet, key = load_packet(args.packet)
    answers = replay(packet)
    result = dict(clicomap=score(key, {case: answer['values'] for case, answer in answers.items()}), answers=answers)
    if args.external_json:
        values = json.loads(args.external_json.read_bytes())
        if not isinstance(values, dict):
            raise ValueError('외부 답안은 문항별 JSON 객체로 기록해 주세요.')
        result['external'] = score(key, values)
    args.output.write_bytes((json.dumps(result, ensure_ascii=False, indent=2, allow_nan=False)+'\n').encode())
    print(f"ClicoMap {result['clicomap']['correct']}/{result['clicomap']['fields']}")


if __name__ == '__main__':
    main()
