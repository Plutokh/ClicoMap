from copy import deepcopy
import pytest

from pathway_support import request,policy
from clicomap.assistant.pathway_edits import edit_request
from clicomap.assistant.pathway_conversation import calculate,try_respond


def plan():
    r=request()
    r['policies']=[policy(id='boiler',name='보일러'),policy(id='bus',name='버스',pool='second')]
    return r


def _calculated(contract):
    return calculate(dict(messages=[],fields={},revision=0,result=None,history=[],question='합성 검토'),contract)


def test_short_total_budget_followups_inherit_a_single_funding_slot():
    from clicomap.assistant.conversation import respond

    raw=plan()
    raw['budget_krw']=[300_000_000]+[0]*23
    original=_calculated(raw)
    adjusted=respond(original,'예산만 1억으로 바꿔줘.',{'regions': []})
    assert adjusted['result']['document']['request']['budget_krw']==[100_000_000]+[0]*23
    second=respond(adjusted,'그럼 2억으로 해줘.',{'regions': []})
    assert second['result']['document']['request']['budget_krw']==[200_000_000]+[0]*23
    assert second['fields']['pathway_request']['policies']==raw['policies']
    assert second['messages'][-2]['content']=='그럼 2억으로 해줘.'


def test_budget_with_multiple_allocations_only_asks_which_year_or_month():
    from clicomap.assistant.conversation import respond

    old=_calculated(plan())
    next_state=respond(old,'예산만 1억원으로 바꿔줘.',{'regions': []})
    assert '연차나 월' in next_state['clarification']['prompt']
    assert next_state['result']==old['result'] and next_state['fields']['pathway_request']==old['fields']['pathway_request']
    explained=respond(next_state,'아까 쓴 단가 근거가 뭐야?',{'regions': []})
    assert explained['result']==old['result'] and explained['clarification']==next_state['clarification']
    assert '합성 단가' in explained['messages'][-1]['content']
    fixed=respond(explained,'둘째 해로 해줘.',{'regions': []})
    assert fixed['fields']['pathway_request']['budget_krw'][0]==100_000
    assert fixed['fields']['pathway_request']['budget_krw'][12]==100_000_000


def test_total_budget_needs_allocation_that_adds_up_or_an_explicit_cancel():
    from clicomap.assistant.conversation import respond

    data={'regions': []}
    old=_calculated(plan())
    total=respond(old,'총 사업비 예산 2억원으로 바꿔줘.',data)
    assert '전체 예산을 200,000,000원' in total['clarification']['prompt']
    wrong=respond(total,'첫해 예산은 1억원; 둘째 해 예산은 5천만원',data)
    assert '150,000,000원' in wrong['clarification']['prompt'] and wrong['result']==old['result']
    fixed=respond(wrong,'첫해 예산은 1억원; 둘째 해 예산은 1억원',data)
    assert sum(fixed['fields']['pathway_request']['budget_krw'])==200_000_000
    cancelled=respond(wrong,'변경 취소',data)
    assert cancelled['result']==old['result'] and cancelled['clarification'] is None


def test_same_policy_is_inherited_after_a_named_property_change():
    from clicomap.assistant.conversation import respond

    data={'regions': []}
    initial=_calculated(plan())
    pending=respond(initial,'그 시설 수명 8년으로 바꿔줘.',data)
    assert len(pending['clarification']['choices'])==2
    assert pending['result']==initial['result']
    selected=respond(pending,'보일러',data)
    changed=respond(selected,'그 시설 준비기간은 3개월로 바꿔줘.',data)
    selected, other=changed['fields']['pathway_request']['policies']
    assert selected['life_months']==96 and selected['lead_months']==3
    assert other==initial['fields']['pathway_request']['policies'][1]
    assert changed['fields']['pathway_request']['months']==24


def test_disjoint_install_months_and_running_cohorts_stay_distinct():
    original=plan()
    changed,_=edit_request(original,'매년 1·3·5월만 보일러 설치')
    assert changed['policies'][0]['capacity']==[5 if i%12 in [0,2,4] else 0 for i in range(24)]
    assert changed['policies'][0]['duty']==[1.]*24
    assert changed['policies'][1]==original['policies'][1]
    assert original==plan()


