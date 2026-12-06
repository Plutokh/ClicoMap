from copy import deepcopy

import pytest

from clicomap.assistant import provider
from clicomap.assistant.conversation import exports, respond
from clicomap.assistant.conversation_models import validate_result
from clicomap.assistant.structured_retry import checklist
from clicomap.reporting.calculation_record import build
from clicomap.reporting.model_implementation import method_for


REGIONS = [{'code':'47111','name':'경상북도 포항시 남구'},{'code':'47113','name':'경상북도 포항시 북구'},
           {'code':'45130','name':'전북특별자치도 군산시'}]
INTRO = '경북 포항시입니다. 항만에 적치한 고철을 덮는 데 인력과 장비가 필요합니다. '
OPEN = INTRO+'덮개 보조와 살수차 운영을 3년 총사업비 기준으로 비교해주세요.'
RAIN = INTRO+'비가 자주 오는 달에는 살수 횟수를 절반으로 줄일 때 비용과 효과가 어떻게 변해요?'
DRAIN = '사용한 물의 배수 처리비도 넣어주세요.'
COST = ('덮개 초기비 500만원, 덮개 연간 운영비 200만원/년, 살수 초기비 200만원, 살수 연간 고정비 100만원/년. '
        '건조기 연간 살수 횟수 100회/년, 다우기 연간 살수 횟수 40회/년. 회당 살수량 2m³/회, 회당 차량·인력비 5만원/회.')
RATES = ('살수량 중 배수처리 비율 25%. 포항시 전용공업용 상수도 2026년 10월 단가 적용. '
         '포항시 전용공업용 공공하수도 2026년 단가 적용.')
EFFECT = ('먼지 노출면적 1000m², 건조기 면적당 직접 PM10 300g/m²/년, 다우기 면적당 직접 PM10 100g/m²/년. '
          '덮는 부분의 기준 배출 비중 80%, 덮은 부분의 PM10 저감률 90%, 건조기 살수 PM10 저감률 50%, 다우기 살수 PM10 저감률 40%.')
REDUCED = '비가 잦은 달에는 살수를 절반으로 줄여주세요. 감회 후 다우기 살수 PM10 저감률 25%.'


def ask(text,state=None,**options):
    return respond(state,text,{'regions':REGIONS},today='2026-11-22',**options)


def priced():
    return ask(RATES,ask(COST,ask(DRAIN,ask(OPEN))))


def test_selected_published_prices_and_runoff_cost_are_traceable():
    base = ask(OPEN)
    assert base['route']=='stockpile_control'
    assert base['pending_recheck']['keys']==['dry_passes','wet_passes']
    assert base['result']['tables']['포항 관측소 월별 강수일수 평년값'][6]['일수 (일)']==13.7
    pre = ask(COST,ask(DRAIN,base))
    assert pre['result']['document']['work']['pass_cost'] is None
    state = priced()
    result = validate_result(state['result'])
    work = result['document']['work']
    assert work['prices']=={'water_price':737,'runoff_price':490}
    assert work['volume']==0.5 and work['runoff_fee']==245 and work['pass_cost']==51719
    assert work['spray']['cost']==26_721_980 and work['cover']['cost']==11_000_000
    assert work['spray']['cut'] is None
    inputs,steps,outputs = build(result)
    assert any('737 원/m³ · 포항 공개 단가' in row.expression for row in inputs)
    assert any('0.5 × 490 = 245 원/회' in row.expression for row in steps)
    assert any('26,721,980 원' in row.expression for row in outputs)
    assert method_for(result)=='stockpile_control'
    assert 'mid=0303010000' in exports(result)['html']
    _,value,basis = next(row for row in checklist(state,REGIONS) if row[0].key=='water_price')
    assert value==737 and '공개' in basis
    bad = deepcopy(result)
    bad['metrics'][0]['value'] = 0
    with pytest.raises(ValueError,match='일치하지'):
        validate_result(bad)


