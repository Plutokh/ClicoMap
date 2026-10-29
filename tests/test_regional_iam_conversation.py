from copy import deepcopy
import json

import pytest

from clicomap.assistant.conversation import respond, exports
from clicomap.assistant import regional_iam_conversation as intake
from clicomap.assistant.conversation_models import validate_result

R={'regions':[{'code':'11680','name':'서울특별시 강남구'}]}


def ask(s,text,**kwargs):return respond(s,text,R,today='2026-10-30',**kwargs)


@pytest.mark.parametrize('name',list(intake.REGIONS.values()))
def test_public_case_routes_and_replays_every_receptor(name):
    s=ask(None,name+' 공개 연간 사례의 건강편익과 농도 변화를 보여줘')
    result=s['result'];assert result and result['kind']=='regional_iam'
    assert result['metrics'][0]['value']>0
    assert result['tables']['선택 권역의 공개 사례 계산']
    validate_result(result)
    assert json.loads(exports(result)['json'])==result
    assert '실제 회피 사망 관측치가 아니' in result['summary']


@pytest.mark.parametrize('question',[
    '서울 공개 연간 사례 건강편익', '수도권 공개 사례를 이틀로 계산',
    '수도권 공개 사례로 3년 건강편익', '수도권 공개 사례에서 어린이 건강편익',
    '수도권 공개 사례 전체 주민 건강편익', '수도권 공개 사례 40세 이상 건강편익',
    '제주 공개 사례의 건강편익', '수도권 공개 사례 O3 건강편익',
    '수도권 공개 연간 사례에 예산 5억원 적용해서 건강편익',
    '수도권 공개 연간 사례에서 감축률 10%의 최대 건강편익'])
def test_incompatible_scope_needs_explicit_selection(question):
    s=ask(None,question)
    assert not s['result'] and '권역' in s['clarification']['prompt']
    s=ask(s,'수도권 공개 사례')
    assert s['result'] and '65세 이상' in s['result']['summary']
    assert question in s['result']['document']['question']


def test_new_project_clarifies_without_turning_budget_into_health():
    text='서울 강남구에서 5억원으로 이틀간 차량 규제하면 건강편익은?'
    s=ask(None,text);assert s['clarification']['choices']==[intake.PUBLIC,intake.PROJECT]
    s=ask(s,intake.PROJECT);assert '대상' in s['clarification']['prompt']
    s=ask(s,'전체 주민')
    assert s['result']['metrics']==[]
    assert '5억원' in str(s['result']['inputs']) and '이틀' in str(s['result']['inputs'])
    assert '확정 계산하지 않았' in s['result']['summary']
    assert len(s['result']['tables']['이번 질문에 필요한 연결'])==4


def test_project_followup_retains_previous_conditions():
    old=dict(messages=[],fields={'region':'11680','years':3},route='pathway',clarification=None,result=None,revision=0,history=[],question='서울 강남구에서 3년간 보일러 지원',interpreter='local')
    s=ask(old,'주민 건강편익도 알고 싶어')
    s=ask(s,intake.PROJECT)
    assert '대상' in s['clarification']['prompt']
    s=ask(s,'65세 이상')
    assert '서울' in str(s['result']['inputs']) and '3년' in str(s['result']['inputs'])
    assert old['fields']=={'region':'11680','years':3}


def test_concentration_only_does_not_ask_unnecessary_health_population():
    s=ask(None,'내년 서울 신규 정책의 대기농도 예측과 과거 관측을 비교해줘')
    assert s['result'] and not s['result']['metrics']
    assert '내년' in str(s['result']['inputs'])


def test_negation_and_changed_scope_never_reuse_stale_numbers():
    s=ask(None,'수도권 공개 사례 건강편익');old=s['result']
    s=ask(s,'어린이로 바꿔줘')
    assert not s['result'] and s['history'][-1]['result']==old
    s=ask(s,'공개 사례 말고 새 사업으로')
    assert s['fields']['iam_request']['mode']=='project' and not s['result']
    s=ask(s,'새 질문 실내 정화 모델')
    assert s['route']!='regional_iam' and 'iam_request' not in s['fields']


