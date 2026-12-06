import pytest

from clicomap.assistant import provider
from clicomap.assistant.conversation import exports, respond
from clicomap.assistant.conversation_models import validate_result
from clicomap.assistant.structured_retry import checklist, to_question
from clicomap.planning.boiler_rollout import assess
from clicomap.reporting.calculation_record import build as record_for
from clicomap.reporting.model_implementation import method_for
from clicomap.reporting.boiler_rollout import summary_columns


REGIONS = [{'code':'30110','name':'대전광역시 동구'}, {'code':'30200','name':'대전광역시 유성구'}]
SEOUL = {'code':'11380','name':'서울특별시 은평구'}
INTRO = '대전 동구입니다. 저소득층 노후 보일러 지원 180가구 중 신청이 늦는 곳이 많습니다. '
CAP = INTRO+'예산 1억2천만원으로 대당 60만원을 지급하면 시비 한도와 실제 지원 가능 가구가 각각 얼마인가요?'
STAGE = INTRO+'지원 대상, 신청자, 실제 설치 가구를 어떻게 확인하고 결과에 표시하나요?'
CAP_ONLY = '설치는 실제 완료한 가구만 세주세요.'
APPLICATION = INTRO+'신청이 65%만 들어오고 자부담을 줄이면 지원 물량이 얼마나 달라져요?'
COST = INTRO+'가스 사용량이 없는 상태에서 비용만 먼저 비교할 수 있나요?'
ACTUAL = '기준일 2025-12-31. 실제 신청 117가구, 적격 확인 110가구, 실제 설치 완료 96가구, 보조금 지급 완료 90가구.'
PUBLIC = '2025년 공개 지급 실적도 보여줘.'
REFERENCES = '2025년 동구 결산상 사업 예산 적용. 2025년 대전시 공고 단가 적용.'
SUWON = '경기 수원시입니다. 보일러 지원 공고는 400가구에 냈지만 실신청은 더 적을 수 있습니다. 신청률 50%, 70%, 90%일 때 예상 지원대수와 공공 지출을 보여주세요.'


def walk(*turns,state=None,**options):
    for turn in turns:
        state = respond(state,turn,{'regions':[*REGIONS,SEOUL,{'code':'41111','name':'경기도 수원시장안구'}]},today='2026-11-22',**options)
    return state


def work(state):
    return state['result']['document']['work']


def checks(state, expressions):
    result = validate_result(state['result'])
    assert method_for(result)=='boiler_rollout'
    inputs,steps,values = record_for(result)
    assert inputs and steps and len(steps)==len(values)
    assert all(s in [item.expression for item in steps] for s in expressions)
    return result


def test_budget_role_confirm_then_keep_planning_and_actual_separate():
    pending = walk(CAP,CAP_ONLY)
    assert pending['fields']['rollout_target']==180 and pending['result'] is None
    assert '검수 기록' in pending['clarification']['prompt']
    result = walk('시비 한도입니다.','시비 부담액입니다.',state=pending)
    checks(result,['⌊120,000,000 ÷ 600,000⌋ = 200 가구','min(200, 180) = 180 가구'])
    assert work(result)['counts']=={}
    actual = walk(ACTUAL,state=result)
    checks(actual,['집계 원장 96 = 96 가구'])
    assert work(actual)['upper']==110
    assert work(actual)['counts']==dict(applied=117,eligible=110,installed=96,paid=90)
    assert actual['result']['metrics'][0]['value']==96
    next_month = walk('집계 기준일 2026-01-31.',state=actual)
    assert work(next_month)['counts']=={} and work(next_month)['upper']==180


def test_total_budget_waits_for_unit_role_and_keeps_city_unknown():
    pending = walk(CAP,'전체 예산입니다.')
    assert pending['fields']['public_budget_krw']==120_000_000 and pending['result'] is None
    result = walk('전체 공공지원금입니다.',state=pending)
    assert work(result)['caps']=={'public':200}
    assert '별도 시비 한도' in result['clarification']['prompt']
    limited = walk('시비 한도 3000만원.',state=result)
    assert work(limited)['upper'] is None
    assert '가구당 시비 부담액' in limited['clarification']['prompt']
    assert work(walk('가구당 시비 부담액 24만원.',state=limited))['upper']==125


def test_copay_response_is_explicit_and_payer_changes_budget_tradeoff():
    waiting = walk(APPLICATION,'전체 공공지원 예산 9천만원, 가구당 전체 공공지원금 60만원.')
    assert work(waiting)['projected']==work(waiting)['upper']==117
    assert work(waiting)['projected_after'] is None
    assert '신청률은 얼마나' in waiting['clarification']['prompt']
    scenario = walk('90%요.','기존 자부담 30만원에서 20만원으로 줄일게요.',state=waiting)
    assert work(scenario)['projected_after']==162 and work(scenario)['alternative'] is None
    assert '시비 추가지원인가요' in scenario['clarification']['prompt']
    funded = walk('시비 추가지원입니다.',state=scenario)
    discounted = walk('설치업체 할인입니다.',state=scenario)
    assert work(funded)['alternative']==128
    assert work(discounted)['alternative']==150
    checks(discounted,['min(150, 180, 162) = 150 가구','150 − 117 = 33 가구'])