def test_rain_pass_change_does_not_reuse_baseline_efficiency_or_other_costs():
    base = ask(EFFECT,priced())
    assert base['result']['document']['work']['cover']['cut']==864
    reduced = ask('비가 잦은 달에는 살수를 절반으로 줄여주세요.',base)
    pending = reduced['result']['document']['work']
    assert pending['spray']['cut']==570
    assert pending['wet_after']==20 and pending['reduced']['cut'] is None
    assert pending['spray']['cost'] - pending['reduced']['cost']==3_103_140
    assert reduced['pending_recheck']['keys']==['reduced_effect']
    complete = ask('25%입니다.',reduced)
    assert complete['result']['document']['work']['reduced']['cut']==525
    assert '45 kg' in [row.expression for row in build(complete['result'])[2]]
    assert ask(REDUCED,base)['fields']['wet_effect']==40
    odd = ask('다우기 연간 살수 횟수 41회/년.',complete)
    assert odd['result']==complete['result'] and odd['fields']==complete['fields']
    assert '정수' in odd['messages'][-1]['content']
    for question in ('평가기간 3년 6개월','덮개 연간 운영비 10만원/회. 회당 살수량 3m³/회.'):
        incompatible = ask(question,complete)
        assert incompatible['result']==complete['result'] and incompatible['fields']==complete['fields']


def test_absolute_wet_schedule_recomputes_cost_without_reusing_the_earlier_effect():
    before = ask(REDUCED,ask(EFFECT,priced()))
    change = ask('다우기에는 살수를 40회에서 24회로 줄이면요?',before)
    work = change['result']['document']['work']
    assert change['fields']['wet_passes']==40 and change['fields']['wet_target']==24
    assert not change['fields'].keys() & {'wet_cut','reduced_effect'}
    assert work['spray']['cut']==570 and work['reduced']=={'cost':24_239_468,'cut':None,'unit_cost':None}
    assert change['pending_recheck']['keys']==['reduced_effect']
    assert change['history'][-1]['result']==before['result']
    assert '보류했습니다' in change['messages'][-1]['content']

    filled = ask('새 일정의 다우기 PM10 저감률은 30%로 봐줘.',change)
    assert filled['result']['document']['work']['reduced']['cut']==540
    from clicomap.reporting.stockpile_control import summary_columns

    compact = summary_columns(filled['result'],build(filled['result']))
    assert all([row.label for row in column]==[row.label for row in compact[2]] for column in compact)
    assert {line.expression for line in compact[1]} >= {
        '3 × (40 − 24) × 51,719 = 2,482,512 원','3 × 100 × (40% − 30%) = 30 kg',
        '40 → 24 회/년 · 40 − 24 = 16 회/년 감소'}


def test_wet_schedule_change_only_resets_effect_for_changed_schedule():
    before = ask(REDUCED,ask(EFFECT,priced()))
    changed = ask('비가 자주 오는 달에는 살수 횟수를 25% 줄여줘. 새 일정의 PM10 저감률 30%.',before)
    assert changed['fields']['wet_cut']==25 and changed['fields']['reduced_effect']==30
    same = ask('감회 후 다우기 연간 살수 횟수 30회/년.',changed)
    assert same['fields']['wet_target']==30 and same['fields']['reduced_effect']==30 and 'wet_cut' not in same['fields']
    base_changed = ask('다우기 연간 살수 횟수 50회/년.',same)
    assert 'wet_effect' not in base_changed['fields'] and base_changed['fields']['reduced_effect']==30
    assert base_changed['pending_recheck']['keys']==['wet_effect']
    invalid = ask('우기 살수를 51회로 줄여줘.',base_changed)
    assert invalid['result']==base_changed['result'] and '기준 횟수 이하' in invalid['clarification']['prompt']
    zero = ask('우기 살수를 0회로 줄여줘.',same)
    assert zero['result']['document']['work']['reduced']['cut']==450
    assert not zero.get('pending_recheck')
    assert any(row['basis']=='모델 적용 · 해당 기간 살수 0회' for row in zero['result']['inputs'])


