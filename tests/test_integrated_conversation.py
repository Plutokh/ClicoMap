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
