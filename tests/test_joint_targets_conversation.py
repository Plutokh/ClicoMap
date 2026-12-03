import json
from copy import deepcopy
from itertools import product

import pytest

from clicomap.assistant import provider
from clicomap.assistant.conversation import respond
from clicomap.assistant.conversation_models import validate_result
from clicomap.assistant.grounded_reply import applied_ai_inputs
from clicomap.planning.joint_targets import SITE_SECTORS
from clicomap.reporting.calculation_record import build as record
from clicomap.reporting.conversation import exports


PREFIX='서울 금천구입니다. 차량과 산업, 소규모 상가 사업을 같은 예산으로 검토합니다. '
OPEN=PREFIX+'예산 8억원에서 최소 NOx 2톤, PM10 1톤을 함께 달성하는 조합이 있나요?'
REQUIRED='산업 사업 한 곳은 민원이 많아 반드시 포함해야 해요.'
CANDIDATES=('비교 기간 1년, 총사업비 기준. 차량 버스장치: 단위 비용 3천만원, 최대 10대, NOx 400kg, PM10 20kg. '
            '산업 민원공장: 단위 비용 2억원, 최대 1곳, NOx 500kg, PM10 500kg, 근거 현장 산정서. '
            '소규모 상가 집진: 단위 비용 5천만원, 최대 12곳, NOx 100kg, PM10 130kg, 근거 가정.')
MANDATE='민원공장 1곳을 반드시 포함해 주세요.'
SITE=PREFIX+'예산을 그대로 두고 사업장 수를 최대 네 곳으로 줄이면 가능한 안이 남나요?'
EVIDENCE=PREFIX+'각 후보 감축계수의 자료 출처와 가정인지 여부를 보고 싶어요.'
TRADE=PREFIX+'총효과가 큰 안과 두 목표를 모두 넘는 안이 다르면 표시해주세요.'
VARIANT='차량 버스장치는 대당 3천만원, 10대까지 가능, NOx는 0.4톤, PM10은 20kg.'
LOW_BUDGET='예산 5억원으로 계산해 주세요.'
RESOURCES={'regions':[{'name':'서울특별시 금천구','code':'11545'},{'name':'서울특별시 구로구','code':'11530'}]}


def send(state,text,**kwargs):
    return respond(state,text,RESOURCES,today='2026-11-18',**kwargs)


def run(*turns,**kwargs):
    state=None
    for turn in turns:
        state=send(state,turn,**kwargs)
    return state


def result(*extra):
    return run(OPEN,REQUIRED,CANDIDATES,MANDATE,*extra)['result']


@pytest.mark.parametrize(('text','key'),[(OPEN,'target:PM10'),(SITE,'site_cap'),(EVIDENCE,'review'),(TRADE,'trade')])
def test_initial_corpus_questions_clarify_the_requested_condition(text,key):
    state=send(None,text)
    assert state['route']=='joint_targets' and key in state['fields']
    assert state['clarification'] and state['fields']['region']=='11545'
    assert '배출량 상한인지' not in state['messages'][-1]['content']


def test_required_choice_and_site_cap_change_the_allocations():
    state=run(OPEN,REQUIRED,CANDIDATES)
    assert not state['result'] and '반드시 포함할 산업 후보의 이름' in state['clarification']['prompt']
    first=send(state,MANDATE)['result']['document']['work']['plans']
    assert first[0]['cost']==490_000_000 and first[0]['site_count']==5
    assert first[0]['quantities']=={'민원공장':1,'버스장치':3,'집진':4}
    assert first[2]['totals']=={'NOx':1700,'PM10':2060} and not first[2]['meets_goal']
    final=result(SITE)
    best,_,pm=final['document']['work']['plans']
    assert best['cost']==530_000_000 and best['site_count']==4
    assert best['quantities']=={'민원공장':1,'버스장치':6,'집진':3}
    assert best['totals']=={'NOx':3200,'PM10':1010} and pm['totals']['NOx']==4800
    inputs,equations,outputs=('\n'.join(row.expression for row in col) for col in record(final))
    assert '민원공장 ≥ 1곳' in inputs and '사업장 ≤ 4곳' in inputs
    assert '30,000,000원 · NOx 400kg · PM10 20kg' in inputs
    assert '1 × 500 + 6 × 400 + 3 × 100 = 3,200 kg' in equations
    assert '1 × 500 + 6 × 20 + 3 × 130 = 1,010 kg' in equations
    assert '1 + 3 = 4 곳 ≤ 4곳' in equations
    assert '민원공장 1곳 ≥ 1곳' in equations and '530,000,000원' in outputs
    reduced=result(SITE,LOW_BUDGET)
    assert 'PM10 최대 990kg / 목표 1,000kg' in reduced['summary']
    _,pm_equations,_=record(reduced,joint_plan='PM10 감축 최대')
    assert any('990 kg < 목표 1,000kg' in row.expression for row in pm_equations)


def test_each_calculation_matches_an_exhaustive_integer_search():
    for applied in (result(),result(SITE),result(SITE,LOW_BUDGET)):
        request=applied['adapter_request']['fields']
        work=applied['document']['work']
        rows=work['rows']
        feasible=[]
        for quantities in product(*(range(int(row['floor']),int(row['capacity'])+1) for row in rows.values())):
            site=sum(q for q,row in zip(quantities,rows.values()) if row['sector'] in SITE_SECTORS)
            cost=sum(q*row['cost'] for q,row in zip(quantities,rows.values()))
            if site<=request.get('site_cap',100) and cost<=request['budget']:
                feasible.append((cost,{s:sum(q*row['effects'][s] for q,row in zip(quantities,rows.values())) for s in work['targets']}))
        costs=[cost for cost,amount in feasible if all(amount[s]>=v for s,v in work['targets'].items())]
        assert work['plans'][0]['feasible']==bool(costs)
        if costs:
            assert work['plans'][0]['cost']==min(costs)
        for plan in work['plans'][1:]:
            assert plan['totals'][plan['primary']]==max(amt[plan['primary']] for _,amt in feasible)


def test_source_metadata_follows_only_the_matching_coefficients_and_survives_exports():
    state=run(OPEN,REQUIRED,CANDIDATES,MANDATE,SITE,EVIDENCE)
    assert state['fields']['review']
    line=state['result']['tables']['후보 계수와 출처'][0]
    assert '현장 산정서' in line['NOx 근거'] and '원문 미검증' in line['PM10 근거']
    state=send(state,'산업 민원공장: PM10 490kg.')
    result=state['result']
    line=result['tables']['후보 계수와 출처'][0]
    assert '현장 산정서' in line['NOx 근거'] and line['PM10 근거']=='사용자 가정'
    bundle=exports(result)
    assert '후보 계수와 출처' in bundle['html'] and 'PM10 근거' in bundle['csv'].decode('utf-8-sig')
    validate_result(json.loads(bundle['json']))
    bad=deepcopy(result)
    bad['tables']['목표별 실행 조합'][0]['비용(원)']=1
    with pytest.raises(ValueError):
        validate_result(bad)


def test_unknown_and_zero_coefficients_are_distinct_and_required_gaps_withhold_results():
    state=run(OPEN,REQUIRED,CANDIDATES,MANDATE,'소규모 상가 집진: PM10 미확보.')
    work=state['result']['document']['work']
    assert work['status']=='partial' and work['rows']['집진']['gaps']==['PM10 계수']
    assert '자료 있는 후보' in state['result']['tables']['목표별 실행 조합'][0]['판정'] or work['plans'][0]['feasible']
    final=send(state,'소규모 상가 집진: PM10 0kg.')
    assert final['result']['document']['work']['status']=='calculated'
    blocked=send(final,'산업 민원공장: NOx 미확보.')
    assert not blocked['result'] and '민원공장 NOx 계수' in blocked['clarification']['prompt']


def test_common_frame_change_and_explicit_mandatory_release_do_not_reuse_old_costs():
    state=run(OPEN,REQUIRED,CANDIDATES,MANDATE,VARIANT,'민원공장 필수 조건은 해제해 주세요.')
    assert state['fields']['floor:민원공장']==0
    assert state['fields']['candidate:버스장치:NOx']==400
    state=send(state,'공공지원금 기준으로 보고 싶어요.')
    assert state['fields']['scope']=='public'
    assert not any(key.endswith(':cost') for key in state['fields'])
    assert not state['result']


def test_flagged_overlap_holds_calculation_until_corrected():
    state=run(OPEN,CANDIDATES,'같은 배출원에 효과가 중복됩니다.')
    assert not state['result'] and '겹치는 배출원' in state['clarification']['prompt']
    corrected=send(state,'후보별 배출원은 서로 다릅니다.')
    assert corrected['result']


def test_missing_or_unverified_llm_selection_changes_no_input(monkeypatch):
    omit=False

    def reply(prompt,data,schema,**kwargs):
        assert all(row['quote'] in data['question'] for row in data['source_inputs'])
        return {'input_ids':[row['id'] for row in (data['source_inputs'][:-1] if omit else data['source_inputs'])]}

    monkeypatch.setattr(provider,'request_json',reply)
    config=provider.Connection('https://api.groq.com/openai/v1','test-model','test-key')
    opts=dict(use_llm=True,config=config)
    state=run(OPEN,REQUIRED,CANDIDATES,MANDATE,**opts)
    assert applied_ai_inputs(state)==1
    omit=True
    blocked=send(state,SITE,**opts)
    assert blocked['extraction']['interpreter']=='llm_rejected' and applied_ai_inputs(blocked)==0
    assert blocked['fields']==state['fields'] and not blocked['result']


@pytest.fixture(scope='module')
def declared_portfolio():
    return run(OPEN,REQUIRED,CANDIDATES,MANDATE)


@pytest.mark.parametrize(('wording','budget','decision','focus','cost','amount'),[
    ('이제 예산은 5억원으로 바꾸고, PM10 목표 1톤을 지키면서 NOx를 최대화해줘.',500_000_000,'max:NOx','NOx',490_000_000,2100),
    ('비용 최소 대신 PM10 감축이 가장 많은 안을 먼저 보여줘. 5억원까지 쓸 수 있어.',500_000_000,'max:PM10','PM10',490_000_000,1080),
    ('목표치는 그대로 두고 추천 기준을 PM10 감축 최대에서 가장 적은 사업비로 바꾸고, 예산은 6억원으로 바꿔줘.',
     600_000_000,'min_cost','NOx',490_000_000,2100),
    ('비교 기준만 NOx 최대 감축으로 바꿔줘. 다른 조건은 그대로야.',800_000_000,'max:NOx','NOx',800_000_000,5100),
    ('예산을 7억원으로 바꾸고, PM10 최대 감축안과 최소비용안을 각각 보여줘.',700_000_000,'compare:PM10','NOx',490_000_000,2100),
])
def test_changing_decision_preserves_independent_constraints_and_prioritizes_calculation(
        declared_portfolio,wording,budget,decision,focus,cost,amount):
    state=send(declared_portfolio,wording)
    result=state['result']
    validate_result(result)
    assert not state['clarification']
    assert state['fields']['budget']==budget and state['fields']['decision']==decision
    prior=declared_portfolio['fields']
    for key in prior.keys()-{'budget'}:
        assert state['fields'][key]==prior[key]
    work=result['document']['work']
    choice=work['plans'][0]
    assert (choice['primary'],choice['cost'],choice['totals'][focus])==(focus,cost,amount)
    assert choice['applied_minima']=={'NOx':2000,'PM10':1000}
    if decision=='compare:PM10':
        assert work['plans'][1]['totals']['PM10']>choice['totals']['PM10']
    compact=record(result)
    assert choice['label'] in [row.expression for row in compact[0] if row.label=='우선 비교 기준']
    assert f'{cost:,}원' in ''.join(row.expression for row in compact[2] if row.label==choice['label'])


def test_explicit_pollutant_release_can_be_combined_with_budget_and_a_new_objective(declared_portfolio):
    direct=send(declared_portfolio,'NOx 최소 기준은 해제하고 PM10 1톤 목표는 유지해 주세요. 예산은 5억원으로 줄여요.')
    assert 'target:NOx' not in direct['fields'] and direct['fields']['target:PM10']==1000
    assert direct['fields']['candidate:버스장치:NOx']==400 and direct['fields']['floor:민원공장']==1
    assert direct['result']['document']['work']['plans'][0]['cost']==400_000_000
    assert '해제한 최소 감축 기준 · NOx' in direct['messages'][-1]['content']
    switched=send(direct,'PM10 최소 목표도 해제해 주고 NOx를 최대화해줘.')
    result=switched['result']
    validate_result(result)
    assert not result['document']['work']['targets']
    assert result['document']['work']['plans'][0]['totals']['NOx']==4500
    assert '목표 ' not in next(row.expression for row in record(result)[1] if row.label=='NOx 기간 누계')


def test_ambiguous_ranking_keeps_budget_draft_for_a_short_clarification(declared_portfolio,monkeypatch):
    assert declared_portfolio['fields']['budget']==800_000_000
    raw='예산은 7억원으로 바꾸고 PM10 최대 감축과 NOx 최대 감축으로 골라줘.'
    calls=[]
    def provider_reply(_prompt,data,_schema,**_kwargs):
        calls.append(data)
        assert data['question']==raw+'\n확인 답변: NOx'
        assert {row['key']:row['value'] for row in data['source_inputs']}=={'decision':'max:NOx','budget':700_000_000}
        return {'input_ids':[row['id'] for row in data['source_inputs']]}
    monkeypatch.setattr(provider,'request_json',provider_reply)
    opts=dict(use_llm=True,config=provider.Connection('https://api.groq.com/openai/v1','test-model','test-key'))
    staged=send(declared_portfolio,raw,**opts)
    assert staged['fields']==declared_portfolio['fields'] and staged['result']==declared_portfolio['result']
    assert staged['clarification']['choices']==['PM10 최대 감축','NOx 최대 감축','PM10·NOx 각각 최대 감축'] and not calls
    committed=send(staged,'NOx',**opts)
    assert committed['fields']['budget']==700_000_000 and committed['fields']['decision']=='max:NOx'
    assert applied_ai_inputs(committed)==2 and len(calls)==1 and not committed.get('joint_decision_input')


def test_objective_text_does_not_hide_unclassified_numbers_or_negate_a_minimum(declared_portfolio):
    state=send(declared_portfolio,'NOx 최대 감축 20명과 최소비용을 각각 보여주고 예산은 7억원으로 바꿔줘.')
    assert state['fields']==declared_portfolio['fields'] and state['result']==declared_portfolio['result']
    state=send(declared_portfolio,'NOx 최소 목표를 해제하지 말고 PM10을 최대화해줘.')
    assert state['fields']['target:NOx']==2000 and state['fields']['decision']=='max:PM10'


