from copy import deepcopy

import pytest

from clicomap.assistant import provider
from clicomap.assistant.conversation import exports, respond
from clicomap.assistant.conversation_models import validate_result
from clicomap.assistant.structured_retry import checklist
from clicomap.reporting.calculation_record import build
from clicomap.reporting.model_implementation import method_for
from clicomap.reporting.port_truck_queue import summary_columns


REGIONS = [{'code':'48129','name':'경상남도 창원시 진해구'}, {'code':'48121','name':'경상남도 창원시 의창구'}]
INTRO = '경남 창원시입니다. 접안 시간대 화물차가 부두 밖 도로에 줄을 섭니다. '
OPEN = INTRO+'예약제와 대기차량 전원공급 중 어느 쪽이 공회전 배출을 더 줄일까요?'
MORE = INTRO+'대기 시간이 35분에서 18분으로 줄고 물동량은 10% 늘면 순감축이 남나요?'
MOVE = '다른 부두로 돌려보낸 차량도 있습니다.'
COUNT = '기준 방문 건수 1,000건, 예약안 방문 건수 1,100건. 기준 대기시간 35분, 예약안 대기시간 18분.'
IDLE = 'NOx 공회전 배출계수 120g/시간. 정차·엔진 가동 비중 60%.'
SPLIT = INTRO+'부두 안의 감소와 인근 도로로 옮겨간 영향을 분리해주세요.'
DETAILS = ('다른 부두 전환 건수 100건, 전환 차량당 도착 부두 공회전 12분, 전환 차량당 추가 도로거리 4km, '
           '도로 주행 배출계수 1.5g/km, 잔류 차량당 인근 도로 추가 공회전 2분.')
POWER = '전원공급으로 줄인 전체 방문 평균 공회전 8분.'
GATES = INTRO+'게이트 통과 기록만으로 실제 공회전 시간을 알 수 있나요?'
REF = 'BPA 신선대·감만 대기시간을 참고값으로 적용.'


def ask(text,state=None,**options):
    return respond(state,text,{'regions':REGIONS},today='2026-11-22',**options)


def work(state):
    return validate_result(state['result'])['document']['work']


def test_cargo_growth_requires_explicit_link_to_visit_counts():
    first = ask(MORE)
    assert first['route']=='port_truck_queue'
    pending = work(first)
    assert pending['waits']==[35,18] and pending['wait_change'] is None
    assert first['pending_recheck']['keys']==['trip_growth']
    growth = ask('방문당 화물량은 그대로입니다.',first)
    assert work(growth)['wait_change']==pytest.approx(1-18*1.1/35)
    assert work(growth)['max_growth']==pytest.approx((35/18-1)*100)
    assert work(growth)['net'] is None
    new = ask('트럭 방문 건수는 20% 늘었어요.',growth)
    assert work(new)['ratio']==pytest.approx(1.2)
    assert new['fields']['cargo_growth']==10
    assert any('1.2 × 18 ÷ 35' in row.expression for row in build(new['result'])[1])
    mismatch = ask('방문당 화물량은 동일하지 않아요.',growth)
    assert work(mismatch)['ratio'] is None and work(mismatch)['wait_change'] is None
    denied = ask('트럭 방문 건수는 50% 늘지 않았어요.',new)
    assert denied['result']==new['result']


def test_changing_average_load_and_each_idle_share_reaches_net_reduction():
    first = ask('차량 한 대당 적재량은 20% 늘어요.',ask(MORE))
    assert work(first)['ratio']==pytest.approx(11/12)
    assert work(first)['wait_change']==pytest.approx(0.5285714285714286)
    assert first['pending_recheck']['keys']==['base_trips']
    seen = ask('기준 방문 건수 1,200건.',first)
    measured = ask('기준 실제 공회전 24분, 예약안 실제 공회전 12분. NOx 공회전 배출계수 120g/시간.',seen)
    changed = ask('기준은 대기시간 중 60%만 공회전하고 예약 후에는 대기 중 30%만 공회전해요.',measured)
    assert not {'base_idle','book_idle'} & changed['fields'].keys()
    assert work(changed)['idle']==[21,5.4]
    final = ask(DETAILS,changed)
    assert [work(final)[key] for key in ('book_count','retained','origin_saved','shifted','net')]==pytest.approx([1100,1000,39.6,7,32.6])
    assert not final.get('pending_recheck')
    assert final['result']['summary'].startswith('예약안 순감축 32.6 kg')
    inputs,formulas,results = summary_columns(final['result'],build(final['result']))
    assert [line.label for line in inputs]==[line.label for line in formulas]==[line.label for line in results]
    assert {'39.6 − 7 = 32.6 kg','(110% ÷ 120% − 1) × 100 ≈ -8.333333%'} <= {line.expression for line in formulas}
    assert any('기준 35 × 60% = 21 분/건 · 예약안 18 × 30% = 5.4 분/건' in line.expression for line in inputs)
    assert '18 × 30% = 5.4 분/건' in [line.expression for line in build(final['result'])[1]]

    actual = ask('예약안 방문 건수 1,220건.',final)
    assert work(actual)['book_count']==1220 and work(actual)['ratio']==pytest.approx(1220/1200)
    assert '적재량 기준 예약안 방문 증감률' not in [row['label'] for row in actual['result']['metrics']]
    same = ask('방문당 화물량은 그대로입니다.',final)
    assert 'load_growth' not in same['fields'] and work(same)['ratio']==1.1


