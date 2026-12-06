"""Joint policy input semantics and all-species export/replay through the UI gateway."""
from copy import deepcopy
import csv
import io
import json
from pathlib import Path
import pandas as pd
import pytest

from clicomap.assistant.conversation import respond,new_state,exports
from clicomap.assistant.conversation_parse import local
from clicomap.assistant.conversation_models import validate_result,_comparison_v1
from clicomap.scenarios.emission_inventory import SPECIES

REGIONS=[dict(code='11680',name='서울특별시 강남구')]
SHORT_PAIR = ('서울 강남구입니다. 이틀 동안 운행제한과 사업장 가동조정을 비교하려고 합니다. '
              '예산 1,500만원에서 직접 PM2.5와 NOx를 같이 보고 싶어요.')
ACTIVITY = '차량 활동량 20% 감소, 사업장 활동량 10% 감소로 가정해 주세요.'
COSTS = ('차량 초기비 800만원, 일당 운영비 100만원, 일당 절감액 0원; '
         '사업장 초기비 1200만원, 일당 운영비 200만원, 일당 절감액 0원.')


def resources():
    from clicomap.scenarios.regional import POLICY_SECTORS
    sectors=set(POLICY_SECTORS['industrial_control'])|set(POLICY_SECTORS['vehicle_restriction'])
    return dict(regions=REGIONS,versions={'test':'synthetic'},capss=pd.DataFrame([
        dict(sgg_code='11680',year=2023,sector=s,**{col:365. for col in SPECIES.values()}) for s in sorted(sectors)]))


def ask(s,t,r):return respond(s,t,r,today='2026-10-27')


def base(r):
    s=ask(new_state(),'서울 강남구에서 이틀 동안 예산 2천만원으로 차량 운행제한과 사업장 가동조정을 비교해줘',r)
    return ask(s,'설명용 목표·비용 가정 사용',r)


def test_candidate_scoped_species_are_not_copied_to_another_policy_or_voc_model():
    route,fields,issues=local('차량 NOx 10%, SOx 5%, VOC 8%; 사업장 NOx 20%, SOx 2% 증가',REGIONS)
    assert route=='comparison' and not issues
    assert fields['vehicle_nox_pct']==10 and fields['vehicle_sox_pct']==5 and fields['vehicle_voc_pct']==8
    assert fields['industrial_nox_pct']==20 and fields['industrial_sox_pct']==-2
    assert 'voc_pct' not in fields and 'reduction_pct' not in fields


def test_short_pair_edits_keep_costs_pollutants_and_common_limit_separate():
    from clicomap.reporting.calculation_record import build

    r=resources()
    first=ask(None,SHORT_PAIR,r)
    assert not first['result'] and 'PM2.5, NOx' in first['clarification']['prompt']
    changed=ask(first,'기간만 사흘로 바꿔주세요.',r)
    assert changed['fields']['days']==3 and '1,500만원' in changed['clarification']['prompt']
    partial=ask(changed,ACTIVITY,r)
    assert all(row['budget_status']=='unknown' for row in partial['result']['document']['candidates'])
    full=ask(partial,COSTS,r)
    result=full['result']; validate_result(result)
    doc=result['document']
    assert [row['gross_cost_million'] for row in doc['candidates']]==[11,18]
    assert [row['budget_status'] for row in doc['candidates']]==['pass','fail']
    assert [row['reductions']['PM2.5'] for row in doc['candidates']]==pytest.approx([.6,.9])
    inputs,steps,outputs=build(result)
    assert any('3 ÷ 365' in step.expression for step in steps)
    assert any(step.expression=='1,200 + 200 × 3' and step.analysis_value=='1,800 만원' for step in steps)
    assert all(tuple(row.label for row in col)==tuple(row.label for row in inputs) for col in (steps,outputs))
    assert any('1,500만원' in row.expression for row in inputs)
    assert any('1,800만원 · 미충족' in item.expression for item in outputs)
    check=ask(full,'두 대안에 비용을 동일하게 넣었는지 검토해주세요.',r)
    assert check['result']==result and check['result_revision']==full['revision']
    assert '입력 금액에 차이' in check['messages'][-1]['content']
    removed=ask(check,'차량은 빼고 사업장만 남겨주세요.',r)
    reduced=removed['result']['document']
    assert reduced['request']['days']==3 and reduced['request']['budget_million']==15
    assert [row['id'] for row in reduced['candidates']]==['baseline','industrial_operation']
    assert reduced['candidates'][1]['gross_cost_million']==18
    inspection=ask(removed,'어떤 조건이 이전 계산과 달라졌는지 보여주세요.',r)
    assert '없음 → 차량 운행제한' in inspection['messages'][-1]['content']
    assert inspection['result_revision']==removed['revision']
    restored=ask(inspection,'차량도 다시 포함해주세요.',r)
    assert [row['gross_cost_million'] for row in restored['result']['document']['candidates']]==[11,18]