@pytest.mark.parametrize(('question','decision','targets','goal','cost','amount'),[
    ('비용보다 PM10 감축을 우선하고 예산은 7억원으로 낮춰줘.','max:PM10',(2000,1000),'PM10',690_000_000,1600),
    ('PM10 최소 목표는 그대로 두고 질소산화물을 최대한 줄이는 조합으로 부탁해.','max:NOx',(2000,1000),'NOx',800_000_000,5100),
    ('질소산화물을 최대한 줄이지 말고 PM10 감축을 우선해줘.','max:PM10',(2000,1000),'PM10',780_000_000,1950),
    ('PM10 최소 기준은 1톤 유지하고 NOx는 최소 3톤으로 올린 뒤 PM10을 최대로 줄여줘.',
     'max:PM10',(3000,1000),'PM10',800_000_000,1770),
])
def test_priority_language_updates_only_the_named_minima_and_active_objective(
        declared_portfolio,question,decision,targets,goal,cost,amount):
    state=send(declared_portfolio,question)
    result=state['result']
    validate_result(result)
    work=result['document']['work']
    assert not state['clarification'] and work['decision']==decision
    assert work['targets']==dict(zip(('NOx','PM10'),targets,strict=True))
    chosen=work['plans'][0]
    assert (chosen['primary'],chosen['cost'],chosen['totals'][goal])==(goal,cost,amount)


@pytest.mark.parametrize(('wording','decision'),[
    ('예산을 7억원으로 바꾸고 NOx와 PM10 각각 최대 감축안을 보여줘.','separate:NOx,PM10'),
    ('예산 7억원에서 NOx·PM10 최대 감축안을 나란히 보여줘.','separate:NOx,PM10'),
    ('예산 7억원에서 NOx·PM10 각각 최대 감축안과 최소비용안을 나란히 알려줘.','compare:NOx,PM10'),
])
def test_each_requested_maximum_uses_the_same_constraints_and_has_its_own_proof(declared_portfolio,wording,decision):
    from clicomap.reporting.joint_targets_record import summary_columns

    state=send(declared_portfolio,wording)
    result=state['result']
    validate_result(result)
    work=result['document']['work']
    assert work['decision']==decision and state['fields']['budget']==700_000_000
    first,second=work['plans'][1:3] if decision.startswith('compare:') else work['plans'][:2]
    assert first['primary']=='NOx' and first['cost']==700_000_000 and first['totals']=={'NOx':4900,'PM10':1220}
    assert second['primary']=='PM10' and second['cost']==690_000_000 and second['totals']=={'NOx':2500,'PM10':1600}
    assert first['applied_minima']==second['applied_minima']=={'NOx':2000,'PM10':1000}
    inputs,calculation,outputs=summary_columns(result,record(result))
    assert {first['label'],second['label']}<={row.label for row in inputs}
    mapped={row.label:row.expression for row in calculation}
    assert '1 × 500 + 10 × 400 + 4 × 100 = 4,900 kg' in mapped[first['label']]
    assert '1 × 500 + 3 × 20 + 8 × 130 = 1,600 kg' in mapped[second['label']]
    assert '700,000,000원' in next(row.expression for row in outputs if row.label==first['label'])
    assert '690,000,000원' in next(row.expression for row in outputs if row.label==second['label'])
    if decision.startswith('compare:'):
        assert '1 × 200,000,000 + 3 × 30,000,000 + 4 × 50,000,000 = 490,000,000 원' in mapped[work['plans'][0]['label']]


def test_joint_maximum_asks_for_priority_and_a_short_reply_can_select_separate_plans(declared_portfolio):
    source='NOx와 PM10을 둘 다 최대화해줘. 예산은 7억원으로 잡을게.'
    held=send(declared_portfolio,source)
    assert held['result']==declared_portfolio['result'] and held['fields']==declared_portfolio['fields']
    assert 'NOx·PM10 각각 최대 감축' in held['clarification']['choices']
    answer=send(held,'각각')
    assert not answer['clarification'] and answer['fields']['decision']=='separate:NOx,PM10'
    assert answer['fields']['budget']==700_000_000


@pytest.mark.parametrize(('wording','quote','changes'),[
    ('각각. 예산은 5억원으로 바꿔줘.','각각',{'budget':500_000_000,'decision':'separate:NOx,PM10'}),
    ('예산은 5억원으로 바꿔줘. 각각이요.','각각이요',{'budget':500_000_000,'decision':'separate:NOx,PM10'}),
    ('예산 5억에 NOx랑 PM10은 각각요.','NOx랑 PM10은 각각요',{'budget':500_000_000,'decision':'separate:NOx,PM10'}),
    ('예산 5억에 PM10, NOx는 각각요.','PM10, NOx는 각각요',{'budget':500_000_000,'decision':'separate:NOx,PM10'}),
    ('따로 비교해줘, 예산은 550,000,000원으로.','따로 비교해줘',{'budget':550_000_000,'decision':'separate:NOx,PM10'}),
    ('2번. PM10 최소 목표 1.1톤.','2번',{'budget':600_000_000,'decision':'max:PM10','target:PM10':1100}),
    ('예산은 550,000,000원으로요. 2번이요. PM10 최소 목표는 1.1톤.','2번이요',
     {'budget':550_000_000,'decision':'max:PM10','target:PM10':1100}),
    ('PM10 최대 감축안으로 하되 총예산은 5억원으로 바꿔줘.','PM10 최대 감축안',{'budget':500_000_000,'decision':'max:PM10'}),
    ('각각이요. NOx 하한은 해제해줘.','각각이요',{'budget':600_000_000,'decision':'separate:NOx,PM10','target:NOx':None}),
])
def test_objective_confirmation_accepts_same_turn_edits(declared_portfolio,monkeypatch,wording,quote,changes):
    raw='예산 6억원으로 바꾸고 NOx와 PM10 둘 다 최대화해줘.'
    calls=[]

    def provider_reply(_prompt,payload,_schema,**_kwargs):
        calls.append(payload)
        rows={item['key']:item for item in payload['source_inputs']}
        assert {key:item['value'] for key,item in rows.items()}==changes
        assert rows['decision']['quote']==quote and quote in wording
        assert all(item['quote'] in payload['question'] for item in rows.values())
        assert payload['question']==raw+'\n확인 답변: '+wording
        return {'input_ids':[item['id'] for item in rows.values()]}

    monkeypatch.setattr(provider,'request_json',provider_reply)
    opts=dict(use_llm=True,config=provider.Connection('https://api.groq.com/openai/v1','test-model','test-key'))
    held=send(declared_portfolio,raw,**opts)
    assert held['result']==declared_portfolio['result'] and not calls
    final=send(held,wording,**opts)
    assert not final['clarification'] and not final.get('joint_decision_input')
    assert len(calls)==1 and applied_ai_inputs(final)==len(changes)
    assert {key:final['fields'].get(key) for key in changes}==changes
    assert final['fields']['floor:민원공장']==1
    assert final['result']['document']['work']['decision']==changes['decision']
    validate_result(final['result'])


@pytest.mark.parametrize('reply',[
    '각각. NOx 최대화해줘. 예산 5억원으로 바꿔줘.',
    '둘 다. 예산 5억원으로 바꿔줘.',
    '각각. 예산은 5억원으로. NOx요.',
    '예산 5억에 NOx랑 PM2.5는 각각요.',
])
def test_unclear_objective_reply_preserves_new_budget_until_choice(declared_portfolio,reply):
    held=send(declared_portfolio,'예산 6억원으로 바꾸고 NOx와 PM10 둘 다 최대화해줘.')
    ambiguous=send(held,reply)
    assert ambiguous['result']==declared_portfolio['result']
    assert ambiguous['joint_decision_input']['items']['budget']['value']==500_000_000
    final=send(ambiguous,'NOx')
    assert not final['clarification']
    assert final['fields']['budget']==500_000_000 and final['fields']['decision']=='max:NOx'


def test_objective_reply_rechecks_only_relative_amount_with_two_possible_bases(declared_portfolio):
    held=send(declared_portfolio,'예산 6억원으로 바꾸고 NOx와 PM10 둘 다 최대화해줘.')
    unclear=send(held,'각각. 예산은 1억원 더 줄여줘.')
    assert unclear['result']==declared_portfolio['result'] and unclear['fields']['budget']==800_000_000
    draft=unclear['joint_input_draft']
    assert draft['items']['decision']['value']=='separate:NOx,PM10'
    assert list(draft['checks'])==['budget'] and '최종값' in unclear['clarification']['prompt']
    assert all(amount in unclear['clarification']['prompt'] for amount in ('800,000,000원','600,000,000원'))
    final=send(unclear,'5억원이요.')
    assert not final['clarification']
    assert final['fields']['budget']==500_000_000 and final['fields']['decision']=='separate:NOx,PM10'


@pytest.fixture(scope='module')
def separate_without_minima(declared_portfolio):
    return send(declared_portfolio,'NOx 최소 기준은 해제하고 PM10 최소 목표도 해제해 주세요. NOx와 PM10 각각 최대 감축안을 보여줘.')


def test_optional_missing_effect_does_not_remove_candidate_from_other_objective(separate_without_minima):
    from clicomap.reporting.joint_targets import COMMON_MENU_VERSION,PLAN_EVIDENCE_VERSION,build
    from clicomap.reporting.joint_targets_record import summary_columns

    state=send(separate_without_minima,'차량 버스장치: PM10 미확보.')
    result=state['result']
    validate_result(result)
    assert result['document']['version']==PLAN_EVIDENCE_VERSION
    work=result['document']['work']
    nox,pm=work['plans']
    assert nox['totals']=={'NOx':5100,'PM10':None} and nox['quantities']['버스장치']==10 and not nox['omitted']
    assert pm['totals']=={'NOx':1700,'PM10':2060} and pm['omitted']=={'버스장치':['PM10 계수']}
    assert not pm['blocking'] and not work['questions']
    section=result['tables']['후보별 비용과 감축 기여']
    assert next(row['PM10(kg)'] for row in section if row['비교 기준']==nox['label'] and row['후보']=='버스장치') is None
    assert '버스장치 PM10 계수가 없어 합계를 보류' in [row.expression for row in record(result)[1]]
    inputs,equations,outputs=summary_columns(result,record(result))
    assert any('제외 버스장치' in row.expression for row in inputs)
    assert any('5,100 kg' in row.expression for row in equations)
    assert any('PM10 자료 미확보' in row.expression for row in outputs)
    legacy=build(state['fields'],state['question'],version=COMMON_MENU_VERSION)
    assert legacy['document']['version']==COMMON_MENU_VERSION
    assert legacy['document']['work']['plans'][0]['totals']['NOx']==1700
    validate_result(legacy)


def test_only_the_plan_with_a_missing_mandatory_coefficient_is_held(separate_without_minima,monkeypatch):
    from clicomap.reporting.joint_targets_record import summary_columns

    state=send(separate_without_minima,'산업 민원공장: NOx 미확보.')
    result=state['result']
    validate_result(result)
    nox,pm=result['document']['work']['plans']
    assert not nox['feasible'] and nox['blocking']=={'민원공장':['NOx 계수']}
    assert pm['feasible'] and pm['totals']=={'NOx':None,'PM10':2060}
    assert '민원공장 NOx 계수' in state['clarification']['prompt']
    _,equations,outputs=summary_columns(result,record(result))
    assert [row.expression for row in equations]==['민원공장 NOx 계수','1 × 500 + 12 × 130 = 2,060 kg']
    assert outputs[0].expression=='자료 부족으로 계산 보류' and '2,060kg' in outputs[1].expression
    calls=[]
    def verify(_prompt,data,_schema,**_options):
        calls.append(data)
        assert data['question']=='0.5톤/곳입니다.'
        assert [(row['key'],row['quote'],row['value']) for row in data['source_inputs']]==[
            ('candidate:민원공장:NOx','0.5톤/곳입니다.',500)]
        return {'input_ids':[row['id'] for row in data['source_inputs']]}
    monkeypatch.setattr(provider,'request_json',verify)
    opts=dict(use_llm=True,config=provider.Connection('https://api.groq.com/openai/v1','test-model','test-key'))
    wrong=send(state,'500kg/대입니다.',**opts)
    assert wrong['result']==result and 'kg/곳' in wrong['clarification']['prompt'] and not calls
    corrected=send(wrong,'0.5톤/곳입니다.',**opts)
    assert applied_ai_inputs(corrected)==1 and len(calls)==1 and not corrected['clarification']
    assert corrected['result']['document']['work']['plans'][0]['totals']['NOx']==5100


def test_required_minimum_still_needs_its_coefficient_for_each_requested_plan(declared_portfolio):
    base=send(declared_portfolio,'NOx와 PM10 각각 최대 감축안을 보여줘.')
    state=send(base,'산업 민원공장: NOx 미확보.')
    nox,pm=state['result']['document']['work']['plans'][:2]
    assert not nox['feasible'] and not pm['feasible']
    assert nox['blocking']==pm['blocking']=={'민원공장':['NOx 계수']}
    restored=send(state,'500kg')
    assert restored['fields']['candidate:민원공장:NOx']==500
    assert restored['result']['document']['work']['plans'][0]['totals']['NOx']==5100


@pytest.fixture(scope='module')
def portfolio_with_two_maxima(declared_portfolio):
    return send(declared_portfolio,'NOx와 PM10 각각 최대 감축안을 보여줘. 예산 7억원으로 바꿔줘.')


@pytest.fixture(scope='module')
def two_year_targets():
    candidates=CANDIDATES.replace('비교 기간 1년','비교 기간 2년').replace('NOx 400kg','연간 감축 NOx 400kg',1)
    return run(OPEN,REQUIRED,candidates,MANDATE,'NOx와 PM10 각각 최대 감축안을 보여줘. 예산 7억원으로 바꿔줘.')


