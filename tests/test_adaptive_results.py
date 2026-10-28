"""Projection fixtures wrap native evaluated documents, not measured outcomes."""
from copy import deepcopy
import json
import pytest

from clicomap.data_access.policy_portfolio import load_portfolio
from clicomap.planning.fixed_policy import assess as fixed_assess
from clicomap.planning.policy_portfolio import assess as optimized_assess
from clicomap.planning.documents import fingerprint
from clicomap.reporting.adaptive_results import build
from clicomap.reporting.adaptive_report import render
from municipal_support import context
from portfolio_support import request


def projection_review(*,fixed=True,purpose=None,minimum=None,budget=None,goal=None):
    material=load_portfolio()
    if fixed:
        r=request(mode='fixed_effect',goal=goal or 'all',budget_krw=budget,
            minimum_tonnes=minimum or {},bus_capacity=None,boiler_capacity=None)|dict(bus_quantity=3,boiler_quantity=60)
        doc=fixed_assess(material,r);kind='fixed'
    else:
        r=request(goal=goal or 'NOx',budget_krw=100_000_000 if budget is None else budget,minimum_tonnes=minimum or {})
        doc=optimized_assess(material,r);kind='portfolio'
    fields={} if purpose is None else dict(view_purpose=purpose)
    result=dict(kind=kind,document=doc,summary='공개자료와 명시 가정의 조건부 산정입니다.',
        inputs=[dict(label='검토 가정',value='<검토> & 비교',unit='',basis='합성 표시 검사',source='질문 입력')],
        stages=[dict(stage='emissions',status='partial',reason='직접 배출 일부 물질'),dict(stage='health',status='missing',reason='노출·건강 연결 필요')],
        adapter_request=dict(fields=fields,question=r['question']))
    result['seal']=fingerprint(result)
    review=dict(result=result,observations=context());review['seal']=fingerprint(review)
    return review


def test_fixed_effect_vm_preserves_quantities_unknown_partial_sign_and_unset_budget():
    review=projection_review(minimum={'CO':0});before=deepcopy(review);vm=build(review)
    assert review==before and vm['fixed'] and vm['budget_krw'] is None
    assert vm['purpose']['purpose']=='effects' and vm['focus_id']=='fixed_requested'
    p=next(p for p in vm['allocation_rows'] if p['id']==vm['focus_id'])
    assert p['quantities']==[3,60] and p['cost_krw']==83_325_000
    assert p['status']=='unknown' and p['remaining_budget_krw'] is None
    assert p['cost_label']=='공공지원예약액' and '지정' in p['quantity_basis']
    co=next(e for e in vm['effects'] if e['plan_id']=='fixed_requested' and e['pollutant']=='CO')
    assert co['status']=='partial' and co['minimum_tonnes'] is None
    assert co['known_component_min_kg']==pytest.approx(212.05100105374078)
    assert co['unknown_actions']==['대형 경유버스 PM·NOx 동시저감장치']
    assert len(vm['matrix'])==9
    assert any(x['status']=='unknown' and 'CO' in x['constraint'] for x in vm['target_rows'])
    assert any(x['status']=='not_set' and x['constraint']=='예산' for x in vm['target_rows'])
    assert any('지정 실행 대수' in str(row) for row in vm['physics_tables']['추가 필요한 자료와 결과 영향'])
    assert len(vm['source_links'])==5 and vm['history']['available'] is True


@pytest.mark.parametrize('purpose',['budget','effects','target','comparison','evidence'])
def test_each_purpose_reorders_projection_and_html_without_changing_evaluated_plan(purpose):
    review=projection_review(purpose=purpose,budget=50_000_000);before=deepcopy(review)
    vm=build(review);html=render(review)
    assert review==before and vm['purpose']['purpose']==purpose
    assert vm['focus_id']=='fixed_requested' and vm['allocation_rows'][0]['quantities']==[3,60]
    assert vm['allocation_rows'][0]['status']=='fail'
    order=vm['purpose']['panels']
    assert [html.index('data-panel="'+k+'"') for k in order]==sorted(html.index('data-panel="'+k+'"') for k in order)
    assert vm['tiles'] and all(len(tile)==3 and all(isinstance(x,str) for x in tile) for tile in vm['tiles'])
    assert '<meta name="viewport"' in html and '반올림' in html