def test_short_pair_identifies_missing_cost_or_absent_comparison_without_inventing_input():
    r=resources()
    lead='서울 강남구입니다. 이틀 동안 운행제한과 사업장 가동조정을 비교하려고 합니다. '
    pending=ask(None,lead+'차량은 빼고 사업장만 남기면 기존 기간과 예산을 유지해 다시 계산할 수 있나요?',r)
    assert pending['route']=='comparison' and pending['fields']['days']==2
    assert pending['fields']['excluded_policies']=='vehicle_restriction'
    assert '예산을 알려주세요' in pending['messages'][-1]['content']
    check=ask(None,lead+'두 대안에 비용을 동일하게 넣었는지 검토해주세요.',r)
    assert check['result'] is None and '초기비 미입력' in check['messages'][-1]['content']
    changed=ask(None,lead+'어떤 조건이 이전 계산과 달라졌는지 보여주세요.',r)
    assert changed['result'] is None and '이전 단기 정책 계산이 이 대화에 없습니다' in changed['messages'][-1]['content']
    linked=ask(ask(None,SHORT_PAIR,r),ACTIVITY,r)
    unknown=ask(linked,'차량 운영비 200만원.',r)
    assert '하루당 얼마' in unknown['clarification']['prompt'] and 'operating' not in unknown['fields']


def test_short_pair_rejected_provider_keeps_the_last_verified_calculation(monkeypatch):
    from clicomap.assistant import provider, source_selection

    r=resources(); previous=ask(ask(None,SHORT_PAIR,r),ACTIVITY,r)
    def reject(*args, **kwargs):
        raise provider.ProviderError('schema_mismatch')
    monkeypatch.setattr(source_selection,'select',reject)
    config=provider.Connection('https://api.groq.com/openai/v1','example-model','test')
    rejected=respond(previous,'기간만 사흘로 바꿔주세요.',r,today='2026-10-27',use_llm=True,config=config)
    assert rejected['result_revision']==previous['revision'] and rejected['result']==previous['result']
    assert rejected['fields']==previous['fields'] and rejected['extraction']['interpreter']=='llm_rejected'


def test_short_pair_real_style_cost_extraction_replays_through_analysis_provenance(monkeypatch):
    from clicomap.assistant import provider
    from clicomap.assistant.extraction_grounding import grounded_numeric
    from clicomap.assistant.interpretation import create, validate
    from clicomap.assistant.short_comparison import owned_costs

    r=resources()
    previous=ask(ask(None,SHORT_PAIR,r),ACTIVITY,r)
    def confirmed(_prompt,payload,_schema,**_):
        return {'input_ids':[row['id'] for row in payload['source_inputs']]}
    monkeypatch.setattr(provider,'request_json',confirmed)
    config=provider.Connection('https://api.groq.com/openai/v1','example-model','test')
    full=respond(previous,COSTS,r,today='2026-10-27',use_llm=True,config=config)
    assert full['interpreter']=='compatible_llm'
    result=full['result']
    lineage=create(result,full['extraction'])
    assert validate(lineage,result)==lineage
    figures,_=owned_costs(COSTS)
    assert grounded_numeric('industrial_operating',2,figures['industrial_operating'][1],COSTS)
    assert not grounded_numeric('industrial_operating',1,figures['operating'][1],COSTS)


def test_a_secondary_constraint_does_not_create_an_unrequested_primary_constraint():
    for text in ('SOx 최소 감축 목표 0톤','최소 SOx 감축 목표 0톤'):
        _,f,issues=local(text,REGIONS)
        assert not issues and f['sox_minimum_tonnes']==0 and 'minimum_tonnes' not in f
    _,f,_=local('NOx 배출량 10톤',REGIONS)
    assert not any(k.endswith('_minimum_tonnes') for k in f)


def test_new_comparison_shows_nine_species_cost_once_and_export_all_of_them():
    r=resources();s=base(r)
    assert s['result']
    assert len(s['result']['rows'])==18
    assert s['result']['document']['candidates'][0]['reductions']['SOx'] is None
    s=ask(s,'차량 SOx 5%; 사업장 SOx 2% 증가',r)
    doc=s['result']['document']
    assert doc['candidates'][0]['reductions']['SOx']==pytest.approx(.1)
    assert doc['candidates'][1]['reductions']['SOx']==pytest.approx(-.12)
    assert doc['candidates'][0]['gross_cost_million']==15
    output=exports(s['result'])
    rows=list(csv.reader(io.StringIO(output['csv'].decode('utf-8-sig'))))
    assert len(rows)==1+4+18*3
    assert all(s in output['html'] for s in SPECIES)
    assert '미평가' in output['html'] and '통합평가 연결 상태' in output['html']
    assert exports(json.loads(output['json']))==output