@pytest.mark.parametrize('wording',[
    '연간 NOx 최소 1.25톤을 적용해줘.',
    'NOx 감축 목표는 1.25톤/년이에요.',
    '매년 최소 NOx 1.25톤으로 검토해줘.',
])
def test_annual_wording_needs_a_basis_and_preserves_the_amount_and_other_inputs(two_year_targets,wording):
    from clicomap.dashboard.conversation_history import snapshot
    from clicomap.reporting.joint_targets_record import columns,summary_columns

    start=two_year_targets
    held=send(start,wording+' 예산은 6억원으로 변경해줘.')
    assert held['result']==start['result'] and held['fields']==start['fields']
    assert held['joint_input_draft']['focus']=='target:NOx'
    assert held['joint_input_draft']['items']['budget']['value']==600_000_000
    assert '연도별 가동·성과' in held['clarification']['prompt']
    assert send(held,'1.25톤으로요.')['result']==start['result']
    restored=snapshot(held,{},held['messages'])['state']
    final=send(restored,'연평균으로 계산해줘.')
    assert final['fields']['target_average:NOx']==1250 and 'target:NOx' not in final['fields']
    assert final['fields']['target:PM10']==1000 and final['fields']['budget']==600_000_000
    assert not final['clarification']
    result=final['result']
    validate_result(result)
    work=result['document']['work']
    assert work['targets']=={'NOx':2500,'PM10':1000}
    plan=work['plans'][0]
    assert plan['feasible'] and plan['applied_minima']==work['targets']
    assert result['tables']['목표별 실행 조합'][0]['NOx 연평균(kg/년)']==plan['totals']['NOx']/2
    inputs,equations,outputs=summary_columns(result,columns(result))
    assert any('NOx 연평균 1,250kg/년' in row.expression for row in inputs)
    assert any('1,250kg/년 × 2년 = 2,500kg' in row.expression for row in equations)
    assert any(f"NOx 연평균 {plan['totals']['NOx']/2:,.0f}kg/년" in row.expression for row in outputs)


@pytest.mark.parametrize('question',[
    'NOx 최소 2톤 또는 1톤/년으로 잡아줘.',
    'NOx 최소 2톤 이하로 잡아줘.',
])
def test_mixed_basis_or_upper_bound_needs_only_a_target_clarification(two_year_targets,question):
    held=send(two_year_targets,question+' 예산은 6억원으로 바꿔줘.')
    assert held['result']==two_year_targets['result'] and held['joint_input_draft']['focus']=='target:NOx'
    assert held['joint_input_draft']['items']['budget']['value']==600_000_000
    confirmed=send(held,'NOx 평가기간 누적 감축 목표는 1톤이에요.')
    assert not confirmed['clarification']
    assert (confirmed['fields']['target:NOx'],confirmed['fields']['budget'])==(1000,600_000_000)
    assert confirmed['fields']['target:PM10']==1000
    validate_result(confirmed['result'])


def test_explicit_average_and_total_are_applied_together_and_the_rate_survives_a_period_change(two_year_targets):
    from clicomap.planning.joint_targets import assess

    final=send(two_year_targets,'NOx 연평균 최소 1톤. NOx 평가기간 누적 감축 목표는 3톤으로 적용해줘.')
    assert not final['clarification'] and final['fields']['target_average:NOx']==1000
    assert final['fields']['target:NOx']==3000
    assert final['result']['document']['work']['targets']=={'NOx':3000,'PM10':1000}
    assert '1,000kg/년 × 2년 = 2,000kg' in final['result']['summary']
    assert '최종 하한 3,000kg' in final['result']['summary']
    updated=send(final,'평가 기간을 3년으로 바꿔줘.')
    assert updated['fields']['target_average:NOx']==1000 and 'target:NOx' not in updated['fields']
    assert assess(updated['fields'])['targets']=={'NOx':3000}
    assert updated['clarification']


def test_annual_average_alternatives_keep_the_rate_unit_during_confirmation(two_year_targets):
    held=send(two_year_targets,'NOx 연평균 최소 1.25톤 또는 1톤으로 검토해줘. 예산은 6억원으로 변경해줘.')
    assert held['result']==two_year_targets['result'] and held['joint_input_draft']['focus']=='target_average:NOx'
    assert '1,250kg/년, 1,000kg/년' in held['clarification']['prompt']
    final=send(held,'두 번째 목표로요.')
    assert not final['clarification'] and final['fields']['target_average:NOx']==1000
    assert final['fields']['budget']==600_000_000
    assert final['result']['document']['work']['targets']=={'NOx':2000,'PM10':1000}


@pytest.mark.parametrize(('wording','changes','maxima'),[
    ('버스장치 PM10은 대당 45kg인 걸로 바꿔줘.',{'candidate:버스장치:PM10':45},(4900,1675)),
    ('민원공장의 NOx 단위 감축값을 0.7톤으로 수정해줘.',{'candidate:민원공장:NOx':700},(5100,1690)),
    ('집진은 8곳까지만 가능하고 버스장치는 대당 3,500만원으로 올랐어.',
     {'candidate:집진:capacity':8,'candidate:버스장치:cost':35_000_000},(4800,1580)),
    ('버스장치 단가를 대당 3,200만원으로 변경하고 총예산은 6억원으로 낮춰줘.',
     {'candidate:버스장치:cost':32_000_000,'budget':600_000_000},(3600,1340)),
    ('집진 PM10 계수만 0.15톤으로 바꿔줘.',{'candidate:집진:PM10':150},(4900,1760)),
])
def test_existing_named_candidates_accept_grounded_edits_without_leaving_the_analysis(
        portfolio_with_two_maxima,wording,changes,maxima,monkeypatch):
    from clicomap.reporting.joint_targets_record import summary_columns

    calls=[]
    def verify(_prompt,data,_schema,**_options):
        assert data['question']==wording
        assert all(row['quote'] in wording for row in data['source_inputs'])
        assert {row['key']:row['value'] for row in data['source_inputs']}==changes
        calls.append(data)
        return {'input_ids':[row['id'] for row in data['source_inputs']]}
    monkeypatch.setattr(provider,'request_json',verify)
    baseline=portfolio_with_two_maxima
    config=provider.Connection('https://api.groq.com/openai/v1','test-model','test-key')
    state=send(baseline,wording,use_llm=True,config=config)
    assert state['route']=='joint_targets' and not state['clarification'] and len(calls)==1
    assert applied_ai_inputs(state)==len(changes)
    assert all(state['fields'][key]==value for key,value in changes.items())
    assert state['fields']['target:NOx']==2000 and state['fields']['target:PM10']==1000 and state['fields']['floor:민원공장']==1
    result=state['result']
    validate_result(result)
    plans=result['document']['work']['plans'][:2]
    assert tuple(plan['totals'][plan['primary']] for plan in plans)==maxima
    amendments=state['extraction']['candidate_amendments']
    assert {row['key']:row['value'] for row in amendments}==changes
    columns=summary_columns(result,record(result),amendments)
    assert any(row.label=='이번에 적용한 변경' for row in columns[0])
    if 'candidate:민원공장:NOx' in changes:
        assert 'candidate:민원공장:source_NOx' not in state['fields']
        assert state['fields']['candidate:민원공장:source_PM10']=='현장 산정서'


@pytest.mark.parametrize('wording',[
    '버스장치 PM10은 곳당 45kg입니다. 예산 6억원으로 바꿔줘.',
    '버스장치 PM10은 대당 45kg/년으로 바꿔줘.',
    '버스장치 PM10은 대당 45kg, 후속 상한은 12곳으로 해줘.',
    '버스장치 PM10은 대당 45kg이고 버스장치 PM10은 대당 55kg으로 적용해줘.',
    '버스장치 PM10을 대당 500g 늘리고 총예산은 6억원으로 바꿔줘.',
    '집진은 2.5곳 줄이고 총예산 6억원으로 바꿔줘.',
    '버스장치 단가를 대당 5,000만원 줄이고 총예산은 6억원으로 바꿔줘.',
    '총예산은 8억원 줄이고 버스장치 PM10은 대당 45kg으로 바꿔줘.',
])
def test_named_candidate_edits_hold_atomic_changes_on_conflicting_amounts_or_units(portfolio_with_two_maxima,wording):
    state=send(portfolio_with_two_maxima,wording)
    assert state['route']=='joint_targets' and state['clarification']
    assert state['fields']==portfolio_with_two_maxima['fields'] and state['result']==portfolio_with_two_maxima['result']


@pytest.mark.parametrize(('question','changes','maxima','formula'),[
    ('버스장치 PM10을 대당 5kg만큼 늘리고 집진 가능 수량을 2곳 줄여줘.',
     {'candidate:버스장치:PM10':25,'candidate:집진:capacity':10},(4900,1615),'20kg/대 + 5kg/대 = 25kg/대'),
    ('민원공장 NOx 감축계수를 10% 높여줘.',
     {'candidate:민원공장:NOx':550},(4950,1600),'500kg/곳 × 1.1 = 550kg/곳'),
    ('버스장치 단가를 대당 500만원 줄이고 총예산은 6억원으로 바꿔줘.',
     {'candidate:버스장치:cost':25_000_000,'budget':600_000_000},(4800,1450),'30,000,000원/대 − 5,000,000원/대 = 25,000,000원/대'),
    ('총예산은 1억원 줄이고 버스장치 PM10은 대당 45kg으로 바꿔줘.',
     {'budget':600_000_000,'candidate:버스장치:PM10':45},(4700,1415),'700,000,000원 − 100,000,000원 = 600,000,000원'),
])
def test_relative_candidate_and_budget_edits_use_existing_values(portfolio_with_two_maxima,monkeypatch,
                                                               question,changes,maxima,formula):
    from clicomap.reporting.joint_targets_record import summary_columns

    calls=[]
    def verify(_prompt,payload,_schema,**_options):
        calls.append(payload)
        assert {row['key']:row['value'] for row in payload['source_inputs']}==changes
        assert all(row['quote'] in question for row in payload['source_inputs'])
        return {'input_ids':[row['id'] for row in payload['source_inputs']]}

    monkeypatch.setattr(provider,'request_json',verify)
    config=provider.Connection('https://api.groq.com/openai/v1','test-model','test-key')
    state=send(portfolio_with_two_maxima,question,use_llm=True,config=config)
    assert len(calls)==1 and applied_ai_inputs(state)==len(changes) and not state['clarification']
    assert {key:state['fields'][key] for key in changes}==changes
    assert {key:state['fields'][key] for key in ('target:NOx','target:PM10')}=={'target:NOx':2000,'target:PM10':1000}
    result=state['result']
    validate_result(result)
    plans=result['document']['work']['plans'][:2]
    assert tuple(plan['totals'][plan['primary']] for plan in plans)==maxima
    inputs,equations,outputs=summary_columns(result,record(result),state['extraction']['candidate_amendments'])
    assert any(row.label=='이번에 적용한 변경' for row in inputs)
    assert any(row.label=='변경값 계산' and formula in row.expression for row in equations)
    assert len(outputs)==2


def test_candidate_draft_survives_history_and_resumes_with_only_the_missing_value(portfolio_with_two_maxima,tmp_path,monkeypatch):
    from clicomap.dashboard.conversation_history import HistoryStore,new_id

    calls=[]
    def verify(_prompt,payload,_schema,**_options):
        calls.append(payload)
        assert {row['key']:row['value'] for row in payload['source_inputs']}=={
            'budget':600_000_000,'candidate:버스장치:cost':25_000_000,'candidate:집진:capacity':10}
        assert all(row['quote'] in payload['question'] for row in payload['source_inputs'])
        assert payload['question'].endswith('확인 답변: 대당 2,500만원이요.')
        return {'input_ids':[row['id'] for row in payload['source_inputs']]}

    monkeypatch.setattr(provider,'request_json',verify)
    options=dict(use_llm=True,config=provider.Connection('https://api.groq.com/openai/v1','test-model','test-key'))
    baseline=portfolio_with_two_maxima
    initial='버스장치 단가를 곳당 500만원 줄이고 집진은 2곳 줄여줘. 총예산은 6억원으로 바꿔줘.'
    held=send(baseline,initial,**options)
    assert not calls and held['result']==baseline['result'] and held['fields']==baseline['fields']
    assert held['joint_input_draft']['focus']=='candidate:버스장치:cost'
    assert '앞서 적은 다른 조건' in held['clarification']['prompt']
    detour=send(held,'점심 메뉴 추천해줘.',**options)
    assert detour['joint_input_draft']==held['joint_input_draft'] and not calls
    path=tmp_path/'history.sqlite3'
    owner,thread=new_id(),new_id()
    HistoryStore(path).save(owner,thread,detour,{},detour['messages'])
    saved=HistoryStore(path).load(owner,thread)['state']
    wrong=send(saved,'곳당 2,500만원이요.',**options)
    assert wrong['fields']==baseline['fields'] and not calls
    resumed=send(wrong,'대당 2,500만원이요.',**options)
    assert len(calls)==1 and applied_ai_inputs(resumed)==3 and not resumed['clarification']
    assert resumed['fields']['candidate:집진:capacity']==10
    assert 'joint_input_draft' not in resumed
    canceled=send(held,'이번 변경 취소해줘.',**options)
    assert canceled['result']==baseline['result'] and 'joint_input_draft' not in canceled


@pytest.mark.parametrize(('answer','cost_quote','more'),[
    ('대당 2,500만원이요. 예산은 5억원으로 조정해줘.','대당 2,500만원이요',{'budget':500_000_000}),
    ('예산은 5억원으로 바꿔줘. 대당 2,500만원이요.','대당 2,500만원이요',{'budget':500_000_000}),
    ('예산은 5억이고 대당 2,500만원이요.','대당 2,500만원이요',{'budget':500_000_000}),
    ('예산 5억에 단가는 대당 2,500만원으로요.','단가는 대당 2,500만원으로요',{'budget':500_000_000}),
    ('예산은 5억원으로 하고 단가는 대당 2,500만원으로 해줘.',
     '단가는 대당 2,500만원으로 해줘',{'budget':500_000_000}),
    ('예산은 5억원으로요. 대당 2,500만원이요. PM10 하한은 해제해줘.',
     '대당 2,500만원이요',{'budget':500_000_000,'target:PM10':None}),
    ('2,500만원/대이고 예산은 5억원으로요.','2,500만원/대',{'budget':500_000_000}),
    ('대당 2,500만원이요. PM10 하한은 해제해줘.','대당 2,500만원이요',{'target:PM10':None}),
])
def test_confirmed_candidate_amount_and_independent_edit_apply_together(
        portfolio_with_two_maxima,monkeypatch,answer,cost_quote,more):
    source='집진은 2곳 줄이고 버스장치 단가를 곳당 2,500만원으로 바꿔줘.'
    expected={'candidate:버스장치:cost':25_000_000,'candidate:집진:capacity':10,**more}
    attempts=[]

    def verify(_prompt,payload,_schema,**_options):
        attempts.append(payload)
        received={row['key']:row for row in payload['source_inputs']}
        assert {key:row['value'] for key,row in received.items()}==expected
        assert received['candidate:버스장치:cost']['quote']==cost_quote
        assert payload['question']==source+'\n확인 답변: '+answer
        assert all(row['quote'] in payload['question'] for row in received.values())
        return {'input_ids':[row['id'] for row in received.values()]}

    monkeypatch.setattr(provider,'request_json',verify)
    opts=dict(use_llm=True,config=provider.Connection('https://api.groq.com/openai/v1','test-model','test-key'))
    held=send(portfolio_with_two_maxima,source,**opts)
    assert held['result']==portfolio_with_two_maxima['result'] and not attempts
    finished=send(held,answer,**opts)
    assert len(attempts)==1 and applied_ai_inputs(finished)==len(expected)
    assert {key:finished['fields'].get(key) for key in expected}==expected
    assert finished['result']!=held['result'] and not finished.get('joint_input_draft')
    validate_result(finished['result'])
    from clicomap.reporting.joint_targets_record import summary_columns

    result=finished['result']
    _,equations,_=summary_columns(result,record(result),finished['extraction']['candidate_amendments'])
    costs=[row.expression.split('\n비용 ')[1] for row in equations if '\n비용 ' in row.expression]
    assert len(costs)==2 and all('25,000,000' in cost and ' ≤ ' in cost for cost in costs)
    if more.get('budget'):
        assert all(cost.endswith(f"≤ {more['budget']:,}원") for cost in costs)


