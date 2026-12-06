from copy import deepcopy

import pytest

from clicomap.assistant import provider
from clicomap.assistant.conversation import respond
from clicomap.assistant.conversation_models import validate_result
from clicomap.assistant.grounded_reply import applied_ai_inputs
from clicomap.reporting.calculation_record import build as record
from clicomap.reporting.conversation import exports


RESOURCES={'regions':[{'name':'대구광역시 중구','code':'27110'},{'name':'강원특별자치도 춘천시','code':'51110'}]}
SUWON={'regions':[{'name':'경기도 수원시 장안구','code':'41111'}, {'name':'경기도 수원시 권선구','code':'41113'}]}
LOCAL_COST=('경기 수원시입니다. 설치비는 6억원이고 운영비는 매년 5천만원 듭니다. '
            '연 2천만원 절감이 예상될 때 5년 시비 부담을 계산해주세요.')
CASH_SLANG='울산 남구에서 설비 5억, 운영비 연 7천만원, 수익 연 2천만원이면 5년 실제 부담을 볼 수 있어요?'
DINING='대구 중구입니다. 식당 조리매연 저감 사업이 7년간 운영될 것으로 봅니다. '
COOK=DINING+'초기 투자와 정기 필터 교체를 포함한 현재가치를 비교하고 싶어요.'
LIFE=DINING+'장치 수명이 7년 대신 4년이라면 어느 대안이 더 비싸요?'
EVIDENCE=DINING+'필터 교체 주기를 업체 설명과 실제 정비 기록 중 어디에서 가져오나요?'
BENEFIT=DINING+'현재가치, 연간 운영비, 주민편익을 따로 표시해주세요.'
HEATING='강원 춘천시입니다. 노후 난방 설비 전환에서 잔존가치가 남습니다. '
HEAT=HEATING+'10년 비교에 종료 시점 장비 잔존가치를 어떻게 반영하나요?'
MID=HEATING+'장비를 중간에 한번 더 교체하면 비용과 효과가 어떻게 바뀌죠?'
RESIDUAL=HEATING+'실제 중고 매각 사례와 회계 장부가를 어떤 용도로 써야 하나요?'
SENSE=HEATING+'잔존가치 가정 하나만 바뀌는 민감도 분석을 보고 싶어요.'
COOK_INPUT=('2026년 불변가격, 실질 할인율 4.5%, 장비 수명 7년, 초기 설치비 2000만원, '
            '연간 필터비 240만원, 종료 철거비 50만원.')
REPLACE='수명 만료 때 교체해 계속 운영하고 교체비는 초기와 같습니다.'
HEAT_INPUT=('가격 기준 2026년, 실질 할인율 0%, 장비 수명 10년, 초기 설치비 1200만원, 연간 운영비 100만원, '
            '회계 장부가 350만원. A안 잔존가치 100만원, B안 잔존가치 300만원.')
SWEEPER_REFERENCE=('노면청소차의 비용 현재가치를 계산해줘. 조달청 내용연수와 예타 지침 할인율을 적용. '
                   '평가기간 12년, 2026년 불변가격, 초기 설치비 3억원, 연간 운영비 2천만원, '
                   '계속 교체하고 교체비는 초기 설치비와 동일.')


def send(state,text,**kwargs):
    return respond(state,text,RESOURCES,today='2026-11-18',**kwargs)


def run(*turns,**kwargs):
    state=None
    for text in turns:
        state=send(state,text,**kwargs)
    return state


def options(state):
    return state['result']['document']['options']


def test_city_cost_question_keeps_inputs_and_discounts_net_annual_cashflows():
    def ask(state, text):
        return respond(state, text, SUWON, today='2026-12-02')

    opened = ask(None, LOCAL_COST)
    assert opened['route'] == 'asset_lifecycle'
    assert opened['fields']['region_name'] == '경기도 수원시'
    assert {key: opened['fields'][key] for key in ('initial', 'annual_om', 'annual_savings', 'horizon')} == {
        'initial': 600_000_000, 'annual_om': 50_000_000, 'annual_savings': 20_000_000, 'horizon': 5}
    assert '국비' not in opened['clarification']['prompt']
    changed = ask(opened, '할인율은 4%로 보고 물가 상승은 일단 빼주세요.')
    assert changed['fields']['discount'] == 4 and changed['fields']['annual_savings'] == 20_000_000
    assert '불변가격 기준연도' in changed['clarification']['prompt']
    assert '시비' in changed['clarification']['prompt'] and not changed['result']
    final = ask(changed, '설치비·운영비·절감액은 모두 시비 기준이고 2026년 불변가격입니다.')
    assert final['clarification'] is None
    current = options(final)['기준안']
    assert current['undiscounted_net_cost'] == 750_000_000
    assert current['pv_net_cost'] == pytest.approx(600_000_000 + sum(30_000_000 / 1.04**t for t in range(1, 6)))
    assert current['rows'][1]['savings'] == 20_000_000
    assert current['rows'][1]['receipts_krw'] == 20_000_000
    columns = record(final['result'])
    assert '50,000,000' in ' '.join(row.expression for row in columns[0])
    assert '20,000,000' in ' '.join(row.expression for row in columns[1])
    assert '750,000,000' in ' '.join(row.expression for row in columns[2])
    assert '경제적 편익' not in final['result']['summary']
    validate_result(final['result'])


