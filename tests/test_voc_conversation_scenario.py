from copy import deepcopy
import csv
import io
import json

import pytest

from clicomap.assistant.conversation import new_state,respond,exports
from clicomap.data_access.voc import load_voc


QUESTION='VOC 용제 기준 사용량1000L, 대안 사용량1200L, 기존 함유량300g/L 대안 함유량100g/L'


def ask(s,text):
    return respond(s,text,dict(regions=[],capss=None,versions={},voc=load_voc()),today='2026-11-04')


def test_independent_usage_changes_the_mass_balance_and_air_fraction_is_not_invented():
    s=ask(new_state(),QUESTION);assert s['result'],s['clarification']
    x=s['result']['document']['result']
    assert (x['base_contained_voc_kg'],x['policy_contained_voc_kg'])==(300,120)
    assert x['conditional_air_voc_change_kg'] is None
    old=deepcopy(s['result']);s=ask(s,'양쪽 공기배출분율80%')
    assert s['result']['document']['result']['conditional_air_voc_change_kg']==144
    assert s['history'][-1]['result']==old
    s=ask(s,'대안 사용량을1500L로 바꿔줘')
    assert s['result'] and s['result']['document']['result']['conditional_air_voc_change_kg']==120
    out=exports(s['result']);assert json.loads(out['json'])==s['result']
    csv_text=out['csv'].decode('utf-8-sig')
    assert '1500' in out['html'] and '대안 용제 사용량' in csv_text and '1500' in csv_text
    rows=list(csv.reader(io.StringIO(csv_text)))
    row=next(row for row in rows if row[0]==json.dumps({'text':'기준 함유VOC'},ensure_ascii=False))
    assert json.loads(row[2])=={'text':'kg'}


def test_only_one_side_usage_never_populates_the_other_side():
    s=ask(new_state(),QUESTION.replace('대안 사용량1200L, ',''))
    assert not s['result'] and '대안 용제 사용량' in s['clarification']['prompt']
    assert s['fields']['base_quantity']==1000 and 'quantity' not in s['fields']
    s=ask(s,'대안 사용량1200L');assert s['result'],s['clarification']


def test_unspecified_side_edit_asks_then_accepts_explicit_side_or_both():
    s=ask(new_state(),QUESTION)
    s=ask(s,'사용량1500L로 바꿔줘')
    assert not s['result'] and '어느 쪽' in s['clarification']['prompt']
    assert s['fields']['base_quantity']==1000 and s['fields']['policy_quantity']==1200
    s=ask(s,'대안 사용량1500L');assert s['result'],s['clarification']
    s=ask(s,'양쪽 사용량2000L');assert s['result'],s['clarification']
    x=s['result']['document']['result'];assert (x['base_contained_voc_kg'],x['policy_contained_voc_kg'])==(600,200)
    assert 'base_quantity' not in s['fields']


@pytest.mark.parametrize('text',[
    'VOC 용제 사용량100kg 기존 함유량300g/L 대안 함유량100g/L',
    'VOC 용제 사용량100L 기존 함유량30질량% 대안 함유량10질량%',
    'VOC 용제 사용량100L 기존 함유량30질량% 대안 함유량100g/L',
    QUESTION+' 대안 사용량1400L'])
def test_conflicting_units_or_two_values_do_not_produce_a_result(text):
    s=ask(new_state(),text);assert not s['result'] and s['clarification']


def test_mass_system_and_unit_change_do_not_reinterpret_old_volume_contents():
    s=ask(new_state(),'VOC 용제 사용량100kg 기존 함유량30질량% 대안 함유량10질량% 양쪽 공기배출분율50%')
    assert s['result'] and s['result']['document']['result']['conditional_air_voc_change_kg']==10
    s=ask(s,'사용량100L 함유량은g/L로 바꿔줘')
    assert not s['result'] and '단위체계' in s['clarification']['prompt']
    s=ask(s,'기존 함유량300g/L 대안 함유량100g/L')
    assert s['result'],s['clarification']
    assert s['result']['document']['result']['conditional_air_voc_change_kg']==10


def test_budget_cannot_be_ignored_and_partial_scope_is_explicit():
    s=ask(new_state(),QUESTION+' 예산1억원')
    assert not s['result'] and '투자 가능성' in s['clarification']['prompt']
    s=ask(s,'전체 사업비 판단과 별도로 VOC 물질수지만 비교')
    assert s['result'],s['clarification']
    assert s['fields']['budget_million']==100 and '실행 가능성과 별도' in s['result']['summary']


def test_air_target_requires_both_fractions_and_failure_survives_exports():
    s=ask(new_state(),QUESTION+' VOC 최소200kg 감축')
    assert not s['result'] and '공기배출분율' in s['clarification']['prompt']
    s=ask(s,'양쪽 공기배출분율80%')
    assert s['result'],s['clarification']
    assert s['result']['tables']['명시 목표의 판정'][0]['판정']=='미충족'
    assert '미달' in s['result']['summary'] and '명시 목표의 판정' in exports(s['result'])['html']
    s=ask(s,'VOC 최소100kg 감축')
    assert s['result'] and s['result']['tables']['명시 목표의 판정'][0]['판정']=='조건부 충족'


def test_pm_target_cannot_be_replaced_with_contained_voc_change():
    s=ask(new_state(),QUESTION+' PM2.5도 증가하면 안 돼')
    assert not s['result'] and s['fields']['pm25_minimum_tonnes']==0
    s=ask(s,'양쪽 공기배출분율80%')
    assert not s['result'] and '다른 물질' in s['clarification']['prompt']


def test_invalid_fraction_edits_stay_unresolved_until_every_bad_side_is_corrected():
    s=ask(new_state(),QUESTION+' 양쪽 공기배출분율80%')
    s=ask(s,'양쪽 공기배출분율110%')
    assert not s['result'] and s.get('pending_recheck')
    s=ask(s,'대안 사용량1500L');assert not s['result']
    s=ask(s,'기준 공기배출분율60%');assert not s['result']
    assert s['pending_recheck']['keys']==['policy_airborne']
    s=ask(s,'대안 공기배출분율40%')
    assert s['result'],s['clarification']
    assert s['result']['document']['result']['conditional_air_voc_change_kg']==120