def test_wrong_typed_unit_keeps_valid_budget_edit_until_the_unit_is_fixed(portfolio_with_two_maxima):
    base=portfolio_with_two_maxima
    held=send(base,'집진은 2곳 줄이고 버스장치 단가를 곳당 2,500만원으로 바꿔줘.')
    wrong=send(held,'곳당 2,500만원입니다. 예산은 5억원으로 조정해줘.')
    assert wrong['result']==base['result'] and wrong['fields']==base['fields']
    assert wrong['joint_input_draft']['focus']=='candidate:버스장치:cost'
    assert wrong['joint_input_draft']['items']['budget']['value']==500_000_000
    final=send(wrong,'2,500만원/대요.')
    assert final['fields']['budget']==500_000_000 and final['fields']['candidate:버스장치:cost']==25_000_000
    assert final['fields']['candidate:집진:capacity']==10 and not final['clarification']


def test_two_different_amount_replies_keep_independent_budget_for_confirmation(portfolio_with_two_maxima):
    base=portfolio_with_two_maxima
    held=send(base,'집진은 2곳 줄이고 버스장치 단가를 곳당 2,500만원으로 바꿔줘.')
    conflicting=send(held,'대당 2,500만원이요. 예산은 5억원으로요. 대당 2,700만원이요.')
    assert conflicting['result']==base['result'] and '서로 다른 값' in conflicting['clarification']['prompt']
    assert conflicting['joint_input_draft']['focus']=='candidate:버스장치:cost'
    assert conflicting['joint_input_draft']['items']['budget']['value']==500_000_000
    final=send(conflicting,'대당 2,700만원이요.')
    assert final['fields']['budget']==500_000_000 and final['fields']['candidate:버스장치:cost']==27_000_000
    assert final['fields']['candidate:집진:capacity']==10 and not final['clarification']


@pytest.mark.parametrize('amount',['5억/대','5억원/년'])
def test_a_unit_cost_or_annual_amount_does_not_set_total_budget(portfolio_with_two_maxima,amount):
    base=portfolio_with_two_maxima
    held=send(base,'집진은 2곳 줄이고 버스장치 단가를 곳당 2,500만원으로 바꿔줘.')
    unresolved=send(held,f'예산은 {amount}이고 단가는 대당 2,500만원이요.')
    assert unresolved['result']==base['result'] and unresolved['fields']==base['fields']
    assert unresolved['joint_input_draft']['focus']=='budget'
    assert '기간 전체의 합계' in unresolved['clarification']['prompt']
    misleading=send(unresolved,'단가는 5억원이요.')
    assert misleading['result']==base['result'] and misleading['joint_input_draft']['focus']=='budget'
    final=send(misleading,'5억이요.')
    assert final['fields']['budget']==500_000_000 and final['fields']['candidate:버스장치:cost']==25_000_000
    assert final['fields']['candidate:집진:capacity']==10 and not final['clarification']


def test_available_funding_lower_estimate_is_never_reused_as_budget_ceiling(portfolio_with_two_maxima):
    base=portfolio_with_two_maxima
    held=send(base,'집진은 2곳 줄이고 버스장치 단가를 곳당 2,500만원으로 바꿔줘.')
    reviewed=send(held,'예산은 5억 이상 확보했고 단가는 대당 2,500만원이요.')
    assert reviewed['result']==base['result'] and reviewed['fields']==base['fields']
    assert reviewed['joint_input_draft']['items']['candidate:버스장치:cost']['value']==25_000_000
    assert reviewed['joint_input_draft']['focus']=='budget'
    assert '확보하신 예산' in reviewed['clarification']['prompt']


@pytest.mark.parametrize('answer',[
    '예산 5억 초과 지출 금지로 하지 말고. 대당 2,500만원이요.',
    '예산 4억에서 5억 사이로 하지 말고. 대당 2,500만원이요.',
    '예산 4억~5억/대. 대당 2,500만원이요.',
])
def test_cancelled_or_unit_scoped_bound_does_not_stage_either_endpoint(portfolio_with_two_maxima,answer):
    base=portfolio_with_two_maxima
    held=send(base,'집진은 2곳 줄이고 버스장치 단가를 곳당 2,500만원으로 바꿔줘.')
    reviewed=send(held,answer)
    assert reviewed['result']==base['result'] and reviewed['fields']==base['fields']
    assert reviewed['joint_input_draft']['focus']=='budget'
    staged=reviewed['joint_input_draft']['items']
    assert staged['candidate:버스장치:cost']['value']==25_000_000
    assert not any(key.startswith('budget') for key in staged)


@pytest.mark.parametrize(('answer','entered','costs','math'),[
    ('예산은 5억원 이하로 하고 단가는 대당 2,500만원으로 해줘.',
     {'budget':500_000_000,'budget_relation':'le'},(500_000_000,500_000_000),'≤ 500,000,000원'),
    ('예산은 5억원 미만. 대당 2,500만원이요.',
     {'budget':500_000_000,'budget_relation':'lt'},(475_000_000,475_000_000),'< 500,000,000원'),
    ('예산은 5억원 이상이고 단가는 대당 2,500만원이요.',
     {'budget':700_000_000,'budget_min':500_000_000,'budget_min_relation':'ge'},
     (700_000_000,700_000_000),'500,000,000원 ≤ 700,000,000원 ≤ 700,000,000원'),
    ('예산은 5억원까지 쓰고 단가는 대당 2,500만원으로요.',
     {'budget':500_000_000,'budget_relation':'le'},(500_000_000,500_000_000),'≤ 500,000,000원'),
    ('예산 5억 초과 6억 이하이고 대당 2,500만원이요.',
     {'budget':600_000_000,'budget_min':500_000_000,'budget_relation':'le','budget_min_relation':'gt'},
     (600_000_000,600_000_000),'500,000,000원 < 600,000,000원 ≤ 600,000,000원'),
    ('예산은 4억~5억원이고 단가는 대당 2,500만원이요.',
     {'budget':500_000_000,'budget_min':400_000_000,'budget_relation':'le','budget_min_relation':'ge'},
     (500_000_000,500_000_000),'400,000,000원 ≤ 500,000,000원 ≤ 500,000,000원'),
    ('예산은 4억원에서 5억원 사이로 비교해줘. 대당 2,500만원이요.',
     {'budget':500_000_000,'budget_min':400_000_000,'budget_relation':'le','budget_min_relation':'ge'},
     (500_000_000,500_000_000),'400,000,000원 ≤ 500,000,000원 ≤ 500,000,000원'),
    ('예산 5억원 초과 지출 금지하고 단가는 대당 2,500만원이요.',
     {'budget':500_000_000,'budget_relation':'le'},(500_000_000,500_000_000),'≤ 500,000,000원'),
    ('예산 5억원 이상 지출 금지. 대당 2,500만원이요.',
     {'budget':500_000_000,'budget_relation':'lt'},(475_000_000,475_000_000),'< 500,000,000원'),
])
def test_spend_bounds_pass_original_units_and_apply_to_each_plan(portfolio_with_two_maxima,answer,entered,costs,math):
    from clicomap.reporting.joint_targets_record import summary_columns

    held=send(portfolio_with_two_maxima,'집진은 2곳 줄이고 버스장치 단가를 곳당 2,500만원으로 바꿔줘.')
    final=send(held,answer)
    assert final['clarification'] is None
    assert {key:value for key,value in final['fields'].items() if key.startswith('budget')}==entered
    assert final['fields']['candidate:버스장치:cost']==25_000_000 and final['fields']['candidate:집진:capacity']==10
    result=final['result']
    validate_result(result)
    assert tuple(plan['cost'] for plan in result['document']['work']['plans'][:2])==costs
    _,equations,_=summary_columns(result,record(result),final['extraction']['candidate_amendments'])
    assert sum(math in equation.expression for equation in equations)==2
    if entered.get('budget_relation')=='lt':
        assert record(result)[2][-1].expression=='24,999,999원'


def test_budget_prohibition_evidence_includes_the_word_that_reverses_the_comparison(portfolio_with_two_maxima,monkeypatch):
    calls=[]
    source='총예산 상한 5억 초과 지출 금지. 대당 2,500만원이요.'

    def confirm(_prompt,payload,_schema,**_options):
        calls.append(payload)
        inputs={row['key']:row for row in payload['source_inputs']}
        assert inputs['budget']['value']==500_000_000 and inputs['budget_relation']['value']=='le'
        assert '초과 지출 금지' in inputs['budget_relation']['quote']
        assert all(row['quote'] in payload['question'] for row in inputs.values())
        return {'input_ids':[row['id'] for row in inputs.values()]}

    monkeypatch.setattr(provider,'request_json',confirm)
    opts=dict(use_llm=True,config=provider.Connection('https://api.groq.com/openai/v1','test-model','test-key'))
    held=send(portfolio_with_two_maxima,'집진은 2곳 줄이고 버스장치 단가를 곳당 2,500만원으로 바꿔줘.',**opts)
    final=send(held,source,**opts)
    assert len(calls)==1 and final['extraction']['interpreter']=='compatible_llm'
    assert final['fields']['budget_relation']=='le' and 'budget_min' not in final['fields']


def test_relative_limit_edit_keeps_its_relation_and_spending_floor_can_be_cleared(portfolio_with_two_maxima):
    final=send(portfolio_with_two_maxima,'예산 4억 이상 6억 미만, 최소비용으로 비교해줘.')
    assert final['fields']['budget_relation']=='lt' and final['fields']['budget_min']==400_000_000
    after=send(final,'예산 1억원 줄여줘.')
    assert after['fields']['budget_relation']=='lt' and after['fields']['budget']==500_000_000
    clear=send(after,'최소 지출 조건 해제해줘. 예산은 5억원으로요.')
    assert {key:value for key,value in clear['fields'].items() if key.startswith('budget')}=={'budget':500_000_000}
    assert not clear['clarification']


def test_empty_exclusive_spend_interval_has_no_plan_and_shows_the_entered_bounds(portfolio_with_two_maxima):
    final=send(portfolio_with_two_maxima,'예산 5억 초과 5억 이하로 각각 계산해줘.')
    result=final['result']
    validate_result(result)
    assert all(not plan['feasible'] for plan in result['document']['work']['plans'])
    assert '500,000,000원 < 비용 ≤ 500,000,000원' in record(result)[1][0].expression


@pytest.mark.parametrize(('question','amounts','maxima'),[
    ('예산 5억원일 때와 6억원일 때 NOx와 PM10 각각 최대 감축안을 비교해줘.',
     [500_000_000,600_000_000],[2100,1080,4000,1340]),
    ('예산 4억원과 5억원을 각각 적용하면 감축 결과가 얼마나 달라져?',
     [400_000_000,500_000_000],[None,None,2100,1080]),
    ('예산 5억원, 예산 6억원을 두 경우로 나눠 비교해줘.',
     [500_000_000,600_000_000],[2100,1080,4000,1340]),
    ('비교해줘. 예산 4억, 5억, 6억을 각각 적용해줘.',
     [400_000_000,500_000_000,600_000_000],[None,None,2100,1080,4000,1340]),
    ('예산 5억원 또는 6억원이면 각각 어떻게 달라져요?',
     [500_000_000,600_000_000],[2100,1080,4000,1340]),
    ('예산 5억이나 6억이면 나란히 보고 싶어요.',
     [500_000_000,600_000_000],[2100,1080,4000,1340]),
    ('예산 5 또는 6억원을 각각 비교해줘.',
     [500_000_000,600_000_000],[2100,1080,4000,1340]),
])
def test_common_policy_conditions_are_replayed_at_each_requested_budget(portfolio_with_two_maxima,question,amounts,maxima):
    from clicomap.dashboard.policy_workbench import context_facts
    from clicomap.reporting.joint_targets_record import columns,summary_columns

    state=send(portfolio_with_two_maxima,question)
    assert not state['clarification'] and state['fields']['budget_cases']==amounts
    assert state['fields']['budget']==700_000_000 and state['fields']['floor:민원공장']==1
    facts=dict(context_facts(state,RESOURCES['regions']))
    assert '예산' not in facts and facts['비교 예산 한도']==' · '.join(f'{amount:,}원' for amount in amounts)
    result=state['result']
    validate_result(result)
    work=result['document']['work']
    assert [plan['budget_case'] for plan in work['plans']]==[amount for amount in amounts for _ in range(2)]
    assert [plan.get('totals',{}).get(plan['primary']) for plan in work['plans']]==maxima
    assert all(plan['applied_minima']=={'NOx':2000,'PM10':1000} for plan in work['plans'])
    assert [row['예산 한도(원)'] for row in result['tables']['목표별 실행 조합']]==[plan['budget_case'] for plan in work['plans']]
    selected=columns(result,work['plans'][-1]['label'])
    _,equations,outputs=summary_columns(result,selected)
    assert any(f"≤ {amounts[-1]/1_000_000:g}백만원" in row.expression for row in equations)
    assert any(f"≤ {amounts[-1]:,}원" in row.expression for row in selected[1])
    assert all(output.label==equation.label for output,equation in zip(outputs,equations,strict=True))
    if len(amounts)==3:
        assert len(equations)==3 and all('PM10' in row.label for row in equations)


@pytest.mark.parametrize('wording',[
    '예산 5억원 또는 6억원으로 잡아줘.',
    '예산 5억원과 6억원 중 하나로 비교해줘.',
    '예산 5억원, 6억원으로 잡아줘.',
])
def test_joint_model_keeps_its_result_until_budget_choice_or_comparison_is_explicit(portfolio_with_two_maxima,wording):
    held=send(portfolio_with_two_maxima,wording)
    assert held['result']==portfolio_with_two_maxima['result'] and held['fields']==portfolio_with_two_maxima['fields']
    assert '어느 예산' in held['clarification']['prompt']
    final=send(held,'예산 5억원 또는 6억원을 각각 비교해줘.')
    assert not final['clarification'] and final['fields']['budget_cases']==[500_000_000,600_000_000]
    assert final['fields']['floor:민원공장']==1
    assert {plan['budget_case'] for plan in final['result']['document']['work']['plans']}=={500_000_000,600_000_000}


