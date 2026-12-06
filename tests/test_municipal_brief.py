from copy import deepcopy
import csv
import io
import json
import pytest

from clicomap.assistant.conversation import respond,exports as native_exports
from clicomap.planning.documents import fingerprint
from clicomap.reporting.municipal_brief import create,validate,present,exports
from municipal_support import comparison,context


def test_board_preserves_native_rank_cost_boundaries_and_all_species_without_summing():
    state,r=comparison();review=create(state['result'],context());b=present(review)
    assert b['headline']=='차량 운행제한' and b['budget']==20
    assert b['budget_label']=='2,000만원' and '할인 미적용' in b['discount_note']
    assert b['covered']==2 and b['total']==18
    assert len(b['species'])==9 and b['species'][1]['차량 운행제한']=='효과 근거 필요'
    assert b['candidates'][0]['총지출_백만원']==15
    assert b['candidates'][1]['총지출_백만원']==26
    assert '시비 부담액' in b['budget_note'] and '사회적 순편익' in b['economic_note']
    assert b['history_days']==3 and b['history_available']
    assert review['result']==state['result']
    updated=respond(state,'차량 SOx 5%; 사업장 SOx 2% 증가',r,today='2026-10-28')
    changed=present(create(updated['result'],context()))
    assert '사업장 가동조정 · SOx' in changed['increases']
    assert changed['species'][1]['사업장 가동조정'].startswith('↑ 증가')
    constrained=respond(updated,'SOx 최소 감축 목표 0톤',r,today='2026-10-28')
    checked=present(create(constrained['result'],context()))
    assert checked['headline']=='차량 운행제한' and checked['target_note']=='SOx ≥ 0t 순감축'
    assert checked['candidates'][1]['물질목표']=='SOx 미충족'


def test_uncalculated_competitor_is_not_called_a_global_best():
    state,r=comparison()
    from clicomap.assistant.conversation_models import comparison as adapter
    fields=deepcopy(state['fields']);fields.pop('illustrative')
    fields.update(vehicle_nox_pct=10,industrial_nox_pct=20,investment=5,operating=5,savings=0,industrial_investment=None)
    result=adapter(fields,r,'synthetic incomplete rival','2026-10-28')
    b=present(create(result,context()))
    assert b['pending_count']==1 and '계산 가능한 후보' in b['decision_label']
    assert '순위가 달라질' in b['decision_note']


def test_full_brief_exports_native_record_and_observations_together_with_replay():
    state,r=comparison();review=create(state['result'],context());out=exports(review)
    restored=json.loads(out['json']);assert validate(restored)==review
    assert restored['result']==state['result'] and restored['observations']['snapshot'][0]['pm25']==0
    assert all(x in out['html'] for x in ('지역의 과거 관측','기준안과 영향권','사회적','정책효과와 별도'))
    assert out['html'].count('<!doctype html>')==1 and out['html'].count('<html')==1
    original=list(csv.reader(io.StringIO(native_exports(state['result'])['csv'].decode('utf-8-sig'))))
    rows=list(csv.reader(io.StringIO(out['csv'].decode('utf-8-sig'))))
    assert rows[:len(original)]==original
    assert len(rows)==len(original)+25  # Jan2023 through Jan2025, gaps retained.
    assert rows[len(original)][4]=='10.0'
    assert review['seal'] in out['json'] and 'api_key' not in out['json']
    tampered=deepcopy(restored);tampered['observations']['monthly'][0]['valid_days']=31
    tampered['observations'].pop('seal');tampered['observations']['seal']=fingerprint(tampered['observations'])
    tampered.pop('seal');tampered['seal']=fingerprint(tampered)
    with pytest.raises(ValueError,match='집계'):validate(tampered)
    multi=respond(state,'SOx 최소 감축 목표 0톤; NH3 최소 감축 목표 0톤',r,today='2026-10-28')
    assert multi['result'] is None and multi['clarification']
    multi=respond(multi,'차량 SOx 5% 감축; 사업장 SOx 2% 증가; 차량 NH3 0%; 사업장 NH3 0%',r,today='2026-10-28')
    packet=create(multi['result'],context());bundle=exports(packet)
    assert exports(json.loads(bundle['json']))==bundle  # Field sorting must not reorder target labels.


def test_context_for_a_different_region_cannot_be_attached():
    state,_=comparison();wrong=deepcopy(context());wrong['region']='31140'
    wrong.pop('seal');wrong['seal']=fingerprint(wrong)
    with pytest.raises(ValueError,match='地域|지역'):create(state['result'],wrong)