def test_named_city_costs_do_not_automatically_classify_the_savings():
    def ask(state, text):
        return respond(state, text, SUWON, today='2026-12-02')

    state = ask(None, LOCAL_COST)
    state = ask(state, '2026년 불변가격, 할인율 4%. 설치비와 운영비는 모두 시비 기준입니다.')
    assert state['fields']['city_flows'] == 'costs'
    assert '절감액' in state['clarification']['prompt'] and not state['result']
    resolved = ask(state, '설치비·운영비·절감액은 모두 시비 기준입니다.')
    assert resolved['result']
    reopened = ask(resolved, '절감액은 민간에 귀속됩니다.')
    assert reopened['fields']['city_flows'] == 'unconfirmed'
    assert not reopened['result']
    assert reopened['history'][-1]['result']['seal'] == resolved['result']['seal']


def test_plain_operating_cash_flow_uses_existing_lifecycle_calculation(monkeypatch):
    regions = {'regions':[{'name':'울산광역시 남구','code':'31140'}]}
    recorded = []

    def accept(_instructions,payload,_schema,**_options):
        recorded.append({row['key']:row['value'] for row in payload['source_inputs']})
        return {'input_ids':[row['id'] for row in payload['source_inputs']]}

    monkeypatch.setattr(provider,'request_json',accept)
    kwargs = dict(today='2026-11-12',use_llm=True,config=object())
    first = respond(None,CASH_SLANG,regions,**kwargs)
    assert first['route']=='asset_lifecycle' and 'budget_million' not in first['fields']
    assert not first['result'] and first['fields']['annual_cash_basis']=='revenue'
    assert {k: recorded[0][k] for k in ('initial','annual_om','annual_savings','horizon')} == {
        'initial':500_000_000,'annual_om':70_000_000,'annual_savings':20_000_000,'horizon':5}
    prompt=first['clarification']['prompt']
    assert '불변가격 기준연도' in prompt and '실질 할인율' in prompt and '장비 수명' not in prompt
    final=respond(first,'2026년 불변가격, 실질 할인율 4%.',regions,**kwargs)
    option=options(final)['기준안']
    assert not final['clarification'] and option['undiscounted_net_cost']==750_000_000
    assert option['pv_net_cost']==pytest.approx(500_000_000+sum(50_000_000/1.04**t for t in range(1,6)))
    assert any(row['label']=='연간 운영 수입' and row['value']==20_000_000 for row in final['result']['inputs'])
    assert '운영 수입(원)' in final['result']['tables']['연도별 비용과 회수액'][1]
    assert any('운영 수입의 현재가치' in row.label for row in record(final['result'])[1])
    validate_result(final['result'])


def test_equipment_budget_ceiling_does_not_become_an_installation_outlay():
    from clicomap.assistant.asset_lifecycle_intake import starts_fixed

    text='설비 5억원은 예산 상한입니다. 운영비 연 7천만원, 연 매출 2천만원으로 5년 실제 부담을 보려 합니다.'
    assert not starts_fixed(text)


def test_undiscounted_and_discounted_cost_question_can_be_completed_without_equipment_life():
    from clicomap.assistant.structured_retry import checklist, to_question

    state = respond(None, '경기 수원시입니다. 설치비는 6억원이고 운영비는 매년 5천만원 듭니다. '
                    '명목 현금과 할인율을 적용한 현재가치를 구분해주세요.', SUWON, today='2026-12-02')
    assert state['route'] == 'asset_lifecycle' and state['fields']['annual_om'] == 50_000_000
    assert '시비' not in state['clarification']['prompt'] and '장비 수명' not in state['clarification']['prompt']
    question = to_question(checklist(state, SUWON['regions']), {'price_year': 2026, 'horizon': 5, 'discount': 4})
    final = respond(state, question, SUWON, today='2026-12-02')
    result = options(final)['기준안']
    assert result['undiscounted_net_cost'] == 850_000_000
    assert result['pv_net_cost'] == pytest.approx(600_000_000 + sum(50_000_000 / 1.04**t for t in range(1, 6)))
    assert '설치(원)' in final['result']['tables']['연도별 비용과 회수액'][0]
    assert '절감(원)' not in final['result']['tables']['연도별 비용과 회수액'][0]