@pytest.mark.parametrize(('question','reply','changes'),[
    ('예산 6나 5억원 중 골라줘.','둘 다 비교해줘.',{'budget_cases':[600_000_000,500_000_000]}),
    ('예산 6억원 또는 5억원으로 잡아줘.','뒤 금액으로 해줘.',{'budget':500_000_000}),
    ('NOx 최소 2000 또는 1000kg, 예산은 6억원으로 적용해줘.','두 번째로요.',
     {'target:NOx':1000,'target:PM10':1000,'budget':600_000_000}),
    ('예산 6억원 또는 5억원으로 잡아줘.','첫 번째로 하고 NOx 최소 1.5톤으로 바꿔줘.',
     {'target:NOx':1500,'budget':600_000_000}),
    ('평가 기간은 2년 또는 1년으로 잡아줘. 예산은 6억원으로 적용해줘.','두 번째 기간으로요.',
     {'years':1,'target:NOx':2000,'budget':600_000_000}),
    ('NOx 감축 목표 2,000kg 이상 또는 1톤 이상으로 바꿔줘. 예산은 6억원으로 적용해줘.','두 번째 목표로요.',
     {'target:NOx':1000,'target:PM10':1000,'budget':600_000_000}),
    ('NOx 목표 2톤, 예산은 6억원. NOx 목표 1.5톤으로 해줘.','뒤 목표로 해줘.',
     {'target:NOx':1500,'target:PM10':1000,'budget':600_000_000}),
])
def test_joint_ordered_reply_uses_the_saved_candidates_and_preserves_staged_fields(portfolio_with_two_maxima,question,reply,changes):
    from clicomap.dashboard.conversation_history import snapshot

    held=send(portfolio_with_two_maxima,question)
    assert held['result']==portfolio_with_two_maxima['result']
    restored=snapshot(held,{},held['messages'])['state']
    final=send(restored,reply)
    assert not final['clarification'] and final['fields']['floor:민원공장']==1
    assert all(final['fields'][key]==value for key,value in changes.items())
    validate_result(final['result'])


def test_two_fully_stated_conflicts_preserve_independent_input_until_both_choices_are_made(portfolio_with_two_maxima):
    start=portfolio_with_two_maxima
    question='NOx 최소 2톤이요. 예산은 6억원이고, PM10 최소 1톤 또는 1,100kg도 적용해줘. NOx 최소 1.5톤으로요.'
    held=send(start,question)
    assert held['result']==start['result'] and held['joint_input_draft']['focus']=='target:NOx'
    assert held['joint_input_draft']['items']['budget']['value']==600_000_000
    assert held['joint_input_draft']['checks']['target:PM10']['limit_options']==[1000,1100]
    partial=send(held,'두 번째로요.')
    assert partial['result']==start['result'] and partial['joint_input_draft']['focus']=='target:PM10'
    assert partial['joint_input_draft']['items']['target:NOx']['value']==1500
    final=send(partial,'뒤 목표로 해줘.')
    assert not final['clarification']
    assert all(plan['applied_minima']=={'NOx':1500,'PM10':1100} for plan in final['result']['document']['work']['plans'])
    assert final['fields']['budget']==600_000_000 and final['fields']['floor:민원공장']==1
    validate_result(final['result'])


@pytest.mark.parametrize('statement',[
    'NOx 최소 2톤이 아니라 1톤으로 정하고 예산은 6억원으로 적용해줘.',
    'NOx 최소 1톤과 1,000kg은 같은 목표야. 예산은 6억원으로 적용해줘.',
    'NOx 최소 2톤이라고 했는데, 정정합니다. NOx 최소 1톤입니다. 예산은 6억원으로 적용해줘.',
])
def test_fully_stated_correction_or_equivalent_units_has_one_current_target(portfolio_with_two_maxima,statement):
    final=send(portfolio_with_two_maxima,statement)
    assert not final['clarification']
    assert final['fields']['target:NOx']==1000 and final['fields']['budget']==600_000_000
    assert all(plan['applied_minima']['NOx']==1000 for plan in final['result']['document']['work']['plans'])


def test_joint_opening_keeps_region_and_all_candidates_during_a_budget_choice():
    question=PREFIX+'예산 6 또는 5억원을 검토해줘. 최소 NOx 2톤과 PM10 1톤을 달성하고 싶어요. '+CANDIDATES
    held=send(None,question)
    assert held['route']=='joint_targets' and not held['result'] and held['joint_input_draft']['focus']=='budget'
    final=send(held,'두 번째로요.')
    assert not final['clarification'] and final['fields']['budget']==500_000_000
    assert final['fields']['region']=='11545' and final['fields']['target:PM10']==1000
    assert {name.split(':')[1] for name in final['fields'] if name.startswith('candidate:')}=={'민원공장','집진','버스장치'}
    validate_result(final['result'])


@pytest.mark.parametrize(('question','focus','reply','value','prompt'),[
    ('평가 기간은 2 또는 3년 중 하나로 잡아줘. 예산은 6억원으로 적용해줘.',
     'years','2년으로요.',2,'평가 기간'),
    ('NOx 최소 1000 또는 2000kg으로 바꿔줘. 예산은 6억원으로 적용해줘.',
     'target:NOx','1.5톤으로요.',1500,'NOx 최소 감축 목표'),
    ('예산 5나 6억원으로 잡아줘. 기간은 2년으로 적용해줘.',
     'budget','6억원으로요.',600_000_000,'어느 예산'),
])
def test_shared_unit_recheck_keeps_draft_conditions_and_binds_a_short_reply(
        portfolio_with_two_maxima,question,focus,reply,value,prompt):
    start=portfolio_with_two_maxima
    held=send(start,question)
    assert held['route']==start['route'] and held['result']==start['result']
    assert prompt in held['clarification']['prompt'] and held['joint_input_draft']['focus']==focus
    final=send(held,reply)
    assert 'joint_input_draft' not in final and final['fields'][focus]==value
    assert final['fields']['budget']==600_000_000
    assert final['fields']['years']==(1 if focus=='target:NOx' else 2)
    assert final['fields']['floor:민원공장']==1
    if final['fields']['years']==2:
        assert '민원공장 비용' in final['clarification']['prompt']
        assert all(not plan['feasible'] for plan in final['result']['document']['work']['plans'])
        final=send(final,CANDIDATES.replace('비교 기간 1년, 총사업비 기준.',
                                            '비교 기간 2년, 총사업비 기준. NOx 최소 2톤, PM10 최소 1톤.'))
        assert final['fields']['budget']==600_000_000 and final['fields']['years']==2
    assert not final['clarification']
    validate_result(final['result'])


def test_budget_comparison_grounding_preserves_list_during_a_cost_confirmation(portfolio_with_two_maxima,monkeypatch):
    calls=[]
    question='예산 4억, 5억, 6억을 각각 비교해줘. 대당 2,500만원이요.'

    def confirm(_prompt,payload,_schema,**_options):
        calls.append(payload)
        inputs={row['key']:row for row in payload['source_inputs']}
        assert inputs['budget_cases']['quote']=='예산 4억, 5억, 6억'
        assert inputs['budget_cases']['value']==[400_000_000,500_000_000,600_000_000]
        assert inputs['candidate:버스장치:cost']['value']==25_000_000
        assert all(row['quote'] in payload['question'] for row in inputs.values())
        return {'input_ids':[row['id'] for row in inputs.values()]}

    monkeypatch.setattr(provider,'request_json',confirm)
    opts=dict(use_llm=True,config=provider.Connection('https://api.groq.com/openai/v1','test-model','test-key'))
    held=send(portfolio_with_two_maxima,'집진은 2곳 줄이고 버스장치 단가를 곳당 2,500만원으로 바꿔줘.',**opts)
    result=send(held,question,**opts)
    assert len(calls)==1 and result['extraction']['interpreter']=='compatible_llm'
    assert len(result['result']['document']['work']['plans'])==6 and not result['clarification']


def test_one_budget_replaces_the_comparison_and_range_is_not_a_list(portfolio_with_two_maxima):
    state=send(portfolio_with_two_maxima,'예산 5억원과 6억원을 비교해줘.')
    held=send(state,'예산을 1억원 줄여줘.')
    assert held['fields']==state['fields'] and held['result']==state['result']
    assert '단일 예산' in held['clarification']['prompt']
    fixed=send(held,'예산은 4억원에서 5억원 사이로 비교해줘.')
    assert 'budget_cases' not in fixed['fields'] and fixed['fields']['budget_min']==400_000_000
    assert fixed['fields']['budget']==500_000_000 and fixed['fields']['budget_relation']=='le'
    validate_result(fixed['result'])


@pytest.mark.parametrize(('question','amounts'),[
    ('첫 번째 안만 5억 5천만원으로 바꿔줘. 두 번째 안은 그대로.',[550_000_000,600_000_000]),
    ('6억 안 예산을 6억 5천만원으로 올려줘.',[500_000_000,650_000_000]),
    ('첫째 안 5천만원만 늘려줘.',[550_000_000,600_000_000]),
    ('첫 안 예산 5억5천만원으로 해줘.',[550_000_000,600_000_000]),
    ('두 번째 안 5천만원 줄여줘. 그리고 1번 안은 4억원으로 바꿔줘.',[400_000_000,550_000_000]),
])
def test_scoped_budget_edit_retains_other_cases_and_shared_inputs(portfolio_with_two_maxima,question,amounts):
    state=send(portfolio_with_two_maxima,'예산 5억원과 6억원을 비교해줘.')
    original=deepcopy(state)
    final=send(state,question)
    assert state==original and final['fields']=={**state['fields'],'budget_cases':amounts}
    assert not final['clarification'] and final['extraction']['scope_changes']
    validate_result(final['result'])
    for amount in set(amounts)&set(state['fields']['budget_cases']):
        before=[p for p in state['result']['document']['work']['plans'] if p['budget_case']==amount]
        after=[p for p in final['result']['document']['work']['plans'] if p['budget_case']==amount]
        assert before==after


def test_case_only_industrial_cap_is_a_separate_constraint_with_a_numeric_record(portfolio_with_two_maxima):
    from clicomap.reporting.joint_targets_record import columns, summary_columns

    baseline=send(portfolio_with_two_maxima,'예산 5억원과 6억원을 비교해줘.')
    edited=send(baseline,'6억원 안은 그대로 두고 5억원 안의 산업시설만 세 곳 이내로 제한해줘.')
    assert edited['fields']=={**baseline['fields'],'budget_case:1:industry_cap':3}
    assert '산업시설 ≤ 3곳' in edited['result']['summary']
    plan=edited['result']['document']['work']['plans'][0]
    assert plan['site_count']==5 and plan['industry_count']==1
    applied,formula,outcome=summary_columns(edited['result'],columns(edited['result'],plan['label']))
    assert '산업시설 ≤ 3곳' in applied[1].expression
    assert '1 = 1 곳 ≤ 3곳' in formula[0].expression
    assert '2,100kg' in outcome[0].expression
    validate_result(edited['result'])
    tightened=send(edited,'5억원 안의 산업시설을 최대 0곳으로 제한해줘.')
    assert [p['feasible'] for p in tightened['result']['document']['work']['plans']]==[False,False,True,True]
    removed=send(tightened,'첫 번째 안의 산업시설 상한을 해제해줘.')
    assert removed['fields']==baseline['fields']
    assert removed['result']['metrics']==baseline['result']['metrics']


def test_scoped_confirmation_parks_the_amount_without_overwriting_the_active_comparison(portfolio_with_two_maxima,monkeypatch):
    state=send(portfolio_with_two_maxima,'예산 5억원과 6억원을 비교해줘.')
    calls=[]

    def approve(_prompt,payload,_schema,**_kwargs):
        calls.append(payload)
        assert all(item['quote'] in payload['question'] for item in payload['source_inputs'])
        return {'input_ids':[row['id'] for row in payload['source_inputs']]}

    monkeypatch.setattr(provider,'request_json',approve)
    opts=dict(use_llm=True,config=provider.Connection('https://api.groq.com/openai/v1','test-model','test-key'))
    held=send(state,'그 안만 5억 5천만원으로 바꿔줘. 1번 안의 전체 사업장 수는 4곳 이내로 제한해줘.',**opts)
    assert held['result']==state['result'] and held['fields']==state['fields'] and not calls
    assert len(held['clarification']['choices'])==2
    continued=send(held,'두 번째요.',**opts)
    assert not continued['clarification'] and applied_ai_inputs(continued)==2
    assert continued['history'][-1]['result']==state['result']
    assert continued['fields']=={**state['fields'],'budget_cases':[500_000_000,550_000_000],'budget_case:1:site_cap':4}
    items={row['key']:row for row in calls[0]['source_inputs']}
    assert items['budget_case:2:budget']['scope_quote']=='두 번째요'
    assert '그 안만' in items['budget_case:2:budget']['quote']
    alternate=send(held,'예산 6억원 안으로요.',**opts)
    assert alternate['fields']==continued['fields'] and not alternate['clarification']
    validate_result(continued['result'])


@pytest.mark.parametrize('question',[
    '첫 번째 안만 최소비용으로 다시 계산해줘. 두 번째 안은 기존 기준 그대로.',
    '첫 번째 안만 NOx 최대가 아니라 최소비용으로 봐줘. 두 번째 안은 그대로.',
])
def test_case_purpose_only_replaces_the_intended_objective(portfolio_with_two_maxima,question):
    from clicomap.reporting.joint_targets_record import columns,summary_columns

    state=send(portfolio_with_two_maxima,'예산 5억원과 6억원을 비교해줘.')
    result=send(state,question)
    assert not result['clarification'] and result['fields']=={**state['fields'],'budget_case:1:decision':'min_cost'}
    edited=result['result']
    work=edited['document']['work']
    assert len(work['plans'])==3 and work['plans'][0]['cost']==490_000_000
    assert work['plans'][1:]==state['result']['document']['work']['plans'][2:]
    assert '→' not in edited['summary'] and '최소 비용 NOx 2,100kg' in edited['summary']
    _,formulas,outputs=summary_columns(edited,columns(edited,work['plans'][0]['label']))
    assert '최소 비용' in formulas[0].label and 'NOx 감축 최대' in formulas[1].label
    assert '490 백만원 ≤ 500백만원' in formulas[0].expression and '490,000,000원' in outputs[0].expression
    validate_result(edited)


