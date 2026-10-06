"""Verified research bundles and a guarded, hypothetical generation-plan preview."""
from __future__ import annotations

from datetime import date
import json
import math
from pathlib import Path

import numpy as np
import pandas as pd

from clicomap.research_validation.operations import UNITS
from clicomap.research_validation.sources import digest
from .data import ROOT, MODELS, input_hashes, month, protocol
from .models import context, generation_panel, mass_context

DEFAULT_RUN = ROOT/'tmp/forecast-development/2026-10-01-v2'


def load_bundle(directory: str | Path) -> dict:
    directory = Path(directory).resolve()
    if not directory.is_relative_to(ROOT/'tmp'):
        raise ValueError('Research bundle must be under the project tmp directory')
    manifest = json.loads((directory/'manifest.json').read_bytes())
    if manifest['input_sha256'] != input_hashes():
        raise ValueError('Bundle code or input version differs; rerun the experiment')
    required = {'summary.json', 'selection.json', 'protocol.json', 'emission_predictions.csv', 'comparisons.csv'}
    if not required.issubset(manifest['artifacts']):
        raise ValueError('Incomplete research bundle')
    for name, sha in manifest['artifacts'].items():
        path = directory/name
        if Path(name).name != name or not path.resolve().is_relative_to(directory) or digest(path.read_bytes()) != sha:
            raise ValueError('Research artifact hash mismatch')
    p = protocol()
    if json.loads((directory/'protocol.json').read_bytes()) != p:
        raise ValueError('Unreviewed bundle protocol')
    summary = json.loads((directory/'summary.json').read_bytes())
    selection = json.loads((directory/'selection.json').read_bytes())
    if selection['model'] not in MODELS or summary['selected_generation_model'] != selection['model']:
        raise ValueError('Inconsistent model selection')
    return dict(summary=summary, selection=selection, manifest_sha256=digest((directory/'manifest.json').read_bytes()),
        predictions=pd.read_csv(directory/'emission_predictions.csv', encoding='utf-8-sig'))


def readiness(x: pd.DataFrame, p: dict, issued: str) -> dict:
    issued_period = month(issued)
    required = str(issued_period-p['assumed_release_month_offset'])
    latest = str(x.month.max())
    reasons = ['공개 시점과 과거 자료 버전 미확인', '독립 검증 및 운영 승인 미완료']
    if latest < required:
        reasons.append(f'최신 월별 자료 부족: 필요 {required}, 보유 {latest}')
    return dict(approved=False, issued_month=issued, target_month=str(issued_period+1),
        issue_at=f'{issued}-01T00:00:00+09:00', latest_source_month=latest,
        required_source_month=required, reasons=reasons)


def plan_preview(x: pd.DataFrame, p: dict, bundle: dict, *, issued: str, unit: str,
                 generation_mwh: float, plan_date: str, research: bool = False) -> dict:
    state = readiness(x, p, issued)
    request = dict(issued_month=issued, unit_id=unit, generation_mwh=generation_mwh,
                   plan_date=plan_date, research=research)
    blocked = dict(status='blocked', approved=False, request=request, rows=[], reasons=state['reasons'])
    if not research:
        return blocked
    target = state['target_month']
    start, end = p['diagnostic_period'].split('/')
    if not start <= target <= end:
        return {**blocked, 'reasons':['과거 검토는 2024-01~2025-06 대상 월에만 제공됩니다.']}
    if unit not in UNITS.values():
        raise ValueError('Unknown unit')
    if isinstance(generation_mwh, bool) or not np.isfinite(generation_mwh) or generation_mwh <= 0:
        return {**blocked, 'reasons':['계획 발전량은 유한한 양수여야 합니다. 정지·시동 배출량은 미검증입니다.']}
    try:
        known = date.fromisoformat(plan_date)
        if known.isoformat() != plan_date or known > date.fromisoformat(f'{issued}-01'):
            raise ValueError()
    except (ValueError, TypeError):
        return {**blocked, 'reasons':['가정한 계획 수립일은 발행 월 1일 이전이어야 합니다.']}
    c = context(generation_panel(x), unit, target, p)
    if c is None:
        return {**blocked, 'reasons':['발행 시점에 이용 가능한 최근 발전 실적이 부족합니다.']}
    load = generation_mwh/(c['capacity_mw']*c['hours'])
    if load > 1:
        return {**blocked, 'reasons':['계획 발전량이 설비의 월간 최대 발전량을 초과합니다.']}
    rows = []
    for species in ['NOx', 'SOx']:
        m = mass_context(x, c, species, p)
        if m is None or not m['min_load'] <= load <= m['max_load']:
            return {**blocked, 'reasons':[f'{species}: 배출량 이력이 부족하거나 계획 이용률이 과거 범위를 벗어납니다.']}
        e = bundle['predictions']
        earliest = str(month(c['training_end'])-p['interval_window_months']+1)
        cal = e[e.unit_id.eq(unit) & e.pollutant.eq(species) & e.model.eq(bundle['selection']['model']) &
            e.target_month.between(earliest, c['training_end']) & e.observed_t.notna() &
            e.conditional_t.notna() & e.uniform_t.gt(0)]
        if cal.target_month.duplicated().any() or len(cal) < p['minimum_calibration_months']:
            return {**blocked, 'reasons':[f'{species}: 과거 잔차 보정 자료가 부족하거나 중복됩니다.']}
        scores = np.sort((abs(cal.conditional_t-cal.observed_t)/cal.uniform_t).to_numpy())
        rank = min(len(scores), math.ceil((len(scores)+1)*p['interval_target_coverage']))
        radius = float(scores[rank-1]*m['uniform_t'])
        estimate = float(generation_mwh*m['rate_t_per_mwh'])
        rows.append(dict(pollutant=species, estimated_t=estimate, lower_t=max(0.,estimate-radius),
            upper_t=estimate+radius, intensity_kg_per_mwh=m['rate_t_per_mwh']*1000,
            calibration_months=len(cal), calibration_end=c['training_end']))
    return dict(status='research_only', approved=False, request=request, target_month=target,
        issue_at=state['issue_at'], training_end=c['training_end'], rows=rows,
        hypothetical_plan=True, source_sha256=bundle['summary']['source']['sha256'],
        bundle_sha256=bundle['manifest_sha256'], protocol_id=p['protocol_id'],
        notes=['가정한 발전 계획에 대한 조건부 계산입니다. 실제 과거 계획의 존재는 확인되지 않았습니다.',
               '구간은 과거 조건부 잔차의 90% 목표 보정치입니다. 향후 90% 포함을 보장하지 않습니다.',
               '정책 효과·정지 시 배출량·대체 발전·미세먼지 농도 변화는 검증하지 않았습니다.'])
