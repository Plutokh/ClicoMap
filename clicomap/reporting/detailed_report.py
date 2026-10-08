"""Standalone detailed report rendered only from a calculation snapshot."""
from __future__ import annotations

from copy import deepcopy
from dataclasses import fields
from html import escape
import json
from typing import Any

from clicomap.planning.drafts import evaluation_window, period_label
from clicomap.scenarios.regional import PolicyScenario
from .decision_support import support_html
from .decision_evidence import evidence_html
from .industrial_shutdown import cards_html
from .impact import impact_html
from .road_comparison import road_html
from .compound_comparison import compound_html
from .decision_review import review_html
from .calculation_explanation import explanation_html
from .multi_species import multi_html
from .acute_health import acute_html
from clicomap.planning.policy_goals import is_goal, GOAL_CONDITION

MISSING = "미산출"
POLICY_NAMES = {"ev_transition": "전기차 전환", "industrial_control": "산업 배출 관리", "vehicle_restriction": "차량 운행 제한"}
FIELD_NAMES = {"target_group": "대상 그룹", "targets": "대상 지역", "reduction_pct": "감축률", "eligible_fraction": "대상 비율", "excluded_fraction": "제외 비율", "compliance_fraction": "준수율", "time_activity_fraction": "시간대 활동 비율", "efficiency": "효율", "activity_reduction_fraction": "활동 감소 비율", "start_date": "시작일", "end_date": "종료일", "active_dates": "실행일", "implementation_lag_months": "적용 지연(개월)", "ramp_months": "단계적 적용(개월)", "pollutants": "대상 물질", "assumption_note": "가정 메모"}


def _text(value: Any) -> str:
    if value is None:
        return MISSING
    if isinstance(value, bool):
        return "예" if value else "아니오"
    if isinstance(value, float):
        return "0" if value == 0 else f"{value:+.6g}"
    return str(value)


def _cell(value: Any) -> str:
    return escape(_text(value), quote=True)


def _json(value: Any) -> str:
    return escape(json.dumps(value, ensure_ascii=False, sort_keys=True, indent=2, default=str))


def _policy_object(raw: dict) -> PolicyScenario | None:
    allowed = {f.name for f in fields(PolicyScenario)}
    values = {k: v for k, v in raw.items() if k in allowed}
    for key in ("targets", "pollutants", "active_dates"):
        if key in values and values[key] is not None:
            values[key] = tuple(values[key])
    try:
        return PolicyScenario(**values)
    except (TypeError, ValueError):
        return None


def _policy_rows(draft: dict) -> str:
    plans = draft.get("plans") or {}
    reference_active = draft.get("reference_mode") == "planned"
    b_enabled = bool(draft.get("b_enabled"))
    rows = []
    for key, label in (("reference", "기준"), ("A", "A안"), ("B", "B안")):
        active = reference_active if key == "reference" else (key == "A" or b_enabled)
        entries = plans.get(key) or []
        status = "활성" if active else "비활성(라벨 보존)"
        if not entries:
            rows.append(f"<tr><th>{label}</th><td>{status} · 등록된 정책 없음</td></tr>")
            continue
        for index, raw in enumerate(entries, 1):
            if not isinstance(raw, dict):
                rows.append(f"<tr><th>{label} {index}</th><td>{status}; {_cell(raw)}</td></tr>")
                continue
            scenario = _policy_object(raw)
            policy_name = POLICY_NAMES.get(raw.get("policy_type"), raw.get("policy_type", "정책"))
            detail = [f"{escape(policy_name)} ({escape(str(raw.get('effect_mode', 'persistent')))})", status]
            if is_goal(raw):
                detail.append(escape(GOAL_CONDITION))
            for field in ("target_group", "targets", "reduction_pct", "eligible_fraction", "excluded_fraction", "compliance_fraction", "time_activity_fraction", "efficiency", "activity_reduction_fraction", "start_date", "end_date", "active_dates", "implementation_lag_months", "ramp_months", "pollutants", "assumption_note"):
                value = getattr(scenario, field) if scenario is not None else raw.get(field)
                if value not in (None, "", []):
                    detail.append(f"{escape(FIELD_NAMES.get(field, field))}: {_cell(value)}")
            if scenario is not None:
                detail.append(f'운영시간: {scenario.daily_start_hour:02d}~{scenario.daily_end_hour:02d}시')
                if scenario.active_dates is None:
                    detail.append('시행일: 입력 기간의 모든 날짜 (공휴일 자동 제외 없음)')
                if scenario.pollutants is None:
                    detail.append('대상 물질: 지정 없음 · 모든 지원 물질 적용 가정')
                meaning = "적용 시작 후 지속" if scenario.effect_mode == "persistent" else "지정한 실행일에만 적용"
                detail.append("효력 의미: " + meaning)
                try:
                    effective = str(scenario.effective_start().date())
                except (TypeError, ValueError, OverflowError):
                    effective = str(raw.get("start_date", MISSING))
                detail.append(f"효력 시작: {_cell(effective)}")
            rows.append(f"<tr><th>{label} {index}</th><td>" + "; ".join(detail) + "</td></tr>")
    return "".join(rows)