def test_site_scope_price_override_and_evidence_boundaries():
    baseline = priced()
    override = ask('배수처리 단가 4천원/m³.',baseline)
    assert override['result']['document']['work']['runoff_fee']==2_000
    assert '사용자 입력' in next(row['basis'] for row in override['result']['inputs'] if row['label']=='배수처리 단가')
    blocked = ask('포항항 전체의 야적장도 계산해줘.',override)
    assert blocked['fields']['scope_pending'] and not blocked['result']['metrics']
    other = ask('지역은 군산시입니다.',baseline)
    assert other['fields']=={'mode':'compare','region':'전북특별자치도 군산시'}
    assert other['result']['document']['work']['prices']=={'water_price':None,'runoff_price':None}
    identify = ask('지역은 포항시 남구입니다.',baseline)
    assert identify['fields']['region']=='경상북도 포항시 남구'
    assert identify['result']['document']['work']['prices']=={'water_price':737,'runoff_price':490}
    different = ask('지역은 포항시 북구입니다.',identify)
    assert different['fields']=={'mode':'compare','region':'경상북도 포항시 북구'}
    priority = ask(INTRO+'야적 면적과 공기 중 PM10 관측 중 어떤 자료가 우선인가요?')
    assert '풍향' in priority['messages'][-1]['content']
    sequence = ask(INTRO+'가동 조건의 차이가 비교 결과에 들어가는 순서를 보여주세요.')
    assert sequence['fields']['mode']=='steps'
    assert '차량·인력·용수' in sequence['messages'][-1]['content']


def test_provider_must_confirm_grounded_followup_before_mutation(monkeypatch):
    cfg = object()
    initial = priced()

    def bad(_prompt,payload,_schema,**_):
        assert all(row['quote'] in payload['question'] for row in payload['source_inputs'])
        return {'input_ids':[]}

    monkeypatch.setattr(provider,'request_json',bad)
    rejected = ask(EFFECT,initial,config=cfg,use_llm=True)
    assert rejected['extraction']['interpreter']=='llm_rejected'
    assert rejected['fields']==initial['fields'] and rejected['result']==initial['result']
    monkeypatch.setattr(provider,'request_json',lambda _p,payload,_s,**_: {
        'input_ids':[row['id'] for row in payload['source_inputs']]})
    good = ask(EFFECT,initial,config=cfg,use_llm=True)
    assert good['extraction']['interpreter']=='compatible_llm'
    assert good['result']['document']['work']['cover']['cut']==864


@pytest.mark.parametrize(('wording','reuses_spray'),[
    ('살수 연간 고정비는 적용 개월 수 그대로 두고 월액만 35만원으로 바꿔줘. '
     '덮개 연간 운영비는 20만원/월로 바꿔줘. 한 해에 10개월만 내요.', True),
    ('덮개 연간 운영비는 20만원/월로 바꿔줘. 한 해에 10개월만 내요. '
     '살수 연간 고정비는 적용 개월 수 그대로 두고 월액만 35만원으로 바꿔줘.', True),
    ('덮개 연간 운영비는 한 해에 10개월만 내요. 살수 연간 고정비는 한 해에 8개월만 내요. '
     '살수 연간 고정비를 35만원/월로 바꿔줘. 덮개 연간 운영비를 20만원/월로 바꿔줘.', False),
    ('살수 연간 고정비를 35만원/월로 바꿔줘. 한 해에 8개월만 내요. '
     '덮개 연간 운영비를 20만원/월로 바꿔줘. 한 해에 10개월만 내요.', False),
])
def test_cost_amounts_and_periods_are_bound_to_each_alternative(monkeypatch,wording,reuses_spray):
    from clicomap.dashboard.model_implementation import _relative_rows

    initial = ask('살수 연간 고정비를 30만원/월로 바꿔줘. 한 해에 8개월만 내요.',ask(EFFECT,priced()))
    calls = []

    def model(_prompt,payload,_schema,**_options):
        rows = {row['key']:row for row in payload['source_inputs']}
        calls.append(rows)
        assert set(rows)=={'spray_annual','cover_annual'}
        for key,months in (('spray_annual','8'),('cover_annual','10')):
            assert rows[key]['unit_conversion']['factor']==months and rows[key]['quote'] in wording
        assert ('basis_revision' in rows['spray_annual']['unit_conversion'])==reuses_spray
        assert rows['cover_annual']['unit_conversion']['basis_quote'] in wording
        return {'input_ids':[row['id'] for row in rows.values()]}

    monkeypatch.setattr(provider,'request_json',model)
    final = ask(wording,initial,use_llm=True,config=object())
    assert len(calls)==1 and not final.get('clarification')
    assert final['extraction']['interpreter']=='compatible_llm'
    assert final['fields']=={**initial['fields'],'spray_annual':2_800_000,'cover_annual':2_000_000}
    result = validate_result(final['result'])
    steps = _relative_rows(final['extraction']['contextual_edits'],result['adapter_request'])
    assert {row[1].expression for row in steps}=={
        '350,000 원/월 × 8개월/년 = 2,800,000 원/년', '200,000 원/월 × 10개월/년 = 2,000,000 원/년'}
    assert result['document']['work']['spray']['cost']==32_121_980
    assert result['document']['work']['cover']['cost']==11_000_000


