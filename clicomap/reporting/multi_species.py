"""Inspect and export the saved multi-species mass calculation."""
from html import escape
import pandas as pd


def summary_frame(calculation):
    a = calculation.get('emission_analysis')
    if not a:
        return pd.DataFrame()
    return pd.DataFrame(a['summary']).rename(columns={'plan': '대안', 'pollutant': '물질',
        'reference_emission_tonnes': '기준 배출(t)', 'scenario_emission_tonnes': '대안 배출(t)',
        'delta_emission_tonnes': '기준 대비 변화(t)', 'reduction_tonnes': '감축(t)',
        'unresolved_rows': '미평가 일별 행', 'missing_inventory_rows': '자료 누락 일별 행'}).drop(columns='region')


def ledger_csv(calculation):
    return pd.DataFrame(calculation['emission_analysis']['ledger']).to_csv(index=False).encode('utf-8-sig')


def multi_html(calculation):
    if 'emission_analysis' not in calculation:
        return ''
    frame = summary_frame(calculation)
    table = frame.to_html(index=False, na_rep='미산출', escape=True, float_format=lambda x: f'{x:,.6g}')
    conditions = ''.join(f'<li>{escape(c)}</li>' for c in calculation['emission_analysis']['conditions'])
    profiles = calculation['input']['multi_species']['profiles']
    evidence = []
    for plan in ('reference', 'A', 'B'):
        for i, profile in enumerate(profiles[plan]):
            for species, entry in profile['species'].items():
                evidence.append(dict(대안=plan, 조치=i + 1, 물질=species, 상태=entry['status'],
                    대상_배출_비중=entry['emission_share'], 추가_제어_효율=entry['control_efficiency'], 근거=entry['source']))
    evidence_table = pd.DataFrame(evidence).to_html(index=False, na_rep='미입력', escape=True) if evidence else '<p>등록한 조치 없음</p>'
    return f'<h2>함께 변하는 배출물질 · 기간 질량과 근거</h2>{table}<p>미평가·자료 누락은 0이 아닙니다. 물질 간 톤수는 합산하지 않습니다. 농도 변화·실제 정책효과 검증은 미산출입니다.</p><details><summary>정책별 물질 계수</summary>{evidence_table}</details><ul>{conditions}</ul>'
