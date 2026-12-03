import json

import pandas as pd
import pytest
from streamlit.testing.v1 import AppTest

from clicomap.assistant import provider
from clicomap.assistant.conversation import exports, new_state, respond
from clicomap.assistant.conversation_models import validate_result
from clicomap.reporting.calculation_record import build
from clicomap.reporting.policy_scope_review import CHANGES, EVIDENCE, FUNDING, RANKING, SCOPE
from clicomap.scenarios.emission_inventory import SPECIES
from clicomap.scenarios.regional import POLICY_SECTORS


REGION = {'code':'44270','name':'충청남도 당진시'}
RESOURCES = {'regions':[REGION]}
INTRO = '충남 당진시입니다. 배출량 감축 결과는 받았지만 답변이 어느 배출원을 평가했는지 잘 모르겠습니다. '
OPEN = INTRO+'정책 후보, 배출원, 대상 물질과 기간을 한 화면에 보여주세요.'
HARBOR = INTRO+'발전소는 그대로 두고 항만 하역만 추가하면 무엇을 다시 계산하나요?'
PERIOD = '평가 기간 2027-01-01부터 2027-06-30까지.'
VALUES = ('같은 하역 작업량을 가정합니다. 하역 경유 절감량 1,000L, 추가 전력 4,000kWh, '
          '경유 NOx 계수 8g/L, 소비단 전력 NOx 계수 0.2g/kWh.')


def ask(text,state=None,resources=RESOURCES,**options):
    return respond(state,text,resources,today='2026-11-22',**options)


def test_recordless_scope_and_financing_are_separate_and_exported():
    scope = ask(OPEN)
    assert scope['route']=='policy_scope_review'
    assert scope['result']['tables'][SCOPE][0]['정책 후보']=='원래 계산 기록 필요'
    state = ask('공공 집행 비용과 민간 비용은 각각 봐주세요.',scope)
    assert state['result']['metrics']==[]
    separated = ask('공공 집행비 1200만원, 민간 순부담 300만원. 가격연도 2027년.',state)['result']
    assert [row['금액_원'] for row in separated['tables'][FUNDING]]==[12_000_000,3_000_000]
    assert [row['label'] for row in separated['metrics']]==['공공 집행비','민간 순부담']
    assert [row.expression for row in build(separated)[1]]==['12,000,000 원 · 입력 금액 조회','3,000,000 원 · 입력 금액 조회']
    bundle = exports(separated)
    assert '민간 순부담' in bundle['html'] and '판단 경계' in bundle['csv'].decode('utf-8-sig')
    assert validate_result(json.loads(bundle['json']))==separated


def test_separate_harbor_contribution_uses_matching_activity_then_withdraws_changed_inputs():
    state = ask(HARBOR)
    assert '발전소 실행안을 고정' in state['result']['summary']
    state = ask(PERIOD,state)
    state = ask(VALUES,state)
    result = state['result']
    assert result['document']['work']==dict(window=['2027-01-01','2027-06-30'],species='NOx',onsite=8,supply=.8,net=7.2)
    assert [row.expression for row in build(result)[1]]==['1,000 × 8 ÷ 1,000 = 8 kg','4,000 × 0.2 ÷ 1,000 = 0.8 kg','8 − 0.8 = 7.2 kg']
    assert '전력 공급 배출의 중복 여부' in result['summary']
    assert validate_result(json.loads(exports(result)['json']))==result
    changed = ask('추가 전력량만 50,000kWh로 바꿉니다.',state)
    assert changed['result']['document']['work']['net']==-2
    assert '순증가 2kg' in changed['result']['summary']
    other_window = ask('2027-02-01~2027-06-30',changed)
    assert other_window['fields']['harbor']=={}
    assert other_window['result']['document']['work']['net'] is None
    changed_work = ask('하역 작업량도 달라집니다.',changed)
    assert changed_work['result']['document']['work']['net'] is None


def test_mixed_factors_cannot_give_an_effect_and_ai_error_keeps_original(monkeypatch):
    state = ask(PERIOD,ask(HARBOR))
    changed = ask(VALUES.replace('전력 NOx 계수','전력 PM2.5 계수'),state)
    assert changed['result']==state['result'] and changed['clarification']
    grounded = ask(VALUES,state)
    monkeypatch.setattr(provider,'request_json',lambda *args,**kwargs:{'input_ids':['made_up']})
    rejected = ask('추가 전력 3500kWh.',grounded,use_llm=True,config=object())
    assert rejected['result']==grounded['result']
    assert rejected['extraction']['interpreter']=='llm_rejected'
    assert not rejected['extraction']['applied_fields']


