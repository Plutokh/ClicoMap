"""Run a completely synthetic integration example; never use as policy evidence.

python -m examples.impact_demo --output tmp/impact-demo
"""
from dataclasses import asdict
from pathlib import Path
import argparse
import json

import pandas as pd

from clicomap.planning.contracts import PlanningInputs
from clicomap.planning.drafts import new_draft
from clicomap.planning.documents import dumps, make_document
from clicomap.planning.economics import empty_economics
from clicomap.planning.impact import model_request
from clicomap.planning.impact_contract import empty_assessment
from clicomap.planning.service import evaluate_plan
from clicomap.reporting.project_report import report_html
from clicomap.reporting.impact import impact_csv
from clicomap.scenarios.regional import PolicyScenario


def demo_inputs():
    codes = ('11110', '11140')
    capss = pd.DataFrame(dict(sgg_code=codes, year=[2023, 2023], sector=['도로이동오염원'] * 2, nox_tpy=[100., 200.]))
    edges = pd.DataFrame(dict(source_sgg=codes, receptor_sgg=codes[::-1], distance_km=[10., 10.], bearing_deg=[90., -90.], adjacent=[False, False]))
    inputs = PlanningInputs(codes, {'response_model': 'synthetic_demo_only', 'inventory': 'synthetic_2023'}, capss, edges)
    draft = new_draft('emissions', codes[0], project_kind='long_term')
    draft.update(name='합성 예시 · 실제 정책평가에 사용 금지', year=2024, end_year=2025, b_enabled=True)
    for plan, rate in [('A', 20.), ('B', 30.)]:
        draft['plans'][plan] = [asdict(PolicyScenario('ev_transition', (codes[0],), '2024-01-01', '2024-12-31', rate, pollutants=('NOx',)))]
    costs = empty_economics()
    costs.update(enabled=True, discount_pct=5., note='합성 비용. 가격연도 2024. 건강편익 중복 없음.')
    costs['plans'] = {p: dict(investment=10., operating=2., savings=1., disruption=0.) for p in ('A', 'B')}
    draft['decision_support'] = dict(version=1, economics=costs)
    return json.loads(dumps(draft)), inputs


def demo_evidence(calculation):
    """Illustrates the contract with made-up responses, NOT empirical coefficients."""
    config = empty_assessment()
    request = model_request(calculation)
    config['response'] = dict(request_hash=request['request_hash'], source='synthetic://demo (실증 자료 아님)',
        model_id='synthetic_paired_outputs', meteorology='synthetic shared meteorology',
        boundary='synthetic shared boundary', validation_note='산술 예시만. CTM/관측 검증 없음.',
        concentration_unit='ug_m3', period_kind=request['period_kind'], scope_note='합성 NOx 시나리오. 다른 배출 고정.', cases={})
    for case, multiplier in [('central', 1.), ('smaller', .5), ('larger', 1.5)]:
        config['response']['cases'][case] = [dict(plan=p, period=t, region=r, reference_pm25=20.,
            delta_pm25=-multiplier * (1. if p == 'A' else 1.5) * (1. if r == '11110' else .5))
            for p in request['plans'] for t in request['periods'] for r in ('11110', '11140')]
    config['population'] = dict(source='synthetic://population (2024~2025 예시)',
        spatial_assumption='두 가상 지역에서 각 연령집단은 지역 평균농도에 동일하게 노출됨',
        rows=[dict(period=t, region=r, group=g, age_min=lo, age_max=hi, population=n)
              for t in request['periods'] for r, n in [('11110', 1000), ('11140', 3000)]
              for g, lo, hi in [('30~64', 30, 64), ('65+', 65, 130)]])
    config['health'] = dict(source='synthetic://beta (역학 근거 아님)', endpoint='예시 조기사망', endpoint_type='mortality',
        age_min=30, age_max=130, beta_per_ug_m3={k: .01 for k in config['response']['cases']},
        baseline_source='synthetic://reference-mortality', lag_assumption='steady_state_annual_no_lag',
        baseline_rates=[{k: r[k] for k in ('period', 'region', 'group')} | {'per_100000_year': 1000.}
                        for r in config['population']['rows']])
    config['valuation'] = dict(source='synthetic://valuation (국내 VSL 아님)', method='VSL',
        million_krw_per_case={k: 100. for k in config['response']['cases']}, price_year=2024, cost_price_year=2024,
        cost_scope_note='예시 사업의 추가 투자·운영·손실만 포함, 연말 현금흐름', savings_exclude_health=True)
    return config


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, default=Path('tmp/impact-demo'))
    args = parser.parse_args()
    draft, inputs = demo_inputs()
    base = evaluate_plan(draft, inputs)
    draft['assessment'] = demo_evidence(base)
    calculation = evaluate_plan(draft, inputs)
    args.output.mkdir(parents=True, exist_ok=True)
    for name, value in [('model-request.json', model_request(base)), ('assessment.json', draft['assessment']),
                        ('plan.json', make_document(draft, calculation))]:
        (args.output / name).write_text(dumps(value), encoding='utf-8')
    (args.output / 'report.html').write_text(report_html(calculation, {}), encoding='utf-8')
    (args.output / 'impact.csv').write_bytes(impact_csv(calculation))
    print(f'SYNTHETIC ONLY: {args.output.resolve()}')


if __name__ == '__main__':
    main()