def test_official_records_are_year_and_stage_specific_and_fill_selected_sources():
    state = walk(STAGE,PUBLIC)
    result = checks(state,['114,600,000 ÷ 120,000,000 × 100 = 95.5 %'])
    assert '191대 지원, 114,600,000원 집행' in result['summary']
    assert '지원 대상 가구' not in {row['label'] for row in result['inputs']}
    assert work(state)['counts']=={} and work(state)['upper'] is None
    assert '성과보고서' in exports(result)['html']
    earlier = walk('2024년 공개 지급 실적을 보여줘.',state=state)
    assert earlier['result']==state['result'] and '2025년' in earlier['clarification']['prompt']
    selected = walk(REFERENCES,state=walk(APPLICATION))
    assert work(selected)['caps']=={'public':200}
    assert work(selected)['upper']==117
    evidence = {f.key:(value,mark) for f,value,mark in checklist(selected,REGIONS)}
    assert evidence['public_budget_krw'][0]==120_000_000 and '공개' in evidence['public_budget_krw'][1]
    assert evidence['total_unit_krw'][0]==600_000 and '공개' in evidence['total_unit_krw'][1]


def test_cost_only_uses_limit_and_matches_checklist_without_gas_inputs():
    state = walk(COST)
    assert '가스 사용량 없이' in state['clarification']['prompt']
    edit = to_question(checklist(state,REGIONS),dict(install_price=880_000,public_rate_cap='적용'))
    updated = walk(edit,state=state)
    checks(updated,['880,000 − 600,000 = 280,000 원'])
    below_limit = walk('가구당 설치비 55만원.',state=updated)
    assert work(below_limit)['total_unit']==550_000 and work(below_limit)['base_copay']==0
    applied = {item['label']:item for item in below_limit['result']['inputs']}
    assert applied['공고상 대당 최대 지원액']['value']==600_000
    assert applied['가구당 전체 공공지원금']['value']==550_000
    assert '중 작은 값' in applied['가구당 전체 공공지원금']['basis']


def test_actual_waits_for_date_accepts_zero_and_rejects_inconsistent_counts():
    state = walk(STAGE,'0가구요.')
    assert work(state)['counts']=={} and '기준일' in state['clarification']['prompt']
    dated = walk('기준일 2025-11-30.',state=state)
    assert work(dated)['counts']=={'installed':0}
    assert not dated['clarification']
    invalid = walk('실제 지급 1가구.',state=dated)
    assert invalid['fields']==dated['fields'] and '설치 완료 ≥ 지급' in invalid['clarification']['prompt']
    with pytest.raises(ValueError,match='공공지원금'):
        assess({'city_unit_krw':800_000,'total_unit_krw':600_000})


def test_groq_contract_clarifier_uses_exact_grounding_and_failure_keeps_result(monkeypatch):
    state = walk(APPLICATION)

    def reject(prompt,payload,schema,**kwargs):
        assert payload['source_inputs'][0]['key']=='after_share'
        assert payload['source_inputs'][0]['quote'] in payload['question']
        raise provider.ProviderError('output_format')

    monkeypatch.setattr(provider,'request_json',reject)
    rejected = walk('80%요.',state=state,use_llm=True,config=object())
    assert rejected['extraction']['interpreter']=='llm_rejected'
    assert rejected['result']==state['result'] and rejected['fields']==state['fields']


def test_multiple_explicit_application_rates_keep_each_row_and_city_unit_ambiguity():
    state = walk(SUWON)
    assert [case['requests'] for case in work(state)['cases']]==[200,280,360]
    pending = walk('가구당 60만원이고 시비 한도는 1억5천만원입니다.',state=state)
    assert '시비 부담액인가요' in pending['clarification']['prompt']
    assert work(pending)['missing_money']==['city_unit_krw']
    result = walk('시비 부담액입니다.',state=pending)
    assert [case['upper'] for case in work(result)['cases']]==[200,250,250]
    assert [case['city_spend'] for case in work(result)['cases']]==[120_000_000,150_000_000,150_000_000]
    assert all(case['public_spend'] is None for case in work(result)['cases'])
    checks(result,['min(⌊400 × 90%⌋, 250) = 250 가구'])
    complete = walk('가구당 전체 공공지원금 80만원.',state=result)
    assert '전체 공공지원액은 50%일 때 160,000,000원' in complete['result']['summary']
    assert [case['public_spend'] for case in work(complete)['cases']]==[160_000_000,200_000_000,200_000_000]
    edit = to_question(checklist(result,REGIONS),dict(application_cases='25%, 80%'))
    assert [case['upper'] for case in work(walk(edit,state=result))['cases']]==[100,250]