def test_load_growth_requires_nonzero_load_and_known_total_cargo():
    loaded = ask('차량 한 대당 적재량은 20% 늘어요.',ask(OPEN))
    assert loaded['pending_recheck']['keys']==['cargo_growth']
    complete = ask('물동량 증감률 -10%.',loaded)
    assert work(complete)['ratio']==pytest.approx(0.75)
    for phrase in ('방문당 평균 적재량 증감률 -100%.','예약안 대기 대비 실제 공회전 비중 110%.'):
        rejected = ask(phrase,complete)
        assert rejected['fields']==complete['fields'] and rejected['result']==complete['result']


def test_diversion_detour_and_power_are_accounted_in_separate_terms():
    start = ask(MOVE,ask(OPEN))
    assert start['pending_recheck']['keys']==['divert_count']
    partial = ask(IDLE,ask(COUNT,start))
    assert work(partial)['net'] is None
    ready = ask(DETAILS,partial)
    results = work(ready)
    assert [(name,round(results[name],3)) for name in
            ('initial','booked','origin_saved','adjacent','destination','detour','shifted','net')]==[
        ('initial',42),('booked',21.6),('origin_saved',20.4),('adjacent',4),('destination',2.4),('detour',.6),('shifted',7),('net',13.4)]
    complete = ask(POWER,ready)
    assert work(complete)['power']==pytest.approx(16)
    assert '전원공급안이 더 큽니다' in complete['result']['summary']
    result = complete['result']
    inputs,formulas,outputs = summary_columns(result,build(result))
    assert any('20.4 − 7 = 13.4 kg' in row.expression for row in formulas)
    assert any('1,000 × 8 ÷ 60 × 120' in row.expression for row in formulas)
    assert '13.4 kg' in [row.expression for row in outputs]
    assert any('120 g/시간' in row.expression for row in inputs)
    assert method_for(result)=='port_truck_queue'
    assert 'P1014J1S.TXT' in exports(result)['html']
    invalid = deepcopy(result)
    invalid['metrics'][-1]['value']=0
    with pytest.raises(ValueError,match='일치하지'):
        validate_result(invalid)
    zone = ask(SPLIT,complete)
    assert zone['fields']['zone']=='부두 밖 원래 대기구간'
    assert work(zone)['net']==pytest.approx(13.4)
    assert '현재 원래 대기구간은 부두 밖' in zone['result']['summary']
    assert zone['pending_recheck']['keys']==['inside_base','inside_book']
    inside = ask('기준 부두 안 실제 공회전 4분, 예약안 부두 안 실제 공회전 3분.',zone)
    assert work(inside)['inside_saved']==pytest.approx(2)
    assert work(inside)['combined_net']==pytest.approx(15.4)


def test_scope_conflicts_leave_previous_conditions_and_cannot_transfer_factors():
    complete = ask(POWER,ask(DETAILS,ask(IDLE,ask(COUNT,ask(OPEN)))))
    for text in ('다른 부두 전환 건수 1,111건.', '예약안 실제 공회전 23분.', '정차·엔진 가동 비중 105%.'):
        bad = ask(text,complete)
        assert bad['result']==complete['result'] and bad['fields']==complete['fields']
    corrected = ask('NOx 말고 PM2.5로 계산해줘.',complete)
    assert corrected['fields']['species']=='PM2.5'
    assert 'idle_factor' not in corrected['fields'] and 'road_factor' not in corrected['fields']
    assert work(corrected)['net'] is None
    clean = ask('다른 부두·인근 도로로 이동·우회 없음.',complete)
    assert work(clean)['shifted']==0
    assert work(clean)['retained']==1_100
    shifted = ask(MOVE,clean)
    assert work(shifted)['net'] is None
    assert shifted['pending_recheck']['keys']==['divert_count']


def test_public_wait_is_a_reference_and_gate_records_no_idle():
    evidence = ask(GATES)
    assert work(evidence)['waits']==[None,None]
    assert not evidence['result']['metrics'] and '시동 기록' in evidence['result']['summary']
    published = ask('BPA 공개 실측 사례를 보여주세요.',evidence)
    assert published['fields']['mode']=='public'
    assert '28.23→23.93' in published['result']['summary']
    assert work(published)['waits']==[None,None]
    chosen = ask(REF,published)
    assert work(chosen)['waits']==[28.23,23.93] and work(chosen)['idle']==[None,None]
    _,value,basis = next(row for row in checklist(chosen,REGIONS) if row[0].key=='book_wait')
    assert value==23.93 and '공개 참고' in basis
    local = ask('예약안 대기시간 18분.',chosen)
    assert work(local)['waits']==[None,18]
    assert work(local)['idle']==[None,None]


def test_live_adapter_requires_confirmation_before_mutation(monkeypatch):
    state = ask(COUNT,ask(OPEN))

    def accept(_prompt,payload,_schema,**_):
        assert all(row['quote'] in payload['question'] for row in payload['source_inputs'])
        return {'input_ids':[row['id'] for row in payload['source_inputs']]}

    monkeypatch.setattr(provider,'request_json',lambda *_a,**_k: {'input_ids':[]})
    rejected = ask(IDLE,state,config=object(),use_llm=True)
    assert rejected['fields']==state['fields'] and rejected['result']==state['result']
    assert rejected['extraction']['interpreter']=='llm_rejected'
    monkeypatch.setattr(provider,'request_json',accept)
    accepted = ask(IDLE,state,config=object(),use_llm=True)
    assert accepted['extraction']['interpreter']=='compatible_llm'
    assert work(accepted)['idle']==[21,10.8]