@pytest.mark.parametrize(('question','key','value','max_nox'),[
    ('5억원 안은 NOx 최소 1.5톤만 적용하고, 6억원 안은 기존 목표로 비교해줘.','budget_case:1:target:NOx',1500,4000),
    ('6억원 안의 PM10 목표를 800kg으로 낮춰줘. 5억원 안은 기존 조건 그대로.','budget_case:2:target:PM10',800,4700),
    ('6억원 안의 PM10 목표를 해제해줘.','budget_case:2:target:PM10',None,4700),
])
def test_case_target_has_a_separate_threshold_and_arithmetic(portfolio_with_two_maxima,question,key,value,max_nox):
    from clicomap.reporting.joint_targets_record import columns,summary_columns

    state=send(portfolio_with_two_maxima,'예산 5억원과 6억원을 비교해줘.')
    final=send(state,question)
    assert not final['clarification'] and final['fields']=={**state['fields'],key:value}
    document=final['result']
    work=document['document']['work']
    plans=work['plans']
    assert plans[2]['totals']['NOx']==max_nox and '→' not in document['summary']
    _,formulas,outputs=summary_columns(document,columns(document,plans[2]['label']))
    assert f'{max_nox:,}kg' in outputs[1].expression
    if value==800:
        assert '960 kg ≥ 목표 800kg' in formulas[1].expression and '목표 1,000kg' in formulas[0].expression
    if value is None:
        assert 'PM10' not in work['case_profiles'][1]['targets']
        assert plans[2]['totals']['PM10']==960
    validate_result(document)


def test_different_case_evidence_holds_only_the_case_that_needs_it(portfolio_with_two_maxima):
    state=send(portfolio_with_two_maxima,'예산 5억원과 6억원을 비교해줘.')
    reply=send(state,'두 번째 안은 SOx 최대화로 다시 계산해줘.')
    assert '600,000,000원 안' in reply['clarification']['prompt'] and 'SOx' in reply['clarification']['prompt']
    work=reply['result']['document']['work']
    assert work['plans'][0]['feasible'] and work['plans'][-1]['blocking'] and not work['plans'][-1]['feasible']
    assert work['plans'][0]['totals']['SOx'] is None
    validate_result(reply['result'])


@pytest.mark.parametrize(('question','confirmation','key','value','prompt'),[
    ('6억원 안은 NOx 최대화와 최소비용으로 계산해줘.','최소비용으로요','budget_case:2:decision','min_cost','2번 안의 비교 기준'),
    ('6억원 안은 NOx 최대화와 최소비용으로 계산해줘.','2번이요','budget_case:2:decision','min_cost','2번 안의 비교 기준'),
    ('6억원 안의 PM10 목표를 낮춰줘.','800kg으로요','budget_case:2:target:PM10',800,'2번 안의 PM10 최소 감축량'),
    ('첫 번째 안의 NOx 하한을 바꾸고 싶어요.','1.5톤이요','budget_case:1:target:NOx',1500,'1번 안의 NOx 최소 감축량'),
])
def test_short_clarification_is_only_applied_to_the_awaited_case(portfolio_with_two_maxima,monkeypatch,question,confirmation,key,value,prompt):
    state=send(portfolio_with_two_maxima,'예산 5억원과 6억원을 비교해줘.')
    calls=[]

    def approve(_prompt,payload,_schema,**_kwargs):
        calls.append(payload)
        [item]=payload['source_inputs']
        assert item['key']==key and item['value']==value
        assert item['quote'] in question and item['value_quote'] in confirmation
        assert item['quote'] in payload['question'] and item['value_quote'] in payload['question']
        return {'input_ids':[item['id']]}

    monkeypatch.setattr(provider,'request_json',approve)
    opts=dict(use_llm=True,config=provider.Connection('https://api.groq.com/openai/v1','test-model','test-key'))
    pending=send(state,question,**opts)
    assert prompt in pending['clarification']['prompt'] and pending['result']==state['result'] and not calls
    final=send(pending,confirmation,**opts)
    assert final['fields']=={**state['fields'],key:value} and not final['clarification']
    assert applied_ai_inputs(final)==1 and len(calls)==1
    validate_result(final['result'])


def test_copy_distinguishes_equal_budgets_and_their_input_proofs(portfolio_with_two_maxima):
    from clicomap.reporting.joint_targets_record import columns,summary_columns

    state=send(portfolio_with_two_maxima,'예산 5억원과 6억원을 비교해줘.')
    question='첫 번째 안을 하나 복사해서 예산은 5억원 그대로 두고 산업시설 상한만 0곳인 세 번째 안도 비교해줘.'
    answer=send(state,question)
    assert answer['fields']=={**state['fields'],'budget_cases':[500_000_000,600_000_000,500_000_000],
                              'budget_case:3:industry_cap':0}
    doc=answer['result']
    validate_result(doc)
    work=doc['document']['work']
    assert [plan['case_index'] for plan in work['plans']]==[1,1,2,2,3,3]
    assert len({plan['label'] for plan in work['plans']})==6
    assert [plan['feasible'] for plan in work['plans']]==[True,True,True,True,False,False]
    assert '1번 안 · 500,000,000원' in doc['summary'] and '3번 안 · 500,000,000원' in doc['summary']
    applied,formula,result=summary_columns(doc,columns(doc,work['plans'][-1]['label']))
    assert '산업시설 ≤ 0곳' in applied[-1].expression
    assert '산업시설 ≤ 0곳' in formula[-1].expression and '민원공장 ≥ 1곳' in formula[-1].expression
    assert result[0].label.startswith('1번 안') and result[-1].label.startswith('3번 안')
    assert [row['비교안'] for row in doc['tables']['목표별 실행 조합']][-2:]==['3번 안']*2
    assert len({row['비교안'] for row in doc['tables']['후보별 비용과 감축 기여']})==2


def test_copy_inherits_overrides_then_changes_only_its_own_values(portfolio_with_two_maxima):
    state=send(portfolio_with_two_maxima,'예산 5억원과 6억원을 비교해줘.')
    state=send(state,'첫 번째 안은 PM10 목표를 800kg으로 낮춰줘.')
    cloned=send(state,'첫 번째 안을 복사해서 예산만 5억 5천만원으로 세 번째 안을 추가해줘.')
    assert cloned['fields']=={**state['fields'],'budget_cases':[500_000_000,600_000_000,550_000_000],
                              'budget_case:3:target:PM10':800}
    assert cloned['extraction']['scope_changes'][0]['value']==1
    revised=send(cloned,'3번 안의 PM10 목표를 900kg으로 바꿔줘.')
    assert revised['fields']['budget_case:1:target:PM10']==800 and revised['fields']['budget_case:3:target:PM10']==900
    assert '최대 세 개' in send(revised,'3번 안을 복사해줘.')['clarification']['prompt']
    validate_result(revised['result'])


def test_equal_budget_and_threshold_can_be_entered_together(portfolio_with_two_maxima):
    state=send(portfolio_with_two_maxima,'예산 5억원과 6억원을 비교해줘.')
    answer=send(state,'두 번째 안은 예산도 5억원으로 맞추고 PM10 하한만 800kg으로 설정해줘. 첫 번째 안은 기존 조건 그대로.')
    assert not answer['clarification'] and answer['fields']=={**state['fields'],'budget_cases':[500_000_000]*2,
                                                            'budget_case:2:target:PM10':800}
    doc=answer['result']
    assert [plan['totals']['NOx'] for plan in doc['document']['work']['plans'][::2]]==[2100,3100]
    assert '→' not in doc['summary']
    validate_result(doc)


def test_duplicate_amount_asks_only_for_the_matching_cases_and_checks_the_selected_label(portfolio_with_two_maxima,monkeypatch):
    state=send(portfolio_with_two_maxima,'예산 5억원과 6억원을 비교해줘.')
    state=send(state,'첫 번째 안을 복사해줘.')
    calls=[]

    def approve(_prompt,payload,_schema,**_kwargs):
        calls.append(payload)
        [item]=payload['source_inputs']
        assert item['key']=='budget_case:3:target:PM10' and item['value']==800
        assert item['quote'] in payload['question'] and item['scope_quote'] in payload['question']
        return {'input_ids':[item['id']]}

    monkeypatch.setattr(provider,'request_json',approve)
    opts=dict(use_llm=True,config=provider.Connection('https://api.groq.com/openai/v1','test-model','test-key'))
    held=send(state,'5억원 안의 PM10 목표를 800kg으로 낮춰줘.',**opts)
    assert held['clarification']['choices']==['1번 안 · 500,000,000원','3번 안 · 500,000,000원']
    assert held['result']==state['result'] and not calls
    ambiguous=send(held,'3번 안 · 600,000,000원',**opts)
    assert ambiguous['result']==state['result'] and not calls
    applied=send(ambiguous,'3번 안 · 500,000,000원',**opts)
    assert not applied['clarification'] and applied_ai_inputs(applied)==1 and len(calls)==1
    assert applied['fields']=={**state['fields'],'budget_case:3:target:PM10':800}
    validate_result(applied['result'])


@pytest.fixture
def comparison_with_three_cases(portfolio_with_two_maxima):
    state=send(portfolio_with_two_maxima,'예산 5억원과 6억원을 비교해줘.')
    state=send(state,'첫 번째 안은 PM10 목표를 800kg으로 낮춰줘.')
    return send(state,'첫 번째 안을 하나 복사해서 예산은 5억원 그대로 두고 산업시설 상한만 0곳인 세 번째 안도 비교해줘.')


@pytest.mark.parametrize('question',[
    '2번 안을 지워줘. 1번 안과 3번 안은 남겨줘.',
    '2번 안은 제외해주세요.',
    '1번과 3번만 비교해줘.',
])
def test_excluded_case_is_archived_and_surviving_overrides_follow_the_case(comparison_with_three_cases,question):
    state=comparison_with_three_cases
    result=send(state,question)
    updated=result['fields']
    assert result['history'][-1]['result']==state['result'] and not result['clarification']
    assert updated['budget_cases']==[500_000_000,500_000_000]
    assert updated['budget_case:1:target:PM10']==updated['budget_case:2:target:PM10']==800
    assert updated['budget_case:2:industry_cap']==0 and 'budget_case:3:industry_cap' not in updated
    assert [p['feasible'] for p in result['result']['document']['work']['plans']]==[True,True,False,False]
    assert '기존 3번 안 → 현재 2번 안' in result['messages'][-1]['content']
    validate_result(result['result'])


def test_keep_a_single_case_reuses_its_effective_budget_targets_and_constraints(comparison_with_three_cases):
    from clicomap.reporting.joint_targets_record import columns,summary_columns

    state=comparison_with_three_cases
    revised=send(state,'3번 안만 남겨줘.')
    fields=revised['fields']
    assert not revised['clarification'] and 'budget_cases' not in fields and not any(key.startswith('budget_case:') for key in fields)
    assert fields['budget']==500_000_000 and fields['industry_cap']==0 and fields['target:PM10']==800
    result=revised['result']
    assert not any(plan['feasible'] for plan in result['document']['work']['plans'][:2])
    inputs,formulas,outputs=summary_columns(result,columns(result))
    assert any('산업시설 ≤ 0곳' in row.expression for row in inputs)
    assert any('산업시설 ≤ 0곳' in row.expression and '민원공장 ≥ 1곳' in row.expression for row in formulas)
    assert all('불가' in row.expression for row in outputs)
    validate_result(result)


def test_exclusion_conflict_keeps_calculation_until_the_user_corrects_it(comparison_with_three_cases):
    state=comparison_with_three_cases
    held=send(state,'1번 안을 빼고 1번과 2번만 남겨줘.')
    assert held['result']==state['result'] and '서로 겹쳐요' in held['clarification']['prompt']
    answered=send(held,'1번과 2번만 남겨줘.')
    assert answered['fields']['budget_cases']==[500_000_000,600_000_000] and not answered['clarification']
    preserve=send(state,'3번 안은 남겨줘.')
    assert preserve['fields']==state['fields'] and preserve['result']==state['result']
    assert '제외할 안의 번호' in preserve['clarification']['prompt']
    restricted=send(state,'5억원 안 하나를 비교에서 빼줘. 3번 안은 남겨줘.')
    assert restricted['result']==state['result'] and restricted['clarification']['choices']==['1번 안 · 500,000,000원']


def test_same_budget_removal_confirms_only_the_matching_case_before_using_groq(comparison_with_three_cases,monkeypatch):
    calls=[]

    def approve(_prompt,payload,_schema,**_kwargs):
        [item]=payload['source_inputs']
        calls.append(item)
        assert item['key']=='budget_case:3:remove' and item['value'] is True and item['scope_quote'] in payload['question']
        return {'input_ids':[item['id']]}

    monkeypatch.setattr(provider,'request_json',approve)
    opts=dict(use_llm=True,config=provider.Connection('https://api.groq.com/openai/v1','test-model','test-key'))
    state=comparison_with_three_cases
    held=send(state,'5억원 안 하나를 비교에서 빼줘.',**opts)
    assert not calls and held['result']==state['result']
    assert held['clarification']['choices']==['1번 안 · 500,000,000원','3번 안 · 500,000,000원']
    revised=send(held,'3번 안 · 500,000,000원',**opts)
    assert len(calls)==1 and applied_ai_inputs(revised)==1
    assert revised['fields']['budget_cases']==[500_000_000,600_000_000]
    validate_result(revised['result'])


@pytest.mark.parametrize('question',[
    '1번 안을 기준으로 3번 안과 무엇이 달라졌는지 보여줘.',
    '3번 안이 1번 안보다 어떤 조건과 결과 차이가 있어?',
])
def test_case_difference_answers_with_calculated_conditions_and_holds_the_original(comparison_with_three_cases,question):
    state=comparison_with_three_cases
    review=send(state,question)
    assert review['fields']==state['fields'] and review['result']==state['result'] and not review['clarification']
    answer=review['messages'][-1]['content']
    assert '산업시설 상한 · 상한 없음 → 0곳' in answer and 'NOx 감축 최대 · 3,100kg → 입력 조건 내 불가' in answer
    assert '예산 한도 ·' not in answer and 'PM10 최소 감축 ·' not in answer


@pytest.mark.parametrize('question',['방금 뺀 안 다시 넣어줘.','빼기 전 2번 안을 새 안으로 복원해줘.',
                                    '빼기 전 2번 안을 복원해서 현재 안들과 비교해줘.','제외 전 2번 안을 다시 추가해줘.'])