def test_existing_record_scope_preserves_policies_sources_and_dates():
    sectors = set(POLICY_SECTORS['industrial_control'])|{'도로이동오염원'}
    resources = dict(RESOURCES,versions={'test':'synthetic'},capss=pd.DataFrame([
        dict(sgg_code=REGION['code'],year=2023,sector=sector,**dict.fromkeys(SPECIES.values(),365.)) for sector in sorted(sectors)]))
    start = ask('충남 당진시에서 이틀 동안 예산 2천만원으로 차량 운행제한과 사업장 가동조정을 비교해줘.',resources=resources)
    original = ask('설명용 목표·비용 가정 사용',start,resources)
    assert original['result']['document']['kind']=='integrated_policy_comparison'
    state = ask(OPEN,original,resources)
    result = state['result']
    assert state['history'][-1]['result']==original['result']
    assert result['adapter_request']['record']['result']==original['result']
    rows = result['tables'][SCOPE]
    assert '도로이동오염원' in rows[0]['배출원']
    assert '에너지산업 연소' in rows[1]['배출원'] and '생산공정' in rows[1]['배출원']
    assert all(row['평가·시행 기간'].endswith('2일') and 'NOx' in row['대상 물질'] for row in rows)
    assert all(column for column in build(result))
    by_source = ask(INTRO+'과거 관측 수치와 이번 정책 예상값의 자료 출처를 따로 확인해주세요.',state,resources)['result']
    assert {'과거 대기농도','기준 배출 목록','정책 산정'}<={row['항목'] for row in by_source['tables'][EVIDENCE]}
    extra = ask(HARBOR,state,resources)
    ranked = ask('누락한 제약이 있는지 보고 순위를 결정하고 싶어요.',extra,resources)['result']
    assert '변경한 조건의 순위는 검토를 보류' in ranked['summary']
    assert any('중복' in row['상태'] for row in ranked['tables'][RANKING])


def test_monthly_plan_reuses_original_sources_and_substitutions():
    from municipal_support import context
    from pathway_support import policy, request
    from clicomap.planning.policy_pathways import assess
    from clicomap.reporting.policy_pathways import result as present

    city = dict(code='11680',name='서울특별시 강남구')
    req = request(n=3,region_name=city['name'],frozen_months=1,policies=[policy(3,orders=[0,None,None])],observations=[
        dict(month=0,indicator='이전 측정소 월평균',value=23.,basis='observed',source='합성 관측 원장'),
        dict(month=1,indicator='다음 달 정책 시나리오',value=20.,basis='scenario',source='합성 모형 원장'),
    ])
    saved = present(assess(req),'합성 정책 계획',observation_context=context())
    state = dict(new_state(),result=saved,revision=8,route='pathway')
    detail = ask('서울 강남구의 계산에서 어느 배출원을 평가했나요? 배출원, 대상 물질과 기간을 보여주세요.',state,{'regions':[city]})
    assert detail['result']['document']['work']['window']==['2027-01-01','2027-03-31']
    assert build(detail['result'])[1][0].label!='수치 계산 보류'
    by_source = ask('과거 관측과 정책 예상의 출처를 확인해주세요.',detail,{'regions':[city]})
    rows = by_source['result']['tables'][EVIDENCE]
    assert any(row['자료_성격']=='관측으로 저장된 입력' and row['확인처']=='합성 관측 원장' for row in rows)
    assert any(row['자료_성격']=='시나리오로 저장된 입력' and row['확인처']=='합성 모형 원장' for row in rows)
    assert any(row['자료_성격']=='저장된 관측 집계' and '유효일 3일' in row['확인처'] and 'synthetic.parquet' in row['확인처'] for row in rows)


def test_dashboard_uses_the_requested_first_tab():
    def render():
        from streamlit import session_state
        from clicomap.dashboard.conversation_workspace import _result
        _result(session_state['record'])

    state = ask(VALUES,ask(PERIOD,ask(HARBOR)))
    app = AppTest.from_function(render,default_timeout=30)
    app.session_state['record'] = state['result']
    app.run()
    assert not app.exception and app.tabs[0].label==CHANGES
    assert '7.2 kg' in [metric.value for metric in app.metric]
    assert len(app.get('download_button'))==3