def test_unbound_period_waits_for_both_labels_instead_of_assigning_by_guess(monkeypatch):
    from clicomap.dashboard.conversation_history import snapshot

    calls = []

    def model(_prompt,payload,_schema,**_options):
        calls.append({row['key']:row['value'] for row in payload['source_inputs']})
        return {'input_ids':[row['id'] for row in payload['source_inputs']]}

    monkeypatch.setattr(provider,'request_json',model)
    initial = ask(EFFECT,priced())
    wording = '살수 연간 고정비를 35만원/월로 바꿔줘. 덮개 연간 운영비를 20만원/월로 바꿔줘. 한 해에 10개월만 내요.'
    held = ask(wording,initial,use_llm=True,config=object())
    assert not calls and held['fields']==initial['fields'] and held['result']==initial['result']
    pending = held['input_disambiguation']
    assert pending['refinement']=='cost_months' and pending['fields']==['spray_annual']
    assert '월 350,000원' in held['clarification']['prompt']
    state = snapshot(held,{},held['messages'])['state']
    final = ask('덮개 연간 운영비는 한 해에 10개월만 내요. 살수 연간 고정비는 한 해에 8개월만 내요.',
                state,use_llm=True,config=object())
    assert calls==[{'spray_annual':2_800_000,'cover_annual':2_000_000}]
    assert final['result']['document']['work']['spray']['cost']==32_121_980


def test_missing_retained_period_preserves_the_other_alternatives_new_period():
    initial = ask(EFFECT,priced())
    wording = ('살수 연간 고정비는 적용 개월 수 그대로 두고 월액만 35만원으로 바꿔줘. '
               '덮개 연간 운영비는 20만원/월로 바꿔줘. 한 해에 10개월만 내요.')
    held = ask(wording,initial)
    assert held['fields']==initial['fields'] and held['result']==initial['result']
    assert held['input_disambiguation']['fields']==['spray_annual']
    pending = {draft['fields'][0]:draft for draft in held['input_disambiguation']['operations']}
    assert pending['cover_annual']['amount_quote']=='한 해에 10개월만 내요.'
    final = ask('여덟 달만 내요.',held)
    assert final['fields']=={**initial['fields'],'spray_annual':2_800_000,'cover_annual':2_000_000}


def test_extra_unscoped_period_does_not_disappear_from_the_edit():
    initial = ask(EFFECT,priced())
    wording = ('살수 연간 고정비를 35만원/월로 바꿔줘. 살수 연간 고정비는 한 해에 8개월만 내요. '
               '덮개 연간 운영비를 20만원/월로 바꿔줘. 덮개 연간 운영비는 한 해에 10개월만 내요. '
               '한 해에 12개월만 내요.')
    held = ask(wording,initial)
    assert held['fields']==initial['fields'] and held['result']==initial['result']
    assert '한 해에 12개월만 내요' in held['clarification']['prompt']