def test_effect_question_carries_cohort_into_enrollment_and_grounded_funding_edits(monkeypatch):
    from clicomap.assistant.grounded_reply import applied_ai_inputs

    effect = walk('서울 은평구에서 저소득층 600가구의 오래된 보일러를 바꾸면 연료비와 질소산화물이 얼마나 줄까요?')
    assert effect['route']=='portfolio' and effect['result'] is None

    def confirm(_,payload,__,**kwargs):
        assert all(item['quote'] in payload['question'] for item in payload['source_inputs'])
        return {'input_ids':[item['id'] for item in payload['source_inputs']]}

    monkeypatch.setattr(provider,'request_json',confirm)
    options = dict(use_llm=True,config=object())
    waiting = walk('가구당 지원은 60만원이고 신청률이 70%일 때를 먼저 보고 싶어요.',state=effect,**options)
    assert (waiting['fields']['region'],waiting['fields']['target'])==(SEOUL['code'],600)
    assert waiting['fields']['effect_interest']=='연료비·NOx' and applied_ai_inputs(waiting)==2
    assert work(waiting)['counts']=={} and work(waiting)['upper'] is None
    assert [m['value'] for m in waiting['result']['metrics']]==[420]
    assert waiting['clarification']['choices']==['시비 부담액입니다.','전체 공공지원금입니다.']

    complete = walk('전체 공공지원금이에요.',state=waiting,**options)
    assert not complete['clarification'] and applied_ai_inputs(complete)==1
    result = checks(complete,['⌊600 × 70%⌋ = 420 가구','420 × 600,000 = 252,000,000 원'])
    assert '설치 완료 집계와 별도' in result['summary']
    applied,equations,outputs = summary_columns(result,record_for(result))
    assert [v.label for v in equations]==[v.label for v in applied]==[v.label for v in outputs]
    assert applied[1].expression=='예상 신청 420가구 · 가구당 600,000원'
    assert outputs[1].expression=='252,000,000 원'

    limited = walk('전체 공공지원 예산 1억8천만원으로 제한할게요.',state=complete,**options)
    assert work(limited)['upper']==300 and work(limited)['counts']=={}
    changed = walk('신청률은 70%가 아니라 55%로 바꿔줘.',state=limited,**options)
    assert (work(changed)['projected'],work(changed)['upper'])==(330,300)
    assert changed['fields']['total_unit_krw']==600_000 and applied_ai_inputs(changed)==1
    rejected = walk('신청률은 55%가 아니에요.',state=changed,**options)
    assert rejected['result']==changed['result'] and '0~100%' in rejected['clarification']['prompt']


def test_policy_handoff_requires_a_budget_role_and_excludes_whole_project_cost():
    state = walk('서울 은평구 저소득층 600가구의 노후 보일러를 바꿀 때 예산 1억8천만원으로 NOx가 얼마나 줄까요?',
                 '가구당 전체 공공지원금 60만원, 신청률 70%.')
    assert state['fields']['target']==600 and state['fields']['unclear_budget']==180_000_000
    assert work(state)['upper'] is None and '앞서 입력한 예산' in state['clarification']['prompt']
    capped = walk('전체 공공지원 예산입니다.',state=state)
    assert work(capped)['upper']==300 and 'unclear_budget' not in capped['fields']
    project = walk('전체 사업비 한도입니다.',state=state)
    assert work(project)['upper'] is None and project['fields']['prior_project_budget_krw']==180_000_000
    assert any(row['label']=='전체 사업비 한도' and row['value']==180_000_000 for row in project['result']['inputs'])