def test_restore_excluded_case_appends_its_old_values_and_leaves_current_edits_in_place(comparison_with_three_cases,question):
    s=send(comparison_with_three_cases,'2번 안을 지워줘. 1번 안과 3번 안은 남겨줘.')
    s=send(s,'첫 번째 안의 PM10 목표를 900kg으로 바꿔줘.')
    final=send(s,question)
    assert not final['clarification'] and final['history'][-1]['result']==s['result']
    assert final['fields']=={**s['fields'],'budget_cases':[500_000_000,500_000_000,600_000_000]}
    assert final['fields']['budget_case:1:target:PM10']==900 and final['fields']['budget_case:2:industry_cap']==0
    assert final['joint_case_history']['restored']==[2]
    works=final['result']['document']['work']
    assert works['case_profiles'][2]['targets']['PM10']==1000 and works['plans'][-2]['totals']['NOx']==4000
    assert final['extraction']['case_restore_notice']=='제외 전 2번 안의 조건을 현재 3번 안으로 추가했습니다.'
    assert send(final,question)['result']==final['result']
    validate_result(final['result'])


def test_restoration_from_a_single_case_does_not_apply_its_cap_to_the_old_alternative(comparison_with_three_cases):
    from clicomap.reporting.joint_targets_record import columns,summary_columns

    state=send(comparison_with_three_cases,'3번 안만 남겨줘.')
    answer=send(state,'빼기 전 2번 안을 새 안으로 복원해줘.')
    assert not answer['clarification'] and answer['fields']['industry_cap']==0
    assert answer['fields']['budget_cases']==[500_000_000,600_000_000]
    assert answer['fields']['budget_case:2:industry_cap'] is None
    assert answer['fields']['target:PM10']==800 and answer['fields']['budget_case:2:target:PM10']==1000
    document=answer['result']
    plans=document['document']['work']['plans']
    assert [plan['feasible'] for plan in plans]==[False,False,True,True]
    applied,formula,_=summary_columns(document,columns(document,plans[2]['label']))
    assert any('산업시설 상한 없음' in row.expression for row in applied)
    assert '산업시설 ≤ 0곳' in formula[0].expression and '산업시설 ≤ 0곳' not in formula[1].expression
    validate_result(document)


def test_restore_asks_about_multiple_exclusions_and_accepts_the_number_after_save(comparison_with_three_cases,monkeypatch):
    from clicomap.dashboard.conversation_history import snapshot

    state=send(comparison_with_three_cases,'3번 안만 남겨줘.')
    state=send(state,'제외한 안을 다시 넣어줘.')
    assert state['clarification']['choices']==['1번 안 · 500,000,000원','2번 안 · 600,000,000원']
    stored=snapshot(state,{},state['messages'])['state']
    calls=[]

    def approve(_prompt,payload,_schema,**_kwargs):
        [item]=payload['source_inputs']
        calls.append(item)
        assert item['key']=='case_history:historical' and item['value']==2
        assert item['quote'] in payload['question'] and item['scope_quote'] in payload['question']
        return {'input_ids':[item['id']]}

    monkeypatch.setattr(provider,'request_json',approve)
    opts=dict(use_llm=True,config=provider.Connection('https://api.groq.com/openai/v1','test-model','test-key'))
    final=send(stored,'2번 안 · 600,000,000원',**opts)
    assert len(calls)==1 and not final['clarification'] and applied_ai_inputs(final)==1
    assert final['fields']['budget_cases']==[500_000_000,600_000_000]
    validate_result(final['result'])


def test_restore_rechecks_shared_costs_before_combining_and_review_preserves_both_records(comparison_with_three_cases):
    s=send(comparison_with_three_cases,'2번 안을 지워줘. 1번 안과 3번 안은 남겨줘.')
    updated=send(s,'버스장치 단가는 대당 2,500만원으로 바꿔줘.')
    assert updated['fields']['candidate:버스장치:cost']==25_000_000
    held=send(updated,'방금 뺀 안 다시 넣어줘.')
    assert held['result']==updated['result'] and '공통 계산 조건이 달라요' in held['messages'][-1]['content']
    reviewed=send(s,'지금 2번 안과 제외한 안은 조건이 어떻게 달라?')
    assert reviewed['result']==s['result'] and reviewed['fields']==s['fields'] and reviewed['extraction']['read_only']
    answer=reviewed['messages'][-1]['content']
    assert '현재 2번 안 500,000,000원 → 제외 전 2번 안 600,000,000원' in answer
    assert '산업시설 상한 · 0곳 → 상한 없음' in answer and '입력 조건 내 불가 → 4,000kg' in answer
    changed_review=send(updated,'제외 전 2번 안과 지금 1번 안의 조건 차이 알려줘.')
    assert changed_review['result']==updated['result']
    response=changed_review['messages'][-1]['content']
    assert '제외 전 2번 안 600,000,000원 → 현재 1번 안 500,000,000원' in response
    assert '버스장치 단가 · 30,000,000원 → 25,000,000원' in response and '계산값을 표시했습니다' in response
    mixed=send(updated,'제외 전 2번 안을 현재 단가로 복원해줘.')
    assert mixed['fields']['budget_cases']==[500_000_000,500_000_000,600_000_000]
    assert '현재 공통 단가 적용' in mixed['messages'][-1]['content']
    assert 'budget_case:3:candidate:버스장치:cost' not in mixed['fields']
    assert mixed['result']['seal']!=updated['result']['seal']


@pytest.mark.parametrize('question',[
    '제외 전 2번 안을 예산 5억 5천만원으로 바꿔서 다시 추가해줘.',
    '뺀 안을 5.5억원으로 다시 넣어줘.',
])
def test_restore_changes_the_appended_budget_only(comparison_with_three_cases,question):
    from clicomap.planning.joint_targets import budget_case_fields

    state=send(comparison_with_three_cases,'2번 안을 지워줘. 1번 안과 3번 안은 남겨줘.')
    answer=send(state,question)
    assert answer['fields']['budget_cases']==[500_000_000,500_000_000,550_000_000]
    assert answer['fields']['budget_case:1:target:PM10']==800
    assert budget_case_fields(answer['fields'],3)['target:PM10']==1000
    assert '예산 600,000,000원 → 550,000,000원' in answer['messages'][-1]['content']
    assert answer['history'][-1]['result']==state['result']


def test_restore_keeps_budget_through_price_choice_and_uses_the_case_price_in_proof(comparison_with_three_cases):
    from clicomap.reporting.joint_targets import validate_result
    from clicomap.reporting.joint_targets_record import columns, summary_columns

    reduced=send(comparison_with_three_cases,'2번 안을 지워줘. 1번 안과 3번 안은 남겨줘.')
    updated=send(reduced,'버스장치 단가는 대당 2,500만원으로 바꿔줘.')
    staged=send(updated,'제외 전 2번 안을 예산 5억 5천만원으로 바꿔서 다시 넣어줘.')
    assert staged['result']==updated['result'] and staged['fields']==updated['fields']
    assert staged['clarification']['choices']==['현재 공통 단가','기록 단가']
    assert '30,000,000원 → 25,000,000원' in staged['clarification']['prompt']
    response=send(staged,'당시 단가로요.')
    assert response['fields']['budget_cases'][-1]==550_000_000
    assert response['fields']['budget_case:3:candidate:버스장치:cost']==30_000_000
    assert response['fields']['candidate:버스장치:cost']==25_000_000
    result=response['result']
    validate_result(result)
    plan=next(plan for plan in result['document']['work']['plans'] if plan.get('budget_case')==550_000_000)
    detailed=columns(result,plan['label'])
    applied,equations,outputs=summary_columns(result,detailed)
    assert any('버스장치 단가 25,000,000원' in row.expression for row in applied)
    assert any('버스장치 단가 30,000,000원' in row.expression for row in applied)
    assert any('30' in row.expression and row.label==outputs[-1].label for row in equations)
    rows=result['tables']['후보별 비용과 감축 기여']
    assert any(row['예산 한도(원)']==550_000_000 and row['후보']=='버스장치' and row['비용(원)']==row['선택 물량']*30_000_000 for row in rows)
    next_change=send(response,'버스장치 단가는 대당 2천만원으로 바꿔줘.')
    assert next_change['fields']['candidate:버스장치:cost']==20_000_000
    assert next_change['fields']['budget_case:3:candidate:버스장치:cost']==30_000_000
    period_change=send(response,'평가 기간은 2년으로 바꿔줘.')
    assert period_change['fields']['years']==2
    assert not any(key.endswith(':cost') for key in period_change['fields'])


def test_restore_rejects_unrecognized_edits_and_does_not_mix_incompatible_bases(comparison_with_three_cases):
    reduced=send(comparison_with_three_cases,'2번 안을 지워줘. 1번 안과 3번 안은 남겨줘.')
    rejected=send(reduced,'제외 전 2번 안은 예산 5억 5천만원 말고 다시 추가해줘.')
    assert rejected['result']==reduced['result'] and rejected['fields']==reduced['fields']
    revised=send(reduced,'평가 기간은 2년으로 바꿔줘.')
    assert revised['fields']['years']==2
    held=send(revised,'제외 전 2번 안을 현재 단가로 복원해줘.')
    assert held['result']==revised['result'] and held['fields']==revised['fields']
    assert '공통 계산 조건이 달라요' in held['messages'][-1]['content']


def test_older_exclusion_can_be_restored_using_the_archived_record_and_scope_receipt(comparison_with_three_cases):
    state=send(comparison_with_three_cases,'2번 안을 지워줘. 1번 안과 3번 안은 남겨줘.')
    state.pop('joint_case_history')
    answer=send(state,'방금 뺀 안 다시 넣어줘.')
    assert not answer['clarification'] and answer['fields']['budget_cases'][-1]==600_000_000
    assert answer['joint_case_history']['restored']==[2]


@pytest.mark.parametrize('answer',[
    '0.55톤/곳입니다. 예산은 6억원으로 바꿔줘.',
    '예산은 6억원으로 바꿔줘. 0.55톤/곳입니다.',
])
def test_missing_coefficient_accepts_tonnes_with_a_budget_edit_and_shows_the_conversion(separate_without_minima,answer):
    from clicomap.reporting.joint_targets_record import summary_columns

    held=send(separate_without_minima,'산업 민원공장: NOx 미확보.')
    assert '민원공장 NOx 계수' in held['clarification']['prompt']
    final=send(held,answer)
    assert final['fields']['budget']==600_000_000 and final['fields']['candidate:민원공장:NOx']==550
    assert final['result']!=held['result'] and not final['clarification']
    columns=summary_columns(final['result'],record(final['result']),final['extraction']['candidate_amendments'])
    assert any('0.55톤/곳 × 1,000kg/톤 = 550kg/곳' in row.expression for row in columns[1])


def test_wrong_coefficient_unit_retains_a_separate_edit_without_changing_the_partial_result(separate_without_minima):
    held=send(separate_without_minima,'산업 민원공장: NOx 미확보.')
    invalid=send(held,'0.55톤/대입니다. 예산은 6억원으로 바꿔줘.')
    assert invalid['result']==held['result'] and invalid['fields']==held['fields']
    assert invalid['joint_input_draft']['items']['budget']['value']==600_000_000
    assert 'kg/곳' in invalid['clarification']['prompt']
    final=send(invalid,'곳당 0.55톤이요.')
    assert final['fields']['budget']==600_000_000 and final['fields']['candidate:민원공장:NOx']==550
    assert not final['clarification']


def test_relative_budget_and_cost_do_not_reuse_a_different_cost_scope(portfolio_with_two_maxima):
    before=portfolio_with_two_maxima
    held=send(before,'공공지원금 기준으로 총예산은 1억원 줄이고 버스장치 단가도 대당 500만원 낮춰줘.')
    assert held['fields']==before['fields'] and held['result']==before['result']
    assert set(held['joint_input_draft']['checks'])=={'budget','candidate:버스장치:cost'}
    assert held['joint_input_draft']['items']['scope']['value']=='public'


def test_relative_edit_can_halve_a_named_cost_and_keeps_the_other_change(portfolio_with_two_maxima):
    before=portfolio_with_two_maxima
    final=send(before,'버스장치는 총 설치비가 아니라 기존 대당 단가를 절반으로 하고 집진은 2곳 줄여줘.')
    assert final['fields']['candidate:버스장치:cost']==15_000_000
    assert final['fields']['candidate:집진:capacity']==10 and not final['clarification']
    amendment=next(row for row in final['extraction']['candidate_amendments'] if row['key'].endswith(':cost'))
    assert amendment['operation']==dict(action='scale',base=30_000_000,operand=.5,unit='원/대')


def test_spaced_candidate_name_matches_without_replacing_the_original_quote(portfolio_with_two_maxima):
    final=send(portfolio_with_two_maxima,'버스 장치 PM10을 대당 5kg 높이고 총예산은 6억원으로 바꿔줘.')
    assert final['fields']['candidate:버스장치:PM10']==25 and final['fields']['budget']==600_000_000
    assert any(item['quote'].startswith('버스 장치 PM10') for item in final['extraction']['candidate_amendments'])


@pytest.mark.parametrize('accepted',[True,False])
def test_reference_proposal_is_grounded_and_needs_confirmation(portfolio_with_two_maxima,monkeypatch,accepted):
    from clicomap.reporting.joint_targets_record import summary_columns

    calls=[]
    def propose(_prompt,payload,_schema,**_options):
        calls.append(payload)
        if 'reference' in payload:
            assert payload['reference']=='버스에 다는 장치의'
            assert [row['candidate'] for row in payload['candidates']]==['버스장치']
            return {'candidate':'버스장치','quote':payload['reference'] if accepted else '인용 불일치'}
        assert {row['key']:row['value'] for row in payload['source_inputs']}=={
            'budget':600_000_000,'candidate:집진:capacity':10,'candidate:버스장치:PM10':25}
        assert '버스에 다는 장치의' in payload['question']
        return {'input_ids':[row['id'] for row in payload['source_inputs']]}

    monkeypatch.setattr(provider,'request_json',propose)
    opts=dict(use_llm=True,config=provider.Connection('https://api.groq.com/openai/v1','test-model','test-key'))
    base=portfolio_with_two_maxima
    held=send(base,'집진은 2곳 줄이고 버스에 다는 장치의 PM10 감축계수를 대당 5kg 높이고 예산은 6억원으로 조정해줘.',**opts)
    assert held['result']==base['result'] and len(calls)==1
    assert held['clarification']['choices']==['버스장치']
    if not accepted:
        held=send(held,'네.',**opts)
        assert held['result']==base['result'] and len(calls)==1
    final=send(held,'네.' if accepted else '버스장치요.',**opts)
    assert final['fields']['candidate:버스장치:PM10']==25 and final['fields']['candidate:집진:capacity']==10
    assert final['fields']['budget']==600_000_000 and applied_ai_inputs(final)==3 and len(calls)==2
    item=next(row for row in final['extraction']['candidate_amendments'] if row.get('binding'))
    assert item['binding']['ai_suggested']==accepted
    result=final['result']
    assert any('20kg/대 + 5kg/대 = 25kg/대' in row.expression
               for row in summary_columns(result,record(result),final['extraction']['candidate_amendments'])[1])