def _name(names: dict | None, region: Any) -> Any:
    return names.get(region, names.get(str(region), region)) if isinstance(names, dict) else region


def _value(row: dict, workflow: str, kind: str, field: str):
    if workflow == "research":
        return row.get("delta_pm25") if field == "delta" else None
    suffix = "_emission_tonnes" if kind in ("long_term", "short_term") else "_emission_tpy"
    return row.get(field + suffix)


def _unit(calculation: dict, workflow: str, kind: str, mass: bool = False) -> str:
    if workflow == "research":
        return calculation.get("concentration_unit") or "µg/m³"
    if kind in ("long_term", "short_term") or mass:
        return 't'
    return 't/년 상당'


def _summary_rows(calculation: dict, names, workflow: str, kind: str) -> str:
    rows = []
    for row in calculation.get("records", []):
        delta = _value(row, workflow, kind, "delta")
        reference = _value(row, workflow, kind, "reference")
        scenario = _value(row, workflow, kind, "scenario")
        delta_text = MISSING if delta is None else f"{_text(delta)} {_unit(calculation, workflow, kind)}"
        reduction = row.get("reduction_tonnes")
        reduction_text = MISSING if reduction is None else f"{_text(reduction)} {_unit(calculation, workflow, kind, True)}"
        rows.append("<tr>" + "".join(f"<td>{_cell(v)}</td>" for v in (row.get("plan"), row.get("region"), _name(names, row.get("region")), reference, scenario, delta_text, reduction_text, row.get("period", ""), row.get("evaluated_days"), row.get("active_days"), row.get("scheduled_days"))) + "</tr>")
    return "".join(rows)


def _series_rows(calculation: dict, selected: Any, workflow: str, kind: str) -> str:
    series = [r for r in (calculation.get("series") or []) if str(r.get("region")) == str(selected)]
    series.sort(key=lambda r: (str(r.get("plan", "")), str(r.get("period", r.get("date", "")))))
    running: dict[str, float | None] = {}
    rows = []
    for row in series:
        plan = str(row.get("plan", ""))
        amount = row.get("reduction_tonnes")
        if plan not in running:
            running[plan] = 0.0
        if amount is None or running[plan] is None:
            running[plan] = None
        else:
            running[plan] += amount
        delta = _value(row, workflow, kind, "delta")
        unit = _unit(calculation, workflow, kind)
        rows.append("<tr>" + "".join(f"<td>{_cell(v)}</td>" for v in (row.get("plan"), row.get("period", row.get("date", "")), _value(row, workflow, kind, "reference"), _value(row, workflow, kind, "scenario"), f"{_text(delta)} {unit}" if delta is not None else MISSING, f"{_text(amount)} {_unit(calculation, workflow, kind, True)}" if amount is not None else MISSING, f"{_text(running[plan])} {_unit(calculation, workflow, kind, True)}" if running[plan] is not None else MISSING, row.get("evaluated_days"), row.get("active_days"), row.get("scheduled_days"))) + "</tr>")
    return "".join(rows)