def test_effect_uses_installed_cohort_and_real_calendar_window(monkeypatch):
    from portfolio_support import resources
    from clicomap.planning.boiler_rollout_effects import REFERENCE_CHOICE

    material = resources()
    material['regions'].append(SEOUL)

    def confirm(_,payload,__,**kwargs):
        assert all(item['quote'] in payload['question'] for item in payload['source_inputs'])
        return {'input_ids':[item['id'] for item in payload['source_inputs']]}

    def ask(state,text,*,ai=False):
        return respond(state,text,material,today='2026-11-22',use_llm=ai,config=object() if ai else None)

    state = ask(None,'서울 은평구에서 저소득층 600가구의 오래된 보일러를 바꾸면 연료비와 질소산화물이 얼마나 줄까요?')
    monkeypatch.setattr(provider,'request_json',confirm)
    state = ask(state,'신청률 70%, 가구당 전체 공공지원금 60만원.',ai=True)
    assert work(state)['projected']==420 and 'effect' not in state['result']['document']
    held = ask(state,'설치 300대를 가정하고 NOx를 계산해줘. 시작은 11월, 끝은 다음 해 2월.',ai=True)
    assert held['result']==state['result'] and held['fields']==state['fields']
    assert held['pending_recheck']['keys']==['effect_start_year'] and '11월' in held['clarification']['prompt']
    with_year = ask(held,'2027년이에요.',ai=True)
    assert with_year['extraction']['interpreter']=='compatible_llm'
    assert with_year['fields']['effect_start']=='2027-11-01' and with_year['fields']['effect_end']=='2028-02-29'
    assert with_year['fields']['effect_units']==300
    state = ask(state,'설치 300대를 가정하고 2027년 1월부터 12개월 동안의 NOx와 연료비를 계산해줘.',ai=True)
    assert state['clarification']['choices']==[REFERENCE_CHOICE]
    assert state['fields']['effect_units']==300 and 'effect' not in state['result']['document']
    gas = ask(state,REFERENCE_CHOICE,ai=True)
    assert '변동단가' in gas['clarification']['prompt']
    assert gas['result']['document']['effect']['gas_reduction']==pytest.approx(300_000*(1-.8/.923))
    done = ask(gas,'가스 변동단가 1,000원/m³.',ai=True)
    result = validate_result(done['result'])
    effect = result['document']['effect']
    assert effect['units']==300 and effect['mass']['NOx']['reduction_kg']==pytest.approx(179.8147345612)
    assert effect['mass']['PM2.5']['reduction_kg'] < 0
    assert result['metrics'][1]['value']==39_978_332
    inp,step,out = summary_columns(result,record_for(result))
    assert [x.label for x in inp]==[x.label for x in step]==[x.label for x in out]
    assert '300,000 × 0.81' in step[0].expression and out[1].expression=='39,978,332 원'
    corrected = ask(done,'신청률은 70%가 아니라 55%로 바꿔줘.',ai=True)
    assert corrected['result']['metrics'][0]['value']==330
    assert corrected['result']['document']['effect']==effect
    changed = ask(corrected,'효과는 6개월로 다시 계산해줘.',ai=True)
    assert validate_result(changed['result'])['document']['effect']['end']=='2027-06-30'
    assert changed['result']['document']['effect']['mass']['NOx']['reduction_kg']==pytest.approx(121.48049365)
    assert changed['result']['metrics'][1]['value']==27_008_840
    edited = to_question(checklist(changed,[SEOUL]),{'effect_price':800})
    assert ask(changed,edited,ai=True)['result']['metrics'][1]['value']==21_607_072
    winter = ask(changed,'시작은 11월, 끝은 다음 해 2월로 바꿔줘.',ai=True)
    winter_effect = validate_result(winter['result'])['document']['effect']
    assert winter['extraction']['interpreter']=='compatible_llm'
    assert winter_effect['start']=='2027-11-01' and winter_effect['end']=='2028-02-29'
    assert winter_effect['units']==300 and winter['fields']['effect_price']==1000
    assert winter['history'][-1]['result']==changed['result']
    switched = ask(changed,'서울 은평구에서 도로 청소를 6개월 늘리는 사업을 검토해줘.')
    assert switched['route']!='boiler_rollout' and 'effect_months' not in switched['fields']


def test_reported_installations_need_reference_date_and_do_not_backdate_effect():
    from portfolio_support import resources

    material = resources()
    material['regions'].append(SEOUL)
    state = None
    for question in ('서울 은평구의 지원 대상 600가구에 노후 보일러를 바꾸면 NOx 효과가 얼마나 되나요?',
                     '신청률 70%로 예상합니다. 가구당 전체 공공지원금은 60만원.',
                     '실제 설치 완료 280가구의 NOx 효과도 계산해줘.'):
        state = respond(state,question,material,today='2026-11-22')
    assert state['fields']['installed']==280 and state['fields']['effect_count_basis']=='reported'
    assert '집계 기준일' in state['clarification']['prompt'] and '가구 수의' in state['clarification']['prompt']
    assert 'effect' not in state['result']['document']
    dated = respond(state,'집계 기준일은 2026년 12월 31일입니다.',material,today='2026-11-22')
    assert dated['fields']['as_of']=='2026-12-31' and 'effect_start' not in dated['fields']
    assert '평가할 시작' in dated['clarification']['prompt']
    invalid = respond(dated,'효과 평가기간은 2026년 1월부터 12개월.',material,today='2026-11-22')
    assert invalid['result']==dated['result'] and '집계일 이후' in invalid['clarification']['prompt']
