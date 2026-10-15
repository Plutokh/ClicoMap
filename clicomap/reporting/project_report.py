"""HTML from an existing calculation snapshot; no calculation or session state."""
from html import escape
from clicomap.planning.contracts import CalculationSnapshot
from clicomap.planning.documents import dumps
from clicomap.planning.drafts import active_reference, period_label
from .decision_evidence import evidence_html
from clicomap.planning.policy_goals import comparison_basis, GOAL_CONDITION
from .industrial_shutdown import cards_html
from .impact import impact_html
from .decision_support import support_html
from .road_comparison import road_html
from .compound_comparison import compound_html
from .decision_review import review_html
from .calculation_explanation import explanation_html
from .multi_species import multi_html
from .acute_health import acute_html

def report_html(calculation: CalculationSnapshot, names) -> str:
    """Escape all user/file text; report exactly the last calculated inputs and results."""
    d = calculation['input']
    local = [r for r in calculation['records'] if r['region'] == d['region']]
    research = d['workflow'] == 'research'
    project = d.get('project_kind') in ('long_term', 'short_term')
    unit = 'µg/m³' if research else f"{d['pollutant']} " + ('t' if project else 't/년 상당')
    key = 'delta_pm25' if research else ('delta_emission_tonnes' if project else 'delta_emission_tpy')
    rows = ''.join(f'<tr><th>{escape(r["plan"])}안</th><td>{"미산출" if r[key] is None else format(r[key], "+.6g")} {escape(unit)}</td></tr>' for r in local)
    conditions = ''.join(f'<li>{escape(str(c))}</li>' for c in calculation['conditions'])
    if research:
        reference = d['reductions']['reference'] if d['reference_mode'] == 'planned' else 0.
        inputs = f'충남 Industry 감축률(원모형 재고 대비): 기준 {reference:g}% · A안 {d["reductions"]["A"]:g}%'
        if d['b_enabled']:
            inputs += f' · B안 {d["reductions"]["B"]:g}%'
    else:
        inputs = f'등록된 대책: 기준 {len(active_reference(d))}개 · A안 {len(d["plans"]["A"])}개'
        if d['b_enabled']:
            inputs += f' · B안 {len(d["plans"]["B"])}개'
    interpretation = ''
    basis = '' if research else comparison_basis(d)
    basis_html = (f'<p><strong>{escape(basis)}</strong> {escape(GOAL_CONDITION)}</p>\n'
                  if basis == '목표 달성 가정 포함' else '')
    allocation_note = ('부문별 전체 연도 정규화 활동 패턴과 물질별 계수를 적용한 결과입니다.' if 'emission_analysis' in calculation else '도로이동 재고에 전체 연도 정규화 활동 패턴을 적용한 결과입니다.'
                       if 'road_analysis' in calculation else '연간 자료를 균등 배분한 가정 기반 결과입니다.')
    if len(local) == 2 and all(r[key] is not None for r in local):
        difference = local[1][key] - local[0][key]
        interpretation = f'B안 − A안: {difference:+.6g} {unit}.'
        if research:
            guard = max(r['guard'] for r in local)
            interpretation += (f' 설계상 차이 구별 기준 {guard:g} µg/m³보다 작아 우열 판단이 어렵습니다.' if abs(difference) < guard else
                               f' 설계상 차이 구별 기준 {guard:g} µg/m³를 넘지만 실제 정책 우열을 검증한 것은 아닙니다.')
    return f'''<!doctype html><html lang="ko"><meta charset="utf-8"><title>{escape(d['name'])}</title>
<style>body{{font:15px/1.6 system-ui,sans-serif;max-width:880px;margin:32px auto;padding:0 24px;color:#18333d}}h1{{line-height:1.3}}h2{{font-size:18px}}table{{border-collapse:collapse;width:100%}}td,th{{border-bottom:1px solid #cbd5da;padding:10px;text-align:left}}pre{{white-space:pre-wrap;overflow-wrap:anywhere;font:12px/1.6 system-ui}}.muted{{color:#536775;overflow-wrap:anywhere}}@media print{{body{{margin:0;max-width:none;font-size:12px}}details{{display:none}}}}</style>
<p class="muted">ClicoMap · {'연구용 조건부 농도 비교' if research else '가정 기반 배출 비교'}</p>
<h1>{escape(d['name'])}</h1><p>{escape(names.get(d['region'], d['region']))} · {escape(period_label(d))}<br>
비교 기준: {'추가 대책 없음' if d['reference_mode']=='none' else '예정 계획 유지'} · 계산 {escape(calculation['calculated_at'])}</p>
<table><tr><th>대안</th><th>내 지역의 기준 대비 변화</th></tr>{rows}</table>
{basis_html}<p>{escape(inputs)}<br>{escape(interpretation)}</p>
<p>음수는 감소, 양수는 증가입니다. 실제 정책효과 검증 결과가 아닙니다.</p>
<p>{'물질별 톤수·완전한 연평균·미래 절대농도는 제공하지 않습니다. 대안 차이가 설계 기준보다 작으면 우열 판단을 보류합니다.' if research else ('일별 배출 질량의 평가기간 합계입니다. ' + allocation_note if project else '연간 배출률의 평가기간 평균입니다.') + ' 농도 미산출은 변화 0을 뜻하지 않습니다. 주변 영향지표는 이동 질량이나 농도가 아닙니다.'}</p>
{multi_html(calculation)}{road_html(calculation)}{compound_html(calculation)}{review_html(calculation)}{explanation_html(calculation) if 'decision_review_result' in calculation else ''}{support_html(d, calculation)}{cards_html(calculation)}{evidence_html(calculation, names)}{impact_html(calculation)}{acute_html(calculation)}<h2>주요 조건</h2><ul>{conditions}</ul><p>{escape(d['input_note'])}</p>
<p class="muted">모델: {escape(calculation['versions']['response_model'])}<br>입력 기록: {escape(calculation['input_hash'])}</p>
<details><summary>입력과 자료 버전 전체 보기</summary><pre>{escape(dumps(d))}\n{escape(dumps(calculation['versions']))}</pre></details></html>'''