def test_relative_support_months_from_chat_keep_the_planned_operation(monkeypatch):
    from clicomap.assistant import provider
    from clicomap.assistant.conversation import respond
    from clicomap.assistant.grounded_reply import applied_ai_inputs
    from clicomap.assistant.pathway_intake import apply
    from clicomap.reporting.calculation_record import build

    def choose(_instructions,payload,_schema,**options):
        assert all(item['quote'] in payload['question'] for item in payload['source_inputs'])
        return {'input_ids':[item['id'] for item in payload['source_inputs']]}

    monkeypatch.setattr(provider,'request_json',choose)
    resources={'regions':[dict(name='서울특별시 금천구',code='11545')]}
    state=respond(None,'서울 금천구에서 3년 중 첫해 10월과 마지막 해 1~2월만 지원하고 그 사이에 멈추는 계획을 평가해 주세요.',
                  resources,today='2026-12-02',use_llm=True,config=object())
    assert state['route']=='pathway' and applied_ai_inputs(state)==1
    state=respond(state,'중간에 중단해도 앞서 바꾼 시설은 계속 운영돼요.',resources,today='2026-12-02',use_llm=True,config=object())
    draft=state['fields']['pathway_draft']
    assert draft['support_keeps_operation'] is True and applied_ai_inputs(state)==1
    assert '계획 시작 연·월' in state['clarification']['prompt']
    assert '1년차 10월 · 마지막 해 1~2월' in state['messages'][-1]['content']
    installation=policy(36,existing=[dict(quantity=1,age_months=1,activity_used=0.)])
    contract=request(36,policies=[installation])
    governed=apply(contract,draft)
    assert governed['policies'][0]['duty']==installation['duty']
    assert [t for t,cap in enumerate(governed['policies'][0]['capacity']) if cap]==[9,24,25]
    result=calculate(state,governed)['result']
    rows=result['document']['monthly']
    assert rows[10]['new_units']['facility']==0 and rows[10]['operation_krw']>0
    assert [row['월'] for row in result['tables']['신규 지원 가능 월과 기존 가동'] if row['신규지원']=='가능']==[
        '2027-10','2029-01','2029-02']
    columns=build(result)
    assert '2027-10, 2029-01, 2029-02' in columns[0][0].expression
    assert '33개월 × 0' in columns[1][0].expression and '0 대·개소' in columns[2][0].expression


def test_support_window_edits_keep_frozen_orders_and_each_months_original_ceiling():
    from clicomap.planning.pathway_service import validate_request

    facility=policy(36,capacity=[2]+[4]*8+[7]+[3]*26,orders=[1]+[None]*35)
    initial=request(36,policies=[facility],frozen_months=1)
    first,_=edit_request(initial,'첫해 10월과 마지막 해 1~2월만 신규 지원')
    assert first['policies'][0]['orders'][0]==1 and first['policies'][0]['capacity'][0]==2
    assert first['policies'][0]['capacity'][9]==7 and first['policies'][0]['capacity'][11]==0
    changed,_=edit_request(first,'첫해 12월과 마지막 해 1~2월만 신규 지원')
    assert changed['policies'][0]['capacity'][9]==0 and changed['policies'][0]['capacity'][11]==3
    assert changed['policies'][0]['duty']==facility['duty']
    changed['policies'][0]['capacity'][9]=1
    with pytest.raises(ValueError,match='신규 지원이 닫힌 월'):
        validate_request(changed)


def test_preparation_month_is_not_treated_as_a_support_window():
    from clicomap.assistant.pathway_order_windows import proposals

    text='첫해 8월에는 공고합니다. 첫해 10월과 마지막 해 1~2월만 신규 지원합니다.'
    assert proposals(text)[0]['value']['periods']==[
        {'year':1,'first':10,'last':10}, {'year':'last','first':1,'last':2}]


def test_support_year_is_counted_from_the_plan_start_month():
    initial=request(36,start='2027-04',policies=[policy(36)])
    changed,_=edit_request(initial,'첫해 10월과 마지막 해 1~2월만 신규 지원')
    assert changed['provenance']['support_windows']['facility']['months']==['2027-10','2030-01','2030-02']
    with pytest.raises(ValueError,match='평가 연차 경계'):
        edit_request(initial,'첫해 3~5월만 지원')