def test_referenced_life_and_discount_drive_schedule_and_retain_sources():
    state=send(None,SWEEPER_REFERENCE)
    result=state['result']
    assert options(state)['기준안']['pv_net_cost']==pytest.approx(693_327_153.70587)
    assert [row['year'] for row in options(state)['기준안']['rows'] if row['replaced']]==[8]
    inputs,equations,outputs=('\n'.join(row.expression for row in column) for column in record(result))
    assert '조달청 노면청소차 참고 · 수명 8년' in inputs and '4.5%(예타 지침 참고)' in inputs
    assert '300,000,000 ÷ (1.045)^8' in equations and '693,327,154 원' in outputs
    assert '25101963' in exports(result)['html']
    validate_result(result)

    edited=send(state,'장비 수명 10년과 할인율 3%로 계산해줘.')
    conditions=options(edited)['기준안']['conditions']
    assert conditions['life']==10 and conditions['discount']==3
    assert {'life_reference','discount_reference'}.isdisjoint(edited['fields'])
    assert [row['year'] for row in options(edited)['기준안']['rows'] if row['replaced']]==[10]


def test_reference_stays_scoped_to_the_named_alternative():
    initial=send(None,SWEEPER_REFERENCE)
    edited=send(initial,'B안 집진기 조달청 내용연수를 사용해줘.')
    assert options(edited)['A안']['conditions']['life']==8
    assert options(edited)['B안']['conditions']['life']==10
    edited=send(edited,'B안 장비 수명 11년으로.')
    assert options(edited)['A안']['conditions']['life']==8
    assert options(edited)['B안']['conditions']['life']==11
    incomplete=send(None,SWEEPER_REFERENCE.replace('연간 운영비 2천만원, ',''))
    assert incomplete['result'] is None and '연간 운영비' in incomplete['clarification']['prompt']


@pytest.mark.parametrize(('question','answer'), [
    (COOK,'장비 수명'),(LIFE,'계속 교체'),(EVIDENCE,'정비기록'),(BENEFIT,'주민편익'),
    (HEAT,'순매각'),(MID,'불변가격'),(RESIDUAL,'실제 거래가격'),(SENSE,'민감도'),
])
def test_original_explicit_scope_is_kept_and_asks_relevant_inputs(question,answer):
    state=send(None,question)
    assert state['route']=='asset_lifecycle'
    assert state['clarification']
    assert answer in state['messages'][-1]['content'] or question==LIFE and state['fields']['b_life']==4
    if question.startswith(DINING):
        assert state['fields']['horizon']==7
    assert '버스 수명' not in state['messages'][-1]['content']


def test_seven_year_cost_and_four_year_replacement_timing():
    state=run(COOK,'철거 비용도 7년째에 넣어주세요.',COOK_INPUT)
    base=options(state)['기준안']
    assert base['pv_net_cost']==pytest.approx(34_509_896.48577692)
    assert base['rows'][7]['demolition']==500_000
    assert not base['rows'][7]['replaced']
    state=send(state,'장치 수명이 7년 대신 4년이라면 어느 대안이 더 비싸요?')
    assert state['fields']['domain']=='cooking'
    assert len(options(state))==1 and '운영을 끝낼지' in state['clarification']['prompt']
    state=send(state,REPLACE)
    other=options(state)['B안']
    assert other['pv_net_cost']==pytest.approx(51_281_123.35764122)
    assert [item['year'] for item in other['rows'] if item['replaced']]==[4]
    _,equations,outputs=('\n'.join(row.expression for row in col) for col in record(state['result']))
    assert '20,000,000 ÷ (1.045)^4' in equations
    assert '(500,000 − 0) ÷ (1.045)^7' in equations
    assert '16,771,227 원' in outputs
    state=send(state,'연간 PM2.5 감축량 40kg이라면 주민편익과 따로 표시해주세요.')
    state=send(state,'B안 수명 만료 후 운영 중단.')
    assert options(state)['B안']['active_years']==4 and options(state)['B안']['cumulative_effect']==160
    assert options(state)['A안']['active_years']==7 and options(state)['A안']['cumulative_effect']==280
    assert '가동기간은 A안 7년, B안 4년' in state['result']['summary']


