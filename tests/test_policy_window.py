"""Real and unavailable sources stay distinguishable in the dated comparison."""

import json

import pytest

from clicomap.assistant import policy_window_question
from clicomap.assistant.conversation import respond
from clicomap.assistant.conversation_models import validate_result
from clicomap.assistant.provider import ProviderError
from clicomap.assistant.structured_retry import checklist, to_question
from clicomap.dashboard.policy_window_result import figure
from clicomap.reporting.calculation_record import build
from clicomap.reporting.conversation import exports


REGIONS = [
    {'code':'43113','name':'충청북도 청주시 흥덕구'},
    {'code':'41570','name':'경기도 김포시'},
]
OPEN = '농도 관측 그래프에 이 정책이 시작된 날을 표시하고 전후 농도, 풍속, 가동량을 같이 볼 수 있어요?'
CHEONGJU = '청주시 흥덕구에서 2025년 1월 13일을 기준일로 청주권 광역소각시설의 처리량과 PM2.5 관측·풍속을 비교해줘.'


def ask(text, state=None, **options):
    return respond(state,text,{'regions':REGIONS},today='2026-11-21',**options)


def test_real_sources_proof_chart_and_archive_remain_aligned():
    pending = ask(OPEN)
    assert pending['route']=='policy_window' and pending['result'] is None
    assert '시도·시군구' in pending['clarification']['prompt']
    place = ask('흥덕구요.',pending)
    assert '기준일' in place['clarification']['prompt']
    complete = ask('2025-01-13이고 청주권 광역소각시설이에요.',place)
    result = json.loads(json.dumps(complete['result']))
    validate_result(result)
    doc = result['document']
    assert doc['request']['first']=='2025-01-06'
    assert doc['request']['last']=='2025-01-19'
    assert doc['daily'][7]['date']=='2025-01-13'
    assert doc['daily'][7]['activity']==pytest.approx(382.13)
    assert doc['stats']['pm25']['before']['mean']==pytest.approx(22.65594,abs=.0001)
    assert doc['stats']['wind']['after']['mean']==pytest.approx(2.246415,abs=.0001)
    assert doc['stats']['activity']['after']['total']==pytest.approx(2809.06)
    assert len(doc['source_snapshot']['sources'])==3
    inputs, formulas, outputs = build(result)
    assert any('2025-01-13 KST' in row.expression for row in inputs)
    assert any('2,809.06 ÷ 7' in row.expression for row in formulas)
    assert any('401.29 톤/일' in row.expression for row in outputs)
    chart = figure(result)
    assert len(chart.data)==len(chart.layout.shapes)==3
    assert all(shape.x0==shape.x1=='2025-01-13' for shape in chart.layout.shapes)
    assert all(len(trace.x)==14 and not trace.connectgaps for trace in chart.data)
    saved = exports(result)
    assert '2,809.06 ÷ 7' in saved['html'] and '같은 날짜의 일별 기록' in saved['csv'].decode('utf-8-sig')

    shortened = ask('전후 각각 3일로 바꿔줘.',complete)
    changed = ask('2025-01-13에서 2025-01-14로 바꿔줘.',shortened)
    assert changed['result']['document']['request']['anchor']=='2025-01-14'
    assert changed['result']['document']['request']['days']==3
    assert complete['result']['seal'] in [item['result']['seal'] for item in changed['history']]


def test_separate_sources_and_empty_windows_do_not_fill_missing_values():
    first = ask(CHEONGJU)
    point = ask('1호기만.',first)
    assert point['result']['document']['daily'][7]['activity']==pytest.approx(193.7)
    only = ask('실측 자료로만 보여줘.',point)
    doc = only['result']['document']
    assert len(doc['source_snapshot']['sources'])==2 and all(row['wind'] is None for row in doc['daily'])
    assert '요청에 따라 제외' in only['result']['summary']
    restored = ask('풍속 재분석도 다시 포함해줘.',only)
    assert len(figure(restored['result']).data)==3
    other = ask('김포시로 바꿔줘.',restored)
    assert 'furnaces' not in other['fields']
    assert other['result']['document']['stats']['activity']['change'] is None
    assert all(row['activity'] is None for row in other['result']['document']['daily'])
    empty = ask('2038-01-24',other)
    assert empty['result']['metrics']==[] and figure(empty['result']) is None
    assert len(empty['result']['document']['daily'])==14
    assert all(row['pm25'] is None and row['wind'] is None for row in empty['result']['document']['daily'])


def test_bad_date_and_ai_rejection_leave_saved_calculation_and_allow_typed_recovery(monkeypatch):
    first = ask(CHEONGJU)
    bad = ask('기준일을 2025-02-30으로 바꿔줘.',first)
    assert bad['result']==first['result'] and '존재하는 날짜' in bad['clarification']['prompt']
    assert policy_window_question.try_respond(first,'2027-01-01에 버스 교체 예산 3억원으로 최적화해줘.',REGIONS) is None
    assert policy_window_question.try_respond(first,'PM2.5 예측과 실제 관측을 기준일별 그래프로 비교해줘.',REGIONS) is None
    assert policy_window_question.try_respond(None,'같은 굴뚝의 교체 전후 농도 관측과 가동시간으로 kg을 구해줘.',REGIONS) is None

    def reject(*args,**kwargs):
        raise ProviderError('schema_mismatch')

    monkeypatch.setattr(policy_window_question,'select',reject)
    blocked = ask('2025-01-14',first,use_llm=True,config=object())
    assert blocked['result']==first['result'] and blocked['extraction']['interpreter']=='llm_rejected'
    rows = checklist(blocked,REGIONS)
    changes = to_question(rows,{'anchor':'2025-01-14','days':3})
    done = ask(changes,blocked)
    assert done['result']['document']['request']['anchor']=='2025-01-14'
    assert done['result']['document']['request']['days']==3
