import pytest

from clicomap.assistant import provider
from clicomap.assistant.conversation import exports, respond
from clicomap.assistant.conversation_models import validate_result
from clicomap.assistant.structured_retry import checklist
from clicomap.reporting.calculation_record import build


REGIONS=[dict(code='11350',name='서울특별시 노원구'),dict(code='11320',name='서울특별시 도봉구')]
INTRO='서울 노원구입니다. 학교 앞 차량 배출 저감과 교실 환기 개선을 한 사업으로 묶으려 합니다. '
FIRST=INTRO+'어느 사업이 학생이 실제로 마시는 양을 더 줄이는지 비교하려면 무엇이 필요해요?'
TIMING='실외 측정소와 교실 측정기의 시간이 어긋나 있으면 데이터를 어떻게 비교하나요?'
TRACE='실외 배출에서 교실 농도와 학생 노출까지 연결되는 과정을 보여주세요.'
VACATION='방학 관측은 학생 노출 계산에서 빼주세요.'
RULE='실외 농도가 낮은 날에만 창문을 여는 규칙도 같이 넣고 싶어요.'
CONCENTRATIONS='기준 외기 PM2.5 45, 30, 20µg/m³. 차량 저감 후 외기 PM2.5 35, 26, 18µg/m³.'
BUILDING=('구간 길이 60분. 교실 체적 150m³. 초기 교실 PM2.5 20µg/m³. 기존 외기교환율 0.5회/h. '
          '개방 외기교환율 2회/h. 기존 입자 통과율 65%. 개방 입자 통과율 95%. 교실 내부 PM2.5 발생률 250µg/h. '
          '교실 입자 침착률 0.2회/h. 공통 유효 CADR 120m³/h.')
THRESHOLD='개방 기준 PM2.5 25µg/m³ 이하. 판정용 외기 PM2.5 45, 25, 20µg/m³.'
BREATH='만 9세 안정 국내 참고.'
OBSERVED='외기 관측 PM2.5 45, 30, 20µg/m³. 교실 관측 PM2.5 18, 12, 99µg/m³.'


def walk(*questions,state=None,**opts):
    for q in questions:
        state=respond(state,q,{'regions':REGIONS},today='2026-11-23',**opts)
    return state


def result(state):
    r=validate_result(state['result'])
    fields,steps,answers=build(r)
    assert fields and len(steps)==len(answers)
    if r['metrics']:
        assert all(step.expression.endswith(answer.expression) for step,answer in zip(steps,answers,strict=True))
    return r


def test_vacation_follows_scope_and_retains_room_state_and_aligned_analysis():
    state=walk(FIRST,VACATION)
    assert state['route']=='school_exposure' and state['clarification']['field']=='vacation'
    s=walk('방학 구간 2.',CONCENTRATIONS,BUILDING,BREATH,RULE,THRESHOLD,state=state)
    r=result(s)
    work=r['document']['work']
    assert set(work['paths'])=={'baseline','traffic','ventilation','combined'}
    assert work['breath']==pytest.approx(.465)
    joint=work['paths']['combined']
    a,b,c=joint['rows']
    assert [a['occupied'],b['occupied'],c['occupied']]==[True,False,True]
    assert [a['open'],b['open'],c['open']]==[False,True,True]
    assert b['start']==a['end'] and c['start']==b['end']
    assert joint['dose']==pytest.approx((a['mean']+c['mean'])*.465)
    assert [row['value'] for row in r['metrics']]==pytest.approx([.835440,-3.694639,-2.439612],abs=1e-6)
    assert '환기 개선만 흡입량 3.694639µg/인 증가' in r['summary']
    assert '대안별 학생 노출' in exports(r)['html']
    assert next((initial,status) for spec,initial,status in checklist(s,REGIONS) if spec.key=='breath')==(work['breath'],'공개 참고 · 국내 아동 활동별 호흡률')


def test_missing_threshold_and_decision_data_never_reuse_prior_concentrations():
    state=walk(INTRO+RULE,CONCENTRATIONS,BUILDING)
    assert state['clarification']['field']=='threshold' and not result(state)['metrics']
    s=walk('25µg/m³',state=state)
    assert s['clarification']['field']=='trigger'
    s=walk('판정용 외기 PM2.5 45, 25, 20µg/m³.',state=s)
    assert result(s)['document']['work']['open_count']==1
    s=walk('개방 기준 PM2.5 25µg/m³ 이하.',state=s)
    assert result(s)['document']['work']['open_count']==2


def test_timing_keeps_both_shift_directions_and_requires_raw_data_for_subinterval_offset():
    s=walk(INTRO+TIMING,'관측 구간 길이 1시간.',OBSERVED,'교실 센서가 60분 늦어요.')
    r=result(s)
    assert [m['value'] for m in r['metrics']]==[2,25,15]
    assert len(r['tables']['서울 두 학교의 공개 관측 · 2019년 3월'])==2
    s=walk('교실 센서가 60분 빨라요.',state=s)
    assert [m['value'] for m in result(s)['metrics']]==[2,37.5,55.5]
    failed=walk('교실 센서 시각 보정 10분.',state=s)
    assert failed['result']['seal']==s['result']['seal']
    assert '원시각' in failed['messages'][-1]['content']


def test_trace_and_followup_edits_preserve_inputs_and_allow_new_site():
    s=walk(INTRO+TRACE,CONCENTRATIONS,BUILDING,'학생 호흡률 0.6m³/h.')
    r=result(s)
    assert '외기 입자 유입률'==r['metrics'][0]['label']
    assert r['metrics'][2]['value']==pytest.approx(r['metrics'][1]['value']*.6)
    updated=walk('개방 외기교환율을 두 배로 바꿔줘.',state=s)
    assert updated['fields']['open_air']==4 and updated['fields']['base_out']==s['fields']['base_out']
    total=walk('대안 비교로 다시 돌아가주세요.',state=updated)
    assert total['result']['metrics'][0]['label'].endswith('순감소')
    other=walk('서울 도봉구요.',state=total)
    assert other['fields']['region']=='11320' and 'base_out' not in other['fields']


def test_confirmed_literal_changes_and_provider_rejection_are_atomic(monkeypatch):
    seen=[]
    def fake(_prompt,payload,_schema,**_):
        rows=payload['source_inputs']
        assert all(r['quote'] in payload['question'] for r in rows)
        seen.append(rows)
        return {'input_ids':[r['id'] for r in rows]}
    monkeypatch.setattr(provider,'request_json',fake)
    s=walk(FIRST,CONCENTRATIONS,BUILDING,BREATH,use_llm=True,config=object())
    assert s['interpreter']=='compatible_llm' and len(seen)==4
    def rejection(*_,**__):
        raise provider.ProviderError('timeout')
    monkeypatch.setattr(provider,'request_json',rejection)
    out=walk('학생 호흡률 0.7m³/h.',state=s,use_llm=True,config=object())
    assert out['interpreter']=='llm_rejected' and out['fields']==s['fields']
    assert out['result']['seal']==s['result']['seal']


def test_policy_paths_do_not_use_unrelated_or_conflicting_attendance_inputs():
    s=walk(FIRST,CONCENTRATIONS,BUILDING,BREATH,'방학 구간 2.')
    invalid=walk('재실 구간 2, 3.',state=s)
    assert invalid['result']['seal']==s['result']['seal']
    assert '재실과 방학 양쪽' in invalid['messages'][-1]['content']
    unrelated=walk('내일 점심 메뉴 추천해줘.',state=s)
    assert unrelated['fields']==s['fields']
    assert unrelated['result']['seal']==s['result']['seal']