@pytest.mark.parametrize('wording',[
    '살수는 월 40만원씩 8개월, 덮개는 월 25만원씩 10개월로 바꿔줘.',
    '살수 연간 고정비는 월 40만원씩 8개월, 덮개 연간 운영비는 월 25만원씩 10개월 적용해줘.',
    '덮개는 250,000원/월(열 달), 살수는 매달 40만 원씩 여덟 달로 적용해줘.',
    '살수비는 월 40만원씩 8개월이고 덮개비는 월 25만원씩 10개월로 바꿔줘.',
])
def test_compact_cost_pairs_preserve_each_amount_and_coverage(monkeypatch,wording):
    from clicomap.dashboard.model_implementation import _relative_rows

    initial = ask(EFFECT,priced())
    calls = []

    def model(_prompt,payload,_schema,**_options):
        rows = {row['key']:row for row in payload['source_inputs']}
        calls.append(rows)
        assert set(rows)=={'spray_annual','cover_annual'}
        for key,months in (('spray_annual','8'),('cover_annual','10')):
            conversion = rows[key]['unit_conversion']
            assert conversion['factor']==months and conversion['basis_quote'] in rows[key]['quote']
            assert rows[key]['quote'] in wording
        return {'input_ids':[row['id'] for row in rows.values()]}

    monkeypatch.setattr(provider,'request_json',model)
    final = ask(wording,initial,use_llm=True,config=object())
    assert len(calls)==1 and not final.get('clarification')
    assert final['extraction']['interpreter']=='compatible_llm'
    assert final['fields']=={**initial['fields'],'spray_annual':3_200_000,'cover_annual':2_500_000}
    result = validate_result(final['result'])
    rows = _relative_rows(final['extraction']['contextual_edits'],result['adapter_request'])
    assert {row[1].expression for row in rows}=={
        '400,000 원/월 × 8개월/년 = 3,200,000 원/년', '250,000 원/월 × 10개월/년 = 2,500,000 원/년'}
    assert result['document']['work']['spray']['cost']==33_321_980
    assert result['document']['work']['cover']['cost']==12_500_000


def test_compact_pair_with_invalid_months_holds_the_other_inputs():
    initial = ask(EFFECT,priced())
    held = ask('살수는 월 40만원씩 13개월, 덮개는 월 25만원씩 10개월로 바꿔줘.',initial)
    assert held['fields']==initial['fields'] and held['result']==initial['result']
    assert held['input_disambiguation']['fields']==['spray_annual']
    assert '월 400,000원' in held['clarification']['prompt']
    final = ask('8개월만요.',held)
    assert final['fields']=={**initial['fields'],'spray_annual':3_200_000,'cover_annual':2_500_000}


def test_compact_pair_does_not_treat_a_total_payment_as_monthly():
    initial = ask(EFFECT,priced())
    held = ask('살수는 총 40만원으로 8개월, 덮개는 월 25만원씩 10개월로 바꿔줘.',initial)
    assert held['fields']==initial['fields'] and held['result']==initial['result']
    operations = held['input_disambiguation']['operations']
    assert [edit['fields'] for edit in operations]==[['cover_annual']]
    assert '총 40만원' in held['clarification']['prompt']


def test_unmapped_compact_label_keeps_coverage_during_field_confirmation(monkeypatch):
    initial = ask(EFFECT,priced())
    wording = '물 뿌리는 차 관리비는 월 40만원씩 8개월, 덮개는 월 25만원씩 10개월로 바꿔줘.'
    calls = []

    def model(_prompt,payload,_schema,**_options):
        calls.append(payload)
        if 'clauses' in payload:
            [clause] = payload['clauses']
            assert [row['field'] for row in clause['fields']]==['spray_annual']
            assert clause['basis_quote']=='8개월'
            return {clause['id']:'spray_annual'}
        rows = {row['key']:row for row in payload['source_inputs']}
        assert rows['spray_annual']['field_quote']=='살수 연간 고정비'
        assert rows['spray_annual']['unit_conversion']['factor']=='8'
        return {'input_ids':[row['id'] for row in rows.values()]}

    monkeypatch.setattr(provider,'request_json',model)
    held = ask(wording,initial,use_llm=True,config=object())
    assert held['fields']==initial['fields'] and held['result']==initial['result']
    assert held['input_disambiguation']['refinement']=='suggested_field'
    assert '살수 연간 고정비' in held['clarification']['prompt']
    final = ask('살수 연간 고정비',held,use_llm=True,config=object())
    assert len(calls)==2 and final['extraction']['interpreter']=='compatible_llm'
    assert final['fields']=={**initial['fields'],'spray_annual':3_200_000,'cover_annual':2_500_000}