def test_secondary_goal_blocks_increase_and_changes_feasible_candidate():
    r=resources();s=base(r)
    s=ask(s,'예산 3천만원',r)
    assert s['result']['document']['best_ids']==['industrial_operation']
    s=ask(s,'차량 SOx 5%; 사업장 SOx 2% 증가; SOx 최소 감축 목표 0톤',r)
    assert s['result']['document']['best_ids']==['vehicle_restriction']
    assert s['result']['document']['candidates'][1]['target_status']['SOx']=='fail'


def test_explicit_common_activity_changes_all_species_but_keeps_nox_override():
    r=resources();s=base(r)
    s=ask(s,'사업장 NOx 20%',r)
    s=ask(s,'공통 활동량 10% 감소',r)
    doc=s['result']['document']
    assert len(doc['candidates'][0]['assessed_species'])==9
    assert doc['candidates'][0]['reductions']['CO']==pytest.approx(.2)
    assert doc['candidates'][1]['reductions']['NOx']==pytest.approx(1.2)  # explicit species input remains
    assert doc['candidates'][1]['reductions']['SOx']==pytest.approx(.6)


def test_explicit_common_activity_replaces_earlier_illustrative_defaults():
    r=resources();s=ask(base(r),'공통 활동량 10% 감소',r)
    assert s['result']['document']['candidates'][1]['reductions']['NOx']==pytest.approx(.6)
    assert not any(x['label'].endswith(' 순감축 목표') for x in s['result']['inputs'])
    assert all('reduction_pct' not in c for c in s['result']['document']['request']['candidates'])


def test_primary_sox_followup_uses_sox_without_discarding_other_results():
    r=resources();s=base(r)
    s=ask(s,'차량 SOx 5%; 사업장 SOx 2%; SOx 기준으로 비교',r)
    assert s['result']['document']['primary_pollutant']=='SOx'
    assert len(s['result']['rows'])==18
    assert s['result']['metrics'][0]['label'].endswith('SOx')


def test_legacy_single_pollutant_record_and_exports_still_replay():
    r=resources();f=dict(region='11680',group='short',days=2,illustrative=True,budget_million=20)
    old=_comparison_v1(f,r,'legacy frozen request','2026-10-27')
    assert old['document']['kind']=='policy_demo_comparison'
    assert validate_result(json.loads(json.dumps(old,sort_keys=True)))==old
    assert not old.get('stages') and len(list(csv.reader(io.StringIO(exports(old)['csv'].decode('utf-8-sig')))))==5


def test_missing_other_year_inventory_species_are_never_borrowed_from_2023_bundle():
    r=resources();r['capss']=r['capss'].assign(year=2022).drop(columns=['co_tpy'])
    from clicomap.data_access.integrated_inventory import load_integrated_inventory
    r['joint']=load_integrated_inventory()
    s=base(r)
    s=ask(s,'배출 기준연도 2022',r)
    s=ask(s,'공통 활동량 10% 감소',r)
    assert s['result']['document']['candidates'][0]['reductions']['CO'] is None
    assert s['result']['document']['request']['base_year']==2022


def test_shipped_joint_inventory_is_used_when_legacy_years_are_older():
    r=resources();r['capss']=r['capss'].assign(year=2020)
    from clicomap.data_access.integrated_inventory import load_integrated_inventory
    r['joint']=load_integrated_inventory()
    s=ask(base(r),'공통 활동량 10% 감소',r)
    doc=s['result']['document']
    assert doc['request']['base_year']==2023
    assert doc['candidates'][0]['reductions']['CO']>0
    assert 'integrated_inventory' in doc['versions']


def test_real_ui_prioritizes_budget_without_hiding_joint_species(monkeypatch):
    from streamlit.testing.v1 import AppTest
    from clicomap.dashboard import conversation_workspace as ui
    monkeypatch.setattr(ui,'_settings',lambda:(None,False))
    app=AppTest.from_string('from clicomap.dashboard.conversation_workspace import render\nrender()',default_timeout=60).run()
    app.chat_input(key='cw_message').set_value('울산 남구에서 이틀 동안 예산 2천만원으로 차량 운행제한과 사업장 가동조정을 비교해줘').run()
    next(b for b in app.button if b.label=='설명용 목표·비용 가정 사용').click().run()
    assert not app.exception and app.session_state['cw_view']=='결과'
    assert len(app.dataframe[0].value)==2  # The budget question leads with feasible alternatives.
    joint=next(d.value for d in app.dataframe if '물질' in d.value.columns and len(d.value)==9)
    assert '근거 확인 필요' in joint.to_string()
    assert set(joint['물질'])==set(SPECIES)  # Purpose-specific metrics must not hide the joint ledger.
    assert any(m.label=='예산 한도' for m in app.metric)