def test_unspecified_pollutant_asks_once_and_preserves_budget(portfolio_with_two_maxima):
    base=portfolio_with_two_maxima
    held=send(base,'버스장치 감축계수만 10% 올리고 총예산은 6억원으로 맞춰줘.')
    assert held['result']==base['result'] and set(held['clarification']['choices'])=={'PM10','NOx'}
    denied=send(held,'아니요.')
    assert denied['result']==base['result']
    final=send(denied,'PM10이에요.')
    assert final['fields']['candidate:버스장치:PM10']==22 and final['fields']['candidate:버스장치:NOx']==400
    assert final['fields']['budget']==600_000_000 and not final['clarification']


@pytest.mark.parametrize(('question','name','field','value','unit','equation'),[
    ('버스에 다는 저감장치의 대당 단가를 500만원 낮추고 예산은 6억원으로 조정해줘.',
     '버스장치','cost',25_000_000,'원/대','30,000,000원/대 − 5,000,000원/대 = 25,000,000원/대'),
    ('상가에 달던 먼지 포집 설비는 설치 가능한 곳을 2곳 줄이고 총예산은 6억원으로 바꿔줘.',
     '집진','capacity',10,'곳','12곳 − 2곳 = 10곳'),
    ('민원이 들어온 공장의 NOx 감축계수를 곳당 0.55톤으로 바꾸고 예산은 6억원으로 조정해줘.',
     '민원공장','NOx',550,'kg/곳','0.55톤/곳 × 1,000kg/톤 = 550kg/곳'),
    ('상가에 달던 먼지 포집 설비는 최대 8곳으로 제한하고 예산은 6억원으로 조정해줘.',
     '집진','capacity',8,'곳',None),
    ('버스에 다는 저감장치의 대당 단가를 2,800만원으로 낮추고 예산은 6억원으로 조정해줘.',
     '버스장치','cost',28_000_000,'원/대',None),
    ('버스에 다는 저감장치의 단가를 2,500만원/대로 바꾸고 총예산은 6억원으로 조정해줘.',
     '버스장치','cost',25_000_000,'원/대',None),
    ('버스에 다는 저감장치의 단가를 20% 줄이고 총예산은 6억원으로 조정해줘.',
     '버스장치','cost',24_000_000,'원/대','30,000,000원/대 × 0.8 = 24,000,000원/대'),
    ('민원이 들어온 공장의 NOx 감축계수를 0.55톤/곳으로 바꾸고 예산은 6억원으로 조정해줘.',
     '민원공장','NOx',550,'kg/곳','0.55톤/곳 × 1,000kg/톤 = 550kg/곳'),
    ('먼지 포집 설비는 가능 수량을 25% 줄이고 총예산은 6억원으로 조정해줘.',
     '집진','capacity',9,'곳','12곳 × 0.75 = 9곳'),
])
def test_descriptive_candidate_preserves_field_units_and_edit_type(portfolio_with_two_maxima,monkeypatch,
                                                                  question,name,field,value,unit,equation):
    from clicomap.reporting.joint_targets_record import summary_columns

    key=f'candidate:{name}:{field}'
    calls=[]
    def respond_inputs(_prompt,payload,_schema,**_options):
        calls.append(payload)
        if 'reference' in payload:
            assert {row['unit'] for row in payload['candidates'] if row['candidate']==name}=={unit}
            return {'candidate':name,'quote':payload['reference']}
        assert {row['key']:row['value'] for row in payload['source_inputs']}=={'budget':600_000_000,key:value}
        return {'input_ids':[row['id'] for row in payload['source_inputs']]}

    monkeypatch.setattr(provider,'request_json',respond_inputs)
    opts=dict(use_llm=True,config=provider.Connection('https://api.groq.com/openai/v1','test-model','test-key'))
    baseline=portfolio_with_two_maxima
    held=send(baseline,question,**opts)
    assert len(calls)==1 and held['result']==baseline['result'] and held['fields']==baseline['fields']
    assert name in held['clarification']['choices']
    final=send(held,'맞아요.',**opts)
    assert len(calls)==2 and final['fields'][key]==value and final['fields']['budget']==600_000_000
    assert final['fields']['target:NOx']==2000 and final['fields']['target:PM10']==1000
    assert not final['clarification']
    amendments=final['extraction']['candidate_amendments']
    assert any(row.get('binding',{}).get('ai_suggested') for row in amendments)
    if equation:
        result=final['result']
        assert any(equation in row.expression for row in summary_columns(result,record(result),amendments)[1])


def test_descriptive_candidate_conflict_keeps_budget_and_asks_for_one_final_value(portfolio_with_two_maxima):
    baseline=portfolio_with_two_maxima
    held=send(baseline,'버스장치는 대당 2,700만원으로 바꿔줘. 버스에 다는 장치의 대당 단가를 500만원 낮추고 예산은 6억원으로 맞춰줘.')
    assert held['result']==baseline['result'] and held['clarification']['choices']==['버스장치']
    unclear=send(held,'버스장치요.')
    assert unclear['result']==baseline['result'] and '서로 다른 값' in unclear['clarification']['prompt']
    final=send(unclear,'대당 2,600만원이요.')
    assert final['fields']['candidate:버스장치:cost']==26_000_000 and final['fields']['budget']==600_000_000


@pytest.mark.parametrize('text',[
    '버스에 다는 저감장치의 총 설치비를 500만원 낮추고 예산은 6억원으로 조정해줘.',
    '민원이 들어온 공장의 NOx 감축계수를 곳당 0.55톤/년으로 바꾸고 예산은 6억원으로 조정해줘.',
])
def test_descriptive_candidate_preserves_result_with_total_cost_or_annual_units(portfolio_with_two_maxima,text):
    baseline=portfolio_with_two_maxima
    held=send(baseline,text)
    assert held['fields']==baseline['fields'] and held['result']==baseline['result'] and held['clarification']


def test_explicit_site_limit_keeps_its_existing_meaning(portfolio_with_two_maxima):
    final=send(portfolio_with_two_maxima,'사업장 수는 최대 3곳으로 제한하고 총예산은 6억원으로 바꿔줘.')
    assert final['fields']['site_cap']==3 and final['fields']['budget']==600_000_000 and not final['clarification']


def test_one_confirmation_applies_all_fields_with_the_same_candidate_description(portfolio_with_two_maxima,monkeypatch):
    calls=[]
    def respond_inputs(_prompt,payload,_schema,**_options):
        calls.append(payload)
        if 'reference' in payload:
            assert payload['reference']=='버스에 다는 저감장치의'
            return {'candidate':'버스장치','quote':payload['reference']}
        return {'input_ids':[row['id'] for row in payload['source_inputs']]}

    monkeypatch.setattr(provider,'request_json',respond_inputs)
    opts=dict(use_llm=True,config=provider.Connection('https://api.groq.com/openai/v1','test-model','test-key'))
    baseline=portfolio_with_two_maxima
    question=('버스에 다는 저감장치의 대당 단가를 500만원 줄이고 '
              '버스에 다는 저감장치의 PM10 계수는 대당 5kg 높여줘.')
    held=send(baseline,question,**opts)
    assert len(calls)==1 and held['result']==baseline['result']
    assert len(held['joint_input_draft']['checks'])==1
    final=send(held,'버스장치요.',**opts)
    assert len(calls)==2 and not final['clarification'] and 'joint_input_draft' not in final
    expected={'candidate:버스장치:cost':25_000_000,'candidate:버스장치:PM10':25}
    assert {row['key']:row['value'] for row in calls[1]['source_inputs']}==expected
    assert all(final['fields'][key]==value for key,value in expected.items())
    assert all(row['quote'] in question for row in final['extraction']['candidate_amendments'])


def test_repeated_description_does_not_merge_incompatible_execution_units(portfolio_with_two_maxima):
    baseline=portfolio_with_two_maxima
    held=send(baseline,'그 설비의 단가를 2,500만원/대로 바꾸고 그 설비의 NOx 계수를 0.55톤/곳으로 바꿔줘.')
    assert held['result']==baseline['result'] and len(held['joint_input_draft']['checks'])==2
    pending=send(held,'버스장치요.')
    assert pending['result']==baseline['result'] and '민원공장' in pending['clarification']['choices']
    final=send(pending,'민원공장이요.')
    assert final['fields']['candidate:버스장치:cost']==25_000_000
    assert final['fields']['candidate:민원공장:NOx']==550


@pytest.mark.parametrize('name',['버스장치의','버스에 다는 저감장치의'])
def test_coordinated_pollutants_share_the_percentage_change(portfolio_with_two_maxima,name):
    baseline=portfolio_with_two_maxima
    result=send(baseline,f'{name} NOx와 PM10 감축계수를 각각 10% 높이고 예산은 6억원으로 바꿔줘.')
    if name.startswith('버스에'):
        assert result['result']==baseline['result'] and len(result['joint_input_draft']['checks'])==1
        result=send(result,'버스장치요.')
    assert not result['clarification']
    assert result['fields']['candidate:버스장치:NOx']==440 and result['fields']['candidate:버스장치:PM10']==22
    assert result['fields']['budget']==600_000_000


def test_alternative_pollutants_are_not_applied_as_one_chosen_field(portfolio_with_two_maxima):
    baseline=portfolio_with_two_maxima
    held=send(baseline,'버스장치의 NOx 또는 PM10 계수를 10% 높이고 예산은 6억원으로 바꿔줘.')
    assert held['result']==baseline['result'] and held['fields']==baseline['fields']
    assert '물질을 하나로' in held['clarification']['prompt']


@pytest.mark.parametrize('replies',[
    ('버스장치 단가는 곳당 2,500만원입니다.','대당 2,500만원이요.','각각'),
    ('버스장치 단가는 곳당 2,500만원입니다.','각각','대당 2,500만원이요.'),
    ('버스장치 단가는 대당 2,500만원입니다.','각각'),
])
def test_objective_and_candidate_drafts_keep_each_others_inputs(portfolio_with_two_maxima,monkeypatch,replies):
    calls=[]
    expected={'budget':600_000_000,'decision':'separate:NOx,PM10','candidate:버스장치:cost':25_000_000}

    def confirm(_prompt,payload,_schema,**_options):
        calls.append(payload)
        assert {row['key']:row['value'] for row in payload['source_inputs']}==expected
        assert all(row['quote'] in payload['question'] for row in payload['source_inputs'])
        return {'input_ids':[row['id'] for row in payload['source_inputs']]}

    monkeypatch.setattr(provider,'request_json',confirm)
    opts=dict(use_llm=True,config=provider.Connection('https://api.groq.com/openai/v1','test-model','test-key'))
    base=portfolio_with_two_maxima
    held=send(base,'예산 6억원으로 바꾸고 NOx와 PM10 둘 다 최대화해줘.',**opts)
    for reply in replies[:-1]:
        assert held['result']==base['result'] and held['fields']==base['fields'] and not calls
        held=send(held,reply,**opts)
    assert held['result']==base['result'] and held['fields']==base['fields'] and not calls
    final=send(held,replies[-1],**opts)
    assert applied_ai_inputs(final)==3 and len(calls)==1 and not final['clarification']
    assert {key:final['fields'][key] for key in expected}==expected
    assert 'joint_decision_input' not in final and 'joint_input_draft' not in final
    assert tuple(row['totals'][row['primary']] for row in final['result']['document']['work']['plans'][:2])==(4800,1450)


@pytest.mark.parametrize('question',[
    '버스장치 PM10은 대당 45kg으로 바꾸지 말고 예산만 6억원으로 조정해줘.',
    '버스장치 PM10을 대당 5kg 증가하지 말고 예산만 6억원으로 조정해줘.',
])
def test_an_explicit_negation_does_not_change_the_candidate_with_the_budget(portfolio_with_two_maxima,question):
    state=send(portfolio_with_two_maxima,question)
    assert not state['clarification']
    assert state['fields']['candidate:버스장치:PM10']==20 and state['fields']['budget']==600_000_000


@pytest.mark.parametrize(('reply','budget','bus','electric'),[
    ('버스장치요. 예산은 5억원으로 바꿔줘.',500_000_000,24_000_000,100_000_000),
    ('예산은 5억원으로 바꿔줘. 버스장치요.',500_000_000,24_000_000,100_000_000),
    ('버스장치로 하되 단가는 2,700만원/대로 바꿔줘.',600_000_000,27_000_000,100_000_000),
    ('버스장치 말고 전기버스로 적용해줘.',600_000_000,30_000_000,80_000_000),
    ('버스장치 대신 전기버스로 선택해줘. 예산 5억원으로 바꿔줘.',500_000_000,30_000_000,80_000_000),
    ('네, 예산은 5억원으로 바꿔줘.',500_000_000,24_000_000,100_000_000),
    ('버스장치 말고 후보에 없는 화물차로 적용해줘.',700_000_000,30_000_000,100_000_000),
])
def test_candidate_confirmation_and_same_turn_edits(portfolio_with_two_maxima,monkeypatch,reply,budget,bus,electric):
    calls=[]

    def confirm(_prompt,payload,_schema,**_options):
        calls.append(payload)
        if 'reference' in payload:
            return {'candidate':'버스장치','quote':payload['reference']}
        assert all(row['quote'] in payload['question'] for row in payload['source_inputs'])
        return {'input_ids':[row['id'] for row in payload['source_inputs']]}

    base=send(portfolio_with_two_maxima,'차량 전기버스: 단위 비용 1억원, 최대 1대, NOx 120kg, PM10 100kg.')
    monkeypatch.setattr(provider,'request_json',confirm)
    opts=dict(use_llm=True,config=provider.Connection('https://api.groq.com/openai/v1','test-model','test-key'))
    held=send(base,'버스에 다는 저감장치의 단가를 20% 줄이고 총예산은 6억원으로 조정해줘.',**opts)
    assert held['result']==base['result'] and len(calls)==1
    final=send(held,reply,**opts)
    assert final['fields']['budget']==budget
    assert final['fields']['candidate:버스장치:cost']==bus
    assert final['fields']['candidate:전기버스:cost']==electric
    if budget==700_000_000:
        assert final['result']==base['result'] and final['joint_input_draft']
        assert len(calls)==1
        return
    assert applied_ai_inputs(final)==2 and not final['clarification'] and len(calls)==2
    assert 'joint_input_draft' not in final
    change=next(row for row in final['extraction']['candidate_amendments'] if row.get('binding'))
    assert change['binding']['ai_suggested']==(electric==100_000_000)
    if bus==27_000_000:
        assert '2,700만원/대' in change['quote'] and 'operation' not in change