def test_independent_policy_support_and_operation_edits_reach_calculation(monkeypatch):
    from clicomap.assistant import provider
    from clicomap.assistant.conversation import respond
    from clicomap.assistant.conversation_state import calculation_source
    from clicomap.assistant.grounded_reply import applied_ai_inputs
    from clicomap.reporting.calculation_record import build

    payloads=[]
    def confirm(_prompt,payload,_schema,**_options):
        payloads.append(payload)
        return {'input_ids':[row['id'] for row in payload['source_inputs']]}
    monkeypatch.setattr(provider,'request_json',confirm)
    options=dict(use_llm=True,config=object(),today='2026-12-02')
    original=plan()
    original['policies'][1]['existing']=[dict(quantity=2,age_months=3,activity_used=0.)]
    base=_calculated(original)
    opening=respond(base,'보일러는 첫해 10월만 신규 지원; 버스는 둘째 해 4월만 신규 지원',{},**options)
    assert applied_ai_inputs(opening)==2 and len(payloads)==1
    confirmed=calculation_source(opening)['confirmed_inputs']
    assert [(row['label'],row['value']) for row in confirmed]==[('보일러 신규 지원 가능 월','2027-10'),('버스 신규 지원 가능 월','2028-04')]
    assert all(row['quote'] in payloads[0]['question'] for row in confirmed)
    question='보일러는 첫해 12월만 신규 지원하고, 앞서 설치한 버스는 계속 가동해줘.'
    changed=respond(opening,question,{},**options)
    saved=changed['result']['document']
    windows=saved['request']['provenance']['support_windows']
    assert windows['boiler']['months']==['2027-12'] and not windows['boiler']['keeps_operation']
    assert windows['bus']['months']==['2028-04'] and windows['bus']['keeps_operation']
    assert saved['request']['policies'][1]['duty']==original['policies'][1]['duty']
    assert saved['monthly'][0]['new_units']=={'boiler':0,'bus':0} and saved['monthly'][0]['operation_krw']==200.
    confirmed=calculation_source(changed)['confirmed_inputs']
    assert {(row['label'],row['value']) for row in confirmed}=={
        ('보일러 신규 지원 가능 월','2027-12'),('버스 신규 지원 가능 월','2028-04'),('버스 기존 준공 시설 가동 유지',True)}
    assert len(payloads)==2 and applied_ai_inputs(changed)==2
    assert next(row for row in confirmed if row['value']=='2028-04')['source_revision']==opening['revision']
    inputs, equations, outputs=build(changed['result'])
    assert '2027-12' in inputs[0].expression and '2028-04' in inputs[1].expression
    assert any(row.label=='버스 2027-01 준공 시설 가동' and '기존 2 + 계획 중 준공 0' in row.expression for row in equations)
    assert any(row.label=='버스 2027-01 준공 시설 가동' and '신규 발주 0대·개소 · 계획 가동률 100%'==row.expression for row in outputs)


def test_unspecified_operation_scope_asks_only_for_a_policy_and_records_the_answer(monkeypatch):
    from clicomap.assistant import provider
    from clicomap.assistant.conversation import respond
    from clicomap.assistant.conversation_state import calculation_source

    initial,_=edit_request(plan(),'보일러는 첫해 10월만 신규 지원; 버스는 둘째 해 4월만 신규 지원')
    monkeypatch.setattr(provider,'request_json',lambda _p,b,_s,**_k:{'input_ids':[row['id'] for row in b['source_inputs']]})
    options=dict(use_llm=True,config=object(),today='2026-12-02')
    wording='이미 설치한 시설은 그대로 가동해줘.'
    pending=respond(_calculated(initial),wording,{},**options)
    assert pending['clarification']['choices']==['보일러','버스']
    assert not pending['result'] and pending['fields']['pathway_request']==initial
    done=respond(pending,'보일러',{},**options)
    windows=done['result']['document']['request']['provenance']['support_windows']
    assert windows['boiler']['keeps_operation'] and not windows['bus']['keeps_operation']
    confirmed,=calculation_source(done)['confirmed_inputs']
    assert confirmed['quote']==wording and confirmed['scope_quote']=='보일러'