def test_optimized_tradeoffs_have_no_invented_focus_or_winner():
    vm=build(projection_review(fixed=False,goal='tradeoffs'))
    assert vm['purpose']['purpose']=='comparison' and vm['focus_id'] is None
    assert all(not row['focused'] for row in vm['allocation_rows'])
    assert '효과별' in vm['headline'] and any('종합 최적' in n for n in vm['notices'])
    assert any(tile[1]=='대안별 확인' for tile in vm['tiles'])


def test_fixed_boiler_increase_is_preserved_in_projection():
    review=projection_review();material=load_portfolio();r=review['result']['document']['request']|dict(bus_quantity=0)
    review['result']['document']=fixed_assess(material,r)
    vm=build(review)
    pm=next(e for e in vm['effects'] if e['plan_id']=='fixed_requested' and e['pollutant']=='PM2.5')
    assert pm['status']=='increase' and pm['minimum_tonnes']<0
    assert '차량 물질별 대당 산정' not in vm['physics_tables']


def test_old_single_species_comparison_is_supported_without_fake_execution_physics_or_effects():
    review=projection_review();review['result'].update(kind='comparison')
    review['result']['document']=dict(kind='policy_demo_comparison',request=dict(region_name='합성 지역',start='2026-01-01',group='short',days=2,years=1,
        budget_million=20,minimum_tonnes=None,objective='max_reduction'),best_ids=['a'],versions={'fixture':'synthetic'},
        candidates=[dict(id='a',name='후보A',reduction_tonnes=1,gross_cost_million=10,net_present_cost_million=9,unit_cost_million_per_tonne=9,budget_status='pass',target_status='not_set',status='pass')],
        limitation='명시한 순감축 가정',cost_basis='백만원·총지출과 순현재비용 구분')
    vm=build(review)
    assert not vm['fixed'] and vm['purpose']['calculation_mode']=='candidate_comparison'
    p=vm['allocation_rows'][0]
    assert p['cost_kind']=='gross_spend' and p['cost_krw']==10_000_000 and p['net_present_cost_krw']==9_000_000
    assert p['quantities'] is None and '미연결' in p['quantity_text']
    assert len(vm['matrix'])==9 and all(e['minimum_tonnes'] is None for e in vm['effects'] if e['pollutant']!='NOx')
    assert '상세 활동·물리계수 연결 범위' in vm['physics_tables']
    review['result']['document']['request']['objective']='min_cost'
    target=build(review)
    assert target['purpose']['purpose']=='target'
    assert any(tile[0]=='비교 기준 순현재비용' and tile[1]=='900만원' for tile in target['tiles'])
    assert '지원금' not in target['purpose']['label']
    review['result']['document']['request']['objective']='min_unit_cost'
    review['result']['adapter_request']['fields']['view_purpose']='comparison'
    cost=build(review)
    assert cost['allocation_rows'][0]['unit_cost_krw_per_tonne']==9_000_000
    assert any('1t당 순현재비용' in tile[1] for tile in cost['tiles'])


def test_roundtripped_record_renders_byte_stably_and_escapes_untrusted_text():
    review=projection_review(purpose='evidence');review['result']['summary']='<script>alert(1)</script>'
    review['interpretation']=dict(rows=[dict(field='지역',source='AI 제안',value='강남구')],proposals=[dict(value='<img src=x onerror=alert(1)>')],
        conflicts=[dict(field='예산',note='사용자 재확인 필요')],config=dict(api_key='never-show-credential'),base_url='never-show-endpoint')
    review['result']['document']['source_snapshot']['catalog']['sources'].append(dict(id='bad',title='<script>source</script>',url='javascript:alert(1)',sha256='x'))
    html=render(review);roundtrip=json.loads(json.dumps(review,ensure_ascii=False))
    assert render(roundtrip)==html
    assert '<script>alert(1)</script>' not in html and '&lt;script&gt;alert(1)&lt;/script&gt;' in html
    assert '<img src=x' not in html and 'href="javascript:' not in html
    assert 'never-show-credential' not in html and 'never-show-endpoint' not in html
    assert 'AI 제안' in html
    assert '건강' in html and '사회적 B/C' in html


def test_packet_override_changes_only_embedded_json_not_projection():
    review=projection_review();raw={'kind':'standalone','marker':'payload-only-marker'}
    html=render(review,packet=raw)
    assert 'payload-only-marker' in html
    assert '지정 계획' in html and '83,325,000' in html
    assert render(json.loads(json.dumps(review)),packet=json.loads(json.dumps(raw)))==html