@pytest.mark.parametrize(('reply','cover','cover_basis'),[
    ('살수는 월 45만원씩 8개월로 바꿔줘.',2_800_000,'10개월'),
    ('살수 연간 고정비는 월 45만원씩 8개월로 정정해줘.',2_800_000,'10개월'),
    ('월 45만원씩 8개월로 바꿔줘.',2_800_000,'10개월'),
    ('아니요, 매월 45만원씩 8개월로 정정해줘.',2_800_000,'10개월'),
    ('살수는 월 45만원씩 8개월, 덮개는 월 30만원씩 9개월로 바꿔줘.',2_700_000,'9개월'),
])
def test_pending_payment_period_accepts_a_corrected_amount_and_months(monkeypatch,reply,cover,cover_basis):
    from clicomap.dashboard.conversation_history import snapshot
    from clicomap.dashboard.model_implementation import _relative_rows

    initial = ask(EFFECT,priced())
    opening = '살수는 월 43만원씩 13개월, 덮개는 월 28만원씩 10개월로 바꿔줘.'
    calls = []

    def model(_prompt,payload,_schema,**_options):
        rows = {row['key']:row for row in payload['source_inputs']}
        calls.append(rows)
        assert rows['spray_annual']['quote'] in reply and '43만원' not in rows['spray_annual']['quote']
        assert rows['spray_annual']['unit_conversion']['basis_quote']=='8개월'
        assert rows['cover_annual']['unit_conversion']['basis_quote']==cover_basis
        assert rows['cover_annual']['quote'] in (reply if cover_basis=='9개월' else opening)
        return {'input_ids':[row['id'] for row in rows.values()]}

    monkeypatch.setattr(provider,'request_json',model)
    held = ask(opening,initial,use_llm=True,config=object())
    assert not calls and held['fields']==initial['fields'] and held['result']==initial['result']
    held = snapshot(held,{},held['messages'])['state']
    final = ask(reply,held,use_llm=True,config=object())
    assert len(calls)==1 and final['extraction']['interpreter']=='compatible_llm'
    assert final['fields']=={**initial['fields'],'spray_annual':3_600_000,'cover_annual':cover}
    result = validate_result(final['result'])
    expressions = {row[1].expression for row in _relative_rows(final['extraction']['contextual_edits'],result['adapter_request'])}
    assert '450,000 원/월 × 8개월/년 = 3,600,000 원/년' in expressions
    assert result['document']['work']['spray']['cost']==34_521_980


def test_only_the_costs_that_still_need_confirmation_remain_pending():
    initial = ask(EFFECT,priced())
    held = ask('살수는 월 43만원씩 13개월, 덮개는 월 28만원씩 10개월로 바꿔줘.',initial)
    revised = ask('덮개는 달마다 30만원씩 9개월로 바꿔줘.',held)
    assert revised['fields']==initial['fields'] and revised['result']==initial['result']
    assert revised['input_disambiguation']['fields']==['spray_annual']
    assert '월 430,000원' in revised['clarification']['prompt']
    final = ask('월 45만원씩 8개월로 바꿔줘.',revised)
    assert final['fields']=={**initial['fields'],'spray_annual':3_600_000,'cover_annual':2_700_000}


def test_conflicting_monthly_amounts_require_both_amount_and_period_again():
    initial = ask(EFFECT,priced())
    held = ask('살수는 월 43만원씩 13개월, 덮개는 월 28만원씩 10개월로 바꿔줘.',initial)
    held = ask('살수는 월 45만원씩 8개월, 살수는 월 46만원씩 8개월로 바꿔줘.',held)
    assert held['fields']==initial['fields'] and held['result']==initial['result']
    assert '월액 하나와 한 해 납부 개월 수' in held['clarification']['prompt']
    incomplete = ask('8개월만요.',held)
    assert incomplete['fields']==initial['fields'] and incomplete['result']==initial['result']
    final = ask('월 46만원씩 8개월로 바꿔줘.',incomplete)
    assert final['fields']=={**initial['fields'],'spray_annual':3_680_000,'cover_annual':2_800_000}


def test_unlabelled_monthly_amount_needs_a_pending_cost_field():
    initial = ask(EFFECT,priced())
    held = ask('월 45만원씩 8개월로 바꿔줘.',initial)
    assert held['fields']==initial['fields'] and held['result']==initial['result']
    assert set(held['input_disambiguation']['fields'])=={'cover_annual','spray_annual'}
    result = ask('살수 연간 고정비',held)
    assert result['fields']=={**initial['fields'],'spray_annual':3_600_000}