def detailed_report_html(calculation, names, *, stale=False) -> str:
    """Return a print-friendly Korean report without consulting external state."""
    calc = deepcopy(calculation)
    draft = calc.get("input") or {}
    kind = draft.get("project_kind", "legacy")
    workflow = draft.get("workflow", "emissions")
    selected = draft.get("region", "")
    try:
        start, end = evaluation_window(draft)
    except (KeyError, TypeError):
        start, end = draft.get("start", ""), draft.get("end", "")
    try:
        label = period_label(draft)
    except (KeyError, TypeError):
        label = f"{start} ~ {end}"
    if workflow == "research":
        detail_title, detail_note = "연구 모형 대표 4개월 결과", "연구 모형은 표현된 대표 기간에 한정되며 캘린더 예측이 아닙니다."
    elif kind == "long_term":
        detail_title, detail_note = "연도별·누적 상세", "전체 지역 요약과 선택 지역 연도별 상세를 구분합니다."
    elif kind == "short_term":
        detail_title, detail_note = "선택 지역 일별 상세", "일별 계열은 선택 지역에만 제공되며 전체 지역 요약은 별도입니다."
    else:
        detail_title, detail_note = "상세 결과", "레거시 결과는 저장된 정보만 표시합니다."
    stale_html = '<div class="stale">오래된 계산 결과입니다.</div>' if stale else ""
    if 'emission_analysis' in calc:
        detail_note = '선택 시군구의 일별 다물질 원장입니다. 지역 간 이동과 영역 외 배출은 계산하지 않습니다.'
    conditions = "".join(f"<li>{_cell(v)}</li>" for v in calc.get("conditions", []))
    research_note = "연구/레거시 모드에서는 프로젝트 배출 질량과 미래 농도를 주장하지 않습니다." if workflow == "research" or kind in ("legacy", "research") else ""
    period = label if workflow == 'research' else f'{start} ~ {end} · {label}'
    return f'''<!doctype html><html lang="ko"><head><meta charset="utf-8"><title>{_cell(draft.get("name", "ClicoMap 상세 보고서"))}</title><style>body{{font:14px/1.55 system-ui,sans-serif;max-width:1100px;margin:28px auto;padding:0 22px;color:#18333d}}h1{{line-height:1.3}}h2{{margin-top:26px}}table{{border-collapse:collapse;width:100%;margin:10px 0 18px}}td,th{{border:1px solid #cbd5da;padding:7px;text-align:left;vertical-align:top}}th{{background:#f2f6f7}}thead{{display:table-header-group}}tr{{break-inside:avoid}}td{{overflow-wrap:anywhere}}pre{{white-space:pre-wrap;overflow-wrap:anywhere;font:12px/1.45 ui-monospace,monospace;background:#f7f9fa;padding:12px}}.muted{{color:#536775}}.stale{{border:2px solid #a33;padding:10px;color:#922;background:#fff5f5;font-weight:700}}@media print{{body{{margin:0;max-width:none}}}}</style></head><body><p class="muted">ClicoMap · 상세 보고서 · {_cell(kind)}</p>{stale_html}<h1>{_cell(draft.get("name", "ClicoMap 상세 보고서"))}</h1><p>선택 지역: {_cell(selected)} ({_cell(_name(names, selected))})<br>평가 기간: {_cell(period)}<br>계산: {_cell(calc.get("calculated_at", ""))} · 단위: {_cell(_unit(calc, workflow, kind))} · 부호: {_cell(calc.get("sign", "alternative_minus_reference"))}</p><h2>입력 가정 및 정책 패키지</h2><table><tbody>{_policy_rows(draft)}</tbody></table><pre>{_json(draft)}</pre>{multi_html(calc)}{road_html(calc)}{compound_html(calc)}{review_html(calc)}{explanation_html(calc) if 'decision_review_result' in calc else ''}{support_html(draft, calc)}{cards_html(calc)}{evidence_html(calc, names)}{impact_html(calc)}{acute_html(calc)}<h2>{"선택 지역 요약" if "emission_analysis" in calc else "전체 지역 요약"}</h2><p>변화량 = 대안 − 기준: 음수는 감소, 양수는 증가입니다. 감축량은 반대 부호이며 양수가 감소입니다.</p><p>{_cell(detail_note)} 결측은 0이 아니며 누적 결측은 이후에도 결측입니다.</p><table><thead><tr><th>안</th><th>지역</th><th>지역명</th><th>기준</th><th>시나리오</th><th>변화/단위</th><th>감축량/단위</th><th>기간</th><th>평가일</th><th>활성일</th><th>예정일</th></tr></thead><tbody>{_summary_rows(calc, names, workflow, kind)}</tbody></table><h2>{_cell(detail_title)}</h2><p>선택 지역: {_cell(selected)} · 전체 지역 요약과 구분된 상세 계열입니다.</p><table><thead><tr><th>안</th><th>기간/날짜</th><th>기준</th><th>시나리오</th><th>변화/단위</th><th>감축량</th><th>누적 감축량</th><th>평가일</th><th>활성일</th><th>예정일</th></tr></thead><tbody>{_series_rows(calc, selected, workflow, kind)}</tbody></table><h2>조건 및 한계</h2><ul>{conditions}</ul><p>{_cell(draft.get("input_note", ""))}</p><p>{_cell(research_note)}</p><p class="muted">모델/자료 버전:</p><pre>{_json(calc.get("versions", {}))}</pre></body></html>'''
