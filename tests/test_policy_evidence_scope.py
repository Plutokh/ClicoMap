import json
from pathlib import Path

import pandas as pd
from streamlit.testing.v1 import AppTest

from clicomap.assistant.conversation import exports, respond
from clicomap.assistant.conversation_models import validate_result
from clicomap.reporting.calculation_record import build


REGIONS = [
    {'name':'서울특별시 강남구','code':'11680'},
    {'name':'서울특별시 종로구','code':'11110'},
    {'name':'울산광역시 남구','code':'31140'},
]
CAUSAL = '서울 강남구입니다. 대기질 예측과 별도 건강영향 연구를 보고 있어요. 하루 앞 전망을 새 정책의 인과효과에 그대로 쓸 수 있나요?'
COVERAGE = '서울 강남구입니다. 관측값 35를 넘은 날만 평가할 때 학습 밖 기간이 겹치는지 확인해주세요.'


def ask(text,state=None,**options):
    return respond(state,text,{'regions':REGIONS},today='2026-11-21',**options)


def test_scope_dates_and_assumptions_are_separate_from_policy_calculation():
    initial = ask(CAUSAL)
    result = initial['result']
    assert result['kind']=='policy_evidence_scope' and not result['metrics']
    assert '시행하지 않았을 때' in result['summary']
    versions = ask('날짜와 자료 버전을 같이 표시해주세요.',initial)['result']
    assert versions['document']['request']['region']=='11680'
    assert len(versions['tables']['짝을 맞춘 예측·관측 원장 지문'])==3
    assert {row['날짜'] for row in versions['tables']['화학모형·건강 자료 날짜와 버전']}=={'2022 기상','2010~2019년','2024'}
    archived = exports(versions)
    assert validate_result(json.loads(archived['json']))==versions
    assert 'frozen_forecast_review_sources_v1' in archived['html']
    assert '10.4178/epih.e2025028' in archived['html']
    health = ask('서울 강남구입니다. 건강편익 자료에서 인과 가정이 적힌 부분을 구분해서 보여주세요.')['result']
    rows = health['tables']['연구의 가정과 ClicoMap의 적용 가정']
    assert len(rows)==4
    assert '1.023' in rows[0]['확인한 내용'] and '211.5' in rows[-1]['확인한 내용']
    assert '9 km' in rows[2]['확인한 내용']
    assert not health['metrics']


def test_coverage_counts_same_region_dates_and_held_out_actual_observations():
    file = Path(__file__).resolve().parents[1]/'data/timestral_adaptation/2026-11-04/paired_forecasts.parquet'
    frame = pd.read_parquet(file, columns=['region','model','date','observed'])
    direct = frame[frame.region.eq('11680') & frame.model.eq('fixed_original_cqr')]
    state = ask(COVERAGE)
    result = state['result']
    scope = result['document']['coverage']
    assert scope['eligible_days']==669
    assert scope['paired_rows']==len(direct)==661
    assert scope['missing_pairs']==8
    assert scope['selected_rows']==int(direct.observed.gt(35).sum())==63
    assert scope['evaluated_development_pairs']==0
    assert '63 일' in build(result)[1][1].expression
    explicit = ask('2024년 12월부터 2025년 1월까지는?',state)['result']['document']['coverage']
    assert (explicit['requested_days'],explicit['requested_development_days'],explicit['paired_rows'],explicit['selected_rows'])==(62,31,31,7)
    chosen = ask('35 이상인 날을 다시 확인해줘.',state)['result']['document']
    assert chosen['coverage']['selected_rows']==int(direct.observed.ge(35).sum())
    assert chosen['request']['focus']['operator']=='ge'
    unsupported = ask('PM10 관측값 35를 넘은 날은 어떤가요?',state)
    assert unsupported['result']['seal']==result['seal']
    assert 'PM2.5 범위' in unsupported['clarification']['prompt']
    outside = ask('울산 남구',state)['result']['document']['coverage']
    assert not outside['paired_rows'] and outside['missing_pairs'] is None


def test_followup_can_calculate_accuracy_or_audit_prior_calculation_without_reasking():
    state=ask(COVERAGE)
    january=ask('2025년 1월만',state)
    accuracy=ask('이 기준으로 정확도를 비교해줘.',january)
    assert accuracy['result']['kind']=='forecast_review'
    assert '7개 지역·일' in accuracy['result']['summary']
    assert set(accuracy['result']['document']['focus'].items()) >= {('operator','gt'),('threshold',35.0)}
    chain='대기질 예측과 건강영향을 두고 현재 결과와 추가 계산에 필요한 증거를 한 화면으로 정리해주세요.'
    after=ask(chain,accuracy)['result']
    assert '보관 기록'==after['tables']['대조한 기존 계산'][0]['항목']
    assert '대조한 기존 계산' not in ask(chain)['result']['tables']
    assert '대조한 기존 계산' not in ask('서울 종로구입니다. '+chain,accuracy)['result']['tables']


def test_need_region_and_provider_rejection_preserve_existing_inputs(monkeypatch):
    from clicomap.assistant import provider

    missing=ask('관측값 35를 넘은 날만 평가할 때 학습 밖 기간이 겹치는지 확인해주세요.')
    assert '시군구' in missing['clarification']['prompt']
    ready=ask('서울 강남구',missing)
    assert ready['fields']['focus']['threshold']==35
    assert '63일' in ready['result']['summary']

    def pretend(*args,**kwargs):
        raise provider.ProviderError('schema_mismatch')

    monkeypatch.setattr(provider,'request_json',pretend)
    denied=ask('2025년 1월만',ready,use_llm=True,config=object())
    assert denied['extraction']['interpreter']=='llm_rejected'
    assert denied['fields']==ready['fields']
    assert denied['result_revision']==ready['result_revision']
    assert denied['result']['seal']==ready['result']['seal']


def test_first_result_and_model_implementation_are_accessible(monkeypatch):
    from clicomap.dashboard import conversation_workspace as workspace

    monkeypatch.setattr(workspace,'_resources',lambda:({'regions':REGIONS},[]))
    monkeypatch.setattr(workspace,'_settings',lambda:(None,False))
    monkeypatch.setattr(workspace,'browser_profile',lambda:None)
    app=AppTest.from_string('from clicomap.dashboard.conversation_workspace import render\nrender()',default_timeout=40).run()
    app.chat_input(key='cw_message').set_value(COVERAGE).run()
    assert not app.exception
    assert any(metric.value=='63 일' for metric in app.metric)
    next(button for button in app.button if button.label=='모형 구현').click().run()
    assert not app.exception
    proof=next(item.value for item in app.get('html') if 'cw-calculation-record' in item.value)
    assert '2026-10-31 − 2025-01-01 + 1일' in proof and '63 일' in proof