def test_conflicting_windows_or_requested_shutdown_do_not_overwrite_the_plan():
    initial,_=edit_request(plan(),'보일러는 첫해 10월만 신규 지원')
    with pytest.raises(ValueError,match='최종 적용할 월'):
        edit_request(initial,'보일러는 첫해 11월만 신규 지원; 보일러는 첫해 12월만 신규 지원')
    with pytest.raises(ValueError,match='가동률을 0%로 둘 기간'):
        edit_request(initial,'보일러는 첫해 11월만 신규 지원하고, 앞서 설치한 보일러는 운영 중단')
    assert initial['provenance']['support_windows']['boiler']['months']==['2027-10']


def test_policy_specific_operations_and_original_snapshots():
    r=plan()
    changed,_=edit_request(r,'2027년 3월부터 2027년 5월까지 보일러 가동률 50%; 2028년 1월 버스 설치 상한 2대')
    assert changed['policies'][0]['duty'][2:5]==[.5]*3
    assert changed['policies'][1]['capacity'][12]==2
    assert changed['policies'][1]['capacity'][:12]==[5]*12
    short,_=edit_request(r,'2027년 3월부터 5월까지 보일러 가동률 50%')
    assert short['policies'][0]['duty'][2:5]==[.5]*3


def test_annual_budget_and_preparation_changes_in_natural_sentences_are_atomic():
    r=plan();r['budget_krw']=[100_000_000]+[0]*11+[200_000_000]+[0]*11
    original=deepcopy(r)
    out,notes=edit_request(r,'2년차 예산은 1억원으로 줄여줘. 보일러 설치 준비기간도 3개월로 바꿔줘.')
    assert sum(out['budget_krw'][:12])==100_000_000 and sum(out['budget_krw'][12:])==100_000_000
    assert out['policies'][0]['lead_months']==3 and out['policies'][1]==r['policies'][1]
    assert len(notes)==2 and r==original
    with pytest.raises(ValueError):edit_request(r,'2년차 예산은 1억원, 보일러 설치 준비기간은 999개월')
    with pytest.raises(ValueError,match='나눠'):edit_request(r,'2년차 예산은1억원 참여율50%')
    with pytest.raises(ValueError):edit_request(r,'2년차 예산은 마이너스1억원')
    assert r==original


def test_annual_budget_preserves_existing_monthly_allocation_and_frozen_past():
    r=plan();r['budget_krw'][13]=100
    with pytest.raises(ValueError,match='월별 예산'):edit_request(r,'2년차 예산은1억원')
    r['budget_krw']=[100_000_000]+[0]*11+[200_000_000]+[0]*11;r['frozen_months']=1
    with pytest.raises(ValueError,match='확정된'):edit_request(r,'첫해 예산은1억원')


@pytest.mark.parametrize('text',['3월 보일러 설치 중단','2029년 1월 보일러 설치 중단','2027년 3월 가동률 50%',
    '매년 1·3월 예산 1억원','2027년 3월 보일러 가동률 120%','2027년 3월 예산 -1억원','2027년 3월 보일러 가동률 -5%'])
def test_ambiguity_never_mutates_current_plan(text):
    original=plan();before=deepcopy(original)
    with pytest.raises(ValueError):edit_request(original,text)
    assert original==before


def test_conversation_reconfirmation_and_history():
    from municipal_support import context
    r=plan()
    state=dict(messages=[],fields={},revision=0,result=None,history=[],question='합성 시험')
    state=calculate(state,r,context())
    old=deepcopy(state['result'])
    s=try_respond(state,'3월 보일러 설치 중단',{},today='2026-11-03')
    assert not s['result'] and '어느 해' in s['clarification']['prompt']
    assert s['fields']['pathway_request']==r
    s=try_respond(s,'매년',{},today='2026-11-03')
    assert s['result'] and s['result']['document']['request']['policies'][0]['capacity'][2]==0
    assert s['result']['observation_context']==old['observation_context']
    assert state['result']==old


def test_confirmed_past_cannot_be_edited():
    r=plan();r['frozen_months']=2
    with pytest.raises(ValueError,match='확정된'):
        edit_request(r,'2027년 1월 예산 1억원')


def test_explicit_quantity_is_fixed_order_not_a_capacity_ceiling():
    r=plan()
    changed,_=edit_request(r,'2027년 1월 보일러 2대 설치; 2027년 2월 버스 1대 설치')
    assert changed['policies'][0]['orders'][0]==2
    assert changed['policies'][1]['orders'][1]==1
    assert changed['policies'][0]['capacity']==r['policies'][0]['capacity']