def test_ai_extracts_only_quotes_and_one_call(monkeypatch):
    from clicomap.assistant import provider
    calls=[]
    def fake(instructions,payload,schema,**kwargs):
        calls.append(payload)
        assert '계산 숫자' in instructions and '대기모형 실험' in instructions
        return {'spans':[{'kind':'region','quote':'수도권'},{'kind':'outcome','quote':'건강편익'}]}
    monkeypatch.setattr(provider,'request_json',fake)
    s=ask(None,'수도권 공개 연간 사례 건강편익',use_llm=True,config=object())
    assert s['result'] and s['interpreter']=='compatible_llm' and len(calls)==1
    assert len(s['extraction']['proposals'])==2
    assert s['result']==ask(None,'수도권 공개 연간 사례 건강편익')['result']


@pytest.mark.parametrize('bad',[
    {'spans':[{'kind':'region','quote':'존재하지 않는 지역'}]},
    {'spans':[{'kind':'effect','quote':'수도권'}]},
    {'spans':[{'kind':'region','quote':'수도권','value':100}]},
    {'spans':[{'kind':'region','quote':'수도권'}]*2}])
def test_bad_ai_cannot_inject_numbers_or_expand_scope(monkeypatch,bad):
    from clicomap.assistant import provider
    monkeypatch.setattr(provider,'request_json',lambda *a,**kw:bad)
    s=ask(None,'수도권 공개 연간 사례 건강편익',use_llm=True,config=object())
    assert s['interpreter']=='local_fallback' and s['result']
    assert s['result']['metrics'][0]['value']==pytest.approx(43.186335498533516)


def test_timeout_falls_back_and_choices_do_not_call_llm(monkeypatch):
    from clicomap.assistant import provider
    calls=[]
    def timeout(*a,**kw):calls.append(True);raise provider.ProviderError('timeout')
    monkeypatch.setattr(provider,'request_json',timeout)
    s=ask(None,'주민 건강편익을 알고 싶어',use_llm=True,config=object())
    assert s['interpreter']=='local_fallback'
    s=ask(s,intake.PUBLIC,use_llm=True,config=object())
    s=ask(s,'수도권 공개 사례',use_llm=True,config=object())
    assert len(calls)==1 and s['result']


def test_result_and_history_are_reproducible_and_tamper_detected(tmp_path):
    from clicomap.dashboard.conversation_history import HistoryStore,new_id
    s=ask(None,'수도권 공개 연간 사례 건강편익');original=deepcopy(s['result'])
    s=ask(s,'호남 공개 사례')
    store=HistoryStore(tmp_path/'history.sqlite3');owner,thread=new_id(),new_id()
    store.save(owner,thread,s,{},s['messages'])
    assert len(store.analyses(owner))==2
    old=next(x for x in store.analyses(owner) if x['revision']==1)
    loaded=store.load(owner,old['id'],analysis=True)
    assert loaded['state']['result']==original
    assert exports(loaded['state']['result'])==exports(original)
    broken=deepcopy(original);broken['metrics'][0]['value']=999
    from clicomap.planning.documents import fingerprint
    broken.pop('seal');broken['seal']=fingerprint(broken)
    with pytest.raises(ValueError):validate_result(broken)


def test_escaped_report_and_missing_material(monkeypatch):
    s=ask(None,'수도권 공개 사례 건강편익 <script>alert(1)</script>')
    html=exports(s['result'])['html']
    assert '<script>alert' not in html and '&lt;script&gt;' in html
    from clicomap.data_access import regional_iam
    monkeypatch.setattr(regional_iam,'load_regional_iam',lambda:(_ for _ in ()).throw(ValueError('source changed')))
    s=ask(None,'수도권 공개 사례 건강편익')
    assert not s['result'] and '버전' in s['clarification']['prompt']