def test_heating_sensitivity_and_additional_replacement():
    state=run(HEAT,'효과 평가 기간은 10년을 유지합니다.',HEAT_INPUT)
    first,second=options(state).values()
    assert first['pv_net_cost']==21_000_000 and second['pv_net_cost']==19_000_000
    assert state['result']['tables']['대안별 비용과 가동'][0]['연간 운영비(원)']==1_000_000
    assert second['components']['residual']==3_000_000
    state=send(state,'B안 교체 시점 5년 말, 교체비 500만원.')
    assert options(state)['B안']['pv_net_cost']==24_000_000
    assert options(state)['B안']['rows'][5]['replacement']==5_000_000
    assert state['fields']['book']==3_500_000
    assert state['fields']['horizon']==10


def test_filter_intervals_stagger_and_annual_totals_cannot_be_double_counted():
    state=run(COOK,COOK_INPUT,'장치 수명이 7년 대신 4년이라면?',REPLACE,
              '필터 1회 비용 60만원, 필터 교체 주기 2년.')
    assert [row['year'] for row in options(state)['A안']['rows'] if row['filter']]==[2,4,6]
    assert [row['year'] for row in options(state)['B안']['rows'] if row['filter']]==[2,6]
    before=state
    state=send(state,'연간 운영비 300만원, 연간 필터비 100만원.')
    assert state['fields']==before['fields'] and not state['result']
    assert '세부 방식' in state['clarification']['prompt']


def test_b_quote_supersedes_common_replacement_assumption_only_in_b():
    state=run(COOK,COOK_INPUT,'장치 수명이 7년 대신 4년이라면?',REPLACE,'B안 교체비 1600만원.')
    assert options(state)['A안']['conditions']['replacement_same']
    assert 'replacement_same' not in options(state)['B안']['conditions']
    assert options(state)['B안']['rows'][4]['replacement']==16_000_000


@pytest.mark.parametrize(('opening','required','confirmed','expected'), [
    (HEAT,'순매각·회수액','잔존가치 없음.',22_000_000),
    (COOK+' 철거 비용도 포함해주세요.','종료 시 철거비','철거비 없음.',19_000_000),
])
def test_requested_but_unknown_terminal_items_are_not_substituted_by_zero(opening,required,confirmed,expected):
    state=run(opening,'가격 기준 2026년, 실질 할인율 0%, 장비 수명 10년, 초기 설치비 1200만원, 연간 운영비 100만원.')
    assert not state['result']
    assert required in state['clarification']['prompt']
    done=send(state,confirmed)
    assert options(done)['기준안']['pv_net_cost']==expected


@pytest.mark.parametrize('change', ['할인율 12', '장치 수명 0년.', '철거 시점 4년 말.', '교체 시점 7년 말.'])
def test_invalid_edits_keep_previous_input_and_archive(change):
    state=run(COOK,COOK_INPUT)
    after=send(state,change)
    assert after['fields']==state['fields']
    assert not after['result']
    assert after['history'][-1]['result']['seal']==state['result']['seal']


def test_switching_person_who_pays_does_not_reuse_other_view_costs():
    state=run(COOK,COOK_INPUT,'공공 예산 관점으로 비교해주세요.')
    assert state['fields']['perspective']=='public'
    assert 'initial' not in state['fields']
    assert state['fields']['horizon']==7
    assert '초기 설치비' in state['clarification']['prompt']


def test_same_replay_seal_validation_and_downloads():
    result=run(HEAT,HEAT_INPUT)['result']
    out=exports(result)
    assert '연도별 비용과 회수액' in out['csv'].decode('utf-8-sig')
    assert 'KDI' in out['html']
    validate_result(result)
    tampered=deepcopy(result)
    tampered['tables']['대안별 비용과 가동'][0]['가동(년)']=22
    with pytest.raises(ValueError):
        validate_result(tampered)


def test_rejected_ai_choice_keeps_last_confirmed_fields(monkeypatch):
    accepted=True

    def response(prompt,payload,schema,**kwargs):
        choices=payload['source_inputs']
        assert all(item['quote'] in payload['question'] for item in choices)
        return {'input_ids':[row['id'] for row in choices] if accepted else []}

    monkeypatch.setattr(provider,'request_json',response)
    config=provider.Connection('https://api.groq.com/openai/v1','demo-model','test-key')
    state=run(COOK,COOK_INPUT,use_llm=True,config=config)
    assert applied_ai_inputs(state)==7
    accepted=False
    after=send(state,'실질 할인율 8%로 바꿔주세요.',use_llm=True,config=config)
    assert after['fields']==state['fields']
    assert after['extraction']['interpreter']=='llm_rejected'