def test_llm_quotes_must_cover_all_changes_and_keep_order(monkeypatch):
    from clicomap.assistant import provider
    from clicomap.assistant.pathway_edits import llm_clauses
    text='2027년 3월 보일러 가동률 50% 하고 2027년 4월 버스 참여율 80%'
    q=['2027년 3월 보일러 가동률 50%','2027년 4월 버스 참여율 80%']
    monkeypatch.setattr(provider,'request_json',lambda *a,**kw:{'quotes':q})
    assert llm_clauses(text,plan(),object())==';'.join(q)
    for bad in ([q[0]],[q[1],q[0]],[q[0],q[0]],[q[0],'2027년 4월 버스 참여율 100%']):
        monkeypatch.setattr(provider,'request_json',lambda *a,**kw:{'quotes':bad})
        with pytest.raises(ValueError):llm_clauses(text,plan(),object())


def test_conflicting_budget_reasks_then_accepts_one_explicit_amount():
    from clicomap.assistant.conversation import respond
    r={'regions':[{'code':'11680','name':'서울 강남구'}]}
    s=respond(None,'서울 강남구에서 2027년부터 1년간 보일러 지원을 첫해 1억원, 첫해 2억원으로 단계적으로 검토해줘',r)
    assert '두 금액' in s['clarification']['prompt'] and not s['clarification']['choices']
    s=respond(s,'첫해 예산은 2억원',r)
    assert s['clarification']['choices']==['공개 참고 근거로 계획 만들기']


def test_missing_public_sources_is_a_clarification():
    from clicomap.assistant.conversation import respond
    r={'regions':[{'code':'11680','name':'서울 강남구'}]}
    s=respond(None,'서울 강남구에서 2027년부터 1년간 첫해 1억원으로 보일러 지원을 단계적으로 검토해줘',r)
    s=respond(s,'공개 참고 근거로 계획 만들기',r)
    assert not s['result'] and '자료' in s['clarification']['prompt']


def test_every_three_months_has_explicit_origin_and_fixed_quantity():
    changed,_=edit_request(plan(),'2027년 2월부터 매 3개월마다 보일러 2대 설치')
    expected=[None]+[0]*23
    for index in range(1,24,3):expected[index]=2
    assert changed['policies'][0]['orders']==expected
    with pytest.raises(ValueError,match='시작'):
        edit_request(plan(),'매 3개월마다 보일러 2대 설치')


def test_unsplit_conditions_never_apply_only_first_value(monkeypatch):
    from clicomap.assistant import provider
    from clicomap.assistant.pathway_edits import try_edit
    text='2027년 3월 보일러 가동률 50% 하고 2027년 4월 버스 참여율 80%'
    with pytest.raises(ValueError,match='여러 변경'):
        edit_request(plan(),text)
    state=calculate(dict(messages=[],fields={},revision=0,result=None,history=[],question='합성 시험'),plan())
    monkeypatch.setattr(provider,'request_json',lambda *a,**kw:{'quotes':text.split(' 하고 ')})
    done=try_edit(state,text,use_llm=True,config=object())
    req=done['result']['document']['request']
    assert req['policies'][0]['duty'][2]==.5
    assert req['policies'][1]['participation'][3]==.8
    monkeypatch.setattr(provider,'request_json',lambda *a,**kw:pytest.fail('명확한 재확인에는 AI 호출 불필요'))
    assert try_edit(state,'3월 보일러 가동률 50%',use_llm=True,config=object())['clarification']
    assert try_edit(state,'평가기간 3년',use_llm=True,config=object())['clarification']['choices']


def test_month_range_is_not_just_the_last_month_and_uncertain_values_are_not_collapsed():
    r=plan()
    changed,_=edit_request(r,'매년 3~5월 보일러 가동률 50%')
    assert changed['policies'][0]['duty']==[.5 if i%12 in [2,3,4] else 1. for i in range(24)]
    for text in ['매년 11~2월 보일러 설치 중단','2027년 3월 보일러 참여율 50~80%',
                 '보일러 효과 지연 3~6개월','보일러 효과 지연 최소 6개월',
                 '2027년 3월 예산 100만~200만원','2027년 3월 보일러 2~5대 설치']:
        with pytest.raises(ValueError):edit_request(r,text)
